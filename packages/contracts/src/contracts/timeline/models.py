"""Shared Pydantic contracts for Job Applications, multi-phase Date Ranges, and the Unified Calendar."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, model_validator


class TrackedItemKind(str, Enum):
    JOB_APPLICATION = "job_application"
    PROJECT = "project"
    EXAM = "exam"
    TRIP = "trip"
    SUBSCRIPTION = "subscription"
    OTHER = "other"


class TrackedItemStatus(str, Enum):
    ACTIVE = "active"
    WAITING = "waiting"
    OFFER = "offer"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class PhaseStatus(str, Enum):
    UPCOMING = "upcoming"
    ACTIVE = "active"
    DONE = "done"
    SKIPPED = "skipped"
    FAILED = "failed"


class CalendarSource(str, Enum):
    JOB_PHASE = "job_phase"
    MOVIE_RELEASE = "movie_release"
    SEASON_RELEASE = "season_release"
    ENTERTAINMENT_REMINDER = "entertainment_reminder"
    REMINDER = "reminder"
    TODO = "todo"
    AGENT_TASK = "agent_task"
    GOOGLE_EVENT = "google_event"


# ------------------------------------------------------------------
# Phase Templates (customizable Kanban columns & bar colors)
# ------------------------------------------------------------------


class PhaseTemplate(BaseModel):
    id: str
    kind: TrackedItemKind
    slug: str
    label: str
    color_hex: str = "#2DD4BF"
    sort_order: int = 0
    is_terminal: bool = False
    is_default: bool = False


class PhaseTemplateCreate(BaseModel):
    kind: TrackedItemKind = TrackedItemKind.JOB_APPLICATION
    label: str = Field(..., min_length=1, max_length=80)
    slug: Optional[str] = Field(default=None, max_length=60)
    color_hex: str = Field(default="#2DD4BF", max_length=16)
    sort_order: int = 0
    is_terminal: bool = False


class PhaseTemplateUpdate(BaseModel):
    label: Optional[str] = Field(default=None, min_length=1, max_length=80)
    color_hex: Optional[str] = Field(default=None, max_length=16)
    sort_order: Optional[int] = None
    is_terminal: Optional[bool] = None


# ------------------------------------------------------------------
# Tracked Item Phases (start_at -> end_at date ranges)
# ------------------------------------------------------------------


class ItemPhaseCreate(BaseModel):
    phase_type: str = Field(..., min_length=1, max_length=60)
    title: str = Field(default="", max_length=200)
    start_at: datetime
    end_at: Optional[datetime] = None
    all_day: bool = False
    status: PhaseStatus = PhaseStatus.ACTIVE
    sort_order: Optional[int] = None
    outcome_note: str = Field(default="", max_length=2000)
    location_or_link: str = Field(default="", max_length=500)
    create_prep_reminder_hours_before: Optional[int] = Field(default=None, ge=1, le=24 * 30)

    @model_validator(mode="after")
    def _validate_range(self) -> "ItemPhaseCreate":
        if self.end_at is not None and self.end_at < self.start_at:
            raise ValueError("end_at must be greater than or equal to start_at")
        return self


class ItemPhaseUpdate(BaseModel):
    phase_type: Optional[str] = Field(default=None, min_length=1, max_length=60)
    title: Optional[str] = Field(default=None, max_length=200)
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    all_day: Optional[bool] = None
    status: Optional[PhaseStatus] = None
    sort_order: Optional[int] = None
    outcome_note: Optional[str] = Field(default=None, max_length=2000)
    location_or_link: Optional[str] = Field(default=None, max_length=500)
    calendar_event_id: Optional[str] = Field(default=None, max_length=200)


class ItemPhaseResponse(BaseModel):
    id: str
    item_id: str
    phase_type: str
    phase_label: str = ""
    color_hex: str = "#2DD4BF"
    title: str = ""
    start_at: datetime
    end_at: Optional[datetime] = None
    all_day: bool = False
    status: PhaseStatus = PhaseStatus.ACTIVE
    sort_order: int = 0
    outcome_note: str = ""
    location_or_link: str = ""
    calendar_event_id: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ------------------------------------------------------------------
# Tracked Items (Job Applications, Exams, Projects, Trips, etc.)
# ------------------------------------------------------------------


class TrackedItemCreate(BaseModel):
    kind: TrackedItemKind = TrackedItemKind.JOB_APPLICATION
    title: str = Field(..., min_length=1, max_length=200)
    organization: str = Field(default="", max_length=160)
    url: str = Field(default="", max_length=500)
    location: str = Field(default="", max_length=200)
    overall_status: TrackedItemStatus = TrackedItemStatus.ACTIVE
    priority: str = Field(default="normal", max_length=20)
    start_date: Optional[str] = Field(default=None, max_length=32)
    end_date: Optional[str] = Field(default=None, max_length=32)
    note_id: Optional[str] = Field(default=None, max_length=64)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    initial_phase_type: Optional[str] = Field(default=None, max_length=60)
    initial_phase_start_at: Optional[datetime] = None
    initial_phase_end_at: Optional[datetime] = None
    initial_phase_all_day: bool = True


class TrackedItemUpdate(BaseModel):
    kind: Optional[TrackedItemKind] = None
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    organization: Optional[str] = Field(default=None, max_length=160)
    url: Optional[str] = Field(default=None, max_length=500)
    location: Optional[str] = Field(default=None, max_length=200)
    overall_status: Optional[TrackedItemStatus] = None
    priority: Optional[str] = Field(default=None, max_length=20)
    start_date: Optional[str] = Field(default=None, max_length=32)
    end_date: Optional[str] = Field(default=None, max_length=32)
    note_id: Optional[str] = Field(default=None, max_length=64)
    metadata: Optional[Dict[str, Any]] = None


class TrackedItemResponse(BaseModel):
    id: str
    kind: TrackedItemKind
    title: str
    organization: str = ""
    url: str = ""
    location: str = ""
    overall_status: TrackedItemStatus = TrackedItemStatus.ACTIVE
    priority: str = "normal"
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    note_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    current_phase_type: Optional[str] = None
    current_phase_label: Optional[str] = None
    current_phase_color: str = "#2DD4BF"
    next_deadline: Optional[datetime] = None
    days_remaining: Optional[int] = None
    phase_count: int = 0
    phases: List[ItemPhaseResponse] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TrackedItemDetail(TrackedItemResponse):
    pass


class AdvancePhaseRequest(BaseModel):
    to_phase_type: str = Field(..., min_length=1, max_length=60)
    title: Optional[str] = Field(default=None, max_length=200)
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    all_day: bool = False
    outcome_note: str = Field(default="", max_length=2000)
    location_or_link: str = Field(default="", max_length=500)
    new_overall_status: Optional[TrackedItemStatus] = None
    create_prep_reminder_hours_before: Optional[int] = Field(default=None, ge=1, le=24 * 30)


# ------------------------------------------------------------------
# Unified Calendar & Metrics
# ------------------------------------------------------------------


class CalendarEventItem(BaseModel):
    id: str
    source: CalendarSource
    source_id: str
    title: str
    subtitle: str = ""
    start_at: datetime
    end_at: Optional[datetime] = None
    all_day: bool = False
    color_hex: str = "#2DD4BF"
    status: str = ""
    is_range: bool = False
    is_overdue: bool = False
    deep_link_tab: str = ""
    deep_link_id: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)


class UnifiedCalendarResponse(BaseModel):
    start: datetime
    end: datetime
    items: List[CalendarEventItem] = Field(default_factory=list)
    counts_by_source: Dict[str, int] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)


class FunnelStepMetric(BaseModel):
    slug: str
    label: str
    color_hex: str
    reached_count: int
    current_count: int
    conversion_pct: Optional[float] = None


class TimelineMetricsResponse(BaseModel):
    kind: Optional[TrackedItemKind] = None
    total_items: int = 0
    total_active: int = 0
    waiting_response: int = 0
    offers: int = 0
    interviews_this_week: int = 0
    deadlines_next_7d: int = 0
    overdue_count: int = 0
    response_rate_pct: Optional[float] = None
    funnel_steps: List[FunnelStepMetric] = Field(default_factory=list)
    upcoming_deadlines: List[CalendarEventItem] = Field(default_factory=list)
