"""Backend-only Google Calendar API v3 client (mirrors integrations/tmdb/client.py)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import time
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlencode

import httpx
from core_security.http_tls import shared_ssl_context

from automation_service.config import settings
from automation_service.integrations.google_calendar.base import (
    ExternalCalendarEvent,
    FreeBusySlot,
    SyncPullResult,
)

logger = logging.getLogger("automation_service.google_calendar")

_GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GOOGLE_CAL_BASE = "https://www.googleapis.com/calendar/v3"
_SCOPES = "https://www.googleapis.com/auth/calendar"


class GoogleCalendarNotConfiguredError(RuntimeError):
    """Raised when GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are missing."""


class GoogleCalendarApiError(RuntimeError):
    """Raised when Google Calendar API returns an unrecoverable error."""


class GoogleSyncTokenExpiredError(GoogleCalendarApiError):
    """Raised on HTTP 410 Gone so caller performs a clean full resync."""


def _parse_gcal_dt(obj: Optional[Dict[str, Any]]) -> tuple[Optional[datetime], bool]:
    if not obj:
        return None, False
    if obj.get("date"):
        try:
            dt = datetime.strptime(str(obj["date"]), "%Y-%m-%d").replace(tzinfo=timezone.utc)
            return dt, True
        except ValueError:
            return None, True
    raw = obj.get("dateTime")
    if not raw:
        return None, False
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc), False
    except ValueError:
        return None, False


def _to_gcal_body(event: ExternalCalendarEvent) -> Dict[str, Any]:
    body: Dict[str, Any] = {
        "summary": event.summary,
        "description": event.description,
        "location": event.location,
        "status": event.status or "confirmed",
    }
    if event.start_at is not None:
        if event.all_day:
            s_day = event.start_at.astimezone(timezone.utc).date()
            e_day = event.end_at.astimezone(timezone.utc).date() if event.end_at else s_day
            body["start"] = {"date": s_day.strftime("%Y-%m-%d")}
            body["end"] = {"date": (e_day + timedelta(days=1)).strftime("%Y-%m-%d")}
        else:
            s_dt = event.start_at.astimezone(timezone.utc)
            e_dt = (event.end_at or (s_dt + timedelta(hours=1))).astimezone(timezone.utc)
            body["start"] = {"dateTime": s_dt.isoformat()}
            body["end"] = {"dateTime": e_dt.isoformat()}
    return body


def _from_gcal_item(raw: Dict[str, Any], calendar_id: str) -> ExternalCalendarEvent:
    start_dt, all_day = _parse_gcal_dt(raw.get("start"))
    end_dt, _ = _parse_gcal_dt(raw.get("end"))
    if all_day and end_dt and start_dt and end_dt > start_dt:
        # Google returns exclusive end date for all-day events; convert back to inclusive
        end_dt = end_dt - timedelta(days=1)
    return ExternalCalendarEvent(
        external_event_id=str(raw.get("id") or ""),
        calendar_id=calendar_id,
        summary=str(raw.get("summary") or ""),
        description=str(raw.get("description") or ""),
        location=str(raw.get("location") or ""),
        start_at=start_dt,
        end_at=end_dt,
        all_day=all_day,
        status=str(raw.get("status") or "confirmed"),
        etag=raw.get("etag"),
        html_link=raw.get("htmlLink"),
    )


class GoogleCalendarClient:
    def __init__(
        self,
        *,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        redirect_uri: Optional[str] = None,
        client_factory: Optional[Callable[[], httpx.Client]] = None,
    ) -> None:
        self._client_id = client_id if client_id is not None else settings.GOOGLE_CLIENT_ID
        self._client_secret = client_secret if client_secret is not None else settings.GOOGLE_CLIENT_SECRET
        self._redirect_uri = redirect_uri or settings.GOOGLE_REDIRECT_URI
        self._client_factory = client_factory or (
            lambda: httpx.Client(verify=shared_ssl_context(), timeout=10.0)
        )

    @property
    def is_configured(self) -> bool:
        return bool((self._client_id or "").strip() and (self._client_secret or "").strip())

    def _require_configured(self) -> None:
        if not self.is_configured:
            raise GoogleCalendarNotConfiguredError(
                "Google Calendar OAuth credentials are not configured. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env."
            )

    def build_auth_url(self, state: str) -> str:
        self._require_configured()
        params = {
            "client_id": (self._client_id or "").strip(),
            "redirect_uri": self._redirect_uri,
            "response_type": "code",
            "scope": _SCOPES,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
        return f"{_GOOGLE_AUTH_URL}?{urlencode(params)}"

    def exchange_code(self, code: str) -> Dict[str, Any]:
        self._require_configured()
        with self._client_factory() as client:
            r = client.post(
                _GOOGLE_TOKEN_URL,
                data={
                    "code": code,
                    "client_id": (self._client_id or "").strip(),
                    "client_secret": (self._client_secret or "").strip(),
                    "redirect_uri": self._redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
        if r.status_code >= 400:
            raise GoogleCalendarApiError(f"OAuth token exchange failed ({r.status_code}).")
        data = r.json()
        data["expires_at"] = (datetime.now(timezone.utc) + timedelta(seconds=int(data.get("expires_in", 3600)) - 60)).isoformat()
        return data

    def refresh_access_token(self, refresh_token: str) -> Dict[str, Any]:
        self._require_configured()
        with self._client_factory() as client:
            r = client.post(
                _GOOGLE_TOKEN_URL,
                data={
                    "refresh_token": refresh_token,
                    "client_id": (self._client_id or "").strip(),
                    "client_secret": (self._client_secret or "").strip(),
                    "grant_type": "refresh_token",
                },
            )
        if r.status_code >= 400:
            raise GoogleCalendarApiError(f"OAuth token refresh failed ({r.status_code}).")
        data = r.json()
        data["refresh_token"] = refresh_token
        data["expires_at"] = (datetime.now(timezone.utc) + timedelta(seconds=int(data.get("expires_in", 3600)) - 60)).isoformat()
        return data

    def _request(
        self,
        method: str,
        path: str,
        access_token: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        allow_404: bool = False,
    ) -> Optional[Dict[str, Any]]:
        headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
        url = f"{_GOOGLE_CAL_BASE}/{path.lstrip('/')}"
        last_err: Optional[Exception] = None
        for attempt in range(2):
            try:
                with self._client_factory() as client:
                    r = client.request(method, url, params=params, json=json_body, headers=headers)
                if r.status_code == 410:
                    raise GoogleSyncTokenExpiredError("Google Calendar syncToken expired (410 Gone).")
                if allow_404 and r.status_code == 404:
                    return None
                if r.status_code == 429 or r.status_code >= 500:
                    last_err = GoogleCalendarApiError(f"Google Calendar transient error ({r.status_code}).")
                    if attempt == 0:
                        time.sleep(0.4)
                        continue
                    raise last_err
                if r.status_code >= 400:
                    raise GoogleCalendarApiError(f"Google Calendar API error ({r.status_code}).")
                if r.status_code == 204 or not r.content:
                    return {}
                return r.json()
            except httpx.HTTPError as exc:
                last_err = exc
                if attempt == 0:
                    time.sleep(0.3)
                    continue
        raise GoogleCalendarApiError(f"Google Calendar request failed: {type(last_err).__name__}")

    def ensure_secondary_calendar(self, access_token: str, name: str) -> str:
        data = self._request("GET", "/users/me/calendarList", access_token) or {}
        for item in data.get("items", []):
            if str(item.get("summary") or "").strip().lower() == name.strip().lower():
                return str(item["id"])
        created = self._request(
            "POST",
            "/calendars",
            access_token,
            json_body={"summary": name, "description": "Managed by AI Workforce (Job pipeline, phases, to-dos & reminders)."},
        )
        if not created or not created.get("id"):
            raise GoogleCalendarApiError("Failed to create secondary Google Calendar.")
        return str(created["id"])

    def upsert_event(
        self,
        access_token: str,
        calendar_id: str,
        event: ExternalCalendarEvent,
        *,
        existing_event_id: Optional[str] = None,
    ) -> ExternalCalendarEvent:
        body = _to_gcal_body(event)
        if existing_event_id:
            data = self._request(
                "PATCH",
                f"/calendars/{calendar_id}/events/{existing_event_id}",
                access_token,
                json_body=body,
                allow_404=True,
            )
            if data is not None:
                return _from_gcal_item(data, calendar_id)
        created = self._request("POST", f"/calendars/{calendar_id}/events", access_token, json_body=body) or {}
        return _from_gcal_item(created, calendar_id)

    def delete_event(self, access_token: str, calendar_id: str, external_event_id: str) -> None:
        self._request(
            "DELETE",
            f"/calendars/{calendar_id}/events/{external_event_id}",
            access_token,
            allow_404=True,
        )

    def pull_changes(
        self,
        access_token: str,
        calendar_id: str,
        *,
        sync_token: Optional[str] = None,
    ) -> SyncPullResult:
        events: List[ExternalCalendarEvent] = []
        page_token: Optional[str] = None
        next_sync_token: Optional[str] = None
        while True:
            params: Dict[str, Any] = {"singleEvents": "true", "showDeleted": "true", "maxResults": 100}
            if sync_token:
                params["syncToken"] = sync_token
            else:
                params["timeMin"] = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
                params["timeMax"] = (datetime.now(timezone.utc) + timedelta(days=180)).isoformat()
            if page_token:
                params["pageToken"] = page_token
            data = self._request("GET", f"/calendars/{calendar_id}/events", access_token, params=params) or {}
            for raw in data.get("items", []):
                events.append(_from_gcal_item(raw, calendar_id))
            page_token = data.get("nextPageToken")
            if data.get("nextSyncToken"):
                next_sync_token = str(data["nextSyncToken"])
            if not page_token:
                break
        return SyncPullResult(events=events, next_sync_token=next_sync_token)

    def free_busy(
        self,
        access_token: str,
        calendar_ids: List[str],
        start: datetime,
        end: datetime,
    ) -> List[FreeBusySlot]:
        data = self._request(
            "POST",
            "/freeBusy",
            access_token,
            json_body={
                "timeMin": start.astimezone(timezone.utc).isoformat(),
                "timeMax": end.astimezone(timezone.utc).isoformat(),
                "items": [{"id": cid} for cid in calendar_ids],
            },
        ) or {}
        out: List[FreeBusySlot] = []
        for cid, info in (data.get("calendars") or {}).items():
            for slot in (info or {}).get("busy", []):
                s, _ = _parse_gcal_dt({"dateTime": slot.get("start")})
                e, _ = _parse_gcal_dt({"dateTime": slot.get("end")})
                if s and e:
                    out.append(FreeBusySlot(start_at=s, end_at=e, calendar_id=cid))
        out.sort(key=lambda x: x.start_at)
        return out
