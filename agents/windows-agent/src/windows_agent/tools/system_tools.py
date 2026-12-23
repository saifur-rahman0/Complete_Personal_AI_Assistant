"""Opens web addresses and controls sound, playback and power."""

from __future__ import annotations

import ctypes
import os
import subprocess
from typing import Callable, List, Optional
from urllib.parse import urlsplit

from contracts.desktop.models import DesktopActionResult, DesktopActionType, MediaCommand, PowerCommand

_MAX_URL_LENGTH = 2000
_VOLUME_STEPS = 50  # Windows changes the volume by 2% for each key press.
_MEDIA_KEYS = {
    MediaCommand.PLAY_PAUSE: 0xB3,
    MediaCommand.NEXT: 0xB0,
    MediaCommand.PREVIOUS: 0xB1,
    MediaCommand.VOLUME_UP: 0xAF,
    MediaCommand.VOLUME_DOWN: 0xAE,
    MediaCommand.MUTE: 0xAD,
}
_SHUTDOWN_COMMANDS = {
    PowerCommand.SHUTDOWN: ["shutdown.exe", "/s", "/t", "15"],
    PowerCommand.RESTART: ["shutdown.exe", "/r", "/t", "15"],
    PowerCommand.SIGN_OUT: ["shutdown.exe", "/l"],
    PowerCommand.CANCEL_SHUTDOWN: ["shutdown.exe", "/a"],
}
# These end the user's session or work, so the user confirms them first.
POWER_NEEDS_APPROVAL = {PowerCommand.SLEEP, PowerCommand.SIGN_OUT, PowerCommand.RESTART, PowerCommand.SHUTDOWN}


def normalize_web_url(raw: str) -> str:
    """Returns a plain http(s) address, or raises ValueError. Other schemes could start programs."""
    url = (raw or "").strip()
    if url and "://" not in url:
        url = f"https://{url}"
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or not host or (host != "localhost" and "." not in host):
        raise ValueError(f"'{raw}' is not a web address. Give a full one, such as https://www.youtube.com.")
    if parts.username or parts.password or len(url) > _MAX_URL_LENGTH or any(c.isspace() for c in url):
        raise ValueError("This web address is not allowed.")
    return url


def _press(key: int, times: int) -> None:
    for _ in range(times):
        ctypes.windll.user32.keybd_event(key, 0, 0, 0)
        ctypes.windll.user32.keybd_event(key, 0, 2, 0)


def _run(command: List[str]) -> None:
    subprocess.run(command, shell=False, check=True, capture_output=True, timeout=10.0)


class SystemTools:
    def __init__(
        self,
        *,
        open_address: Optional[Callable[[str], None]] = None,
        press_key: Callable[[int, int], None] = _press,
        run: Callable[[List[str]], None] = _run,
    ) -> None:
        self._open_address = open_address or (lambda url: os.startfile(url))
        self._press = press_key
        self._run = run

    def open_url(self, raw_url: str) -> DesktopActionResult:
        url = normalize_web_url(raw_url)
        self._open_address(url)
        return self._done(DesktopActionType.OPEN_URL, f"Opened {url} in the browser.")

    def media(self, command: MediaCommand, level: Optional[int] = None) -> DesktopActionResult:
        if command == MediaCommand.VOLUME_SET:
            if level is None or not 0 <= level <= 100:
                raise ValueError("volume_set needs a level from 0 to 100.")
            self._press(_MEDIA_KEYS[MediaCommand.VOLUME_DOWN], _VOLUME_STEPS)
            self._press(_MEDIA_KEYS[MediaCommand.VOLUME_UP], round(level / 2))
            return self._done(DesktopActionType.MEDIA_CONTROL, f"Set the volume to about {round(level / 2) * 2}%.")
        steps = 5 if command in (MediaCommand.VOLUME_UP, MediaCommand.VOLUME_DOWN) else 1
        self._press(_MEDIA_KEYS[command], steps)
        return self._done(DesktopActionType.MEDIA_CONTROL, f"Sent {command.value.replace('_', ' ')}.")

    def power(self, command: PowerCommand) -> DesktopActionResult:
        if command == PowerCommand.LOCK:
            ctypes.windll.user32.LockWorkStation()
        elif command == PowerCommand.SLEEP:
            ctypes.windll.powrprof.SetSuspendState(0, 0, 0)
        else:
            self._run(_SHUTDOWN_COMMANDS[command])
        delayed = command in (PowerCommand.SHUTDOWN, PowerCommand.RESTART)
        note = " It starts in 15 seconds; say 'cancel shutdown' to stop it." if delayed else ""
        return self._done(DesktopActionType.POWER_CONTROL, f"Done: {command.value.replace('_', ' ')}.{note}")

    @staticmethod
    def _done(action: DesktopActionType, message: str) -> DesktopActionResult:
        return DesktopActionResult(action=action, status="success", message=message)


system_tools = SystemTools()
