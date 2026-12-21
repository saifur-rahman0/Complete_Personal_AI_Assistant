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
