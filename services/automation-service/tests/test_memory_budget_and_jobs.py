from datetime import datetime, timezone
from pathlib import Path
from fastapi.testclient import TestClient

from automation_service.domain.memory_budget import (
    build_core_memory_block,
    is_durable_fact,
    summarize_session_turns,
)
from automation_service.domain.memory_store import ContextualMemoryStore
from automation_service.main import app
from automation_service.repository.sqlite_jobs import (
    CheckpointedJobRunner,
    CronJobCreate,
    SqliteJobsRepository,
    matches_cron,
    validate_cron_expression,
)
from automation_service.repository.sqlite_memory import SqliteMemoryRepository
from contracts.memory.models import MemoryCategory, MemoryEntryCreate, MemoryTier


def test_strict_fact_gate_blocks_noise_and_allows_durable():
    assert is_durable_fact("hello", category=MemoryCategory.FACT, source="auto_learned")[0] is False
    assert is_durable_fact("What time is it right now?", category=MemoryCategory.FACT, source="auto_learned")[0] is False
    assert is_durable_fact("Action failed: Access denied", category=MemoryCategory.FACT, source="auto_learned")[0] is False
    assert is_durable_fact("User prefers concise Banglish replies during coding.", category=MemoryCategory.PREFERENCE, source="auto_learned")[0] is True
    # Explicit manual entries always pass
    assert is_durable_fact("Remember 42", category=MemoryCategory.NOTE, source="manual")[0] is True


def test_fact_gate_blocks_scolding_and_trivial_capability_statements():
    scolding_cases = [
        "Standing instruction from the user: তুমি ভেরিফাই করো না কেন? তোমাকে এটা কতবার বলতে হবে? তুমি সবসময় ভেরিফাই করবা।",
        "Standing instruction from the user: Why don't you verify before answering? Just verify.",
        "Standing instruction from the user: Why didn't you check the file first.",
        "How many times do I have to tell you to stop guessing dates.",
        "Standing instruction from the user: why are you doing that?",
    ]
    for text in scolding_cases:
        ok, reason = is_durable_fact(
            text,
            category=MemoryCategory.PREFERENCE,
            source="voice_live",
            tags=["standing_instruction"],
        )
        assert ok is False, f"Expected scolding rejection for: {text}"
        assert reason in {"scolding_or_complaint", "question_not_fact"}

    trivial_cases = [
        "The user wants Jarvis to perform web research tasks.",
        "The user wants the assistant to do research tasks.",
        "The user expects Jarvis to have visual perception capabilities to verify output.",
        "The user wants Jarvis to handle browser automation jobs.",
    ]
    for text in trivial_cases:
        ok, reason = is_durable_fact(text, category=MemoryCategory.PREFERENCE, source="auto_learned")
        assert ok is False, f"Expected trivial capability rejection for: {text}"
        assert reason == "trivial_capability_or_task"

    # Genuine durable instructions, routines, and explicit manual facts still pass
    durable_cases = [
        ("Standing instruction from the user: Always verify files before reporting completion.", "voice_live"),
        ("The user wants Jarvis to summarize daily tasks, new messages, and essential updates upon the first greeting of the day.", "auto_learned"),
        ("The user's date of birth is September 19, 2001.", "voice_live"),
        ("The user's secondary email address is saifur.rahman.khokon1@gmail.com.", "auto_learned"),
        ("The user maintains watchlists of South Indian, Bollywood, Hollywood, Bengali, foreign, anime, MCU, and Indian movies and series to watch later.", "auto_learned"),
        ("Always double-check before saving files.", "manual"),
    ]
    for text, src in durable_cases:
        assert is_durable_fact(text, category=MemoryCategory.PREFERENCE, source=src)[0] is True, (
            f"Expected durable pass for ({src}): {text}"
        )


def test_scolding_and_trivial_task_archived_not_in_stm(tmp_path: Path):
    repo = SqliteMemoryRepository(db_path=str(tmp_path / "mem_noise.db"))
    store = ContextualMemoryStore(repo=repo)
    scold = store.store_memory(
        MemoryEntryCreate(
            content="Standing instruction from the user: তুমি ভেরিফাই করো না কেন? তোমাকে এটা কতবার বলতে হবে?",
            category=MemoryCategory.PREFERENCE,
            tier=MemoryTier.LONG_TERM,
            source="voice_live",
            tags=["standing_instruction"],
        )
    )
    assert scold.tier == MemoryTier.ARCHIVAL
    assert scold.metadata.get("noise") == "scolding_or_complaint"

    trivial = store.store_memory(
        MemoryEntryCreate(
            content="The user wants Jarvis to perform web research tasks.",
            category=MemoryCategory.PREFERENCE,
            tier=MemoryTier.LONG_TERM,
            source="auto_learned",
        )
    )
    assert trivial.tier == MemoryTier.ARCHIVAL
    assert trivial.metadata.get("noise") == "trivial_capability_or_task"


