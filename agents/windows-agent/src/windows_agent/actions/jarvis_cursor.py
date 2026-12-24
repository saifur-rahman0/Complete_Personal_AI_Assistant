"""
A second mouse pointer on the screen that shows where Jarvis is working, apart from the user's own pointer.

It is only a picture: clicks go through it, it never takes the focus, and it disappears a moment after the last action.
The window exists only while it is visible, so a process that does nothing on the screen has none.
"""

from __future__ import annotations

import ctypes
from functools import lru_cache
import logging
import math
import sys
import threading
import time
from typing import Any, Optional, Tuple

logger = logging.getLogger("windows_agent.jarvis_cursor")

_STAY_S = 3.0
_FADE_S = 0.35
_GLIDE_S = (0.12, 0.45)  # shortest and longest way to the target
_PIXELS_PER_S = 2600.0
_RIPPLE_S = 0.45
_FRAME_S = 1 / 60
_WIDTH, _HEIGHT, _TIP = 260, 96, 34  # at 100% scaling; the tip of the arrow is at (_TIP, _TIP)
_ARROW = ((0, 0), (0, 21), (5.2, 16.4), (9, 24.6), (12.8, 23), (9.2, 15), (16, 14.6))
_TEAL, _DARK = (45, 226, 201), (4, 26, 30)
_FINE = 3  # drawn larger and then made smaller, for smooth edges


def glide_seconds(start: Tuple[int, int], end: Tuple[int, int]) -> float:
    return min(_GLIDE_S[1], max(_GLIDE_S[0], math.dist(start, end) / _PIXELS_PER_S))


def between(start: Tuple[int, int], end: Tuple[int, int], part: float) -> Tuple[int, int]:
    """Where the pointer is after `part` (0 to 1) of the way: quick at first, gentle at the end."""
    done = 1 - (1 - min(1.0, max(0.0, part))) ** 3
    return round(start[0] + (end[0] - start[0]) * done), round(start[1] + (end[1] - start[1]) * done)


@lru_cache(maxsize=32)
def _pointer(label: str, scale: float) -> Any:
    """The arrow with its name tag, without the ring of a click."""
    from PIL import Image, ImageDraw, ImageFont

    size = scale * _FINE
    image = Image.new("RGBA", (round(_WIDTH * size), round(_HEIGHT * size)))
    draw = ImageDraw.Draw(image)
    points = [((_TIP + x) * size, (_TIP + y) * size) for x, y in _ARROW]
    draw.polygon(points, fill=_TEAL)
    draw.line([*points, points[0], points[1]], fill=_DARK, width=round(1.6 * size), joint="curve")
    try:
        font: Any = ImageFont.truetype("segoeuib.ttf", round(12 * size))
    except OSError:
        font = ImageFont.load_default(round(12 * size))
    left, top = (_TIP + 17) * size, (_TIP + 19) * size
    width = min(draw.textlength(label, font=font), (_WIDTH - _TIP - 34) * size)
    draw.rounded_rectangle((left, top, left + width + 16 * size, top + 20 * size), radius=10 * size, fill=(*_DARK, 235), outline=_TEAL, width=round(size))
    draw.text((left + 8 * size, top + 10 * size), label, font=font, fill=_TEAL, anchor="lm")
    return image.resize((round(_WIDTH * scale), round(_HEIGHT * scale)), Image.Resampling.LANCZOS)


def draw_pointer(label: str, scale: float = 1.0, ripple: Optional[float] = None, opacity: float = 1.0) -> Any:
    """One picture of the pointer. `ripple` is how far (0 to 1) the ring of a click has spread."""
    from PIL import Image, ImageDraw

    image = _pointer(label, scale).copy()
    if ripple is not None:
        ring = Image.new("RGBA", image.size)
        radius, centre = (6 + 22 * ripple) * scale, _TIP * scale
        ImageDraw.Draw(ring).ellipse(
            (centre - radius, centre - radius, centre + radius, centre + radius),
            outline=(*_TEAL, round(230 * (1 - ripple))), width=max(2, round(3 * scale)),
        )
        image = Image.alpha_composite(ring, image)
    if opacity < 1:
        image.putalpha(image.getchannel("A").point(lambda a: round(a * opacity)))
    return image


