"""One model tool for the user's Entertainment Library. Work runs through MCP Hub's `entertainment` namespace."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional

from decision_router.config import settings
from mcp_core import MCPClientHub

MANAGE_ENTERTAINMENT = "manage_entertainment"

_OPERATIONS: Dict[str, tuple[str, Dict[str, str]]] = {
    "search": ("search_media", {"query": "q", "content_type": "content_type", "industry": "industry", "language": "language", "genre": "genre", "status": "watch_status", "favorite": "favorite"}),
    "details": ("get_media_details", {"media_id": "media_id"}),
    "add": ("add_media", {"title": "title", "content_type": "content_type", "release_year": "release_year", "runtime_minutes": "runtime_minutes", "director": "director", "overview": "overview", "poster_url": "poster_url", "genres": "genres", "industries": "industries", "languages": "languages", "countries": "countries", "status": "watchlist_status"}),
    "update": ("update_media", {"media_id": "media_id", "title": "title", "content_type": "content_type", "release_year": "release_year", "runtime_minutes": "runtime_minutes", "director": "director", "overview": "overview", "poster_url": "poster_url", "genres": "genres", "industries": "industries", "languages": "languages", "countries": "countries"}),
    "delete": ("delete_media", {"media_id": "media_id"}),
    "status": ("update_watch_status", {"media_id": "media_id", "status": "status", "priority": "priority", "notes": "notes"}),
    "rate": ("rate_media", {"media_id": "media_id", "score": "score", "review": "review"}),
    "favorite": ("toggle_favorite", {"media_id": "media_id"}),
    "note": ("add_media_note", {"media_id": "media_id", "notes": "content"}),
    "mark_episode": ("mark_episode_watched", {"episode_id": "episode_id", "watched": "watched"}),
    "mark_season": ("mark_season_watched", {"season_id": "season_id", "watched": "watched"}),
    "dashboard": ("get_dashboard", {}),
    "analytics": ("get_analytics", {}),
    "random_pick": ("random_pick", {"genre": "genre", "industry": "industry", "language": "language", "favorite": "favorites_only", "max_runtime_minutes": "max_runtime_minutes"}),
    "franchises": ("list_franchises", {}),
    "create_franchise": ("create_franchise", {"title": "name", "overview": "description"}),
    "collections": ("list_collections", {}),
    "create_collection": ("create_collection", {"title": "name", "overview": "description"}),
    "tmdb_search": ("tmdb_search", {"query": "q"}),
    "tmdb_import": ("tmdb_import", {"tmdb_id": "tmdb_id", "content_type": "media_type", "status": "watchlist_status"}),
    "sync_tmdb": ("sync_tmdb", {"media_id": "media_id"}),
}

_READING = {"search", "details", "dashboard", "analytics", "random_pick", "franchises", "collections", "tmdb_search"}

MANAGE_ENTERTAINMENT_TOOL: Dict[str, Any] = {
    "name": MANAGE_ENTERTAINMENT,
    "description": (
        "Manage the user's personal Entertainment Library & Watchlist (movies, TV/web series, anime, documentaries): "
        "search, details, add, edit/update, delete, update watch status, rate (1-10), toggle favorite, add notes, "
        "mark episodes/seasons watched, franchises, collections, dashboard, analytics, random 'what should I watch' picker, "
        "and TMDb search/import/sync (which saves cover images locally)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "operation": {"type": "STRING", "description": " | ".join(_OPERATIONS)},
            "media_id": {"type": "STRING", "description": "Media id (search first if unknown)."},
            "tmdb_id": {"type": "STRING", "description": "TMDb numeric id for tmdb_import."},
            "episode_id": {"type": "STRING"},
            "season_id": {"type": "STRING"},
            "query": {"type": "STRING", "description": "Search query for search or tmdb_search."},
            "title": {"type": "STRING", "description": "Title for add/update/create_franchise/create_collection."},
            "content_type": {"type": "STRING", "description": "movie | tv_series | web_series | anime | documentary | short_film | reality_show | tv_show | other"},
            "status": {"type": "STRING", "description": "want_to_watch | watching | completed | on_hold | dropped | rewatching"},
            "priority": {"type": "STRING", "description": "low | medium | high | urgent"},
            "score": {"type": "INTEGER", "description": "Personal rating 1-10."},
            "review": {"type": "STRING"},
            "notes": {"type": "STRING"},
            "overview": {"type": "STRING"},
            "director": {"type": "STRING"},
            "poster_url": {"type": "STRING"},
            "release_year": {"type": "INTEGER"},
            "runtime_minutes": {"type": "INTEGER"},
            "max_runtime_minutes": {"type": "INTEGER"},
            "genres": {"type": "ARRAY", "items": {"type": "STRING"}},
            "industries": {"type": "ARRAY", "items": {"type": "STRING"}},
            "languages": {"type": "ARRAY", "items": {"type": "STRING"}},
            "countries": {"type": "ARRAY", "items": {"type": "STRING"}},
            "genre": {"type": "STRING"},
            "industry": {"type": "STRING"},
            "language": {"type": "STRING"},
            "favorite": {"type": "BOOLEAN"},
            "watched": {"type": "BOOLEAN"},
        },
        "required": ["operation"],
    },
}

_TOPIC = re.compile(
    r"\b(?:movies?|films?|watchlist|tv\s*series|web\s*series|anime|episodes?|seasons?|franchise|tmdb|what\s+should\s+i\s+watch)\b|মুভি|সিনেমা|সিরিজ|এপিসোড|অ্যানিমে|ওয়াচলিস্ট|ওয়াচলিস্ট",
    re.IGNORECASE,
)


def is_entertainment_request(prompt: str) -> bool:
    return bool(_TOPIC.search(prompt))


def build_entertainment_call(args: Dict[str, Any]) -> tuple[str, Dict[str, Any]]:
    op = str(args.get("operation") or "").strip().lower()
    if op not in _OPERATIONS:
        raise ValueError(f"Unknown entertainment operation '{op}'. Use one of: {', '.join(_OPERATIONS)}")
    tool, fields = _OPERATIONS[op]
    out: Dict[str, Any] = {}
    for src_key, dst_key in fields.items():
        val = args.get(src_key)
        if val is None or val == "":
            continue
        out[dst_key] = val
    return tool, out


def run_entertainment(args: Dict[str, Any], call_tool: Optional[Callable[..., Any]] = None) -> Dict[str, Any]:
    try:
        tool, tool_args = build_entertainment_call(args)
        call = call_tool or MCPClientHub(hub_base_url=settings.MCP_HUB_URL, timeout_s=15.0).call_tool
        result = call("entertainment", tool, tool_args, allowed_namespaces={"entertainment"})
    except Exception as e:
        return {"ok": False, "message": f"Entertainment tool failed: {str(e)[:400]}"}
    if not result.ok:
        return {"ok": False, "message": f"Entertainment tool failed: {(result.error or result.text)[:600]}"}
    return {"ok": True, "message": result.text}


def entertainment_title(args: Dict[str, Any]) -> str:
    subject = str(args.get("title") or args.get("query") or args.get("media_id") or "").strip()
    op = str(args.get("operation") or "open").replace("_", " ")
    return f"Entertainment: {op} {subject}".strip()


def is_reading_entertainment(args: Dict[str, Any]) -> bool:
    return str(args.get("operation") or "").strip().lower() in _READING


ENTERTAINMENT_VOICE_RULES: List[str] = [
    "- ENTERTAINMENT RULE: For movies, TV/web series, anime, watchlist, ratings, episodes, franchises, TMDb search/import, or 'what should I watch', call `manage_entertainment`. "
    "Search first (`operation='search'`) if you need a `media_id` before updating/rating/deleting. Only report success when `ok: true`.\n",
]
