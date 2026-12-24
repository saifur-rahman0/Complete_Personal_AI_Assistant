"""Adding a memory without choosing its kind, and shrinking the archive only after a yes."""

from datetime import datetime, timedelta, timezone

import pytest

from contracts.memory.models import MemoryCategory as Kind
from contracts.memory.models import MemoryEntryCreate, MemoryTier
from automation_service.domain.memory_sorting import sort_memory
from .test_memory_apply import _add, store  # noqa: F401 - store is a fixture


@pytest.mark.parametrize(
    ("text", "kind", "tier"),
    [
        ("Amar favourite color teal", Kind.PREFERENCE, MemoryTier.LONG_TERM),
        ("Amar priyo khabar kacchi", Kind.PREFERENCE, MemoryTier.LONG_TERM),
        ("আমার বিরিয়ানি পছন্দ", Kind.PREFERENCE, MemoryTier.LONG_TERM),
        ("Always save invoices as PDF", Kind.PROCEDURAL, MemoryTier.LONG_TERM),
        ("এখন থেকে আমাকে বস বলে ডাকবে", Kind.PROCEDURAL, MemoryTier.LONG_TERM),
        ("Tomorrow I have an exam at 10", Kind.EPISODIC, MemoryTier.SHORT_TERM),
        ("My blood group is B positive", Kind.FACT, MemoryTier.LONG_TERM),
    ],
)
def test_the_kind_comes_from_the_words(text, kind, tier):
    assert sort_memory(text) == (kind, tier)


def test_a_chosen_kind_is_kept_and_a_missing_one_is_worked_out(store):  # noqa: F811
    assert store.store_memory(MemoryEntryCreate(content="I love rainy days")).category == Kind.PREFERENCE
    assert store.store_memory(MemoryEntryCreate(content="I love mountains", category=Kind.NOTE)).category == Kind.NOTE


def test_shrinking_the_archive_counts_first_and_keeps_what_matters(store):  # noqa: F811
    def archived(content, category, **metadata):
        return _add(store, content, tier=MemoryTier.ARCHIVAL, category=category, source="manual", metadata=metadata)

    note = archived("Waiting for the project name", Kind.CONTEXT)
    copy = archived("User likes tea a lot", Kind.PREFERENCE, replaced_by="other")
    fact = archived("User lived in Khulna", Kind.FACT)
    recent = archived("User went to the dentist", Kind.EPISODIC)
    old = archived("User visited the book fair", Kind.EPISODIC)
    store.repo.save(old.model_copy(update={"updated_at": datetime.now(timezone.utc) - timedelta(days=40)}))
    active = _add(store, "Debugging the invoice export", tier=MemoryTier.WORKING, category=Kind.CONTEXT)

    counted = store.clean_archive(confirmed=False)
    assert (counted.removable, counted.kept, counted.removed) == (3, 2, 0)
    assert store.clean_archive(confirmed=True).removed == 3
    left = {e.id for e in store.repo.list(include_archived=True)}
    assert left == {fact.id, recent.id, active.id} and note.id not in left and copy.id not in left


def test_the_archive_can_be_emptied_and_the_upkeep_leaves_fresh_entries(store):  # noqa: F811
    def archived(content, category, days):
        entry = _add(store, content, tier=MemoryTier.ARCHIVAL, category=category, source="manual")
        store.repo.save(entry.model_copy(update={"updated_at": datetime.now(timezone.utc) - timedelta(days=days)}))
        return entry.id

    fresh, stale = archived("Notes of today", Kind.CONTEXT, 0), archived("Notes of last week", Kind.CONTEXT, 7)
    fact = archived("User lived in Khulna", Kind.FACT, 90)
    active = _add(store, "User likes tea", tier=MemoryTier.LONG_TERM, category=Kind.PREFERENCE).id

    def left():
        return {e.id for e in store.repo.list(include_archived=True)}

    assert store.clean_archive(confirmed=True, older_than_days=3, by="The upkeep").removed == 1
    assert left() == {fresh, fact, active} and stale not in left()
    assert store.clean_archive(confirmed=False, everything=True).removable == 2
    assert store.clean_archive(confirmed=True, everything=True).removed == 2
    assert left() == {active}
