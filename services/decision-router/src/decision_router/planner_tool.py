"""One model tool for the user's reminders and to-do list. The work itself is done by the MCP Hub's `tasks` tools."""

from __future__ import annotations

from datetime import datetime
import re
import time
from typing import Any, Callable, Dict, List, Optional

from decision_router.config import settings
from mcp_core import MCPClientHub

MANAGE_PLANNER = "manage_planner"

_REMINDER_TIME = {"time_iso": "trigger_at"}
_REMINDER_FIELDS = {"title": "title", "notes": "description", "note": "note", **_REMINDER_TIME}
_TASK_FIELDS = {
    "title": "title", "notes": "notes", "priority": "priority", "list_name": "list_name", "due_iso": "due_at",
    "all_day": "all_day", "remind_iso": "remind_at", "subtasks": "subtasks", "note": "note",
}
_ITEM = {"item": "item"}
# operation -> (MCP tool, model argument -> tool argument)
_OPERATIONS: Dict[str, tuple[str, Dict[str, str]]] = {
    "list_reminders": ("list_reminders", {}),
    "add_reminder": ("create_reminder", _REMINDER_FIELDS),
    "change_reminder": ("update_reminder", {**_ITEM, **_REMINDER_FIELDS}),
    "snooze_reminder": ("snooze_reminder", {**_ITEM, "minutes": "minutes"}),
    "finish_reminder": ("dismiss_reminder", {"item": "reminder_id"}),
    "delete_reminder": ("delete_reminder", _ITEM),
    "restore_reminder": ("restore_reminder", _ITEM),
    "list_tasks": ("list_todos", {"list_name": "list_name", "status": "status"}),
    "add_task": ("create_todo", _TASK_FIELDS),
    "change_task": ("update_todo", {**_ITEM, **_TASK_FIELDS}),
    "finish_task": ("complete_todo", _ITEM),
    "reopen_task": ("reopen_todo", _ITEM),
    "delete_task": ("delete_todo", _ITEM),
    "restore_task": ("restore_todo", _ITEM),
    "finish_step": ("set_subtask_done", {**_ITEM, "subtask": "subtask"}),
}
_ADDING = {"add_reminder", "add_task"}
_WITH_REPEAT = {"add_reminder", "change_reminder", "add_task", "change_task"}
_CLEARABLE = {"due_iso", "remind_iso"}
_TIME_ARGS = {"time_iso", "due_iso", "remind_iso"}

REPEAT_PROPERTIES: Dict[str, Any] = {
    "repeat": {"type": "STRING", "description": "hourly | daily | weekdays | weekly | monthly | yearly, or 'none' to stop repeating. Omit for once."},
    "repeat_every": {"type": "INTEGER", "description": "Every N of them, e.g. 2 with hourly = every 2 hours. Default 1."},
    "repeat_weekdays": {"type": "ARRAY", "items": {"type": "INTEGER"}, "description": "Only with weekly: 0 = Monday to 6 = Sunday."},
}

MANAGE_PLANNER_TOOL: Dict[str, Any] = {
    "name": MANAGE_PLANNER,
    "description": (
        "Read and change the user's reminders and to-do tasks (the app's Tasks & Reminders page). "
        "Use it to list, add, change, move, snooze, finish, delete or restore them. "
        "A task is something to get done, with or without a date; a reminder rings at a time. "
        "Changes exactly one item per call, so call it once for each item."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "operation": {"type": "STRING", "description": " | ".join(_OPERATIONS)},
            "item": {"type": "STRING", "description": "Which one: words from its present title, or its id. Needed for everything except list and add."},
            "title": {"type": "STRING", "description": "New or changed title, short, in the user's language."},
            "notes": {"type": "STRING", "description": "Free text kept with the reminder or task. Reminders have notes too."},
            "note": {"type": "STRING", "description": "Required when the user says which note it is for or belongs to: words from that note's title, e.g. 'Trip plan' for "
                "'Trip plan note er jonno reminder dao'. Also when the user wants a note and a reminder for it in one request: the title you gave the note. 'none' removes the link."},
            "time_iso": {"type": "STRING", "description": "When a reminder rings: local ISO-8601 with offset. Only a time the user gave; ask when none was given."},
            "due_iso": {"type": "STRING", "description": "When a task is due: local ISO-8601 with offset, or 'none' to remove it."},
            "all_day": {"type": "BOOLEAN", "description": "True when the user gave only a date for a task."},
            "remind_iso": {"type": "STRING", "description": "Ring for this task at this time, or 'none' to remove it."},
            "priority": {"type": "STRING", "description": "low | normal | high | urgent"},
            "list_name": {"type": "STRING", "description": "Group such as Work, Home, Shopping."},
            "status": {"type": "STRING", "description": "Only for list_tasks: open (default) | done | deleted"},
            "subtasks": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "The steps of a task."},
            "subtask": {"type": "STRING", "description": "Only for finish_step: words from the step."},
            "minutes": {"type": "INTEGER", "description": "Only for snooze_reminder."},
            **REPEAT_PROPERTIES,
        },
        "required": ["operation"],
    },
}

