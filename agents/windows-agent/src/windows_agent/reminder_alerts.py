"""Shows a Windows notification when a reminder is due, also while the assistant's own window is closed or hidden."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import sys
import time
from typing import Any, Callable, Dict, List, Set, Tuple

import httpx

from core_security.http_tls import shared_ssl_context
from windows_agent.actions.gui_grounding import list_visible_windows
from windows_agent.actions.ui_elements import foreground_window, is_assistant_window
from windows_agent.config import settings

logger = logging.getLogger("windows_agent.reminder_alerts")

_NIM_ADD, _NIM_DELETE = 0, 2
_NIF_ICON, _NIF_TIP, _NIF_INFO = 0x2, 0x4, 0x10
_NIIF_INFO = 0x1
_HWND_MESSAGE = -3
_IDI_INFORMATION = 32516
_VISIBLE_S = 12.0  # removing the icon earlier would also remove the notification


class _NotifyIconData(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", wintypes.HICON),
    ]


def show_notification(title: str, text: str) -> bool:
    """Shows one notification with the normal Windows sound and waits until it is gone."""
    if sys.platform != "win32":
        return False
    user32, shell32 = ctypes.WinDLL("user32"), ctypes.WinDLL("shell32")
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.LoadIconW.restype = wintypes.HICON
    user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPVOID]
    owner = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, _HWND_MESSAGE, None, None, None)
    data = _NotifyIconData(
        cbSize=ctypes.sizeof(_NotifyIconData),
        hWnd=owner,
        uID=1,
        uFlags=_NIF_ICON | _NIF_TIP | _NIF_INFO,
        hIcon=user32.LoadIconW(None, _IDI_INFORMATION),
        szTip="Jarvis reminder",
        szInfo=text[:255],
        szInfoTitle=title[:63],
        dwInfoFlags=_NIIF_INFO,
    )
    try:
        shown = bool(shell32.Shell_NotifyIconW(_NIM_ADD, ctypes.byref(data)))
        if shown:
            time.sleep(_VISIBLE_S)
            shell32.Shell_NotifyIconW(_NIM_DELETE, ctypes.byref(data))
        return shown
    finally:
        user32.DestroyWindow(owner)


def _due_reminders() -> List[Dict[str, Any]]:
    base = settings.AUTOMATION_SERVICE_URL.rstrip("/")
    with httpx.Client(verify=shared_ssl_context(), timeout=4.0, trust_env=False) as client:
        response = client.get(f"{base}/api/v1/reminders", params={"status": "due"})
        response.raise_for_status()
        return response.json()["items"]


def _user_is_in_the_app() -> bool:
    front = foreground_window()
    return any(w.hwnd == front and is_assistant_window(w.title) for w in list_visible_windows())


class ReminderAlerts:
    def __init__(
        self,
        fetch: Callable[[], List[Dict[str, Any]]] = _due_reminders,
        notify: Callable[[str, str], bool] = show_notification,
        app_in_front: Callable[[], bool] = _user_is_in_the_app,
    ) -> None:
        self._fetch = fetch
        self._notify = notify
        self._app_in_front = app_in_front
        self._announced: Set[Tuple[str, str]] = set()

    def tick(self) -> int:
        """Announces every due reminder once per ringing. The app shows its own alert while the user is in it."""
        due = [r for r in self._fetch() if r.get("target_device") in ("windows", "any", None)]
        fresh = [r for r in due if (r["id"], r["trigger_at"]) not in self._announced]
        self._announced = {(r["id"], r["trigger_at"]) for r in due}
        if not fresh or self._app_in_front():
            return 0
        text = fresh[0]["title"] if len(fresh) == 1 else "\n".join(f"• {r['title']}" for r in fresh)
        shown = self._notify("Reminder" if len(fresh) == 1 else f"{len(fresh)} reminders", text)
        if not shown:
            logger.warning("Windows did not show the notification for %d reminder(s).", len(fresh))
        return len(fresh)


reminder_alerts = ReminderAlerts()
