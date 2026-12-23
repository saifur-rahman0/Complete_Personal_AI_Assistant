"""Batch changes, recall and upkeep of the memory. Vectors are the offline ones, so no network is needed."""

from datetime import datetime, timedelta, timezone

import pytest

from automation_service.config import settings
from automation_service.domain.memory_budget import is_durable_fact
from automation_service.domain.memory_store import ContextualMemoryStore
from automation_service.repository.memory_scoring import relevance
from automation_service.repository.sqlite_memory import SqliteMemoryRepository
from contracts.memory.models import (
    MemoryApplyRequest,
    MemoryCategory,
    MemoryConsolidateRequest,
    MemoryEntryCreate,
    MemoryOperation,
    MemoryRecallRequest,
    MemoryTier,
)


@pytest.fixture
def store(tmp_path, monkeypatch) -> ContextualMemoryStore:
    monkeypatch.setattr(settings, "EMBEDDING_PROVIDER", "local")
    return ContextualMemoryStore(repo=SqliteMemoryRepository(db_path=str(tmp_path / "memory.db")))


def _add(store, content, *, tier=MemoryTier.LONG_TERM, category=MemoryCategory.FACT, source="auto_learned", **fields):
    return store.store_memory(MemoryEntryCreate(content=content, tier=tier, category=category, source=source, **fields))


def _apply(store, *operations, **fields):
    return store.apply_operations(MemoryApplyRequest(operations=list(operations), **fields))


def _recall(store, query, **fields):
    return store.recall_context(MemoryRecallRequest(query=query, **fields))


def _age(store, entry, **delta) -> None:
    store.repo.save(store.repo.get(entry.id).model_copy(update={"updated_at": datetime.now(timezone.utc) - timedelta(**delta)}))


def test_merge_archives_the_old_entries_and_never_recalls_them(store):
    english = _add(store, "GitHub account of the user is saiful-rahman0", tags=["explicit_user_memory"])
    bangla = _add(store, "ব্যবহারকারীর গিটহাব ইউজারনেম saiful-rahman0")
    result = _apply(
        store,
        MemoryOperation(op="add", content="GitHub account of the user is saifur-rahman0", slot_key="github", replaces=[english.id, bangla.id]),
    )
    assert (result.added, result.archived) == (1, 2)
    assert store.repo.get(english.id).metadata["replaced_by"] == result.entries[0].id
    assert "explicit_user_memory" in result.entries[0].tags
    context = _recall(store, "What is my GitHub account?").formatted_context
    assert "saifur-rahman0" in context and "saiful-rahman0" not in context


def test_an_unchanged_entry_keeps_its_identity(store):
    entry = _add(store, "User lives in Dhaka")
    result = _apply(store, MemoryOperation(op="add", content="User lives in Dhaka", replaces=[entry.id]))
    assert result.entries[0].id == entry.id
    assert result.archived == 0
    assert store.repo.get(entry.id).updated_at == entry.updated_at
    assert len(store.repo.list(include_archived=True)) == 1


def test_forgetting_can_be_undone(store):
    entry = _add(store, "User has a cat named Mini")
    _apply(store, MemoryOperation(op="archive", id=entry.id, forget=True))
    assert "Mini" not in _recall(store, "What is the name of the cat named Mini?").formatted_context
    assert store.repo.get(entry.id) is not None
    _apply(store, MemoryOperation(op="restore", id=entry.id))
    assert "Mini" in _recall(store, "What is the name of the cat named Mini?").formatted_context
    assert _apply(store, MemoryOperation(op="archive", id="missing")).skipped


def test_recall_brings_the_profile_and_only_related_memories(store):
    _apply(store, MemoryOperation(op="add", content="The user's name is Saifur Rahman", importance=0.95, slot_key="user_name"))
    _add(store, "User keeps invoices in the folder Downloads/Taxes", importance=0.99)
    for i in range(30):
        _add(store, f"User visited the museum in city number {i} and enjoyed picture {i * 7}", importance=0.9)
    answer = _recall(store, "Where are my invoices in the Downloads folder?")
    assert "Downloads/Taxes" in answer.long_term[0].content
    assert "Saifur Rahman" in answer.formatted_context
    unrelated = _recall(store, "Tell me a joke about penguins")
    assert unrelated.long_term == []
    assert len(unrelated.formatted_context) <= 1000


def test_similarity_of_unrelated_texts_does_not_count():
    question, unrelated, related = [1.0, 0.0] * 128, [0.6, 0.8] * 128, [0.8, 0.6] * 128
    assert relevance("weather today", question, "User likes tea", unrelated) < 0.1
    assert relevance("weather today", question, "User likes rain", related) > 0.7


def test_upkeep_archives_by_age_and_promotes_only_what_was_said_again(store):
    said_twice = _add(store, "User prefers short answers in Banglish", tier=MemoryTier.SHORT_TERM, category=MemoryCategory.PREFERENCE)
    recalled = _add(store, "User prefers window seats on trains", tier=MemoryTier.SHORT_TERM, category=MemoryCategory.PREFERENCE)
    old = _add(store, "User has an exam on Friday morning", tier=MemoryTier.SHORT_TERM)
    focus = _add(store, "Debugging the invoice export", tier=MemoryTier.WORKING, category=MemoryCategory.CONTEXT)
    store.repo.save(store.repo.get(said_twice.id).model_copy(update={"metadata": {"mentions": 2}}))
    for _ in range(5):
        store.repo.record_recall([recalled.id])
    _age(store, old, days=8)
    _age(store, focus, hours=5)
    result = store.consolidate(MemoryConsolidateRequest())
    assert (result.promoted_to_long_term, result.archived_count, result.expired_working_count) == (1, 1, 1)
    assert store.repo.get(said_twice.id).tier == MemoryTier.LONG_TERM
    assert store.repo.get(recalled.id).tier == MemoryTier.SHORT_TERM
    assert store.repo.get(old.id).archived and store.repo.get(focus.id).archived


def test_the_focus_of_the_session_is_one_entry(store):
    for text in ("Writing tests", "Fixing the memory", "Building the app"):
        _apply(store, MemoryOperation(op="add", content=text, tier=MemoryTier.WORKING, slot_key="session_focus"))
    active = store.repo.list(tier=MemoryTier.WORKING, include_archived=False)
    assert [e.content for e in active] == ["Building the app"]


@pytest.mark.parametrize(
    "text", ["Jarvis cannot see the screen", "The system has a reminder tool", "User is currently testing the voice", "User expressed frustration"]
)
def test_noise_does_not_become_a_lasting_memory(store, text):
    assert is_durable_fact(text)[0] is False
    entry = _add(store, text)
    assert entry.archived
    assert text not in _recall(store, text).formatted_context


def test_stats_tell_when_the_last_tidy_up_was(store):
    _add(store, "User lives in Dhaka")
    before = store.stats()
    assert before.last_organized_at is None and before.stored_since_organized == 1
    _apply(store, MemoryOperation(op="add", content="User works at a bank"), organized=True)
    after = store.stats()
    assert after.last_organized_at is not None and after.stored_since_organized == 0


def test_saving_the_text_box_keeps_untouched_lines(store):
    kept = _add(store, "User lives in Dhaka")
    _add(store, "User works at a bank")
    result = store.replace_tier_document(MemoryTier.LONG_TERM, "User lives in Dhaka\nUser works at a school")
    assert (result["saved"], result["removed"]) == (2, 1)
    assert store.repo.get(kept.id).created_at == kept.created_at
