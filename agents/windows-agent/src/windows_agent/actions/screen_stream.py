"""Changed-frame Windows screen stream with diff hashing, excluded-app masking & consent gate."""

from __future__ import annotations

import base64
import ctypes
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import logging
import re
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from uuid import uuid4

from contracts.desktop.models import ScreenFramePacket
from windows_agent.actions.gui_grounding import WindowBox, get_primary_screen_size, list_visible_windows

logger = logging.getLogger("windows_agent.screen_stream")

DEFAULT_EXCLUDED_APPS: Tuple[str, ...] = (
    "1password",
    "bitwarden",
    "keepass",
    "lastpass",
    "dashlane",
    "enpass",
    "nordpass",
    "proton pass",
    "incognito",
    "inprivate",
    "private browsing",
)


def _compute_bytes_hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:24]


def _win32_get_monitors() -> List[Dict[str, int]]:
    """Returns physical monitor rects (1-indexed like mss)."""
    w, h = get_primary_screen_size()
    if sys.platform != "win32":
        return [{"index": 1, "left": 0, "top": 0, "width": w, "height": h}]
    monitors: List[Dict[str, int]] = []
    try:
        user32 = ctypes.windll.user32

        class _RECT(ctypes.Structure):
            _fields_ = [
                ("left", ctypes.c_long),
                ("top", ctypes.c_long),
                ("right", ctypes.c_long),
                ("bottom", ctypes.c_long),
            ]

        mon_proc = ctypes.WINFUNCTYPE(
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(_RECT), ctypes.c_void_p
        )

        def _cb(_hmon: int, _hdc: int, rect_ptr: Any, _data: int) -> int:
            r = rect_ptr.contents
            monitors.append({
                "index": len(monitors) + 1,
                "left": int(r.left),
                "top": int(r.top),
                "width": max(1, int(r.right - r.left)),
                "height": max(1, int(r.bottom - r.top)),
            })
            return 1

        user32.EnumDisplayMonitors(0, 0, mon_proc(_cb), 0)
    except Exception as e:
        logger.debug("EnumDisplayMonitors fallback: %s", e)
    return monitors or [{"index": 1, "left": 0, "top": 0, "width": w, "height": h}]