def test_auto_learned_noise_demoted_from_ltm(tmp_path: Path):
    repo = SqliteMemoryRepository(db_path=str(tmp_path / "mem.db"))
    store = ContextualMemoryStore(repo=repo)
    saved = store.store_memory(
        MemoryEntryCreate(
            content="thanks",
            category=MemoryCategory.FACT,
            tier=MemoryTier.LONG_TERM,
            source="auto_learned",
        )
    )
    assert saved.tier == MemoryTier.SHORT_TERM
    events = repo.list_events(limit=10)
    assert any(e.event_type == "fact_gate_rejected_ltm" for e in events)


def test_core_memory_block_respects_max_chars(tmp_path: Path):
    repo = SqliteMemoryRepository(db_path=str(tmp_path / "mem_budget.db"))
    store = ContextualMemoryStore(repo=repo)
    for i in range(12):
        store.store_memory(
            MemoryEntryCreate(
                content=f"Important user preference number {i}: always keep project notes concise and structured.",
                category=MemoryCategory.PREFERENCE,
                tier=MemoryTier.LONG_TERM,
                importance=0.9,
                source="manual",
                tags=["core"],
            )
        )
    block = build_core_memory_block(repo.list(include_archived=False), max_chars=420)
    assert block.startswith("[Core Memory")
    assert len(block) <= 420


def test_session_close_summary_is_deterministic_and_persists(tmp_path: Path):
    turns = [
        {"role": "user", "text": "hello"},
        {"role": "user", "text": "Please fix the cold indexer priority for E drive"},
        {"role": "assistant", "text": "Updated cold_indexer.py and prioritized documents ahead of Photos."},
    ]
    summary = summarize_session_turns(turns, session_label="phase5")
    assert "cold indexer" in summary.lower()
    assert "updated" in summary.lower()

    repo = SqliteMemoryRepository(db_path=str(tmp_path / "mem_close.db"))
    store = ContextualMemoryStore(repo=repo)
    saved = store.close_session(turns=turns, session_label="phase5")
    assert saved is not None
    assert "session_summary" in saved.tags


def test_cron_matcher_and_validation():
    assert validate_cron_expression("*/5 * * * *") == "*/5 * * * *"
    dt = datetime(2026, 12, 19, 10, 15, tzinfo=timezone.utc)  # Saturday (cron dow=6)
    assert matches_cron("15 10 * * 6", dt) is True
    assert matches_cron("*/5 * * * *", dt) is True
    assert matches_cron("0 9 * * 1-5", dt) is False


def test_sqlite_jobs_idempotent_checkpoints_across_restarts(tmp_path: Path):
    db_file = str(tmp_path / "jobs.db")
    repo1 = SqliteJobsRepository(db_path=db_file)
    job = repo1.create_job(
        CronJobCreate(
            name="Nightly Consolidation",
            cron_expression="30 23 * * *",
            action_type="memory_consolidate",
        )
    )
    runner1 = CheckpointedJobRunner(repo1)
    dt = datetime(2026, 12, 19, 23, 30, tzinfo=timezone.utc)
    ran1 = runner1.tick(now=dt)
    assert len(ran1) == 1
    assert ran1[0].status == "completed"

    # Simulate service restart opening the same SQLite WAL DB
    repo2 = SqliteJobsRepository(db_path=db_file)
    runner2 = CheckpointedJobRunner(repo2)
    ran2 = runner2.tick(now=dt)
    assert ran2 == []  # Deduped by idempotency key job_id:window_ts


def test_memory_budget_and_jobs_http_routes():
    client = TestClient(app)
    r_core = client.get("/api/v1/memory/core-block?max_chars=500")
    assert r_core.status_code == 200
    assert r_core.json()["max_chars"] == 500
    assert len(r_core.json()["block"]) <= 500

    r_create = client.post(
        "/api/v1/jobs",
        json={
            "name": "Test Routine",
            "cron_expression": "0 8 * * *",
            "action_type": "proactive_note",
            "payload": {"message": "Morning check"},
            "enabled": False,
        },
    )
    assert r_create.status_code == 201
    job_id = r_create.json()["id"]
    try:
        r_list = client.get("/api/v1/jobs")
        assert r_list.status_code == 200
        assert any(j["id"] == job_id for j in r_list.json())
    finally:
        assert client.delete(f"/api/v1/jobs/{job_id}").status_code == 200
