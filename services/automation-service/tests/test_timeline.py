"""Unit and API tests for Phase 1 Timeline, Job Pipeline & Unified Calendar."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from automation_service.api.routes import timeline as timeline_routes
from automation_service.domain.scheduler import ReminderScheduler
from automation_service.domain.timeline import TimelineNotFoundError, TimelineService
from automation_service.domain.todos import TodoService
from automation_service.repository.sqlite_entertainment import SqliteEntertainmentRepository
from automation_service.repository.sqlite_reminders import SqliteReminderRepository
from automation_service.repository.sqlite_timeline import SqliteTimelineRepository
from automation_service.repository.sqlite_todos import SqliteTodoRepository
from contracts.entertainment.models import ContentType, MediaCreate, SeasonCreate
from contracts.reminders.models import ReminderCreateRequest
from contracts.timeline.models import (
    AdvancePhaseRequest,
    CalendarSource,
    ItemPhaseCreate,
    PhaseStatus,
    PhaseTemplateCreate,
    PhaseTemplateUpdate,
    TrackedItemCreate,
    TrackedItemKind,
    TrackedItemStatus,
)
from contracts.todos.models import TodoCreateRequest, TodoUpdateRequest


def _make_stack(tmp_path: Path, tasks_fetcher=None):
    db = tmp_path / "timeline_test.db"
    tl_repo = SqliteTimelineRepository(db_path=db)
    ent_repo = SqliteEntertainmentRepository(db_path=db)
    todo_repo = SqliteTodoRepository(db_path=str(db))
    rem_repo = SqliteReminderRepository(db_path=str(db))
    scheduler = ReminderScheduler(repo=rem_repo)
    todos = TodoService(repo=todo_repo, reminders=scheduler)
    svc = TimelineService(
        repo=tl_repo,
        ent_repo=ent_repo,
        todo_repo=todo_repo,
        reminders=scheduler,
        tasks_fetcher=tasks_fetcher or (lambda: []),
    )
    return svc, tl_repo, ent_repo, todos, scheduler


def test_phase_templates_seeded_and_custom_crud(tmp_path: Path):
    svc, *_ = _make_stack(tmp_path)
    jobs = svc.list_templates(kind=TrackedItemKind.JOB_APPLICATION)
    slugs = [t.slug for t in jobs]
    assert "wishlist" in slugs and "applied" in slugs and "tech_interview" in slugs and "offer" in slugs

    # Every TrackedItemKind has its own seeded default phases (including subscription & other)
    for kind in TrackedItemKind:
        tmpl = svc.list_templates(kind=kind)
        assert len(tmpl) >= 3, f"Expected default templates for {kind}"

    # Default template labels & colors are editable
    edited_default = svc.update_template(jobs[0].id, PhaseTemplateUpdate(label="Saved / Wishlist", color_hex="#38BDF8"))
    assert edited_default.label == "Saved / Wishlist"
    assert edited_default.color_hex == "#38BDF8"

    # Default template cannot be deleted
    with pytest.raises(TimelineNotFoundError):
        svc.delete_template(jobs[0].id)

    custom = svc.create_template(
        PhaseTemplateCreate(
            kind=TrackedItemKind.JOB_APPLICATION,
            label="Take-Home Project",
            color_hex="#F472B6",
            sort_order=2,
        )
    )
    assert custom.slug == "take_home_project"
    assert custom.is_default is False

    updated = svc.update_template(custom.id, PhaseTemplateUpdate(label="Live Coding", color_hex="#34D399"))
    assert updated.label == "Live Coding"
    assert updated.color_hex == "#34D399"
    assert svc.delete_template(custom.id) is True


def test_job_application_phases_advance_prep_reminder_and_metrics(tmp_path: Path):
    svc, _tl, _ent, _todos, scheduler = _make_stack(tmp_path)
    now = datetime.now(timezone.utc)

    app1 = svc.create_item(
        TrackedItemCreate(
            kind=TrackedItemKind.JOB_APPLICATION,
            title="ML Engineer",
            organization="Pathao",
            metadata={"salary": "120k BDT", "cv": "cv_v3.pdf"},
            initial_phase_type="applied",
            initial_phase_start_at=now - timedelta(days=5),
            initial_phase_all_day=True,
        )
    )
    assert app1.current_phase_type == "applied"
    assert app1.phase_count == 1

    # Validation: end_at before start_at rejected
    with pytest.raises(ValueError):
        ItemPhaseCreate(
            phase_type="assessment",
            start_at=now + timedelta(days=2),
            end_at=now + timedelta(days=1),
        )

    # Advance to tech_interview in 2 days with 24h prep reminder
    interview_at = now + timedelta(days=2)
    advanced = svc.advance_phase(
        app1.id,
        AdvancePhaseRequest(
            to_phase_type="tech_interview",
            title="System Design Round",
            start_at=interview_at,
            end_at=interview_at + timedelta(hours=1),
            location_or_link="https://meet.google.com/abc",
            create_prep_reminder_hours_before=24,
        ),
    )
    assert advanced.current_phase_type == "tech_interview"
    assert len(advanced.phases) == 2
    assert advanced.phases[0].status == PhaseStatus.DONE
    assert advanced.phases[0].end_at is not None
    assert advanced.phases[1].status == PhaseStatus.ACTIVE

    rems = scheduler.repo.list()
    assert len(rems) == 1
    assert "Prep:" in rems[0].title and "Pathao" in rems[0].title

    # Second application stays in applied -> response rate = 50%
    svc.create_item(
        TrackedItemCreate(
            kind=TrackedItemKind.JOB_APPLICATION,
            title="Backend Engineer",
            organization="ShopUp",
            initial_phase_type="applied",
            initial_phase_start_at=now - timedelta(days=1),
        )
    )
    metrics = svc.get_metrics(kind=TrackedItemKind.JOB_APPLICATION)
    assert metrics.total_items == 2
    assert metrics.total_active == 2
    assert metrics.interviews_this_week == 1
    assert metrics.response_rate_pct == pytest.approx(50.0)
    assert any(f.slug == "tech_interview" and f.reached_count == 1 for f in metrics.funnel_steps)

    # Terminal offer phase updates overall_status
    offered = svc.advance_phase(app1.id, AdvancePhaseRequest(to_phase_type="offer", start_at=now + timedelta(days=5)))
    assert offered.overall_status == TrackedItemStatus.OFFER


def test_unified_calendar_aggregates_all_sources_and_skips_fuzzy_movie_dates(tmp_path: Path):
    now = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    day_plus_2 = (now + timedelta(days=2)).strftime("%Y-%m-%d")

    def fake_tasks():
        return [
            {
                "id": "tsk_1",
                "title": "Sync TMDb metadata",
                "status": "pending",
                "priority": "high",
                "agent_role": "scheduler_agent",
                "created_at": (now + timedelta(days=1)).isoformat(),
            },
            {
                "id": "tsk_done",
                "title": "Old finished task",
                "status": "completed",
                "created_at": now.isoformat(),
            },
        ]

    svc, tl_repo, ent_repo, todos, scheduler = _make_stack(tmp_path, tasks_fetcher=fake_tasks)

    # 1. Job phase range
    svc.create_item(
        TrackedItemCreate(
            kind=TrackedItemKind.JOB_APPLICATION,
            title="AI Engineer",
            organization="Acme",
            initial_phase_type="assessment",
            initial_phase_start_at=now,
            initial_phase_end_at=now + timedelta(days=3),
            initial_phase_all_day=True,
        )
    )

    # 2. Movies: exact release date included, fuzzy year-only ignored, completed skipped by default
    from automation_service.domain.entertainment import EntertainmentService

    ent_svc = EntertainmentService(repo=ent_repo)
    ent_svc.create_media(
        MediaCreate(
            title="Dune Part Three",
            content_type=ContentType.MOVIE,
            release_date=day_plus_2,
            add_to_watchlist=True,
            watchlist_status="want_to_watch",
        )
    )
    ent_svc.create_media(
        MediaCreate(
            title="Completed Exact Movie",
            content_type=ContentType.MOVIE,
            release_date=day_plus_2,
            add_to_watchlist=True,
            watchlist_status="completed",
        )
    )
    ent_svc.create_media(
        MediaCreate(
            title="Fuzzy Year Movie",
            content_type=ContentType.MOVIE,
            release_date="2027",
        )
    )
    show = ent_svc.create_media(MediaCreate(title="Severance", content_type=ContentType.TV_SERIES))
    ent_svc.create_season(show.id, SeasonCreate(season_number=3, name="Season 3", release_date=day_plus_2))
    ent_repo.create_reminder(
        "default",
        media_id=None,
        title="Watch trailer",
        remind_at=day_plus_2,
        release_date=None,
        notes="",
    )

    # 3. General reminder
    scheduler.create_reminder(ReminderCreateRequest(title="Call recruiter", trigger_at=now + timedelta(days=1)))

    # 4. Multi-day spanning To-Do (tests start_at -> due_at!)
    todo = todos.create(
        TodoCreateRequest(
            title="Prepare portfolio deck",
            start_at=now,
            due_at=now + timedelta(days=4),
            all_day=True,
        )
    )
    assert todo.start_at is not None
    updated_todo = todos.update(todo.id, TodoUpdateRequest(title="Prepare ML portfolio deck"))
    assert updated_todo is not None and updated_todo.start_at is not None

    cal = svc.get_unified_calendar(now - timedelta(days=1), now + timedelta(days=7))
    by_src = cal.counts_by_source
    assert by_src.get("job_phase") == 1
    assert by_src.get("movie_release") == 1  # completed & fuzzy excluded
    assert by_src.get("season_release") == 1
    assert by_src.get("entertainment_reminder") == 1
    assert by_src.get("reminder") == 1
    assert by_src.get("todo") == 1
    assert by_src.get("agent_task") == 1  # completed task excluded

    todo_ev = next(e for e in cal.items if e.source == CalendarSource.TODO)
    assert todo_ev.is_range is True
    assert todo_ev.end_at is not None

    # Including completed movies surfaces Completed Exact Movie too
    cal_all = svc.get_unified_calendar(
        now - timedelta(days=1),
        now + timedelta(days=7),
        sources=[CalendarSource.MOVIE_RELEASE],
        include_completed_movies=True,
    )
    assert len(cal_all.items) == 2

    # Clean warning when task-service is down
    def boom():
        raise RuntimeError("connection refused")

    svc_offline, *_ = _make_stack(tmp_path / "offline", tasks_fetcher=boom)
    cal_off = svc_offline.get_unified_calendar(now - timedelta(days=1), now + timedelta(days=2))
    assert any("task queue unavailable" in w.lower() for w in cal_off.warnings)


def test_timeline_api_routes_end_to_end(tmp_path: Path, monkeypatch):
    svc, *_ = _make_stack(tmp_path)
    monkeypatch.setattr(timeline_routes, "timeline_service", svc)

    app = FastAPI()
    app.include_router(timeline_routes.router)
    client = TestClient(app)

    r_tmpl = client.get("/api/v1/timeline/templates", params={"kind": "job_application"})
    assert r_tmpl.status_code == 200
    assert len(r_tmpl.json()) >= 6

    now = datetime.now(timezone.utc)
    r_create = client.post(
        "/api/v1/timeline/items",
        json={
            "kind": "exam",
            "title": "IELTS Academic",
            "initial_phase_type": "preparation",
            "initial_phase_start_at": now.isoformat(),
            "initial_phase_end_at": (now + timedelta(days=14)).isoformat(),
        },
    )
    assert r_create.status_code == 201
    item_id = r_create.json()["id"]

    r_cal = client.get(
        "/api/v1/timeline/calendar",
        params={"start": (now - timedelta(days=1)).isoformat(), "end": (now + timedelta(days=20)).isoformat(), "sources": "job_phase"},
    )
    assert r_cal.status_code == 200
    assert r_cal.json()["counts_by_source"]["job_phase"] == 1

    r_bad = client.get(
        "/api/v1/timeline/calendar",
        params={"start": now.isoformat(), "end": (now + timedelta(days=1)).isoformat(), "sources": "invalid_src"},
    )
    assert r_bad.status_code == 422

    assert client.delete(f"/api/v1/timeline/items/{item_id}").status_code == 200
    assert client.get(f"/api/v1/timeline/items/{item_id}").status_code == 404
