"""Knows whether a voice conversation is running, so that other parts do not say the same thing a second time."""

from __future__ import annotations

from contextlib import contextmanager
import threading
from typing import Iterator


class LiveSessions:
    def __init__(self) -> None:
        self._count = 0
        self._lock = threading.Lock()

    @contextmanager
    def running(self) -> Iterator[None]:
        with self._lock:
            self._count += 1
        try:
            yield
        finally:
            with self._lock:
                self._count -= 1

    @property
    def any_active(self) -> bool:
        with self._lock:
            return self._count > 0


live_sessions = LiveSessions()
