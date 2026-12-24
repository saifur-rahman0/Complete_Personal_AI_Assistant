"""Opens web addresses and controls sound, playback and power."""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
from typing import Callable, List, Optional
from urllib.parse import urlsplit

from contracts.desktop.models import DesktopActionResult, DesktopActionType, MediaCommand, PowerCommand
from windows_agent.actions import ui_elements
from windows_agent.tools import youtube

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


# Sites that stay open all day. A second tab of them is never wanted, and WhatsApp even refuses to work in two.
_SINGLE_TAB_SITES = {
    "web.whatsapp.com": r"(?:\(\d+\) )?WhatsApp(?: Business| Web)?",
    "www.messenger.com": r"(?:\(\d+\) )?Messenger(?: \| .*)?",
    "web.telegram.org": r"(?:\(\d+\) )?Telegram(?: Web)?",
    "www.facebook.com": r"(?:\(\d+\) )?Facebook",
    "mail.google.com": r".* - Gmail",
}
_TAB_STATE = r"(?: - .*(?:memory|muted|audio).*)?"  # what Chrome adds to the name of a tab


def _open_tab_of(url: str) -> Optional[str]:
    """Shows the open tab of a site when its start page is wanted, and returns the name of the tab."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    title = _SINGLE_TAB_SITES.get(host) or _SINGLE_TAB_SITES.get(f"www.{host}")
    if not title or parts.path.strip("/") or parts.query:
        return None
    pattern = re.compile(title + _TAB_STATE, re.IGNORECASE)
    return ui_elements.show_tab(lambda name: 1.0 if pattern.fullmatch(name.strip()) else 0.0)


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
        find_open_tab: Optional[Callable[[str], Optional[str]]] = None,
        find_video: Callable[[str], Optional[youtube.Video]] = youtube.find_video,
        wait_until_it_plays: Callable[[str], bool] = youtube.wait_until_it_plays,
    ) -> None:
        # With an injected opener nothing on the real desktop is looked at.
        self._find_open_tab = find_open_tab or (_open_tab_of if open_address is None else (lambda _url: None))
        self._open_address = open_address or (lambda url: os.startfile(url))
        self._press = press_key
        self._run = run
        self._find_video = find_video
        self._wait_until_it_plays = wait_until_it_plays

    def open_url(self, raw_url: str) -> DesktopActionResult:
        url = normalize_web_url(raw_url)
        if tab := self._find_open_tab(url):
            return self._done(DesktopActionType.OPEN_URL, f"'{tab}' was open already, so I switched to that tab.")
        self._open_address(url)
        return self._done(DesktopActionType.OPEN_URL, f"Opened {url} in the browser.")

    def play_video(self, words: str) -> DesktopActionResult:
        """Says that something plays only when the player shows it."""
        words = " ".join(words.split())[:200]
        if not words:
            raise ValueError("Say what to play: the name of a song, video or singer.")
        video = self._find_video(words)
        if video is None:
            self._open_address(youtube.results_url(words))
            message = f"NOTHING plays yet. Only the YouTube results for '{words}' are open; click the title that fits."
        else:
            self._open_address(video.url)
            plays = self._wait_until_it_plays(video.title)
            message = f"'{video.title}' is playing on YouTube." if plays else (
                f"Opened '{video.title}' on YouTube, but it does NOT play yet. Look at the page and press play."
            )
        return self._done(DesktopActionType.PLAY_VIDEO, message)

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