def _capture_rgb_buffer(
    rect: Dict[str, int],
) -> Tuple[Optional[bytes], int, int, str]:
    """
    Captures raw RGB24 bytes for `rect` (`left, top, width, height`) using:
    1. `mss` (fastest, multi-monitor)
    2. `PIL.ImageGrab`
    3. Pure Win32 GDI `BitBlt` + `GetDIBits` (zero external dependencies)
    """
    left, top, width, height = rect["left"], rect["top"], rect["width"], rect["height"]

    if importlib.util.find_spec("mss") is not None:
        try:
            import mss

            with mss.mss() as sct:
                shot = sct.grab({"left": left, "top": top, "width": width, "height": height})
                return bytes(shot.rgb), int(shot.width), int(shot.height), "mss"
        except Exception as e:
            logger.debug("mss grab failed: %s", e)

    if importlib.util.find_spec("PIL") is not None:
        try:
            from PIL import ImageGrab

            img = ImageGrab.grab(bbox=(left, top, left + width, top + height)).convert("RGB")
            return img.tobytes(), img.width, img.height, "pillow"
        except Exception as e:
            logger.debug("PIL grab failed: %s", e)

    if sys.platform == "win32":
        try:
            user32 = ctypes.windll.user32
            gdi32 = ctypes.windll.gdi32
            hdc_screen = user32.GetDC(0)
            hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
            hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, width, height)
            old_obj = gdi32.SelectObject(hdc_mem, hbmp)
            SRCCOPY = 0x00CC0020
            gdi32.BitBlt(hdc_mem, 0, 0, width, height, hdc_screen, left, top, SRCCOPY)

            class _BITMAPINFOHEADER(ctypes.Structure):
                _fields_ = [
                    ("biSize", ctypes.c_uint32),
                    ("biWidth", ctypes.c_int32),
                    ("biHeight", ctypes.c_int32),
                    ("biPlanes", ctypes.c_uint16),
                    ("biBitCount", ctypes.c_uint16),
                    ("biCompression", ctypes.c_uint32),
                    ("biSizeImage", ctypes.c_uint32),
                    ("biXPelsPerMeter", ctypes.c_int32),
                    ("biYPelsPerMeter", ctypes.c_int32),
                    ("biClrUsed", ctypes.c_uint32),
                    ("biClrImportant", ctypes.c_uint32),
                ]

            bmi = _BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmi.biWidth = width
            bmi.biHeight = -height  # top-down
            bmi.biPlanes = 1
            bmi.biBitCount = 24
            bmi.biCompression = 0  # BI_RGB

            stride = ((width * 3 + 3) // 4) * 4
            buf = ctypes.create_string_buffer(stride * height)
            gdi32.GetDIBits(hdc_mem, hbmp, 0, height, buf, ctypes.byref(bmi), 0)
            raw = buf.raw
            # Convert BGR padded rows -> tight RGB24
            rgb = bytearray(width * height * 3)
            for y in range(height):
                src_off = y * stride
                dst_off = y * width * 3
                row = raw[src_off : src_off + width * 3]
                rgb[dst_off : dst_off + width * 3 : 3] = row[2::3]
                rgb[dst_off + 1 : dst_off + width * 3 : 3] = row[1::3]
                rgb[dst_off + 2 : dst_off + width * 3 : 3] = row[0::3]

            gdi32.SelectObject(hdc_mem, old_obj)
            gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(0, hdc_screen)
            return bytes(rgb), width, height, "win32_gdi"
        except Exception as e:
            logger.debug("Win32 GDI capture failed: %s", e)

    return None, width, height, "win32_metadata_only"


def _mask_rgb_rects(
    rgb: bytes,
    width: int,
    height: int,
    rects: Sequence[Dict[str, int]],
) -> bytes:
    """Blacks out excluded window rects in-place on a copy of an RGB24 buffer."""
    if not rgb or not rects:
        return rgb
    out = bytearray(rgb)
    row_stride = width * 3
    for r in rects:
        x0 = max(0, min(width, int(r["left"])))
        y0 = max(0, min(height, int(r["top"])))
        x1 = max(0, min(width, int(r["right"])))
        y1 = max(0, min(height, int(r["bottom"])))
        if x1 <= x0 or y1 <= y0:
            continue
        span = (x1 - x0) * 3
        zeros = b"\x00" * span
        for y in range(y0, y1):
            start = y * row_stride + x0 * 3
            out[start : start + span] = zeros
    return bytes(out)


def _downscale_rgb_nn(
    rgb: bytes,
    src_w: int,
    src_h: int,
    max_width: int,
) -> Tuple[bytes, int, int]:
    """Simple fast nearest-neighbor downscale when Pillow is not installed."""
    if src_w <= max_width or max_width <= 0:
        return rgb, src_w, src_h
    scale = max_width / float(src_w)
    dst_w = max(1, int(round(src_w * scale)))
    dst_h = max(1, int(round(src_h * scale)))
    out = bytearray(dst_w * dst_h * 3)
    for y in range(dst_h):
        sy = min(src_h - 1, int(y / scale))
        s_row = sy * src_w * 3
        d_row = y * dst_w * 3
        for x in range(dst_w):
            sx = min(src_w - 1, int(x / scale))
            si = s_row + sx * 3
            di = d_row + x * 3
            out[di : di + 3] = rgb[si : si + 3]
    return bytes(out), dst_w, dst_h


def _encode_rgb(
    rgb: bytes,
    width: int,
    height: int,
    *,
    fmt: str = "jpeg",
    quality: int = 75,
) -> Tuple[bytes, str]:
    """Encodes RGB24 buffer to JPEG/WebP (via Pillow) or BMP/PNG (stdlib fallback)."""
    fmt_low = (fmt or "jpeg").lower()
    if importlib.util.find_spec("PIL") is not None:
        try:
            from PIL import Image

            img = Image.frombytes("RGB", (width, height), rgb)
            bio = io.BytesIO()
            if fmt_low == "webp":
                img.save(bio, format="WEBP", quality=max(10, min(95, quality)))
                return bio.getvalue(), "webp"
            if fmt_low == "png":
                img.save(bio, format="PNG")
                return bio.getvalue(), "png"
            img.save(bio, format="JPEG", quality=max(10, min(95, quality)))
            return bio.getvalue(), "jpeg"
        except Exception as e:
            logger.debug("Pillow encode failed: %s", e)

    # Pure-stdlib zlib-compressed 24-bit RGB PNG fallback (~10x smaller than raw BMP for Live WS!)
    import struct
    import zlib

    def _png_chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    raw_rows = bytearray()
    row_len = width * 3
    for y in range(height):
        raw_rows.append(0)  # filter type 0 (None)
        raw_rows.extend(rgb[y * row_len : (y + 1) * row_len])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=4)
    png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")
    return png, "png"


