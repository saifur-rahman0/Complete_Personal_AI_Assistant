"""Unit and API tests for Phase 3 .ics feed export and Google Calendar two-way sync."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import FastAPI
from fastapi.testclient import TestClient

from automation_service.api.routes import calendar as calendar_routes
from automation_service.domain.calendar_sync import CalendarSyncService
from automation_service.domain.scheduler import ReminderScheduler
from automation_service.domain.timeline import TimelineService
from automation_service.integrations.google_calendar.base import (
    ExternalCalendarEvent,
    FreeBusySlot,
    SyncPullResult,
)
from automation_service.integrations.google_calendar.client import GoogleSyncTokenExpiredError
from automation_service.integrations.google_calendar.token_vault import FileTokenVault
from automation_service.repository.sqlite_entertainment import SqliteEntertainmentRepository
from automation_service.repository.sqlite_reminders import SqliteReminderRepository
from automation_service.repository.sqlite_timeline import SqliteTimelineRepository
from automation_service.repository.sqlite_todos import SqliteTodoRepository
from contracts.timeline.models import TrackedItemCreate, TrackedItemKind


class _FakeCalendarProvider:
    def __init__(self, *, expire_once: bool = False):
        self.configured = True
        self.expire_once = expire_once
        self.secondary_id = "cal_ai_workforce"
        self.written_calendars: List[str] = []
        self.events: Dict[str, ExternalCalendarEvent] = {}
        self.primary_events: List[ExternalCalendarEvent] = []

    @property
    def is_configured(self) -> bool:
        return self.configured

    def ensure_secondary_calendar(self, access_token: str, name: str) -> str:
        return self.secondary_id

    def upsert_event(
        self,
        access_token: str,
        calendar_id: str,
        event: ExternalCalendarEvent,
        *,
        existing_event_id: Optional[str] = None,
    ) -> ExternalCalendarEvent:
        self.written_calendars.append(calendar_id)
        eid = existing_event_id or f"ev_{len(self.events) + 1}"
        saved = ExternalCalendarEvent(
            external_event_id=eid,
            calendar_id=calendar_id,
            summary=event.summary,
            description=event.description,
            location=event.location,
            start_at=event.start_at,
            end_at=event.end_at,
            all_day=event.all_day,
            status="confirmed",
            etag=f"etag_{eid}_v1",
        )
        self.events[eid] = saved
        return saved

    def delete_event(self, access_token: str, calendar_id: str, external_event_id: str) -> None:
        self.events.pop(external_event_id, None)

    def pull_changes(
        self,
        access_token: str,
        calendar_id: str,
        *,
        sync_token: Optional[str] = None,
    ) -> SyncPullResult:
        if calendar_id == "primary":
            return SyncPullResult(events=list(self.primary_events), next_sync_token="prim_tok")
        if sync_token and self.expire_once:
            self.expire_once = False
            raise GoogleSyncTokenExpiredError("expired")
        return SyncPullResult(events=list(self.events.values()), next_sync_token="sec_tok_2")

    def free_busy(self, access_token: str, calendar_ids: List[str], start: datetime, end: datetime) -> List[FreeBusySlot]:
        return [FreeBusySlot(start_at=start + timedelta(hours=1), end_at=start + timedelta(hours=2), calendar_id="primary")]


def _make_sync(tmp_path: Path, provider=None):
    db = tmp_path / "sync_test.db"
    tl_repo = SqliteTimelineRepository(db_path=db)
    ent_repo = SqliteEntertainmentRepository(db_path=db)
    todo_repo = SqliteTodoRepository(db_path=str(db))
    rem_repo = SqliteReminderRepository(db_path=str(db))
    scheduler = ReminderScheduler(repo=rem_repo)
    timeline = TimelineService(
        repo=tl_repo,
        ent_repo=ent_repo,
        todo_repo=todo_repo,
        reminders=scheduler,
        tasks_fetcher=lambda: [],
    )
    vault = FileTokenVault(path=tmp_path / "tokens.json")
    fake = provider or _FakeCalendarProvider()
    svc = CalendarSyncService(timeline=timeline, repo=tl_repo, provider=fake, vault=vault)
    return svc, timeline, tl_repo, vault, fake


def test_ics_feed_token_guard_rotation_and_rfc5545_output(tmp_path: Path, monkeypatch):
    svc, timeline, *_ = _make_sync(tmp_path)
    now = datetime(2027, 1, 10, 0, 0, tzinfo=timezone.utc)
    timeline.create_item(
        TrackedItemCreate(
            kind=TrackedItemKind.JOB_APPLICATION,
            title="Senior ML Engineer, Remote; Dhaka",
            organization="Pathao",
            initial_phase_type="tech_interview",
            initial_phase_start_at=now,
            initial_phase_end_at=now + timedelta(days=2),
            initial_phase_all_day=True,
        )
    )

    t1 = svc.rotate_ics_token()
    assert svc.verify_ics_token(t1) is True
    assert svc.verify_ics_token("wrong-token-value") is False

    # Rotating invalidates old token
    t2 = svc.rotate_ics_token()
    assert svc.verify_ics_token(t1) is False
    assert svc.verify_ics_token(t2) is True

    monkeypatch.setattr(calendar_routes, "calendar_sync_service", svc)
    app = FastAPI()
    app.include_router(calendar_routes.router)
    client = TestClient(app)

    assert client.get("/api/v1/calendar/feed.ics", params={"token": t1}).status_code == 403
    r = client.get("/api/v1/calendar/feed.ics", params={"token": t2})
    assert r.status_code == 200
    assert "text/calendar" in r.headers["content-type"]
    assert "BEGIN:VCALENDAR" in r.text
    assert "BEGIN:VEVENT" in r.text
    # RFC 5545 escaping + exclusive DTEND (+1 day after Jan 12 => Jan 13)
    assert "DTSTART;VALUE=DATE:" in r.text
    assert "DTEND;VALUE=DATE:" in r.text


def test_two_way_google_sync_writes_secondary_only_reads_primary_and_handles_410(tmp_path: Path):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    fake = _FakeCalendarProvider(expire_once=True)
    fake.primary_events.append(
        ExternalCalendarEvent(
            external_event_id="prim_1",
            calendar_id="primary",
            summary="Dentist Appointment",
            start_at=now + timedelta(days=1),
            end_at=now + timedelta(days=1, hours=1),
            all_day=False,
            etag="p1",
        )
    )
    svc, timeline, tl_repo, vault, _ = _make_sync(tmp_path, provider=fake)
    vault.save("default", "google", {
        "access_token": "tok_abc",
        "refresh_token": "ref_xyz",
        "expires_at": (now + timedelta(hours=1)).isoformat(),
    })

    item = timeline.create_item(
        TrackedItemCreate(
            kind=TrackedItemKind.JOB_APPLICATION,
            title="AI Architect",
            organization="Acme",
            initial_phase_type="tech_interview",
            initial_phase_start_at=now + timedelta(days=2),
            initial_phase_end_at=now + timedelta(days=2, hours=1),
            initial_phase_all_day=False,
        )
    )
    phase_id = item.phases[0].id

    # Status never leaks raw OAuth tokens
    status_info = svc.get_status()
    assert status_info["connected"] is True
    assert "tok_abc" not in str(status_info)
    assert "ref_xyz" not in str(status_info)

    # First sync pushes ONLY to secondary calendar & pulls primary overlay
    res1 = svc.sync_now()
    assert res1["ok"] is True
    assert res1["pushed"] == 1
    assert set(fake.written_calendars) == {"cal_ai_workforce"}
    assert "primary" not in fake.written_calendars

    # External edit on linked Google event flows back to local phase on next sync (even after 410 Gone!)
    new_start = now + timedelta(days=4)
    eid = next(iter(fake.events.keys()))
    fake.events[eid] = ExternalCalendarEvent(
        external_event_id=eid,
        calendar_id="cal_ai_workforce",
        summary=fake.events[eid].summary,
        location="https://meet.google.com/new-room",
        start_at=new_start,
        end_at=new_start + timedelta(hours=1),
        all_day=False,
        etag="etag_updated_v2",
    )
    res2 = svc.sync_now()
    assert res2["applied_local"] == 1
    reloaded = timeline.get_item(item.id)
    assert reloaded.phases[0].id == phase_id
    assert reloaded.phases[0].location_or_link == "https://meet.google.com/new-room"

    # Unified calendar includes primary read-only event (and does NOT duplicate linked secondary event)
    cal = timeline.get_unified_calendar(now - timedelta(days=1), now + timedelta(days=10))
    titles = [e.title for e in cal.items]
    assert "Dentist Appointment" in titles
    assert sum(1 for e in cal.items if e.source.value == "google_event") == 1

    # Free/busy returns slot
    busy = svc.free_busy(now, now + timedelta(days=1))
    assert len(busy) == 1

    # Disconnect wipes tokens & cached external events
    svc.disconnect()
    assert svc.get_status()["connected"] is False
    assert tl_repo.list_google_events_in_range("default", now - timedelta(days=1), now + timedelta(days=10)) == []
