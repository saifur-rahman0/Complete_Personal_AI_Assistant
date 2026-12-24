"""Reminders and the user's to-do list, both owned by automation-service."""

import json
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request, status
import httpx

from gateway.config import settings
from gateway.proxy import proxy_request

router = APIRouter(prefix="/api/v1", tags=["planner"])

_READ_TIMEOUT_S = 6.0
_WRITE_TIMEOUT_S = 5.0


async def _forward(request: Request, path: str, base_url: Optional[str] = None) -> Any:
    """Passes the call on and keeps the service's own status code, so the app can show the real reason."""
    is_read = request.method == "GET"
    raw = b"" if is_read else await request.body()
    try:
        body: Optional[Any] = json.loads(raw) if raw else None
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The request body is not valid JSON.")
    try:
        response = await proxy_request(
            base_url or settings.AUTOMATION_SERVICE_URL,
            request.method,
            f"/api/v1/{path}",
            params=dict(request.query_params),
            json_body=body,
            timeout=_READ_TIMEOUT_S if is_read else _WRITE_TIMEOUT_S,
            retries=2 if is_read else 0,  # a repeated write could add the same item twice
        )
    except httpx.HTTPError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"The service did not answer: {e}")
    if response.status_code == status.HTTP_204_NO_CONTENT:
        return {"ok": True}
    data = response.json()
    if response.status_code >= 400:
        detail = data.get("detail", data) if isinstance(data, dict) else data
        raise HTTPException(status_code=response.status_code, detail=detail)
    return data


@router.get("/reminders", summary="List reminders")
@router.post("/reminders", summary="Schedule a reminder", status_code=status.HTTP_201_CREATED)
async def reminders(request: Request):
    return await _forward(request, "reminders")


@router.get("/todos", summary="List tasks")
@router.post("/todos", summary="Add a task", status_code=status.HTTP_201_CREATED)
async def todos(request: Request):
    return await _forward(request, "todos")


@router.get("/reminders/due", summary="List due reminders")
async def list_due_reminders(request: Request):
    return await _forward(request, "reminders/due")


@router.api_route("/reminders/{item_id}", methods=["GET", "PATCH", "DELETE"], summary="Read, change or delete a reminder")
async def one_reminder(item_id: str, request: Request):
    return await _forward(request, f"reminders/{_safe_id(item_id)}")


@router.api_route("/todos/{item_id}", methods=["GET", "PATCH", "DELETE"], summary="Read, change or delete a task")
async def one_todo(item_id: str, request: Request):
    return await _forward(request, f"todos/{_safe_id(item_id)}")


@router.post("/reminders/{item_id}/{action}", summary="dismiss | snooze | restore")
async def reminder_action(item_id: str, action: str, request: Request):
    return await _forward(request, f"reminders/{_safe_id(item_id)}/{_known(action, 'dismiss', 'snooze', 'restore')}")


@router.post("/todos/{item_id}/{action}", summary="complete | reopen | restore")
async def todo_action(item_id: str, action: str, request: Request):
    return await _forward(request, f"todos/{_safe_id(item_id)}/{_known(action, 'complete', 'reopen', 'restore')}")


def _safe_id(item_id: str) -> str:
    if not item_id.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown item")
    return item_id


def _known(action: str, *allowed: str) -> str:
    if action not in allowed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown action '{action}'")
    return action
