"""Two-way calendar synchronization engine (Outbox PMS -> Secondary, Inbox syncToken -> PMS).

Clean architecture:
- Depends on `CalendarProvider` protocol (GoogleCalendarClient or test fake) and `TokenVault`.
- Writes ONLY to the dedicated secondary calendar (default: "AI Workforce").
- Reads Primary calendar strictly read-only for overlay & free/busy checks.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import logging
import secrets
import threading
from typing import Any, Dict, List, Optional, Sequence

from automation_service.config import settings
from automation_service.domain.timeline import TimelineService, timeline_service
from automation_service.integrations.google_calendar.base import (
    CalendarProvider,
    ExternalCalendarEvent,
)
from automation_service.integrations.google_calendar.client import (
    GoogleCalendarApiError,
    GoogleCalendarClient,
    GoogleCalendarNotConfiguredError,
    GoogleSyncTokenExpiredError,
)
from automation_service.integrations.google_calendar.ics_export import build_ics_feed
from automation_service.integrations.google_calendar.token_vault import FileTokenVault, TokenVault
from automation_service.repository.sqlite_timeline import SqliteTimelineRepository, sqlite_timeline
from contracts.timeline.models import CalendarSource, PhaseStatus

logger = logging.getLogger("automation_service.calendar_sync")


def _sha256(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class CalendarSyncService:
    def __init__(
        self,
        *,
        timeline: Optional[TimelineService] = None,
        repo: Optional[SqliteTimelineRepository] = None,
        provider: Optional[CalendarProvider] = None,
        vault: Optional[TokenVault] = None,
    ) -> None:
        self.timeline = timeline or timeline_service
        self.repo = repo or sqlite_timeline
        self.provider = provider or GoogleCalendarClient()
        self.vault = vault or FileTokenVault()
        self._pending_states: Dict[str, str] = {}
        self._lock = threading.RLock()

    # ------------------------------------------------------------------
    # Zero-OAuth .ics Feed (SHA-256 token hash stored in DB)
    # ------------------------------------------------------------------

    def rotate_ics_token(self, user_id: str = "default") -> str:
        raw_token = secrets.token_urlsafe(24)
        self.repo.upsert_sync_state(user_id, "ics", {"ics_token_hash": _sha256(raw_token)})
        return raw_token

    def verify_ics_token(self, token: str, user_id: str = "default") -> bool:
        if not token or len(token) < 12:
            return False
        st = self.repo.get_sync_state(user_id, "ics")
        stored_hash = st.get("ics_token_hash")
        if not stored_hash:
            return False
        return secrets.compare_digest(stored_hash, _sha256(token))

    def build_ics(
        self,
        *,
        user_id: str = "default",
        sources: Optional[Sequence[CalendarSource]] = None,
    ) -> str:
        now = datetime.now(timezone.utc)
        cal = self.timeline.get_unified_calendar(
            now - timedelta(days=30),
            now + timedelta(days=180),
            user_id=user_id,
            sources=sources,
        )
        return build_ics_feed(cal.items, calendar_name=settings.GOOGLE_CALENDAR_NAME)

    # ------------------------------------------------------------------
    # Google OAuth Status / Connect / Callback / Disconnect
    # ------------------------------------------------------------------

    def get_status(self, user_id: str = "default") -> Dict[str, Any]:
        st = self.repo.get_sync_state(user_id, "google")
        ics_st = self.repo.get_sync_state(user_id, "ics")
        bundle = self.vault.get(user_id, "google")
        return {
            "configured": bool(self.provider.is_configured),
            "connected": bool(bundle and (bundle.get("refresh_token") or bundle.get("access_token"))),
            "calendar_id": st.get("calendar_id") or "",
            "calendar_name": settings.GOOGLE_CALENDAR_NAME,
            "last_sync_at": st.get("last_sync_at"),
            "last_error": st.get("last_error"),
            "ics_configured": bool(ics_st.get("ics_token_hash")),
        }

    def begin_connect(self, user_id: str = "default") -> Dict[str, str]:
        if not isinstance(self.provider, GoogleCalendarClient):
            raise GoogleCalendarNotConfiguredError("OAuth flow requires GoogleCalendarClient.")
        state = secrets.token_urlsafe(18)
        with self._lock:
            self._pending_states[state] = user_id
        return {"auth_url": self.provider.build_auth_url(state), "state": state}

    def handle_callback(self, code: str, state: str) -> Dict[str, Any]:
        with self._lock:
            user_id = self._pending_states.pop(state, None)
        if not user_id:
            raise ValueError("Invalid or expired OAuth state.")
        if not isinstance(self.provider, GoogleCalendarClient):
            raise GoogleCalendarNotConfiguredError("OAuth flow requires GoogleCalendarClient.")
        tokens = self.provider.exchange_code(code)
        self.vault.save(user_id, "google", tokens)
        cal_id = self.provider.ensure_secondary_calendar(str(tokens["access_token"]), settings.GOOGLE_CALENDAR_NAME)
        self.repo.upsert_sync_state(user_id, "google", {"calendar_id": cal_id, "sync_token": None, "last_error": None})
        return {"connected": True, "calendar_id": cal_id}

    def disconnect(self, user_id: str = "default") -> None:
        self.vault.delete(user_id, "google")
        self.repo.clear_google_events(user_id)
        self.repo.upsert_sync_state(
            user_id,
            "google",
            {"calendar_id": "", "sync_token": None, "last_sync_at": None, "last_error": None},
        )

    def _valid_access_token(self, user_id: str) -> str:
        bundle = self.vault.get(user_id, "google")
        if not bundle:
            raise GoogleCalendarApiError("Google Calendar is not connected.")
        expires_raw = bundle.get("expires_at")
        if expires_raw:
            try:
                exp = datetime.fromisoformat(str(expires_raw).replace("Z", "+00:00"))
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
                if exp > datetime.now(timezone.utc) and bundle.get("access_token"):
                    return str(bundle["access_token"])
            except ValueError:
                pass
        refresh = bundle.get("refresh_token")
        if refresh and isinstance(self.provider, GoogleCalendarClient):
            renewed = self.provider.refresh_access_token(str(refresh))
            self.vault.save(user_id, "google", renewed)
            return str(renewed["access_token"])
        if bundle.get("access_token"):
            return str(bundle["access_token"])
        raise GoogleCalendarApiError("No usable Google OAuth token available; reconnect Google Calendar.")

    # ------------------------------------------------------------------
    # Two-Way Sync (Outbox -> Secondary + Inbox syncToken)
    # ------------------------------------------------------------------

    def sync_now(self, user_id: str = "default") -> Dict[str, Any]:
        with self._lock:
            pushed = 0
            pulled = 0
            applied_local = 0
            try:
                token = self._valid_access_token(user_id)
                st = self.repo.get_sync_state(user_id, "google")
                cal_id = st.get("calendar_id") or self.provider.ensure_secondary_calendar(token, settings.GOOGLE_CALENDAR_NAME)
                self.repo.upsert_sync_state(user_id, "google", {"calendar_id": cal_id})

                # 1. Inbox FIRST: Pull Secondary (with syncToken) so external Google edits are never clobbered
                sync_token = st.get("sync_token")
                try:
                    sec_pull = self.provider.pull_changes(token, cal_id, sync_token=sync_token)
                except GoogleSyncTokenExpiredError:
                    logger.info("Google Calendar syncToken expired for %s; performing full resync.", user_id)
                    sec_pull = self.provider.pull_changes(token, cal_id, sync_token=None)

                for ev in sec_pull.events:
                    self.repo.upsert_google_event(
                        user_id,
                        cal_id,
                        ev.external_event_id,
                        summary=ev.summary,
                        description=ev.description,
                        location=ev.location,
                        start_at=ev.start_at,
                        end_at=ev.end_at,
                        all_day=ev.all_day,
                        status=ev.status,
                        etag=ev.etag,
                        html_link=ev.html_link,
                    )
                    pulled += 1
                    if self._apply_external_edit_if_linked(user_id, ev):
                        applied_local += 1

                # Primary calendar is strictly read-only overlay (never written to)
                try:
                    prim_pull = self.provider.pull_changes(token, "primary", sync_token=None)
                    for ev in prim_pull.events:
                        self.repo.upsert_google_event(
                            user_id,
                            "primary",
                            ev.external_event_id,
                            summary=ev.summary,
                            description=ev.description,
                            location=ev.location,
                            start_at=ev.start_at,
                            end_at=ev.end_at,
                            all_day=ev.all_day,
                            status=ev.status,
                            etag=ev.etag,
                            html_link=ev.html_link,
                        )
                        pulled += 1
                except Exception as exc:
                    logger.debug("Primary calendar overlay skipped: %s", exc)

                # 2. Outbox AFTER Inbox: push only new or locally modified phases to Secondary calendar
                pushed = self._push_outbox(user_id, token, cal_id)

                now_iso = datetime.now(timezone.utc).isoformat()
                self.repo.upsert_sync_state(
                    user_id,
                    "google",
                    {
                        "calendar_id": cal_id,
                        "sync_token": sec_pull.next_sync_token,
                        "last_sync_at": now_iso,
                        "last_error": None,
                    },
                )
                return {
                    "ok": True,
                    "calendar_id": cal_id,
                    "pushed": pushed,
                    "pulled": pulled,
                    "applied_local": applied_local,
                    "last_sync_at": now_iso,
                }
            except Exception as exc:
                self.repo.upsert_sync_state(user_id, "google", {"last_error": str(exc)[:300]})
                raise

    def _push_outbox(self, user_id: str, token: str, cal_id: str) -> int:
        pushed = 0
        for item in self.repo.list_items(user_id):
            for p in item.phases:
                if p.status not in (PhaseStatus.ACTIVE, PhaseStatus.UPCOMING):
                    continue
                link = self.repo.get_calendar_link(user_id, "google", "job_phase", p.id)
                if link and link.get("last_synced_at"):
                    try:
                        last_sync_dt = datetime.fromisoformat(str(link["last_synced_at"]).replace("Z", "+00:00"))
                        if last_sync_dt.tzinfo is None:
                            last_sync_dt = last_sync_dt.replace(tzinfo=timezone.utc)
                        if p.updated_at <= last_sync_dt:
                            continue  # Already in sync; avoid redundant writes & clobbering
                    except ValueError:
                        pass
                ext = ExternalCalendarEvent(
                    external_event_id=link["external_event_id"] if link else "",
                    calendar_id=cal_id,
                    summary=f"{item.organization + ' — ' if item.organization else ''}{item.title} ({p.phase_label})",
                    description=p.title or p.outcome_note,
                    location=p.location_or_link or item.location,
                    start_at=p.start_at,
                    end_at=p.end_at,
                    all_day=p.all_day,
                    status="confirmed",
                )
                saved = self.provider.upsert_event(
                    token,
                    cal_id,
                    ext,
                    existing_event_id=link["external_event_id"] if link else None,
                )
                self.repo.upsert_calendar_link(
                    user_id, "google", "job_phase", p.id, cal_id, saved.external_event_id, etag=saved.etag
                )
                if p.calendar_event_id != saved.external_event_id:
                    self.repo.update_phase(p.id, user_id, {"calendar_event_id": saved.external_event_id})
                pushed += 1
        return pushed

    def _apply_external_edit_if_linked(self, user_id: str, ev: ExternalCalendarEvent) -> bool:
        link = self.repo.get_calendar_link_by_external(user_id, "google", ev.external_event_id)
        if not link or link.get("local_type") != "job_phase":
            return False
        if ev.etag and link.get("etag") == ev.etag:
            return False
        phase_id = str(link["local_id"])
        if ev.status == "cancelled":
            self.repo.update_phase(phase_id, user_id, {"status": PhaseStatus.SKIPPED})
        elif ev.start_at is not None:
            self.repo.update_phase(
                phase_id,
                user_id,
                {
                    "start_at": ev.start_at,
                    "end_at": ev.end_at,
                    "all_day": ev.all_day,
                    "location_or_link": ev.location,
                },
            )
        self.repo.upsert_calendar_link(
            user_id, "google", "job_phase", phase_id, ev.calendar_id, ev.external_event_id, etag=ev.etag
        )
        return True

    def free_busy(self, start: datetime, end: datetime, *, user_id: str = "default") -> List[Dict[str, str]]:
        token = self._valid_access_token(user_id)
        st = self.repo.get_sync_state(user_id, "google")
        cals = ["primary"]
        if st.get("calendar_id") and st["calendar_id"] != "primary":
            cals.append(str(st["calendar_id"]))
        slots = self.provider.free_busy(token, cals, start, end)
        return [
            {"calendar_id": s.calendar_id, "start_at": s.start_at.isoformat(), "end_at": s.end_at.isoformat()}
            for s in slots
        ]


calendar_sync_service = CalendarSyncService()
