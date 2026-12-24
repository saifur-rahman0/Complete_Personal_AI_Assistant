"""Moves, shows and closes windows that are already open."""

from __future__ import annotations

import ctypes
import logging
import re
import sys
import time
from typing import Callable, List, Optional, Set

from contracts.desktop.models import DesktopActionResult, DesktopActionType, WindowOperation
from contracts.execution import VerificationStatus
from windows_agent.actions.gui_grounding import WindowBox, list_visible_windows
from windows_agent.actions.ui_elements import bring_to_front, match_score, user_windows

logger = logging.getLogger("windows_agent.tools.window")

_WINDOW_WAIT_S = 5.0
_CLOSE_WAIT_S = 3.0
_MIN_SCORE = 0.7
_WM_CLOSE = 0x0010
_SHOW_COMMANDS = {WindowOperation.MINIMIZE: 6, WindowOperation.MAXIMIZE: 3, WindowOperation.RESTORE: 9}


_BROWSER_RE = re.compile(r"(?:Google Chrome|Microsoft\W*Edge|Mozilla Firefox|Brave|Opera|Vivaldi)$")


def _is_only_a_page_title(name: str, title: str) -> bool:
    """
    True when a browser window matches just because the page's title contains the words. Closing it would take the
    whole browser along: "cmd" is not "cmd battery report - Google Search - Google Chrome", but "YouTube" is
    "Some song - YouTube - Google Chrome".
    """
    title = title.strip()
    return bool(_BROWSER_RE.search(title)) and all(match_score(name, part) < 1.0 for part in re.split(r"\s[-\u2014\u2013]\s", title))


def _show(hwnd: int, command: int) -> None:
    ctypes.windll.user32.ShowWindow(hwnd, command)


def _ask_to_close(hwnd: int) -> None:
    ctypes.windll.user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)


def _press_win_d() -> None:
    user32 = ctypes.windll.user32
    for key, flags in ((0x5B, 0), (0x44, 0), (0x44, 2), (0x5B, 2)):
        user32.keybd_event(key, 0, flags, 0)


class WindowTools:
    def __init__(
        self,
        *,
        window_provider: Callable[[], List[WindowBox]] = list_visible_windows,
        visible_provider: Callable[[], List[WindowBox]] = user_windows,
        raise_window: Callable[[int], bool] = bring_to_front,
        show_window: Callable[[int, int], None] = _show,
        close_window: Callable[[int], None] = _ask_to_close,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._all_windows = window_provider
        self._visible_windows = visible_provider
        self._raise = raise_window
        self._show = show_window
        self._close = close_window
        self._sleep = sleep

    def open_handles(self) -> Set[int]:
        return {w.hwnd for w in self._visible_windows()}

    def _matching(self, name: str, windows: List[WindowBox]) -> List[WindowBox]:
        scored = [(match_score(name, w.title), w) for w in windows]
        return [w for score, w in sorted(scored, key=lambda pair: -pair[0]) if score >= _MIN_SCORE]

    def wait_for_app_window(self, app_name: str, before: Set[int]) -> Optional[WindowBox]:
        """Waits for the window of an application that was just started, and puts it in front."""
        for _ in range(int(_WINDOW_WAIT_S / 0.25)):
            windows = self._visible_windows()
            new = [w for w in windows if w.hwnd not in before]
            named = self._matching(app_name, new) or self._matching(app_name, windows)
            # An application may title its window differently, so any window that just appeared also counts.
            found = (named or new or [None])[0]
            if found:
                self._raise(found.hwnd)
                return found
            self._sleep(0.25)
        return None

    def control(self, operation: WindowOperation, target: str = "") -> DesktopActionResult:
        if operation == WindowOperation.SHOW_DESKTOP:
            if sys.platform == "win32":
                _press_win_d()
            return self._result(True, "Showed the desktop.")
        matches = self._matching(target, self._all_windows())
        if not matches:
            return self._result(False, f"No open window matches '{target}'.")
        window = matches[0]
        if operation == WindowOperation.FOCUS:
            ok = self._raise(window.hwnd)
            return self._result(ok, f"Brought '{window.title}' to the front." if ok else f"Windows kept '{window.title}' behind.")
        self._show(window.hwnd, _SHOW_COMMANDS[operation])
        return self._result(True, f"Window '{window.title}': {operation.value} done.")

    def close_windows(self, target: str, *, is_protected: Callable[..., bool], also: str = "") -> DesktopActionResult:
        """
        Closes matching windows the way the X button does, so an application can still ask to save work.
        `also` is a second name the application's window may have.
        """
        matches = [
            w for w in self._visible_windows()
            if any(name and match_score(name, w.title) >= _MIN_SCORE and not _is_only_a_page_title(name, w.title) for name in (target, also))
            and not is_protected("", window_title=w.title)
        ]
        matches.sort(key=lambda w: -match_score(target, w.title))
        if not matches:
            return self._result(False, f"No open window matches '{target}'.", DesktopActionType.APP_CLOSE)
        for window in matches:
            self._close(window.hwnd)
        handles = {w.hwnd for w in matches}
        for _ in range(int(_CLOSE_WAIT_S / 0.25)):
            if not handles & self.open_handles():
                return self._result(True, f"Closed '{matches[0].title}'.", DesktopActionType.APP_CLOSE)
            self._sleep(0.25)
        return self._result(
            False,
            f"'{matches[0].title}' is still open. It may be asking whether to save changes.",
            DesktopActionType.APP_CLOSE,
        )

    @staticmethod
    def _result(ok: bool, message: str, action: DesktopActionType = DesktopActionType.WINDOW_CONTROL) -> DesktopActionResult:
        state = VerificationStatus.DONE if ok else VerificationStatus.FAILED
        return DesktopActionResult(
            action=action, status="success" if ok else "failed", message=message, data={"verification_status": state.value}
        )


window_tools = WindowTools()
