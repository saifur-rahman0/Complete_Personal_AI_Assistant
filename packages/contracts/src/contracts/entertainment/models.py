"""Pydantic contracts for the Personal Entertainment Library & Watchlist Management System."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


class ContentType(str, Enum):
    MOVIE = "movie"
    TV_SERIES = "tv_series"
    WEB_SERIES = "web_series"
    ANIME = "anime"
    DOCUMENTARY = "documentary"
    SHORT_FILM = "short_film"
    REALITY_SHOW = "reality_show"
    TV_SHOW = "tv_show"
    OTHER = "other"


class WatchStatus(str, Enum):
    WANT_TO_WATCH = "want_to_watch"
    WATCHING = "watching"
    COMPLETED = "completed"
    ON_HOLD = "on_hold"
    DROPPED = "dropped"
    REWATCHING = "rewatching"


class PriorityLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class MediaRelationshipType(str, Enum):
    SEQUEL = "sequel"
    PREQUEL = "prequel"
    SPIN_OFF = "spin_off"
    REBOOT = "reboot"
    REMAKE = "remake"
    SHARED_UNIVERSE = "shared_universe"
    CROSSOVER = "crossover"
    RELATED = "related"
    ADAPTATION = "adaptation"
    PART_OF = "part_of"


class WatchOrderMode(str, Enum):
    RELEASE = "release"
    MANUAL = "manual"
    CHRONOLOGICAL = "chronological"


class SeasonStatus(str, Enum):
    UPCOMING = "upcoming"
    AIRING = "airing"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


class TaxonomyCategory(str, Enum):
    INDUSTRY = "industry"
    LANGUAGE = "language"
    COUNTRY = "country"
    GENRE = "genre"


class ImportSourceFormat(str, Enum):
    CSV = "csv"
    JSON = "json"
    TEXT = "text"


class ImportItemAction(str, Enum):
    IMPORT = "import"
    SKIP = "skip"
    MERGE = "merge"


# ---------------------------------------------------------------------------
# Taxonomy & External Identifiers
# ---------------------------------------------------------------------------


class TaxonomyItem(BaseModel):
    id: str
    category: TaxonomyCategory
    name: str
    slug: str
    is_custom: bool = False


class ExternalIdInput(BaseModel):
    provider: str = Field(..., min_length=1, max_length=40)
    external_id: str = Field(..., min_length=1, max_length=120)
    external_rating: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    external_vote_count: Optional[int] = Field(default=None, ge=0)
    external_url: Optional[str] = Field(default=None, max_length=500)


class MediaExternalId(ExternalIdInput):
    id: str
    media_id: str
    updated_at: datetime


# ---------------------------------------------------------------------------
# Media
# ---------------------------------------------------------------------------


class MediaBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    original_title: Optional[str] = Field(default=None, max_length=300)
    content_type: ContentType = ContentType.MOVIE
    overview: str = ""
    poster_url: Optional[str] = Field(default=None, max_length=1000)
    backdrop_url: Optional[str] = Field(default=None, max_length=1000)
    release_date: Optional[str] = Field(default=None, max_length=32)
    release_year: Optional[int] = Field(default=None, ge=1888, le=2200)
    runtime_minutes: Optional[int] = Field(default=None, ge=0, le=100000)
    original_language: Optional[str] = Field(default=None, max_length=40)
    content_rating: Optional[str] = Field(default=None, max_length=40)
    director: Optional[str] = Field(default=None, max_length=300)
    production_companies: List[str] = Field(default_factory=list)
    cast: List[Dict[str, Any]] = Field(default_factory=list)
    crew: List[Dict[str, Any]] = Field(default_factory=list)
    genres: List[str] = Field(default_factory=list)
    industries: List[str] = Field(default_factory=list)
    languages: List[str] = Field(default_factory=list)
    countries: List[str] = Field(default_factory=list)
    external_ids: List[ExternalIdInput] = Field(default_factory=list)
    metadata_provider: str = "manual"
    metadata_synced_at: Optional[datetime] = None

    @field_validator("release_date")
    @classmethod
    def _clean_date(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        s = v.strip()
        return s or None


class MediaCreate(MediaBase):
    add_to_watchlist: bool = False
    watchlist_status: str = WatchStatus.WANT_TO_WATCH.value
    watchlist_priority: PriorityLevel = PriorityLevel.MEDIUM


class MediaUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    original_title: Optional[str] = Field(default=None, max_length=300)
    content_type: Optional[ContentType] = None
    overview: Optional[str] = None
    poster_url: Optional[str] = Field(default=None, max_length=1000)
    backdrop_url: Optional[str] = Field(default=None, max_length=1000)
    release_date: Optional[str] = Field(default=None, max_length=32)
    release_year: Optional[int] = Field(default=None, ge=1888, le=2200)
    runtime_minutes: Optional[int] = Field(default=None, ge=0, le=100000)
    original_language: Optional[str] = Field(default=None, max_length=40)
    content_rating: Optional[str] = Field(default=None, max_length=40)
    director: Optional[str] = Field(default=None, max_length=300)
    production_companies: Optional[List[str]] = None
    cast: Optional[List[Dict[str, Any]]] = None
    crew: Optional[List[Dict[str, Any]]] = None
    genres: Optional[List[str]] = None
    industries: Optional[List[str]] = None
    languages: Optional[List[str]] = None
    countries: Optional[List[str]] = None
    external_ids: Optional[List[ExternalIdInput]] = None
    mark_manual: bool = True


# ---------------------------------------------------------------------------
# Personal Tracking (Watchlist, History, Sessions, Ratings, Favorites, Notes)
# ---------------------------------------------------------------------------


class CustomWatchStatus(BaseModel):
    id: str
    slug: str
    label: str
    color_hex: str = "#62B8F5"
    sort_order: int = 0
    is_default: bool = False


class CustomWatchStatusCreate(BaseModel):
    label: str = Field(..., min_length=1, max_length=60)
    color_hex: str = Field(default="#62B8F5", max_length=20)
    sort_order: int = 100


class CustomWatchStatusUpdate(BaseModel):
    label: Optional[str] = Field(default=None, min_length=1, max_length=60)
    color_hex: Optional[str] = Field(default=None, max_length=20)
    sort_order: Optional[int] = None


class WatchlistUpsertRequest(BaseModel):
    status: str = WatchStatus.WANT_TO_WATCH.value
    priority: PriorityLevel = PriorityLevel.MEDIUM
    notes: str = ""
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    rewatch_count: Optional[int] = Field(default=None, ge=0)
    record_history: bool = True


class WatchlistRecord(BaseModel):
    id: str
    user_id: str
    media_id: str
    status: str
    priority: PriorityLevel
    notes: str = ""
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    rewatch_count: int = 0
    updated_at: datetime
    created_at: datetime


class RatingUpsertRequest(BaseModel):
    score: int = Field(..., ge=1, le=10)
    review: str = ""


class RatingResponse(BaseModel):
    id: str
    user_id: str
    media_id: str
    score: int
    review: str = ""
    rated_at: datetime
    updated_at: datetime


class FavoriteToggleResponse(BaseModel):
    media_id: str
    is_favorite: bool


class EntertainmentNoteCreate(BaseModel):
    content: str = Field(..., min_length=1, max_length=5000)
    entity_type: str = Field(default="media", pattern="^(media|franchise|collection|episode)$")
    entity_id: str = Field(..., min_length=1, max_length=120)


class EntertainmentNoteResponse(BaseModel):
    id: str
    user_id: str
    entity_type: str
    entity_id: str
    content: str
    created_at: datetime
    updated_at: datetime


class WatchHistoryCreate(BaseModel):
    media_id: str
    episode_id: Optional[str] = None
    watched_at: Optional[datetime] = None
    completion_status: str = "completed"
    rewatch_number: Optional[int] = Field(default=None, ge=0)
    notes: str = ""


class WatchHistoryEntry(BaseModel):
    id: str
    user_id: str
    media_id: str
    media_title: str = ""
    media_type: Optional[ContentType] = None
    episode_id: Optional[str] = None
    episode_label: Optional[str] = None
    watched_at: datetime
    completion_status: str = "completed"
    rewatch_number: int = 0
    notes: str = ""


class WatchSessionCreate(BaseModel):
    media_id: str
    episode_id: Optional[str] = None
    session_date: Optional[str] = None
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    duration_minutes: Optional[int] = Field(default=None, ge=0, le=1440)
    notes: str = ""


class WatchSessionResponse(BaseModel):
    id: str
    user_id: str
    media_id: str
    media_title: str = ""
    episode_id: Optional[str] = None
    session_date: str
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    duration_minutes: Optional[int] = None
    notes: str = ""
    created_at: datetime


# ---------------------------------------------------------------------------
# TV Series Hierarchy (Season -> Optional Part -> Episode)
# ---------------------------------------------------------------------------


class EpisodeCreate(BaseModel):
    episode_number: int = Field(..., ge=0, le=10000)
    name: str = Field(..., min_length=1, max_length=300)
    part_id: Optional[str] = None
    overview: str = ""
    air_date: Optional[str] = None
    runtime_minutes: Optional[int] = Field(default=None, ge=0, le=10000)
    still_url: Optional[str] = None
    notes: str = ""


class EpisodeUpdate(BaseModel):
    episode_number: Optional[int] = Field(default=None, ge=0, le=10000)
    name: Optional[str] = Field(default=None, min_length=1, max_length=300)
    part_id: Optional[str] = None
    overview: Optional[str] = None
    air_date: Optional[str] = None
    runtime_minutes: Optional[int] = Field(default=None, ge=0, le=10000)
    still_url: Optional[str] = None
    watched: Optional[bool] = None
    watched_at: Optional[datetime] = None
    notes: Optional[str] = None


class EpisodeResponse(BaseModel):
    id: str
    season_id: str
    part_id: Optional[str] = None
    episode_number: int
    name: str
    overview: str = ""
    air_date: Optional[str] = None
    runtime_minutes: Optional[int] = None
    still_url: Optional[str] = None
    watched: bool = False
    watched_at: Optional[datetime] = None
    rewatch_count: int = 0
    notes: str = ""


class SeasonPartCreate(BaseModel):
    part_number: int = Field(..., ge=1, le=100)
    name: str = Field(..., min_length=1, max_length=200)
    overview: str = ""
    release_date: Optional[str] = None
    episode_count: Optional[int] = Field(default=None, ge=0)
    manual_order: int = 0


class SeasonPartUpdate(BaseModel):
    part_number: Optional[int] = Field(default=None, ge=1, le=100)
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    overview: Optional[str] = None
    release_date: Optional[str] = None
    episode_count: Optional[int] = Field(default=None, ge=0)
    manual_order: Optional[int] = None


class SeasonPartResponse(BaseModel):
    id: str
    season_id: str
    part_number: int
    name: str
    overview: str = ""
    release_date: Optional[str] = None
    episode_count: Optional[int] = None
    manual_order: int = 0
    episodes: List[EpisodeResponse] = Field(default_factory=list)
    watched_episodes: int = 0
    total_trackable_episodes: int = 0
    completion_pct: Optional[float] = None


class SeasonCreate(BaseModel):
    season_number: int = Field(..., ge=0, le=500)
    name: str = Field(..., min_length=1, max_length=200)
    overview: str = ""
    poster_url: Optional[str] = None
    release_date: Optional[str] = None
    episode_count: Optional[int] = Field(default=None, ge=0)
    status: SeasonStatus = SeasonStatus.UNKNOWN
    manual_order: int = 0


class SeasonUpdate(BaseModel):
    season_number: Optional[int] = Field(default=None, ge=0, le=500)
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    overview: Optional[str] = None
    poster_url: Optional[str] = None
    release_date: Optional[str] = None
    episode_count: Optional[int] = Field(default=None, ge=0)
    status: Optional[SeasonStatus] = None
    manual_order: Optional[int] = None


class SeasonResponse(BaseModel):
    id: str
    media_id: str
    season_number: int
    name: str
    overview: str = ""
    poster_url: Optional[str] = None
    release_date: Optional[str] = None
    episode_count: Optional[int] = None
    status: SeasonStatus = SeasonStatus.UNKNOWN
    manual_order: int = 0
    parts: List[SeasonPartResponse] = Field(default_factory=list)
    episodes: List[EpisodeResponse] = Field(default_factory=list)
    watched_episodes: int = 0
    total_trackable_episodes: int = 0
    completion_pct: Optional[float] = None


class BulkEpisodeWatchRequest(BaseModel):
    episode_ids: List[str] = Field(..., min_length=1)
    watched: bool = True
    watched_at: Optional[datetime] = None


class SeasonProgressResponse(BaseModel):
    season_id: str
    season_number: int
    name: str
    watched_episodes: int
    unwatched_episodes: int
    total_trackable_episodes: int
    completion_pct: Optional[float] = None


class SeriesProgressResponse(BaseModel):
    media_id: str
    watched_episodes: int
    unwatched_episodes: int
    total_trackable_episodes: int
    completion_pct: Optional[float] = None
    next_unwatched_episode: Optional[EpisodeResponse] = None
    seasons: List[SeasonProgressResponse] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Universes, Franchises & Relationships
# ---------------------------------------------------------------------------


class UniverseCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    cover_url: Optional[str] = None


class UniverseUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    cover_url: Optional[str] = None


class UniverseResponse(BaseModel):
    id: str
    user_id: str
    name: str
    description: str = ""
    cover_url: Optional[str] = None
    franchise_count: int = 0
    created_at: datetime
    updated_at: datetime


class FranchiseCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    universe_id: Optional[str] = None
    description: str = ""
    cover_url: Optional[str] = None
    notes: str = ""
    default_order_mode: WatchOrderMode = WatchOrderMode.RELEASE


class FranchiseUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    universe_id: Optional[str] = None
    description: Optional[str] = None
    cover_url: Optional[str] = None
    notes: Optional[str] = None
    default_order_mode: Optional[WatchOrderMode] = None


class FranchiseResponse(BaseModel):
    id: str
    user_id: str
    universe_id: Optional[str] = None
    universe_name: Optional[str] = None
    name: str
    description: str = ""
    cover_url: Optional[str] = None
    notes: str = ""
    default_order_mode: WatchOrderMode = WatchOrderMode.RELEASE
    total_items: int = 0
    watched_count: int = 0
    pending_count: int = 0
    completion_pct: Optional[float] = None
    created_at: datetime
    updated_at: datetime


class FranchiseMemberCreate(BaseModel):
    media_id: str
    role_label: str = ""
    manual_order: Optional[int] = None
    chronological_order: Optional[int] = None


class MediaRelationshipCreate(BaseModel):
    source_media_id: str
    target_media_id: str
    relationship_type: MediaRelationshipType
    notes: str = ""


class MediaRelationshipResponse(BaseModel):
    id: str
    source_media_id: str
    source_title: str = ""
    target_media_id: str
    target_title: str = ""
    relationship_type: MediaRelationshipType
    notes: str = ""
    created_at: datetime


class OrderUpdateItem(BaseModel):
    media_id: str
    order_index: int = Field(..., ge=0)


class OrderUpdateRequest(BaseModel):
    order_mode: WatchOrderMode = WatchOrderMode.MANUAL
    items: List[OrderUpdateItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Media Summary / Detail
# ---------------------------------------------------------------------------


class MediaSummary(BaseModel):
    id: str
    user_id: str
    title: str
    original_title: Optional[str] = None
    content_type: ContentType
    overview: str = ""
    poster_url: Optional[str] = None
    backdrop_url: Optional[str] = None
    release_date: Optional[str] = None
    release_year: Optional[int] = None
    runtime_minutes: Optional[int] = None
    original_language: Optional[str] = None
    content_rating: Optional[str] = None
    genres: List[str] = Field(default_factory=list)
    industries: List[str] = Field(default_factory=list)
    languages: List[str] = Field(default_factory=list)
    countries: List[str] = Field(default_factory=list)
    watch_status: Optional[str] = None
    priority: Optional[PriorityLevel] = None
    personal_rating: Optional[int] = None
    external_rating: Optional[float] = None
    is_favorite: bool = False
    rewatch_count: int = 0
    progress_pct: Optional[float] = None
    watched_episodes: int = 0
    total_episodes: int = 0
    franchise_names: List[str] = Field(default_factory=list)
    metadata_provider: str = "manual"
    created_at: datetime
    updated_at: datetime


class FranchiseMemberResponse(BaseModel):
    media: MediaSummary
    role_label: str = ""
    release_position: int = 0
    manual_order: int = 0
    chronological_order: Optional[int] = None


class FranchiseDetailResponse(FranchiseResponse):
    order_mode: WatchOrderMode = WatchOrderMode.RELEASE
    members: List[FranchiseMemberResponse] = Field(default_factory=list)
    relationships: List[MediaRelationshipResponse] = Field(default_factory=list)


class MediaDetail(MediaSummary):
    director: Optional[str] = None
    production_companies: List[str] = Field(default_factory=list)
    cast: List[Dict[str, Any]] = Field(default_factory=list)
    crew: List[Dict[str, Any]] = Field(default_factory=list)
    external_ids: List[MediaExternalId] = Field(default_factory=list)
    manually_edited_fields: List[str] = Field(default_factory=list)
    metadata_synced_at: Optional[datetime] = None
    watchlist: Optional[WatchlistRecord] = None
    rating: Optional[RatingResponse] = None
    seasons: List[SeasonResponse] = Field(default_factory=list)
    series_progress: Optional[SeriesProgressResponse] = None
    franchises: List[FranchiseResponse] = Field(default_factory=list)
    relationships: List[MediaRelationshipResponse] = Field(default_factory=list)
    collections: List[str] = Field(default_factory=list)
    notes: List[EntertainmentNoteResponse] = Field(default_factory=list)
    recent_history: List[WatchHistoryEntry] = Field(default_factory=list)


class PaginatedMedia(BaseModel):
    items: List[MediaSummary]
    total: int
    page: int
    page_size: int
    total_pages: int


# ---------------------------------------------------------------------------
# Collections & Custom Orders
# ---------------------------------------------------------------------------


class CollectionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    cover_url: Optional[str] = None
    is_private: bool = True
    notes: str = ""


class CollectionUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    cover_url: Optional[str] = None
    is_private: Optional[bool] = None
    notes: Optional[str] = None


class CollectionItemAdd(BaseModel):
    media_id: str
    manual_order: Optional[int] = None


class CollectionResponse(BaseModel):
    id: str
    user_id: str
    name: str
    description: str = ""
    cover_url: Optional[str] = None
    is_private: bool = True
    notes: str = ""
    total_items: int = 0
    watched_count: int = 0
    completion_pct: Optional[float] = None
    created_at: datetime
    updated_at: datetime


class CollectionDetailResponse(CollectionResponse):
    items: List[MediaSummary] = Field(default_factory=list)


class CustomOrderItemInput(BaseModel):
    media_id: str
    position: int = Field(..., ge=0)
    note: str = ""


class CustomOrderCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    scope_type: str = Field(default="global", pattern="^(global|franchise|collection)$")
    scope_id: Optional[str] = None
    description: str = ""
    items: List[CustomOrderItemInput] = Field(default_factory=list)


class CustomOrderUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    items: Optional[List[CustomOrderItemInput]] = None


class CustomOrderResponse(BaseModel):
    id: str
    user_id: str
    name: str
    scope_type: str
    scope_id: Optional[str] = None
    description: str = ""
    items: List[CustomOrderItemInput] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Reminders
# ---------------------------------------------------------------------------


class EntertainmentReminderCreate(BaseModel):
    media_id: Optional[str] = None
    title: str = Field(..., min_length=1, max_length=240)
    remind_at: str = Field(..., min_length=1, max_length=40)
    release_date: Optional[str] = None
    notes: str = ""


class EntertainmentReminderUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=240)
    remind_at: Optional[str] = Field(default=None, max_length=40)
    release_date: Optional[str] = None
    notes: Optional[str] = None
    completed: Optional[bool] = None


class EntertainmentReminderResponse(BaseModel):
    id: str
    user_id: str
    media_id: Optional[str] = None
    media_title: Optional[str] = None
    title: str
    remind_at: str
    release_date: Optional[str] = None
    notes: str = ""
    completed: bool = False
    created_at: datetime


# ---------------------------------------------------------------------------
# Random Watch Picker
# ---------------------------------------------------------------------------


class RandomPickRequest(BaseModel):
    content_types: List[ContentType] = Field(default_factory=list)
    collection_id: Optional[str] = None
    favorites_only: bool = False
    want_to_watch_only: bool = False
    exclude_watched: bool = True
    exclude_dropped: bool = True
    genre: Optional[str] = None
    industry: Optional[str] = None
    language: Optional[str] = None
    max_runtime_minutes: Optional[int] = Field(default=None, ge=1)
    min_year: Optional[int] = Field(default=None, ge=1888)
    max_year: Optional[int] = Field(default=None, le=2200)
    exclude_ids: List[str] = Field(default_factory=list)


class RandomPickResponse(BaseModel):
    item: Optional[MediaSummary] = None
    candidate_count: int = 0
    message: str = ""


# ---------------------------------------------------------------------------
# Dashboard & Analytics
# ---------------------------------------------------------------------------


class DistributionBucket(BaseModel):
    label: str
    count: int


class MonthlyActivityPoint(BaseModel):
    period: str
    movies_watched: int = 0
    episodes_watched: int = 0
    total: int = 0


class FranchiseStatItem(BaseModel):
    id: str
    name: str
    total_items: int
    watched_count: int
    pending_count: int
    completion_pct: Optional[float] = None


class ViewingTimeBreakdown(BaseModel):
    estimated_completed_minutes: int = 0
    actual_session_minutes: int = 0
    session_count: int = 0
    note: str = "Estimated runtime is summed only from completed media with known runtimes; actual session duration counts only logged watch sessions."


class DashboardResponse(BaseModel):
    total_movies: int = 0
    movies_watched: int = 0
    movies_pending: int = 0
    series_in_progress: int = 0
    series_completed: int = 0
    total_episodes_watched: int = 0
    watchlist_count: int = 0
    favorites_count: int = 0
    continue_watching: List[MediaSummary] = Field(default_factory=list)
    recently_added: List[MediaSummary] = Field(default_factory=list)
    want_to_watch: List[MediaSummary] = Field(default_factory=list)
    recently_watched: List[WatchHistoryEntry] = Field(default_factory=list)
    favorite_movies: List[MediaSummary] = Field(default_factory=list)
    favorite_series: List[MediaSummary] = Field(default_factory=list)
    upcoming_releases: List[MediaSummary] = Field(default_factory=list)
    recent_franchises: List[FranchiseResponse] = Field(default_factory=list)
    random_suggestion: Optional[MediaSummary] = None
    tmdb_configured: bool = False


class AnalyticsResponse(BaseModel):
    total_media: int = 0
    movies_watched: int = 0
    series_completed: int = 0
    episodes_watched: int = 0
    pending_items: int = 0
    currently_watching: int = 0
    monthly_activity: List[MonthlyActivityPoint] = Field(default_factory=list)
    yearly_activity: List[MonthlyActivityPoint] = Field(default_factory=list)
    by_industry: List[DistributionBucket] = Field(default_factory=list)
    by_genre: List[DistributionBucket] = Field(default_factory=list)
    by_country: List[DistributionBucket] = Field(default_factory=list)
    by_language: List[DistributionBucket] = Field(default_factory=list)
    rating_distribution: List[DistributionBucket] = Field(default_factory=list)
    franchise_stats: List[FranchiseStatItem] = Field(default_factory=list)
    viewing_time: ViewingTimeBreakdown = Field(default_factory=ViewingTimeBreakdown)


# ---------------------------------------------------------------------------
# TMDb Metadata Integration
# ---------------------------------------------------------------------------


class TmdbStatusResponse(BaseModel):
    configured: bool
    provider: str = "tmdb"
    cached_entries: int = 0
    message: str = ""


class TmdbSearchResult(BaseModel):
    tmdb_id: str
    media_type: ContentType
    title: str
    original_title: Optional[str] = None
    overview: str = ""
    release_date: Optional[str] = None
    release_year: Optional[int] = None
    poster_url: Optional[str] = None
    backdrop_url: Optional[str] = None
    external_rating: Optional[float] = None
    original_language: Optional[str] = None


class TmdbImportRequest(BaseModel):
    tmdb_id: str = Field(..., min_length=1, max_length=40)
    media_type: ContentType = ContentType.MOVIE
    add_to_watchlist: bool = False
    watchlist_status: WatchStatus = WatchStatus.WANT_TO_WATCH
    import_seasons: bool = True
    overrides: Dict[str, Any] = Field(default_factory=dict)


class TmdbSyncResult(BaseModel):
    media_id: str
    synced: bool
    updated_fields: List[str] = Field(default_factory=list)
    preserved_manual_fields: List[str] = Field(default_factory=list)
    message: str = ""


# ---------------------------------------------------------------------------
# Microsoft To Do Import
# ---------------------------------------------------------------------------


class ImportPreviewRequest(BaseModel):
    source_format: ImportSourceFormat = ImportSourceFormat.CSV
    content: str = Field(..., min_length=1)
    default_list_name: str = "Imported Watchlist"
    lookup_tmdb: bool = False


class ImportPreviewItem(BaseModel):
    row_index: int
    raw_title: str
    cleaned_title: str
    list_name: str
    inferred_type: ContentType
    source_status: str = ""
    mapped_status: Optional[WatchStatus] = None
    status_ambiguous: bool = False
    duplicate_media_id: Optional[str] = None
    duplicate_title: Optional[str] = None
    tmdb_match: Optional[TmdbSearchResult] = None
    suggested_action: ImportItemAction = ImportItemAction.IMPORT
    notes: str = ""


class ImportPreviewResponse(BaseModel):
    total_rows: int
    new_count: int
    duplicate_count: int
    ambiguous_status_count: int
    items: List[ImportPreviewItem]


class ImportConfirmItem(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    content_type: ContentType = ContentType.MOVIE
    list_name: str = ""
    mapped_status: Optional[WatchStatus] = None
    action: ImportItemAction = ImportItemAction.IMPORT
    duplicate_media_id: Optional[str] = None
    tmdb_id: Optional[str] = None
    notes: str = ""
    add_to_collection: bool = True
    add_to_watchlist: bool = True


class ImportConfirmRequest(BaseModel):
    items: List[ImportConfirmItem] = Field(..., min_length=1)


class ImportConfirmResponse(BaseModel):
    imported: int
    skipped: int
    merged: int
    unmatched: int
    created_collections: List[str] = Field(default_factory=list)
    details: List[str] = Field(default_factory=list)
