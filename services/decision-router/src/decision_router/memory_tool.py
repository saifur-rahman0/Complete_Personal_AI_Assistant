"""One model tool for what is remembered about the user. The MCP Hub's `memory` tools do the work."""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from contracts.tasks.models import AgentRole
from decision_router.activity import agent_activity
from decision_router.config import settings
from mcp_core import MCPClientHub

MANAGE_MEMORY = "manage_memory"
TIDY = "organize"

# operation -> (MCP tool, the arguments it needs)
_OPERATIONS: Dict[str, tuple[str, tuple[str, ...]]] = {
    "list": ("list_memories", ()),
    "remember": ("remember_fact", ("content",)),
    "change": ("change_memory", ("item", "content")),
    "forget": ("forget_memory", ("item",)),
    "restore": ("restore_memory", ("item",)),
    "shrink_archive": ("check_archive", ()),
}

MANAGE_MEMORY_TOOL: Dict[str, Any] = {
    "name": MANAGE_MEMORY,
    "description": (
        "Look after your own memory about the user when they ask for it: list it, remember something, change, forget or restore one "
        "entry, or `organize` all of it (merge duplicates, shorten, archive noise). When the archive itself is too big, `shrink_archive` says "
        "what can go and where the user confirms it. You CAN do all of this. Forgetting only archives, "
        "so it needs no confirmation; wiping a whole section is done by the user on the Memory page. "
        "Do NOT call this when the user just mentions something about themselves (it is learned by itself, so simply reply), nor to "
        "answer a question about them (answer from the memory in your instructions and the conversation)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "operation": {"type": "STRING", "description": " | ".join([*_OPERATIONS, TIDY])},
            "item": {"type": "STRING", "description": "Required for change, forget and restore: words that say which memory, or its id."},
            "content": {"type": "STRING", "description": "For remember and change: the full (new) wording, as one sentence about the user with one fact in it; call again for another fact."},
        },
        "required": ["operation"],
    },
}

MEMORY_VOICE_RULE = (
    "- MEMORY RULE: To list, change, forget, restore or organize what you remember, call `manage_memory`; never say you cannot do it. "
    "`organize` runs in the background and reports by itself. When the user corrects a fact about themselves, use `change`. When a forgotten entry also held a fact they did not mean, save that fact again with `remember`.\n"
)


def memory_title(args: Dict[str, Any]) -> str:
    operation = str(args.get("operation") or MANAGE_MEMORY).capitalize()
    subject = str(args.get("item") or args.get("content") or "").strip()
    return f"{operation} memory: {subject}" if subject else f"{operation} memory"


def _learn_what_was_just_said() -> None:
    """The last minutes may not be in the memory yet, and the user expects them to be there."""
    from decision_router.memory_coordinator import memory_coordinator  # it loads the model client, which loads this module

    memory_coordinator.learn_now()


def tidy_memory() -> Dict[str, Any]:
    from decision_router.agents.registry import get_specialist_agent

    _learn_what_was_just_said()
    outcome = get_specialist_agent(AgentRole.MEMORY_AGENT.value).organize_memories(force=True)
    return {"ok": outcome["ok"], "message": outcome["summary"]}


def run_memory(args: Dict[str, Any], call_tool: Optional[Callable[..., Any]] = None) -> Dict[str, Any]:
    """Runs one operation and says exactly what came of it."""
    operation = str(args.get("operation") or "").strip().lower()
    item, content = (str(args.get(name) or "").strip() for name in ("item", "content"))
    if operation == "change" and content and not item:
        operation = "remember"  # nothing older was named, so it is new
    elif operation in ("forget", "restore"):
        item = item or content
    args = {**args, "operation": operation, "item": item, "content": content}
    if operation in _OPERATIONS and operation != "remember":
        _learn_what_was_just_said()
    if operation == TIDY:
        return tidy_memory()
    if operation not in _OPERATIONS:
        return {"ok": False, "message": f"Unknown operation '{operation}'. Use one of: {', '.join([*_OPERATIONS, TIDY])}"}
    tool, needed = _OPERATIONS[operation]
    missing = [name for name in needed if not str(args.get(name) or "").strip()]
    if missing:
        return {"ok": False, "message": f"Nothing was changed: `{missing[0]}` is needed for '{operation}'."}
    with agent_activity(AgentRole.MEMORY_AGENT.value, memory_title(args)) as activity:
        try:
            call = call_tool or MCPClientHub(hub_base_url=settings.MCP_HUB_URL, timeout_s=12.0).call_tool
            result = call("memory", tool, {name: str(args[name]) for name in needed}, allowed_namespaces={"memory"})
            ok, message = result.ok, result.text if result.ok else (result.error or result.text)
        except Exception as e:
            ok, message = False, str(e)
        activity.failed = not ok
        activity.summary = message[:200]
    if ok and operation == "remember":
        message = f"Noted, I will remember this: {content}"
    return {"ok": ok, "message": message if ok else f"Nothing was changed: {message[:900]}"}
