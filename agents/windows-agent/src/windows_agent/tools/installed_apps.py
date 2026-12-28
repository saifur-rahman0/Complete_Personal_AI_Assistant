"""The applications in this PC's Start menu, found by the name a person would say."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import re
import subprocess
import threading
import time
from typing import Callable, List, Optional

from windows_agent.actions.ui_elements import match_score

logger = logging.getLogger("windows_agent.tools.installed_apps")

_CACHE_SECONDS = 600.0
_RETRY_SECONDS = 60.0
_MIN_SCORE = 0.7
# Fixed command: nothing from a request is ever added to it.
_LIST_COMMAND = [
    "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress",
]
_NEVER_OPEN = re.compile(r"\b(?:uninstall\w*|remove|repair|readme|release notes|documentation)\b", re.IGNORECASE)


@dataclass(frozen=True)
class InstalledApp:
    name: str
    app_id: str


def _read_start_menu() -> List[InstalledApp]:
    result = subprocess.run(
        _LIST_COMMAND,
        capture_output=True,
        timeout=20.0,
        shell=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    rows = json.loads(result.stdout.decode("utf-8-sig") or "[]")
    rows = rows if isinstance(rows, list) else [rows]
    return [InstalledApp(str(r["Name"]), str(r["AppID"])) for r in rows if r.get("Name") and r.get("AppID")]


class InstalledAppCatalog:
    def __init__(self, reader: Callable[[], List[InstalledApp]] = _read_start_menu) -> None:
        self._reader = reader
        self._lock = threading.Lock()
        self._apps: List[InstalledApp] = []
        self._read_at: Optional[float] = None
        self._failed_at: Optional[float] = None

    def _load(self, *, refresh: bool = False) -> List[InstalledApp]:
        with self._lock:
            now = time.monotonic()
            if self._failed_at is not None and now - self._failed_at < _RETRY_SECONDS:
                return self._apps
            if refresh or self._read_at is None or now - self._read_at > _CACHE_SECONDS:
                try:
                    self._apps = self._reader()
                    self._read_at = time.monotonic()
                    self._failed_at = None
                except (OSError, subprocess.SubprocessError, ValueError) as e:
                    self._failed_at = time.monotonic()
                    logger.warning("Could not read the installed applications: %s", e)
            return self._apps

    @staticmethod
    def _best(name: str, apps: List[InstalledApp]) -> Optional[InstalledApp]:
        openable = [a for a in apps if not _NEVER_OPEN.search(a.name) and not a.app_id.lower().startswith("http")]
        # Between equally good matches the shortest name is the application itself ("Word" before "Word Help").
        ranked = sorted(openable, key=lambda a: (-match_score(name, a.name), len(a.name)))
        return ranked[0] if ranked and match_score(name, ranked[0].name) >= _MIN_SCORE else None

    def find(self, name: str) -> InstalledApp:
        """Returns the installed application with this name, or raises ValueError with similar names."""
        cached = self._read_at is not None
        app = self._best(name, self._load())
        if app is None and cached:
            app = self._best(name, self._load(refresh=True))  # it may have been installed since the last look
        if app is None:
            similar = sorted(self._apps, key=lambda a: -match_score(name, a.name))
            hints = [a.name for a in similar if match_score(name, a.name) > 0][:4]
            raise ValueError(
                f"No installed application is called '{name}'." + (f" Similar names: {', '.join(hints)}." if hints else "")
            )
        return app


installed_apps = InstalledAppCatalog()
