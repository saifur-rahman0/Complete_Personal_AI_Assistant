"""SQLite storage for the user's own to-do list."""

from __future__ import annotations

from contextlib import closing
import sqlite3
import threading
from typing import List, Optional

from contracts.db import connect_sqlite_wal, resolve_unified_db_path
from contracts.todos.models import TodoResponse, TodoStatus


class SqliteTodoRepository:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = str(db_path or resolve_unified_db_path())
        self._lock = threading.RLock()
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS todos (id TEXT PRIMARY KEY, status TEXT NOT NULL, doc_json TEXT NOT NULL)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_todos_status ON todos(status)")

    def _connect(self) -> sqlite3.Connection:
        return connect_sqlite_wal(self.db_path)

    def save(self, *todos: TodoResponse) -> None:
        """Saves all given tasks together or none of them."""
        with self._lock, closing(self._connect()) as conn, conn:
            conn.executemany(
                "INSERT INTO todos (id, status, doc_json) VALUES (?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET status = excluded.status, doc_json = excluded.doc_json",
                [(t.id, t.status.value, t.model_dump_json()) for t in todos],
            )

    def get(self, todo_id: str) -> Optional[TodoResponse]:
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute("SELECT doc_json FROM todos WHERE id = ?", (todo_id,)).fetchone()
        return TodoResponse.model_validate_json(row[0]) if row else None

    def list(self, status: Optional[TodoStatus] = None) -> List[TodoResponse]:
        query, params = ("SELECT doc_json FROM todos", ())
        if status:
            query, params = f"{query} WHERE status = ?", (status.value,)
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(query, params).fetchall()
        return [TodoResponse.model_validate_json(r[0]) for r in rows]
