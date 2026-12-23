from contextlib import closing
import logging
import sqlite3
import threading
from typing import List, Optional

from contracts.db import connect_sqlite_wal, resolve_unified_db_path
from contracts.visuals import Visual

logger = logging.getLogger("gateway.visual_store")


class VisualStore:
    """Keeps the newest diagrams, so they are still in the app after a restart."""

    def __init__(self, db_path: Optional[str] = None, max_visuals: int = 50) -> None:
        self.db_path = db_path or str(resolve_unified_db_path())
        self.max_visuals = max_visuals
        self._lock = threading.Lock()
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS visuals (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    id TEXT NOT NULL UNIQUE,
                    body TEXT NOT NULL
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        return connect_sqlite_wal(self.db_path)

    def add(self, visual: Visual) -> None:
        """Stores a diagram; sending the same one twice changes nothing."""
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute("INSERT OR IGNORE INTO visuals (id, body) VALUES (?, ?)", (visual.id, visual.model_dump_json()))
            conn.execute(
                "DELETE FROM visuals WHERE seq NOT IN (SELECT seq FROM visuals ORDER BY seq DESC LIMIT ?)",
                (self.max_visuals,),
            )

    def list_newest(self, limit: int = 20) -> List[Visual]:
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT id, body FROM visuals ORDER BY seq DESC LIMIT ?", (limit,)).fetchall()
        visuals: List[Visual] = []
        for visual_id, body in rows:
            try:
                visuals.append(Visual.model_validate_json(body))
            except ValueError:
                logger.warning("Skipping stored diagram %s: it no longer matches the format.", visual_id)
        return visuals

    def delete(self, visual_id: str) -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            return conn.execute("DELETE FROM visuals WHERE id = ?", (visual_id,)).rowcount > 0


visual_store = VisualStore()
