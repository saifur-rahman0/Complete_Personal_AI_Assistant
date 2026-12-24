"""
MCP tools that change what is remembered about the user, one entry at a time.
Nothing here deletes anything for good: that needs the user's yes, which the decision-router asks for.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from mcp_core.server import MCPNamespaceServer
from mcp_hub.config import settings
from mcp_hub.planner_tools import service_call

_ITEM_HELP = "Its id, or words that say what the memory is about"
_CLEARLY_BETTER = 0.12
_MAX_LISTED = 40
_TIDY_TIMEOUT_S = 200.0


class MemoryItemArgs(BaseModel):
    item: str = Field(..., min_length=1, description=_ITEM_HELP)


class ChangeMemoryArgs(MemoryItemArgs):
    content: str = Field(..., min_length=3, max_length=600, description="The full new wording")


class ListMemoriesArgs(BaseModel):
    tier: Optional[Literal["long_term", "short_term", "working"]] = None


class SearchMemoriesArgs(BaseModel):
    query: str = Field(..., min_length=1)
    include_archived: bool = False


def _line(entry: Dict[str, Any]) -> str:
    return f"- [{'archived' if entry['archived'] else entry['tier']}] {entry['content']} (id {entry['id']})"


def _listing(entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    more = f"\n…and {len(entries) - _MAX_LISTED} more" if len(entries) > _MAX_LISTED else ""
    text = f"{len(entries)} memories\n" + "\n".join(_line(e) for e in entries[:_MAX_LISTED]) + more
    return {"message": text.strip(), "total": len(entries), "items": entries[:_MAX_LISTED]}


def _search(query: str, archived: bool, correlation_id: Optional[str]) -> List[Dict[str, Any]]:
    body = {"query": query, "include_archived": archived, "limit": 8, "min_similarity": 0.3}
    return service_call("POST", "/api/v1/memory/search", body, correlation_id=correlation_id)["results"]


def _find(wanted: str, *, archived: Optional[bool], correlation_id: Optional[str]) -> Dict[str, Any]:
    """The one memory that is meant; `archived` None looks everywhere. Raises with the candidates when that is not clear."""
    entries = service_call("GET", "/api/v1/memory", params={"include_archived": "true"}, correlation_id=correlation_id)
    entries = [e for e in entries if archived is None or e["archived"] == archived]
    low = wanted.strip().lower()
    words = re.findall(r"[\w\u0980-\u09FF]+", low)

    def has_the_words(entry: Dict[str, Any]) -> bool:
        present = re.findall(r"[\w\u0980-\u09FF]+", entry["content"].lower())
        return bool(words) and all(any(p.startswith(w) for p in present) for w in words)  # "live" also finds "lives"

    for matches in (
        [e for e in entries if e["id"] == wanted.strip()],
        [e for e in entries if low in e["content"].lower()],
        [e for e in entries if has_the_words(e)],
    ):
        if len(matches) == 1:
            return matches[0]
        if matches:
            break
    else:
        # The user may ask in Bangla for something that is stored in English, so compare the meaning.
        matches = [e for e in _search(wanted, archived is not False, correlation_id) if archived is None or e["archived"] == archived]
        if matches and (len(matches) == 1 or matches[0]["similarity"] - matches[1]["similarity"] >= _CLEARLY_BETTER):
            return matches[0]
    if matches:
        raise ValueError(f"Several memories match '{wanted}'. Ask which one is meant:\n" + "\n".join(_line(e) for e in matches[:6]))
    raise ValueError(f"No {'archived ' if archived else ''}memory matches '{wanted}'.")


def _apply(operation: Dict[str, Any], correlation_id: Optional[str]) -> None:
    body = {"operations": [operation], "source": "user"}
    result = service_call("POST", "/api/v1/memory/apply", body, correlation_id=correlation_id)
    if result["skipped"]:
        raise ValueError("; ".join(result["skipped"]))


def _change(a: ChangeMemoryArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    old = _find(a.item, archived=False, correlation_id=correlation_id)
    _apply(
        {
            "op": "add", "content": a.content, "tier": old["tier"], "category": old["category"],
            "importance": old["importance"], "slot_key": (old["metadata"] or {}).get("slot_key"), "replaces": [old["id"]],
        },
        correlation_id,
    )
    return {"message": f"Memory changed. Before: {old['content']} | Now: {a.content}"}


def _forget(a: MemoryItemArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    old = _find(a.item, archived=False, correlation_id=correlation_id)
    _apply({"op": "archive", "id": old["id"], "reason": "The user asked to forget it", "forget": True}, correlation_id)
    return {"message": f"Forgotten: {old['content']} (it is in the archive and can be restored)"}


def _restore(a: MemoryItemArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    old = _find(a.item, archived=True, correlation_id=correlation_id)
    _apply({"op": "restore", "id": old["id"]}, correlation_id)
    return {"message": f"Remembered again: {old['content']}"}


def _list(a: ListMemoriesArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    params = {"include_archived": "false", **({"tier": a.tier} if a.tier else {})}
    entries = service_call("GET", "/api/v1/memory", params=params, correlation_id=correlation_id)
    # What the running session is about is not something that is remembered about the user.
    return _listing([e for e in entries if a.tier or e["tier"] != "working"])


def _search_tool(a: SearchMemoriesArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    return _listing(_search(a.query, a.include_archived, correlation_id))


def _find_one(a: MemoryItemArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    entry = _find(a.item, archived=None, correlation_id=correlation_id)
    return {"message": _line(entry), "id": entry["id"], "content": entry["content"], "archived": entry["archived"]}


def _count_useless(_a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    found = service_call("POST", "/api/v1/memory/archive/clean", {"confirmed": False}, correlation_id=correlation_id)
    if not found["removable"]:
        return {"message": f"The archive has nothing useless in it. {found['kept']} entries are worth keeping."}
    return {
        "message": (
            f"Nothing is deleted yet. {found['removable']} archived entries are only old session notes or copies; {found['kept']} "
            "facts, preferences and rules would stay."
        )
    }


def _tidy(_a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    return service_call(
        "POST", "/api/v1/router/memory/organize", {}, base_url=settings.ROUTER_SERVICE_URL,
        correlation_id=correlation_id, timeout=_TIDY_TIMEOUT_S,
    )


def register_memory_tools(server: MCPNamespaceServer) -> None:
    tool = server.register_tool
    tool("list_memories", "List what is remembered about the user, with ids.", _list, args_model=ListMemoriesArgs, read_only=True)
    tool("search_memories", "Find memories about something, with ids.", _search_tool, args_model=SearchMemoriesArgs, read_only=True)
    tool("find_memory", "Find the one memory that is meant, active or archived.", _find_one, args_model=MemoryItemArgs, read_only=True)
    tool("change_memory", "Replace the wording of one memory. The former wording is archived.", _change, args_model=ChangeMemoryArgs)
    tool("forget_memory", "Stop using one memory. Can be undone with restore_memory.", _forget, args_model=MemoryItemArgs)
    tool("restore_memory", "Bring back one forgotten or archived memory.", _restore, args_model=MemoryItemArgs)
    tool("check_archive", "Count archived entries that are only old notes or copies. Deletes nothing.", _count_useless, read_only=True)
    tool("tidy_memory", "Merge duplicates and archive noise in the whole memory. Takes up to a minute or two.", _tidy)
