"""MCP tools for the Personal Entertainment Library & Watchlist module."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from mcp_core.server import MCPNamespaceServer
from mcp_hub import planner_tools


class SearchMediaArgs(BaseModel):
    q: Optional[str] = Field(default=None, max_length=200)
    content_type: Optional[str] = None
    industry: Optional[str] = None
    language: Optional[str] = None
    genre: Optional[str] = None
    watch_status: Optional[str] = None
    favorite: Optional[bool] = None
    page_size: int = Field(default=15, ge=1, le=50)


class RandomPickArgs(BaseModel):
    content_types: List[str] = Field(default_factory=list)
    genre: Optional[str] = None
    industry: Optional[str] = None
    language: Optional[str] = None
    favorites_only: bool = False
    want_to_watch_only: bool = False
    max_runtime_minutes: Optional[int] = Field(default=None, ge=1)


class UpdateWatchStatusArgs(BaseModel):
    media_id: str = Field(..., min_length=1)
    status: str = Field(..., description="want_to_watch | watching | completed | on_hold | dropped | rewatching")
    priority: str = Field(default="medium", description="low | medium | high | urgent")
    notes: str = ""


class MarkEpisodeArgs(BaseModel):
    episode_id: str = Field(..., min_length=1)
    watched: bool = True


def _call(method: str, path: str, body: Any = None, *, params: Optional[Dict[str, Any]] = None, correlation_id: Optional[str] = None) -> Any:
    cleaned = {k: v for k, v in (params or {}).items() if v is not None}
    return planner_tools.service_call(method, f"/api/v1/entertainment{path}", body, params=cleaned, correlation_id=correlation_id)


def _search_media(a: SearchMediaArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("GET", "/media", params=a.model_dump(exclude_none=True), correlation_id=correlation_id)
    items = res.get("items", [])
    lines = [
        f"- {it.get('title')} ({it.get('release_year') or 'n/a'}, {it.get('content_type')}) [{it.get('watch_status') or 'library'}]"
        for it in items
    ]
    return {"message": f"Found {res.get('total', 0)} item(s).\n" + "\n".join(lines), **res}


def _dashboard(_a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    d = _call("GET", "/dashboard", correlation_id=correlation_id)
    msg = (
        f"Movies: {d.get('movies_watched', 0)}/{d.get('total_movies', 0)} watched. "
        f"Series in progress: {d.get('series_in_progress', 0)}. "
        f"Episodes watched: {d.get('total_episodes_watched', 0)}. "
        f"Watchlist: {d.get('watchlist_count', 0)}."
    )
    return {"message": msg, **d}


def _random_pick(a: RandomPickArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", "/random-pick", body=a.model_dump(exclude_none=True), correlation_id=correlation_id)
    item = res.get("item")
    if not item:
        return {"message": res.get("message") or "No matching media found.", **res}
    return {"message": f"Tonight's pick: {item.get('title')} ({item.get('release_year') or 'n/a'})", **res}


def _update_status(a: UpdateWatchStatusArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call(
        "POST",
        f"/media/{a.media_id}/watchlist",
        body={"status": a.status, "priority": a.priority, "notes": a.notes},
        correlation_id=correlation_id,
    )
    return {"message": f"Updated watch status to '{res.get('status')}'.", **res}


def _mark_episode(a: MarkEpisodeArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("PATCH", f"/episodes/{a.episode_id}", body={"watched": a.watched}, correlation_id=correlation_id)
    state = "watched" if res.get("watched") else "unwatched"
    return {"message": f"Marked episode {res.get('name')} as {state}.", **res}


def register_entertainment_tools(server: MCPNamespaceServer) -> None:
    tool = server.register_tool
    tool("search_media", "Search and filter the personal entertainment library.", _search_media, args_model=SearchMediaArgs, read_only=True)
    tool("get_dashboard", "Get summary statistics and continue-watching list for entertainment.", _dashboard, read_only=True)
    tool("random_pick", "Pick a random movie/series matching filters for 'What should I watch tonight?'.", _random_pick, args_model=RandomPickArgs, read_only=True)
    tool("update_watch_status", "Update a media item's watchlist status (want_to_watch/watching/completed/on_hold/dropped/rewatching).", _update_status, args_model=UpdateWatchStatusArgs)
    tool("mark_episode_watched", "Mark a TV/Anime/Series episode watched or unwatched.", _mark_episode, args_model=MarkEpisodeArgs)