class JarvisCursor:
    """Used from any thread. Nothing here may ever break the action it accompanies."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._arrived = threading.Event()
        self._hidden = threading.Event()
        self._hidden.set()
        self._at: Optional[Tuple[int, int]] = None
        self._goal: Optional[Tuple[int, int]] = None
        self._label = ""
        self._ripple_from = 0.0
        self._last_used = 0.0
        self._hide_now = False

    def show(self, x: int, y: int, label: str = "Jarvis", *, wait: bool = True) -> None:
        """Glides to a point. With `wait` it returns when the pointer is there, so that the click fits the picture."""
        if sys.platform != "win32":
            return
        with self._lock:
            self._goal, self._label, self._last_used, self._hide_now = (int(x), int(y)), label, time.monotonic(), False
            self._arrived.clear()
            if self._thread is None or not self._thread.is_alive():
                self._hidden.clear()
                self._thread = threading.Thread(target=self._run, name="jarvis-cursor", daemon=True)
                self._thread.start()
        if wait:
            self._arrived.wait(_GLIDE_S[1] + 0.35)

    def tell(self, label: str) -> None:
        """Changes the name tag, for example while typing. Shows nothing by itself."""
        with self._lock:
            self._label, self._last_used = label, time.monotonic()

    def click(self) -> None:
        """Spreads a ring around the tip."""
        with self._lock:
            self._ripple_from = self._last_used = time.monotonic()

    def hide(self) -> None:
        """Takes it off the screen at once, for example before a picture of the screen is taken."""
        self._hide_now = True
        self._hidden.wait(0.3)

    def _run(self) -> None:
        window = None
        try:
            window = _Window()
            self._animate(window)
        except Exception as e:
            logger.info("The pointer of Jarvis cannot be shown: %s", e)
        finally:
            if window:
                window.close()
            self._arrived.set()
            self._hidden.set()

    def _animate(self, window: "_Window") -> None:
        start = self._at or window.mouse()
        self._at, target, began, drawn = start, None, 0.0, None
        while True:
            now = time.monotonic()
            with self._lock:
                goal, label, ripple_from = self._goal or start, self._label, self._ripple_from
                idle = now - self._last_used
                if self._hide_now or idle > _STAY_S + _FADE_S:
                    self._thread = None
                    return
            if goal != target:
                start, target, began = self._at or goal, goal, now
            part = (now - began) / glide_seconds(start, target)
            self._at = between(start, target, part)
            ripple = (now - ripple_from) / _RIPPLE_S
            opacity = 1.0 if idle <= _STAY_S else max(0.0, 1 - (idle - _STAY_S) / _FADE_S)
            frame = (self._at, label, round(ripple, 2) if ripple < 1 else None, round(opacity, 2))
            if frame != drawn:
                window.draw(*frame)
                drawn = frame
            if part >= 1:
                self._arrived.set()
            window.pump()
            time.sleep(_FRAME_S if part < 1 or ripple < 1 or opacity < 1 else 0.03)


class _Window:
    """A transparent window on top of everything that lets every click through."""

    def __init__(self) -> None:
        from ctypes import wintypes

        self._types = wintypes
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        self._declare()
        self._user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # real pixels on every monitor
        # layered | transparent | topmost | not in the taskbar | never active
        style = 0x00080000 | 0x00000020 | 0x00000008 | 0x00000080 | 0x08000000
        self._hwnd = self._user32.CreateWindowExW(style, "Static", None, 0x80000000, 0, 0, 1, 1, None, None, None, None)
        if not self._hwnd:
            raise OSError(ctypes.get_last_error(), "no window")
        self._visible = False

    def _declare(self) -> None:
        w, user32, gdi32 = self._types, self._user32, self._gdi32
        user32.CreateWindowExW.restype = w.HWND
        user32.CreateWindowExW.argtypes = [
            w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID,
        ]
        user32.DestroyWindow.argtypes = [w.HWND]
        user32.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
        user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        user32.MonitorFromPoint.argtypes = [w.POINT, w.DWORD]
        user32.MonitorFromPoint.restype = w.HMONITOR
        user32.GetDC.argtypes, user32.GetDC.restype = [w.HWND], w.HDC
        user32.ReleaseDC.argtypes = [w.HWND, w.HDC]
        user32.UpdateLayeredWindow.argtypes = [
            w.HWND, w.HDC, ctypes.c_void_p, ctypes.c_void_p, w.HDC, ctypes.c_void_p, w.COLORREF, ctypes.c_void_p, w.DWORD,
        ]
        gdi32.CreateCompatibleDC.argtypes, gdi32.CreateCompatibleDC.restype = [w.HDC], w.HDC
        gdi32.CreateDIBSection.argtypes = [w.HDC, ctypes.c_void_p, w.UINT, ctypes.POINTER(ctypes.c_void_p), w.HANDLE, w.DWORD]
        gdi32.CreateDIBSection.restype = w.HBITMAP
        gdi32.SelectObject.argtypes, gdi32.SelectObject.restype = [w.HDC, w.HGDIOBJ], w.HGDIOBJ
        gdi32.DeleteObject.argtypes = [w.HGDIOBJ]
        gdi32.DeleteDC.argtypes = [w.HDC]

    def mouse(self) -> Tuple[int, int]:
        point = self._types.POINT()
        self._user32.GetCursorPos(ctypes.byref(point))
        return int(point.x), int(point.y)

    def _scale(self, x: int, y: int) -> float:
        dpi = ctypes.c_uint(96)
        monitor = self._user32.MonitorFromPoint(self._types.POINT(x, y), 2)  # 2 = the nearest one
        ctypes.windll.shcore.GetDpiForMonitor(ctypes.c_void_p(monitor), 0, ctypes.byref(dpi), ctypes.byref(ctypes.c_uint(96)))
        return max(1.0, dpi.value / 96)

    def draw(self, at: Tuple[int, int], label: str, ripple: Optional[float], opacity: float) -> None:
        scale = self._scale(*at)
        image = draw_pointer(label, scale, ripple, opacity)
        tip = round(_TIP * scale)
        self._put(image, at[0] - tip, at[1] - tip)
        if not self._visible:
            self._user32.ShowWindow(self._hwnd, 8)  # shown without becoming active
            self._visible = True

    def _put(self, image: Any, left: int, top: int) -> None:
        from PIL import Image, ImageChops

        w = self._types
        width, height = image.size
        red, green, blue, alpha = image.split()
        # Windows wants the colours already multiplied with the transparency, as blue, green, red, alpha.
        pixels = Image.merge("RGBA", [*(ImageChops.multiply(c, alpha) for c in (blue, green, red)), alpha]).tobytes()

        class _Header(ctypes.Structure):
            _fields_ = [
                ("size", w.DWORD), ("width", w.LONG), ("height", w.LONG), ("planes", w.WORD), ("bits", w.WORD),
                ("compression", w.DWORD), ("image_size", w.DWORD), ("x", w.LONG), ("y", w.LONG), ("used", w.DWORD), ("important", w.DWORD),
            ]

        class _Blend(ctypes.Structure):
            _fields_ = [("op", ctypes.c_byte), ("flags", ctypes.c_byte), ("alpha", ctypes.c_ubyte), ("format", ctypes.c_byte)]

        header = _Header(ctypes.sizeof(_Header), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        screen = self._user32.GetDC(None)
        memory = self._gdi32.CreateCompatibleDC(screen)
        bits = ctypes.c_void_p()
        bitmap = self._gdi32.CreateDIBSection(memory, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
        try:
            if not bitmap:
                raise OSError("no bitmap")
            ctypes.memmove(bits, pixels, len(pixels))
            before = self._gdi32.SelectObject(memory, bitmap)
            shown = self._user32.UpdateLayeredWindow(
                self._hwnd, screen, ctypes.byref(w.POINT(left, top)), ctypes.byref(w.SIZE(width, height)), memory,
                ctypes.byref(w.POINT(0, 0)), 0, ctypes.byref(_Blend(0, 0, 255, 1)), 2,
            )
            self._gdi32.SelectObject(memory, before)
            if not shown:
                raise OSError(ctypes.get_last_error(), "the picture was not accepted")
        finally:
            self._gdi32.DeleteObject(bitmap)
            self._gdi32.DeleteDC(memory)
            self._user32.ReleaseDC(None, screen)

    def pump(self) -> None:
        """Answers Windows, which would otherwise think the window hangs."""
        message = self._types.MSG()
        while self._user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            self._user32.TranslateMessage(ctypes.byref(message))
            self._user32.DispatchMessageW(ctypes.byref(message))

    def close(self) -> None:
        self._user32.DestroyWindow(self._hwnd)


jarvis_cursor = JarvisCursor()
