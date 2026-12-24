"""One model tool for what is remembered about the user. The MCP Hub's `memory` tools do the work."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, Optional

from contracts.tasks.models import AgentRole
from decision_router.activity import agent_activity
from decision_router.config import settings
from decision_router.memory_deletion import memory_deletions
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
}
_DELETE, _CLEAN_ARCHIVE, _EMPTY_ARCHIVE, _CONFIRM_DELETE = "delete", "clean_archive", "empty_archive", "confirm_delete"
_DELETING = (_DELETE, _CLEAN_ARCHIVE, _EMPTY_ARCHIVE, _CONFIRM_DELETE)
_ALL_OPERATIONS = [*_OPERATIONS, *_DELETING, TIDY]
CHAT = "chat"

MANAGE_MEMORY_TOOL: Dict[str, Any] = {
    "name": MANAGE_MEMORY,
    "description": (
        "Look after your own memory about the user when they ask for it: list it, remember something, change, forget or restore one "
        "entry, or `organize` all of it (merge duplicates, shorten, archive noise). You CAN also delete for good: `delete` one entry, "
        "`clean_archive` the old session notes and copies in the archive, or `empty_archive` completely. These first say what would go; "
        "ask the user, and only after their yes call `confirm_delete`. 'Too many archived memories' means `clean_archive`. "
        "When the user says delete, remove or erase (muche felo, delete koro, ডিলিট, মুছে), use `delete`. `forget` is only for 'forget' "
        "(bhule jao): it archives the entry, so it needs no confirmation. "
        "Do NOT call this when the user just mentions something about themselves (it is learned by itself, so simply reply), nor to "
        "answer a question about them (answer from the memory in your instructions and the conversation)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "operation": {"type": "STRING", "description": " | ".join(_ALL_OPERATIONS)},
            "item": {"type": "STRING", "description": "Required for change, forget, restore and delete: words that say which memory, or its id."},
            "content": {"type": "STRING", "description": "For remember and change: the full (new) wording, as one sentence about the user with one fact in it; call again for another fact."},
        },
        "required": ["operation"],
    },
}

MEMORY_VOICE_RULE = (
    "- MEMORY RULE: To list, change, forget, restore, delete or organize what you remember, call `manage_memory`; never say you cannot do it. "
    "Deleting for good takes two turns: `delete`, `clean_archive` or `empty_archive` says what would go, you ask in one short sentence, and "
    "after the user's yes you call `confirm_delete`. It is deleted only when that returned ok. "
    "`organize` runs in the background and reports by itself. When the user corrects a fact about themselves, use `change`. When a forgotten entry also held a fact they did not mean, save that fact again with `remember`.\n"
)


def memory_title(args: Dict[str, Any]) -> str:
    operation = str(args.get("operation") or MANAGE_MEMORY).replace("_", " ").capitalize()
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


def _delete(operation: str, item: str, conversation: str, turn: str, find: Callable[[str], Any]) -> Dict[str, Any]:
    """One step of deleting for good. See `memory_deletion` for why there are two."""
    if operation == _CONFIRM_DELETE:
        return memory_deletions.confirm(conversation, turn)
    if operation == _DELETE:
        if not item:
            return {"ok": False, "message": "Nothing was deleted: `item` is needed to say which memory."}
        found = find(item)
        if not found.ok:
            return {"ok": False, "message": f"Nothing was deleted: {(found.error or found.text)[:900]}"}
        message = memory_deletions.ask_entry(conversation, turn, found.data["id"], found.data["content"])
    else:
        message = memory_deletions.ask_archive(conversation, turn, everything=operation == _EMPTY_ARCHIVE)
    return {"ok": True, "message": message, "next": "Nothing is deleted yet. Ask the user; after their yes call confirm_delete."}


def run_memory(
    args: Dict[str, Any], call_tool: Optional[Callable[..., Any]] = None, *, conversation: str = CHAT, turn: str = ""
) -> Dict[str, Any]:
    """Runs one operation and says exactly what came of it. `turn` names the user's message that led to this call."""
    operation = str(args.get("operation") or "").strip().lower()
    item, content = (str(args.get(name) or "").strip() for name in ("item", "content"))
    if operation == "change" and content and not item:
        operation = "remember"  # nothing older was named, so it is new
    elif operation in ("forget", "restore"):
        item = item or content
    args = {**args, "operation": operation, "item": item, "content": content}
    if operation in _OPERATIONS and operation != "remember" or operation == _DELETE:
        _learn_what_was_just_said()
    if operation == TIDY:
        return tidy_memory()
    if operation not in _ALL_OPERATIONS:
        return {"ok": False, "message": f"Unknown operation '{operation}'. Use one of: {', '.join(_ALL_OPERATIONS)}"}
    call = call_tool or MCPClientHub(hub_base_url=settings.MCP_HUB_URL, timeout_s=12.0).call_tool
    if operation in _DELETING:
        with agent_activity(AgentRole.MEMORY_AGENT.value, memory_title(args)) as activity:
            try:
                outcome = _delete(
                    operation, item or content, conversation, turn,
                    lambda wanted: call("memory", "find_memory", {"item": wanted}, allowed_namespaces={"memory"}),
                )
            except Exception as e:
                outcome = {"ok": False, "message": f"Nothing was deleted: {str(e)[:400]}"}
            activity.failed, activity.summary = not outcome["ok"], outcome["message"][:200]
        return outcome
    tool, needed = _OPERATIONS[operation]
    missing = [name for name in needed if not str(args.get(name) or "").strip()]
    if missing:
        return {"ok": False, "message": f"Nothing was changed: `{missing[0]}` is needed for '{operation}'."}
    with agent_activity(AgentRole.MEMORY_AGENT.value, memory_title(args)) as activity:
        try:
            result = call("memory", tool, {name: str(args[name]) for name in needed}, allowed_namespaces={"memory"})
            ok, message = result.ok, result.text if result.ok else (result.error or result.text)
        except Exception as e:
            ok, message = False, str(e)
        activity.failed = not ok
        activity.summary = message[:200]
    if ok and operation == "remember":
        message = f"Noted, I will remember this: {content}"
    return {"ok": ok, "message": message if ok else f"Nothing was changed: {message[:900]}"}


_TOPIC = re.compile(r"\bmemor(?:y|ies)\b|মেমোরি|মেমরি|আর্কাইভ|স্মৃতি", re.IGNORECASE)
_DELETING_WORDS = re.compile(
    r"\b(?:delete|clear|clean|empty|wipe|erase|remove|muche|much[eo]|khali|dilit)\b|ডিলিট|মুছ|মুছে|ক্লিয়ার|খালি|পরিষ্কার|সাফ", re.IGNORECASE
)


def is_memory_deletion_request(prompt: str) -> bool:
    """Those go to the model with `manage_memory`, not to the memory agent, which cannot ask the user back."""
    return bool(_TOPIC.search(prompt) and _DELETING_WORDS.search(prompt))