_TOPIC = re.compile(
    r"\b(?:remind(?:er)?s?|to-?do|task\s*list|my\s+tasks?|tasks?)\b|রিমাইন্ডার|রিমাইন্ড|টাস্ক|টু-?ডু|মনে\s*করি", re.IGNORECASE
)
_BEYOND_ONE_SIMPLE_REMINDER = re.compile(
    r"\b(?:list|show|delete|remove|cancel|change|edit|move|snooze|finish|complete|done|restore|undo|every|daily|weekly|monthly"
    r"|add|dekhao|dekhaw|muche|proti\w*|bad\s+dao|koyta|which|what)\b"
    r"|দেখাও|মুছ|ডিলিট|বাতিল|বাদ\s*দাও|বদল|পরিবর্তন|প্রতি|রোজ|শেষ|হয়ে\s*গেছে|যোগ|অ্যাড|কয়টা|কী\s*কী|কি\s*কি",
    re.IGNORECASE,
)


def is_planner_request(prompt: str) -> bool:
    """
    True for requests about reminders or tasks that a pattern cannot handle, such as deleting or repeating one.
    Those go to the model instead of ending up as a new reminder.
    """
    return bool(_TOPIC.search(prompt) and _BEYOND_ONE_SIMPLE_REMINDER.search(prompt))


def fix_bangla(text: str) -> str:
    """The voice model sometimes writes the Korean 오 for the Bangla ও, as in ওষুধ."""
    return text.replace("오", "ও") if re.search(r"[\u0980-\u09FF]", text) else text


def without_ids(text: str) -> str:
    """The ids in a list are for the model; a person reading the answer does not need them."""
    return re.sub(r" \(id [0-9a-f-]{8,}\)", "", text)


def _with_zone(raw: str) -> str:
    """The model may leave the offset out; it always means the user's own clock."""
    moment = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    return (moment if moment.tzinfo else moment.astimezone()).isoformat()


