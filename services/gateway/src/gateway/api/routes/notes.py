"""The user's notes, owned by automation-service."""

from fastapi import APIRouter, Request, status

from gateway.api.routes.reminders import _forward, _known, _safe_id

router = APIRouter(prefix="/api/v1/notes", tags=["notes"])


@router.get("", summary="List or search notes")
@router.post("", summary="Write a new note", status_code=status.HTTP_201_CREATED)
async def notes(request: Request):
    return await _forward(request, "notes")


@router.get("/overview", summary="Notebooks and tags with their number of notes")
async def overview(request: Request):
    return await _forward(request, "notes/overview")


@router.post("/notebooks/rename", summary="Rename a notebook")
async def rename_notebook(request: Request):
    return await _forward(request, "notes/notebooks/rename")


@router.api_route("/{item_id}", methods=["GET", "PATCH", "DELETE"], summary="Read, change or delete a note")
async def one_note(item_id: str, request: Request):
    return await _forward(request, f"notes/{_safe_id(item_id)}")


@router.get("/{item_id}/revisions", summary="Earlier versions of a note")
async def revisions(item_id: str, request: Request):
    return await _forward(request, f"notes/{_safe_id(item_id)}/revisions")


@router.post("/{item_id}/{action}", summary="append | archive | restore | undo | purge")
async def note_action(item_id: str, action: str, request: Request):
    return await _forward(request, f"notes/{_safe_id(item_id)}/{_known(action, 'append', 'archive', 'restore', 'undo', 'purge')}")
