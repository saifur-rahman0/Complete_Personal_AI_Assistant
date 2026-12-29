"""FastAPI routes for the Personal Entertainment Library & Watchlist Management System."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Header, HTTPException, Query, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from automation_service.domain.entertainment import (
    DuplicateMediaError,
    EntertainmentNotFoundError,
    entertainment_service,
)
from automation_service.domain.entertainment_covers import cover_storage
from automation_service.integrations.tmdb import TmdbApiError, TmdbNotConfiguredError, TmdbUnreachableError
from contracts.entertainment.models import (
    AnalyticsResponse,
    BulkEpisodeWatchRequest,
    CollectionCreate,
    CollectionDetailResponse,
    CollectionItemAdd,
    CollectionResponse,
    CollectionUpdate,
    ContentType,
    CustomWatchStatus,
    CustomWatchStatusCreate,
    CustomWatchStatusUpdate,
    DashboardResponse,
    EntertainmentNoteCreate,
    EntertainmentNoteResponse,
    EntertainmentReminderCreate,
    EntertainmentReminderResponse,
    EntertainmentReminderUpdate,
    EpisodeCreate,
    EpisodeResponse,
    EpisodeUpdate,
    FavoriteToggleResponse,
    FranchiseCreate,
    FranchiseDetailResponse,
    FranchiseMemberCreate,
    FranchiseResponse,
    FranchiseUpdate,
    ImportConfirmRequest,
    ImportConfirmResponse,
    ImportPreviewRequest,
    ImportPreviewResponse,
    MediaCreate,
    MediaDetail,
    MediaRelationshipCreate,
    MediaRelationshipResponse,
    MediaUpdate,
    OrderUpdateRequest,
    PaginatedMedia,
    RandomPickRequest,
    RandomPickResponse,
    RatingResponse,
    RatingUpsertRequest,
    SeasonCreate,
    SeasonPartCreate,
    SeasonResponse,
    SeasonUpdate,
    SeriesProgressResponse,
    TaxonomyCategory,
    TaxonomyItem,
    TmdbImportRequest,
    TmdbSearchResult,
    TmdbStatusResponse,
    TmdbSyncResult,
    UniverseCreate,
    UniverseResponse,
    WatchHistoryCreate,
    WatchHistoryEntry,
    WatchlistRecord,
    WatchlistUpsertRequest,
    WatchOrderMode,
    WatchSessionCreate,
    WatchSessionResponse,
    WatchStatus,
)

router = APIRouter(prefix="/api/v1/entertainment", tags=["entertainment"])


def _uid(x_user_id: Optional[str]) -> str:
    val = (x_user_id or "default").strip()
    return val or "default"


def _handle(fn):
    try:
        return fn()
    except EntertainmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except DuplicateMediaError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except TmdbNotConfiguredError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except TmdbUnreachableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except TmdbApiError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


# ---------------------------------------------------------------------------
# Dashboard, Analytics & Taxonomies
# ---------------------------------------------------------------------------


@router.get("/dashboard", response_model=DashboardResponse)
def get_dashboard(x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.get_dashboard(user_id=_uid(x_user_id)))


@router.get("/analytics", response_model=AnalyticsResponse)
def get_analytics(x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.get_analytics(user_id=_uid(x_user_id)))


@router.get("/taxonomies", response_model=List[TaxonomyItem])
def list_taxonomies(category: Optional[TaxonomyCategory] = None):
    return _handle(lambda: entertainment_service.list_taxonomies(category))


# ---------------------------------------------------------------------------
# Media CRUD & Filtering
# ---------------------------------------------------------------------------


@router.get("/media", response_model=PaginatedMedia)
def list_media(
    q: Optional[str] = Query(default=None, max_length=200),
    content_type: Optional[ContentType] = None,
    industry: Optional[str] = None,
    language: Optional[str] = None,
    country: Optional[str] = None,
    genre: Optional[str] = None,
    release_year: Optional[int] = None,
    min_year: Optional[int] = None,
    max_year: Optional[int] = None,
    watch_status: Optional[str] = None,
    min_rating: Optional[int] = Query(default=None, ge=1, le=10),
    max_rating: Optional[int] = Query(default=None, ge=1, le=10),
    franchise_id: Optional[str] = None,
    collection_id: Optional[str] = None,
    favorite: Optional[bool] = None,
    max_runtime: Optional[int] = Query(default=None, ge=1),
    sort_by: str = "recent_added",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=24, ge=1, le=100),
    x_user_id: Optional[str] = Header(default=None),
):
    return _handle(
        lambda: entertainment_service.list_media(
            user_id=_uid(x_user_id),
            q=q,
            content_type=content_type,
            industry=industry,
            language=language,
            country=country,
            genre=genre,
            release_year=release_year,
            min_year=min_year,
            max_year=max_year,
            watch_status=watch_status,
            min_rating=min_rating,
            max_rating=max_rating,
            franchise_id=franchise_id,
            collection_id=collection_id,
            favorite=favorite,
            max_runtime=max_runtime,
            sort_by=sort_by,
            page=page,
            page_size=page_size,
        )
    )


@router.post("/media", response_model=MediaDetail, status_code=status.HTTP_201_CREATED)
def create_media(req: MediaCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.create_media(req, user_id=_uid(x_user_id)))


@router.get("/media/{media_id}", response_model=MediaDetail)
def get_media(media_id: str, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.get_media_detail(media_id, user_id=_uid(x_user_id)))


@router.patch("/media/{media_id}", response_model=MediaDetail)
def update_media(media_id: str, req: MediaUpdate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.update_media(media_id, req, user_id=_uid(x_user_id)))


@router.delete("/media/{media_id}")
def delete_media(media_id: str, x_user_id: Optional[str] = Header(default=None)):
    _handle(lambda: entertainment_service.delete_media(media_id, user_id=_uid(x_user_id)))
    return {"ok": True}


@router.post("/media/{media_id}/watchlist", response_model=WatchlistRecord)
def upsert_watchlist(media_id: str, req: WatchlistUpsertRequest, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.upsert_watchlist(media_id, req, user_id=_uid(x_user_id)))


@router.delete("/media/{media_id}/watchlist")
def remove_watchlist(media_id: str, x_user_id: Optional[str] = Header(default=None)):
    return {"ok": _handle(lambda: entertainment_service.remove_from_watchlist(media_id, user_id=_uid(x_user_id)))}


@router.post("/media/{media_id}/rating", response_model=RatingResponse)
def upsert_rating(media_id: str, req: RatingUpsertRequest, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.upsert_rating(media_id, req, user_id=_uid(x_user_id)))


@router.post("/media/{media_id}/favorite", response_model=FavoriteToggleResponse)
def toggle_favorite(media_id: str, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.toggle_favorite(media_id, user_id=_uid(x_user_id)))


@router.get("/media/{media_id}/progress", response_model=SeriesProgressResponse)
def get_series_progress(media_id: str, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.get_series_progress(media_id, user_id=_uid(x_user_id)))


@router.post("/media/{media_id}/seasons", response_model=SeasonResponse, status_code=status.HTTP_201_CREATED)
def create_season(media_id: str, req: SeasonCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.create_season(media_id, req, user_id=_uid(x_user_id)))


@router.post("/media/{media_id}/sync-tmdb", response_model=TmdbSyncResult)
def sync_media_tmdb(media_id: str, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.auto_sync_media_from_tmdb(media_id, user_id=_uid(x_user_id)))


@router.post("/media/{media_id}/auto-sync-tmdb", response_model=TmdbSyncResult)
def auto_sync_media_tmdb(media_id: str, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.auto_sync_media_from_tmdb(media_id, user_id=_uid(x_user_id)))


class LinkTmdbRequest(BaseModel):
    tmdb_id: str
    media_type: ContentType = ContentType.MOVIE
    overwrite_manual: bool = True


@router.post("/media/{media_id}/link-tmdb", response_model=MediaDetail)
def link_media_tmdb(media_id: str, req: LinkTmdbRequest, x_user_id: Optional[str] = Header(default=None)):
    return _handle(
        lambda: entertainment_service.link_media_to_tmdb(
            media_id,
            req.tmdb_id,
            req.media_type,
            user_id=_uid(x_user_id),
            overwrite_manual=req.overwrite_manual,
        )
    )


class BulkTmdbSyncRequest(BaseModel):
    limit: int = 30
    only_unlinked: bool = True


@router.post("/tmdb/bulk-sync")
def bulk_sync_tmdb(req: BulkTmdbSyncRequest = BulkTmdbSyncRequest(), x_user_id: Optional[str] = Header(default=None)):
    return _handle(
        lambda: entertainment_service.bulk_sync_tmdb(
            user_id=_uid(x_user_id),
            limit=req.limit,
            only_unlinked=req.only_unlinked,
        )
    )


# ---------------------------------------------------------------------------
# Seasons, Optional Parts & Episodes
# ---------------------------------------------------------------------------


@router.patch("/seasons/{season_id}", response_model=SeasonResponse)
def update_season(season_id: str, req: SeasonUpdate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.update_season(season_id, req, user_id=_uid(x_user_id)))


@router.post("/seasons/{season_id}/parts", response_model=SeasonResponse, status_code=status.HTTP_201_CREATED)
def create_part(season_id: str, req: SeasonPartCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.create_part(season_id, req, user_id=_uid(x_user_id)))


@router.post("/seasons/{season_id}/episodes", response_model=EpisodeResponse, status_code=status.HTTP_201_CREATED)
def create_episode(season_id: str, req: EpisodeCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.create_episode(season_id, req, user_id=_uid(x_user_id)))


@router.post("/seasons/{season_id}/mark-watched", response_model=SeriesProgressResponse)
def mark_season_watched(season_id: str, watched: bool = True, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.mark_season_watched(season_id, watched=watched, user_id=_uid(x_user_id)))


@router.patch("/episodes/{episode_id}", response_model=EpisodeResponse)
def update_episode(episode_id: str, req: EpisodeUpdate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.update_episode(episode_id, req, user_id=_uid(x_user_id)))


@router.post("/episodes/bulk-watch", response_model=List[EpisodeResponse])
def bulk_watch_episodes(req: BulkEpisodeWatchRequest, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.bulk_mark_episodes(req, user_id=_uid(x_user_id)))


# ---------------------------------------------------------------------------
# History, Sessions & Notes
# ---------------------------------------------------------------------------


@router.get("/history", response_model=List[WatchHistoryEntry])
def list_history(media_id: Optional[str] = None, limit: int = Query(default=100, ge=1, le=500), x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.list_watch_history(user_id=_uid(x_user_id), media_id=media_id, limit=limit))


@router.post("/history", response_model=WatchHistoryEntry, status_code=status.HTTP_201_CREATED)
def add_history(req: WatchHistoryCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.add_watch_history(req, user_id=_uid(x_user_id)))


@router.get("/sessions", response_model=List[WatchSessionResponse])
def list_sessions(limit: int = Query(default=100, ge=1, le=500), x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.list_watch_sessions(user_id=_uid(x_user_id), limit=limit))


@router.post("/sessions", response_model=WatchSessionResponse, status_code=status.HTTP_201_CREATED)
def add_session(req: WatchSessionCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.add_watch_session(req, user_id=_uid(x_user_id)))


@router.get("/notes", response_model=List[EntertainmentNoteResponse])
def list_notes(entity_type: str, entity_id: str, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.list_notes(entity_type, entity_id, user_id=_uid(x_user_id)))


@router.post("/notes", response_model=EntertainmentNoteResponse, status_code=status.HTTP_201_CREATED)
def add_note(req: EntertainmentNoteCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.add_note(req, user_id=_uid(x_user_id)))


# ---------------------------------------------------------------------------
# Universes, Franchises & Relationships
# ---------------------------------------------------------------------------


@router.get("/universes", response_model=List[UniverseResponse])
def list_universes(x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.list_universes(user_id=_uid(x_user_id)))


@router.post("/universes", response_model=UniverseResponse, status_code=status.HTTP_201_CREATED)
def create_universe(req: UniverseCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.create_universe(req, user_id=_uid(x_user_id)))


@router.get("/franchises", response_model=List[FranchiseResponse])
def list_franchises(x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.list_franchises(user_id=_uid(x_user_id)))


@router.post("/franchises", response_model=FranchiseResponse, status_code=status.HTTP_201_CREATED)
def create_franchise(req: FranchiseCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.create_franchise(req, user_id=_uid(x_user_id)))


@router.get("/franchises/{franchise_id}", response_model=FranchiseDetailResponse)
def get_franchise(franchise_id: str, order_mode: Optional[WatchOrderMode] = None, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.get_franchise_detail(franchise_id, user_id=_uid(x_user_id), order_mode=order_mode))


@router.patch("/franchises/{franchise_id}", response_model=FranchiseResponse)
def update_franchise(franchise_id: str, req: FranchiseUpdate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.update_franchise(franchise_id, req, user_id=_uid(x_user_id)))


@router.delete("/franchises/{franchise_id}")
def delete_franchise(franchise_id: str, x_user_id: Optional[str] = Header(default=None)):
    _handle(lambda: entertainment_service.delete_franchise(franchise_id, user_id=_uid(x_user_id)))
    return {"ok": True}


@router.post("/franchises/{franchise_id}/members", response_model=FranchiseDetailResponse)
def add_franchise_member(franchise_id: str, req: FranchiseMemberCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.add_franchise_member(franchise_id, req, user_id=_uid(x_user_id)))


@router.delete("/franchises/{franchise_id}/members/{media_id}", response_model=FranchiseDetailResponse)
def remove_franchise_member(franchise_id: str, media_id: str, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.remove_franchise_member(franchise_id, media_id, user_id=_uid(x_user_id)))


@router.post("/franchises/{franchise_id}/order", response_model=FranchiseDetailResponse)
def update_franchise_order(franchise_id: str, req: OrderUpdateRequest, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.update_franchise_order(franchise_id, req, user_id=_uid(x_user_id)))


@router.post("/relationships", response_model=MediaRelationshipResponse, status_code=status.HTTP_201_CREATED)
def create_relationship(req: MediaRelationshipCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.create_relationship(req, user_id=_uid(x_user_id)))


@router.delete("/relationships/{rel_id}")
def delete_relationship(rel_id: str, x_user_id: Optional[str] = Header(default=None)):
    _handle(lambda: entertainment_service.delete_relationship(rel_id, user_id=_uid(x_user_id)))
    return {"ok": True}


# ---------------------------------------------------------------------------
# Collections
# ---------------------------------------------------------------------------


@router.get("/collections", response_model=List[CollectionResponse])
def list_collections(x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.list_collections(user_id=_uid(x_user_id)))


@router.post("/collections", response_model=CollectionResponse, status_code=status.HTTP_201_CREATED)
def create_collection(req: CollectionCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.create_collection(req, user_id=_uid(x_user_id)))


@router.post("/collections/auto-organize")
def auto_organize_collections(x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.auto_organize_collections(user_id=_uid(x_user_id)))


# ---------------------------------------------------------------------------
# Customizable Watch Statuses
# ---------------------------------------------------------------------------


@router.get("/statuses", response_model=List[CustomWatchStatus])
def list_statuses(x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.list_watch_statuses(user_id=_uid(x_user_id)))


@router.post("/statuses", response_model=CustomWatchStatus, status_code=status.HTTP_201_CREATED)
def create_status(req: CustomWatchStatusCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.create_watch_status(req, user_id=_uid(x_user_id)))


@router.patch("/statuses/{status_id}", response_model=CustomWatchStatus)
def update_status(status_id: str, req: CustomWatchStatusUpdate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.update_watch_status(status_id, req, user_id=_uid(x_user_id)))


@router.delete("/statuses/{status_id}")
def delete_status(status_id: str, x_user_id: Optional[str] = Header(default=None)):
    _handle(lambda: entertainment_service.delete_watch_status(status_id, user_id=_uid(x_user_id)))
    return {"ok": True}


@router.get("/collections/{collection_id}", response_model=CollectionDetailResponse)
def get_collection(collection_id: str, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.get_collection_detail(collection_id, user_id=_uid(x_user_id)))


@router.patch("/collections/{collection_id}", response_model=CollectionResponse)
def update_collection(collection_id: str, req: CollectionUpdate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.update_collection(collection_id, req, user_id=_uid(x_user_id)))


@router.delete("/collections/{collection_id}")
def delete_collection(collection_id: str, x_user_id: Optional[str] = Header(default=None)):
    _handle(lambda: entertainment_service.delete_collection(collection_id, user_id=_uid(x_user_id)))
    return {"ok": True}


@router.post("/collections/{collection_id}/items", response_model=CollectionDetailResponse)
def add_collection_item(collection_id: str, req: CollectionItemAdd, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.add_collection_item(collection_id, req, user_id=_uid(x_user_id)))


@router.delete("/collections/{collection_id}/items/{media_id}", response_model=CollectionDetailResponse)
def remove_collection_item(collection_id: str, media_id: str, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.remove_collection_item(collection_id, media_id, user_id=_uid(x_user_id)))


@router.post("/collections/{collection_id}/reorder", response_model=CollectionDetailResponse)
def reorder_collection(collection_id: str, req: OrderUpdateRequest, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.reorder_collection(collection_id, req, user_id=_uid(x_user_id)))


# ---------------------------------------------------------------------------
# Reminders & Random Watch Picker
# ---------------------------------------------------------------------------


@router.get("/reminders", response_model=List[EntertainmentReminderResponse])
def list_reminders(include_completed: bool = False, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.list_reminders(user_id=_uid(x_user_id), include_completed=include_completed))


@router.post("/reminders", response_model=EntertainmentReminderResponse, status_code=status.HTTP_201_CREATED)
def create_reminder(req: EntertainmentReminderCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.create_reminder(req, user_id=_uid(x_user_id)))


@router.patch("/reminders/{reminder_id}", response_model=EntertainmentReminderResponse)
def update_reminder(reminder_id: str, req: EntertainmentReminderUpdate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.update_reminder(reminder_id, req, user_id=_uid(x_user_id)))


@router.delete("/reminders/{reminder_id}")
def delete_reminder(reminder_id: str, x_user_id: Optional[str] = Header(default=None)):
    _handle(lambda: entertainment_service.delete_reminder(reminder_id, user_id=_uid(x_user_id)))
    return {"ok": True}


@router.post("/random-pick", response_model=RandomPickResponse)
def random_pick(req: RandomPickRequest, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.random_pick(req, user_id=_uid(x_user_id)))


# ---------------------------------------------------------------------------
# TMDb & Microsoft To Do Import
# ---------------------------------------------------------------------------


@router.get("/tmdb/status", response_model=TmdbStatusResponse)
def tmdb_status():
    return _handle(entertainment_service.get_tmdb_status)


@router.get("/tmdb/search", response_model=List[TmdbSearchResult])
def tmdb_search(q: str = Query(..., min_length=1, max_length=200), media_type: str = "multi"):
    return _handle(lambda: entertainment_service.search_tmdb(q, media_type=media_type))


@router.post("/tmdb/import", response_model=MediaDetail, status_code=status.HTTP_201_CREATED)
def tmdb_import(req: TmdbImportRequest, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.import_from_tmdb(req, user_id=_uid(x_user_id)))


@router.post("/import/preview", response_model=ImportPreviewResponse)
def import_preview(req: ImportPreviewRequest, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.preview_import(req, user_id=_uid(x_user_id)))


@router.post("/import/confirm", response_model=ImportConfirmResponse)
def import_confirm(req: ImportConfirmRequest, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.confirm_import(req, user_id=_uid(x_user_id)))


# ---------------------------------------------------------------------------
# Local Cover Image Storage
# ---------------------------------------------------------------------------


class CoverUploadRequest(BaseModel):
    kind: str = "poster"
    url: Optional[str] = None
    image_base64: Optional[str] = None
    content_type: str = ""


@router.get("/covers/{filename}")
def get_cover_file(filename: str):
    found = cover_storage.get_file(filename)
    if not found:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cover image not found.")
    path, media_type = found
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "public, max-age=86400"})


@router.post("/media/{media_id}/cover", response_model=MediaDetail)
def save_media_cover(media_id: str, req: CoverUploadRequest, x_user_id: Optional[str] = Header(default=None)):
    return _handle(
        lambda: entertainment_service.save_media_cover(
            media_id,
            user_id=_uid(x_user_id),
            kind=req.kind,
            image_base64=req.image_base64,
            content_type=req.content_type,
            url=req.url,
        )
    )


@router.post("/covers/backfill")
def backfill_covers(x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: entertainment_service.backfill_remote_covers(user_id=_uid(x_user_id)))
