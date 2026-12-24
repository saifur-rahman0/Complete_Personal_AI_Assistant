from datetime import datetime, timezone
import logging
import platform
import threading
import sys
import time
from typing import List, Optional, Tuple

from contracts.desktop.models import SystemTelemetry, WindowInfo

logger = logging.getLogger("windows_agent.tools.telemetry")

_SHORTEST_LOOK_S, _LONGEST_LOOK_S = 0.4, 30.0


_MICROPHONE_USERS = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"


def microphone_in_use() -> bool:
    """True while any program listens. Windows notes for each one when it stopped; 0 means that it has not."""
    if sys.platform != "win32":
        return False
    import winreg

    def listens(path: str) -> bool:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            try:
                if winreg.QueryValueEx(key, "LastUsedTimeStop")[0] == 0:
                    return True
            except OSError:
                pass  # a folder, or a program that never listened
            return any(listens(f"{path}\\{winreg.EnumKey(key, i)}") for i in range(winreg.QueryInfoKey(key)[0]))

    try:
        return listens(_MICROPHONE_USERS)
    except OSError:
        return False


class TelemetryTools:
    """
    Collects system metrics (CPU, RAM, Battery, Open Windows) directly using
    standard library native Windows APIs via ctypes, with safe fallbacks.
    """

    def __init__(self) -> None:
        self.is_windows = platform.system() == "Windows"
        self._cpu_lock = threading.Lock()
        self._cpu_times = (0, 0)
        self._cpu_read_at = -_LONGEST_LOOK_S  # never yet
        self._cpu_percent = 0.0

    @staticmethod
    def _read_cpu_times() -> Tuple[int, int]:
        """Time all processors were idle, and all their time, since the computer started. The kernel's time includes the idle time."""
        import ctypes
        from ctypes import wintypes

        idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            raise OSError("GetSystemTimes failed")
        idle_time, kernel_time, user_time = ((t.dwHighDateTime << 32) + t.dwLowDateTime for t in (idle, kernel, user))
        return idle_time, kernel_time + user_time

    def get_cpu_utilization(self) -> float:
        """
        How busy the processors were since the last call. Windows updates these counters only every 16 ms, so a very short
        look says 0% or 100% by chance. Without a recent call it therefore watches for a moment.
        """
        if not self.is_windows:
            return 15.0  # Synthetic fallback for mock/non-Windows environments
        try:
            with self._cpu_lock:
                now = time.monotonic()
                if not _SHORTEST_LOOK_S <= now - self._cpu_read_at <= _LONGEST_LOOK_S:
                    if now - self._cpu_read_at < _SHORTEST_LOOK_S:
                        return self._cpu_percent  # somebody asked a moment ago
                    self._cpu_times = self._read_cpu_times()
                    time.sleep(_SHORTEST_LOOK_S)
                idle, total = self._read_cpu_times()
                spent = total - self._cpu_times[1]
                if spent > 0:
                    busy = 100.0 * (1 - (idle - self._cpu_times[0]) / spent)
                    self._cpu_percent = max(0.0, min(100.0, round(busy, 1)))
                self._cpu_times, self._cpu_read_at = (idle, total), time.monotonic()
                return self._cpu_percent
        except Exception as e:
            logger.warning(f"Error reading CPU usage: {e}")
            return 0.0

    def get_memory_info(self) -> tuple[float, float]:
        """Returns (memory_used_percent, memory_total_gb)."""
        if not self.is_windows:
            return (45.0, 16.0)

        try:
            import ctypes
            from ctypes import wintypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", wintypes.DWORD),
                    ("dwMemoryLoad", wintypes.DWORD),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            mem = MEMORYSTATUSEX()
            mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
                used_pct = float(mem.dwMemoryLoad)
                total_gb = round(mem.ullTotalPhys / (1024**3), 2)
                return (used_pct, total_gb)
        except Exception as e:
            logger.warning(f"Error reading memory info: {e}")

        return (0.0, 0.0)

    def get_battery_info(self) -> tuple[Optional[int], Optional[bool]]:
        """Returns (battery_percent, is_charging)."""
        if not self.is_windows:
            return (80, True)

        try:
            import ctypes
            from ctypes import wintypes

            class SYSTEM_POWER_STATUS(ctypes.Structure):
                _fields_ = [
                    ("ACLineStatus", wintypes.BYTE),
                    ("BatteryFlag", wintypes.BYTE),
                    ("BatteryLifePercent", wintypes.BYTE),
                    ("SystemStatusFlag", wintypes.BYTE),
                    ("BatteryLifeTime", wintypes.DWORD),
                    ("BatteryFullLifeTime", wintypes.DWORD),
                ]

            sps = SYSTEM_POWER_STATUS()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(sps)):
                pct = None if sps.BatteryLifePercent == 255 else int(sps.BatteryLifePercent)
                charging = True if sps.ACLineStatus == 1 else False
                return (pct, charging)
        except Exception as e:
            logger.warning(f"Error reading battery status: {e}")

        return (None, None)

    def get_open_windows(self) -> List[WindowInfo]:
        """Enumerates visible top-level desktop windows."""
        windows: List[WindowInfo] = []
        if not self.is_windows:
            return [WindowInfo(title="Mock Desktop Window", handle=1001)]

        try:
            import ctypes
            from ctypes import wintypes

            def enum_proc(hwnd, lparam):
                if ctypes.windll.user32.IsWindowVisible(hwnd):
                    length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buff = ctypes.create_unicode_buffer(length + 1)
                        ctypes.windll.user32.GetWindowTextW(hwnd, buff, length + 1)
                        title = buff.value.strip()
                        # Filter out blank or invisible helper windows
                        if title and title not in ("Default IME", "MSCTFIME UI"):
                            windows.append(WindowInfo(title=title, handle=int(hwnd)))
                return True

            EnumProcType = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            ctypes.windll.user32.EnumWindows(EnumProcType(enum_proc), 0)
        except Exception as e:
            logger.warning(f"Error enumerating windows: {e}")

        return windows

    def collect_telemetry(self) -> SystemTelemetry:
        """Assembles full SystemTelemetry snapshot."""
        cpu = self.get_cpu_utilization()
        mem_pct, mem_total = self.get_memory_info()
        battery_pct, is_charging = self.get_battery_info()
        windows = self.get_open_windows()

        return SystemTelemetry(
            cpu_percent=cpu,
            memory_used_percent=mem_pct,
            memory_total_gb=mem_total,
            battery_percent=battery_pct,
            is_charging=is_charging,
            open_windows=windows,
            timestamp=datetime.now(timezone.utc),
        )


telemetry_tools = TelemetryTools()
