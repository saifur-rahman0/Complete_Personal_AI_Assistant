"""Calendar Sync & .ics Subscription Feed routes (owned by automation-service)."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Header, HTTPException, Query, Response, status

from automation_service.domain.calendar_sync import calendar_sync_service
from automation_service.integrations.google_calendar import (
    GoogleCalendarApiError,
    GoogleCalendarNotConfiguredError,
)
from contracts.timeline.models import CalendarSource

router = APIRouter(prefix="/api/v1/calendar", tags=["calendar"])


def _uid(x_user_id: Optional[str]) -> str:
    return (x_user_id or "default").strip() or "default"


def _handle(fn):
    try:
        return fn()
    except GoogleCalendarNotConfiguredError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except GoogleCalendarApiError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("/ics/token")
def rotate_ics_token(x_user_id: Optional[str] = Header(default=None)):
    token = calendar_sync_service.rotate_ics_token(_uid(x_user_id))
    return {"token": token, "feed_path": f"/api/v1/calendar/feed.ics?token={token}"}


@router.get("/feed.ics")
def get_ics_feed(
    token: str = Query(..., min_length=12),
    sources: Optional[str] = Query(default=None),
    user_id: str = Query(default="default"),
):
    if not calendar_sync_service.verify_ics_token(token, user_id=user_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid or rotated .ics feed token.")
    parsed_sources: Optional[List[CalendarSource]] = None
    if sources and sources.strip():
        parsed_sources = []
        for s in sources.split(","):
            clean = s.strip()
            if clean:
                try:
                    parsed_sources.append(CalendarSource(clean))
                except ValueError:
                    pass
    ics = calendar_sync_service.build_ics(user_id=user_id, sources=parsed_sources)
    return Response(
        content=ics,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'inline; filename="ai-workforce.ics"', "Cache-Control": "no-store"},
    )


@router.get("/google/status")
def google_status(x_user_id: Optional[str] = Header(default=None)):
    return calendar_sync_service.get_status(_uid(x_user_id))


@router.post("/google/connect")
def google_connect(x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: calendar_sync_service.begin_connect(_uid(x_user_id)))


@router.get("/google/callback")
def google_callback(code: str = Query(...), state: str = Query(...)):
    res = _handle(lambda: calendar_sync_service.handle_callback(code, state))
    return {"ok": True, **res, "message": "Google Calendar connected. You can close this tab and press Sync Now."}


@router.post("/google/sync")
def google_sync(x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: calendar_sync_service.sync_now(_uid(x_user_id)))


@router.post("/google/disconnect")
def google_disconnect(x_user_id: Optional[str] = Header(default=None)):
    calendar_sync_service.disconnect(_uid(x_user_id))
    return {"ok": True}


@router.get("/free-busy")
def google_free_busy(
    start: datetime = Query(...),
    end: datetime = Query(...),
    x_user_id: Optional[str] = Header(default=None),
):
    slots = _handle(lambda: calendar_sync_service.free_busy(start, end, user_id=_uid(x_user_id)))
    return {"start": start.isoformat(), "end": end.isoformat(), "busy": slots}
