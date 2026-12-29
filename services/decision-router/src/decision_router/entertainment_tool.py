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
    "add": ("add_media", {"title": "title", "content_type": "content_type", "release_year": "release_year", "release_date": "release_date", "runtime_minutes": "runtime_minutes", "director": "director", "overview": "overview", "poster_url": "poster_url", "genres": "genres", "industries": "industries", "languages": "languages", "countries": "countries", "status": "watchlist_status"}),
    "update": ("update_media", {"media_id": "media_id", "title": "title", "content_type": "content_type", "release_year": "release_year", "release_date": "release_date", "runtime_minutes": "runtime_minutes", "director": "director", "overview": "overview", "poster_url": "poster_url", "genres": "genres", "industries": "industries", "languages": "languages", "countries": "countries"}),
    "delete": ("delete_media", {"media_id": "media_id"}),
    "status": ("update_watch_status", {"media_id": "media_id", "status": "status", "priority": "priority", "notes": "notes"}),
    "rate": ("rate_media", {"media_id": "media_id", "score": "score", "review": "review"}),
    "favorite": ("toggle_favorite", {"media_id": "media_id"}),
    "note": ("add_media_note", {"media_id": "media_id", "notes": "content"}),
    "log_session": ("log_watch_session", {"media_id": "media_id", "duration_minutes": "duration_minutes", "notes": "notes"}),
    "add_season": ("add_season", {"media_id": "media_id", "season_number": "season_number", "title": "name", "release_date": "release_date", "episode_count": "episode_count", "status": "status"}),
    "update_season": ("update_season", {"season_id": "season_id", "title": "name", "release_date": "release_date", "episode_count": "episode_count", "status": "status"}),
    "add_part": ("add_part", {"season_id": "season_id", "part_number": "part_number", "title": "name", "release_date": "release_date", "episode_count": "episode_count"}),
    "add_episode": ("add_episode", {"season_id": "season_id", "part_id": "part_id", "episode_number": "episode_number", "title": "name", "release_date": "air_date", "runtime_minutes": "runtime_minutes"}),
    "update_episode": ("update_episode", {"episode_id": "episode_id", "title": "name", "release_date": "air_date", "runtime_minutes": "runtime_minutes", "watched": "watched", "notes": "notes"}),
    "mark_episode": ("mark_episode_watched", {"episode_id": "episode_id", "watched": "watched"}),
    "mark_season": ("mark_season_watched", {"season_id": "season_id", "watched": "watched"}),
    "dashboard": ("get_dashboard", {}),
    "analytics": ("get_analytics", {}),
    "random_pick": ("random_pick", {"genre": "genre", "industry": "industry", "language": "language", "favorite": "favorites_only", "max_runtime_minutes": "max_runtime_minutes"}),
    "franchises": ("list_franchises", {}),
    "create_franchise": ("create_franchise", {"title": "name", "overview": "description"}),
    "update_franchise": ("update_franchise", {"franchise_id": "franchise_id", "title": "name", "overview": "description", "notes": "notes"}),
    "delete_franchise": ("delete_franchise", {"franchise_id": "franchise_id"}),
    "add_franchise_member": ("add_franchise_member", {"franchise_id": "franchise_id", "media_id": "media_id", "notes": "role_label"}),
    "remove_franchise_member": ("remove_franchise_member", {"franchise_id": "franchise_id", "media_id": "media_id"}),
    "collections": ("list_collections", {}),
    "create_collection": ("create_collection", {"title": "name", "overview": "description"}),
    "update_collection": ("update_collection", {"collection_id": "collection_id", "title": "name", "overview": "description", "notes": "notes"}),
    "delete_collection": ("delete_collection", {"collection_id": "collection_id"}),
    "add_collection_item": ("add_collection_item", {"collection_id": "collection_id", "media_id": "media_id"}),
    "remove_collection_item": ("remove_collection_item", {"collection_id": "collection_id", "media_id": "media_id"}),
    "reminders": ("list_reminders", {}),
    "add_reminder": ("create_reminder", {"title": "title", "release_date": "remind_at", "media_id": "media_id", "notes": "notes"}),
    "update_reminder": ("update_reminder", {"reminder_id": "reminder_id", "title": "title", "release_date": "remind_at", "watched": "completed", "notes": "notes"}),
    "delete_reminder": ("delete_reminder", {"reminder_id": "reminder_id"}),
    "tmdb_search": ("tmdb_search", {"query": "q"}),
    "tmdb_import": ("tmdb_import", {"tmdb_id": "tmdb_id", "content_type": "media_type", "status": "watchlist_status"}),
    "sync_tmdb": ("sync_tmdb", {"media_id": "media_id"}),
    "link_tmdb": ("link_tmdb", {"media_id": "media_id", "tmdb_id": "tmdb_id", "content_type": "media_type"}),
    "bulk_sync_tmdb": ("bulk_sync_tmdb", {"limit": "limit"}),
    "auto_organize_collections": ("auto_organize_collections", {}),
    "backfill_covers": ("backfill_covers", {}),
}

