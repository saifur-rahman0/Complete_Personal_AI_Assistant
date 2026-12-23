from datetime import datetime, timezone
import json
import logging
from typing import Dict, List, Optional
import uuid
from contracts.memory.models import (
    MemoryCategory,
    MemoryEntryResponse,
    MemoryEventResponse,
    MemoryStatsResponse,
    MemoryTier,
)
from contracts.reminders.models import ReminderResponse, ReminderStatus, ReminderTargetDevice
from automation_service.repository.memory_scoring import score_memory_entry

logger = logging.getLogger("automation_service.postgres")


class PostgresReminderRepository:
    """PostgreSQL-backed reminder repository."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self._init_table()

    def _connect(self):
        import psycopg
        return psycopg.connect(self.database_url, autocommit=True)

    def _init_table(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS reminders (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT,
                    trigger_at TIMESTAMPTZ NOT NULL,
                    cron_expression TEXT,
                    target_device TEXT NOT NULL DEFAULT 'any',
                    status TEXT NOT NULL DEFAULT 'pending',
                    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            # Added later, so tables made by an older version get them too.
            conn.execute(
                "ALTER TABLE reminders ADD COLUMN IF NOT EXISTS repeat JSONB, "
                "ADD COLUMN IF NOT EXISTS repeat_anchor TIMESTAMPTZ"
            )

    @staticmethod
    def _row_to_reminder(row) -> ReminderResponse:
        return ReminderResponse(
            id=row[0],
            title=row[1],
            description=row[2],
            trigger_at=row[3],
            cron_expression=row[4],
            target_device=ReminderTargetDevice(row[5]),
            status=ReminderStatus(row[6]),
            metadata=row[7] or {},
            created_at=row[8],
            updated_at=row[9],
            repeat=row[10],
            repeat_anchor=row[11],
        )

    def save(self, reminder: ReminderResponse) -> ReminderResponse:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO reminders (id, title, description, trigger_at, cron_expression, target_device, status, metadata, created_at, updated_at, repeat, repeat_anchor)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s::jsonb, %s)
                ON CONFLICT (id) DO UPDATE SET
                    title = EXCLUDED.title,
                    description = EXCLUDED.description,
                    trigger_at = EXCLUDED.trigger_at,
                    cron_expression = EXCLUDED.cron_expression,
                    target_device = EXCLUDED.target_device,
                    status = EXCLUDED.status,
                    metadata = EXCLUDED.metadata,
                    updated_at = EXCLUDED.updated_at,
                    repeat = EXCLUDED.repeat,
                    repeat_anchor = EXCLUDED.repeat_anchor
                """,
                (
                    reminder.id,
                    reminder.title,
                    reminder.description,
                    reminder.trigger_at,
                    reminder.cron_expression,
                    reminder.target_device.value,
                    reminder.status.value,
                    json.dumps(reminder.metadata or {}),
                    reminder.created_at,
                    reminder.updated_at,
                    reminder.repeat.model_dump_json() if reminder.repeat else None,
                    reminder.repeat_anchor,
                ),
            )
        return reminder

    def get(self, reminder_id: str) -> Optional[ReminderResponse]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, title, description, trigger_at, cron_expression, target_device, status, metadata, created_at, updated_at, repeat, repeat_anchor FROM reminders WHERE id = %s",
                (reminder_id,),
            ).fetchone()
        return self._row_to_reminder(row) if row else None

    def list(self, status: Optional[ReminderStatus] = None) -> List[ReminderResponse]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT id, title, description, trigger_at, cron_expression, target_device, status, metadata, created_at, updated_at, repeat, repeat_anchor FROM reminders WHERE status = %s ORDER BY trigger_at ASC",
                    (status.value,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, title, description, trigger_at, cron_expression, target_device, status, metadata, created_at, updated_at, repeat, repeat_anchor FROM reminders ORDER BY trigger_at ASC"
                ).fetchall()
        return [self._row_to_reminder(r) for r in rows]

    def get_due(self, now: Optional[datetime] = None) -> List[ReminderResponse]:
        current_time = now or datetime.now(timezone.utc)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, title, description, trigger_at, cron_expression, target_device, status, metadata, created_at, updated_at, repeat, repeat_anchor
                FROM reminders
                WHERE status IN ('pending', 'due') AND trigger_at <= %s
                ORDER BY trigger_at ASC
                """,
                (current_time,),
            ).fetchall()
        return [self._row_to_reminder(r) for r in rows]

    def delete(self, reminder_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM reminders WHERE id = %s", (reminder_id,))
            return cur.rowcount > 0


class PostgresMemoryRepository:
    """PostgreSQL + pgvector-backed cognitive memory repository."""

    backend_name = "postgresql"

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self._init_table()

    def _connect(self):
        import psycopg
        return psycopg.connect(self.database_url, autocommit=True)

    def _init_table(self) -> None:
        with self._connect() as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    content TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'fact',
                    tier TEXT NOT NULL DEFAULT 'long_term',
                    importance REAL NOT NULL DEFAULT 0.6,
                    confidence REAL NOT NULL DEFAULT 0.85,
                    recall_count INTEGER NOT NULL DEFAULT 0,
                    source TEXT NOT NULL DEFAULT 'manual',
                    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
                    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                    archived BOOLEAN NOT NULL DEFAULT FALSE,
                    embedding vector,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    last_accessed_at TIMESTAMPTZ
                )
                """
            )
            # Safe idempotent migration for existing deployments
            for col_sql in (
                "ALTER TABLE memories ADD COLUMN IF NOT EXISTS tier TEXT NOT NULL DEFAULT 'long_term'",
                "ALTER TABLE memories ADD COLUMN IF NOT EXISTS importance REAL NOT NULL DEFAULT 0.6",
                "ALTER TABLE memories ADD COLUMN IF NOT EXISTS confidence REAL NOT NULL DEFAULT 0.85",
                "ALTER TABLE memories ADD COLUMN IF NOT EXISTS recall_count INTEGER NOT NULL DEFAULT 0",
                "ALTER TABLE memories ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'manual'",
                "ALTER TABLE memories ADD COLUMN IF NOT EXISTS tags JSONB NOT NULL DEFAULT '[]'::jsonb",
                "ALTER TABLE memories ADD COLUMN IF NOT EXISTS archived BOOLEAN NOT NULL DEFAULT FALSE",
                "ALTER TABLE memories ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
                "ALTER TABLE memories ADD COLUMN IF NOT EXISTS last_accessed_at TIMESTAMPTZ",
            ):
                conn.execute(col_sql)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memory_events (
                    id TEXT PRIMARY KEY,
                    memory_id TEXT,
                    event_type TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )

    @staticmethod
    def _row_to_memory(row, similarity: Optional[float] = None) -> MemoryEntryResponse:
        return MemoryEntryResponse(
            id=row[0],
            content=row[1],
            category=MemoryCategory(row[2]),
            tier=MemoryTier(row[3] or "long_term"),
            importance=float(row[4] if row[4] is not None else 0.6),
            confidence=float(row[5] if row[5] is not None else 0.85),
            recall_count=int(row[6] or 0),
            source=row[7] or "manual",
            tags=list(row[8] or []),
            metadata=row[9] or {},
            archived=bool(row[10]),
            similarity=similarity,
            created_at=row[11],
            updated_at=row[12] or row[11],
            last_accessed_at=row[13],
        )

    _SELECT_COLS = (
        "id, content, category, tier, importance, confidence, recall_count, "
        "source, tags, metadata, archived, created_at, updated_at, last_accessed_at"
    )

    def save(
        self,
        entry: MemoryEntryResponse,
        vector: Optional[List[float]] = None,
    ) -> MemoryEntryResponse:
        vec_str = f"[{','.join(str(float(x)) for x in vector)}]" if vector else None
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memories (
                    id, content, category, tier, importance, confidence,
                    recall_count, source, tags, metadata, archived,
                    embedding, created_at, updated_at, last_accessed_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s::vector, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    content = EXCLUDED.content,
                    category = EXCLUDED.category,
                    tier = EXCLUDED.tier,
                    importance = EXCLUDED.importance,
                    confidence = EXCLUDED.confidence,
                    recall_count = EXCLUDED.recall_count,
                    source = EXCLUDED.source,
                    tags = EXCLUDED.tags,
                    metadata = EXCLUDED.metadata,
                    archived = EXCLUDED.archived,
                    embedding = COALESCE(EXCLUDED.embedding, memories.embedding),
                    updated_at = EXCLUDED.updated_at,
                    last_accessed_at = EXCLUDED.last_accessed_at
                """,
                (
                    entry.id,
                    entry.content,
                    entry.category.value,
                    entry.tier.value,
                    float(entry.importance),
                    float(entry.confidence),
                    int(entry.recall_count),
                    entry.source,
                    json.dumps(entry.tags or []),
                    json.dumps(entry.metadata or {}),
                    bool(entry.archived),
                    vec_str,
                    entry.created_at,
                    entry.updated_at,
                    entry.last_accessed_at,
                ),
            )
        return entry

    def get(self, entry_id: str) -> Optional[MemoryEntryResponse]:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT {self._SELECT_COLS} FROM memories WHERE id = %s",
                (entry_id,),
            ).fetchone()
        return self._row_to_memory(row) if row else None

    def delete(self, entry_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = %s", (entry_id,))
            return cur.rowcount > 0

    def list(
        self,
        category: Optional[MemoryCategory] = None,
        tier: Optional[MemoryTier] = None,
        include_archived: bool = True,
    ) -> List[MemoryEntryResponse]:
        clauses: List[str] = []
        params: List[object] = []
        if category:
            clauses.append("category = %s")
            params.append(category.value)
        if tier:
            clauses.append("tier = %s")
            params.append(tier.value)
        if not include_archived:
            clauses.append("archived = FALSE")
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {self._SELECT_COLS} FROM memories {where_sql} ORDER BY updated_at DESC, created_at DESC",
                tuple(params),
            ).fetchall()
        return [self._row_to_memory(r) for r in rows]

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
        if query_vector:
            vec_str = f"[{','.join(str(float(x)) for x in query_vector)}]"
            clauses = ["embedding IS NOT NULL", "(1 - (embedding <=> %s::vector)) >= %s"]
            params: List[object] = [vec_str, min_similarity]
            if category:
                clauses.append("category = %s")
                params.append(category.value)
            if tier:
                clauses.append("tier = %s")
                params.append(tier.value)
            if not include_archived:
                clauses.append("archived = FALSE")
            where_sql = " AND ".join(clauses)
            try:
                with self._connect() as conn:
                    rows = conn.execute(
                        f"""
                        SELECT {self._SELECT_COLS},
                               1 - (embedding <=> %s::vector) AS similarity
                        FROM memories
                        WHERE {where_sql}
                        ORDER BY embedding <=> %s::vector ASC
                        LIMIT %s
                        """,
                        (vec_str, *params, vec_str, limit),
                    ).fetchall()
                if rows:
                    return [self._row_to_memory(r[:14], similarity=round(float(r[14]), 3)) for r in rows]
            except Exception as e:
                logger.debug(f"pgvector dimension/query fallback triggered: {e}")

        entries = self.list(category=category, tier=tier, include_archived=include_archived)
        scored = []
        now = datetime.now(timezone.utc)
        for entry in entries:
            sim = score_memory_entry(entry, None, query, query_vector, now=now)
            if sim >= min_similarity:
                copy = entry.model_copy()
                copy.similarity = round(sim, 3)
                scored.append((sim, copy))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [e for _, e in scored[:limit]]

    def get_vectors(self, entry_ids: List[str]) -> Dict[str, List[float]]:
        return {}

    def record_recall(self, entry_ids: List[str]) -> List[MemoryEntryResponse]:
        if not entry_ids:
            return []
        now = datetime.now(timezone.utc)
        updated: List[MemoryEntryResponse] = []
        with self._connect() as conn:
            for eid in entry_ids:
                conn.execute(
                    "UPDATE memories SET recall_count = recall_count + 1, last_accessed_at = %s, updated_at = %s WHERE id = %s",
                    (now, now, eid),
                )
                row = conn.execute(f"SELECT {self._SELECT_COLS} FROM memories WHERE id = %s", (eid,)).fetchone()
                if row:
                    updated.append(self._row_to_memory(row))
        return updated

    def log_event(self, event_type: str, detail: str, memory_id: Optional[str] = None) -> MemoryEventResponse:
        ev = MemoryEventResponse(
            id=f"mev_{uuid.uuid4().hex[:10]}",
            memory_id=memory_id,
            event_type=event_type,
            detail=detail,
            created_at=datetime.now(timezone.utc),
        )
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO memory_events (id, memory_id, event_type, detail, created_at) VALUES (%s, %s, %s, %s, %s)",
                (ev.id, ev.memory_id, ev.event_type, ev.detail, ev.created_at),
            )
        return ev

    def list_events(self, limit: int = 30) -> List[MemoryEventResponse]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, memory_id, event_type, detail, created_at FROM memory_events ORDER BY created_at DESC LIMIT %s",
                (limit,),
            ).fetchall()
        return [
            MemoryEventResponse(id=r[0], memory_id=r[1], event_type=r[2], detail=r[3], created_at=r[4])
            for r in rows
        ]

    def stats(self) -> MemoryStatsResponse:
        with self._connect() as conn:
            rows = conn.execute("SELECT tier, archived, source, recall_count FROM memories").fetchall()
        counts = {"working": 0, "short_term": 0, "long_term": 0, "archival": 0}
        auto_learned = 0
        total_recalls = 0
        for tier, archived, source, recall_count in rows:
            if archived or tier == MemoryTier.ARCHIVAL.value:
                counts["archival"] += 1
            elif tier in counts:
                counts[tier] += 1
            if source in ("auto_learned", "voice_live", "consolidated"):
                auto_learned += 1
            total_recalls += int(recall_count or 0)
        return MemoryStatsResponse(
            backend=self.backend_name,
            total=len(rows),
            working=counts["working"],
            short_term=counts["short_term"],
            long_term=counts["long_term"],
            archival=counts["archival"],
            auto_learned=auto_learned,
            total_recalls=total_recalls,
        )
