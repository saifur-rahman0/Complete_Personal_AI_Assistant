"""MCP Hub tools for Job Applications, multi-phase Date Ranges, Unified Calendar & Google Calendar sync.

Strictly delegates to automation-service over HTTP (`planner_tools.service_call`) with zero DB coupling.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional

from pydantic import BaseModel, Field

from mcp_core.server import MCPNamespaceServer
from mcp_hub import planner_tools
from mcp_hub.config import settings


def _call(
    method: str,
    path: str,
    *,
    prefix: str = "/api/v1/timeline",
    params: Optional[Dict[str, Any]] = None,
    body: Optional[Dict[str, Any]] = None,
    correlation_id: Optional[str] = None,
    timeout: float = 15.0,
) -> Any:
    cleaned = {k: v for k, v in (params or {}).items() if v is not None}
    return planner_tools.service_call(
        settings.AUTOMATION_SERVICE_URL,
        method,
        f"{prefix}{path}",
        params=cleaned or None,
        body=body,
        correlation_id=correlation_id,
        timeout=timeout,
    )


class EmptyArgs(BaseModel):
    pass


class ListItemsArgs(BaseModel):
    kind: Optional[str] = Field(default=None, description="job_application | exam | project | trip | subscription | other")
    status: Optional[str] = None
    phase_type: Optional[str] = None
    q: Optional[str] = None


class CreateItemArgs(BaseModel):
    kind: str = "job_application"
    title: str
    organization: str = ""
    url: str = ""
    location: str = ""
    initial_phase_type: Optional[str] = None
    initial_phase_start_at: Optional[str] = None
    initial_phase_end_at: Optional[str] = None
    initial_phase_all_day: bool = True
    metadata: Dict[str, Any] = Field(default_factory=dict)


class UpdateItemArgs(BaseModel):
    item_id: str
    title: Optional[str] = None
    organization: Optional[str] = None
    overall_status: Optional[str] = None
    location: Optional[str] = None
    url: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class ItemIdArgs(BaseModel):
    item_id: str


class AddPhaseArgs(BaseModel):
    item_id: str
    phase_type: str
    title: str = ""
    start_at: str
    end_at: Optional[str] = None
    all_day: bool = False
    location_or_link: str = ""
    outcome_note: str = ""
    create_prep_reminder_hours_before: Optional[int] = None


class AdvancePhaseArgs(BaseModel):
    item_id: str
    to_phase_type: str
    title: Optional[str] = None
    start_at: Optional[str] = None
    end_at: Optional[str] = None
    all_day: bool = False
    location_or_link: str = ""
    outcome_note: str = ""
    create_prep_reminder_hours_before: Optional[int] = None


class DeadlinesArgs(BaseModel):
    days: int = Field(default=7, ge=1, le=90)
    sources: Optional[str] = None


class UnifiedCalendarArgs(BaseModel):
    start: Optional[str] = None
    end: Optional[str] = None
    sources: Optional[str] = None
    include_completed_movies: bool = False


class MetricsArgs(BaseModel):
    kind: Optional[str] = "job_application"


class FreeBusyArgs(BaseModel):
    start: str
    end: str


def _list_items(a: ListItemsArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    items = _call("GET", "/items", params=a.model_dump(), correlation_id=correlation_id)
    if not items:
        return {"message": "No tracked items matched.", "items": []}
    lines = [
        f"- {i.get('id')}: {i.get('organization') + ' — ' if i.get('organization') else ''}{i.get('title')} "
        f"[{i.get('current_phase_label') or i.get('current_phase_type') or 'no phase'}]"
        for i in items[:15]
    ]
    return {"message": f"Found {len(items)} tracked item(s):\n" + "\n".join(lines), "items": items}


def _create_item(a: CreateItemArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    body = {k: v for k, v in a.model_dump().items() if v is not None}
    res = _call("POST", "/items", body=body, correlation_id=correlation_id)
    return {"message": f"Created '{res.get('title')}' (id={res.get('id')}).", **res}


def _update_item(a: UpdateItemArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    body = {k: v for k, v in a.model_dump().items() if k != "item_id" and v is not None}
    res = _call("PATCH", f"/items/{a.item_id}", body=body, correlation_id=correlation_id)
    return {"message": f"Updated '{res.get('title')}'.", **res}


def _delete_item(a: ItemIdArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    _call("DELETE", f"/items/{a.item_id}", correlation_id=correlation_id)
    return {"message": f"Deleted tracked item '{a.item_id}'.", "ok": True}


def _add_phase(a: AddPhaseArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    body = {k: v for k, v in a.model_dump().items() if k != "item_id" and v is not None}
    res = _call("POST", f"/items/{a.item_id}/phases", body=body, correlation_id=correlation_id)
    return {"message": f"Added phase '{res.get('phase_label') or a.phase_type}'.", **res}


def _advance_phase(a: AdvancePhaseArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    body = {k: v for k, v in a.model_dump().items() if k != "item_id" and v is not None}
    res = _call("POST", f"/items/{a.item_id}/advance", body=body, correlation_id=correlation_id)
    msg = f"Moved '{res.get('title')}' to '{res.get('current_phase_label') or a.to_phase_type}'."
    if a.create_prep_reminder_hours_before:
        msg += f" Prep reminder scheduled {a.create_prep_reminder_hours_before}h before."
    return {"message": msg, **res}


def _get_calendar(a: UnifiedCalendarArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    start = a.start or now.isoformat()
    end = a.end or (now + timedelta(days=7)).isoformat()
    res = _call(
        "GET",
        "/calendar",
        params={
            "start": start,
            "end": end,
            "sources": a.sources,
            "include_completed_movies": a.include_completed_movies,
        },
        correlation_id=correlation_id,
    )
    items = res.get("items") or []
    if not items:
        return {"message": "Nothing scheduled in that window.", **res}
    lines = [
        f"- [{ev.get('source')}] {ev.get('title')} ({str(ev.get('start_at') or '')[:10]})"
        + (f" — {ev['subtitle']}" if ev.get("subtitle") else "")
        for ev in items[:20]
    ]
    return {"message": f"{len(items)} calendar event(s):\n" + "\n".join(lines), **res}


def _list_deadlines(a: DeadlinesArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    return _get_calendar(
        UnifiedCalendarArgs(
            start=(now - timedelta(days=1)).isoformat(),
            end=(now + timedelta(days=a.days)).isoformat(),
            sources=a.sources,
        ),
        correlation_id=correlation_id,
    )


def _get_metrics(a: MetricsArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("GET", "/metrics", params={"kind": a.kind}, correlation_id=correlation_id)
    msg = (
        f"Active: {res.get('total_active', 0)}, Interviews (7d): {res.get('interviews_this_week', 0)}, "
        f"Deadlines (7d): {res.get('deadlines_next_7d', 0)}, Offers: {res.get('offers', 0)}, "
        f"Overdue: {res.get('overdue_count', 0)}."
    )
    return {"message": msg, **res}


def _free_busy(a: FreeBusyArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call(
        "GET",
        "/free-busy",
        prefix="/api/v1/calendar",
        params={"start": a.start, "end": a.end},
        correlation_id=correlation_id,
    )
    busy = res.get("busy") or []
    if not busy:
        return {"message": "You are completely free during that window on Google Calendar.", **res}
    lines = [f"- Busy {b['start_at'][:16]} -> {b['end_at'][:16]} ({b['calendar_id']})" for b in busy[:15]]
    return {"message": f"{len(busy)} busy slot(s):\n" + "\n".join(lines), **res}


def _sync_google(_a: EmptyArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call(
        "POST",
        "/google/sync",
        prefix="/api/v1/calendar",
        correlation_id=correlation_id,
        timeout=30.0,
    )
    msg = f"Google Calendar synced: pushed {res.get('pushed', 0)}, pulled {res.get('pulled', 0)}, applied {res.get('applied_local', 0)}."
    return {"message": msg, **res}


def register_timeline_tools(server: MCPNamespaceServer) -> None:
    def tool(name: str, desc: str, fn: Callable[..., Dict[str, Any]], args_model: Any = EmptyArgs, mutates: bool = False) -> None:
        server.register_tool(
            name=name,
            description=desc,
            args_model=args_model,
            handler=fn,
            read_only=not mutates,
        )

    tool("list_tracked_items", "List job applications, exams, projects, or trips with their current phase & deadlines.", _list_items, args_model=ListItemsArgs)
    tool("create_tracked_item", "Create a new job application, exam, project, or trip with an optional initial dated phase.", _create_item, args_model=CreateItemArgs, mutates=True)
    tool("update_tracked_item", "Edit an existing tracked item (title, company, status, salary/CV metadata).", _update_item, args_model=UpdateItemArgs, mutates=True)
    tool("delete_tracked_item", "Delete a tracked item and all its phases.", _delete_item, args_model=ItemIdArgs, mutates=True)
    tool("add_phase", "Add a start->end phase (e.g. Assessment, Interview) to a tracked item with optional prep reminder.", _add_phase, args_model=AddPhaseArgs, mutates=True)
    tool("advance_phase", "Close the current active phase and move a job application/item to the next phase (with optional prep reminder).", _advance_phase, args_model=AdvancePhaseArgs, mutates=True)
    tool("list_deadlines", "List upcoming deadlines, interviews, movie releases, reminders, and queued tasks in the next N days.", _list_deadlines, args_model=DeadlinesArgs)
    tool("get_unified_calendar", "Query the Unified Calendar across job phases, movies, seasons, reminders, to-dos, task queue, and Google Calendar.", _get_calendar, args_model=UnifiedCalendarArgs)
    tool("get_timeline_metrics", "Get pipeline funnel metrics, response rate, overdue count, and upcoming interviews.", _get_metrics, args_model=MetricsArgs)
    tool("check_free_busy", "Check Google Calendar busy/free slots across Primary and AI Workforce calendars.", _free_busy, args_model=FreeBusyArgs)
    tool("sync_google_calendar", "Trigger an immediate two-way Google Calendar sync (pull inbox first, push outbox second).", _sync_google, mutates=True)
