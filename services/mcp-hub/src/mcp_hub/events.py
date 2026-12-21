"""Thread-safe SSE event broker + persistent SQLite WAL log store for MCP events."""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime
import json
import logging
from pathlib import Path
import sqlite3
import threading
from typing import Any, Deque, Dict, List, Optional, Set

from contracts.db import connect_sqlite_wal, resolve_unified_db_path
from mcp_core.protocol import MCPStreamEvent

logger = logging.getLogger("mcp_hub.events")


class MCPEventHub:
    def __init__(self, history_size: int = 100, db_path: Optional[str | Path] = None) -> None:
        self._lock = threading.RLock()
        self._history: Deque[MCPStreamEvent] = deque(maxlen=history_size)
        self._subscribers: Set[asyncio.Queue[MCPStreamEvent]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._db_path = Path(db_path) if db_path else resolve_unified_db_path()
        self._init_db()
        self._load_recent()

    def _connect(self) -> sqlite3.Connection:
        return connect_sqlite_wal(self._db_path)

    def _init_db(self) -> None:
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS mcp_events (
                        event_id TEXT PRIMARY KEY,
                        ts TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        namespace TEXT NOT NULL,
                        tool TEXT,
                        correlation_id TEXT,
                        payload_json TEXT NOT NULL DEFAULT '{}'
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_mcp_events_ts ON mcp_events (ts DESC)")
        except Exception as e:
            logger.debug("Could not initialize mcp_events table: %s", e)

    def _load_recent(self) -> None:
        try:
            with self._connect() as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute("SELECT * FROM mcp_events ORDER BY ts DESC LIMIT 100").fetchall()
                for r in reversed(rows):
                    self._history.append(
                        MCPStreamEvent(
                            event_id=r["event_id"],
                            ts=datetime.fromisoformat(str(r["ts"]).replace("Z", "+00:00")),
                            event_type=r["event_type"],
                            namespace=r["namespace"],
                            tool=r["tool"],
                            correlation_id=r["correlation_id"],
                            payload=json.loads(r["payload_json"] or "{}"),
                        )
                    )
        except Exception as e:
            logger.debug("Could not load historical mcp_events: %s", e)

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def publish(self, event: MCPStreamEvent) -> None:
        with self._lock:
            self._history.append(event)
            subs = list(self._subscribers)
            loop = self._loop
            try:
                with self._connect() as conn:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO mcp_events
                        (event_id, ts, event_type, namespace, tool, correlation_id, payload_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            event.event_id,
                            event.ts.isoformat(),
                            event.event_type,
                            event.namespace,
                            event.tool,
                            event.correlation_id,
                            json.dumps(event.payload or {}, ensure_ascii=False),
                        ),
                    )
            except Exception as e:
                logger.debug("Could not persist mcp_event: %s", e)

        if not subs:
            return
        for q in subs:
            if loop is not None and not loop.is_closed():
                try:
                    loop.call_soon_threadsafe(self._safe_put, q, event)
                except RuntimeError:
                    pass
            else:
                self._safe_put(q, event)

    @staticmethod
    def _safe_put(q: asyncio.Queue[MCPStreamEvent], event: MCPStreamEvent) -> None:
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            pass

    def subscribe(self) -> asyncio.Queue[MCPStreamEvent]:
        q: asyncio.Queue[MCPStreamEvent] = asyncio.Queue(maxsize=128)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[MCPStreamEvent]) -> None:
        with self._lock:
            self._subscribers.discard(q)

    def recent(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._history)[-max(1, min(limit, 100)) :]
        return [e.model_dump(mode="json") for e in items]


mcp_event_hub = MCPEventHub()
