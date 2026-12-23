from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import sqlite3
import threading
from typing import Any, Dict, List, Optional
import uuid
from contracts.db import resolve_unified_db_path

logger = logging.getLogger("gateway.chat_store")

INITIAL_GREETING = (
    "Hello! I am Jarvis, your personal AI assistant. "
    "You can give me file management commands, search instructions, or ask questions."
)


def _task_outcome_text(task: Dict[str, Any]) -> Optional[str]:
    """Chat text for a finished task, or None while it is still in progress."""
    status = str(task.get("status") or "").lower()
    if status == "completed":
        return task.get("result_summary") or "Task completed."
    if status in ("failed", "cancelled"):
        return f"Task {status}: {task.get('error_message') or task.get('result_summary') or 'no reason was reported'}"
    return None


class ChatMessageStore:
    """
    Database-backed synchronized cross-device chat history store.

    Uses PostgreSQL when ``DATABASE_URL`` is configured and reachable; otherwise
    uses a local SQLite database (WAL mode) so chat history is ACID-persistent,
    searchable, and automatically migrates any legacy ``chat_history.json``.
    """

    def __init__(
        self,
        max_history: int = 200,
        persist_path: str | None = None,
        database_url: str | None = None,
        sqlite_path: str | None = None,
    ) -> None:
        self.max_history = max_history
        self._lock = threading.RLock()
        self.database_url = database_url if database_url is not None else os.environ.get("DATABASE_URL")

        gateway_root = Path(__file__).resolve().parent.parent.parent
        self.persist_path = persist_path or os.environ.get(
            "CHAT_PERSIST_PATH",
            str(gateway_root / "chat_history.json"),
        )
        self.sqlite_path = sqlite_path or os.environ.get(
            "CHAT_DB_PATH",
            str(resolve_unified_db_path()),
        )

        self.backend_name = "sqlite"
        if self.database_url:
            if self._init_pg():
                self.backend_name = "postgresql"
            else:
                self.database_url = None
                self._init_sqlite()
        else:
            self._init_sqlite()

    def _pg_connect(self):
        import psycopg

        return psycopg.connect(self.database_url, autocommit=True)

    def _sqlite_connect(self) -> sqlite3.Connection:
        Path(self.sqlite_path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.sqlite_path, check_same_thread=False, timeout=15.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=15000;")
        return conn

    def _load_legacy_json_messages(self) -> List[Dict[str, Any]]:
        path = Path(self.persist_path)
        if not path.exists():
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return [item for item in data if isinstance(item, dict) and item.get("text")]
        except Exception as e:
            logger.warning(f"Could not read legacy chat_history.json for migration: {e}")
        return []

    def _init_pg(self) -> bool:
        try:
            with self._pg_connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS chat_messages (
                        id TEXT PRIMARY KEY,
                        role TEXT NOT NULL,
                        text TEXT NOT NULL,
                        device TEXT NOT NULL DEFAULT 'unknown',
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_chat_messages_created_at ON chat_messages (created_at DESC)"
                )
                row = conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()
                if row and row[0] == 0:
                    legacy = self._load_legacy_json_messages()
                    if legacy:
                        for item in legacy:
                            conn.execute(
                                "INSERT INTO chat_messages (id, role, text, device, created_at) "
                                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                                (
                                    str(item.get("id") or f"msg_{uuid.uuid4().hex[:8]}"),
                                    str(item.get("role") or "assistant"),
                                    str(item.get("text") or ""),
                                    str(item.get("device") or "unknown"),
                                    str(item.get("created_at") or datetime.now(timezone.utc).isoformat()),
                                ),
                            )
                        logger.info(f"Migrated {len(legacy)} chat message(s) into PostgreSQL.")
                    else:
                        conn.execute(
                            "INSERT INTO chat_messages (id, role, text, device, created_at) VALUES (%s, %s, %s, %s, %s)",
                            ("msg_initial", "assistant", INITIAL_GREETING, "system", datetime.now(timezone.utc)),
                        )
            return True
        except Exception as e:
            logger.warning(f"PostgreSQL chat_store init failed ({e}); using SQLite database.")
            return False

    def _init_sqlite(self) -> None:
        with self._lock:
            with self._sqlite_connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS chat_messages (
                        seq INTEGER PRIMARY KEY AUTOINCREMENT,
                        id TEXT NOT NULL UNIQUE,
                        role TEXT NOT NULL,
                        text TEXT NOT NULL,
                        device TEXT NOT NULL DEFAULT 'unknown',
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_chat_messages_created_at ON chat_messages (created_at DESC)"
                )
                row = conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()
                if row and row[0] == 0:
                    legacy = self._load_legacy_json_messages()
                    if legacy:
                        for item in legacy:
                            conn.execute(
                                "INSERT OR IGNORE INTO chat_messages (id, role, text, device, created_at) "
                                "VALUES (?, ?, ?, ?, ?)",
                                (
                                    str(item.get("id") or f"msg_{uuid.uuid4().hex[:8]}"),
                                    str(item.get("role") or "assistant"),
                                    str(item.get("text") or ""),
                                    str(item.get("device") or "unknown"),
                                    str(item.get("created_at") or datetime.now(timezone.utc).isoformat()),
                                ),
                            )
                        logger.info(f"Migrated {len(legacy)} legacy chat message(s) to SQLite ({self.sqlite_path}).")
                    else:
                        conn.execute(
                            "INSERT INTO chat_messages (id, role, text, device, created_at) VALUES (?, ?, ?, ?, ?)",
                            ("msg_initial", "assistant", INITIAL_GREETING, "system", datetime.now(timezone.utc).isoformat()),
                        )
                conn.commit()

    def add_message(self, role: str, text: str, device: str = "unknown") -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        msg = {
            "id": f"msg_{uuid.uuid4().hex[:8]}",
            "role": role,
            "text": text,
            "device": device,
            "created_at": now.isoformat(),
        }
        if self.database_url:
            try:
                with self._pg_connect() as conn:
                    conn.execute(
                        "INSERT INTO chat_messages (id, role, text, device, created_at) VALUES (%s, %s, %s, %s, %s)",
                        (msg["id"], role, text, device, now),
                    )
                return msg
            except Exception as e:
                logger.warning(f"Failed to persist chat message to PostgreSQL: {e}")

        with self._lock:
            with self._sqlite_connect() as conn:
                conn.execute(
                    "INSERT INTO chat_messages (id, role, text, device, created_at) VALUES (?, ?, ?, ?, ?)",
                    (msg["id"], role, text, device, msg["created_at"]),
                )
                conn.commit()
        return msg

    def get_messages(
        self,
        limit: int = 100,
        offset: int = 0,
        query: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clean_query = (query or "").strip()
        if self.database_url:
            try:
                with self._pg_connect() as conn:
                    if clean_query:
                        rows = conn.execute(
                            "SELECT id, role, text, device, created_at FROM chat_messages "
                            "WHERE text ILIKE %s ORDER BY created_at DESC LIMIT %s OFFSET %s",
                            (f"%{clean_query}%", limit, offset),
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            "SELECT id, role, text, device, created_at FROM chat_messages "
                            "ORDER BY created_at DESC LIMIT %s OFFSET %s",
                            (limit, offset),
                        ).fetchall()
                return [
                    {
                        "id": r[0],
                        "role": r[1],
                        "text": r[2],
                        "device": r[3],
                        "created_at": r[4].isoformat() if hasattr(r[4], "isoformat") else str(r[4]),
                    }
                    for r in reversed(rows)
                ]
            except Exception as e:
                logger.warning(f"Failed to read chat messages from PostgreSQL: {e}")

        with self._lock:
            with self._sqlite_connect() as conn:
                if clean_query:
                    rows = conn.execute(
                        "SELECT id, role, text, device, created_at FROM chat_messages "
                        "WHERE LOWER(text) LIKE LOWER(?) ORDER BY created_at DESC, seq DESC LIMIT ? OFFSET ?",
                        (f"%{clean_query}%", limit, offset),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT id, role, text, device, created_at FROM chat_messages "
                        "ORDER BY created_at DESC, seq DESC LIMIT ? OFFSET ?",
                        (limit, offset),
                    ).fetchall()
        return [
            {
                "id": r[0],
                "role": r[1],
                "text": r[2],
                "device": r[3],
                "created_at": str(r[4]),
            }
            for r in reversed(rows)
        ]

    def count_messages(self, query: Optional[str] = None) -> int:
        clean_query = (query or "").strip()
        if self.database_url:
            try:
                with self._pg_connect() as conn:
                    if clean_query:
                        row = conn.execute(
                            "SELECT COUNT(*) FROM chat_messages WHERE text ILIKE %s",
                            (f"%{clean_query}%",),
                        ).fetchone()
                    else:
                        row = conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()
                    return int(row[0]) if row else 0
            except Exception as e:
                logger.warning(f"Failed to count chat messages in PostgreSQL: {e}")

        with self._lock:
            with self._sqlite_connect() as conn:
                if clean_query:
                    row = conn.execute(
                        "SELECT COUNT(*) FROM chat_messages WHERE LOWER(text) LIKE LOWER(?)",
                        (f"%{clean_query}%",),
                    ).fetchone()
                else:
                    row = conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()
                return int(row[0]) if row else 0

    def update_task_message(self, task_id: str, new_text: str) -> bool:
        """Updates any placeholder 'Dispatched task... (Task ID: ...)' message with completed result."""
        target_str = f"Task ID: {task_id}"
        if self.database_url:
            try:
                with self._pg_connect() as conn:
                    cur = conn.execute(
                        "UPDATE chat_messages SET text = %s WHERE text LIKE %s",
                        (new_text, f"%{target_str}%"),
                    )
                    return cur.rowcount > 0
            except Exception as e:
                logger.warning(f"Failed to update task message in PostgreSQL: {e}")

        with self._lock:
            with self._sqlite_connect() as conn:
                cur = conn.execute(
                    "UPDATE chat_messages SET text = ? WHERE text LIKE ?",
                    (new_text, f"%{target_str}%"),
                )
                conn.commit()
                return cur.rowcount > 0

    def apply_task_outcomes(self, tasks: List[Dict[str, Any]]) -> None:
        """Replaces 'Dispatched / waiting' chat placeholders with what really happened to each task."""
        outcomes = {str(t.get("id")): text for t in tasks if (text := _task_outcome_text(t))}
        if not outcomes:
            return
        waiting = " ".join(self._placeholder_texts())
        for task_id, text in outcomes.items():
            if f"Task ID: {task_id}" in waiting:
                self.update_task_message(task_id, text)

    def _placeholder_texts(self) -> List[str]:
        query = "SELECT text FROM chat_messages WHERE text LIKE '%Task ID: %'"
        if self.database_url:
            try:
                with self._pg_connect() as conn:
                    return [r[0] for r in conn.execute(query).fetchall()]
            except Exception as e:
                logger.warning(f"Failed to read task messages in PostgreSQL: {e}")
        with self._lock:
            with self._sqlite_connect() as conn:
                return [r[0] for r in conn.execute(query).fetchall()]

    def delete_message(self, message_id: str) -> bool:
        if self.database_url:
            try:
                with self._pg_connect() as conn:
                    cur = conn.execute("DELETE FROM chat_messages WHERE id = %s", (message_id,))
                    return cur.rowcount > 0
            except Exception as e:
                logger.warning(f"Failed to delete chat message in PostgreSQL: {e}")

        with self._lock:
            with self._sqlite_connect() as conn:
                cur = conn.execute("DELETE FROM chat_messages WHERE id = ?", (message_id,))
                conn.commit()
                return cur.rowcount > 0

    def clear_messages(self, keep_greeting: bool = True) -> int:
        if self.database_url:
            try:
                with self._pg_connect() as conn:
                    cur = conn.execute("DELETE FROM chat_messages")
                    deleted = cur.rowcount or 0
                    if keep_greeting:
                        conn.execute(
                            "INSERT INTO chat_messages (id, role, text, device, created_at) VALUES (%s, %s, %s, %s, %s)",
                            ("msg_initial", "assistant", INITIAL_GREETING, "system", datetime.now(timezone.utc)),
                        )
                    return deleted
            except Exception as e:
                logger.warning(f"Failed to clear chat messages in PostgreSQL: {e}")

        with self._lock:
            with self._sqlite_connect() as conn:
                cur = conn.execute("DELETE FROM chat_messages")
                deleted = cur.rowcount or 0
                if keep_greeting:
                    conn.execute(
                        "INSERT INTO chat_messages (id, role, text, device, created_at) VALUES (?, ?, ?, ?, ?)",
                        ("msg_initial", "assistant", INITIAL_GREETING, "system", datetime.now(timezone.utc).isoformat()),
                    )
                conn.commit()
                return deleted


chat_store = ChatMessageStore()
