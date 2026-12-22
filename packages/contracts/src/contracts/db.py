"""Unified SQLite WAL database path & connection helper for local deployments."""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
from typing import Optional


def resolve_unified_db_path(override: Optional[str] = None) -> Path:
    """
    Returns the single shared local SQLite database path (`<repo_root>/data/ai_workforce.db`).
    Can be overridden via explicit argument, `UNIFIED_DB_PATH`, or `AI_WORKFORCE_DB_PATH`.
    """
    if override and str(override).strip():
        p = Path(override).expanduser()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    env_val = (os.getenv("UNIFIED_DB_PATH") or os.getenv("AI_WORKFORCE_DB_PATH") or "").strip()
    if env_val:
        p = Path(env_val).expanduser()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    # .../packages/contracts/src/contracts/db.py -> repo root is parents[4]
    repo_root = Path(__file__).resolve().parents[4]
    data_dir = repo_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "ai_workforce.db"


def connect_sqlite_wal(db_path: Optional[str | Path] = None, *, timeout: float = 15.0) -> sqlite3.Connection:
    """Opens a SQLite connection configured for safe multi-service WAL concurrency."""
    target = Path(db_path) if db_path else resolve_unified_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False, timeout=timeout)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    return conn


def ensure_runtime_logs_table(conn: sqlite3.Connection) -> None:
    """Creates the persistent `runtime_logs` table inside `data/ai_workforce.db`."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS runtime_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            service TEXT NOT NULL,
            level TEXT NOT NULL,
            message TEXT NOT NULL
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_runtime_logs_ts ON runtime_logs(ts DESC);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_runtime_logs_service ON runtime_logs(service);")


def append_runtime_log(
    service: str,
    level: str,
    message: str,
    *,
    db_path: Optional[str | Path] = None,
    max_rows: int = 10000,
) -> None:
    """Safely appends one runtime log line to `runtime_logs` (bounded ring buffer)."""
    from datetime import datetime, timezone

    msg = (message or "").rstrip()
    if not msg:
        return
    try:
        conn = connect_sqlite_wal(db_path)
        try:
            ensure_runtime_logs_table(conn)
            ts = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "INSERT INTO runtime_logs (ts, service, level, message) VALUES (?, ?, ?, ?)",
                (ts, service, level.upper(), msg[:2000]),
            )
            # Light periodic trim so DB stays small
            row_id = conn.execute("SELECT MAX(id) FROM runtime_logs").fetchone()[0] or 0
            if row_id > max_rows and row_id % 250 == 0:
                conn.execute("DELETE FROM runtime_logs WHERE id < ?", (row_id - max_rows,))
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass
