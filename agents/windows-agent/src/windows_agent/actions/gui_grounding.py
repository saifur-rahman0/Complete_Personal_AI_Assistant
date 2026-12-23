"""Cross-platform safe GUI Grounding module (Roamies / Mark-LVIII synthesis)."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass, field
from datetime import datetime, timezone
import importlib.util
import logging
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("windows_agent.gui_grounding")


@dataclass
class WindowBox:
    hwnd: int
    title: str
    left: int
    top: int
    right: int
    bottom: int
    is_foreground: bool = False

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    @property
    def center(self) -> Tuple[int, int]:
        return (self.left + self.width // 2, self.top + self.height // 2)

    def to_dict(self) -> Dict[str, Any]:
        cx, cy = self.center
        return {
            "hwnd": self.hwnd,
            "title": self.title,
            "left": self.left,
            "top": self.top,
            "right": self.right,
            "bottom": self.bottom,
            "width": self.width,
            "height": self.height,
            "center_x": cx,
            "center_y": cy,
            "is_foreground": self.is_foreground,
        }


@dataclass
class GroundingResult:
    found: bool
    query: str
    confidence: float
    target: Optional[WindowBox] = None
    reason: str = ""
    candidates: List[WindowBox] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "found": self.found,
            "query": self.query,
            "confidence": round(self.confidence, 3),
            "target": self.target.to_dict() if self.target else None,
            "reason": self.reason,
            "candidates": [c.to_dict() for c in self.candidates[:5]],
        }


def ensure_dpi_aware() -> None:
    """
    Makes this process see physical pixels. Otherwise a scaled display reports a smaller size (1536x864 instead
    of 1920x1080) until some library changes it, and clicks land in the wrong place.
    """
    if sys.platform != "win32":
        return
    try:
        per_monitor_v2 = ctypes.c_void_p(-4)
        ctypes.windll.user32.SetProcessDpiAwarenessContext(per_monitor_v2)
    except Exception as e:
        logger.debug("Could not set DPI awareness: %s", e)


ensure_dpi_aware()


def get_primary_screen_size() -> Tuple[int, int]:
    if sys.platform == "win32":
        try:
            user32 = ctypes.windll.user32
            return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
        except Exception:
            pass
    return (1920, 1080)


def list_visible_windows(max_windows: int = 80) -> List[WindowBox]:
    """Enumerates titled visible desktop windows with screen bounding boxes."""
    if sys.platform != "win32":
        return []
    results: List[WindowBox] = []
    try:
        user32 = ctypes.windll.user32
        fg_hwnd = int(user32.GetForegroundWindow() or 0)

        class _RECT(ctypes.Structure):
            _fields_ = [
                ("left", ctypes.c_long),
                ("top", ctypes.c_long),
                ("right", ctypes.c_long),
                ("bottom", ctypes.c_long),
            ]

        enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _callback(hwnd: int, _lparam: int) -> bool:
            if len(results) >= max_windows:
                return False
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = (buf.value or "").strip()
            if not title:
                return True
            rect = _RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w <= 20 or h <= 20:
                return True
            results.append(
                WindowBox(
                    hwnd=int(hwnd),
                    title=title,
                    left=int(rect.left),
                    top=int(rect.top),
                    right=int(rect.right),
                    bottom=int(rect.bottom),
                    is_foreground=(int(hwnd) == fg_hwnd),
                )
            )
            return True

        user32.EnumWindows(enum_proc(_callback), 0)
    except Exception as e:
        logger.debug("Window enumeration failed: %s", e)
    return results


def capture_screen_snapshot(save_path: Optional[Path] = None) -> Dict[str, Any]:
    """
    Captures lightweight screen grounding metadata and optionally writes a PNG
    screenshot if `PIL.ImageGrab` or `mss` is installed (zero hard dependencies).
    """
    width, height = get_primary_screen_size()
    windows = list_visible_windows()
    fg = next((w for w in windows if w.is_foreground), None)
    captured_file: Optional[str] = None
    backend = "win32_metadata_only"

    if save_path is not None:
        out_path = Path(save_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if importlib.util.find_spec("mss") is not None:
            try:
                import mss
                import mss.tools

                with mss.mss() as sct:
                    shot = sct.grab(sct.monitors[1])
                    mss.tools.to_png(shot.rgb, shot.size, output=str(out_path))
                captured_file = str(out_path)
                backend = "mss"
            except Exception as e:
                logger.debug("mss capture failed: %s", e)
        elif importlib.util.find_spec("PIL") is not None:
            try:
                from PIL import ImageGrab

                img = ImageGrab.grab()
                img.save(str(out_path))
                captured_file = str(out_path)
                backend = "pillow"
            except Exception as e:
                logger.debug("PIL ImageGrab failed: %s", e)

    return {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "screen_width": width,
        "screen_height": height,
        "backend": backend,
        "screenshot_path": captured_file,
        "foreground_window": fg.to_dict() if fg else None,
        "visible_window_count": len(windows),
        "windows": [w.to_dict() for w in windows[:25]],
    }


def ground_target(query: str, *, windows: Optional[List[WindowBox]] = None) -> GroundingResult:
    """Matches a natural-language UI/window query against visible window titles."""
    cleaned = " ".join((query or "").lower().split()).strip()
    if not cleaned:
        return GroundingResult(found=False, query=query, confidence=0.0, reason="empty_query")

    pool = windows if windows is not None else list_visible_windows()
    if not pool:
        return GroundingResult(found=False, query=query, confidence=0.0, reason="no_visible_windows")

    q_tokens = set(cleaned.split())
    scored: List[Tuple[float, WindowBox]] = []
    for win in pool:
        title_low = win.title.lower()
        score = 0.0
        if cleaned == title_low:
            score = 1.0
        elif cleaned in title_low:
            score = 0.88
        else:
            t_tokens = set(title_low.replace("-", " ").replace("_", " ").split())
            overlap = len(q_tokens & t_tokens)
            if overlap > 0:
                score = min(0.8, 0.35 + 0.45 * (overlap / max(1, len(q_tokens))))
        if win.is_foreground and score > 0:
            score = min(1.0, score + 0.05)
        if score > 0:
            scored.append((score, win))

    if not scored:
        return GroundingResult(found=False, query=query, confidence=0.0, reason="no_match")

    scored.sort(key=lambda pair: pair[0], reverse=True)
    best_score, best_win = scored[0]
    return GroundingResult(
        found=True,
        query=query,
        confidence=best_score,
        target=best_win,
        reason="matched_window_title",
        candidates=[w for _, w in scored[:5]],
    )


def focus_or_click_grounded(
    query: str,
    *,
    dry_run: bool = True,
    windows: Optional[List[WindowBox]] = None,
    confirm_granted: bool = False,
) -> Dict[str, Any]:
    """
    Safe GUI grounding action:
    - `dry_run=True` (default): returns exact bounding box & center point without moving cursor.
    - Live click requires `dry_run=False` AND `confirm_granted=True`.
    """
    result = ground_target(query, windows=windows)
    if not result.found or not result.target:
        return {"executed": False, "dry_run": dry_run, "status": "not_found", **result.to_dict()}

    cx, cy = result.target.center
    if dry_run:
        return {
            "executed": False,
            "dry_run": True,
            "status": "grounded_preview",
            "planned_click": {"x": cx, "y": cy},
            **result.to_dict(),
        }

    if not confirm_granted:
        return {
            "executed": False,
            "dry_run": False,
            "status": "confirmation_required",
            "planned_click": {"x": cx, "y": cy},
            **result.to_dict(),
        }

    if sys.platform != "win32":
        return {"executed": False, "dry_run": False, "status": "unsupported_platform", **result.to_dict()}

    try:
        user32 = ctypes.windll.user32
        user32.SetForegroundWindow(result.target.hwnd)
        return {
            "executed": True,
            "dry_run": False,
            "status": "focused",
            "focused_window": result.target.title,
            "target_point": {"x": cx, "y": cy},
            **result.to_dict(),
        }
    except Exception as e:
        return {
            "executed": False,
            "dry_run": False,
            "status": "failed",
            "error": str(e),
            **result.to_dict(),
        }
