"""MCP tools for the user's own reminders and to-do list, and for steering tasks the agents work on."""

from __future__ import annotations

from datetime import datetime
import re
from typing import Annotated, Any, Callable, Dict, List, Literal, Optional

import httpx
from pydantic import AfterValidator, BaseModel, Field

from core_security.http_tls import shared_ssl_context
from mcp_core.server import MCPNamespaceServer
from mcp_hub.config import settings

_ITEM_HELP = "Its id, or words from its title"
_TIME_HELP = "ISO-8601 with offset, e.g. 2026-12-24T20:51:00+06:00"
_NOTE_HELP = "The note it belongs to: words from the note's title, or its id. 'none' removes the link"
_TIMEOUT_S = 6.0
_MAX_LISTED = 25


# A time without an offset means the clock of this computer, not UTC.
LocalTime = Annotated[datetime, AfterValidator(lambda t: t if t.tzinfo else t.astimezone())]


class RepeatArgs(BaseModel):
    frequency: Literal["hourly", "daily", "weekdays", "weekly", "monthly", "yearly"]
    interval: int = Field(default=1, ge=1, le=99)
    weekdays: List[int] = Field(default_factory=list, description="Only for weekly: 0 = Monday to 6 = Sunday")
    until: Optional[LocalTime] = None


