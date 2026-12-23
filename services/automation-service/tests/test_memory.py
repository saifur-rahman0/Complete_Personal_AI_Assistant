from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from fastapi.testclient import TestClient
import pytest
from contracts.memory.models import MemoryCategory, MemoryTier
from automation_service.domain.memory_store import contextual_memory_store
from automation_service.main import app
from automation_service.repository.sqlite_memory import SqliteMemoryRepository


@pytest.fixture(autouse=True)
def isolated_sqlite_memory(tmp_path):
    db_file = tmp_path / "test_memory.db"
    test_repo = SqliteMemoryRepository(str(db_file))
    old_repo = contextual_memory_store.repo
    contextual_memory_store.repo = test_repo
    # Disable slow network embedding calls during fast unit tests
    with patch("automation_service.config.settings.GEMINI_API_KEY", None):
        with patch("automation_service.config.settings.EMBEDDING_PROVIDER", "local"):
            yield db_file
    contextual_memory_store.repo = old_repo


@pytest.fixture
def client():
    return TestClient(app)


def test_store_persist_update_and_delete_memory(client, isolated_sqlite_memory):
    payload = {
        "content": "User prefers dark mode for all desktop applications",
        "category": "preference",
        "tier": "long_term",
        "importance": 0.9,
        "tags": ["ui", "theme"],
        "metadata": {"slot_key": "ui_theme"},
    }

    res = client.post("/api/v1/memory", json=payload)
    assert res.status_code == 201
    data = res.json()
    assert data["content"] == payload["content"]
    assert data["category"] == MemoryCategory.PREFERENCE
    assert data["tier"] == MemoryTier.LONG_TERM
    entry_id = data["id"]

    # Confirm persistence across a fresh SqliteMemoryRepository instance
    reopened = SqliteMemoryRepository(str(isolated_sqlite_memory))
    persisted = reopened.get(entry_id)
    assert persisted is not None
    assert persisted.content == payload["content"]

    # Patch / promote / archive
    patch_res = client.patch(f"/api/v1/memory/{entry_id}", json={"archived": True})
    assert patch_res.status_code == 200
    assert patch_res.json()["archived"] is True
    assert patch_res.json()["tier"] == "archival"

    # Delete
    del_res = client.delete(f"/api/v1/memory/{entry_id}")
    assert del_res.status_code == 200
    assert client.get(f"/api/v1/memory/{entry_id}").status_code == 404


def test_recall_counts_but_does_not_promote(client):
    client.post(
        "/api/v1/memory",
        json={
            "content": "Currently organizing project PDFs inside Downloads folder",
            "category": "context",
            "tier": "working",
            "importance": 0.7,
        },
    )
    stm_res = client.post(
        "/api/v1/memory",
        json={
            "content": "User asked about Lenovo ThinkPad battery health earlier",
            "category": "episodic",
            "tier": "short_term",
            "importance": 0.65,
        },
    )
    stm_id = stm_res.json()["id"]

    client.post(
        "/api/v1/memory",
        json={
            "content": "Primary work laptop is a Lenovo ThinkPad Windows 11",
            "category": "fact",
            "tier": "long_term",
            "importance": 0.88,
        },
    )

    before = client.get(f"/api/v1/memory/{stm_id}").json()
    # Being recalled often says nothing about how long something matters, so the tier stays.
    for _ in range(3):
        recall_res = client.post(
            "/api/v1/memory/recall",
            json={"query": "What ThinkPad laptop battery issue did we check?", "limit_per_tier": 4},
        )
        assert recall_res.status_code == 200
        body = recall_res.json()
        assert len(body["working"]) >= 1
        assert len(body["long_term"]) >= 1
        assert "[Working Memory" in body["formatted_context"]
        assert "[Long-Term Memory" in body["formatted_context"]

    promoted = client.get(f"/api/v1/memory/{stm_id}").json()
    assert promoted["tier"] == "short_term"
    assert promoted["recall_count"] >= 3
    assert promoted["updated_at"] == before["updated_at"]


def test_dedup_slot_supersession_and_consolidation(client):
    # Slot supersession archives old preference automatically
    first = client.post(
        "/api/v1/memory",
        json={
            "content": "Preferred voice response language is English only",
            "category": "preference",
            "metadata": {"slot_key": "voice_lang"},
        },
    ).json()
    second = client.post(
        "/api/v1/memory",
        json={
            "content": "Preferred voice response language is Bangla and English mixed",
            "category": "preference",
            "metadata": {"slot_key": "voice_lang"},
        },
    ).json()

    old_entry = client.get(f"/api/v1/memory/{first['id']}").json()
    assert old_entry["archived"] is True
    assert old_entry["tier"] == "archival"
    assert second["tier"] == "long_term"

    # Near-duplicate reinforces existing entry instead of creating duplicate
    dup = client.post(
        "/api/v1/memory",
        json={
            "content": "Preferred voice response language is Bangla and English mixed",
            "category": "preference",
        },
    ).json()
    assert dup["id"] == second["id"]
    assert dup["recall_count"] >= 1

    # Add stale working item and consolidate
    stale = client.post(
        "/api/v1/memory",
        json={
            "content": "Temporary scratch note from yesterday",
            "category": "context",
            "tier": "working",
            "importance": 0.4,
        },
    ).json()
    stale_obj = contextual_memory_store.repo.get(stale["id"])
    assert stale_obj is not None
    contextual_memory_store.repo.save(
        stale_obj.model_copy(update={"updated_at": datetime.now(timezone.utc) - timedelta(hours=24)})
    )

    cons_res = client.post(
        "/api/v1/memory/consolidate",
        json={"summary_notes": ["Session recap: configured voice preferences and Lenovo ThinkPad context."]},
    )
    assert cons_res.status_code == 200
    assert cons_res.json()["expired_working_count"] >= 1

    stats = client.get("/api/v1/memory/stats").json()
    assert stats["backend"] == "sqlite"
    assert stats["archival"] >= 2

    events = client.get("/api/v1/memory/events?limit=10").json()
    assert len(events) >= 2
