from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import pytest

from automation_service.api.routes import notes as routes
from automation_service.domain import notes as module
from automation_service.domain.notes import NoteConflict, NoteService
from automation_service.main import app
from automation_service.repository.sqlite_notes import SqliteNoteRepository
from contracts.notes.models import NoteAuthor, NoteCreateRequest, NoteState, NoteUpdateRequest

ASSISTANT = NoteAuthor.ASSISTANT


class _Embedder:
    """Texts about food point one way, everything else another."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    def embed_many(self, texts):
        self.seen += texts
        food = ("rice", "biryani", "cooking")
        return [[1.0, 0.0] + [0.0] * 254 if any(w in t.lower() for w in food) else [0.0, 1.0] + [0.0] * 254 for t in texts]

    def embed(self, text):
        return self.embed_many([text])[0]


@pytest.fixture
def notes(tmp_path: Path) -> NoteService:
    return NoteService(SqliteNoteRepository(str(tmp_path / "n.db")), notifier=MagicMock(), embedder=_Embedder(), embed_after_s=999)


def _new(notes: NoteService, title: str, content: str = "", **fields):
    return notes.create(NoteCreateRequest(title=title, content=content, **fields))


def test_a_note_has_a_plain_preview_and_counts_its_steps(notes):
    note = _new(notes, "Trip", "# Plan\n- [x] **Book** hotel\n- [ ] Pack\n\n> soon", tags=["#Travel", "travel ", "cox bazar"])
    assert note.preview == "Plan\nBook hotel\nPack\nsoon"
    assert (note.steps_done, note.steps_total) == (1, 2)
    assert note.tags == ["Travel", "cox bazar"] and note.notebook == "Notes"


def test_pinned_notes_come_first_then_the_last_changed(notes):
    _new(notes, "old", pinned=True), _new(notes, "middle"), _new(notes, "new")
    assert [n.title for n in notes.list()] == ["old", "new", "middle"]


def test_typing_is_one_step_and_the_assistants_change_is_another(notes):
    note = _new(notes, "Shopping", "- milk")
    notes.update(note.id, NoteUpdateRequest(content="- milk\n- eg"))
    notes.update(note.id, NoteUpdateRequest(content="- milk\n- eggs"))
    assert notes.revisions(note.id) == []

    changed = notes.append(note.id, "- bread", ASSISTANT)
    assert changed.content == "- milk\n- eggs\n- bread" and changed.changed_by == ASSISTANT
    assert notes.go_back(note.id).content == "- milk\n- eggs"
    assert notes.go_back(note.id).content == "- milk\n- eggs\n- bread"


def test_a_later_change_by_the_user_can_be_undone_too(notes, monkeypatch):
    note = _new(notes, "Idea", "first")
    monkeypatch.setattr(module, "_ONE_SITTING", timedelta(0))
    notes.update(note.id, NoteUpdateRequest(content="second"))
    third = notes.update(note.id, NoteUpdateRequest(content="third"))
    assert [r.content for r in notes.revisions(note.id)] == ["second", "first"]
    assert notes.go_back(note.id, version=note.version).content == "first"
    assert third.version > note.version


def test_colour_and_pin_are_no_text_change(notes):
    note = _new(notes, "Idea", "text")
    changed = notes.update(note.id, NoteUpdateRequest(pinned=True, color="blue"), ASSISTANT)
    assert changed.updated_at == note.updated_at and changed.version == note.version + 1 and not notes.revisions(note.id)


def test_a_change_on_an_old_version_is_refused(notes):
    note = _new(notes, "Idea", "text")
    notes.append(note.id, "more", ASSISTANT)
    with pytest.raises(NoteConflict):
        notes.update(note.id, NoteUpdateRequest(content="mine", base_version=note.version))
    assert notes.get(note.id).content == "text\n\nmore"


def test_the_assistant_never_sees_a_private_note(notes):
    note = _new(notes, "Bank", "pin", private=True, tags=["money"])
    assert notes.get(note.id, ASSISTANT) is None and notes.list(by=ASSISTANT) == [] and notes.overview(ASSISTANT).active == 0
    assert notes.append(note.id, "x", ASSISTANT) is None and notes.move_to(note.id, NoteState.DELETED, ASSISTANT) is None
    assert notes.embed_changed() == 0 and notes._embedder.seen == []
    assert notes.overview().tags[0].name == "money"

    open_note = _new(notes, "Plan")
    with pytest.raises(ValueError, match="Only the user"):
        notes.update(open_note.id, NoteUpdateRequest(private=True), ASSISTANT)


def test_a_note_that_becomes_private_loses_its_vector(notes):
    note = _new(notes, "Rice recipe")
    assert notes.embed_changed() == 1
    notes.update(note.id, NoteUpdateRequest(private=True))
    assert notes._repo.vectors() == {}


def test_search_finds_words_first_and_then_meaning(notes):
    _new(notes, "Friday", "cooking for guests"), _new(notes, "Biryani"), _new(notes, "Car", "oil change")
    notes.embed_changed()
    assert [n.title for n in notes.list(text="biryani")] == ["Biryani", "Friday"]
    assert notes.embed_changed() == 0  # nothing changed, so nothing is sent again


def test_without_the_model_only_words_count(notes):
    _new(notes, "Biryani"), _new(notes, "Friday", "cooking")
    notes.embed_changed()
    notes._embedder.embed = lambda _t: [1.0] * 128
    assert [n.title for n in notes.list(text="biryani")] == ["Biryani"]


def test_trash_restore_and_purge(notes):
    note = _new(notes, "Old")
    with pytest.raises(ValueError, match="trash first"):
        notes.purge(note.id)
    notes.move_to(note.id, NoteState.DELETED)
    assert notes.list() == [] and notes.list(NoteState.DELETED)[0].id == note.id
    assert notes.move_to(note.id, NoteState.ACTIVE).state == NoteState.ACTIVE
    notes.move_to(note.id, NoteState.DELETED)
    assert notes.purge(note.id) and notes.get(note.id) is None


def test_notebooks_can_be_renamed_and_merged(notes):
    _new(notes, "a", notebook="Wrk"), _new(notes, "b", notebook="Work")
    assert notes.rename_notebook("wrk", " Work ") == 1
    assert [(b.name, b.count) for b in notes.overview().notebooks] == [("Work", 2)]


def test_the_routes(notes):
    client = TestClient(app)
    with patch.object(routes, "note_service", notes):
        note = client.post("/api/v1/notes", json={"title": "Plan", "content": "one"}).json()
        url = f"/api/v1/notes/{note['id']}"
        listed = client.get("/api/v1/notes", params={"q": "one"}).json()
        assert listed["total"] == 1 and "content" not in listed["items"][0]
        assert client.post(f"{url}/append", params={"by": "assistant"}, json={"text": "two"}).json()["content"] == "one\n\ntwo"
        assert client.patch(url, json={"content": "x", "base_version": 1}).status_code == 409
        assert client.get(f"{url}/revisions").json()["items"][0]["content"] == "one"
        assert client.post(f"{url}/undo").json()["content"] == "one"
        assert client.post(f"{url}/purge").status_code == 422
        assert client.delete(url).json()["state"] == "deleted"
        assert client.post(f"{url}/purge").json() == {"ok": True}
        assert client.get(url).status_code == 404
        assert client.post("/api/v1/notes", json={"title": "x", "tags": ["y" * 41]}).status_code == 422
        assert client.get("/api/v1/notes/overview").json()["active"] == 0


@pytest.mark.parametrize("before,added,expected", [
    ("- [ ] eggs\n- [x] milk", "bread", "- [ ] eggs\n- [x] milk\n- [ ] bread"),
    ("1. one\n2. two", "three", "1. one\n2. two\n3. three"),
    ("- a", "- b", "- a\n- b"),
    ("- a", "first line\nsecond line", "- a\n\nfirst line\nsecond line"),
    ("text", "more", "text\n\nmore"),
    ("", "- [ ] first", "- [ ] first"),
])
def test_what_the_assistant_adds_fits_the_note(notes, before, added, expected):
    note = _new(notes, "x", before)
    assert notes.append(note.id, added, ASSISTANT).content == expected


def test_what_the_user_adds_stays_as_it_is(notes):
    note = _new(notes, "x", "- [ ] eggs")
    assert notes.append(note.id, "bread").content == "- [ ] eggs\n\nbread"
