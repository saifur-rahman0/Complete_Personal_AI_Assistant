"""SQLite-backed reminder repository so scheduled reminders survive a restart."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import sqlite3
import threading
from typing import List, Optional

from contracts.db import connect_sqlite_wal, resolve_unified_db_path
from contracts.reminders.models import ReminderResponse, ReminderStatus


def _utc_text(value: datetime) -> str:
    """Fixed-width UTC text, so string comparison in SQL matches time order."""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class SqliteReminderRepository:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = str(db_path or resolve_unified_db_path())
        self._lock = threading.RLock()
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS reminders (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    trigger_at_utc TEXT NOT NULL,
                    doc_json TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_reminders_due ON reminders(status, trigger_at_utc)")

    def _connect(self) -> sqlite3.Connection:
        return connect_sqlite_wal(self.db_path)

    def save(self, reminder: ReminderResponse) -> ReminderResponse:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO reminders (id, status, trigger_at_utc, doc_json) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET status = excluded.status, "
                "trigger_at_utc = excluded.trigger_at_utc, doc_json = excluded.doc_json",
                (reminder.id, reminder.status.value, _utc_text(reminder.trigger_at), reminder.model_dump_json()),
            )
        return reminder

    def _query(self, where: str = "", params: tuple = ()) -> List[ReminderResponse]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                f"SELECT doc_json FROM reminders {where} ORDER BY trigger_at_utc", params
            ).fetchall()
        return [ReminderResponse.model_validate_json(r[0]) for r in rows]

    def get(self, reminder_id: str) -> Optional[ReminderResponse]:
        found = self._query("WHERE id = ?", (reminder_id,))
        return found[0] if found else None

    def list(self, status: Optional[ReminderStatus] = None) -> List[ReminderResponse]:
        return self._query("WHERE status = ?", (status.value,)) if status else self._query()

    def get_due(self, now: Optional[datetime] = None) -> List[ReminderResponse]:
        return self._query(
            "WHERE status IN (?, ?) AND trigger_at_utc <= ?",
            (
                ReminderStatus.PENDING.value,
                ReminderStatus.DUE.value,
                _utc_text(now or datetime.now(timezone.utc)),
            ),
        )

    def delete(self, reminder_id: str) -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            return conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,)).rowcount > 0
