"""Clean provider abstraction for external calendar integrations (Google, CalDAV, Outlook)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Protocol


@dataclass(frozen=True)
class ExternalCalendarEvent:
    external_event_id: str
    calendar_id: str
    summary: str
    description: str = ""
    location: str = ""
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    all_day: bool = False
    status: str = "confirmed"
    etag: Optional[str] = None
    html_link: Optional[str] = None


@dataclass(frozen=True)
class SyncPullResult:
    events: List[ExternalCalendarEvent] = field(default_factory=list)
    next_sync_token: Optional[str] = None


@dataclass(frozen=True)
class FreeBusySlot:
    start_at: datetime
    end_at: datetime
    calendar_id: str = "primary"


class CalendarProvider(Protocol):
    """Port interface implemented by GoogleCalendarClient (and testable fakes)."""

    @property
    def is_configured(self) -> bool: ...

    def ensure_secondary_calendar(self, access_token: str, name: str) -> str: ...

    def upsert_event(
        self,
        access_token: str,
        calendar_id: str,
        event: ExternalCalendarEvent,
        *,
        existing_event_id: Optional[str] = None,
    ) -> ExternalCalendarEvent: ...

    def delete_event(self, access_token: str, calendar_id: str, external_event_id: str) -> None: ...

    def pull_changes(
        self,
        access_token: str,
        calendar_id: str,
        *,
        sync_token: Optional[str] = None,
    ) -> SyncPullResult: ...

    def free_busy(
        self,
        access_token: str,
        calendar_ids: List[str],
        start: datetime,
        end: datetime,
    ) -> List[FreeBusySlot]: ...
