from typing import Callable, Optional

from fastapi import APIRouter, HTTPException, Query, status

from automation_service.domain.note_links import unlink_note
from automation_service.domain.notes import NoteConflict, note_service
from contracts.notes.models import (
    NoteAppendRequest,
    NoteAuthor,
    NotebookRenameRequest,
    NoteCreateRequest,
    NoteListResponse,
    NoteResponse,
    NoteRevisionsResponse,
    NoteState,
    NotesOverview,
    NoteSummary,
    NoteUpdateRequest,
)

router = APIRouter(prefix="/api/v1/notes", tags=["notes"])

# `by=assistant` hides private notes and keeps every change as its own step, so the user can undo it.
_BY = Query(default=NoteAuthor.USER, description="Who is reading or changing the notes")


def _run(work: Callable[[], Optional[NoteResponse]]) -> NoteResponse:
    try:
        note = work()
    except NoteConflict as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if not note:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This note does not exist.")
    return note


@router.post("", response_model=NoteResponse, status_code=status.HTTP_201_CREATED, summary="Write a new note")
def create_note(req: NoteCreateRequest, by: NoteAuthor = _BY) -> NoteResponse:
    return note_service.create(req, by)


@router.get("", response_model=NoteListResponse, summary="List or search notes")
def list_notes(
    state: NoteState = NoteState.ACTIVE,
    notebook: Optional[str] = None,
    tag: Optional[str] = None,
    q: Optional[str] = Query(default=None, max_length=300),
    by: NoteAuthor = _BY,
) -> NoteListResponse:
    notes = note_service.list(state, notebook=notebook, tag=tag, text=q, by=by)
    return NoteListResponse(items=[NoteSummary(**n.model_dump(exclude={"content"})) for n in notes], total=len(notes))


@router.get("/overview", response_model=NotesOverview, summary="Notebooks and tags with their number of notes")
def notes_overview(by: NoteAuthor = _BY) -> NotesOverview:
    return note_service.overview(by)


@router.post("/notebooks/rename", summary="Rename a notebook, or merge it into another one")
def rename_notebook(req: NotebookRenameRequest) -> dict:
    try:
        return {"changed": note_service.rename_notebook(req.name, req.new_name)}
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/{note_id}", response_model=NoteResponse, summary="Read one note")
def get_note(note_id: str, by: NoteAuthor = _BY) -> NoteResponse:
    return _run(lambda: note_service.get(note_id, by))


@router.patch("/{note_id}", response_model=NoteResponse, summary="Change the fields that are sent")
def update_note(note_id: str, req: NoteUpdateRequest, by: NoteAuthor = _BY) -> NoteResponse:
    return _run(lambda: note_service.update(note_id, req, by))


@router.post("/{note_id}/append", response_model=NoteResponse, summary="Add text at the end")
def append_to_note(note_id: str, req: NoteAppendRequest, by: NoteAuthor = _BY) -> NoteResponse:
    return _run(lambda: note_service.append(note_id, req.text, by))


@router.post("/{note_id}/archive", response_model=NoteResponse, summary="Put a note aside")
def archive_note(note_id: str, by: NoteAuthor = _BY) -> NoteResponse:
    return _run(lambda: note_service.move_to(note_id, NoteState.ARCHIVED, by))


@router.post("/{note_id}/restore", response_model=NoteResponse, summary="Bring a note back from the trash or the archive")
def restore_note(note_id: str, by: NoteAuthor = _BY) -> NoteResponse:
    return _run(lambda: note_service.move_to(note_id, NoteState.ACTIVE, by))


@router.delete("/{note_id}", response_model=NoteResponse, summary="Move a note to the trash")
def delete_note(note_id: str, by: NoteAuthor = _BY) -> NoteResponse:
    return _run(lambda: note_service.move_to(note_id, NoteState.DELETED, by))


@router.post("/{note_id}/purge", summary="Delete a note in the trash for good")
def purge_note(note_id: str) -> dict:
    try:
        found = note_service.purge(note_id)
        if found:
            unlink_note(note_id)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if not found:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This note does not exist.")
    return {"ok": True}


@router.get("/{note_id}/revisions", response_model=NoteRevisionsResponse, summary="Earlier versions, newest first")
def list_revisions(note_id: str, by: NoteAuthor = _BY) -> NoteRevisionsResponse:
    _run(lambda: note_service.get(note_id, by))
    return NoteRevisionsResponse(items=note_service.revisions(note_id))


@router.post("/{note_id}/undo", response_model=NoteResponse, summary="Bring back the text before the last change, or a given version")
def undo_change(note_id: str, version: Optional[int] = None, by: NoteAuthor = _BY) -> NoteResponse:
    return _run(lambda: note_service.go_back(note_id, version, by))
