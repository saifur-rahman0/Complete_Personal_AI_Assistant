"""Thread-safe SSE event broker for real-time MCP tool & workflow progress events."""

from __future__ import annotations

import asyncio
from collections import deque
import threading
from typing import Any, Deque, Dict, List, Set

from mcp_core.protocol import MCPStreamEvent


class MCPEventHub:
    def __init__(self, history_size: int = 100) -> None:
        self._lock = threading.RLock()
        self._history: Deque[MCPStreamEvent] = deque(maxlen=history_size)
        self._subscribers: Set[asyncio.Queue[MCPStreamEvent]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def publish(self, event: MCPStreamEvent) -> None:
        with self._lock:
            self._history.append(event)
            subs = list(self._subscribers)
            loop = self._loop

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
