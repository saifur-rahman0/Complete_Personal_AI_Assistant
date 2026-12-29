"""Business logic for the Personal Entertainment Library & Watchlist Management System."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import io
import json
import math
import random
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from automation_service.domain.entertainment_covers import CoverStorage, cover_storage, is_local_cover_url
from automation_service.integrations.tmdb import TmdbClient, TmdbNotConfiguredError, TmdbUnreachableError
from automation_service.repository.sqlite_entertainment import (
    SqliteEntertainmentRepository,
    sqlite_entertainment,
)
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
    DistributionBucket,
    EntertainmentNoteCreate,
    EntertainmentNoteResponse,
    EntertainmentReminderCreate,
    EntertainmentReminderResponse,
    EntertainmentReminderUpdate,
    EpisodeCreate,
    EpisodeResponse,
    EpisodeUpdate,
    ExternalIdInput,
    FavoriteToggleResponse,
    FranchiseCreate,
    FranchiseDetailResponse,
    FranchiseMemberCreate,
    FranchiseMemberResponse,
    FranchiseResponse,
    FranchiseStatItem,
    FranchiseUpdate,
    ImportConfirmRequest,
    ImportConfirmResponse,
    ImportItemAction,
    ImportPreviewItem,
    ImportPreviewRequest,
    ImportPreviewResponse,
    ImportSourceFormat,
    MediaCreate,
    MediaDetail,
    MediaRelationshipCreate,
    MediaRelationshipResponse,
    MediaSummary,
    MediaUpdate,
    MonthlyActivityPoint,
    OrderUpdateRequest,
    PaginatedMedia,
    PriorityLevel,
    RandomPickRequest,
    RandomPickResponse,
    RatingResponse,
    RatingUpsertRequest,
    SeasonCreate,
    SeasonPartCreate,
    SeasonProgressResponse,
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

_SERIES_TYPES = {
    ContentType.TV_SERIES,
    ContentType.WEB_SERIES,
    ContentType.ANIME,
    ContentType.REALITY_SHOW,
    ContentType.TV_SHOW,
}

_PROTECTED_SYNC_FIELDS = {
    "title",
    "original_title",
    "overview",
    "poster_url",
    "backdrop_url",
    "release_date",
    "release_year",
    "runtime_minutes",
    "original_language",
    "director",
    "genres",
    "countries",
    "languages",
}


class EntertainmentNotFoundError(LookupError):
    """Raised when a requested entertainment entity does not exist."""


class DuplicateMediaError(ValueError):
    """Raised when creating a media record with an already-existing external ID."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_dt(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _loads_list(raw: Optional[str]) -> List[Any]:
    if not raw:
        return []
    try:
        v = json.loads(raw)
        return v if isinstance(v, list) else []
    except (ValueError, TypeError):
        return []


def _pct(done: int, total: int) -> Optional[float]:
    if total <= 0:
        return None
    return round(done * 100.0 / total, 1)


def _infer_type_from_text(title: str, list_name: str) -> ContentType:
    blob = f"{title} {list_name}".lower()
    if any(k in blob for k in ("anime", "ova", "manga")):
        return ContentType.ANIME
    if "web series" in blob:
        return ContentType.WEB_SERIES
    if any(k in blob for k in ("documentary", "docuseries", "doc ")):
        return ContentType.DOCUMENTARY
    if "short film" in blob:
        return ContentType.SHORT_FILM
    if "reality" in blob:
        return ContentType.REALITY_SHOW
    if any(k in blob for k in ("tv series", "series", "season", "episode", "k-drama", "kdrama", "drama")):
        return ContentType.TV_SERIES
    if "tv show" in blob:
        return ContentType.TV_SHOW
    return ContentType.MOVIE


def _clean_import_title(raw: str) -> str:
    s = re.sub(r"^[\s\-*•\[\]xX]+", "", (raw or "").strip())
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _map_import_status(raw_status: str, *, is_completed_flag: Optional[bool] = None) -> Tuple[Optional[WatchStatus], bool]:
    """Maps To Do status text safely. Never silently marks ambiguous items as completed."""
    s = (raw_status or "").strip().lower()
    if any(tok in s for tok in ("maybe", "?", "partial", "half", "started?", "check")):
        return None, True
    if s in ("completed", "complete", "done", "watched", "finished"):
        return WatchStatus.COMPLETED, False
    if s in ("watching", "inprogress", "in progress", "current"):
        return WatchStatus.WATCHING, False
    if s in ("on hold", "on_hold", "paused", "hold", "waitingonothers"):
        return WatchStatus.ON_HOLD, False
    if s in ("dropped", "abandoned", "cancelled", "canceled"):
        return WatchStatus.DROPPED, False
    if s in ("rewatching", "rewatch"):
        return WatchStatus.REWATCHING, False
    if s in ("", "notstarted", "not started", "want to watch", "want_to_watch", "to watch", "pending", "todo", "active", "open"):
        if is_completed_flag is True:
            return WatchStatus.COMPLETED, False
        return WatchStatus.WANT_TO_WATCH, False
    return None, True