def repeat_rule(args: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    frequency = str(args.get("repeat") or "none").strip().lower()
    if frequency in ("none", "once", "null", ""):
        return None
    rule: Dict[str, Any] = {"frequency": frequency, "interval": int(args.get("repeat_every") or 1)}
    if frequency == "weekly" and args.get("repeat_weekdays"):
        rule["weekdays"] = [int(day) for day in args["repeat_weekdays"]]
    return rule


def repeat_label(rule: Dict[str, Any]) -> str:
    frequency, interval = str(rule["frequency"]), int(rule.get("interval") or 1)
    units = {"hourly": "hours", "daily": "days", "weekly": "weeks", "monthly": "months", "yearly": "years"}
    return f"every {interval} {units[frequency]}" if interval > 1 and frequency in units else frequency


def build_planner_call(args: Dict[str, Any]) -> tuple[str, Dict[str, Any]]:
    """Translates the model's arguments into one MCP tool call. Raises ValueError when they make no sense."""
    operation = str(args.get("operation") or "").strip().lower()
    if operation not in _OPERATIONS:
        raise ValueError(f"Unknown operation '{operation}'. Use one of: {', '.join(_OPERATIONS)}")
    tool, fields = _OPERATIONS[operation]
    if operation == "add_reminder":
        # The model sometimes gives the time of a reminder like that of a task.
        args = {**args, "time_iso": args.get("time_iso") or args.get("remind_iso") or args.get("due_iso")}
        if not args["time_iso"]:
            raise ValueError("The user gave no time. Ask when it should ring.")
    if operation in _ADDING and not str(args.get("title") or "").strip():
        raise ValueError("`title` is missing: what is it about?")
    out: Dict[str, Any] = {}
    for name, target in fields.items():
        value = args.get(name)
        if value in (None, ""):
            continue
        if name in _CLEARABLE and str(value).strip().lower() == "none":
            value = None
        elif name in _TIME_ARGS:
            try:
                value = _with_zone(str(value))
            except ValueError:
                raise ValueError(f"{name} must be an ISO-8601 time, not '{value}'.") from None
        elif isinstance(value, str):
            value = fix_bangla(value)
        elif name == "subtasks":
            value = [fix_bangla(str(step)) for step in value]
        out[target] = value
    # The model writes "tomorrow" as the last minute of that day or as a bare date.
    due = str(args.get("due_iso") or "")
    if out.get("due_at") and args.get("all_day") is None and ("T" not in due or "T23:59" in due):
        out["all_day"] = True
    if operation in _WITH_REPEAT and args.get("repeat"):
        out["repeat"] = repeat_rule(args)
    if "item" in fields and not args.get("item"):
        raise ValueError("Say which one with `item`: words from its title, or its id.")
    return tool, out


_RECENT_NOTE_S = 180.0
_COMMON_WORDS = {"the", "and", "for", "about", "with", "this", "that", "today", "check", "look", "reminder", "remind", "task", "note", "notes", "list", "new"}
_recent_note: tuple[str, float] = ("", 0.0)


def remember_note(title: str) -> None:
    """A reminder made right after a note is often about it, and the model does not always say so."""
    global _recent_note
    _recent_note = (title.strip(), time.monotonic())


def _just_made_note() -> str:
    title, made_at = _recent_note
    return title if title and time.monotonic() - made_at < _RECENT_NOTE_S else ""


def _subject_words(text: str) -> set[str]:
    words = re.split(r"[^\w\u0980-\u09FF]+", text.lower())
    return {w[:-1] if w.endswith("s") and w.isascii() else w for w in words if len(w) > 2} - _COMMON_WORDS


def _is_about(title: str, note: str) -> bool:
    """True when at least half of what a reminder is about is in the title of the note."""
    wanted = _subject_words(title)
    return bool(wanted) and len(wanted & _subject_words(note)) * 2 >= len(wanted)


def _named_note(said: str, call: Callable[..., Any]) -> Optional[str]:
    """The id of the note whose title is in the user's words, or None."""
    from decision_router.notes_tool import is_note_request  # that module builds on this one

    if not is_note_request(said):
        return None
    result = call("notes", "list_notes", {}, allowed_namespaces={"notes"})
    notes = (result.data or {}).get("items", []) if result.ok else []
    named = [n for n in notes if len(n.get("title") or "") > 2 and n["title"].lower() in said.lower()]
    return max(named, key=lambda n: len(n["title"]))["id"] if named else None


def run_planner(args: Dict[str, Any], call_tool: Optional[Callable[..., Any]] = None, *, said: str = "") -> Dict[str, Any]:
    """Runs one operation and says exactly what came of it. `said` are the user's own words, where they are known."""
    try:
        tool, tool_args = build_planner_call(args)
        call = call_tool or MCPClientHub(hub_base_url=settings.MCP_HUB_URL, timeout_s=8.0).call_tool
        just_made, unlinked = _just_made_note(), False
        if args.get("operation") in _ADDING and not tool_args.get("note"):  # the model often forgets it
            note = just_made if _is_about(tool_args["title"], just_made) else _named_note(said, call)
            tool_args.update({"note": note} if note else {})
            unlinked = not note
        result = call("tasks", tool, tool_args, allowed_namespaces={"tasks"})
    except Exception as e:
        return {"ok": False, "message": f"Nothing was changed: {str(e)[:400]}"}
    if not result.ok:
        return {"ok": False, "message": f"Nothing was changed: {(result.error or result.text)[:600]}"}
    outcome = {"ok": True, "message": result.text}
    if unlinked and just_made:
        outcome["hint"] = (
            f"It is not linked to the note '{just_made}' that was just made. If the user wants it for that note, link it now with "
            "`change_reminder` or `change_task` and `note`."
        )
    return outcome


def planner_title(args: Dict[str, Any]) -> str:
    """What the activity list shows for one operation, e.g. "Add reminder: Call Rahim"."""
    operation = str(args.get("operation") or MANAGE_PLANNER).replace("_", " ").capitalize()
    subject = str(args.get("title") or args.get("item") or "").strip()
    return f"{operation}: {fix_bangla(subject)}" if subject else operation


def is_reading(args: Dict[str, Any]) -> bool:
    return str(args.get("operation") or "").startswith("list_")


PLANNER_VOICE_RULES: List[str] = [
    "- REMINDER & TASK RULE: For every question or change about reminders or tasks call `manage_planner`; never answer from "
    "memory. Only `ok: true` means it happened, so read the message. If it names several matches, ask which one is meant. "
    "'মনে করিয়ে দিও' with a time is a reminder; something to get done ('কাল বিল দিতে হবে') is a task, and with a clock time "
    "add `remind_iso` too. Read lists aloud briefly: how many, then the nearest few, without ids.\n",
    "- If the user gave no time for a reminder, ASK when it should ring and call nothing yet; never choose a time yourself. "
    "Reminders and tasks both have notes: pass them in `notes` of `manage_planner`.\n",
    "- When a reminder or task comes from a note ('ei note er jonno reminder dao'), give that note's title in `note`, so both are "
    "linked; `change_reminder` and `change_task` link an existing one. Reading a note also names what is linked to it.\n",
    "- A due reminder rings and pops up in the app by itself. NEVER invent a reason why one did not; look it up with "
    "`manage_planner` (`list_reminders`).\n",
]
