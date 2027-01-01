"""Domain logic for multi-phase Job Applications, Date Ranges, Funnel Metrics, and the Unified Calendar."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Set

import httpx
from core_security.http_tls import shared_ssl_context

from automation_service.config import settings
from automation_service.domain.scheduler import ReminderScheduler, reminder_scheduler
from automation_service.repository.sqlite_entertainment import (
    SqliteEntertainmentRepository,
    sqlite_entertainment,
)
from automation_service.repository.sqlite_timeline import (
    SqliteTimelineRepository,
    _parse_dt,
    sqlite_timeline,
)
from automation_service.repository.sqlite_todos import SqliteTodoRepository
from contracts.reminders.models import ReminderCreateRequest, ReminderStatus
from contracts.timeline.models import (
    AdvancePhaseRequest,
    CalendarEventItem,
    CalendarSource,
    FunnelStepMetric,
    ItemPhaseCreate,
    ItemPhaseResponse,
    ItemPhaseUpdate,
    PhaseStatus,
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
from contracts.todos.models import TodoStatus

logger = logging.getLogger("automation_service.timeline")

_EXACT_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_SOURCE_COLORS: Dict[CalendarSource, str] = {
    CalendarSource.JOB_PHASE: "#2DD4BF",
    CalendarSource.MOVIE_RELEASE: "#A78BFA",
    CalendarSource.SEASON_RELEASE: "#C084FC",
    CalendarSource.ENTERTAINMENT_REMINDER: "#E879F9",
    CalendarSource.REMINDER: "#F2B84B",
    CalendarSource.TODO: "#62B8F5",
    CalendarSource.AGENT_TASK: "#52CC7E",
    CalendarSource.GOOGLE_EVENT: "#F4737C",
}


class TimelineNotFoundError(KeyError):
    """Raised when a tracked item, phase, or template does not exist."""


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _exact_date_to_utc(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    s = raw.strip()
    if _EXACT_DATE_RE.match(s):
        try:
            return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    # ISO datetime also accepted for reminders
    if len(s) >= 10 and _EXACT_DATE_RE.match(s[:10]) and ("T" in s or " " in s):
        return _parse_dt(s)
    return None


def _overlaps(ev_start: datetime, ev_end: Optional[datetime], win_start: datetime, win_end: datetime) -> bool:
    eff_end = ev_end or ev_start
    return ev_start <= win_end and eff_end >= win_start


def _default_tasks_fetcher() -> List[Dict[str, Any]]:
    with httpx.Client(verify=shared_ssl_context(), base_url=settings.TASK_SERVICE_URL, timeout=2.5, trust_env=False) as c:
        r = c.get("/api/v1/tasks")
        if r.status_code != 200:
            return []
        return list(r.json().get("items") or [])


class TimelineService:
    def __init__(
        self,
        repo: Optional[SqliteTimelineRepository] = None,
        *,
        ent_repo: Optional[SqliteEntertainmentRepository] = None,
        todo_repo: Optional[SqliteTodoRepository] = None,
        reminders: Optional[ReminderScheduler] = None,
        tasks_fetcher: Optional[Callable[[], List[Dict[str, Any]]]] = None,
    ) -> None:
        self.repo = repo or sqlite_timeline
        self.ent_repo = ent_repo or sqlite_entertainment
        self.todo_repo = todo_repo or SqliteTodoRepository()
        self.reminders = reminders or reminder_scheduler
        self._tasks_fetcher = tasks_fetcher or _default_tasks_fetcher

    # ------------------------------------------------------------------
    # Phase Templates
    # ------------------------------------------------------------------

    def list_templates(self, kind: Optional[TrackedItemKind] = None, *, user_id: str = "default") -> List[PhaseTemplate]:
        return self.repo.list_templates(user_id=user_id, kind=kind)

    def create_template(self, req: PhaseTemplateCreate, *, user_id: str = "default") -> PhaseTemplate:
        return self.repo.create_template(
            user_id=user_id,
            kind=req.kind,
            label=req.label,
            color_hex=req.color_hex,
            sort_order=req.sort_order,
            is_terminal=req.is_terminal,
            slug=req.slug,
        )

    def update_template(self, template_id: str, req: PhaseTemplateUpdate, *, user_id: str = "default") -> PhaseTemplate:
        updated = self.repo.update_template(template_id, user_id, req.model_dump(exclude_unset=True))
        if not updated:
            raise TimelineNotFoundError(f"Phase template '{template_id}' not found.")
        return updated

    def delete_template(self, template_id: str, *, user_id: str = "default") -> bool:
        if not self.repo.delete_template(template_id, user_id):
            raise TimelineNotFoundError(f"Custom phase template '{template_id}' not found (default templates cannot be deleted).")
        return True

    # ------------------------------------------------------------------
    # Tracked Items & Phases
    # ------------------------------------------------------------------

    def create_item(self, req: TrackedItemCreate, *, user_id: str = "default") -> TrackedItemResponse:
        item = self.repo.create_item(user_id, req.model_dump())
        if req.initial_phase_type:
            start_dt = _as_utc(req.initial_phase_start_at) if req.initial_phase_start_at else datetime.now(timezone.utc)
            end_dt = _as_utc(req.initial_phase_end_at) if req.initial_phase_end_at else None
            self.repo.create_phase(
                item.id,
                user_id,
                {
                    "phase_type": req.initial_phase_type,
                    "title": "",
                    "start_at": start_dt,
                    "end_at": end_dt,
                    "all_day": req.initial_phase_all_day,
                    "status": PhaseStatus.ACTIVE,
                },
            )
            item = self.repo.get_item(item.id, user_id) or item
        return item

    def get_item(self, item_id: str, *, user_id: str = "default") -> TrackedItemResponse:
        found = self.repo.get_item(item_id, user_id)
        if not found:
            raise TimelineNotFoundError(f"Tracked item '{item_id}' not found.")
        return found

    def list_items(
        self,
        *,
        user_id: str = "default",
        kind: Optional[TrackedItemKind] = None,
        status: Optional[TrackedItemStatus] = None,
        phase_type: Optional[str] = None,
        q: Optional[str] = None,
    ) -> List[TrackedItemResponse]:
        return self.repo.list_items(user_id=user_id, kind=kind, status=status, phase_type=phase_type, q=q)

    def update_item(self, item_id: str, req: TrackedItemUpdate, *, user_id: str = "default") -> TrackedItemResponse:
        updated = self.repo.update_item(item_id, user_id, req.model_dump(exclude_unset=True))
        if not updated:
            raise TimelineNotFoundError(f"Tracked item '{item_id}' not found.")
        return updated

    def delete_item(self, item_id: str, *, user_id: str = "default") -> bool:
        if not self.repo.delete_item(item_id, user_id):
            raise TimelineNotFoundError(f"Tracked item '{item_id}' not found.")
        return True

    def add_phase(self, item_id: str, req: ItemPhaseCreate, *, user_id: str = "default") -> ItemPhaseResponse:
        item = self.get_item(item_id, user_id=user_id)
        phase = self.repo.create_phase(item_id, user_id, req.model_dump())
        if not phase:
            raise TimelineNotFoundError(f"Tracked item '{item_id}' not found.")
        if req.create_prep_reminder_hours_before:
            self._schedule_prep_reminder(item, phase, req.create_prep_reminder_hours_before)
        return phase

    def update_phase(self, phase_id: str, req: ItemPhaseUpdate, *, user_id: str = "default") -> ItemPhaseResponse:
        updated = self.repo.update_phase(phase_id, user_id, req.model_dump(exclude_unset=True))
        if not updated:
            raise TimelineNotFoundError(f"Phase '{phase_id}' not found.")
        return updated

    def delete_phase(self, phase_id: str, *, user_id: str = "default") -> bool:
        if not self.repo.delete_phase(phase_id, user_id):
            raise TimelineNotFoundError(f"Phase '{phase_id}' not found.")
        return True

    def advance_phase(self, item_id: str, req: AdvancePhaseRequest, *, user_id: str = "default") -> TrackedItemResponse:
        """Closes any currently active phase and starts the next phase atomically."""
        item = self.get_item(item_id, user_id=user_id)
        now = datetime.now(timezone.utc)
        start_dt = _as_utc(req.start_at) if req.start_at else now
        end_dt = _as_utc(req.end_at) if req.end_at else None

        for p in item.phases:
            if p.status == PhaseStatus.ACTIVE:
                updates: Dict[str, Any] = {"status": PhaseStatus.DONE}
                if p.end_at is None:
                    updates["end_at"] = start_dt
                self.repo.update_phase(p.id, user_id, updates)

        new_phase = self.repo.create_phase(
            item_id,
            user_id,
            {
                "phase_type": req.to_phase_type,
                "title": req.title or "",
                "start_at": start_dt,
                "end_at": end_dt,
                "all_day": req.all_day,
                "status": PhaseStatus.DONE if req.to_phase_type in ("rejected", "withdrawn") else PhaseStatus.ACTIVE,
                "outcome_note": req.outcome_note,
                "location_or_link": req.location_or_link,
            },
        )
        if req.new_overall_status is not None:
            self.repo.update_item(item_id, user_id, {"overall_status": req.new_overall_status})
        elif req.to_phase_type == "offer":
            self.repo.update_item(item_id, user_id, {"overall_status": TrackedItemStatus.OFFER})
        elif req.to_phase_type == "rejected":
            self.repo.update_item(item_id, user_id, {"overall_status": TrackedItemStatus.REJECTED})
        elif req.to_phase_type in ("done", "completed", "result"):
            self.repo.update_item(item_id, user_id, {"overall_status": TrackedItemStatus.COMPLETED})

        if new_phase and req.create_prep_reminder_hours_before:
            self._schedule_prep_reminder(item, new_phase, req.create_prep_reminder_hours_before)

        return self.get_item(item_id, user_id=user_id)

    def _schedule_prep_reminder(self, item: TrackedItemResponse, phase: ItemPhaseResponse, hours_before: int) -> None:
        trigger = _as_utc(phase.start_at) - timedelta(hours=hours_before)
        if trigger <= datetime.now(timezone.utc):
            return
        try:
            label = phase.title or phase.phase_label or phase.phase_type
            org_suffix = f" ({item.organization})" if item.organization else ""
            self.reminders.create_reminder(
                ReminderCreateRequest(
                    title=f"Prep: {label} — {item.title}{org_suffix}"[:200],
                    description=phase.location_or_link or f"Upcoming phase for {item.title}",
                    trigger_at=trigger,
                    note_id=item.note_id,
                    metadata={"timeline_item_id": item.id, "phase_id": phase.id},
                )
            )
        except Exception as exc:
            logger.warning("Could not schedule prep reminder for phase %s: %s", phase.id, exc)

    # ------------------------------------------------------------------
    # Funnel & Metrics
    # ------------------------------------------------------------------

    def get_metrics(
        self,
        *,
        kind: Optional[TrackedItemKind] = TrackedItemKind.JOB_APPLICATION,
        user_id: str = "default",
    ) -> TimelineMetricsResponse:
        items = self.repo.list_items(user_id=user_id, kind=kind)
        templates = self.repo.list_templates(user_id=user_id, kind=kind) if kind else []
        now = datetime.now(timezone.utc)
        week_end = now + timedelta(days=7)

        total_active = sum(1 for i in items if i.overall_status in (TrackedItemStatus.ACTIVE, TrackedItemStatus.WAITING))
        waiting = sum(1 for i in items if i.overall_status == TrackedItemStatus.WAITING)
        offers = sum(1 for i in items if i.overall_status in (TrackedItemStatus.OFFER, TrackedItemStatus.ACCEPTED))

        interviews_week = 0
        deadlines_7d = 0
        overdue = 0
        upcoming: List[CalendarEventItem] = []

        for item in items:
            for p in item.phases:
                if p.status not in (PhaseStatus.ACTIVE, PhaseStatus.UPCOMING):
                    continue
                target = p.end_at or p.start_at
                if "interview" in p.phase_type.lower() and now <= p.start_at <= week_end:
                    interviews_week += 1
                if target < now:
                    overdue += 1
                elif target <= week_end:
                    deadlines_7d += 1
                if target >= now - timedelta(days=1) and target <= now + timedelta(days=30):
                    upcoming.append(
                        CalendarEventItem(
                            id=f"job_phase:{p.id}",
                            source=CalendarSource.JOB_PHASE,
                            source_id=p.id,
                            title=f"{item.organization + ' — ' if item.organization else ''}{item.title}",
                            subtitle=p.title or p.phase_label,
                            start_at=p.start_at,
                            end_at=p.end_at,
                            all_day=p.all_day,
                            color_hex=p.color_hex,
                            status=p.status.value,
                            is_range=bool(p.end_at and p.end_at.date() != p.start_at.date()),
                            is_overdue=target < now,
                            deep_link_tab="timeline",
                            deep_link_id=item.id,
                        )
                    )
        upcoming.sort(key=lambda e: e.end_at or e.start_at)

        # Conversion funnel across non-rejected templates
        funnel_steps: List[FunnelStepMetric] = []
        base_reached = 0
        for t in templates:
            if t.slug in ("rejected", "withdrawn"):
                continue
            reached = sum(1 for i in items if any(p.phase_type == t.slug for p in i.phases))
            current = sum(1 for i in items if i.current_phase_type == t.slug)
            if base_reached == 0 and reached > 0:
                base_reached = reached
            pct = round((reached / base_reached) * 100.0, 1) if base_reached > 0 else None
            funnel_steps.append(
                FunnelStepMetric(
                    slug=t.slug,
                    label=t.label,
                    color_hex=t.color_hex,
                    reached_count=reached,
                    current_count=current,
                    conversion_pct=pct,
                )
            )

        applied_cnt = sum(1 for i in items if any(p.phase_type == "applied" for p in i.phases))
        responded_cnt = sum(
            1 for i in items if any(p.phase_type in ("assessment", "tech_interview", "hr_interview", "offer") for p in i.phases)
        )
        response_rate = round((responded_cnt / applied_cnt) * 100.0, 1) if applied_cnt > 0 else None

        return TimelineMetricsResponse(
            kind=kind,
            total_items=len(items),
            total_active=total_active,
            waiting_response=waiting,
            offers=offers,
            interviews_this_week=interviews_week,
            deadlines_next_7d=deadlines_7d,
            overdue_count=overdue,
            response_rate_pct=response_rate,
            funnel_steps=funnel_steps,
            upcoming_deadlines=upcoming[:20],
        )

    # ------------------------------------------------------------------
    # Unified Calendar Aggregator
    # ------------------------------------------------------------------

    def get_unified_calendar(
        self,
        start: datetime,
        end: datetime,
        *,
        user_id: str = "default",
        sources: Optional[Sequence[CalendarSource]] = None,
        include_completed_movies: bool = False,
    ) -> UnifiedCalendarResponse:
        win_start = _as_utc(start)
        win_end = _as_utc(end)
        allowed: Set[CalendarSource] = set(sources) if sources else set(CalendarSource)
        now = datetime.now(timezone.utc)
        events: List[CalendarEventItem] = []
        warnings: List[str] = []

        # 1. Job / Date-Range Phases
        if CalendarSource.JOB_PHASE in allowed:
            for phase, row in self.repo.list_phases_in_range(user_id, win_start, win_end):
                org = (row["item_org"] or "").strip()
                title = f"{org} — {row['item_title']}" if org else row["item_title"]
                target = phase.end_at or phase.start_at
                events.append(
                    CalendarEventItem(
                        id=f"job_phase:{phase.id}",
                        source=CalendarSource.JOB_PHASE,
                        source_id=phase.id,
                        title=title,
                        subtitle=phase.title or phase.phase_label,
                        start_at=phase.start_at,
                        end_at=phase.end_at,
                        all_day=phase.all_day,
                        color_hex=phase.color_hex or _SOURCE_COLORS[CalendarSource.JOB_PHASE],
                        status=phase.status.value,
                        is_range=bool(phase.end_at and phase.end_at.date() != phase.start_at.date()),
                        is_overdue=phase.status in (PhaseStatus.ACTIVE, PhaseStatus.UPCOMING) and target < now,
                        deep_link_tab="timeline",
                        deep_link_id=phase.item_id,
                        metadata={"kind": row["item_kind"], "phase_type": phase.phase_type},
                    )
                )

        # 2. Movies & TV Season exact release dates + entertainment watch reminders
        if CalendarSource.MOVIE_RELEASE in allowed or CalendarSource.SEASON_RELEASE in allowed:
            try:
                rows = self.ent_repo.list_media_rows(user_id)
                wl_status_map = self.ent_repo.get_watchlist_status_map(user_id)
                for mrow in rows:
                    mid = mrow["id"]
                    status_str = wl_status_map.get(mid, "")
                    if CalendarSource.MOVIE_RELEASE in allowed:
                        if include_completed_movies or status_str != "completed":
                            dt = _exact_date_to_utc(mrow["release_date"])
                            if dt and _overlaps(dt, None, win_start, win_end):
                                events.append(
                                    CalendarEventItem(
                                        id=f"movie_release:{mid}",
                                        source=CalendarSource.MOVIE_RELEASE,
                                        source_id=mid,
                                        title=mrow["title"],
                                        subtitle=f"Release • {mrow['content_type'].replace('_', ' ').title()}",
                                        start_at=dt,
                                        all_day=True,
                                        color_hex=_SOURCE_COLORS[CalendarSource.MOVIE_RELEASE],
                                        status=status_str or "library",
                                        deep_link_tab="entertainment",
                                        deep_link_id=mid,
                                    )
                                )
                    if CalendarSource.SEASON_RELEASE in allowed and mrow["content_type"] in (
                        "tv_series", "web_series", "anime", "tv_show", "reality_show"
                    ):
                        for s in self.ent_repo.list_seasons_tree(mid):
                            sdt = _exact_date_to_utc(s.release_date)
                            if sdt and _overlaps(sdt, None, win_start, win_end):
                                events.append(
                                    CalendarEventItem(
                                        id=f"season_release:{s.id}",
                                        source=CalendarSource.SEASON_RELEASE,
                                        source_id=s.id,
                                        title=f"{mrow['title']} — {s.name}",
                                        subtitle="Season release",
                                        start_at=sdt,
                                        all_day=True,
                                        color_hex=_SOURCE_COLORS[CalendarSource.SEASON_RELEASE],
                                        status=s.status.value,
                                        deep_link_tab="entertainment",
                                        deep_link_id=mid,
                                    )
                                )
            except Exception as exc:
                warnings.append(f"Entertainment releases unavailable: {exc}")

        if CalendarSource.ENTERTAINMENT_REMINDER in allowed:
            try:
                for er in self.ent_repo.list_reminders(user_id, include_completed=False):
                    edt = _exact_date_to_utc(er.remind_at)
                    if edt and _overlaps(edt, None, win_start, win_end):
                        events.append(
                            CalendarEventItem(
                                id=f"entertainment_reminder:{er.id}",
                                source=CalendarSource.ENTERTAINMENT_REMINDER,
                                source_id=er.id,
                                title=er.title,
                                subtitle=er.media_title or "Watch reminder",
                                start_at=edt,
                                all_day=len((er.remind_at or "").strip()) <= 10,
                                color_hex=_SOURCE_COLORS[CalendarSource.ENTERTAINMENT_REMINDER],
                                status="pending",
                                is_overdue=edt < now,
                                deep_link_tab="entertainment",
                                deep_link_id=er.media_id or "",
                            )
                        )
            except Exception as exc:
                warnings.append(f"Entertainment reminders unavailable: {exc}")

        # 3. General Reminders
        if CalendarSource.REMINDER in allowed:
            for r in self.reminders.repo.list():
                if r.status in (ReminderStatus.DISMISSED, ReminderStatus.CANCELLED):
                    continue
                rdt = _as_utc(r.trigger_at)
                if _overlaps(rdt, None, win_start, win_end):
                    events.append(
                        CalendarEventItem(
                            id=f"reminder:{r.id}",
                            source=CalendarSource.REMINDER,
                            source_id=r.id,
                            title=r.title,
                            subtitle=r.description or "Reminder",
                            start_at=rdt,
                            all_day=False,
                            color_hex=_SOURCE_COLORS[CalendarSource.REMINDER],
                            status=r.status.value,
                            is_overdue=r.status in (ReminderStatus.PENDING, ReminderStatus.DUE) and rdt < now,
                            deep_link_tab="planner",
                            deep_link_id=r.id,
                        )
                    )

        # 4. User To-Dos (single due_at or multi-day start_at -> due_at range bar!)
        if CalendarSource.TODO in allowed:
            for t in self.todo_repo.list(status=TodoStatus.OPEN):
                if not t.due_at and not t.start_at:
                    continue
                t_start = _as_utc(t.start_at or t.due_at)  # type: ignore[arg-type]
                t_end = _as_utc(t.due_at) if t.due_at else None
                if t_end and t_end < t_start:
                    t_start, t_end = t_end, t_start
                if _overlaps(t_start, t_end, win_start, win_end):
                    is_range = bool(t.start_at and t.due_at and t_end and t_end.date() != t_start.date())
                    events.append(
                        CalendarEventItem(
                            id=f"todo:{t.id}",
                            source=CalendarSource.TODO,
                            source_id=t.id,
                            title=t.title,
                            subtitle=t.list_name,
                            start_at=t_start,
                            end_at=t_end if is_range else None,
                            all_day=t.all_day,
                            color_hex=_SOURCE_COLORS[CalendarSource.TODO],
                            status=t.status.value,
                            is_range=is_range,
                            is_overdue=bool(t_end and t_end < now),
                            deep_link_tab="planner",
                            deep_link_id=t.id,
                            metadata={"priority": t.priority.value},
                        )
                    )

        # 5. Agent Task Queue (strictly via HTTP API per AGENTS.md)
        if CalendarSource.AGENT_TASK in allowed:
            try:
                for task in self._tasks_fetcher():
                    st = str(task.get("status") or "").lower()
                    if st not in ("pending", "running", "awaiting_approval"):
                        continue
                    tdt = _parse_dt(task.get("updated_at") or task.get("created_at"))
                    if tdt and _overlaps(tdt, None, win_start, win_end):
                        events.append(
                            CalendarEventItem(
                                id=f"agent_task:{task.get('id')}",
                                source=CalendarSource.AGENT_TASK,
                                source_id=str(task.get("id") or ""),
                                title=str(task.get("title") or "Agent task"),
                                subtitle=f"{str(task.get('agent_role') or 'agent').replace('_', ' ').title()} • {st}",
                                start_at=tdt,
                                all_day=False,
                                color_hex=_SOURCE_COLORS[CalendarSource.AGENT_TASK],
                                status=st,
                                deep_link_tab="agents",
                                deep_link_id=str(task.get("id") or ""),
                                metadata={"priority": task.get("priority", "normal")},
                            )
                        )
            except Exception as exc:
                warnings.append(f"Agent task queue unavailable: {exc}")

        # 6. Cached Google Calendar events (deduplicated against calendar_links)
        if CalendarSource.GOOGLE_EVENT in allowed:
            for g in self.repo.list_google_events_in_range(user_id, win_start, win_end):
                g_start = _parse_dt(g["start_at"])
                g_end = _parse_dt(g.get("end_at"))
                if not g_start:
                    continue
                events.append(
                    CalendarEventItem(
                        id=f"google_event:{g['external_event_id']}",
                        source=CalendarSource.GOOGLE_EVENT,
                        source_id=g["external_event_id"],
                        title=g["summary"] or "(No title)",
                        subtitle=g["location"] or "Google Calendar",
                        start_at=g_start,
                        end_at=g_end,
                        all_day=bool(g["all_day"]),
                        color_hex=_SOURCE_COLORS[CalendarSource.GOOGLE_EVENT],
                        status=g["status"],
                        is_range=bool(g_end and g_end.date() != g_start.date()),
                        deep_link_tab="timeline",
                        deep_link_id=g["external_event_id"],
                        metadata={"html_link": g.get("html_link"), "calendar_id": g.get("calendar_id")},
                    )
                )

        events.sort(key=lambda e: (e.start_at, e.title.lower()))
        counts: Dict[str, int] = {}
        for ev in events:
            counts[ev.source.value] = counts.get(ev.source.value, 0) + 1

        return UnifiedCalendarResponse(
            start=win_start,
            end=win_end,
            items=events,
            counts_by_source=counts,
            warnings=warnings,
        )


timeline_service = TimelineService()
