from datetime import datetime, timezone
import json
import logging
from typing import List, Optional
from contracts.memory.models import MemoryCategory, MemoryEntryResponse
from contracts.reminders.models import ReminderResponse, ReminderStatus, ReminderTargetDevice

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
        )

    def save(self, reminder: ReminderResponse) -> ReminderResponse:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO reminders (id, title, description, trigger_at, cron_expression, target_device, status, metadata, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    title = EXCLUDED.title,
                    description = EXCLUDED.description,
                    trigger_at = EXCLUDED.trigger_at,
                    cron_expression = EXCLUDED.cron_expression,
                    target_device = EXCLUDED.target_device,
                    status = EXCLUDED.status,
                    metadata = EXCLUDED.metadata,
                    updated_at = EXCLUDED.updated_at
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
                ),
            )
        return reminder

    def get(self, reminder_id: str) -> Optional[ReminderResponse]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, title, description, trigger_at, cron_expression, target_device, status, metadata, created_at, updated_at FROM reminders WHERE id = %s",
                (reminder_id,),
            ).fetchone()
        return self._row_to_reminder(row) if row else None

    def list(self, status: Optional[ReminderStatus] = None) -> List[ReminderResponse]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT id, title, description, trigger_at, cron_expression, target_device, status, metadata, created_at, updated_at FROM reminders WHERE status = %s ORDER BY trigger_at ASC",
                    (status.value,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, title, description, trigger_at, cron_expression, target_device, status, metadata, created_at, updated_at FROM reminders ORDER BY trigger_at ASC"
                ).fetchall()
        return [self._row_to_reminder(r) for r in rows]

    def get_due(self, now: Optional[datetime] = None) -> List[ReminderResponse]:
        current_time = now or datetime.now(timezone.utc)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, title, description, trigger_at, cron_expression, target_device, status, metadata, created_at, updated_at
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
    """PostgreSQL + pgvector-backed contextual memory repository."""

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
                    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                    embedding vector,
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
            metadata=row[3] or {},
            similarity=similarity,
            created_at=row[4],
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
                INSERT INTO memories (id, content, category, metadata, embedding, created_at)
                VALUES (%s, %s, %s, %s::jsonb, %s::vector, %s)
                ON CONFLICT (id) DO UPDATE SET
                    content = EXCLUDED.content,
                    category = EXCLUDED.category,
                    metadata = EXCLUDED.metadata,
                    embedding = COALESCE(EXCLUDED.embedding, memories.embedding)
                """,
                (
                    entry.id,
                    entry.content,
                    entry.category.value,
                    json.dumps(entry.metadata or {}),
                    vec_str,
                    entry.created_at,
                ),
            )
        return entry

    def get(self, entry_id: str) -> Optional[MemoryEntryResponse]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, content, category, metadata, created_at FROM memories WHERE id = %s",
                (entry_id,),
            ).fetchone()
        return self._row_to_memory(row) if row else None

    def list(self, category: Optional[MemoryCategory] = None) -> List[MemoryEntryResponse]:
        with self._connect() as conn:
            if category:
                rows = conn.execute(
                    "SELECT id, content, category, metadata, created_at FROM memories WHERE category = %s ORDER BY created_at DESC",
                    (category.value,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, content, category, metadata, created_at FROM memories ORDER BY created_at DESC"
                ).fetchall()
        return [self._row_to_memory(r) for r in rows]

    def search(
        self,
        query: str,
        query_vector: Optional[List[float]] = None,
        category: Optional[MemoryCategory] = None,
        limit: int = 5,
        min_similarity: float = 0.2,
    ) -> List[MemoryEntryResponse]:
        # 1. Native pgvector cosine similarity when query_vector is provided
        if query_vector:
            vec_str = f"[{','.join(str(float(x)) for x in query_vector)}]"
            with self._connect() as conn:
                if category:
                    rows = conn.execute(
                        """
                        SELECT id, content, category, metadata, created_at,
                               1 - (embedding <=> %s::vector) AS similarity
                        FROM memories
                        WHERE embedding IS NOT NULL AND category = %s
                          AND (1 - (embedding <=> %s::vector)) >= %s
                        ORDER BY embedding <=> %s::vector ASC
                        LIMIT %s
                        """,
                        (vec_str, category.value, vec_str, min_similarity, vec_str, limit),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT id, content, category, metadata, created_at,
                               1 - (embedding <=> %s::vector) AS similarity
                        FROM memories
                        WHERE embedding IS NOT NULL
                          AND (1 - (embedding <=> %s::vector)) >= %s
                        ORDER BY embedding <=> %s::vector ASC
                        LIMIT %s
                        """,
                        (vec_str, vec_str, min_similarity, vec_str, limit),
                    ).fetchall()
            if rows:
                return [self._row_to_memory(r[:5], similarity=round(float(r[5]), 3)) for r in rows]

        # 2. Token overlap fallback over persisted memories
        entries = self.list(category=category)
        query_tokens = set(query.lower().split())
        scored = []
        for entry in entries:
            entry_tokens = set(entry.content.lower().split())
            similarity = (
                len(query_tokens.intersection(entry_tokens)) / max(len(query_tokens), 1)
                if query_tokens and entry_tokens
                else 0.0
            )
            if similarity >= min_similarity:
                copy = entry.model_copy()
                copy.similarity = round(similarity, 3)
                scored.append((similarity, copy))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [e for _, e in scored[:limit]]
