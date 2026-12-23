from datetime import datetime, timezone
import logging
from pathlib import Path
import platform
import time
from typing import Optional
import httpx
from core_security.http_tls import shared_ssl_context

from contracts.companion import DeviceActivitySnapshot
from windows_agent.config import settings
from windows_agent.tools.telemetry_tools import telemetry_tools

logger = logging.getLogger("windows_agent.activity")


def _categorize_window(title: str) -> str:
    low = (title or "").lower()
    if any(k in low for k in ("visual studio code", "vs code", "vscode", "pycharm", "intellij", "terminal", "powershell", "cmd", "antigravity", "claude")):
        return "coding"
    if any(k in low for k in ("chrome", "edge", "firefox", "brave", "opera")):
        return "browser"
    if any(k in low for k in ("word", "excel", "powerpoint", "pdf", "notion", "obsidian", "notepad")):
        return "documents"
    if any(k in low for k in ("vlc", "youtube", "spotify", "netflix", "media")):
        return "media"
    if any(k in low for k in ("teams", "zoom", "meet", "slack", "discord", "whatsapp")):
        return "communication"
    return "general"


class DeviceActivityMonitor:
    """
    Lightweight local workstation activity & condition observer.
    Reads native Windows idle/foreground state without keylogging or storing raw frames,
    and triggers proactive companion evaluation only when conditions cross thresholds.
    """

    def __init__(self) -> None:
        self._continuous_active_minutes: float = 0.0
        self._last_tick_at: float = time.monotonic()
        self._last_checkin_at: Optional[float] = None
        self._last_snapshot_push: float = 0.0
        self._high_cpu_streak: int = 0
        self._reason_last_alert: dict[str, float] = {}

    @staticmethod
    def get_idle_seconds() -> float:
        if platform.system() != "Windows":
            return 0.0
        try:
            import ctypes
            from ctypes import wintypes

            class LASTINPUTINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

            lii = LASTINPUTINFO()
            lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
            if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
                tick_count = ctypes.windll.kernel32.GetTickCount()
                millis = (tick_count - lii.dwTime) & 0xFFFFFFFF
                return round(millis / 1000.0, 1)
        except Exception:
            pass
        return 0.0

    @staticmethod
    def get_foreground_window_title() -> str:
        if platform.system() != "Windows":
            return "VS Code - personal_AI_assistant"
        try:
            import ctypes

            hwnd = ctypes.windll.user32.GetForegroundWindow()
            if hwnd:
                length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buff = ctypes.create_unicode_buffer(length + 1)
                    ctypes.windll.user32.GetWindowTextW(hwnd, buff, length + 1)
                    return buff.value.strip()
        except Exception:
            pass
        return ""

    @staticmethod
    def _count_downloads_files() -> int:
        try:
            dl = Path.home() / "Downloads"
            if dl.exists() and dl.is_dir():
                return sum(1 for _ in dl.iterdir())
        except Exception:
            pass
        return 0

    def sample(self) -> DeviceActivitySnapshot:
        now_mono = time.monotonic()
        elapsed_min = max(0.0, (now_mono - self._last_tick_at) / 60.0)
        self._last_tick_at = now_mono

        idle_sec = self.get_idle_seconds()
        if idle_sec >= 300.0:
            self._continuous_active_minutes = 0.0
        else:
            self._continuous_active_minutes += min(elapsed_min, 5.0)

        fg_title = self.get_foreground_window_title()
        cpu = telemetry_tools.get_cpu_utilization()
        ram_pct, _ = telemetry_tools.get_memory_info()
        battery_pct, is_charging = telemetry_tools.get_battery_info()

        return DeviceActivitySnapshot(
            device_id=settings.DEVICE_ID,
            active_window_title=fg_title,
            active_app_category=_categorize_window(fg_title),
            continuous_active_minutes=round(self._continuous_active_minutes, 1),
            idle_seconds=idle_sec,
            cpu_percent=cpu,
            ram_percent=ram_pct,
            battery_percent=battery_pct,
            is_charging=is_charging,
            downloads_file_count=self._count_downloads_files(),
            camera_enabled=False,
            captured_at=datetime.now(timezone.utc),
        )

    def tick(self) -> Optional[DeviceActivitySnapshot]:
        """Samples activity, pushes latest snapshot to Gateway, and evaluates proactive speech if thresholds cross."""
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.ROUTER_SERVICE_URL, timeout=3.0) as client:
                char_res = client.get("/api/v1/router/character")
                char_cfg = char_res.json() if char_res.status_code == 200 else {}
        except Exception:
            char_cfg = {}

        if char_cfg.get("awareness_enabled") is False:
            return None

        snap = self.sample()
        now_mono = time.monotonic()
        if now_mono - self._last_snapshot_push >= 15.0:
            self._last_snapshot_push = now_mono
            try:
                with httpx.Client(verify=shared_ssl_context(), base_url=settings.GATEWAY_URL, timeout=2.5) as g_client:
                    g_client.post("/api/v1/activity/snapshot", json=snap.model_dump(mode="json"))
            except Exception:
                pass

        if char_cfg.get("proactive_enabled") is False:
            return snap

        long_hrs = float(char_cfg.get("long_session_alert_hours", 3.0))
        low_bat = int(char_cfg.get("low_battery_threshold", 20))
        high_cpu = float(char_cfg.get("high_cpu_threshold", 85.0))

        if snap.cpu_percent >= high_cpu:
            self._high_cpu_streak += 1
        elif snap.cpu_percent < 70.0:
            self._high_cpu_streak = 0

        due_reasons: list[tuple[str, float]] = []
        if snap.continuous_active_minutes >= long_hrs * 60.0:
            due_reasons.append(("long_session", 3600.0))
        if snap.battery_percent is not None and not snap.is_charging and snap.battery_percent <= low_bat:
            due_reasons.append(("low_battery", 1800.0))
        if self._high_cpu_streak >= 3:
            due_reasons.append(("high_cpu", 3600.0))

        ready_reasons = [
            name for name, cd in due_reasons
            if (now_mono - self._reason_last_alert.get(name, -1e9)) >= cd
        ]
        if not ready_reasons:
            return snap

        mins_ago = (now_mono - self._last_checkin_at) / 60.0 if self._last_checkin_at is not None else None
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.ROUTER_SERVICE_URL, timeout=8.0) as r_client:
                res = r_client.post(
                    "/api/v1/router/proactive/evaluate",
                    json={
                        "snapshot": snap.model_dump(mode="json"),
                        "reason": "device_condition",
                        "recent_checkin_minutes_ago": mins_ago,
                    },
                )
                if res.status_code == 200 and res.json().get("triggered"):
                    self._last_checkin_at = now_mono
                    for name in ready_reasons:
                        self._reason_last_alert[name] = now_mono
        except Exception as e:
            logger.debug("Proactive evaluate failed: %s", e)

        return snap


activity_monitor = DeviceActivityMonitor()
