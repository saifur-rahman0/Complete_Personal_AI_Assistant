"""
Safe, idempotent migration consolidating all local SQLite databases into ONE
unified WAL database: `<repo_root>/data/ai_workforce.db`.

Legacy `.db` files are NEVER deleted (kept intact as read-only backups).
"""

from __future__ import annotations

from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "data" / "ai_workforce.db"

PRIMARY_SOURCE = ROOT / "services" / "automation-service" / "data" / "file_index.db"
OTHER_SOURCES = [
    ROOT / "services" / "automation-service" / "data" / "memory.db",
    ROOT / "services" / "automation-service" / "data" / "jobs.db",
    ROOT / "services" / "gateway" / "data" / "chat_history.db",
    ROOT / "agents" / "windows-agent" / "src" / "data" / "undo_stack.db",
]


def _backup_primary_if_needed() -> None:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    if TARGET.exists() and TARGET.stat().st_size > 0:
        print(f"[SKIP] Target already exists: {TARGET} ({TARGET.stat().st_size:,} bytes)")
        return
    if not PRIMARY_SOURCE.exists():
        print(f"[INFO] Primary source not found: {PRIMARY_SOURCE}; creating fresh DB.")
        return
    print(f"[BACKUP] {PRIMARY_SOURCE} -> {TARGET} ...")
    with sqlite3.connect(f"file:{PRIMARY_SOURCE}?mode=ro", uri=True, timeout=20.0) as src:
        with sqlite3.connect(str(TARGET), timeout=20.0) as dst:
            src.backup(dst)
    print(f"[OK] Backed up primary file index ({TARGET.stat().st_size:,} bytes).")


def _merge_source(src_path: Path, dst_conn: sqlite3.Connection) -> None:
    if not src_path.exists():
        print(f"[SKIP] Missing source: {src_path}")
        return
    print(f"[MERGE] {src_path} ...")
    with sqlite3.connect(f"file:{src_path}?mode=ro", uri=True, timeout=20.0) as src:
        tables = [
            row
            for row in src.execute(
                "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL"
            ).fetchall()
        ]
        for tname, create_sql in tables:
            safe_sql = create_sql.replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1)
            if "CREATE TABLE IF NOT EXISTS IF NOT EXISTS" in safe_sql:
                safe_sql = safe_sql.replace("IF NOT EXISTS IF NOT EXISTS", "IF NOT EXISTS")
            dst_conn.execute(safe_sql)
            cols = [r[1] for r in src.execute(f'PRAGMA table_info("{tname}")').fetchall()]
            if not cols:
                continue
            col_list = ", ".join(f'"{c}"' for c in cols)
            placeholders = ", ".join("?" for _ in cols)
            rows = src.execute(f'SELECT {col_list} FROM "{tname}"').fetchall()
            if rows:
                dst_conn.executemany(
                    f'INSERT OR IGNORE INTO "{tname}" ({col_list}) VALUES ({placeholders})',
                    rows,
                )
            print(f"   - {tname}: merged {len(rows)} row(s)")

        indexes = src.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL"
        ).fetchall()
        for (idx_sql,) in indexes:
            safe_idx = idx_sql.replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ", 1)
            if "IF NOT EXISTS IF NOT EXISTS" in safe_idx:
                safe_idx = safe_idx.replace("IF NOT EXISTS IF NOT EXISTS", "IF NOT EXISTS")
            try:
                dst_conn.execute(safe_idx)
            except sqlite3.OperationalError:
                pass


def _ensure_log_tables(dst_conn: sqlite3.Connection) -> None:
    dst_conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS agent_traces (
            id TEXT PRIMARY KEY,
            ts TEXT NOT NULL,
            agent_role TEXT NOT NULL,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT '',
            target_role TEXT,
            correlation_id TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_agent_traces_ts ON agent_traces (ts DESC);

        CREATE TABLE IF NOT EXISTS agent_messages (
            id TEXT PRIMARY KEY,
            ts TEXT NOT NULL,
            from_role TEXT NOT NULL,
            to_role TEXT NOT NULL,
            kind TEXT NOT NULL,
            content TEXT NOT NULL,
            correlation_id TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_agent_messages_ts ON agent_messages (ts DESC);

        CREATE TABLE IF NOT EXISTS mcp_events (
            event_id TEXT PRIMARY KEY,
            ts TEXT NOT NULL,
            event_type TEXT NOT NULL,
            namespace TEXT NOT NULL,
            tool TEXT,
            correlation_id TEXT,
            payload_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE INDEX IF NOT EXISTS idx_mcp_events_ts ON mcp_events (ts DESC);
        """
    )


def main() -> None:
    _backup_primary_if_needed()
    with sqlite3.connect(str(TARGET), timeout=20.0) as dst:
        dst.execute("PRAGMA journal_mode=WAL;")
        dst.execute("PRAGMA synchronous=NORMAL;")
        dst.execute("PRAGMA busy_timeout=15000;")
        for src in OTHER_SOURCES:
            _merge_source(src, dst)
        _ensure_log_tables(dst)
        dst.commit()

        print("\n=== UNIFIED DATABASE TABLE SUMMARY ===")
        print(f"Path: {TARGET} ({TARGET.stat().st_size:,} bytes)")
        all_tables = [
            r[0]
            for r in dst.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        for t in all_tables:
            try:
                cnt = dst.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                print(f"  {t}: {cnt}")
            except Exception as e:
                print(f"  {t}: (error: {e})")


if __name__ == "__main__":
    main()