class CreateReminderArgs(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    trigger_at: LocalTime = Field(..., description=_TIME_HELP)
    description: Optional[str] = None
    repeat: Optional[RepeatArgs] = None
    note: Optional[str] = Field(default=None, max_length=200, description=_NOTE_HELP)
    target_device: Literal["windows", "android", "any"] = "any"


class ItemArgs(BaseModel):
    item: str = Field(..., min_length=1, description=_ITEM_HELP)


class UpdateReminderArgs(ItemArgs):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    trigger_at: Optional[LocalTime] = Field(default=None, description=_TIME_HELP)
    repeat: Optional[RepeatArgs] = Field(default=None, description="null stops the repetition")
    note: Optional[str] = Field(default=None, max_length=200, description=_NOTE_HELP)


class SnoozeArgs(ItemArgs):
    minutes: int = Field(default=10, ge=1, le=43_200)


class ListRemindersArgs(BaseModel):
    include_finished: bool = False


class DismissReminderArgs(BaseModel):
    reminder_id: str = Field(..., min_length=1, description=_ITEM_HELP)


class ListTodosArgs(BaseModel):
    status: Literal["open", "done", "deleted"] = "open"
    list_name: Optional[str] = None
    text: Optional[str] = Field(default=None, description="Only tasks that contain this text")


class _TodoFields(BaseModel):
    notes: Optional[str] = None
    priority: Optional[Literal["low", "normal", "high", "urgent"]] = None
    list_name: Optional[str] = Field(default=None, max_length=40, description="For example Work, Home or Shopping")
    due_at: Optional[LocalTime] = Field(default=None, description=_TIME_HELP)
    all_day: Optional[bool] = Field(default=None, description="True when the user gave only a date")
    remind_at: Optional[LocalTime] = Field(default=None, description=f"Also ring at this time. {_TIME_HELP}")
    repeat: Optional[RepeatArgs] = Field(default=None, description="Needs due_at")
    subtasks: Optional[List[str]] = Field(default=None, description="Titles of the steps; replaces the present steps")
    note: Optional[str] = Field(default=None, max_length=200, description=_NOTE_HELP)


class CreateTodoArgs(_TodoFields):
    title: str = Field(..., min_length=1, max_length=200)


class UpdateTodoArgs(_TodoFields, ItemArgs):
    """Only the fields that are sent change. Null clears due_at, remind_at or repeat."""

    title: Optional[str] = Field(default=None, min_length=1, max_length=200)


class SubtaskArgs(ItemArgs):
    subtask: str = Field(..., min_length=1, description="Words from the step's title")
    done: bool = True


class AgentTaskArgs(BaseModel):
    task_id: str = Field(..., pattern=r"^[A-Za-z0-9_-]+$")


class PrioritizeTaskArgs(AgentTaskArgs):
    priority: Literal["low", "normal", "high", "critical"]


def service_call(
    method: str,
    path: str,
    body: Optional[Dict[str, Any]] = None,
    *,
    params: Optional[Dict[str, Any]] = None,
    base_url: Optional[str] = None,
    correlation_id: Optional[str] = None,
    timeout: float = _TIMEOUT_S,
) -> Any:
    """Calls the automation-service (or another one). An error becomes a ValueError with the reason the service gave."""
    headers = {"X-Correlation-ID": correlation_id} if correlation_id else {}
    base = (base_url or settings.AUTOMATION_SERVICE_URL).rstrip("/")
    with httpx.Client(verify=shared_ssl_context(), base_url=base, timeout=timeout, trust_env=False) as client:
        response = client.request(method, path, json=body, params=params, headers=headers)
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = None
        raise ValueError(str(detail or f"The service answered with status {response.status_code}."))
    return response.json() if response.content else {}


def find_item(items: List[Dict[str, Any]], wanted: str) -> Dict[str, Any]:
    """Picks the one item that is meant. Raises with the candidates when that is not clear."""
    exact = [i for i in items if i["id"] == wanted]
    if exact:
        return exact[0]
    words = re.findall(r"[\w\u0980-\u09FF]+", wanted.lower())
    low = wanted.strip().lower()
    for matches in (
        [i for i in items if i["title"].strip().lower() == low],
        [i for i in items if low in i["title"].lower()],
        [i for i in items if words and all(w in i["title"].lower() for w in words)],
    ):
        if len(matches) == 1:
            return matches[0]
        if matches:
            names = "; ".join(f"{i['title']} (id {i['id']}, {_when(i)})" for i in matches[:6])
            raise ValueError(f"Several items match '{wanted}'. Ask which one is meant: {names}")
    names = "; ".join(i["title"] for i in items[:8]) or "the list is empty"
    raise ValueError(f"Nothing matches '{wanted}'. Present items: {names}")


def _local(value: Optional[str], all_day: bool = False) -> str:
    if not value:
        return ""
    moment = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone()
    return moment.strftime("%a %d %b %Y" if all_day else "%a %d %b %Y, %I:%M %p")


def _when(item: Dict[str, Any]) -> str:
    return _local(item.get("trigger_at") or item.get("due_at"), bool(item.get("all_day"))) or ("no due date" if item.get("remind_at") else "no date")


def _line(item: Dict[str, Any]) -> str:
    parts = [item["title"], _when(item), item["status"]]
    if item.get("remind_at"):
        parts.append(f"reminds {_local(item['remind_at'])}")
    if item.get("repeat"):
        every = int(item["repeat"].get("interval") or 1)
        parts.append(f"repeats {item['repeat']['frequency']}" + (f" (interval {every})" if every > 1 else ""))
    if item.get("priority") not in (None, "normal"):
        parts.append(f"{item['priority']} priority")
    if item.get("list_name") not in (None, "Inbox"):
        parts.append(f"list {item['list_name']}")
    if item.get("subtasks"):
        parts.append(f"steps {sum(s['done'] for s in item['subtasks'])}/{len(item['subtasks'])}")
    if item.get("note_id"):
        parts.append(f"note: {item.get('note_title') or 'linked'}")
    return " | ".join(parts)


def _with_note_titles(items: List[Dict[str, Any]], correlation_id: Optional[str]) -> List[Dict[str, Any]]:
    if not any(i.get("note_id") for i in items):
        return items
    notes = service_call("GET", "/api/v1/notes", params={"by": "assistant"}, correlation_id=correlation_id)["items"]
    titles = {n["id"]: n["title"] or "Untitled" for n in notes}
    return [{**i, "note_title": titles.get(i["note_id"], "a note that is private or put away")} if i.get("note_id") else i for i in items]


def _listing(name: str, items: List[Dict[str, Any]], correlation_id: Optional[str] = None) -> Dict[str, Any]:
    items = _with_note_titles(items, correlation_id)
    lines = [f"- {_line(i)} (id {i['id']})" for i in items[:_MAX_LISTED]]
    more = f"\n…and {len(items) - _MAX_LISTED} more" if len(items) > _MAX_LISTED else ""
    text = f"{len(items)} {name}\n" + "\n".join(lines) + more
    return {"message": text.strip(), "total": len(items), "items": items[:_MAX_LISTED]}


def _done(verb: str, item: Dict[str, Any]) -> Dict[str, Any]:
    return {"message": f"{verb}: {_line(item)}", "item": item}


def _reminders(correlation_id: Optional[str], *statuses: str) -> List[Dict[str, Any]]:
    found = service_call("GET", "/api/v1/reminders", correlation_id=correlation_id)["items"]
    return [r for r in found if not statuses or r["status"] in statuses]


def _todos(correlation_id: Optional[str], **params: Any) -> List[Dict[str, Any]]:
    return service_call("GET", "/api/v1/todos", params={k: v for k, v in params.items() if v}, correlation_id=correlation_id)["items"]


def _sent(args: BaseModel, *leave_out: str, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    body = args.model_dump(mode="json", exclude_unset=True, exclude=set(leave_out))
    wanted = str(body.pop("note", None) or "").strip()
    if wanted:
        from mcp_hub.note_tools import find_note  # it builds on this module

        body["note_id"] = None if wanted.lower() == "none" else find_note(wanted, "active", correlation_id)["id"]
    if body.get("subtasks") is not None:
        body["subtasks"] = [{"title": title} for title in body["subtasks"]]
    return body


def _on_reminder(
    verb: str, method: str, suffix: str = "", *, statuses: tuple = ("pending", "due"), body: Callable[[Any, Optional[str]], Any] = lambda _a, _c: None
) -> Callable[..., Dict[str, Any]]:
    def run(a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
        wanted = a.reminder_id if isinstance(a, DismissReminderArgs) else a.item
        found = find_item(_reminders(correlation_id, *statuses), wanted)
        path = f"/api/v1/reminders/{found['id']}"
        result = service_call(method, path + suffix, body(a, correlation_id), correlation_id=correlation_id)
        return _done(verb, result or {**found, "status": "cancelled"})

    return run


def _on_todo(
    verb: str, method: str, suffix: str = "", *, status: str = "open", body: Callable[[Any, Optional[str]], Any] = lambda _a, _c: None
) -> Callable[..., Dict[str, Any]]:
    def run(a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
        found = find_item(_todos(correlation_id, status=status), a.item)
        return _done(verb, service_call(method, f"/api/v1/todos/{found['id']}{suffix}", body(a, correlation_id), correlation_id=correlation_id))

    return run


def _create_reminder(a: CreateReminderArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    return _done("Reminder set", service_call("POST", "/api/v1/reminders", _sent(a, correlation_id=correlation_id), correlation_id=correlation_id))


def _list_reminders(a: ListRemindersArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    statuses = ("pending", "due", "delivered", "dismissed") if a.include_finished else ("pending", "due")
    return _listing("reminder(s)", _reminders(correlation_id, *statuses), correlation_id)


def _create_todo(a: CreateTodoArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    body = {k: v for k, v in _sent(a, correlation_id=correlation_id).items() if v is not None}
    return _done("Task added", service_call("POST", "/api/v1/todos", body, correlation_id=correlation_id))


def _list_todos(a: ListTodosArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    return _listing(f"{a.status} task(s)", _todos(correlation_id, status=a.status, list_name=a.list_name, q=a.text), correlation_id)


def _set_subtask(a: SubtaskArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    todo = find_item(_todos(correlation_id, status="open"), a.item)
    step = find_item([{**s, "status": ""} for s in todo["subtasks"]], a.subtask)
    subtasks = [{**s, "done": a.done} if s["id"] == step["id"] else s for s in todo["subtasks"]]
    saved = service_call("PATCH", f"/api/v1/todos/{todo['id']}", {"subtasks": subtasks}, correlation_id=correlation_id)
    return _done(f"Step '{step['title']}' {'done' if a.done else 'open'}", saved)


def _agent_task(a: AgentTaskArgs, correlation_id: Optional[str] = None) -> Any:
    path = f"/api/v1/tasks/{a.task_id}"
    if isinstance(a, PrioritizeTaskArgs):
        return service_call("PATCH", path, {"priority": a.priority}, base_url=settings.TASK_SERVICE_URL, correlation_id=correlation_id)
    return service_call("POST", f"{path}/cancel", base_url=settings.TASK_SERVICE_URL, correlation_id=correlation_id)


def register_planner_tools(server: MCPNamespaceServer) -> None:
    """
    Deleting only moves an item to the trash and can be undone, so none of these tools needs an approval.
    Every tool changes exactly one item.
    """
    tool = server.register_tool
    tool("create_reminder", "Set a reminder that rings at a time, once or repeatedly.", _create_reminder, args_model=CreateReminderArgs)
    tool("list_reminders", "List the user's reminders with ids.", _list_reminders, args_model=ListRemindersArgs, read_only=True)
    tool(
        "update_reminder", "Change a reminder's title, time, description or repetition.",
        _on_reminder("Reminder changed", "PATCH", body=lambda a, c: _sent(a, "item", correlation_id=c)), args_model=UpdateReminderArgs,
    )
    tool(
        "snooze_reminder", "Let a reminder ring again in some minutes.",
        _on_reminder("Reminder moved", "POST", "/snooze", body=lambda a, _c: {"minutes": a.minutes}), args_model=SnoozeArgs,
    )
    tool(
        "dismiss_reminder", "Finish a reminder. A repeating one waits for its next time.",
        _on_reminder("Reminder finished", "POST", "/dismiss"), args_model=DismissReminderArgs,
    )
    tool(
        "delete_reminder", "Delete a reminder, including all repetitions. Can be undone with restore_reminder.",
        _on_reminder("Reminder deleted", "DELETE"), args_model=ItemArgs,
    )
    tool(
        "restore_reminder", "Bring back a deleted or finished reminder.",
        _on_reminder("Reminder restored", "POST", "/restore", statuses=("cancelled", "dismissed")), args_model=ItemArgs,
    )

    tool("create_todo", "Add a task to the user's own to-do list, optionally with a due date and a reminder.", _create_todo, args_model=CreateTodoArgs)
    tool("list_todos", "List tasks of the user's own to-do list with ids.", _list_todos, args_model=ListTodosArgs, read_only=True)
    tool("update_todo", "Change a to-do task.", _on_todo("Task changed", "PATCH", body=lambda a, c: _sent(a, "item", correlation_id=c)), args_model=UpdateTodoArgs)
    tool("complete_todo", "Tick a to-do task off.", _on_todo("Task done", "POST", "/complete"), args_model=ItemArgs)
    tool("reopen_todo", "Open a finished to-do task again.", _on_todo("Task open again", "POST", "/reopen", status="done"), args_model=ItemArgs)
    tool(
        "delete_todo", "Move a to-do task to the trash. Can be undone with restore_todo.",
        _on_todo("Task deleted", "DELETE"), args_model=ItemArgs,
    )
    tool("restore_todo", "Bring back a deleted to-do task.", _on_todo("Task restored", "POST", "/restore", status="deleted"), args_model=ItemArgs)
    tool("set_subtask_done", "Tick one step of a to-do task off, or open it again.", _set_subtask, args_model=SubtaskArgs)

    tool("cancel_task", "Cancel a task an agent is working on or that is waiting.", _agent_task, args_model=AgentTaskArgs)
    tool("prioritize_task", "Change the priority of an agent's task.", _agent_task, args_model=PrioritizeTaskArgs)