_READING = {"search", "details", "dashboard", "analytics", "random_pick", "franchises", "collections", "reminders", "tmdb_search"}

MANAGE_ENTERTAINMENT_TOOL: Dict[str, Any] = {
    "name": MANAGE_ENTERTAINMENT,
    "description": (
        "Full control over the user's Entertainment Library & Watchlist (movies, TV/web series, anime, documentaries): "
        "search, details, add/edit/delete media, watch status, ratings (1-10), favorites, notes, watch sessions, "
        "add/edit seasons (including release year/date & status), parts, episodes, franchises & members, collections & items, "
        "reminders, dashboard, analytics, random 'what should I watch' picker, TMDb search/import/auto-sync/bulk-sync, and local cover caching."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "operation": {"type": "STRING", "description": " | ".join(_OPERATIONS)},
            "media_id": {"type": "STRING", "description": "Media id (search first if unknown)."},
            "season_id": {"type": "STRING"},
            "part_id": {"type": "STRING"},
            "episode_id": {"type": "STRING"},
            "franchise_id": {"type": "STRING"},
            "collection_id": {"type": "STRING"},
            "reminder_id": {"type": "STRING"},
            "tmdb_id": {"type": "STRING"},
            "season_number": {"type": "INTEGER"},
            "part_number": {"type": "INTEGER"},
            "episode_number": {"type": "INTEGER"},
            "episode_count": {"type": "INTEGER"},
            "limit": {"type": "INTEGER", "description": "Batch limit for bulk_sync_tmdb (1-200)."},
            "duration_minutes": {"type": "INTEGER"},
            "query": {"type": "STRING"},
            "title": {"type": "STRING"},
            "content_type": {"type": "STRING", "description": "movie | tv_series | web_series | anime | documentary | short_film | reality_show | tv_show | other"},
            "status": {"type": "STRING"},
            "priority": {"type": "STRING"},
            "score": {"type": "INTEGER"},
            "review": {"type": "STRING"},
            "notes": {"type": "STRING"},
            "overview": {"type": "STRING"},
            "director": {"type": "STRING"},
            "poster_url": {"type": "STRING"},
            "release_date": {"type": "STRING", "description": "Year or date, e.g. '2024' or '2026-03-24'."},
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
        timeout = 120.0 if tool in ("bulk_sync_tmdb", "backfill_covers", "auto_organize_collections") else 20.0
        call = call_tool or MCPClientHub(hub_base_url=settings.MCP_HUB_URL, timeout_s=timeout).call_tool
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
    "- ENTERTAINMENT RULE: You have FULL access to manage the user's Entertainment Library database via `manage_entertainment` (add/edit/delete movies, series, seasons, years, parts, episodes, franchises, collections, reminders, ratings, notes, watch status, analytics, random picker, and TMDb search/import/link/sync). "
    "Search first (`operation='search'`) if you need an ID before editing/updating/deleting. "
    "When asked to organize or update movie collections ('কালেকশন আপডেট করো', 'কালেকশন সাজাও'), call `manage_entertainment(operation='auto_organize_collections')` — NEVER just call `collections` and claim they are updated! "
    "CRITICAL HONESTY: Movie collections and metadata live in the Entertainment database — NOT in PC files/folders (NEVER blame 'file access issues' for collections!). "
    "To fill missing languages, countries, genres, or covers in bulk, actually call `manage_entertainment(operation='bulk_sync_tmdb', limit=25)`. NEVER say 'আমি কাজটা করছি' or 'কাজ শুরু করে দিয়েছি' without calling the tool in THIS turn.\n",
]
