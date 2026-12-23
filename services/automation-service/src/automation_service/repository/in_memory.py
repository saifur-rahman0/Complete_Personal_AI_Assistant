from collections import deque
from datetime import datetime, timezone
import logging
import os
from typing import Deque, Dict, List, Optional, Tuple
import uuid
from contracts.memory.models import (
    MemoryCategory,
    MemoryEntryResponse,
    MemoryEventResponse,
    MemoryStatsResponse,
    MemoryTier,
)
from contracts.reminders.models import ReminderResponse, ReminderStatus
from automation_service.config import settings
from automation_service.repository.memory_scoring import cosine_similarity, score_memory_entry
from automation_service.repository.sqlite_memory import SqliteMemoryRepository
from automation_service.repository.sqlite_reminders import SqliteReminderRepository

logger = logging.getLogger("automation_service.repository")


class InMemoryReminderRepository:
    def __init__(self) -> None:
        self._reminders: Dict[str, ReminderResponse] = {}

    def save(self, reminder: ReminderResponse) -> ReminderResponse:
        self._reminders[reminder.id] = reminder
        return reminder

    def get(self, reminder_id: str) -> Optional[ReminderResponse]:
        return self._reminders.get(reminder_id)

    def list(self, status: Optional[ReminderStatus] = None) -> List[ReminderResponse]:
        items = list(self._reminders.values())
        if status:
            items = [r for r in items if r.status == status]
        return sorted(items, key=lambda x: x.trigger_at)

    def get_due(self, now: Optional[datetime] = None) -> List[ReminderResponse]:
        current_time = now or datetime.now(timezone.utc)
        return [
            r
            for r in self._reminders.values()
            if r.status in (ReminderStatus.PENDING, ReminderStatus.DUE)
            and r.trigger_at <= current_time
        ]

    def delete(self, reminder_id: str) -> bool:
        if reminder_id in self._reminders:
            del self._reminders[reminder_id]
            return True
        return False


class InMemoryMemoryRepository:
    backend_name = "memory"

    def __init__(self) -> None:
        self._entries: Dict[str, MemoryEntryResponse] = {}
        self._vectors: Dict[str, List[float]] = {}
        self._events: Deque[MemoryEventResponse] = deque(maxlen=150)

    def save(
        self,
        entry: MemoryEntryResponse,
        vector: Optional[List[float]] = None,
    ) -> MemoryEntryResponse:
        self._entries[entry.id] = entry
        if vector:
            self._vectors[entry.id] = vector
        return entry

    def get(self, entry_id: str) -> Optional[MemoryEntryResponse]:
        return self._entries.get(entry_id)

    def delete(self, entry_id: str) -> bool:
        existed = entry_id in self._entries
        self._entries.pop(entry_id, None)
        self._vectors.pop(entry_id, None)
        return existed

    def list(
        self,
        category: Optional[MemoryCategory] = None,
        tier: Optional[MemoryTier] = None,
        include_archived: bool = True,
    ) -> List[MemoryEntryResponse]:
        entries = list(self._entries.values())
        if category:
            entries = [e for e in entries if e.category == category]
        if tier:
            entries = [e for e in entries if e.tier == tier]
        if not include_archived:
            entries = [e for e in entries if not e.archived]
        return sorted(entries, key=lambda x: (x.updated_at, x.created_at), reverse=True)

    def search(
        self,
        query: str,
        query_vector: Optional[List[float]] = None,
        category: Optional[MemoryCategory] = None,
        tier: Optional[MemoryTier] = None,
        include_archived: bool = True,
        limit: int = 5,
        min_similarity: float = 0.2,
    ) -> List[MemoryEntryResponse]:
        results: List[Tuple[float, MemoryEntryResponse]] = []
        now = datetime.now(timezone.utc)

        for entry_id, entry in self._entries.items():
            if category and entry.category != category:
                continue
            if tier and entry.tier != tier:
                continue
            if not include_archived and entry.archived:
                continue

            similarity = score_memory_entry(
                entry,
                self._vectors.get(entry_id),
                query,
                query_vector,
                now=now,
            )

            if similarity >= min_similarity:
                entry_copy = entry.model_copy()
                entry_copy.similarity = round(similarity, 3)
                results.append((similarity, entry_copy))

        results.sort(key=lambda x: x[0], reverse=True)
        return [entry for _, entry in results[:limit]]

    def get_vectors(self, entry_ids: List[str]) -> Dict[str, List[float]]:
        return {eid: self._vectors[eid] for eid in entry_ids if eid in self._vectors}

    def record_recall(self, entry_ids: List[str]) -> List[MemoryEntryResponse]:
        now = datetime.now(timezone.utc)
        updated: List[MemoryEntryResponse] = []
        for eid in entry_ids:
            entry = self._entries.get(eid)
            if entry:
                new_entry = entry.model_copy(
                    update={
                        "recall_count": entry.recall_count + 1,
                        "last_accessed_at": now,
                        "updated_at": now,
                    }
                )
                self._entries[eid] = new_entry
                updated.append(new_entry)
        return updated

    def log_event(self, event_type: str, detail: str, memory_id: Optional[str] = None) -> MemoryEventResponse:
        ev = MemoryEventResponse(
            id=f"mev_{uuid.uuid4().hex[:10]}",
            memory_id=memory_id,
            event_type=event_type,
            detail=detail,
            created_at=datetime.now(timezone.utc),
        )
        self._events.appendleft(ev)
        return ev

    def list_events(self, limit: int = 30) -> List[MemoryEventResponse]:
        return list(self._events)[:limit]

    def stats(self) -> MemoryStatsResponse:
        counts = {"working": 0, "short_term": 0, "long_term": 0, "archival": 0}
        auto_learned = 0
        total_recalls = 0
        for e in self._entries.values():
            if e.archived or e.tier == MemoryTier.ARCHIVAL:
                counts["archival"] += 1
            elif e.tier.value in counts:
                counts[e.tier.value] += 1
            if e.source in ("auto_learned", "voice_live", "consolidated"):
                auto_learned += 1
            total_recalls += e.recall_count
        return MemoryStatsResponse(
            backend=self.backend_name,
            total=len(self._entries),
            working=counts["working"],
            short_term=counts["short_term"],
            long_term=counts["long_term"],
            archival=counts["archival"],
            auto_learned=auto_learned,
            total_recalls=total_recalls,
        )

    @staticmethod
    def _cosine_similarity(v1: List[float], v2: List[float]) -> float:
        return cosine_similarity(v1, v2)


def _create_automation_repos():
    db_url = os.environ.get("DATABASE_URL")
    if db_url:
        try:
            from automation_service.repository.postgres import (
                PostgresMemoryRepository,
                PostgresReminderRepository,
            )
            return PostgresReminderRepository(db_url), PostgresMemoryRepository(db_url)
        except Exception as e:
            logger.warning(f"PostgreSQL automation repository init failed ({e}); falling back to SQLite.")
    try:
        return SqliteReminderRepository(settings.MEMORY_DB_PATH), SqliteMemoryRepository(settings.MEMORY_DB_PATH)
    except Exception as e:
        logger.warning(f"SQLite repository init failed ({e}); memories and reminders will be lost on restart.")
        return InMemoryReminderRepository(), InMemoryMemoryRepository()


reminder_repo, memory_repo = _create_automation_repos()
