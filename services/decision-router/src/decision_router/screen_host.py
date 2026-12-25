"""The voice conversation in which the user can allow, refuse and stop what happens on the screen."""

from __future__ import annotations

from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import dataclass
import threading
from typing import Callable, Iterator, List, Optional

from contracts.desktop.models import ComputerUseAction, ScreenPermission


@dataclass(frozen=True, eq=False)
class ScreenHost:
    permission: Callable[[], ScreenPermission]
    ask: Callable[[ComputerUseAction, str], "Future[bool]"]  # shows Allow and Deny; may be called from any thread
    tell: Callable[[str], None]  # one line about what is being done; may be called from any thread


class ScreenHosts:
    def __init__(self) -> None:
        self._hosts: List[ScreenHost] = []
        self._lock = threading.Lock()

    @contextmanager
    def present(self, host: ScreenHost) -> Iterator[None]:
        with self._lock:
            self._hosts.append(host)
        try:
            yield
        finally:
            with self._lock:
                self._hosts.remove(host)

    def current(self) -> Optional[ScreenHost]:
        """The latest conversation that still runs."""
        with self._lock:
            return self._hosts[-1] if self._hosts else None

    def is_present(self, host: ScreenHost) -> bool:
        with self._lock:
            return host in self._hosts

    def permission(self) -> ScreenPermission:
        host = self.current()
        return host.permission() if host else ScreenPermission()


screen_hosts = ScreenHosts()
