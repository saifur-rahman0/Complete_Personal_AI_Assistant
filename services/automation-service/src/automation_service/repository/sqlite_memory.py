from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sqlite3
import threading
from typing import Dict, List, Optional, Tuple
import uuid
from contracts.db import resolve_unified_db_path
from contracts.memory.models import (
    MemoryCategory,
    MemoryEntryResponse,
    MemoryEventResponse,
    MemoryStatsResponse,
    MemoryTier,
)
from automation_service.repository.memory_scoring import score_memory_entry

logger = logging.getLogger("automation_service.sqlite_memory")


def _parse_iso(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class SqliteMemoryRepository:
    """
    Persistent SQLite (WAL mode) repository for cognitive tiered memories and learning events.
    Used whenever DATABASE_URL is unset or unreachable so memories survive restarts cleanly.
    """

    backend_name = "sqlite"

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path or str(resolve_unified_db_path())
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=15.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=15000;")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS memories (
                        id TEXT PRIMARY KEY,
                        content TEXT NOT NULL,
                        category TEXT NOT NULL DEFAULT 'note',
                        tier TEXT NOT NULL DEFAULT 'long_term',
                        importance REAL NOT NULL DEFAULT 0.6,
                        confidence REAL NOT NULL DEFAULT 0.85,
                        recall_count INTEGER NOT NULL DEFAULT 0,
                        source TEXT NOT NULL DEFAULT 'manual',
                        tags_json TEXT NOT NULL DEFAULT '[]',
                        metadata_json TEXT NOT NULL DEFAULT '{}',
                        archived INTEGER NOT NULL DEFAULT 0,
                        embedding_json TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        last_accessed_at TEXT
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_memories_tier_archived ON memories (tier, archived, updated_at DESC)"
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS memory_events (
                        id TEXT PRIMARY KEY,
                        memory_id TEXT,
                        event_type TEXT NOT NULL,
                        detail TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_memory_events_created_at ON memory_events (created_at DESC)"
                )
                conn.commit()

    @staticmethod
    def _row_to_entry(row, similarity: Optional[float] = None) -> MemoryEntryResponse:
        return MemoryEntryResponse(
            id=row[0],
            content=row[1],
            category=MemoryCategory(row[2]),
            tier=MemoryTier(row[3]),
            importance=float(row[4]),
            confidence=float(row[5]),
            recall_count=int(row[6]),
            source=row[7],
            tags=json.loads(row[8] or "[]"),
            metadata=json.loads(row[9] or "{}"),
            archived=bool(row[10]),
            similarity=similarity,
            created_at=_parse_iso(row[12]) or datetime.now(timezone.utc),
            updated_at=_parse_iso(row[13]) or datetime.now(timezone.utc),
            last_accessed_at=_parse_iso(row[14]),
        )

    def save(
        self,
        entry: MemoryEntryResponse,
        vector: Optional[List[float]] = None,
    ) -> MemoryEntryResponse:
        vec_json = json.dumps(vector) if vector else None
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO memories (
                        id, content, category, tier, importance, confidence,
                        recall_count, source, tags_json, metadata_json, archived,
                        embedding_json, created_at, updated_at, last_accessed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        content = excluded.content,
                        category = excluded.category,
                        tier = excluded.tier,
                        importance = excluded.importance,
                        confidence = excluded.confidence,
                        recall_count = excluded.recall_count,
                        source = excluded.source,
                        tags_json = excluded.tags_json,
                        metadata_json = excluded.metadata_json,
                        archived = excluded.archived,
                        embedding_json = COALESCE(excluded.embedding_json, memories.embedding_json),
                        updated_at = excluded.updated_at,
                        last_accessed_at = excluded.last_accessed_at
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
                        1 if entry.archived else 0,
                        vec_json,
                        entry.created_at.isoformat(),
                        entry.updated_at.isoformat(),
                        entry.last_accessed_at.isoformat() if entry.last_accessed_at else None,
                    ),
                )
                conn.commit()
        return entry

    def get(self, entry_id: str) -> Optional[MemoryEntryResponse]:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM memories WHERE id = ?", (entry_id,)).fetchone()
        return self._row_to_entry(row) if row else None

    def delete(self, entry_id: str) -> bool:
        with self._lock:
            with self._connect() as conn:
                cur = conn.execute("DELETE FROM memories WHERE id = ?", (entry_id,))
                conn.commit()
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
            clauses.append("category = ?")
            params.append(category.value)
        if tier:
            clauses.append("tier = ?")
            params.append(tier.value)
        if not include_archived:
            clauses.append("archived = 0")

        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT * FROM memories {where_sql} ORDER BY updated_at DESC, created_at DESC"
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._row_to_entry(r) for r in rows]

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
        clauses: List[str] = []
        params: List[object] = []
        if category:
            clauses.append("category = ?")
            params.append(category.value)
        if tier:
            clauses.append("tier = ?")
            params.append(tier.value)
        if not include_archived:
            clauses.append("archived = 0")
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""

        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(f"SELECT * FROM memories {where_sql}", tuple(params)).fetchall()

        scored: List[Tuple[float, MemoryEntryResponse]] = []
        now = datetime.now(timezone.utc)
        for row in rows:
            entry = self._row_to_entry(row)
            entry_vec = json.loads(row[11]) if row[11] else None
            score = score_memory_entry(entry, entry_vec, query, query_vector, now=now)
            if score >= min_similarity:
                copy = entry.model_copy()
                copy.similarity = round(score, 3)
                scored.append((score, copy))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [e for _, e in scored[:limit]]

    def get_vectors(self, entry_ids: List[str]) -> Dict[str, List[float]]:
        if not entry_ids:
            return {}
        placeholders = ",".join("?" for _ in entry_ids)
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    f"SELECT id, embedding_json FROM memories WHERE id IN ({placeholders}) AND embedding_json IS NOT NULL",
                    tuple(entry_ids),
                ).fetchall()
        return {r[0]: json.loads(r[1]) for r in rows if r[1]}

    def record_recall(self, entry_ids: List[str]) -> List[MemoryEntryResponse]:
        if not entry_ids:
            return []
        now_iso = datetime.now(timezone.utc).isoformat()
        updated: List[MemoryEntryResponse] = []
        with self._lock:
            with self._connect() as conn:
                for eid in entry_ids:
                    conn.execute(
                        "UPDATE memories SET recall_count = recall_count + 1, last_accessed_at = ?, updated_at = ? WHERE id = ?",
                        (now_iso, now_iso, eid),
                    )
                    row = conn.execute("SELECT * FROM memories WHERE id = ?", (eid,)).fetchone()
                    if row:
                        updated.append(self._row_to_entry(row))
                conn.commit()
        return updated

    def log_event(self, event_type: str, detail: str, memory_id: Optional[str] = None) -> MemoryEventResponse:
        ev = MemoryEventResponse(
            id=f"mev_{uuid.uuid4().hex[:10]}",
            memory_id=memory_id,
            event_type=event_type,
            detail=detail,
            created_at=datetime.now(timezone.utc),
        )
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO memory_events (id, memory_id, event_type, detail, created_at) VALUES (?, ?, ?, ?, ?)",
                    (ev.id, ev.memory_id, ev.event_type, ev.detail, ev.created_at.isoformat()),
                )
                conn.commit()
        return ev

    def list_events(self, limit: int = 30) -> List[MemoryEventResponse]:
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT id, memory_id, event_type, detail, created_at FROM memory_events ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [
            MemoryEventResponse(
                id=r[0],
                memory_id=r[1],
                event_type=r[2],
                detail=r[3],
                created_at=_parse_iso(r[4]) or datetime.now(timezone.utc),
            )
            for r in rows
        ]

    def stats(self) -> MemoryStatsResponse:
        with self._lock:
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
