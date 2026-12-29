"""Comprehensive MCP tools for the Personal Entertainment Library & Watchlist module."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from mcp_core.server import MCPNamespaceServer
from mcp_hub import planner_tools

_TYPES_HELP = "movie | tv_series | web_series | anime | documentary | short_film | reality_show | tv_show | other"
_STATUS_HELP = "want_to_watch | watching | completed | on_hold | dropped | rewatching"


class SearchMediaArgs(BaseModel):
    q: Optional[str] = Field(default=None, max_length=200)
    content_type: Optional[str] = Field(default=None, description=_TYPES_HELP)
    industry: Optional[str] = None
    language: Optional[str] = None
    country: Optional[str] = None
    genre: Optional[str] = None
    watch_status: Optional[str] = Field(default=None, description=_STATUS_HELP)
    favorite: Optional[bool] = None
    sort_by: Optional[str] = None
    page_size: int = Field(default=15, ge=1, le=50)


class MediaIdArgs(BaseModel):
    media_id: str = Field(..., min_length=1)


class AddMediaArgs(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    content_type: str = Field(default="movie", description=_TYPES_HELP)
    release_year: Optional[int] = Field(default=None, ge=1888, le=2200)
    release_date: Optional[str] = None
    runtime_minutes: Optional[int] = Field(default=None, ge=0)
    director: Optional[str] = None
    overview: str = ""
    poster_url: Optional[str] = None
    genres: List[str] = Field(default_factory=list)
    industries: List[str] = Field(default_factory=list)
    languages: List[str] = Field(default_factory=list)
    countries: List[str] = Field(default_factory=list)
    add_to_watchlist: bool = True
    watchlist_status: str = Field(default="want_to_watch", description=_STATUS_HELP)


class UpdateMediaArgs(BaseModel):
    media_id: str = Field(..., min_length=1)
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    original_title: Optional[str] = None
    content_type: Optional[str] = Field(default=None, description=_TYPES_HELP)
    release_year: Optional[int] = Field(default=None, ge=1888, le=2200)
    release_date: Optional[str] = None
    runtime_minutes: Optional[int] = Field(default=None, ge=0)
    director: Optional[str] = None
    overview: Optional[str] = None
    poster_url: Optional[str] = None
    genres: Optional[List[str]] = None
    industries: Optional[List[str]] = None
    languages: Optional[List[str]] = None
    countries: Optional[List[str]] = None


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
    status: str = Field(..., description=_STATUS_HELP)
    priority: str = Field(default="medium", description="low | medium | high | urgent")
    notes: str = ""


class RateMediaArgs(BaseModel):
    media_id: str = Field(..., min_length=1)
    score: int = Field(..., ge=1, le=10)
    review: str = ""


class AddNoteArgs(BaseModel):
    media_id: str = Field(..., min_length=1)
    content: str = Field(..., min_length=1, max_length=2000)


class MarkEpisodeArgs(BaseModel):
    episode_id: str = Field(..., min_length=1)
    watched: bool = True


class MarkSeasonArgs(BaseModel):
    season_id: str = Field(..., min_length=1)
    watched: bool = True


class TmdbSearchArgs(BaseModel):
    q: str = Field(..., min_length=1, max_length=200)
    media_type: str = Field(default="multi", description="multi | movie | tv")


class TmdbImportArgs(BaseModel):
    tmdb_id: str = Field(..., min_length=1, max_length=40)
    media_type: str = Field(default="movie", description="movie | tv_series | anime | web_series")
    add_to_watchlist: bool = True
    watchlist_status: str = Field(default="want_to_watch", description=_STATUS_HELP)
    import_seasons: bool = True


class FranchiseCreateArgs(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""


class CollectionCreateArgs(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""


def _call(
    method: str,
    path: str,
    body: Any = None,
    *,
    params: Optional[Dict[str, Any]] = None,
    correlation_id: Optional[str] = None,
) -> Any:
    cleaned = {k: v for k, v in (params or {}).items() if v is not None}
    return planner_tools.service_call(method, f"/api/v1/entertainment{path}", body, params=cleaned, correlation_id=correlation_id)


def _search_media(a: SearchMediaArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("GET", "/media", params=a.model_dump(exclude_none=True), correlation_id=correlation_id)
    items = res.get("items", [])
    lines = [
        f"- {it.get('title')} ({it.get('release_year') or 'n/a'}, {it.get('content_type')}) [{it.get('watch_status') or 'library'}] (id {it.get('id')})"
        for it in items
    ]
    return {"message": f"Found {res.get('total', 0)} item(s).\n" + "\n".join(lines), **res}


def _get_details(a: MediaIdArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    m = _call("GET", f"/media/{a.media_id}", correlation_id=correlation_id)
    genres = ", ".join(m.get("genres") or []) or "none"
    ind = ", ".join(m.get("industries") or []) or "none"
    rating = f"{m.get('personal_rating')}/10" if m.get("personal_rating") is not None else "unrated"
    prog = ""
    if m.get("series_progress"):
        sp = m["series_progress"]
        if sp.get("total_trackable_episodes"):
            prog = f" Progress: {sp.get('watched_episodes', 0)}/{sp['total_trackable_episodes']} eps ({sp.get('completion_pct')}%)."
    msg = (
        f"{m.get('title')} ({m.get('release_year') or 'n/a'}, {m.get('content_type')}) | "
        f"Status: {m.get('watch_status') or 'library'} | Rating: {rating} | "
        f"Genres: {genres} | Industry: {ind}.{prog}"
    )
    return {"message": msg, **m}


def _add_media(a: AddMediaArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", "/media", body=a.model_dump(exclude_none=True), correlation_id=correlation_id)
    return {"message": f"Added '{res.get('title')}' (id {res.get('id')}) to your library.", **res}


def _update_media(a: UpdateMediaArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    body = a.model_dump(exclude_none=True, exclude={"media_id"})
    if not body:
        raise ValueError("Provide at least one field to update.")
    res = _call("PATCH", f"/media/{a.media_id}", body=body, correlation_id=correlation_id)
    return {"message": f"Updated '{res.get('title')}' (fields: {', '.join(sorted(body.keys()))}).", **res}


def _delete_media(a: MediaIdArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    _call("DELETE", f"/media/{a.media_id}", correlation_id=correlation_id)
    return {"message": f"Removed media '{a.media_id}' from library.", "ok": True}


def _dashboard(_a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    d = _call("GET", "/dashboard", correlation_id=correlation_id)
    msg = (
        f"Movies: {d.get('movies_watched', 0)}/{d.get('total_movies', 0)} watched. "
        f"Series in progress: {d.get('series_in_progress', 0)}. "
        f"Episodes watched: {d.get('total_episodes_watched', 0)}. "
        f"Watchlist: {d.get('watchlist_count', 0)}. Favorites: {d.get('favorites_count', 0)}."
    )
    return {"message": msg, **d}


def _analytics(_a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    an = _call("GET", "/analytics", correlation_id=correlation_id)
    vt = an.get("viewing_time") or {}
    msg = (
        f"Total media: {an.get('total_media', 0)} | Movies watched: {an.get('movies_watched', 0)} | "
        f"Series completed: {an.get('series_completed', 0)} | Episodes: {an.get('episodes_watched', 0)} | "
        f"Est. runtime: {vt.get('estimated_completed_minutes', 0)}m | Logged sessions: {vt.get('actual_session_minutes', 0)}m."
    )
    return {"message": msg, **an}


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


def _rate_media(a: RateMediaArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", f"/media/{a.media_id}/rating", body={"score": a.score, "review": a.review}, correlation_id=correlation_id)
    return {"message": f"Saved personal rating {res.get('score')}/10.", **res}


def _toggle_favorite(a: MediaIdArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", f"/media/{a.media_id}/favorite", correlation_id=correlation_id)
    return {"message": "Added to favorites." if res.get("is_favorite") else "Removed from favorites.", **res}


def _add_note(a: AddNoteArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", "/notes", body={"entity_type": "media", "entity_id": a.media_id, "content": a.content}, correlation_id=correlation_id)
    return {"message": "Added note to media.", **res}


def _mark_episode(a: MarkEpisodeArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("PATCH", f"/episodes/{a.episode_id}", body={"watched": a.watched}, correlation_id=correlation_id)
    state = "watched" if res.get("watched") else "unwatched"
    return {"message": f"Marked episode {res.get('name')} as {state}.", **res}


def _mark_season(a: MarkSeasonArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", f"/seasons/{a.season_id}/mark-watched", params={"watched": str(a.watched).lower()}, correlation_id=correlation_id)
    return {"message": f"Season updated. Progress: {res.get('watched_episodes', 0)}/{res.get('total_trackable_episodes', 0)}.", **res}


def _list_franchises(_a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    items = _call("GET", "/franchises", correlation_id=correlation_id)
    lines = [f"- {f.get('name')} ({f.get('watched_count', 0)}/{f.get('total_items', 0)} watched)" for f in items]
    return {"message": f"{len(items)} franchise(s).\n" + "\n".join(lines), "items": items}


def _create_franchise(a: FranchiseCreateArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", "/franchises", body=a.model_dump(), correlation_id=correlation_id)
    return {"message": f"Created franchise '{res.get('name')}'.", **res}


def _list_collections(_a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    items = _call("GET", "/collections", correlation_id=correlation_id)
    lines = [f"- {c.get('name')} ({c.get('watched_count', 0)}/{c.get('total_items', 0)} watched)" for c in items]
    return {"message": f"{len(items)} collection(s).\n" + "\n".join(lines), "items": items}


def _create_collection(a: CollectionCreateArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", "/collections", body=a.model_dump(), correlation_id=correlation_id)
    return {"message": f"Created collection '{res.get('name')}'.", **res}


def _tmdb_search(a: TmdbSearchArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    hits = _call("GET", "/tmdb/search", params={"q": a.q, "media_type": a.media_type}, correlation_id=correlation_id)
    lines = [
        f"- {h.get('title')} ({h.get('release_year') or 'n/a'}, {h.get('media_type')}, tmdb_id={h.get('tmdb_id')})"
        for h in hits[:10]
    ]
    return {"message": f"Found {len(hits)} TMDb result(s).\n" + "\n".join(lines), "items": hits}


def _tmdb_import(a: TmdbImportArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", "/tmdb/import", body=a.model_dump(), correlation_id=correlation_id)
    return {"message": f"Imported '{res.get('title')}' from TMDb with local cover image.", **res}


def _sync_tmdb(a: MediaIdArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", f"/media/{a.media_id}/sync-tmdb", correlation_id=correlation_id)
    return {"message": res.get("message") or "Metadata synced.", **res}


def register_entertainment_tools(server: MCPNamespaceServer) -> None:
    tool = server.register_tool
    tool("search_media", "Search and filter the personal entertainment library.", _search_media, args_model=SearchMediaArgs, read_only=True)
    tool("get_media_details", "Get full details, ratings, seasons, episodes, and notes for one title.", _get_details, args_model=MediaIdArgs, read_only=True)
    tool("add_media", "Add a movie, series, anime, or documentary to the library.", _add_media, args_model=AddMediaArgs)
    tool("update_media", "Edit metadata fields on an existing title (preserved against TMDb sync).", _update_media, args_model=UpdateMediaArgs)
    tool("delete_media", "Delete a media title from the library.", _delete_media, args_model=MediaIdArgs)
    tool("get_dashboard", "Get summary statistics and continue-watching list for entertainment.", _dashboard, read_only=True)
    tool("get_analytics", "Get viewing analytics (industry/genre/country/rating/runtime stats).", _analytics, read_only=True)
    tool("random_pick", "Pick a random movie/series matching filters for 'What should I watch tonight?'.", _random_pick, args_model=RandomPickArgs, read_only=True)
    tool("update_watch_status", "Update a media item's watchlist status (want_to_watch/watching/completed/on_hold/dropped/rewatching).", _update_status, args_model=UpdateWatchStatusArgs)
    tool("rate_media", "Set personal rating (1-10) and optional review for a title.", _rate_media, args_model=RateMediaArgs)
    tool("toggle_favorite", "Toggle favorite status for a media item.", _toggle_favorite, args_model=MediaIdArgs)
    tool("add_media_note", "Attach a personal note to a media item.", _add_note, args_model=AddNoteArgs)
    tool("mark_episode_watched", "Mark a TV/Anime/Series episode watched or unwatched.", _mark_episode, args_model=MarkEpisodeArgs)
    tool("mark_season_watched", "Mark all episodes in a season watched or unwatched.", _mark_season, args_model=MarkSeasonArgs)
    tool("list_franchises", "List franchises and their completion progress.", _list_franchises, read_only=True)
    tool("create_franchise", "Create a new franchise.", _create_franchise, args_model=FranchiseCreateArgs)
    tool("list_collections", "List custom personal collections.", _list_collections, read_only=True)
    tool("create_collection", "Create a new custom personal collection.", _create_collection, args_model=CollectionCreateArgs)
    tool("tmdb_search", "Search TMDb for movies or TV series to import.", _tmdb_search, args_model=TmdbSearchArgs, read_only=True)
    tool("tmdb_import", "Import a movie or series from TMDb (saves cover image locally).", _tmdb_import, args_model=TmdbImportArgs)
    tool("sync_tmdb", "Refresh TMDb metadata while preserving manual edits and ratings.", _sync_tmdb, args_model=MediaIdArgs)
