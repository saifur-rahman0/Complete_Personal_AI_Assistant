import asyncio
from typing import Optional
from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from contracts.tasks.models import (
    TaskCreateRequest,
    TaskListResponse,
    TaskResponse,
    TaskStatus,
    TaskUpdateRequest,
)
from task_service.notifier import task_notifier
from task_service.schemas.errors import ErrorResponse
from task_service.services.task_service import task_service

router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])


@router.websocket("/ws")
async def task_events_ws(websocket: WebSocket) -> None:
    """Push channel waking device agents immediately when a new task arrives without polling."""
    await websocket.accept()
    loop = asyncio.get_running_loop()
    task_notifier.register(websocket, loop)
    try:
        pending = task_service.list_tasks(status=TaskStatus.PENDING)
        await websocket.send_json({
            "type": "task_available" if pending.total > 0 else "connected",
            "pending_count": pending.total,
        })
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        task_notifier.unregister(websocket)


@router.post(
    "",
    response_model=TaskResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new task",
)
def create_task(req: TaskCreateRequest) -> TaskResponse:
    return task_service.create_task(req)


@router.get(
    "",
    response_model=TaskListResponse,
    summary="List all tasks with optional status filter",
)
def list_tasks(status: Optional[TaskStatus] = Query(default=None)) -> TaskListResponse:
    return task_service.list_tasks(status=status)


@router.get(
    "/{task_id}",
    response_model=TaskResponse,
    responses={404: {"model": ErrorResponse}},
    summary="Get task by ID",
)
def get_task(task_id: str) -> TaskResponse:
    task = task_service.get_task(task_id)
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task '{task_id}' not found",
        )
    return task


@router.patch(
    "/{task_id}",
    response_model=TaskResponse,
    responses={404: {"model": ErrorResponse}},
    summary="Update task status, priority, progress, or outcomes",
)
def update_task(task_id: str, req: TaskUpdateRequest) -> TaskResponse:
    task = task_service.update_task(task_id, req)
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task '{task_id}' not found",
        )
    return task


@router.post(
    "/{task_id}/cancel",
    response_model=TaskResponse,
    responses={404: {"model": ErrorResponse}},
    summary="Cancel a queued or active task",
)
def cancel_task(task_id: str) -> TaskResponse:
    task = task_service.cancel_task(task_id)
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task '{task_id}' not found",
        )
    return task


@router.post(
    "/jobs/{job_id}/cancel",
    response_model=TaskListResponse,
    summary="Cancel all unfinished tasks of one agent job",
)
def cancel_job(job_id: str) -> TaskListResponse:
    return task_service.cancel_job(job_id)


@router.delete(
    "/{task_id}",
    summary="Delete a task from the queue/history",
)
def delete_task(task_id: str):
    if not task_service.delete_task(task_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task '{task_id}' not found",
        )
    return {"deleted": task_id}
