"""Single model tool for Job Applications, multi-phase Date Ranges, Unified Calendar & Google Calendar.

Work runs through MCP Hub's isolated `timeline` namespace (`/mcp/timeline`).
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional

from decision_router.config import settings
from mcp_core import MCPClientHub

MANAGE_TIMELINE = "manage_timeline"

_OPERATIONS: Dict[str, tuple[str, Dict[str, str]]] = {
    "list": ("list_tracked_items", {"kind": "kind", "status": "status", "phase_type": "phase_type", "query": "q"}),
    "create": (
        "create_tracked_item",
        {
            "kind": "kind",
            "title": "title",
            "organization": "organization",
            "url": "url",
            "location": "location",
            "phase_type": "initial_phase_type",
            "start_at": "initial_phase_start_at",
            "end_at": "initial_phase_end_at",
            "all_day": "initial_phase_all_day",
            "metadata": "metadata",
        },
    ),
    "update": (
        "update_tracked_item",
        {
            "item_id": "item_id",
            "title": "title",
            "organization": "organization",
            "status": "overall_status",
            "location": "location",
            "url": "url",
            "metadata": "metadata",
        },
    ),
    "delete": ("delete_tracked_item", {"item_id": "item_id"}),
    "add_phase": (
        "add_phase",
        {
            "item_id": "item_id",
            "phase_type": "phase_type",
            "title": "title",
            "start_at": "start_at",
            "end_at": "end_at",
            "all_day": "all_day",
            "location": "location_or_link",
            "notes": "outcome_note",
            "prep_reminder_hours": "create_prep_reminder_hours_before",
        },
    ),
    "advance_phase": (
        "advance_phase",
        {
            "item_id": "item_id",
            "phase_type": "to_phase_type",
            "title": "title",
            "start_at": "start_at",
            "end_at": "end_at",
            "all_day": "all_day",
            "location": "location_or_link",
            "notes": "outcome_note",
            "prep_reminder_hours": "create_prep_reminder_hours_before",
        },
    ),
    "deadlines": ("list_deadlines", {"days": "days", "sources": "sources"}),
    "calendar": (
        "get_unified_calendar",
        {"start": "start", "end": "end", "sources": "sources", "include_completed_movies": "include_completed_movies"},
    ),
    "metrics": ("get_timeline_metrics", {"kind": "kind"}),
    "free_busy": ("check_free_busy", {"start": "start", "end": "end"}),
    "sync_google": ("sync_google_calendar", {}),
}

_READING = {"list", "deadlines", "calendar", "metrics", "free_busy"}

MANAGE_TIMELINE_TOOL: Dict[str, Any] = {
    "name": MANAGE_TIMELINE,
    "description": (
        "Manage the user's Calendar, Job Application Pipeline (with phases & date ranges), Exams/Projects/Trips, "
        "Unified Calendar (jobs, movie releases, reminders, to-dos, agent tasks, Google Calendar), "
        "funnel metrics, Google Calendar free/busy checks, and two-way Google sync."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "operation": {"type": "STRING", "description": " | ".join(_OPERATIONS)},
            "item_id": {"type": "STRING", "description": "Tracked item id (call list first if unknown)."},
            "kind": {"type": "STRING", "description": "job_application | exam | project | trip | subscription | other"},
            "title": {"type": "STRING"},
            "organization": {"type": "STRING", "description": "Company or organization."},
            "phase_type": {"type": "STRING", "description": "e.g. wishlist | applied | assessment | tech_interview | hr_interview | offer | rejected"},
            "status": {"type": "STRING"},
            "query": {"type": "STRING"},
            "location": {"type": "STRING", "description": "Location or meeting link."},
            "url": {"type": "STRING"},
            "notes": {"type": "STRING"},
            "start_at": {"type": "STRING", "description": "ISO 8601 start date/time."},
            "end_at": {"type": "STRING", "description": "ISO 8601 end date/time."},
            "start": {"type": "STRING", "description": "Calendar/free-busy window start ISO 8601."},
            "end": {"type": "STRING", "description": "Calendar/free-busy window end ISO 8601."},
            "all_day": {"type": "BOOLEAN"},
            "days": {"type": "INTEGER", "description": "Days ahead for deadlines (default 7)."},
            "sources": {"type": "STRING", "description": "Comma-separated sources: job_phase,movie_release,season_release,entertainment_reminder,reminder,todo,agent_task,google_event"},
            "include_completed_movies": {"type": "BOOLEAN"},
            "prep_reminder_hours": {"type": "INTEGER", "description": "Optional prep reminder N hours before phase start (e.g. 24)."},
            "metadata": {"type": "OBJECT"},
        },
        "required": ["operation"],
    },
}

_TOPIC = re.compile(
    r"\b(?:job\s+application|interview|deadline|calendar|google\s+calendar|free\s*busy|free\s+slot|kanban|gantt|phase)\b|ইন্টারভিউ|চাকরি|অ্যাপ্লিকেশন|ক্যালেন্ডার|ডেডলাইন|ফ্রি\s*স্লট",
    re.IGNORECASE,
)


def is_timeline_request(prompt: str) -> bool:
    return bool(_TOPIC.search(prompt))


def build_timeline_call(args: Dict[str, Any]) -> tuple[str, Dict[str, Any]]:
    op = str(args.get("operation") or "").strip().lower()
    if op not in _OPERATIONS:
        raise ValueError(f"Unknown timeline operation '{op}'. Use one of: {', '.join(_OPERATIONS)}")
    tool, fields = _OPERATIONS[op]
    out: Dict[str, Any] = {}
    for src_key, dst_key in fields.items():
        val = args.get(src_key)
        if val is None or val == "":
            continue
        out[dst_key] = val
    return tool, out


def run_timeline(args: Dict[str, Any], call_tool: Optional[Callable[..., Any]] = None) -> Dict[str, Any]:
    try:
        tool, tool_args = build_timeline_call(args)
        timeout = 30.0 if tool == "sync_google_calendar" else 15.0
        call = call_tool or MCPClientHub(hub_base_url=settings.MCP_HUB_URL, timeout_s=timeout).call_tool
        result = call("timeline", tool, tool_args, allowed_namespaces={"timeline"})
    except Exception as e:
        return {"ok": False, "message": f"Calendar tool failed: {str(e)[:400]}"}
    if not result.ok:
        return {"ok": False, "message": f"Calendar tool failed: {(result.error or result.text)[:600]}"}
    return {"ok": True, "message": result.text}


def timeline_title(args: Dict[str, Any]) -> str:
    subject = str(args.get("title") or args.get("organization") or args.get("item_id") or "").strip()
    op = str(args.get("operation") or "calendar").replace("_", " ")
    return f"Calendar: {op} {subject}".strip()


def is_reading_timeline(args: Dict[str, Any]) -> bool:
    return str(args.get("operation") or "").strip().lower() in _READING


TIMELINE_VOICE_RULES: List[str] = [
    "- CALENDAR & JOB PIPELINE RULE: Use `manage_timeline` for job applications, multi-phase date ranges, interviews, deadlines, the Unified Calendar (jobs, movie releases, reminders, to-dos, agent queue, Google Calendar), free/busy checks, and Google Calendar sync. "
    "When asked to move a job application to a new phase (e.g. 'Pathao-er applicationটা Technical Interview phase-e move koro'), call `operation='list'` first if you don't know `item_id`, then `operation='advance_phase'` (and pass `prep_reminder_hours=24` if they want a prep reminder). "
    "When asked what's coming up ('Agami shoptah-er deadline / interview / movie release'), call `operation='deadlines'` or `operation='calendar'`. "
    "For Google Calendar availability ('free slot ase kina'), call `operation='free_busy'`. NEVER guess dates or claim something was synced without calling the tool.\n",
]
