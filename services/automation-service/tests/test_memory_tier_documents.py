from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from automation_service.domain import memory_store as memory_store_mod
from automation_service.domain.memory_store import ContextualMemoryStore
from automation_service.main import app
from automation_service.repository.sqlite_memory import SqliteMemoryRepository
from contracts.memory.models import MemoryCategory, MemoryEntryCreate, MemoryTier


def test_get_and_replace_tier_documents_isolated_and_deduplicated(tmp_path: Path):
    repo = SqliteMemoryRepository(db_path=str(tmp_path / "tier_docs.db"))
    store = ContextualMemoryStore(repo=repo)

    store.store_memory(
        MemoryEntryCreate(
            content="Old LTM noise entry",
            category=MemoryCategory.FACT,
            tier=MemoryTier.LONG_TERM,
            source="manual",
        )
    )
    store.store_memory(
        MemoryEntryCreate(
            content="Keep this working focus",
            category=MemoryCategory.CONTEXT,
            tier=MemoryTier.WORKING,
            source="manual",
        )
    )
    store.store_memory(
        MemoryEntryCreate(
            content="Keep this short term note",
            category=MemoryCategory.EPISODIC,
            tier=MemoryTier.SHORT_TERM,
            source="manual",
        )
    )

    docs_before = store.get_tier_documents()
    assert docs_before["documents"]["long_term"] == "Old LTM noise entry"
    assert docs_before["counts"]["working"] == 1
    assert docs_before["counts"]["short_term"] == 1

    # Replace ONLY long_term using bullet lines + duplicate line
    replaced = store.replace_tier_document(
        MemoryTier.LONG_TERM,
        "- Name: Saifur\n• Prefers Banglish\n* Name: Saifur\n\n  \n",
    )
    assert replaced["tier"] == "long_term"
    assert replaced["removed"] == 1
    assert replaced["saved"] == 2
    assert replaced["text"] == "Name: Saifur\nPrefers Banglish"

    docs_after = store.get_tier_documents()
    assert docs_after["counts"]["long_term"] == 2
    assert "Old LTM noise entry" not in docs_after["documents"]["long_term"]
    # Other tiers remain completely untouched
    assert docs_after["documents"]["working"] == "Keep this working focus"
    assert docs_after["documents"]["short_term"] == "Keep this short term note"

    events = repo.list_events(limit=10)
    assert any(e.event_type == "tier_document_saved" for e in events)


def test_tier_document_http_routes_use_isolated_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    repo = SqliteMemoryRepository(db_path=str(tmp_path / "tier_http.db"))
    test_store = ContextualMemoryStore(repo=repo)
    monkeypatch.setattr(memory_store_mod, "contextual_memory_store", test_store)
    from automation_service.api.routes import memory as memory_route_mod
    monkeypatch.setattr(memory_route_mod, "contextual_memory_store", test_store)

    client = TestClient(app)
    r_put = client.put(
        "/api/v1/memory/tier-document/long_term",
        json={"text": "- Email: rahmansaifur064@gmail.com\n- Role: ML Developer"},
    )
    assert r_put.status_code == 200
    body = r_put.json()
    assert body["saved"] == 2
    assert body["tier"] == "long_term"

    r_get = client.get("/api/v1/memory/tier-documents")
    assert r_get.status_code == 200
    docs = r_get.json()
    assert docs["counts"]["long_term"] == 2
    assert "rahmansaifur064@gmail.com" in docs["documents"]["long_term"]

    # Invalid tier rejected with 422
    r_bad = client.put("/api/v1/memory/tier-document/invalid_tier", json={"text": "x"})
    assert r_bad.status_code == 422
