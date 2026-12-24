"""Rules of the user's notes: who may see them, how a change is kept so that it can be undone, and how they are found."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import logging
import re
import threading
from typing import Callable, List, Optional, Tuple

from automation_service.config import settings
from automation_service.domain.memory_embedding import MemoryEmbedder, is_local_vector
from automation_service.domain.notifications import PlannerNotifier, planner_notifier
from automation_service.repository.memory_scoring import cosine_similarity
from automation_service.repository.sqlite_notes import SqliteNoteRepository
from contracts.notes.models import (
    MAX_NOTE_CHARS,
    NameCount,
    NoteAuthor,
    NoteCreateRequest,
    NoteResponse,
    NoteRevision,
    NoteState,
    NotesOverview,
    NoteUpdateRequest,
)

logger = logging.getLogger("automation_service.notes")

_STEP = re.compile(r"^\s*[-*] \[([ xX])\]", re.MULTILINE)
_LIST_ITEM = re.compile(r"(?P<indent>\s*)(?P<mark>[-*] \[[ xX]\] |[-*] |(?P<number>\d+)\. )")
_SHORT_LINE = 120
_MARKUP = re.compile(r"^\s*(?:#{1,6}\s+|>\s?|[-*]\s+(?:\[[ xX]\]\s*)?)|[*_`]{1,3}", re.MULTILINE)
_PREVIEW_CHARS = 280
# The app saves while the user types. Changes within this time count as one step that can be undone.
_ONE_SITTING = timedelta(minutes=5)
_EMBED_BATCH = 40
_CLOSE_IN_MEANING = 0.68


class NoteConflict(Exception):
    """The note was changed by someone else since it was read."""


class NoteService:
    def __init__(
        self,
        repo: SqliteNoteRepository,
        notifier: PlannerNotifier = planner_notifier,
        embedder: Optional[MemoryEmbedder] = None,
        embed_after_s: float = 20.0,
    ) -> None:
        self._repo = repo
        self._notifier = notifier
        self._embedder = embedder or MemoryEmbedder()
        self._embed_after_s = embed_after_s
        self._timer: Optional[threading.Timer] = None
        self._lock = threading.RLock()

    # Reading -------------------------------------------------------------

    def list(
        self,
        state: NoteState = NoteState.ACTIVE,
        *,
        notebook: Optional[str] = None,
        tag: Optional[str] = None,
        text: Optional[str] = None,
        by: NoteAuthor = NoteAuthor.USER,
    ) -> List[NoteResponse]:
        """Pinned notes first, then the last changed. With `text` the best match comes first."""
        found = [n for n in self._repo.list(state) if by == NoteAuthor.USER or not n.private]
        if notebook:
            found = [n for n in found if n.notebook.lower() == notebook.strip().lower()]
        if tag:
            wanted = tag.strip().lstrip("#").lower()
            found = [n for n in found if wanted in (t.lower() for t in n.tags)]
        found.sort(key=lambda n: (n.pinned, n.updated_at), reverse=True)
        return self._matching(found, text.strip()) if text and text.strip() else found

    def _matching(self, notes: List[NoteResponse], text: str) -> List[NoteResponse]:
        phrase, words = text.lower(), text.lower().split()
        vectors = self._repo.vectors()
        wanted = self._embedder.embed(text) if vectors and len(text) > 2 else []
        if is_local_vector(wanted):  # without the model, similar vectors do not mean similar texts
            wanted = []
        scored: List[Tuple[float, NoteResponse]] = []
        for note in notes:
            title, everything = note.title.lower(), f"{note.title}\n{note.content}\n{' '.join(note.tags)}".lower()
            score = 0.0
            if phrase in title:
                score = 3.0
            elif phrase in everything:
                score = 2.0
            elif all(word in everything for word in words):
                score = 1.5
            meaning = cosine_similarity(wanted, vectors.get(note.id)) if wanted else 0.0
            if score or meaning >= _CLOSE_IN_MEANING:
                scored.append((score + meaning, note))
        return [note for _, note in sorted(scored, key=lambda pair: pair[0], reverse=True)]

    def get(self, note_id: str, by: NoteAuthor = NoteAuthor.USER) -> Optional[NoteResponse]:
        note = self._repo.get(note_id)
        return None if note and note.private and by == NoteAuthor.ASSISTANT else note

    def overview(self, by: NoteAuthor = NoteAuthor.USER) -> NotesOverview:
        notes = [n for n in self._repo.list() if by == NoteAuthor.USER or not n.private]
        states = Counter(n.state for n in notes)
        active = [n for n in notes if n.state == NoteState.ACTIVE]
        return NotesOverview(
            active=states[NoteState.ACTIVE], archived=states[NoteState.ARCHIVED], deleted=states[NoteState.DELETED],
            notebooks=_counted([n.notebook for n in active]), tags=_counted([tag for n in active for tag in n.tags]),
        )

    def revisions(self, note_id: str) -> List[NoteRevision]:
        return self._repo.revisions(note_id)

    # Changing ------------------------------------------------------------

    def create(self, req: NoteCreateRequest, by: NoteAuthor = NoteAuthor.USER) -> NoteResponse:
        with self._lock:
            return self._save(NoteResponse(**req.model_dump(), changed_by=by))

    def update(self, note_id: str, req: NoteUpdateRequest, by: NoteAuthor = NoteAuthor.USER) -> Optional[NoteResponse]:
        def change(note: NoteResponse) -> None:
            if req.base_version is not None and req.base_version != note.version:
                raise NoteConflict("This note was changed meanwhile. Read it again before changing it.")
            if by == NoteAuthor.ASSISTANT and "private" in req.model_fields_set:
                raise ValueError("Only the user can change whether a note is private.")
            for name in req.model_fields_set - {"base_version"}:
                if getattr(req, name) is not None:
                    setattr(note, name, getattr(req, name))

        return self._change(note_id, by, change)

    def append(self, note_id: str, text: str, by: NoteAuthor = NoteAuthor.USER) -> Optional[NoteResponse]:
        def change(note: NoteResponse) -> None:
            note.content = _joined(note.content.rstrip(), text.strip(), as_item=by == NoteAuthor.ASSISTANT)
            if len(note.content) > MAX_NOTE_CHARS:
                raise ValueError("The note is too long for more text.")

        return self._change(note_id, by, change)

    def go_back(self, note_id: str, version: Optional[int] = None, by: NoteAuthor = NoteAuthor.USER) -> Optional[NoteResponse]:
        """Brings back an earlier text, by default the one before the last change. Doing it again brings the newer text back."""

        def change(note: NoteResponse) -> None:
            for old in self._repo.revisions(note_id):
                differs = (old.title, old.content) != (note.title, note.content)
                if old.version == version or (version is None and differs):
                    note.title, note.content = old.title, old.content
                    return
            raise ValueError("There is no earlier version of this note.")

        return self._change(note_id, by, change, always_keep=True)

    def move_to(self, note_id: str, state: NoteState, by: NoteAuthor = NoteAuthor.USER) -> Optional[NoteResponse]:
        return self._change(note_id, by, lambda note: setattr(note, "state", state))

    def purge(self, note_id: str) -> bool:
        """Deletes a note for good. Only what is already in the trash."""
        with self._lock:
            note = self._repo.get(note_id)
            if not note:
                return False
            if note.state != NoteState.DELETED:
                raise ValueError("Move the note to the trash first.")
            self._repo.purge(note_id)
        self._notifier.changed("note", note_id)
        return True

    def rename_notebook(self, name: str, new_name: str) -> int:
        new_name = " ".join(new_name.split())
        if not new_name:
            raise ValueError("The notebook needs a name.")
        with self._lock:
            notes = [n for n in self._repo.list() if n.notebook.lower() == name.strip().lower()]
            for note in notes:
                note.notebook = new_name
                note.version += 1
                self._repo.save(note)
        if notes:
            self._notifier.changed("note", notes[0].id)
        return len(notes)

    def _change(
        self, note_id: str, by: NoteAuthor, change: Callable[[NoteResponse], None], *, always_keep: bool = False
    ) -> Optional[NoteResponse]:
        with self._lock:
            before = self.get(note_id, by)
            if not before:
                return None
            note = before.model_copy(deep=True)
            change(note)
            if note == before:
                return before
            now = datetime.now(timezone.utc)
            revision = None
            if (note.title, note.content) != (before.title, before.content):
                same_sitting = before.changed_by == by == NoteAuthor.USER and now - before.updated_at < _ONE_SITTING
                if (always_keep or not same_sitting) and (before.title or before.content):
                    revision = NoteRevision(**before.model_dump(include=set(NoteRevision.model_fields)))
                note.changed_by, note.updated_at = by, now
            note.version += 1
            return self._save(note, revision)

    def _save(self, note: NoteResponse, revision: Optional[NoteRevision] = None) -> NoteResponse:
        steps = _STEP.findall(note.content)
        note.steps_total, note.steps_done = len(steps), sum(mark != " " for mark in steps)
        note.preview = "\n".join(line.strip() for line in _MARKUP.sub("", note.content[:2000]).splitlines() if line.strip())[:_PREVIEW_CHARS]
        self._repo.save(note, revision)
        self._notifier.changed("note", note.id)
        self._embed_soon()
        return note

    # Finding by meaning --------------------------------------------------

    def _embed_soon(self) -> None:
        """Waits until the user stops typing, so one sitting costs one request."""
        if self._timer:
            self._timer.cancel()
        self._timer = threading.Timer(self._embed_after_s, self.embed_changed)
        self._timer.daemon = True
        self._timer.start()

    def embed_changed(self) -> int:
        """Gives every changed note a new vector. What fails is tried again after the next change."""
        try:
            notes = [n for n in self._repo.without_vector(_EMBED_BATCH) if n.title or n.content]
            vectors = self._embedder.embed_many([f"{n.title}\n{n.content}" for n in notes]) if notes else []
            ready = [(n.id, n.version, v) for n, v in zip(notes, vectors) if not is_local_vector(v)]
            self._repo.save_vectors(ready)
            return len(ready)
        except Exception as e:  # runs on a timer, where nobody else would see it
            logger.warning("Notes could not be embedded: %s", e)
            return 0


def _joined(before: str, text: str, *, as_item: bool) -> str:
    """A list goes on in the next line, anything else starts a new paragraph. `as_item` also gives a short line the list's mark."""
    last = _LIST_ITEM.match(before.rsplit("\n", 1)[-1])
    if last and as_item and not _LIST_ITEM.match(text) and "\n" not in text and len(text) <= _SHORT_LINE:
        mark = f"{int(last['number']) + 1}. " if last["number"] else re.sub(r"\[[xX]\]", "[ ]", last["mark"])
        text = f"{last['indent']}{mark}{text}"
    if not before:
        return text
    return f"{before}\n{text}" if last and _LIST_ITEM.match(text) else f"{before}\n\n{text}"


def _counted(names: List[str]) -> List[NameCount]:
    counts = Counter(names)
    return [NameCount(name=name, count=counts[name]) for name in sorted(counts, key=str.lower)]


note_service = NoteService(SqliteNoteRepository(settings.MEMORY_DB_PATH))
