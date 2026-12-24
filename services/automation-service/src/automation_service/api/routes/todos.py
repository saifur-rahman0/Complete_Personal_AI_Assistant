from typing import Callable, Optional

from fastapi import APIRouter, HTTPException, Query, status

from automation_service.domain.note_links import check_note
from automation_service.domain.todos import todo_service
from contracts.todos.models import (
    TodoCreateRequest,
    TodoListResponse,
    TodoResponse,
    TodoStatus,
    TodoUpdateRequest,
)

router = APIRouter(prefix="/api/v1/todos", tags=["todos"])


def _run(todo_id: str, work: Callable[[], Optional[TodoResponse]]) -> TodoResponse:
    try:
        todo = work()
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if not todo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Task '{todo_id}' not found")
    return todo


@router.post("", response_model=TodoResponse, status_code=status.HTTP_201_CREATED, summary="Add a task")
def create_todo(req: TodoCreateRequest) -> TodoResponse:
    def create() -> TodoResponse:
        check_note(req.note_id)
        return todo_service.create(req)

    return _run("new", create)


@router.get("", response_model=TodoListResponse, summary="List tasks; deleted ones only with status=deleted")
def list_todos(
    status: Optional[TodoStatus] = Query(default=None),
    list_name: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None, max_length=200),
    note_id: Optional[str] = Query(default=None, max_length=64),
) -> TodoListResponse:
    items = todo_service.list(status, list_name, q, note_id)
    return TodoListResponse(items=items, total=len(items))


@router.get("/{todo_id}", response_model=TodoResponse, summary="Get one task")
def get_todo(todo_id: str) -> TodoResponse:
    return _run(todo_id, lambda: todo_service.get(todo_id))


@router.patch("/{todo_id}", response_model=TodoResponse, summary="Change the fields that are sent")
def update_todo(todo_id: str, req: TodoUpdateRequest) -> TodoResponse:
    def update() -> Optional[TodoResponse]:
        check_note(req.note_id)
        return todo_service.update(todo_id, req)

    return _run(todo_id, update)


@router.post("/{todo_id}/complete", response_model=TodoResponse, summary="Tick a task off")
def complete_todo(todo_id: str) -> TodoResponse:
    return _run(todo_id, lambda: todo_service.complete(todo_id))


@router.post("/{todo_id}/reopen", response_model=TodoResponse, summary="Open a finished task again")
def reopen_todo(todo_id: str) -> TodoResponse:
    return _run(todo_id, lambda: todo_service.reopen(todo_id))


@router.post("/{todo_id}/restore", response_model=TodoResponse, summary="Undo a deletion")
def restore_todo(todo_id: str) -> TodoResponse:
    return _run(todo_id, lambda: todo_service.restore(todo_id))


@router.delete("/{todo_id}", response_model=TodoResponse, summary="Move a task to the trash")
def delete_todo(todo_id: str) -> TodoResponse:
    return _run(todo_id, lambda: todo_service.delete(todo_id))
