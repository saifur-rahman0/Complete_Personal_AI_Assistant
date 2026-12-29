"""Full-featured MCP tools for the Personal Entertainment Library & Watchlist module."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from mcp_core.server import MCPNamespaceServer
from mcp_hub import planner_tools

_TYPES_HELP = "movie | tv_series | web_series | anime | documentary | short_film | reality_show | tv_show | other"
_STATUS_HELP = "want_to_watch | watching | completed | on_hold | dropped | rewatching"
_SEASON_STATUS_HELP = "upcoming | airing | completed | cancelled | unknown"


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


class LogSessionArgs(BaseModel):
    media_id: str = Field(..., min_length=1)
    duration_minutes: int = Field(..., ge=1, le=1440)
    notes: str = ""


class AddSeasonArgs(BaseModel):
    media_id: str = Field(..., min_length=1)
    season_number: int = Field(..., ge=0, le=500)
    name: str = Field(..., min_length=1, max_length=200)
    release_date: Optional[str] = None
    episode_count: Optional[int] = Field(default=None, ge=0)
    status: str = Field(default="unknown", description=_SEASON_STATUS_HELP)


class UpdateSeasonArgs(BaseModel):
    season_id: str = Field(..., min_length=1)
    name: Optional[str] = None
    release_date: Optional[str] = None
    episode_count: Optional[int] = Field(default=None, ge=0)
    status: Optional[str] = Field(default=None, description=_SEASON_STATUS_HELP)


class AddPartArgs(BaseModel):
    season_id: str = Field(..., min_length=1)
    part_number: int = Field(..., ge=1, le=100)
    name: str = Field(..., min_length=1, max_length=200)
    release_date: Optional[str] = None
    episode_count: Optional[int] = Field(default=None, ge=0)


class AddEpisodeArgs(BaseModel):
    season_id: str = Field(..., min_length=1)
    episode_number: int = Field(..., ge=0, le=10000)
    name: str = Field(..., min_length=1, max_length=300)
    part_id: Optional[str] = None
    air_date: Optional[str] = None
    runtime_minutes: Optional[int] = Field(default=None, ge=0)


class UpdateEpisodeArgs(BaseModel):
    episode_id: str = Field(..., min_length=1)
    name: Optional[str] = None
    air_date: Optional[str] = None
    runtime_minutes: Optional[int] = Field(default=None, ge=0)
    watched: Optional[bool] = None
    notes: Optional[str] = None


class MarkEpisodeArgs(BaseModel):
    episode_id: str = Field(..., min_length=1)
    watched: bool = True


class MarkSeasonArgs(BaseModel):
    season_id: str = Field(..., min_length=1)
    watched: bool = True


class FranchiseCreateArgs(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""


class FranchiseUpdateArgs(BaseModel):
    franchise_id: str = Field(..., min_length=1)
    name: Optional[str] = None
    description: Optional[str] = None
    notes: Optional[str] = None


class FranchiseIdArgs(BaseModel):
    franchise_id: str = Field(..., min_length=1)


class FranchiseMemberArgs(BaseModel):
    franchise_id: str = Field(..., min_length=1)
    media_id: str = Field(..., min_length=1)
    role_label: str = ""


class CollectionCreateArgs(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""


class CollectionUpdateArgs(BaseModel):
    collection_id: str = Field(..., min_length=1)
    name: Optional[str] = None
    description: Optional[str] = None
    notes: Optional[str] = None


class CollectionIdArgs(BaseModel):
    collection_id: str = Field(..., min_length=1)


class CollectionItemArgs(BaseModel):
    collection_id: str = Field(..., min_length=1)
    media_id: str = Field(..., min_length=1)


class ReminderCreateArgs(BaseModel):
    title: str = Field(..., min_length=1, max_length=240)
    remind_at: str = Field(..., min_length=1, max_length=40)
    media_id: Optional[str] = None
    notes: str = ""


class ReminderUpdateArgs(BaseModel):
    reminder_id: str = Field(..., min_length=1)
    title: Optional[str] = None
    remind_at: Optional[str] = None
    completed: Optional[bool] = None
    notes: Optional[str] = None


class ReminderIdArgs(BaseModel):
    reminder_id: str = Field(..., min_length=1)


class TmdbSearchArgs(BaseModel):
    q: str = Field(..., min_length=1, max_length=200)
    media_type: str = Field(default="multi", description="multi | movie | tv")


class TmdbImportArgs(BaseModel):
    tmdb_id: str = Field(..., min_length=1, max_length=40)
    media_type: str = Field(default="movie", description="movie | tv_series | anime | web_series")
    add_to_watchlist: bool = True
    watchlist_status: str = Field(default="want_to_watch", description=_STATUS_HELP)
    import_seasons: bool = True


class BulkTmdbSyncArgs(BaseModel):
    limit: int = Field(default=25, ge=1, le=200)
    only_unlinked: bool = True


def _call(
    method: str,
    path: str,
    body: Any = None,
    *,
    params: Optional[Dict[str, Any]] = None,
    correlation_id: Optional[str] = None,
    timeout: float = 15.0,
) -> Any:
    cleaned = {k: v for k, v in (params or {}).items() if v is not None}
    return planner_tools.service_call(
        method,
        f"/api/v1/entertainment{path}",
        body,
        params=cleaned,
        correlation_id=correlation_id,
        timeout=timeout,
    )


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
    seasons = m.get("seasons") or []
    s_info = f" Seasons: {len(seasons)}." if seasons else ""
    msg = (
        f"{m.get('title')} ({m.get('release_year') or 'n/a'}, {m.get('content_type')}) | "
        f"Status: {m.get('watch_status') or 'library'} | Rating: {rating} | "
        f"Genres: {genres} | Industry: {ind}.{s_info}"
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
    res = _call("POST", f"/media/{a.media_id}/watchlist", body={"status": a.status, "priority": a.priority, "notes": a.notes}, correlation_id=correlation_id)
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


def _log_session(a: LogSessionArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", "/sessions", body=a.model_dump(), correlation_id=correlation_id)
    return {"message": f"Logged {a.duration_minutes}m watch session.", **res}


def _add_season(a: AddSeasonArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", f"/media/{a.media_id}/seasons", body=a.model_dump(exclude_none=True, exclude={"media_id"}), correlation_id=correlation_id)
    return {"message": f"Added {res.get('name')} (id {res.get('id')}).", **res}


def _update_season(a: UpdateSeasonArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    body = a.model_dump(exclude_none=True, exclude={"season_id"})
    res = _call("PATCH", f"/seasons/{a.season_id}", body=body, correlation_id=correlation_id)
    return {"message": f"Updated {res.get('name')} (date: {res.get('release_date') or 'n/a'}, status: {res.get('status')}).", **res}


def _add_part(a: AddPartArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", f"/seasons/{a.season_id}/parts", body=a.model_dump(exclude_none=True, exclude={"season_id"}), correlation_id=correlation_id)
    return {"message": f"Added part '{a.name}' to season.", **res}


def _add_episode(a: AddEpisodeArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", f"/seasons/{a.season_id}/episodes", body=a.model_dump(exclude_none=True, exclude={"season_id"}), correlation_id=correlation_id)
    return {"message": f"Added episode E{res.get('episode_number')} '{res.get('name')}' (id {res.get('id')}).", **res}


def _update_episode(a: UpdateEpisodeArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    body = a.model_dump(exclude_none=True, exclude={"episode_id"})
    res = _call("PATCH", f"/episodes/{a.episode_id}", body=body, correlation_id=correlation_id)
    return {"message": f"Updated episode '{res.get('name')}'.", **res}


def _mark_episode(a: MarkEpisodeArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("PATCH", f"/episodes/{a.episode_id}", body={"watched": a.watched}, correlation_id=correlation_id)
    return {"message": f"Marked episode {res.get('name')} as {'watched' if res.get('watched') else 'unwatched'}.", **res}


def _mark_season(a: MarkSeasonArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", f"/seasons/{a.season_id}/mark-watched", params={"watched": str(a.watched).lower()}, correlation_id=correlation_id)
    return {"message": f"Season updated. Progress: {res.get('watched_episodes', 0)}/{res.get('total_trackable_episodes', 0)}.", **res}


def _list_franchises(_a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    items = _call("GET", "/franchises", correlation_id=correlation_id)
    lines = [f"- {f.get('name')} ({f.get('watched_count', 0)}/{f.get('total_items', 0)} watched, id {f.get('id')})" for f in items[:25]]
    return {"message": f"{len(items)} franchise(s).\n" + "\n".join(lines), "items": items}


def _create_franchise(a: FranchiseCreateArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", "/franchises", body=a.model_dump(), correlation_id=correlation_id)
    return {"message": f"Created franchise '{res.get('name')}' (id {res.get('id')}).", **res}


def _update_franchise(a: FranchiseUpdateArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    body = a.model_dump(exclude_none=True, exclude={"franchise_id"})
    res = _call("PATCH", f"/franchises/{a.franchise_id}", body=body, correlation_id=correlation_id)
    return {"message": f"Updated franchise '{res.get('name')}'.", **res}


def _delete_franchise(a: FranchiseIdArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    _call("DELETE", f"/franchises/{a.franchise_id}", correlation_id=correlation_id)
    return {"message": f"Deleted franchise '{a.franchise_id}'.", "ok": True}


def _add_franchise_member(a: FranchiseMemberArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", f"/franchises/{a.franchise_id}/members", body={"media_id": a.media_id, "role_label": a.role_label}, correlation_id=correlation_id)
    return {"message": f"Added media to franchise '{res.get('name')}'.", **res}


def _remove_franchise_member(a: FranchiseMemberArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("DELETE", f"/franchises/{a.franchise_id}/members/{a.media_id}", correlation_id=correlation_id)
    return {"message": f"Removed media from franchise '{res.get('name')}'.", **res}


def _list_collections(_a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    items = _call("GET", "/collections", correlation_id=correlation_id)
    lines = [f"- {c.get('name')} ({c.get('watched_count', 0)}/{c.get('total_items', 0)} watched, id {c.get('id')})" for c in items]
    return {"message": f"{len(items)} collection(s).\n" + "\n".join(lines), "items": items}


def _create_collection(a: CollectionCreateArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", "/collections", body=a.model_dump(), correlation_id=correlation_id)
    return {"message": f"Created collection '{res.get('name')}' (id {res.get('id')}).", **res}


def _update_collection(a: CollectionUpdateArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    body = a.model_dump(exclude_none=True, exclude={"collection_id"})
    res = _call("PATCH", f"/collections/{a.collection_id}", body=body, correlation_id=correlation_id)
    return {"message": f"Updated collection '{res.get('name')}'.", **res}


def _delete_collection(a: CollectionIdArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    _call("DELETE", f"/collections/{a.collection_id}", correlation_id=correlation_id)
    return {"message": f"Deleted collection '{a.collection_id}'.", "ok": True}


def _add_collection_item(a: CollectionItemArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", f"/collections/{a.collection_id}/items", body={"media_id": a.media_id}, correlation_id=correlation_id)
    return {"message": f"Added media to collection '{res.get('name')}'.", **res}


def _remove_collection_item(a: CollectionItemArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("DELETE", f"/collections/{a.collection_id}/items/{a.media_id}", correlation_id=correlation_id)
    return {"message": f"Removed media from collection '{res.get('name')}'.", **res}


def _list_reminders(_a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    items = _call("GET", "/reminders", params={"include_completed": "false"}, correlation_id=correlation_id)
    lines = [f"- {r.get('title')} ({r.get('remind_at')}, id {r.get('id')})" for r in items]
    return {"message": f"{len(items)} reminder(s).\n" + "\n".join(lines), "items": items}


def _create_reminder(a: ReminderCreateArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", "/reminders", body=a.model_dump(exclude_none=True), correlation_id=correlation_id)
    return {"message": f"Created reminder '{res.get('title')}' for {res.get('remind_at')}.", **res}


def _update_reminder(a: ReminderUpdateArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    body = a.model_dump(exclude_none=True, exclude={"reminder_id"})
    res = _call("PATCH", f"/reminders/{a.reminder_id}", body=body, correlation_id=correlation_id)
    return {"message": f"Updated reminder '{res.get('title')}'.", **res}


def _delete_reminder(a: ReminderIdArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    _call("DELETE", f"/reminders/{a.reminder_id}", correlation_id=correlation_id)
    return {"message": f"Deleted reminder '{a.reminder_id}'.", "ok": True}


def _tmdb_search(a: TmdbSearchArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    hits = _call("GET", "/tmdb/search", params={"q": a.q, "media_type": a.media_type}, correlation_id=correlation_id)
    lines = [f"- {h.get('title')} ({h.get('release_year') or 'n/a'}, {h.get('media_type')}, tmdb_id={h.get('tmdb_id')})" for h in hits[:10]]
    return {"message": f"Found {len(hits)} TMDb result(s).\n" + "\n".join(lines), "items": hits}


def _tmdb_import(a: TmdbImportArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", "/tmdb/import", body=a.model_dump(), correlation_id=correlation_id, timeout=30.0)
    return {"message": f"Imported '{res.get('title')}' from TMDb with local cover image.", **res}


def _sync_tmdb(a: MediaIdArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", f"/media/{a.media_id}/auto-sync-tmdb", correlation_id=correlation_id, timeout=30.0)
    return {"message": res.get("message") or "Metadata synced.", **res}


class LinkTmdbArgs(BaseModel):
    media_id: str = Field(..., min_length=1)
    tmdb_id: str = Field(..., min_length=1, max_length=40)
    media_type: str = Field(default="movie", description=_TYPES_HELP)


def _link_tmdb(a: LinkTmdbArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call(
        "POST",
        f"/media/{a.media_id}/link-tmdb",
        body={"tmdb_id": a.tmdb_id, "media_type": a.media_type, "overwrite_manual": True},
        correlation_id=correlation_id,
        timeout=30.0,
    )
    return {"message": f"Linked '{res.get('title')}' to TMDb #{a.tmdb_id} and saved cover locally.", **res}


def _bulk_sync_tmdb(a: BulkTmdbSyncArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", "/tmdb/bulk-sync", body=a.model_dump(), correlation_id=correlation_id, timeout=120.0)
    msg = res.get("message") or (
        f"TMDb sync done: {res.get('synced', 0)} synced, {res.get('unmatched', 0)} unmatched, "
        f"{res.get('errors', 0)} errors, {res.get('remaining', 0)} remaining."
    )
    return {"message": msg, **res}


def _backfill_covers(_a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", "/covers/backfill", correlation_id=correlation_id, timeout=120.0)
    return {"message": f"Cached {res.get('downloaded', 0)} cover(s) locally ({res.get('already_local', 0)} already saved).", **res}


def _auto_organize_collections(_a: Any, correlation_id: Optional[str] = None) -> Dict[str, Any]:
    res = _call("POST", "/collections/auto-organize", correlation_id=correlation_id, timeout=60.0)
    return {"message": res.get("message") or "Collections organized.", **res}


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
    tool("update_watch_status", "Update a media item's watchlist status.", _update_status, args_model=UpdateWatchStatusArgs)
    tool("rate_media", "Set personal rating (1-10) and optional review for a title.", _rate_media, args_model=RateMediaArgs)
    tool("toggle_favorite", "Toggle favorite status for a media item.", _toggle_favorite, args_model=MediaIdArgs)
    tool("add_media_note", "Attach a personal note to a media item.", _add_note, args_model=AddNoteArgs)
    tool("log_watch_session", "Log an actual watch session duration in minutes.", _log_session, args_model=LogSessionArgs)
    tool("add_season", "Add a season (with optional release date/year & episode count) to a series.", _add_season, args_model=AddSeasonArgs)
    tool("update_season", "Edit a season's name, release year/date, status, or episode count.", _update_season, args_model=UpdateSeasonArgs)
    tool("add_part", "Add an optional Part inside a season.", _add_part, args_model=AddPartArgs)
    tool("add_episode", "Add an episode to a season (optionally inside a part).", _add_episode, args_model=AddEpisodeArgs)
    tool("update_episode", "Edit episode name, air date, runtime, watched flag, or notes.", _update_episode, args_model=UpdateEpisodeArgs)
    tool("mark_episode_watched", "Mark a TV/Anime/Series episode watched or unwatched.", _mark_episode, args_model=MarkEpisodeArgs)
    tool("mark_season_watched", "Mark all episodes in a season watched or unwatched.", _mark_season, args_model=MarkSeasonArgs)
    tool("list_franchises", "List franchises and their completion progress.", _list_franchises, read_only=True)
    tool("create_franchise", "Create a new franchise.", _create_franchise, args_model=FranchiseCreateArgs)
    tool("update_franchise", "Edit a franchise's name, description, or notes.", _update_franchise, args_model=FranchiseUpdateArgs)
    tool("delete_franchise", "Delete a franchise.", _delete_franchise, args_model=FranchiseIdArgs)
    tool("add_franchise_member", "Add a movie or series to a franchise.", _add_franchise_member, args_model=FranchiseMemberArgs)
    tool("remove_franchise_member", "Remove a movie or series from a franchise.", _remove_franchise_member, args_model=FranchiseMemberArgs)
    tool("list_collections", "List custom personal collections.", _list_collections, read_only=True)
    tool("create_collection", "Create a new custom personal collection.", _create_collection, args_model=CollectionCreateArgs)
    tool("update_collection", "Edit a collection's name, description, or notes.", _update_collection, args_model=CollectionUpdateArgs)
    tool("delete_collection", "Delete a custom collection.", _delete_collection, args_model=CollectionIdArgs)
    tool("add_collection_item", "Add a media item to a collection.", _add_collection_item, args_model=CollectionItemArgs)
    tool("remove_collection_item", "Remove a media item from a collection.", _remove_collection_item, args_model=CollectionItemArgs)
    tool("list_reminders", "List entertainment watch/release reminders.", _list_reminders, read_only=True)
    tool("create_reminder", "Create an entertainment release/watch reminder.", _create_reminder, args_model=ReminderCreateArgs)
    tool("update_reminder", "Update or complete an entertainment reminder.", _update_reminder, args_model=ReminderUpdateArgs)
    tool("delete_reminder", "Delete an entertainment reminder.", _delete_reminder, args_model=ReminderIdArgs)
    tool("tmdb_search", "Search TMDb for movies or TV series to import.", _tmdb_search, args_model=TmdbSearchArgs, read_only=True)
    tool("tmdb_import", "Import a movie or series from TMDb (saves cover image locally).", _tmdb_import, args_model=TmdbImportArgs)
    tool("sync_tmdb", "Auto-match & sync one title with TMDb, caching cover image locally.", _sync_tmdb, args_model=MediaIdArgs)
    tool("link_tmdb", "Explicitly link a local media record to a chosen TMDb ID and save its cover locally.", _link_tmdb, args_model=LinkTmdbArgs)
    tool("bulk_sync_tmdb", "Auto-match & sync a batch of unlinked titles with TMDb and save covers locally.", _bulk_sync_tmdb, args_model=BulkTmdbSyncArgs)
    tool("auto_organize_collections", "Actually create and populate smart genre/favorites/top-rated collections from the library database.", _auto_organize_collections)
    tool("backfill_covers", "Download and cache all remaining remote cover images locally.", _backfill_covers)
