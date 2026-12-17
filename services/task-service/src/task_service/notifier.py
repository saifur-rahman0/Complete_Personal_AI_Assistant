import asyncio
import logging
from typing import Optional, Set, Tuple
from fastapi import WebSocket

logger = logging.getLogger("task_service.notifier")


class TaskNotifier:
    """Thread-safe WebSocket notifier waking connected device agents only when tasks arrive."""

    def __init__(self) -> None:
        self._listeners: Set[Tuple[WebSocket, asyncio.AbstractEventLoop]] = set()

    def register(self, websocket: WebSocket, loop: asyncio.AbstractEventLoop) -> None:
        self._listeners.add((websocket, loop))

    def unregister(self, websocket: WebSocket) -> None:
        self._listeners = {(ws, lp) for (ws, lp) in self._listeners if ws is not websocket}

    def notify(self, event_type: str = "task_available", task_id: Optional[str] = None) -> None:
        payload = {"type": event_type, "task_id": task_id}
        for ws, loop in list(self._listeners):
            if loop.is_closed():
                self.unregister(ws)
                continue
            try:
                asyncio.run_coroutine_threadsafe(ws.send_json(payload), loop)
            except Exception as e:
                logger.debug(f"Failed notifying task listener: {e}")


task_notifier = TaskNotifier()