class ScreenStreamService:
    """
    Changed-frame screen capture service with:
    - Explicit `screen_consent_granted` gate before capturing the first frame
    - Excluded app / title pattern masking (blacking out rects before leaving PC)
    - Optional Single-App Private Scope (`target_hwnd` / `target_app`)
    - Frame-diff hashing to skip unchanged frames
    - Multi-monitor coordinate mapping & downscaling
    """

    def __init__(
        self,
        *,
        max_width: int = 1280,
        quality: int = 75,
        fmt: str = "jpeg",
        excluded_apps: Optional[Sequence[str]] = None,
        excluded_title_patterns: Optional[Sequence[str]] = None,
        frame_provider: Optional[Callable[[Dict[str, int]], Tuple[Optional[bytes], int, int, str]]] = None,
        window_provider: Optional[Callable[[], List[WindowBox]]] = None,
    ) -> None:
        self.max_width = max(320, int(max_width))
        self.quality = max(10, min(95, int(quality)))
        self.fmt = fmt
        self.screen_consent_granted: bool = False
        self.excluded_apps: List[str] = [a.lower() for a in (excluded_apps if excluded_apps is not None else DEFAULT_EXCLUDED_APPS)]
        self.excluded_title_patterns: List[str] = list(excluded_title_patterns or [])
        self.target_hwnd: Optional[int] = None
        self.target_app: Optional[str] = None
        self._last_hash: Optional[str] = None
        self._frame_provider = frame_provider or _capture_rgb_buffer
        self._window_provider = window_provider or list_visible_windows

    def set_consent(self, granted: bool) -> None:
        self.screen_consent_granted = bool(granted)
        if not granted:
            self._last_hash = None

    def set_excluded_apps(
        self,
        apps: Sequence[str],
        *,
        title_patterns: Optional[Sequence[str]] = None,
    ) -> None:
        self.excluded_apps = [str(a).strip().lower() for a in apps if str(a).strip()]
        if title_patterns is not None:
            self.excluded_title_patterns = [str(p).strip() for p in title_patterns if str(p).strip()]

    def set_private_scope(self, *, target_hwnd: Optional[int] = None, target_app: Optional[str] = None) -> None:
        self.target_hwnd = target_hwnd
        self.target_app = (target_app or "").strip() or None
        self._last_hash = None

    def private_window_handles(self) -> List[int]:
        """Windows that must not be read, such as password managers and private browsing."""
        return [w.hwnd for w in self._window_provider() if self._is_excluded_window(w)]

    def _is_excluded_window(self, win: WindowBox) -> bool:
        title_low = (win.title or "").lower()
        for app in self.excluded_apps:
            if app and app in title_low:
                return True
        for pat in self.excluded_title_patterns:
            try:
                if re.search(pat, win.title or "", re.IGNORECASE):
                    return True
            except re.error:
                if pat.lower() in title_low:
                    return True
        return False

    def capture_frame(
        self,
        *,
        monitor_index: int = 1,
        include_unchanged: bool = False,
        include_image: bool = True,
    ) -> ScreenFramePacket:
        """Captures a downscaled, privacy-masked frame. Raises PermissionError before consent."""
        if not self.screen_consent_granted:
            raise PermissionError("Screen privacy consent must be granted before capturing frames.")

        windows = self._window_provider()
        monitors = _win32_get_monitors()
        mon = next((m for m in monitors if m["index"] == monitor_index), monitors[0])
        capture_rect = {
            "left": mon["left"],
            "top": mon["top"],
            "width": mon["width"],
            "height": mon["height"],
        }

        scoped_win: Optional[WindowBox] = None
        if self.target_hwnd is not None:
            scoped_win = next((w for w in windows if w.hwnd == self.target_hwnd), None)
        elif self.target_app:
            t_low = self.target_app.lower()
            scoped_win = next((w for w in windows if t_low in (w.title or "").lower()), None)
        if scoped_win is not None:
            capture_rect = {
                "left": scoped_win.left,
                "top": scoped_win.top,
                "width": max(1, scoped_win.width),
                "height": max(1, scoped_win.height),
            }

        # Find excluded window rects relative to capture_rect
        rel_masks: List[Dict[str, Any]] = []
        raw_masks: List[Dict[str, int]] = []
        for win in windows:
            if not self._is_excluded_window(win):
                continue
            rl = max(0, win.left - capture_rect["left"])
            rt = max(0, win.top - capture_rect["top"])
            rr = min(capture_rect["width"], win.right - capture_rect["left"])
            rb = min(capture_rect["height"], win.bottom - capture_rect["top"])
            if rr > rl and rb > rt:
                raw_masks.append({"left": rl, "top": rt, "right": rr, "bottom": rb})
                rel_masks.append({
                    "title": win.title,
                    "hwnd": win.hwnd,
                    "left": rl,
                    "top": rt,
                    "right": rr,
                    "bottom": rb,
                })

        rgb, src_w, src_h, backend = self._frame_provider(capture_rect)
        if rgb is None:
            meta_sig = _compute_bytes_hash(
                f"{capture_rect}|{len(windows)}|{rel_masks}".encode("utf-8")
            )
            changed = meta_sig != self._last_hash
            self._last_hash = meta_sig
            return ScreenFramePacket(
                frame_id=f"frm_{uuid4().hex[:10]}",
                timestamp=datetime.now(timezone.utc),
                width=src_w,
                height=src_h,
                source_width=src_w,
                source_height=src_h,
                monitor_index=mon["index"],
                offset_x=capture_rect["left"],
                offset_y=capture_rect["top"],
                format="metadata",
                quality=self.quality,
                frame_hash=meta_sig,
                changed=changed,
                masked_rects=rel_masks,
                scoped_app=scoped_win.title if scoped_win else self.target_app,
                scoped_hwnd=scoped_win.hwnd if scoped_win else self.target_hwnd,
                backend=backend,
                image_base64=None,
            )

        # Black out excluded rects BEFORE hashing, downscaling, or returning!
        masked_rgb = _mask_rgb_rects(rgb, src_w, src_h, raw_masks)
        frame_hash = _compute_bytes_hash(masked_rgb)
        changed = frame_hash != self._last_hash
        self._last_hash = frame_hash

        if not changed and not include_unchanged:
            return ScreenFramePacket(
                frame_id=f"frm_{uuid4().hex[:10]}",
                timestamp=datetime.now(timezone.utc),
                width=min(src_w, self.max_width),
                height=max(1, int(round(src_h * min(1.0, self.max_width / float(max(1, src_w)))))),
                source_width=src_w,
                source_height=src_h,
                monitor_index=mon["index"],
                offset_x=capture_rect["left"],
                offset_y=capture_rect["top"],
                format=self.fmt,
                quality=self.quality,
                frame_hash=frame_hash,
                changed=False,
                masked_rects=rel_masks,
                scoped_app=scoped_win.title if scoped_win else self.target_app,
                scoped_hwnd=scoped_win.hwnd if scoped_win else self.target_hwnd,
                backend=backend,
                image_base64=None,
            )

        scaled_rgb, dst_w, dst_h = _downscale_rgb_nn(masked_rgb, src_w, src_h, self.max_width)
        encoded_b64: Optional[str] = None
        out_fmt = self.fmt
        if include_image:
            encoded, out_fmt = _encode_rgb(scaled_rgb, dst_w, dst_h, fmt=self.fmt, quality=self.quality)
            encoded_b64 = base64.b64encode(encoded).decode("ascii")

        return ScreenFramePacket(
            frame_id=f"frm_{uuid4().hex[:10]}",
            timestamp=datetime.now(timezone.utc),
            width=dst_w,
            height=dst_h,
            source_width=src_w,
            source_height=src_h,
            monitor_index=mon["index"],
            offset_x=capture_rect["left"],
            offset_y=capture_rect["top"],
            format=out_fmt,
            quality=self.quality,
            frame_hash=frame_hash,
            changed=changed,
            masked_rects=rel_masks,
            scoped_app=scoped_win.title if scoped_win else self.target_app,
            scoped_hwnd=scoped_win.hwnd if scoped_win else self.target_hwnd,
            backend=backend,
            image_base64=encoded_b64,
        )


screen_stream_service = ScreenStreamService()
