"""FastAPI routes for Job Applications, multi-phase Date Ranges, and the Unified Calendar."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Header, HTTPException, Query, status

from automation_service.domain.timeline import TimelineNotFoundError, timeline_service
from contracts.timeline.models import (
    AdvancePhaseRequest,
    CalendarSource,
    ItemPhaseCreate,
    ItemPhaseResponse,
    ItemPhaseUpdate,
    PhaseTemplate,
    PhaseTemplateCreate,
    PhaseTemplateUpdate,
    TimelineMetricsResponse,
    TrackedItemCreate,
    TrackedItemKind,
    TrackedItemResponse,
    TrackedItemStatus,
    TrackedItemUpdate,
    UnifiedCalendarResponse,
)

router = APIRouter(prefix="/api/v1/timeline", tags=["timeline"])


def _uid(x_user_id: Optional[str]) -> str:
    return (x_user_id or "default").strip() or "default"


def _handle(fn):
    try:
        return fn()
    except TimelineNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


# ------------------------------------------------------------------
# Phase Templates (customizable Kanban columns)
# ------------------------------------------------------------------


@router.get("/templates", response_model=List[PhaseTemplate])
def list_templates(
    kind: Optional[TrackedItemKind] = Query(default=None),
    x_user_id: Optional[str] = Header(default=None),
):
    return _handle(lambda: timeline_service.list_templates(kind=kind, user_id=_uid(x_user_id)))


@router.post("/templates", response_model=PhaseTemplate, status_code=status.HTTP_201_CREATED)
def create_template(req: PhaseTemplateCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: timeline_service.create_template(req, user_id=_uid(x_user_id)))


@router.patch("/templates/{template_id}", response_model=PhaseTemplate)
def update_template(template_id: str, req: PhaseTemplateUpdate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: timeline_service.update_template(template_id, req, user_id=_uid(x_user_id)))


@router.delete("/templates/{template_id}")
def delete_template(template_id: str, x_user_id: Optional[str] = Header(default=None)):
    _handle(lambda: timeline_service.delete_template(template_id, user_id=_uid(x_user_id)))
    return {"ok": True}


# ------------------------------------------------------------------
# Tracked Items (Job Applications, Exams, Projects, Trips)
# ------------------------------------------------------------------


@router.get("/items", response_model=List[TrackedItemResponse])
def list_items(
    kind: Optional[TrackedItemKind] = Query(default=None),
    overall_status: Optional[TrackedItemStatus] = Query(default=None, alias="status"),
    phase_type: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    x_user_id: Optional[str] = Header(default=None),
):
    return _handle(
        lambda: timeline_service.list_items(
            user_id=_uid(x_user_id),
            kind=kind,
            status=overall_status,
            phase_type=phase_type,
            q=q,
        )
    )


@router.post("/items", response_model=TrackedItemResponse, status_code=status.HTTP_201_CREATED)
def create_item(req: TrackedItemCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: timeline_service.create_item(req, user_id=_uid(x_user_id)))


@router.get("/items/{item_id}", response_model=TrackedItemResponse)
def get_item(item_id: str, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: timeline_service.get_item(item_id, user_id=_uid(x_user_id)))


@router.patch("/items/{item_id}", response_model=TrackedItemResponse)
def update_item(item_id: str, req: TrackedItemUpdate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: timeline_service.update_item(item_id, req, user_id=_uid(x_user_id)))


@router.delete("/items/{item_id}")
def delete_item(item_id: str, x_user_id: Optional[str] = Header(default=None)):
    _handle(lambda: timeline_service.delete_item(item_id, user_id=_uid(x_user_id)))
    return {"ok": True}


# ------------------------------------------------------------------
# Phases & Pipeline Advance
# ------------------------------------------------------------------


@router.post("/items/{item_id}/phases", response_model=ItemPhaseResponse, status_code=status.HTTP_201_CREATED)
def add_phase(item_id: str, req: ItemPhaseCreate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: timeline_service.add_phase(item_id, req, user_id=_uid(x_user_id)))


@router.post("/items/{item_id}/advance", response_model=TrackedItemResponse)
def advance_phase(item_id: str, req: AdvancePhaseRequest, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: timeline_service.advance_phase(item_id, req, user_id=_uid(x_user_id)))


@router.patch("/phases/{phase_id}", response_model=ItemPhaseResponse)
def update_phase(phase_id: str, req: ItemPhaseUpdate, x_user_id: Optional[str] = Header(default=None)):
    return _handle(lambda: timeline_service.update_phase(phase_id, req, user_id=_uid(x_user_id)))


@router.delete("/phases/{phase_id}")
def delete_phase(phase_id: str, x_user_id: Optional[str] = Header(default=None)):
    _handle(lambda: timeline_service.delete_phase(phase_id, user_id=_uid(x_user_id)))
    return {"ok": True}


# ------------------------------------------------------------------
# Funnel Metrics & Unified Calendar
# ------------------------------------------------------------------


@router.get("/metrics", response_model=TimelineMetricsResponse)
def get_metrics(
    kind: Optional[TrackedItemKind] = Query(default=TrackedItemKind.JOB_APPLICATION),
    x_user_id: Optional[str] = Header(default=None),
):
    return _handle(lambda: timeline_service.get_metrics(kind=kind, user_id=_uid(x_user_id)))


@router.get("/calendar", response_model=UnifiedCalendarResponse)
def get_unified_calendar(
    start: datetime = Query(..., description="Inclusive range start (ISO 8601)"),
    end: datetime = Query(..., description="Inclusive range end (ISO 8601)"),
    sources: Optional[str] = Query(default=None, description="Comma-separated CalendarSource values"),
    include_completed_movies: bool = Query(default=False),
    x_user_id: Optional[str] = Header(default=None),
):
    parsed_sources: Optional[List[CalendarSource]] = None
    if sources and sources.strip():
        parsed_sources = []
        for raw in sources.split(","):
            s = raw.strip()
            if not s:
                continue
            try:
                parsed_sources.append(CalendarSource(s))
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Unknown calendar source '{s}'.",
                )
    return _handle(
        lambda: timeline_service.get_unified_calendar(
            start,
            end,
            user_id=_uid(x_user_id),
            sources=parsed_sources,
            include_completed_movies=include_completed_movies,
        )
    )