class EntertainmentService:
    def __init__(
        self,
        repo: Optional[SqliteEntertainmentRepository] = None,
        tmdb_client: Optional[TmdbClient] = None,
        covers: Optional[CoverStorage] = None,
    ) -> None:
        self.repo = repo or sqlite_entertainment
        self.tmdb = tmdb_client or TmdbClient(self.repo)
        self.covers = covers or (
            CoverStorage(covers_dir=self.repo.db_path.parent / "entertainment_covers")
            if repo is not None
            else cover_storage
        )

    def _localize_cover_fields(
        self,
        poster_url: Optional[str],
        backdrop_url: Optional[str],
    ) -> Tuple[Optional[str], Optional[str]]:
        local_poster = self.covers.download_url(poster_url, prefix="poster") if poster_url else None
        local_backdrop = self.covers.download_url(backdrop_url, prefix="backdrop") if backdrop_url else None
        return local_poster, local_backdrop

    # ------------------------------------------------------------------
    # Hydration helpers
    # ------------------------------------------------------------------

    def _build_summary(self, row: Any, maps: Dict[str, Any]) -> MediaSummary:
        mid = row["id"]
        wl = maps["watchlist"].get(mid)
        rt = maps["ratings"].get(mid)
        w_ep, t_ep = maps["ep_counts"].get(mid, (0, 0))
        ct = ContentType(row["content_type"])
        prog = _pct(w_ep, t_ep) if t_ep > 0 else (100.0 if wl and wl["status"] == WatchStatus.COMPLETED.value else None)
        return MediaSummary(
            id=mid,
            user_id=row["user_id"],
            title=row["title"],
            original_title=row["original_title"],
            content_type=ct,
            overview=row["overview"] or "",
            poster_url=row["poster_url"],
            backdrop_url=row["backdrop_url"],
            release_date=row["release_date"],
            release_year=row["release_year"],
            runtime_minutes=row["runtime_minutes"],
            original_language=row["original_language"],
            content_rating=row["content_rating"],
            genres=maps["taxonomies"]["genre"].get(mid, []),
            industries=maps["taxonomies"]["industry"].get(mid, []),
            languages=maps["taxonomies"]["language"].get(mid, []),
            countries=maps["taxonomies"]["country"].get(mid, []),
            watch_status=str(wl["status"]) if wl else None,
            priority=PriorityLevel(wl["priority"]) if wl else None,
            personal_rating=int(rt["score"]) if rt else None,
            external_rating=maps["ext_ratings"].get(mid),
            is_favorite=mid in maps["favorites"],
            rewatch_count=int(wl["rewatch_count"] or 0) if wl else 0,
            progress_pct=prog,
            watched_episodes=w_ep,
            total_episodes=t_ep,
            franchise_names=maps["franchises"].get(mid, []),
            metadata_provider=row["metadata_provider"] or "manual",
            created_at=_parse_dt(row["created_at"]) or _utc_now(),
            updated_at=_parse_dt(row["updated_at"]) or _utc_now(),
        )

    def _summary_map(self, user_id: str) -> Tuple[Dict[str, MediaSummary], Dict[str, Any]]:
        rows = self.repo.list_media_rows(user_id)
        maps = self.repo.load_hydration_maps(user_id)
        return {r["id"]: self._build_summary(r, maps) for r in rows}, maps

    def _build_series_progress(self, media_id: str, seasons: List[SeasonResponse]) -> SeriesProgressResponse:
        watched_total = 0
        trackable_total = 0
        next_ep: Optional[EpisodeResponse] = None
        season_stats: List[SeasonProgressResponse] = []
        for s in seasons:
            all_eps: List[EpisodeResponse] = []
            for p in s.parts:
                all_eps.extend(p.episodes)
            all_eps.extend(s.episodes)
            all_eps.sort(key=lambda e: e.episode_number)
            for ep in all_eps:
                if next_ep is None and not ep.watched:
                    next_ep = ep
            w = s.watched_episodes
            t = s.total_trackable_episodes
            watched_total += w
            trackable_total += t
            season_stats.append(
                SeasonProgressResponse(
                    season_id=s.id,
                    season_number=s.season_number,
                    name=s.name,
                    watched_episodes=w,
                    unwatched_episodes=max(0, t - w),
                    total_trackable_episodes=t,
                    completion_pct=_pct(w, t),
                )
            )
        return SeriesProgressResponse(
            media_id=media_id,
            watched_episodes=watched_total,
            unwatched_episodes=max(0, trackable_total - watched_total),
            total_trackable_episodes=trackable_total,
            completion_pct=_pct(watched_total, trackable_total),
            next_unwatched_episode=next_ep,
            seasons=season_stats,
        )

    def _is_completed(self, s: MediaSummary) -> bool:
        return s.watch_status == WatchStatus.COMPLETED

    # ------------------------------------------------------------------
    # Taxonomies
    # ------------------------------------------------------------------

    def list_taxonomies(self, category: Optional[TaxonomyCategory] = None) -> List[TaxonomyItem]:
        return self.repo.list_taxonomies(category)

    # ------------------------------------------------------------------
    # Media CRUD & Search
    # ------------------------------------------------------------------

    def _create_media_id(self, req: MediaCreate, *, user_id: str = "default") -> str:
        for ext in req.external_ids:
            existing_id = self.repo.find_media_by_external_id(ext.provider, ext.external_id, user_id)
            if existing_id:
                raise DuplicateMediaError(
                    f"Media with {ext.provider}:{ext.external_id} already exists (id={existing_id})."
                )
        poster_url, backdrop_url = self._localize_cover_fields(req.poster_url, req.backdrop_url)
        media_id = self.repo.create_media_record(
            user_id=user_id,
            fields={
                "title": req.title.strip(),
                "original_title": req.original_title,
                "content_type": req.content_type,
                "overview": req.overview,
                "poster_url": poster_url,
                "backdrop_url": backdrop_url,
                "release_date": req.release_date,
                "release_year": req.release_year,
                "runtime_minutes": req.runtime_minutes,
                "original_language": req.original_language,
                "content_rating": req.content_rating,
                "director": req.director,
                "production_companies": req.production_companies,
                "cast": req.cast,
                "crew": req.crew,
                "manually_edited_fields": [],
                "metadata_provider": req.metadata_provider,
                "metadata_synced_at": req.metadata_synced_at,
            },
            genres=req.genres,
            industries=req.industries,
            languages=req.languages,
            countries=req.countries,
            external_ids=req.external_ids,
        )
        if req.add_to_watchlist:
            self.upsert_watchlist(
                media_id,
                WatchlistUpsertRequest(status=req.watchlist_status, priority=req.watchlist_priority),
                user_id=user_id,
            )
        return media_id

    def create_media(self, req: MediaCreate, *, user_id: str = "default") -> MediaDetail:
        media_id = self._create_media_id(req, user_id=user_id)
        return self.get_media_detail(media_id, user_id=user_id)

    def get_media_detail(self, media_id: str, *, user_id: str = "default") -> MediaDetail:
        row = self.repo.get_media_row(media_id, user_id)
        if not row:
            raise EntertainmentNotFoundError(f"Media '{media_id}' not found.")
        maps = self.repo.load_hydration_maps(user_id)
        summary = self._build_summary(row, maps)
        wl_row = maps["watchlist"].get(media_id)
        wl = self.repo._row_to_watchlist(wl_row) if wl_row else None
        rt_row = maps["ratings"].get(media_id)
        rating = (
            RatingResponse(
                id=rt_row["id"],
                user_id=rt_row["user_id"],
                media_id=rt_row["media_id"],
                score=int(rt_row["score"]),
                review=rt_row["review"] or "",
                rated_at=_parse_dt(rt_row["rated_at"]) or _utc_now(),
                updated_at=_parse_dt(rt_row["updated_at"]) or _utc_now(),
            )
            if rt_row
            else None
        )
        seasons = self.repo.list_seasons_tree(media_id)
        progress = self._build_series_progress(media_id, seasons) if seasons or summary.content_type in _SERIES_TYPES else None
        fr_rows = self.repo.list_franchises_for_media(user_id, media_id)
        all_summaries, _ = self._summary_map(user_id)
        franchises = [self._build_franchise_response(fr, all_summaries) for fr in fr_rows]
        return MediaDetail(
            **summary.model_dump(),
            director=row["director"],
            production_companies=_loads_list(row["production_companies_json"]),
            cast=_loads_list(row["cast_json"]),
            crew=_loads_list(row["crew_json"]),
            external_ids=self.repo.get_external_ids(media_id),
            manually_edited_fields=_loads_list(row["manually_edited_fields_json"]),
            metadata_synced_at=_parse_dt(row["metadata_synced_at"]),
            watchlist=wl,
            rating=rating,
            seasons=seasons,
            series_progress=progress,
            franchises=franchises,
            relationships=self.repo.list_relationships_for_media(user_id, media_id),
            collections=self.repo.list_collection_names_for_media(user_id, media_id),
            notes=self.repo.list_notes(user_id, "media", media_id),
            recent_history=self.repo.list_watch_history(user_id, media_id=media_id, limit=25),
        )

    def update_media(self, media_id: str, req: MediaUpdate, *, user_id: str = "default") -> MediaDetail:
        existing = self.repo.get_media_row(media_id, user_id)
        if not existing:
            raise EntertainmentNotFoundError(f"Media '{media_id}' not found.")
        payload = req.model_dump(exclude_unset=True)
        payload.pop("mark_manual", None)
        genres = payload.pop("genres", None)
        industries = payload.pop("industries", None)
        languages = payload.pop("languages", None)
        countries = payload.pop("countries", None)
        ext_ids_raw = payload.pop("external_ids", None)
        ext_ids = [ExternalIdInput(**e) if isinstance(e, dict) else e for e in ext_ids_raw] if ext_ids_raw is not None else None

        manual_fields: List[str] = []
        if req.mark_manual:
            manual_fields.extend(payload.keys())
            if genres is not None:
                manual_fields.append("genres")
            if industries is not None:
                manual_fields.append("industries")
            if languages is not None:
                manual_fields.append("languages")
            if countries is not None:
                manual_fields.append("countries")

        if "poster_url" in payload and payload["poster_url"]:
            payload["poster_url"] = self.covers.download_url(payload["poster_url"], prefix="poster")
        if "backdrop_url" in payload and payload["backdrop_url"]:
            payload["backdrop_url"] = self.covers.download_url(payload["backdrop_url"], prefix="backdrop")

        self.repo.update_media_record(
            media_id,
            user_id,
            updates=payload,
            genres=genres,
            industries=industries,
            languages=languages,
            countries=countries,
            external_ids=ext_ids,
            mark_manual_fields=manual_fields,
        )
        return self.get_media_detail(media_id, user_id=user_id)

    def delete_media(self, media_id: str, *, user_id: str = "default") -> bool:
        deleted = self.repo.delete_media_record(media_id, user_id)
        if not deleted:
            raise EntertainmentNotFoundError(f"Media '{media_id}' not found.")
        return True

    def list_media(
        self,
        *,
        user_id: str = "default",
        q: Optional[str] = None,
        content_type: Optional[ContentType] = None,
        industry: Optional[str] = None,
        language: Optional[str] = None,
        country: Optional[str] = None,
        genre: Optional[str] = None,
        release_year: Optional[int] = None,
        min_year: Optional[int] = None,
        max_year: Optional[int] = None,
        watch_status: Optional[WatchStatus] = None,
        min_rating: Optional[int] = None,
        max_rating: Optional[int] = None,
        franchise_id: Optional[str] = None,
        collection_id: Optional[str] = None,
        favorite: Optional[bool] = None,
        max_runtime: Optional[int] = None,
        sort_by: str = "recent_added",
        page: int = 1,
        page_size: int = 24,
    ) -> PaginatedMedia:
        summaries_map, maps = self._summary_map(user_id)
        items = list(summaries_map.values())

        if franchise_id:
            allowed = {r["media_id"] for r in self.repo.list_franchise_members(franchise_id)}
            items = [i for i in items if i.id in allowed]
        if collection_id:
            allowed = set(self.repo.list_collection_media_ids(collection_id))
            items = [i for i in items if i.id in allowed]
        if q and q.strip():
            ql = q.strip().lower()
            items = [
                i for i in items
                if ql in i.title.lower()
                or (i.original_title and ql in i.original_title.lower())
                or ql in i.overview.lower()
                or any(ql in g.lower() for g in i.genres)
                or any(ql in f.lower() for f in i.franchise_names)
                or any(ql in ind.lower() for ind in i.industries)
            ]
        if content_type:
            items = [i for i in items if i.content_type == content_type]
        if industry:
            ind_l = industry.strip().lower()
            items = [i for i in items if any(x.lower() == ind_l for x in i.industries)]
        if language:
            lang_l = language.strip().lower()
            items = [
                i for i in items
                if any(x.lower() == lang_l for x in i.languages)
                or (i.original_language and i.original_language.lower() == lang_l)
            ]
        if country:
            c_l = country.strip().lower()
            items = [i for i in items if any(x.lower() == c_l for x in i.countries)]
        if genre:
            g_l = genre.strip().lower()
            items = [i for i in items if any(x.lower() == g_l for x in i.genres)]
        if release_year is not None:
            items = [i for i in items if i.release_year == release_year]
        if min_year is not None:
            items = [i for i in items if i.release_year is not None and i.release_year >= min_year]
        if max_year is not None:
            items = [i for i in items if i.release_year is not None and i.release_year <= max_year]
        if watch_status:
            ws_val = watch_status.value if isinstance(watch_status, WatchStatus) else str(watch_status)
            items = [i for i in items if i.watch_status == ws_val]
        if min_rating is not None:
            items = [i for i in items if i.personal_rating is not None and i.personal_rating >= min_rating]
        if max_rating is not None:
            items = [i for i in items if i.personal_rating is not None and i.personal_rating <= max_rating]
        if favorite is True:
            items = [i for i in items if i.is_favorite]
        elif favorite is False:
            items = [i for i in items if not i.is_favorite]
        if max_runtime is not None:
            items = [i for i in items if i.runtime_minutes is not None and i.runtime_minutes <= max_runtime]

        last_watched = maps["last_watched"]
        if sort_by == "title":
            items.sort(key=lambda x: x.title.lower())
        elif sort_by == "year_desc":
            items.sort(key=lambda x: (x.release_year is None, -(x.release_year or 0), x.title.lower()))
        elif sort_by == "year_asc":
            items.sort(key=lambda x: (x.release_year is None, x.release_year or 9999, x.title.lower()))
        elif sort_by == "rating_desc":
            items.sort(key=lambda x: (x.personal_rating is None, -(x.personal_rating or 0), x.title.lower()))
        elif sort_by == "runtime_asc":
            items.sort(key=lambda x: (x.runtime_minutes is None, x.runtime_minutes or 99999, x.title.lower()))
        elif sort_by == "recent_watched":
            items.sort(key=lambda x: last_watched.get(x.id, ""), reverse=True)
        else:
            items.sort(key=lambda x: x.created_at, reverse=True)

        total = len(items)
        ps = max(1, min(100, page_size))
        pg = max(1, page)
        total_pages = max(1, math.ceil(total / ps)) if total else 1
        start = (pg - 1) * ps
        return PaginatedMedia(items=items[start : start + ps], total=total, page=pg, page_size=ps, total_pages=total_pages)

    # ------------------------------------------------------------------
    # Personal Tracking (Watchlist, History, Sessions, Ratings, Favorites, Notes)
    # ------------------------------------------------------------------

    def upsert_watchlist(self, media_id: str, req: WatchlistUpsertRequest, *, user_id: str = "default") -> WatchlistRecord:
        if not self.repo.get_media_row(media_id, user_id):
            raise EntertainmentNotFoundError(f"Media '{media_id}' not found.")
        rec = self.repo.upsert_watchlist(
            user_id,
            media_id,
            status=req.status,
            priority=req.priority,
            notes=req.notes,
            started_at=req.started_at,
            completed_at=req.completed_at,
            rewatch_count=req.rewatch_count,
        )
        if req.record_history and str(req.status) in (WatchStatus.COMPLETED.value, WatchStatus.REWATCHING.value):
            self.repo.add_watch_history(
                user_id,
                media_id,
                completion_status=str(req.status),
                rewatch_number=rec.rewatch_count,
                notes=req.notes,
            )
        return rec

    def remove_from_watchlist(self, media_id: str, *, user_id: str = "default") -> bool:
        return self.repo.delete_watchlist(user_id, media_id)

    def upsert_rating(self, media_id: str, req: RatingUpsertRequest, *, user_id: str = "default") -> RatingResponse:
        if not self.repo.get_media_row(media_id, user_id):
            raise EntertainmentNotFoundError(f"Media '{media_id}' not found.")
        return self.repo.upsert_rating(user_id, media_id, req.score, req.review)

    def toggle_favorite(self, media_id: str, *, user_id: str = "default", force: Optional[bool] = None) -> FavoriteToggleResponse:
        if not self.repo.get_media_row(media_id, user_id):
            raise EntertainmentNotFoundError(f"Media '{media_id}' not found.")
        return FavoriteToggleResponse(media_id=media_id, is_favorite=self.repo.toggle_favorite(user_id, media_id, force=force))

    def add_note(self, req: EntertainmentNoteCreate, *, user_id: str = "default") -> EntertainmentNoteResponse:
        return self.repo.add_note(user_id, req.entity_type, req.entity_id, req.content)

    def list_notes(self, entity_type: str, entity_id: str, *, user_id: str = "default") -> List[EntertainmentNoteResponse]:
        return self.repo.list_notes(user_id, entity_type, entity_id)

    def add_watch_history(self, req: WatchHistoryCreate, *, user_id: str = "default") -> WatchHistoryEntry:
        if not self.repo.get_media_row(req.media_id, user_id):
            raise EntertainmentNotFoundError(f"Media '{req.media_id}' not found.")
        return self.repo.add_watch_history(
            user_id,
            req.media_id,
            episode_id=req.episode_id,
            watched_at=req.watched_at,
            completion_status=req.completion_status,
            rewatch_number=req.rewatch_number or 0,
            notes=req.notes,
        )

    def list_watch_history(self, *, user_id: str = "default", media_id: Optional[str] = None, limit: int = 100) -> List[WatchHistoryEntry]:
        return self.repo.list_watch_history(user_id, media_id=media_id, limit=limit)

    def add_watch_session(self, req: WatchSessionCreate, *, user_id: str = "default") -> WatchSessionResponse:
        if not self.repo.get_media_row(req.media_id, user_id):
            raise EntertainmentNotFoundError(f"Media '{req.media_id}' not found.")
        session_date = req.session_date or _utc_now().date().isoformat()
        return self.repo.create_watch_session(
            user_id,
            req.media_id,
            episode_id=req.episode_id,
            session_date=session_date,
            started_at=req.started_at,
            ended_at=req.ended_at,
            duration_minutes=req.duration_minutes,
            notes=req.notes,
        )

    def list_watch_sessions(self, *, user_id: str = "default", limit: int = 100) -> List[WatchSessionResponse]:
        return self.repo.list_watch_sessions(user_id, limit=limit)

    # ------------------------------------------------------------------
    # TV Series (Seasons -> Optional Parts -> Episodes)
    # ------------------------------------------------------------------

    def create_season(self, media_id: str, req: SeasonCreate, *, user_id: str = "default") -> SeasonResponse:
        if not self.repo.get_media_row(media_id, user_id):
            raise EntertainmentNotFoundError(f"Media '{media_id}' not found.")
        self.repo.create_season(media_id, **req.model_dump())
        seasons = self.repo.list_seasons_tree(media_id)
        return next(s for s in seasons if s.season_number == req.season_number)

    def update_season(self, season_id: str, req: SeasonUpdate, *, user_id: str = "default") -> SeasonResponse:
        ctx = self.repo.get_season_with_media(season_id)
        if not ctx or ctx[1]["user_id"] != user_id:
            raise EntertainmentNotFoundError(f"Season '{season_id}' not found.")
        updates = req.model_dump(exclude_unset=True)
        self.repo.update_season(season_id, updates)
        seasons = self.repo.list_seasons_tree(ctx[1]["id"])
        return next(s for s in seasons if s.id == season_id)

    def create_part(self, season_id: str, req: SeasonPartCreate, *, user_id: str = "default") -> SeasonResponse:
        ctx = self.repo.get_season_with_media(season_id)
        if not ctx or ctx[1]["user_id"] != user_id:
            raise EntertainmentNotFoundError(f"Season '{season_id}' not found.")
        self.repo.create_season_part(season_id, **req.model_dump())
        seasons = self.repo.list_seasons_tree(ctx[1]["id"])
        return next(s for s in seasons if s.id == season_id)

    def create_episode(self, season_id: str, req: EpisodeCreate, *, user_id: str = "default") -> EpisodeResponse:
        ctx = self.repo.get_season_with_media(season_id)
        if not ctx or ctx[1]["user_id"] != user_id:
            raise EntertainmentNotFoundError(f"Season '{season_id}' not found.")
        row = self.repo.create_episode(season_id, **req.model_dump())
        return self.repo._row_to_episode(row)

    def update_episode(self, episode_id: str, req: EpisodeUpdate, *, user_id: str = "default") -> EpisodeResponse:
        ctx = self.repo.get_episode_context(episode_id)
        if not ctx or ctx[2]["user_id"] != user_id:
            raise EntertainmentNotFoundError(f"Episode '{episode_id}' not found.")
        prev_watched = bool(ctx[0]["watched"])
        updates = req.model_dump(exclude_unset=True)
        row = self.repo.update_episode(episode_id, updates)
        if not row:
            raise EntertainmentNotFoundError(f"Episode '{episode_id}' not found.")
        ep = self.repo._row_to_episode(row)
        if updates.get("watched") is True:
            self.repo.add_watch_history(
                user_id,
                ctx[2]["id"],
                episode_id=episode_id,
                watched_at=ep.watched_at,
                completion_status="rewatched" if prev_watched else "completed",
                rewatch_number=ep.rewatch_count,
                notes=ep.notes,
            )
        return ep

    def bulk_mark_episodes(self, req: BulkEpisodeWatchRequest, *, user_id: str = "default") -> List[EpisodeResponse]:
        allowed_ids: List[Tuple[str, str, bool]] = []
        for eid in req.episode_ids:
            ctx = self.repo.get_episode_context(eid)
            if ctx and ctx[2]["user_id"] == user_id:
                allowed_ids.append((eid, ctx[2]["id"], bool(ctx[0]["watched"])))
        rows = self.repo.bulk_update_episodes(
            [x[0] for x in allowed_ids],
            watched=req.watched,
            watched_at=req.watched_at,
        )
        prev_map = {x[0]: (x[1], x[2]) for x in allowed_ids}
        out: List[EpisodeResponse] = []
        for r in rows:
            ep = self.repo._row_to_episode(r)
            out.append(ep)
            if req.watched:
                mid, was_w = prev_map[ep.id]
                self.repo.add_watch_history(
                    user_id,
                    mid,
                    episode_id=ep.id,
                    watched_at=ep.watched_at,
                    completion_status="rewatched" if was_w else "completed",
                    rewatch_number=ep.rewatch_count,
                )
        return out

    def mark_season_watched(self, season_id: str, *, watched: bool = True, user_id: str = "default") -> SeriesProgressResponse:
        ctx = self.repo.get_season_with_media(season_id)
        if not ctx or ctx[1]["user_id"] != user_id:
            raise EntertainmentNotFoundError(f"Season '{season_id}' not found.")
        media_id = ctx[1]["id"]
        seasons = self.repo.list_seasons_tree(media_id)
        target = next((s for s in seasons if s.id == season_id), None)
        ep_ids: List[str] = []
        if target:
            for p in target.parts:
                ep_ids.extend(e.id for e in p.episodes)
            ep_ids.extend(e.id for e in target.episodes)
        if ep_ids:
            self.bulk_mark_episodes(BulkEpisodeWatchRequest(episode_ids=ep_ids, watched=watched), user_id=user_id)
        return self.get_series_progress(media_id, user_id=user_id)

    def get_series_progress(self, media_id: str, *, user_id: str = "default") -> SeriesProgressResponse:
        if not self.repo.get_media_row(media_id, user_id):
            raise EntertainmentNotFoundError(f"Media '{media_id}' not found.")
        return self._build_series_progress(media_id, self.repo.list_seasons_tree(media_id))

    # ------------------------------------------------------------------
    # Universes, Franchises & Relationships
    # ------------------------------------------------------------------

    def create_universe(self, req: UniverseCreate, *, user_id: str = "default") -> UniverseResponse:
        r = self.repo.create_universe(user_id, req.name.strip(), req.description, req.cover_url)
        return UniverseResponse(
            id=r["id"],
            user_id=r["user_id"],
            name=r["name"],
            description=r["description"] or "",
            cover_url=r["cover_url"],
            franchise_count=0,
            created_at=_parse_dt(r["created_at"]) or _utc_now(),
            updated_at=_parse_dt(r["updated_at"]) or _utc_now(),
        )

    def list_universes(self, *, user_id: str = "default") -> List[UniverseResponse]:
        return [
            UniverseResponse(
                id=r["id"],
                user_id=r["user_id"],
                name=r["name"],
                description=r["description"] or "",
                cover_url=r["cover_url"],
                franchise_count=int(r["franchise_count"] or 0),
                created_at=_parse_dt(r["created_at"]) or _utc_now(),
                updated_at=_parse_dt(r["updated_at"]) or _utc_now(),
            )
            for r in self.repo.list_universes(user_id)
        ]

    def _build_franchise_response(self, r: Any, summaries: Dict[str, MediaSummary]) -> FranchiseResponse:
        members = self.repo.list_franchise_members(r["id"])
        total = len(members)
        watched = sum(1 for m in members if m["media_id"] in summaries and self._is_completed(summaries[m["media_id"]]))
        return FranchiseResponse(
            id=r["id"],
            user_id=r["user_id"],
            universe_id=r["universe_id"],
            universe_name=r["universe_name"] if "universe_name" in r.keys() else None,
            name=r["name"],
            description=r["description"] or "",
            cover_url=r["cover_url"],
            notes=r["notes"] or "",
            default_order_mode=WatchOrderMode(r["default_order_mode"]),
            total_items=total,
            watched_count=watched,
            pending_count=max(0, total - watched),
            completion_pct=_pct(watched, total),
            created_at=_parse_dt(r["created_at"]) or _utc_now(),
            updated_at=_parse_dt(r["updated_at"]) or _utc_now(),
        )

    def create_franchise(self, req: FranchiseCreate, *, user_id: str = "default") -> FranchiseResponse:
        r = self.repo.create_franchise(user_id, **req.model_dump())
        row = self.repo.get_franchise(r["id"], user_id) or r
        summaries, _ = self._summary_map(user_id)
        return self._build_franchise_response(row, summaries)

    def update_franchise(self, franchise_id: str, req: FranchiseUpdate, *, user_id: str = "default") -> FranchiseResponse:
        updated = self.repo.update_franchise(franchise_id, user_id, req.model_dump(exclude_unset=True))
        if not updated:
            raise EntertainmentNotFoundError(f"Franchise '{franchise_id}' not found.")
        row = self.repo.get_franchise(franchise_id, user_id) or updated
        summaries, _ = self._summary_map(user_id)
        return self._build_franchise_response(row, summaries)

    def delete_franchise(self, franchise_id: str, *, user_id: str = "default") -> bool:
        if not self.repo.delete_franchise(franchise_id, user_id):
            raise EntertainmentNotFoundError(f"Franchise '{franchise_id}' not found.")
        return True

    def list_franchises(self, *, user_id: str = "default") -> List[FranchiseResponse]:
        summaries, _ = self._summary_map(user_id)
        return [self._build_franchise_response(r, summaries) for r in self.repo.list_franchises(user_id)]

    def get_franchise_detail(
        self,
        franchise_id: str,
        *,
        user_id: str = "default",
        order_mode: Optional[WatchOrderMode] = None,
    ) -> FranchiseDetailResponse:
        row = self.repo.get_franchise(franchise_id, user_id)
        if not row:
            raise EntertainmentNotFoundError(f"Franchise '{franchise_id}' not found.")
        summaries, _ = self._summary_map(user_id)
        base = self._build_franchise_response(row, summaries)
        raw_members = self.repo.list_franchise_members(franchise_id)

        # Compute immutable release position without overwriting any dates.
        release_sorted = sorted(
            raw_members,
            key=lambda m: (
                (m["release_date"] is None and m["release_year"] is None),
                m["release_date"] or (f"{m['release_year']}-99-99" if m["release_year"] else "9999-99-99"),
                str(m["title"]).lower(),
            ),
        )
        rel_pos = {m["media_id"]: idx for idx, m in enumerate(release_sorted)}
        members: List[FranchiseMemberResponse] = []
        for m in raw_members:
            ms = summaries.get(m["media_id"])
            if not ms:
                continue
            members.append(
                FranchiseMemberResponse(
                    media=ms,
                    role_label=m["role_label"] or "",
                    release_position=rel_pos[m["media_id"]],
                    manual_order=int(m["manual_order"] or 0),
                    chronological_order=m["chronological_order"],
                )
            )
        eff_mode = order_mode or base.default_order_mode
        if eff_mode == WatchOrderMode.MANUAL:
            members.sort(key=lambda x: (x.manual_order, x.release_position))
        elif eff_mode == WatchOrderMode.CHRONOLOGICAL:
            members.sort(key=lambda x: (x.chronological_order is None, x.chronological_order or 9999, x.release_position))
        else:
            members.sort(key=lambda x: x.release_position)

        return FranchiseDetailResponse(
            **base.model_dump(),
            order_mode=eff_mode,
            members=members,
            relationships=self.repo.list_relationships_for_franchise(user_id, franchise_id),
        )

    def add_franchise_member(self, franchise_id: str, req: FranchiseMemberCreate, *, user_id: str = "default") -> FranchiseDetailResponse:
        if not self.repo.get_franchise(franchise_id, user_id):
            raise EntertainmentNotFoundError(f"Franchise '{franchise_id}' not found.")
        if not self.repo.get_media_row(req.media_id, user_id):
            raise EntertainmentNotFoundError(f"Media '{req.media_id}' not found.")
        self.repo.add_franchise_member(
            franchise_id,
            req.media_id,
            role_label=req.role_label,
            manual_order=req.manual_order,
            chronological_order=req.chronological_order,
        )
        return self.get_franchise_detail(franchise_id, user_id=user_id)

    def remove_franchise_member(self, franchise_id: str, media_id: str, *, user_id: str = "default") -> FranchiseDetailResponse:
        if not self.repo.get_franchise(franchise_id, user_id):
            raise EntertainmentNotFoundError(f"Franchise '{franchise_id}' not found.")
        self.repo.remove_franchise_member(franchise_id, media_id)
        return self.get_franchise_detail(franchise_id, user_id=user_id)

    def update_franchise_order(self, franchise_id: str, req: OrderUpdateRequest, *, user_id: str = "default") -> FranchiseDetailResponse:
        if not self.repo.get_franchise(franchise_id, user_id):
            raise EntertainmentNotFoundError(f"Franchise '{franchise_id}' not found.")
        self.repo.update_franchise_order(
            franchise_id,
            req.order_mode,
            [(it.media_id, it.order_index) for it in req.items],
        )
        return self.get_franchise_detail(franchise_id, user_id=user_id, order_mode=req.order_mode)

    def create_relationship(self, req: MediaRelationshipCreate, *, user_id: str = "default") -> MediaRelationshipResponse:
        if not self.repo.get_media_row(req.source_media_id, user_id) or not self.repo.get_media_row(req.target_media_id, user_id):
            raise EntertainmentNotFoundError("Both source and target media must exist.")
        if req.source_media_id == req.target_media_id:
            raise ValueError("A media item cannot be related to itself.")
        return self.repo.create_relationship(
            user_id,
            req.source_media_id,
            req.target_media_id,
            req.relationship_type,
            req.notes,
        )

    def delete_relationship(self, rel_id: str, *, user_id: str = "default") -> bool:
        if not self.repo.delete_relationship(rel_id, user_id):
            raise EntertainmentNotFoundError(f"Relationship '{rel_id}' not found.")
        return True

    # ------------------------------------------------------------------
    # Collections
    # ------------------------------------------------------------------

    def _build_collection_response(self, r: Any, summaries: Dict[str, MediaSummary]) -> CollectionResponse:
        mids = self.repo.list_collection_media_ids(r["id"])
        total = len(mids)
        watched = sum(1 for mid in mids if mid in summaries and self._is_completed(summaries[mid]))
        return CollectionResponse(
            id=r["id"],
            user_id=r["user_id"],
            name=r["name"],
            description=r["description"] or "",
            cover_url=r["cover_url"],
            is_private=bool(r["is_private"]),
            notes=r["notes"] or "",
            total_items=total,
            watched_count=watched,
            completion_pct=_pct(watched, total),
            created_at=_parse_dt(r["created_at"]) or _utc_now(),
            updated_at=_parse_dt(r["updated_at"]) or _utc_now(),
        )

    def create_collection(self, req: CollectionCreate, *, user_id: str = "default") -> CollectionResponse:
        r = self.repo.create_collection(user_id, **req.model_dump())
        summaries, _ = self._summary_map(user_id)
        return self._build_collection_response(r, summaries)

    def update_collection(self, collection_id: str, req: CollectionUpdate, *, user_id: str = "default") -> CollectionResponse:
        r = self.repo.update_collection(collection_id, user_id, req.model_dump(exclude_unset=True))
        if not r:
            raise EntertainmentNotFoundError(f"Collection '{collection_id}' not found.")
        summaries, _ = self._summary_map(user_id)
        return self._build_collection_response(r, summaries)

    def delete_collection(self, collection_id: str, *, user_id: str = "default") -> bool:
        if not self.repo.delete_collection(collection_id, user_id):
            raise EntertainmentNotFoundError(f"Collection '{collection_id}' not found.")
        return True

    def list_collections(self, *, user_id: str = "default") -> List[CollectionResponse]:
        summaries, _ = self._summary_map(user_id)
        return [self._build_collection_response(r, summaries) for r in self.repo.list_collections(user_id)]

    def get_collection_detail(self, collection_id: str, *, user_id: str = "default") -> CollectionDetailResponse:
        r = self.repo.get_collection(collection_id, user_id)
        if not r:
            raise EntertainmentNotFoundError(f"Collection '{collection_id}' not found.")
        summaries, _ = self._summary_map(user_id)
        base = self._build_collection_response(r, summaries)
        mids = self.repo.list_collection_media_ids(collection_id)
        return CollectionDetailResponse(**base.model_dump(), items=[summaries[m] for m in mids if m in summaries])

    def add_collection_item(self, collection_id: str, req: CollectionItemAdd, *, user_id: str = "default") -> CollectionDetailResponse:
        if not self.repo.get_collection(collection_id, user_id):
            raise EntertainmentNotFoundError(f"Collection '{collection_id}' not found.")
        if not self.repo.get_media_row(req.media_id, user_id):
            raise EntertainmentNotFoundError(f"Media '{req.media_id}' not found.")
        self.repo.add_collection_item(collection_id, req.media_id, req.manual_order)
        return self.get_collection_detail(collection_id, user_id=user_id)

    def remove_collection_item(self, collection_id: str, media_id: str, *, user_id: str = "default") -> CollectionDetailResponse:
        if not self.repo.get_collection(collection_id, user_id):
            raise EntertainmentNotFoundError(f"Collection '{collection_id}' not found.")
        self.repo.remove_collection_item(collection_id, media_id)
        return self.get_collection_detail(collection_id, user_id=user_id)

    def reorder_collection(self, collection_id: str, req: OrderUpdateRequest, *, user_id: str = "default") -> CollectionDetailResponse:
        if not self.repo.get_collection(collection_id, user_id):
            raise EntertainmentNotFoundError(f"Collection '{collection_id}' not found.")
        self.repo.reorder_collection_items(collection_id, [(it.media_id, it.order_index) for it in req.items])
        return self.get_collection_detail(collection_id, user_id=user_id)

    # ------------------------------------------------------------------
    # Reminders
    # ------------------------------------------------------------------

    def create_reminder(self, req: EntertainmentReminderCreate, *, user_id: str = "default") -> EntertainmentReminderResponse:
        if req.media_id and not self.repo.get_media_row(req.media_id, user_id):
            raise EntertainmentNotFoundError(f"Media '{req.media_id}' not found.")
        return self.repo.create_reminder(
            user_id,
            media_id=req.media_id,
            title=req.title.strip(),
            remind_at=req.remind_at,
            release_date=req.release_date,
            notes=req.notes,
        )

    def update_reminder(self, reminder_id: str, req: EntertainmentReminderUpdate, *, user_id: str = "default") -> EntertainmentReminderResponse:
        res = self.repo.update_reminder(reminder_id, user_id, req.model_dump(exclude_unset=True))
        if not res:
            raise EntertainmentNotFoundError(f"Reminder '{reminder_id}' not found.")
        return res

    def delete_reminder(self, reminder_id: str, *, user_id: str = "default") -> bool:
        if not self.repo.delete_reminder(reminder_id, user_id):
            raise EntertainmentNotFoundError(f"Reminder '{reminder_id}' not found.")
        return True

    def list_reminders(self, *, user_id: str = "default", include_completed: bool = False) -> List[EntertainmentReminderResponse]:
        return self.repo.list_reminders(user_id, include_completed=include_completed)

    # ------------------------------------------------------------------
    # Random Watch Picker
    # ------------------------------------------------------------------

    def random_pick(self, req: RandomPickRequest, *, user_id: str = "default") -> RandomPickResponse:
        summaries_map, _ = self._summary_map(user_id)
        pool = list(summaries_map.values())
        if req.collection_id:
            allowed = set(self.repo.list_collection_media_ids(req.collection_id))
            pool = [i for i in pool if i.id in allowed]
        if req.content_types:
            types = set(req.content_types)
            pool = [i for i in pool if i.content_type in types]
        if req.favorites_only:
            pool = [i for i in pool if i.is_favorite]
        if req.want_to_watch_only:
            pool = [i for i in pool if i.watch_status == WatchStatus.WANT_TO_WATCH]
        if req.exclude_watched:
            pool = [i for i in pool if i.watch_status != WatchStatus.COMPLETED]
        if req.exclude_dropped:
            pool = [i for i in pool if i.watch_status != WatchStatus.DROPPED]
        if req.genre:
            gl = req.genre.strip().lower()
            pool = [i for i in pool if any(x.lower() == gl for x in i.genres)]
        if req.industry:
            il = req.industry.strip().lower()
            pool = [i for i in pool if any(x.lower() == il for x in i.industries)]
        if req.language:
            ll = req.language.strip().lower()
            pool = [
                i for i in pool
                if any(x.lower() == ll for x in i.languages)
                or (i.original_language and i.original_language.lower() == ll)
            ]
        if req.max_runtime_minutes is not None:
            pool = [i for i in pool if i.runtime_minutes is not None and i.runtime_minutes <= req.max_runtime_minutes]
        if req.min_year is not None:
            pool = [i for i in pool if i.release_year is not None and i.release_year >= req.min_year]
        if req.max_year is not None:
            pool = [i for i in pool if i.release_year is not None and i.release_year <= req.max_year]
        if req.exclude_ids:
            excl = set(req.exclude_ids)
            filtered = [i for i in pool if i.id not in excl]
            if filtered:
                pool = filtered

        if not pool:
            return RandomPickResponse(item=None, candidate_count=0, message="No media matches the selected filters.")
        chosen = random.choice(pool)
        return RandomPickResponse(item=chosen, candidate_count=len(pool), message=f"Picked from {len(pool)} matching title(s).")

    # ------------------------------------------------------------------
    # Dashboard & Analytics
    # ------------------------------------------------------------------

    def get_dashboard(self, *, user_id: str = "default") -> DashboardResponse:
        summaries_map, _ = self._summary_map(user_id)
        items = list(summaries_map.values())
        movies = [i for i in items if i.content_type in (ContentType.MOVIE, ContentType.SHORT_FILM, ContentType.DOCUMENTARY)]
        series = [i for i in items if i.content_type in _SERIES_TYPES]
        today = _utc_now().date().isoformat()
        upcoming = [i for i in items if i.release_date and i.release_date > today]
        upcoming.sort(key=lambda x: x.release_date or "")
        recent_added = sorted(items, key=lambda x: x.created_at, reverse=True)[:10]
        continue_watching = [i for i in items if i.watch_status in (WatchStatus.WATCHING, WatchStatus.REWATCHING)]
        want_to_watch = [i for i in items if i.watch_status == WatchStatus.WANT_TO_WATCH][:12]
        fav_movies = [i for i in movies if i.is_favorite][:10]
        fav_series = [i for i in series if i.is_favorite][:10]
        suggestion = random.choice(want_to_watch) if want_to_watch else (random.choice(items) if items else None)
        franchises = [self._build_franchise_response(r, summaries_map) for r in self.repo.list_franchises(user_id)][:6]
        return DashboardResponse(
            total_movies=len(movies),
            movies_watched=sum(1 for m in movies if m.watch_status == WatchStatus.COMPLETED),
            movies_pending=sum(1 for m in movies if m.watch_status != WatchStatus.COMPLETED),
            series_in_progress=sum(1 for s in series if s.watch_status in (WatchStatus.WATCHING, WatchStatus.REWATCHING)),
            series_completed=sum(1 for s in series if s.watch_status == WatchStatus.COMPLETED),
            total_episodes_watched=sum(i.watched_episodes for i in items),
            watchlist_count=sum(1 for i in items if i.watch_status is not None),
            favorites_count=sum(1 for i in items if i.is_favorite),
            continue_watching=continue_watching[:10],
            recently_added=recent_added,
            want_to_watch=want_to_watch,
            recently_watched=self.repo.list_watch_history(user_id, limit=12),
            favorite_movies=fav_movies,
            favorite_series=fav_series,
            upcoming_releases=upcoming[:10],
            recent_franchises=franchises,
            random_suggestion=suggestion,
            tmdb_configured=self.tmdb.is_configured,
        )

    def get_analytics(self, *, user_id: str = "default") -> AnalyticsResponse:
        summaries_map, _ = self._summary_map(user_id)
        items = list(summaries_map.values())
        history = self.repo.list_watch_history(user_id, limit=5000)
        sessions = self.repo.list_watch_sessions(user_id, limit=5000)

        def _count_buckets(lists: Sequence[Sequence[str]]) -> List[DistributionBucket]:
            counts: Dict[str, int] = {}
            for seq in lists:
                for val in seq:
                    counts[val] = counts.get(val, 0) + 1
            return [DistributionBucket(label=k, count=v) for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]

        monthly: Dict[str, List[int]] = {}
        yearly: Dict[str, List[int]] = {}
        for h in history:
            ym = h.watched_at.strftime("%Y-%m")
            yr = h.watched_at.strftime("%Y")
            is_ep = h.episode_id is not None
            monthly.setdefault(ym, [0, 0])[1 if is_ep else 0] += 1
            yearly.setdefault(yr, [0, 0])[1 if is_ep else 0] += 1

        rating_counts = {str(s): 0 for s in range(1, 11)}
        for i in items:
            if i.personal_rating is not None:
                rating_counts[str(i.personal_rating)] = rating_counts.get(str(i.personal_rating), 0) + 1

        franchises = [self._build_franchise_response(r, summaries_map) for r in self.repo.list_franchises(user_id)]
        est_minutes = sum(
            (i.runtime_minutes or 0)
            for i in items
            if i.watch_status == WatchStatus.COMPLETED and i.runtime_minutes is not None
        )
        act_minutes = sum((s.duration_minutes or 0) for s in sessions if s.duration_minutes is not None)

        return AnalyticsResponse(
            total_media=len(items),
            movies_watched=sum(
                1 for i in items
                if i.content_type in (ContentType.MOVIE, ContentType.SHORT_FILM, ContentType.DOCUMENTARY)
                and i.watch_status == WatchStatus.COMPLETED
            ),
            series_completed=sum(1 for i in items if i.content_type in _SERIES_TYPES and i.watch_status == WatchStatus.COMPLETED),
            episodes_watched=sum(i.watched_episodes for i in items),
            pending_items=sum(1 for i in items if i.watch_status in (WatchStatus.WANT_TO_WATCH, WatchStatus.ON_HOLD)),
            currently_watching=sum(1 for i in items if i.watch_status in (WatchStatus.WATCHING, WatchStatus.REWATCHING)),
            monthly_activity=[
                MonthlyActivityPoint(period=p, movies_watched=v[0], episodes_watched=v[1], total=v[0] + v[1])
                for p, v in sorted(monthly.items())[-12:]
            ],
            yearly_activity=[
                MonthlyActivityPoint(period=p, movies_watched=v[0], episodes_watched=v[1], total=v[0] + v[1])
                for p, v in sorted(yearly.items())
            ],
            by_industry=_count_buckets([i.industries for i in items]),
            by_genre=_count_buckets([i.genres for i in items]),
            by_country=_count_buckets([i.countries for i in items]),
            by_language=_count_buckets([i.languages or ([i.original_language] if i.original_language else []) for i in items]),
            rating_distribution=[DistributionBucket(label=k, count=v) for k, v in rating_counts.items()],
            franchise_stats=[
                FranchiseStatItem(
                    id=f.id,
                    name=f.name,
                    total_items=f.total_items,
                    watched_count=f.watched_count,
                    pending_count=f.pending_count,
                    completion_pct=f.completion_pct,
                )
                for f in franchises
            ],
            viewing_time={
                "estimated_completed_minutes": est_minutes,
                "actual_session_minutes": act_minutes,
                "session_count": len(sessions),
            },
        )

    # ------------------------------------------------------------------
    # TMDb Metadata Integration
    # ------------------------------------------------------------------

    def get_tmdb_status(self) -> TmdbStatusResponse:
        ok = self.tmdb.is_configured
        return TmdbStatusResponse(
            configured=ok,
            cached_entries=self.repo.count_cache(),
            message=(
                "TMDb integration is active on backend."
                if ok
                else "Set TMDB_API_KEY or TMDB_READ_ACCESS_TOKEN in .env to enable TMDb search and metadata sync."
            ),
        )

    def search_tmdb(self, query: str, media_type: str = "multi") -> List[TmdbSearchResult]:
        return self.tmdb.search(query, media_type=media_type)

    def import_from_tmdb(self, req: TmdbImportRequest, *, user_id: str = "default") -> MediaDetail:
        existing_id = self.repo.find_media_by_external_id("tmdb", req.tmdb_id, user_id)
        if existing_id:
            return self.get_media_detail(existing_id, user_id=user_id)
        details = self.tmdb.fetch_details(req.tmdb_id, req.media_type)
        overrides = req.overrides or {}
        create_payload = MediaCreate(
            title=overrides.get("title") or details["title"],
            original_title=details.get("original_title"),
            content_type=ContentType(overrides["content_type"]) if overrides.get("content_type") else details["content_type"],
            overview=overrides.get("overview") if "overview" in overrides else details.get("overview", ""),
            poster_url=details.get("poster_url"),
            backdrop_url=details.get("backdrop_url"),
            release_date=details.get("release_date"),
            release_year=details.get("release_year"),
            runtime_minutes=details.get("runtime_minutes"),
            original_language=details.get("original_language"),
            director=details.get("director"),
            production_companies=details.get("production_companies", []),
            cast=details.get("cast", []),
            crew=details.get("crew", []),
            genres=details.get("genres", []),
            industries=overrides.get("industries", []),
            languages=details.get("languages", []),
            countries=details.get("countries", []),
            external_ids=[ExternalIdInput(**e) for e in details.get("external_ids", [])],
            metadata_provider="tmdb",
            metadata_synced_at=_utc_now(),
            add_to_watchlist=req.add_to_watchlist,
            watchlist_status=req.watchlist_status,
        )
        media = self.create_media(create_payload, user_id=user_id)
        if req.import_seasons and details.get("seasons") and media.content_type in _SERIES_TYPES:
            for s in details["seasons"]:
                if s["season_number"] == 0:
                    continue
                season_poster = self.covers.download_url(s["poster_url"], prefix="season") if s.get("poster_url") else None
                season = self.repo.create_season(
                    media.id,
                    season_number=s["season_number"],
                    name=s["name"],
                    overview=s["overview"],
                    poster_url=season_poster,
                    release_date=s["release_date"],
                    episode_count=s["episode_count"],
                )
                try:
                    eps = self.tmdb.fetch_season_episodes(req.tmdb_id, s["season_number"])
                    for ep in eps:
                        self.repo.create_episode(season["id"], **ep)
                except Exception:
                    pass
        return self.get_media_detail(media.id, user_id=user_id)

    def sync_media_from_tmdb(self, media_id: str, *, user_id: str = "default") -> TmdbSyncResult:
        row = self.repo.get_media_row(media_id, user_id)
        if not row:
            raise EntertainmentNotFoundError(f"Media '{media_id}' not found.")
        ext_ids = self.repo.get_external_ids(media_id)
        tmdb_ext = next((e for e in ext_ids if e.provider == "tmdb"), None)
        if not tmdb_ext:
            return TmdbSyncResult(
                media_id=media_id,
                synced=False,
                message="No TMDb external ID linked to this media record.",
            )
        details = self.tmdb.fetch_details(tmdb_ext.external_id, ContentType(row["content_type"]))
        manual = set(_loads_list(row["manually_edited_fields_json"]))
        updates: Dict[str, Any] = {"metadata_synced_at": _utc_now(), "metadata_provider": "tmdb"}
        updated_fields: List[str] = []
        preserved: List[str] = []
        for field in _PROTECTED_SYNC_FIELDS:
            if field in ("genres", "countries", "languages"):
                continue
            if field in manual:
                preserved.append(field)
            elif field in details and details[field] is not None:
                val = details[field]
                if field == "poster_url" and val:
                    val = self.covers.download_url(val, prefix="poster")
                elif field == "backdrop_url" and val:
                    val = self.covers.download_url(val, prefix="backdrop")
                updates[field] = val
                updated_fields.append(field)
        genres = None
        if "genres" in manual:
            preserved.append("genres")
        else:
            genres = details.get("genres", [])
            updated_fields.append("genres")
        countries = None
        if "countries" in manual:
            preserved.append("countries")
        else:
            countries = details.get("countries", [])
            updated_fields.append("countries")
        languages = None
        if "languages" in manual:
            preserved.append("languages")
        else:
            languages = details.get("languages", [])
            updated_fields.append("languages")

        self.repo.update_media_record(
            media_id,
            user_id,
            updates=updates,
            genres=genres,
            countries=countries,
            languages=languages,
            external_ids=[ExternalIdInput(**e) for e in details.get("external_ids", [])],
        )
        return TmdbSyncResult(
            media_id=media_id,
            synced=True,
            updated_fields=sorted(updated_fields),
            preserved_manual_fields=sorted(set(preserved)),
            message="Metadata synchronized while preserving manual edits and personal tracking data.",
        )

    @staticmethod
    def _clean_search_title(title: str) -> Tuple[str, Optional[int]]:
        """Strips trailing release years and parenthetical dates (e.g. 'Sonic 4 (19 March, 2027)' -> ('Sonic 4', 2027))."""
        raw = " ".join((title or "").split()).strip()
        year: Optional[int] = None
        m_paren_yr = re.search(r"\([^)]*\b((?:19|20)\d{2})\b[^)]*\)", raw)
        if m_paren_yr:
            year = int(m_paren_yr.group(1))
            raw = (raw[:m_paren_yr.start()] + raw[m_paren_yr.end():]).strip()
        m = re.search(r"\s+\(?((?:19|20)\d{2})\)?$", raw)
        if m:
            if year is None:
                year = int(m.group(1))
            raw = raw[:m.start()].strip(" -–:|,")
        return raw.strip(" -–:|,"), year

    @staticmethod
    def _norm_match_title(text: str) -> str:
        return re.sub(r"[^a-z0-9\u0980-\u09ff]+", " ", (text or "").lower()).strip()

    def _pick_best_tmdb_match(
        self,
        title: str,
        release_year: Optional[int],
        content_type: ContentType,
        candidates: List[TmdbSearchResult],
        *,
        user_id: str = "default",
        exclude_media_id: Optional[str] = None,
    ) -> Optional[TmdbSearchResult]:
        if not candidates:
            return None
        clean_title, _ = self._clean_search_title(title)
        target_norm = self._norm_match_title(clean_title)
        is_series = content_type in _SERIES_TYPES
        scored: List[Tuple[int, TmdbSearchResult]] = []
        for cand in candidates:
            owner = self.repo.find_media_by_external_id("tmdb", cand.tmdb_id, user_id)
            if owner and owner != exclude_media_id:
                continue
            cand_norm = self._norm_match_title(cand.title)
            orig_norm = self._norm_match_title(cand.original_title or "")
            score = 0
            if cand_norm == target_norm or (orig_norm and orig_norm == target_norm):
                score += 100
            elif target_norm and (target_norm in cand_norm or cand_norm in target_norm):
                score += 45
            else:
                target_words = set(target_norm.split())
                cand_words = set(cand_norm.split())
                if target_words and cand_words:
                    overlap = len(target_words & cand_words) / len(target_words)
                    if overlap < 0.6:
                        continue
                    score += int(overlap * 35)
            cand_is_series = cand.media_type in _SERIES_TYPES
            if cand_is_series == is_series:
                score += 20
            if release_year is not None and cand.release_year is not None:
                diff = abs(cand.release_year - release_year)
                if diff == 0:
                    score += 40
                elif diff == 1:
                    score += 18
                elif diff > 3 and score < 100:
                    score -= 30
            if cand.poster_url:
                score += 4
            if score >= 45:
                scored.append((score, cand))
        if not scored:
            return None
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return scored[0][1]

    def auto_sync_media_from_tmdb(self, media_id: str, *, user_id: str = "default") -> TmdbSyncResult:
        """Matches an unlinked title on TMDb, links its external ID, saves covers locally, and syncs metadata."""
        row = self.repo.get_media_row(media_id, user_id)
        if not row:
            raise EntertainmentNotFoundError(f"Media '{media_id}' not found.")
        ext_ids = self.repo.get_external_ids(media_id)
        tmdb_ext = next((e for e in ext_ids if e.provider == "tmdb"), None)
        if tmdb_ext:
            result = self.sync_media_from_tmdb(media_id, user_id=user_id)
            if result.synced and ContentType(row["content_type"]) in _SERIES_TYPES:
                self._enrich_existing_seasons_from_tmdb(media_id, tmdb_ext.external_id, ContentType(row["content_type"]))
            return result

        ctype = ContentType(row["content_type"])
        clean_title, inferred_year = self._clean_search_title(row["title"])
        target_year = row["release_year"] or inferred_year
        search_type = "tv" if ctype in _SERIES_TYPES else "movie"
        hits = self.tmdb.search(clean_title, media_type=search_type)
        if not hits:
            hits = self.tmdb.search(clean_title, media_type="multi")
        best = self._pick_best_tmdb_match(
            clean_title,
            target_year,
            ctype,
            hits,
            user_id=user_id,
            exclude_media_id=media_id,
        )
        if not best:
            return TmdbSyncResult(
                media_id=media_id,
                synced=False,
                message=f"No confident TMDb match found for '{row['title']}'.",
            )

        details = self.tmdb.fetch_details(best.tmdb_id, ctype)
        manual = set(_loads_list(row["manually_edited_fields_json"]))
        updates: Dict[str, Any] = {"metadata_synced_at": _utc_now(), "metadata_provider": "tmdb"}
        updated_fields: List[str] = []
        preserved: List[str] = []
        for field in _PROTECTED_SYNC_FIELDS:
            if field in ("genres", "countries", "languages"):
                continue
            if field in manual:
                preserved.append(field)
            elif field in details and details[field] is not None:
                val = details[field]
                if field == "poster_url" and val:
                    val = self.covers.download_url(val, prefix="poster")
                elif field == "backdrop_url" and val:
                    val = self.covers.download_url(val, prefix="backdrop")
                updates[field] = val
                updated_fields.append(field)

        genres = None
        if "genres" in manual:
            preserved.append("genres")
        elif details.get("genres"):
            genres = details["genres"]
            updated_fields.append("genres")
        countries = None
        if "countries" in manual:
            preserved.append("countries")
        elif details.get("countries"):
            countries = details["countries"]
            updated_fields.append("countries")
        languages = None
        if "languages" in manual:
            preserved.append("languages")
        elif details.get("languages"):
            languages = details["languages"]
            updated_fields.append("languages")

        self.repo.update_media_record(
            media_id,
            user_id,
            updates=updates,
            genres=genres,
            countries=countries,
            languages=languages,
            external_ids=[ExternalIdInput(**e) for e in details.get("external_ids", [])],
        )
        if ctype in _SERIES_TYPES and details.get("seasons"):
            self._enrich_existing_seasons_from_tmdb(media_id, best.tmdb_id, ctype, prefetched=details["seasons"])
        return TmdbSyncResult(
            media_id=media_id,
            synced=True,
            updated_fields=sorted(updated_fields),
            preserved_manual_fields=sorted(set(preserved)),
            message=f"Matched TMDb #{best.tmdb_id} ('{best.title}') and cached cover image locally.",
        )

    def link_media_to_tmdb(
        self,
        media_id: str,
        tmdb_id: str,
        media_type: ContentType,
        *,
        user_id: str = "default",
        overwrite_manual: bool = True,
    ) -> MediaDetail:
        """Explicitly links a media item to a user-chosen TMDb ID, downloads covers locally,
        and preserves all personal tracking data (status, rating, favorites, notes, collections, franchises)."""
        row = self.repo.get_media_row(media_id, user_id)
        if not row:
            raise EntertainmentNotFoundError(f"Media '{media_id}' not found.")
        owner = self.repo.find_media_by_external_id("tmdb", tmdb_id, user_id)
        if owner and owner != media_id:
            raise DuplicateMediaError(f"TMDb ID '{tmdb_id}' is already linked to another title (id={owner}).")

        details = self.tmdb.fetch_details(tmdb_id, media_type)
        manual = set() if overwrite_manual else set(_loads_list(row["manually_edited_fields_json"]))
        updates: Dict[str, Any] = {"metadata_synced_at": _utc_now(), "metadata_provider": "tmdb"}
        for field in _PROTECTED_SYNC_FIELDS:
            if field in ("genres", "countries", "languages") or field in manual:
                continue
            if field in details and details[field] is not None:
                val = details[field]
                if field == "poster_url" and val:
                    val = self.covers.download_url(val, prefix="poster")
                elif field == "backdrop_url" and val:
                    val = self.covers.download_url(val, prefix="backdrop")
                updates[field] = val
        if "director" not in manual and details.get("director"):
            updates["director"] = details["director"]
        if details.get("production_companies"):
            updates["production_companies"] = details["production_companies"]
        if details.get("cast"):
            updates["cast"] = details["cast"]
        if details.get("crew"):
            updates["crew"] = details["crew"]

        genres = None if "genres" in manual else details.get("genres", [])
        countries = None if "countries" in manual else details.get("countries", [])
        languages = None if "languages" in manual else details.get("languages", [])
        self.repo.update_media_record(
            media_id,
            user_id,
            updates=updates,
            genres=genres,
            countries=countries,
            languages=languages,
            external_ids=[ExternalIdInput(**e) for e in details.get("external_ids", [])],
        )
        if media_type in _SERIES_TYPES and details.get("seasons"):
            self._enrich_existing_seasons_from_tmdb(media_id, tmdb_id, media_type, prefetched=details["seasons"])
        return self.get_media_detail(media_id, user_id=user_id)

    def _enrich_existing_seasons_from_tmdb(
        self,
        media_id: str,
        tmdb_id: str,
        ctype: ContentType,
        *,
        prefetched: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        seasons_data = prefetched
        if seasons_data is None:
            try:
                seasons_data = self.tmdb.fetch_details(tmdb_id, ctype).get("seasons") or []
            except Exception:
                return
        existing = {s.season_number: s for s in self.repo.list_seasons_tree(media_id)}
        for s in seasons_data:
            s_num = int(s.get("season_number", 0))
            if s_num <= 0:
                continue
            poster = self.covers.download_url(s.get("poster_url"), prefix="season") if s.get("poster_url") else None
            if s_num in existing:
                cur = existing[s_num]
                patch: Dict[str, Any] = {}
                if not cur.release_date and s.get("release_date"):
                    patch["release_date"] = s["release_date"]
                if not cur.overview and s.get("overview"):
                    patch["overview"] = s["overview"]
                if not cur.poster_url and poster:
                    patch["poster_url"] = poster
                if cur.episode_count is None and s.get("episode_count"):
                    patch["episode_count"] = s["episode_count"]
                if patch:
                    self.repo.update_season(cur.id, patch)
            else:
                self.repo.create_season(
                    media_id,
                    season_number=s_num,
                    name=s.get("name") or f"Season {s_num}",
                    overview=s.get("overview") or "",
                    poster_url=poster,
                    release_date=s.get("release_date"),
                    episode_count=s.get("episode_count"),
                )

    def bulk_sync_tmdb(
        self,
        *,
        user_id: str = "default",
        limit: int = 30,
        only_unlinked: bool = True,
        skip_unmatched_cache: bool = True,
    ) -> Dict[str, Any]:
        """Auto-matches and syncs a bounded batch of library items against TMDb, skipping previously unmatched items so every batch makes forward progress."""
        if not self.tmdb.is_configured:
            raise TmdbNotConfiguredError(
                "TMDb credentials are not configured on the backend (.env)."
            )
        batch_cap = max(1, min(200, int(limit)))
        rows = self.repo.list_media_rows(user_id)
        candidates: List[Any] = []
        skipped = 0
        skipped_cached_unmatched = 0
        for row in rows:
            ext_ids = self.repo.get_external_ids(row["id"])
            has_tmdb = any(e.provider == "tmdb" for e in ext_ids)
            if only_unlinked and has_tmdb:
                skipped += 1
                continue
            if skip_unmatched_cache and self.repo.get_cache(f"tmdb_unmatched:{row['id']}") is not None:
                skipped_cached_unmatched += 1
                continue
            candidates.append(row)

        batch = candidates[:batch_cap]
        synced = 0
        unmatched = 0
        errors = 0
        processed = 0
        consecutive_unreachable = 0
        stopped_early = False
        stop_reason = ""
        time_budget_s = 45.0
        started = time.monotonic()
        for row in batch:
            if processed > 0 and (time.monotonic() - started) >= time_budget_s:
                stopped_early = True
                stop_reason = f"Reached {int(time_budget_s)}s batch time budget."
                break
            processed += 1
            try:
                res = self.auto_sync_media_from_tmdb(row["id"], user_id=user_id)
                consecutive_unreachable = 0
                if res.synced:
                    synced += 1
                else:
                    unmatched += 1
                    self.repo.set_cache(f"tmdb_unmatched:{row['id']}", {"reason": res.message}, ttl_seconds=7 * 86400)
            except TmdbUnreachableError as exc:
                errors += 1
                consecutive_unreachable += 1
                if consecutive_unreachable >= 2:
                    stopped_early = True
                    stop_reason = str(exc)
                    break
            except Exception:
                consecutive_unreachable = 0
                errors += 1

        remaining = max(0, len(candidates) - processed)
        msg = (
            f"TMDb sync done: {synced} synced, {unmatched} unmatched, {errors} errors, {remaining} remaining."
            if not stopped_early
            else f"TMDb sync paused early ({stop_reason}) — {synced} synced, {unmatched} unmatched, {errors} errors, {remaining} remaining."
        )
        return {
            "processed": processed,
            "synced": synced,
            "unmatched": unmatched,
            "errors": errors,
            "skipped_already_linked": skipped,
            "skipped_previously_unmatched": skipped_cached_unmatched,
            "remaining": remaining,
            "stopped_early": stopped_early,
            "message": msg,
        }

    # ------------------------------------------------------------------
    # Customizable Watch Statuses & Smart Collection Organizer
    # ------------------------------------------------------------------

    def list_watch_statuses(self, *, user_id: str = "default") -> List[CustomWatchStatus]:
        return self.repo.list_watch_statuses(user_id)

    def create_watch_status(self, req: CustomWatchStatusCreate, *, user_id: str = "default") -> CustomWatchStatus:
        return self.repo.create_watch_status(user_id, req.label, req.color_hex, req.sort_order)

    def update_watch_status(self, status_id: str, req: CustomWatchStatusUpdate, *, user_id: str = "default") -> CustomWatchStatus:
        res = self.repo.update_watch_status(status_id, user_id, req.model_dump(exclude_unset=True))
        if not res:
            raise EntertainmentNotFoundError(f"Watch status '{status_id}' not found.")
        return res

    def delete_watch_status(self, status_id: str, *, user_id: str = "default") -> bool:
        if not self.repo.delete_watch_status(status_id, user_id):
            raise EntertainmentNotFoundError(f"Watch status '{status_id}' not found.")
        return True

    def auto_organize_collections(self, *, user_id: str = "default") -> Dict[str, Any]:
        """Creates and populates smart cross-cutting collections directly from real DB genres, ratings, and favorites."""
        summaries_map, _ = self._summary_map(user_id)
        items = list(summaries_map.values())
        rules: List[Tuple[str, str, Any]] = [
            ("Sci-Fi & Mind-Bending", "Auto-organized Sci-Fi movies and series.", lambda m: any(g.lower() in ("sci-fi", "science fiction") for g in m.genres)),
            ("Action & Thriller", "Auto-organized Action and Thriller titles.", lambda m: any(g.lower() in ("action", "thriller", "action & adventure") for g in m.genres)),
            ("Drama & Romance", "Auto-organized Drama and Romance titles.", lambda m: any(g.lower() in ("drama", "romance") for g in m.genres)),
            ("Comedy & Family", "Auto-organized Comedy and Family titles.", lambda m: any(g.lower() in ("comedy", "family") for g in m.genres)),
            ("Horror & Mystery", "Auto-organized Horror, Mystery, and Crime titles.", lambda m: any(g.lower() in ("horror", "mystery", "crime") for g in m.genres)),
            ("Animation & Anime", "Auto-organized Animation and Anime titles.", lambda m: m.content_type == ContentType.ANIME or any(g.lower() == "animation" for g in m.genres)),
            ("Top Rated (8+)", "Titles rated 8/10 or higher personally or on TMDb.", lambda m: (m.personal_rating or 0) >= 8 or (m.external_rating or 0) >= 8.0),
            ("Favorites", "All your favorited titles.", lambda m: m.is_favorite),
        ]
        updated: List[Dict[str, Any]] = []
        total_links = 0
        for cname, desc, pred in rules:
            matched = [m for m in items if pred(m)]
            if not matched:
                continue
            col = self.repo.ensure_collection(user_id, cname)
            self.repo.update_collection(col["id"], user_id, {"description": desc})
            existing_ids = set(self.repo.list_collection_media_ids(col["id"]))
            added = 0
            for m in matched:
                if m.id not in existing_ids:
                    self.repo.add_collection_item(col["id"], m.id)
                    added += 1
                    total_links += 1
            updated.append({"name": cname, "matched": len(matched), "added": added})
        return {
            "collections_updated": len(updated),
            "links_added": total_links,
            "collections": updated,
            "message": f"Updated {len(updated)} smart collection(s) and added {total_links} item link(s)." if updated else "No tagged titles yet — sync with TMDb first to populate genres.",
        }

    # ------------------------------------------------------------------
    # Cover Images (Local Disk Storage & Backfill)
    # ------------------------------------------------------------------

    def save_media_cover(
        self,
        media_id: str,
        *,
        user_id: str = "default",
        kind: str = "poster",
        image_base64: Optional[str] = None,
        content_type: str = "",
        url: Optional[str] = None,
    ) -> MediaDetail:
        if kind not in ("poster", "backdrop"):
            raise ValueError("kind must be 'poster' or 'backdrop'.")
        if not self.repo.get_media_row(media_id, user_id):
            raise EntertainmentNotFoundError(f"Media '{media_id}' not found.")
        if image_base64:
            saved_url = self.covers.save_base64(image_base64, content_type=content_type, prefix=kind)
        elif url:
            saved_url = self.covers.download_url(url, prefix=kind)
            if not saved_url:
                raise ValueError("Provide a valid cover image URL or base64 payload.")
        else:
            raise ValueError("Provide either image_base64 or url.")
        field = "poster_url" if kind == "poster" else "backdrop_url"
        self.repo.update_media_record(media_id, user_id, updates={field: saved_url}, mark_manual_fields=[field])
        return self.get_media_detail(media_id, user_id=user_id)

    def backfill_remote_covers(self, *, user_id: str = "default") -> Dict[str, int]:
        rows = self.repo.list_media_rows(user_id)
        downloaded = 0
        already_local = 0
        failed = 0
        for row in rows:
            updates: Dict[str, Any] = {}
            for field, prefix in (("poster_url", "poster"), ("backdrop_url", "backdrop")):
                val = row[field]
                if not val:
                    continue
                if is_local_cover_url(val):
                    already_local += 1
                    continue
                local = self.covers.download_url(val, prefix=prefix)
                if local and is_local_cover_url(local):
                    updates[field] = local
                    downloaded += 1
                else:
                    failed += 1
            if updates:
                self.repo.update_media_record(row["id"], user_id, updates=updates)
        return {"downloaded": downloaded, "already_local": already_local, "failed": failed}

    # ------------------------------------------------------------------
    # Microsoft To Do Importer
    # ------------------------------------------------------------------

    def preview_import(self, req: ImportPreviewRequest, *, user_id: str = "default") -> ImportPreviewResponse:
        rows: List[Tuple[str, str, str, Optional[bool], str]] = []
        if req.source_format == ImportSourceFormat.CSV:
            reader = csv.DictReader(io.StringIO(req.content))
            for r in reader:
                norm = {str(k).strip().lower(): str(v or "").strip() for k, v in r.items() if k}
                title = norm.get("title") or norm.get("subject") or norm.get("task") or norm.get("name") or ""
                if not title:
                    continue
                lst = norm.get("list") or norm.get("list_name") or norm.get("category") or req.default_list_name
                st = norm.get("status") or norm.get("completed") or ""
                notes = norm.get("notes") or norm.get("body") or ""
                done_flag = True if st.lower() in ("true", "yes", "1", "checked") else (False if st.lower() in ("false", "no", "0") else None)
                rows.append((title, lst, st, done_flag, notes))
        elif req.source_format == ImportSourceFormat.JSON:
            parsed = json.loads(req.content)
            items_raw = parsed if isinstance(parsed, list) else (parsed.get("value") or parsed.get("tasks") or parsed.get("items") or [])
            for r in items_raw:
                if not isinstance(r, dict):
                    continue
                title = str(r.get("title") or r.get("subject") or r.get("name") or "").strip()
                if not title:
                    continue
                lst = str(r.get("list") or r.get("listName") or r.get("category") or req.default_list_name).strip()
                st = str(r.get("status") or "").strip()
                body = r.get("body")
                notes = body.get("content", "") if isinstance(body, dict) else str(r.get("notes") or "")
                rows.append((title, lst, st, None, str(notes)))
        else:
            for line in req.content.splitlines():
                cleaned = _clean_import_title(line)
                if not cleaned:
                    continue
                is_checked = bool(re.match(r"^\s*(?:[-*•]\s*)?\[[xX]\]", line))
                rows.append((line.strip(), req.default_list_name, "completed" if is_checked else "", is_checked or None, ""))

        preview_items: List[ImportPreviewItem] = []
        dup_cnt = 0
        amb_cnt = 0
        for idx, (raw_title, list_name, src_status, done_flag, notes) in enumerate(rows):
            cleaned = _clean_import_title(raw_title)
            if not cleaned:
                continue
            existing = self.repo.find_media_by_title(cleaned, user_id)
            mapped, ambiguous = _map_import_status(src_status, is_completed_flag=done_flag)
            if ambiguous:
                amb_cnt += 1
            if existing:
                dup_cnt += 1
            tmdb_match: Optional[TmdbSearchResult] = None
            if req.lookup_tmdb and self.tmdb.is_configured:
                try:
                    hits = self.tmdb.search(cleaned, "multi")
                    tmdb_match = hits[0] if hits else None
                except Exception:
                    tmdb_match = None
            preview_items.append(
                ImportPreviewItem(
                    row_index=idx,
                    raw_title=raw_title,
                    cleaned_title=cleaned,
                    list_name=list_name or req.default_list_name,
                    inferred_type=_infer_type_from_text(cleaned, list_name),
                    source_status=src_status,
                    mapped_status=mapped,
                    status_ambiguous=ambiguous,
                    duplicate_media_id=existing["id"] if existing else None,
                    duplicate_title=existing["title"] if existing else None,
                    tmdb_match=tmdb_match,
                    suggested_action=ImportItemAction.SKIP if existing else ImportItemAction.IMPORT,
                    notes=notes,
                )
            )
        return ImportPreviewResponse(
            total_rows=len(preview_items),
            new_count=len(preview_items) - dup_cnt,
            duplicate_count=dup_cnt,
            ambiguous_status_count=amb_cnt,
            items=preview_items,
        )

    def confirm_import(self, req: ImportConfirmRequest, *, user_id: str = "default") -> ImportConfirmResponse:
        imported = 0
        skipped = 0
        merged = 0
        unmatched = 0
        created_cols: set[str] = set()
        details: List[str] = []

        # Cache existing titles and collections once to avoid O(N^2) hydration scans on bulk imports.
        existing_titles: Dict[str, str] = {}
        for r in self.repo.list_media_rows(user_id):
            norm = " ".join(str(r["title"] or "").split()).strip().lower()
            if norm and norm not in existing_titles:
                existing_titles[norm] = str(r["id"])
        col_cache: Dict[str, Any] = {
            str(c["name"]).strip().lower(): c for c in self.repo.list_collections(user_id)
        }

        for item in req.items:
            if item.action == ImportItemAction.SKIP:
                skipped += 1
                details.append(f"Skipped: {item.title}")
                continue

            target_id: Optional[str] = None
            norm_title = " ".join(item.title.split()).strip().lower()

            if item.action == ImportItemAction.MERGE and item.duplicate_media_id:
                if item.duplicate_media_id in existing_titles.values() or self.repo.get_media_row(item.duplicate_media_id, user_id):
                    target_id = item.duplicate_media_id
                    if item.notes:
                        self.repo.add_note(user_id, "media", target_id, item.notes)
                    merged += 1
                    details.append(f"Merged note/list into: {item.title}")
                else:
                    unmatched += 1
                    continue
            elif norm_title in existing_titles:
                # Idempotent guard: never create duplicates if a previous bulk import already added this title.
                target_id = existing_titles[norm_title]
                skipped += 1
                details.append(f"Already exists (skipped duplicate): {item.title}")
            else:
                if item.tmdb_id and self.tmdb.is_configured:
                    try:
                        med = self.import_from_tmdb(
                            TmdbImportRequest(
                                tmdb_id=item.tmdb_id,
                                media_type=item.content_type,
                                add_to_watchlist=item.add_to_watchlist,
                                watchlist_status=item.mapped_status or WatchStatus.WANT_TO_WATCH,
                            ),
                            user_id=user_id,
                        )
                        target_id = med.id
                    except (TmdbNotConfiguredError, Exception):
                        target_id = None
                if not target_id:
                    if not item.tmdb_id:
                        unmatched += 1
                    target_id = self._create_media_id(
                        MediaCreate(
                            title=item.title.strip(),
                            content_type=item.content_type,
                            add_to_watchlist=item.add_to_watchlist,
                            watchlist_status=item.mapped_status or WatchStatus.WANT_TO_WATCH,
                        ),
                        user_id=user_id,
                    )
                if norm_title:
                    existing_titles[norm_title] = target_id
                if item.notes:
                    self.repo.add_note(user_id, "media", target_id, item.notes)
                imported += 1
                details.append(f"Imported: {item.title}")

            if item.add_to_collection and item.list_name.strip() and target_id:
                lname = item.list_name.strip()
                lkey = lname.lower()
                col = col_cache.get(lkey)
                if col is None:
                    col = self.repo.ensure_collection(user_id, lname)
                    col_cache[lkey] = col
                created_cols.add(col["name"])
                self.repo.add_collection_item(col["id"], target_id)

        return ImportConfirmResponse(
            imported=imported,
            skipped=skipped,
            merged=merged,
            unmatched=unmatched,
            created_collections=sorted(created_cols),
            details=details,
        )


entertainment_service = EntertainmentService()
