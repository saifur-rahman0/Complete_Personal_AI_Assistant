"""Windows UI Automation inspector and 4-mode Freefall Computer Use input driver."""

from __future__ import annotations

import ctypes
import importlib.util
import logging
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from uuid import uuid4

from contracts.desktop.models import (
    ComputerUseAction,
    ComputerUseActionType,
    ComputerUseMode,
    ComputerUseResult,
    GuideAnnotation,
    UIElementBox,
)
from core_security.confirm_tokens import ConfirmTokenManager, confirm_token_manager
from windows_agent.actions.gui_grounding import WindowBox, ground_target, list_visible_windows
from windows_agent.actions.panic_guard import (
    HardcodedSafetyGate,
    PanicKillSwitch,
    panic_kill_switch,
    safety_gate,
)

logger = logging.getLogger("windows_agent.computer_use")

_VK_MAP: Dict[str, int] = {
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "t": 0x54,
    "w": 0x57,
    "q": 0x51,
    "l": 0x4C,
    "f": 0x46,
    "c": 0x43,
    "v": 0x56,
    "a": 0x41,
    "z": 0x5A,
    "plus": 0xBB,
    "minus": 0xBD,
    "f4": 0x73,
    "f5": 0x74,
}


_POINTER_SETTLE_S = 0.04
# Drive mode yields only while the user is really using the mouse or keyboard.
_USER_ACTIVE_WINDOW_MS = 1500


def _denormalize_coord(val: int, span: int, *, offset: int = 0) -> int:
    """Converts official Gemini Computer Use normalized coordinate (0..999) to physical pixels."""
    clamped = max(0, min(999, int(val)))
    return offset + int(round((clamped / 1000.0) * max(1, span)))


def denormalize_point(
    x: int,
    y: int,
    screen_width: int,
    screen_height: int,
    *,
    offset_x: int = 0,
    offset_y: int = 0,
) -> Tuple[int, int]:
    """Maps a normalized (0..999, 0..999) Gemini Computer Use point onto physical screen coordinates."""
    return (
        _denormalize_coord(x, screen_width, offset=offset_x),
        _denormalize_coord(y, screen_height, offset=offset_y),
    )


def resolve_screen_point(
    x: Optional[int],
    y: Optional[int],
    *,
    normalized: Optional[bool],
    geometry: Tuple[int, int, int, int],
) -> Tuple[Optional[int], Optional[int]]:
    """
    Turns a model-supplied point into physical pixels inside the inspected screen.

    `geometry` is (offset_x, offset_y, width, height). Points are normalized (0..999) unless the caller says
    otherwise. A value above 999 cannot be normalized, so it is read as pixels. Raises ValueError off-screen.
    """
    if x is None or y is None:
        return x, y
    offset_x, offset_y, width, height = geometry
    if normalized is not False and 0 <= x <= 999 and 0 <= y <= 999:
        return denormalize_point(x, y, width, height, offset_x=offset_x, offset_y=offset_y)
    if not (offset_x <= x < offset_x + width and offset_y <= y < offset_y + height):
        raise ValueError(f"Point ({x}, {y}) is outside the screen. Use normalized 0..999 coordinates.")
    return x, y


def inspect_ui_tree(
    *,
    target_hwnd: Optional[int] = None,
    max_elements: int = 80,
    windows: Optional[List[WindowBox]] = None,
) -> List[UIElementBox]:
    """
    Returns clickable UI elements + bounding boxes using `uiautomation` when installed,
    with graceful fallback to Win32 visible window boxes from `gui_grounding`.
    """
    if windows is None and sys.platform == "win32" and importlib.util.find_spec("uiautomation") is not None:
        try:
            import uiautomation as auto

            root = auto.ControlFromHandle(target_hwnd) if target_hwnd else auto.GetForegroundControl()
            elements: List[UIElementBox] = []
            stack = [root]
            while stack and len(elements) < max_elements:
                ctrl = stack.pop(0)
                try:
                    rect = ctrl.BoundingRectangle
                    name = (ctrl.Name or "").strip()
                    ctype = (ctrl.ControlTypeName or "control").replace("Control", "").lower()
                    is_pw = bool(getattr(ctrl, "IsPassword", False)) or "password" in name.lower()
                    if rect.width() > 4 and rect.height() > 4 and name:
                        elements.append(
                            UIElementBox(
                                label=name[:120],
                                control_type=ctype,
                                left=int(rect.left),
                                top=int(rect.top),
                                right=int(rect.right),
                                bottom=int(rect.bottom),
                                hwnd=target_hwnd,
                                is_password=is_pw,
                                source="uiautomation",
                            )
                        )
                    stack.extend(ctrl.GetChildren()[:20])
                except Exception:
                    continue
            if elements:
                return elements
        except Exception as e:
            logger.debug("uiautomation tree inspection fell back to Win32 windows: %s", e)

    pool = windows if windows is not None else list_visible_windows(max_windows=max_elements)
    if target_hwnd is not None:
        pool = [w for w in pool if w.hwnd == target_hwnd]
    return [
        UIElementBox(
            label=w.title,
            control_type="window",
            left=w.left,
            top=w.top,
            right=w.right,
            bottom=w.bottom,
            hwnd=w.hwnd,
            is_password="password" in w.title.lower(),
            source="win32_window",
        )
        for w in pool[:max_elements]
    ]


def _win32_cursor_pos() -> Optional[Tuple[int, int]]:
    if sys.platform != "win32":
        return None
    try:
        class _POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        pt = _POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return (int(pt.x), int(pt.y))
    except Exception:
        pass
    return None


def _win32_last_input_tick() -> Optional[int]:
    if sys.platform != "win32":
        return None
    try:
        class _LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint32)]

        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return int(lii.dwTime)
    except Exception:
        pass
    return None


def _win32_now_tick() -> Optional[int]:
    if sys.platform != "win32":
        return None
    try:
        return int(ctypes.windll.kernel32.GetTickCount()) & 0xFFFFFFFF
    except Exception:
        return None


def _child_at_point(hwnd: int, x: int, y: int) -> Tuple[int, int, int]:
    """Returns the innermost child window under a screen point, with the point in that child's client coordinates."""
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.ChildWindowFromPointEx.argtypes = [wintypes.HWND, wintypes.POINT, wintypes.UINT]
    user32.ChildWindowFromPointEx.restype = wintypes.HWND
    skip_invisible_disabled_transparent = 0x0001 | 0x0002 | 0x0004
    current = hwnd
    for _ in range(12):
        pt = wintypes.POINT(x, y)
        user32.ScreenToClient(wintypes.HWND(current), ctypes.byref(pt))
        child = user32.ChildWindowFromPointEx(current, pt, skip_invisible_disabled_transparent)
        if not child or child == current:
            return current, int(pt.x), int(pt.y)
        current = int(child)
    pt = wintypes.POINT(x, y)
    user32.ScreenToClient(wintypes.HWND(current), ctypes.byref(pt))
    return current, int(pt.x), int(pt.y)


def _plan_events(action: ComputerUseAction) -> List[Dict[str, Any]]:
    a = action.action
    if a in (ComputerUseActionType.CLICK, ComputerUseActionType.DOUBLE_CLICK, ComputerUseActionType.RIGHT_CLICK):
        btn = "right" if a == ComputerUseActionType.RIGHT_CLICK else action.button
        return [{"event": a.value, "x": action.x, "y": action.y, "button": btn}]
    if a == ComputerUseActionType.MOVE:
        return [{"event": "move", "x": action.x, "y": action.y}]
    if a == ComputerUseActionType.DRAG:
        return [{"event": "drag", "x1": action.x, "y1": action.y, "x2": action.x2, "y2": action.y2, "button": action.button}]
    if a == ComputerUseActionType.SCROLL:
        return [{"event": "scroll", "x": action.x, "y": action.y, "dx": action.dx, "dy": action.dy}]
    if a == ComputerUseActionType.TYPE_TEXT:
        return [{"event": "type_text", "length": len(action.text or ""), "redacted": action.is_password_field}]
    if a == ComputerUseActionType.PRESS_KEYS:
        return [{"event": "press_keys", "keys": list(action.keys)}]
    if a == ComputerUseActionType.FOCUS_WINDOW:
        return [{"event": "focus_window", "target_query": action.target_query, "target_hwnd": action.target_hwnd}]
    return [{"event": a.value}]


def _default_post_message_bg(action: ComputerUseAction, hwnd: int) -> Tuple[bool, str]:
    """Dispatches background window input via Win32 PostMessageW without moving user cursor."""
    if sys.platform != "win32":
        return False, "background PostMessage requires Windows"
    user32 = ctypes.windll.user32
    WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
    WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205
    WM_KEYDOWN, WM_KEYUP, WM_CHAR = 0x0100, 0x0101, 0x0102
    WM_MOUSEWHEEL = 0x020A

    def _lparam(x: int, y: int) -> int:
        return ((y & 0xFFFF) << 16) | (x & 0xFFFF)

    try:
        if action.action == ComputerUseActionType.CLICK and action.x is not None and action.y is not None:
            hwnd, client_x, client_y = _child_at_point(hwnd, action.x, action.y)
            lp = _lparam(client_x, client_y)
            user32.PostMessageW(hwnd, WM_LBUTTONDOWN, 1, lp)
            user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lp)
            return True, f"Sent background click to hwnd={hwnd}"
        if action.action == ComputerUseActionType.RIGHT_CLICK and action.x is not None and action.y is not None:
            hwnd, client_x, client_y = _child_at_point(hwnd, action.x, action.y)
            lp = _lparam(client_x, client_y)
            user32.PostMessageW(hwnd, WM_RBUTTONDOWN, 2, lp)
            user32.PostMessageW(hwnd, WM_RBUTTONUP, 0, lp)
            return True, f"Sent background right-click to hwnd={hwnd}"
        if action.action == ComputerUseActionType.TYPE_TEXT and action.text:
            for ch in action.text:
                user32.PostMessageW(hwnd, WM_CHAR, ord(ch), 0)
            return True, f"Sent {len(action.text)} char(s) in background to hwnd={hwnd}"
        if action.action == ComputerUseActionType.PRESS_KEYS and action.keys:
            vks = [_VK_MAP.get(k.lower()) for k in action.keys]
            if any(v is None for v in vks):
                return False, "Key combo unsupported in background mode; requires drive mode"
            for vk in vks:
                user32.PostMessageW(hwnd, WM_KEYDOWN, vk, 0)
            for vk in reversed(vks):
                user32.PostMessageW(hwnd, WM_KEYUP, vk, 0)
            return True, f"Sent background keys {action.keys} to hwnd={hwnd}"
        if action.action == ComputerUseActionType.SCROLL:
            delta = (int(action.dy or 0) * 120) & 0xFFFF
            wp = delta << 16
            lp = _lparam(int(action.x or 0), int(action.y or 0))
            user32.PostMessageW(hwnd, WM_MOUSEWHEEL, wp, lp)
            return True, f"Sent background scroll dy={action.dy} to hwnd={hwnd}"
        return False, f"Action '{action.action.value}' requires drive mode"
    except Exception as e:
        return False, f"Background PostMessage failed: {e}"


def _default_send_input_drive(action: ComputerUseAction) -> Tuple[bool, str]:
    """Injects real Win32 mouse/keyboard input during `drive` mode."""
    if sys.platform != "win32":
        return False, "drive SendInput requires Windows"
    user32 = ctypes.windll.user32
    MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
    MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010
    MOUSEEVENTF_WHEEL = 0x0800
    KEYEVENTF_KEYUP = 0x0002
    try:
        if action.action == ComputerUseActionType.MOVE and action.x is not None and action.y is not None:
            user32.SetCursorPos(int(action.x), int(action.y))
            return True, f"Moved cursor to ({action.x}, {action.y})"
        if action.action in (ComputerUseActionType.CLICK, ComputerUseActionType.DOUBLE_CLICK, ComputerUseActionType.RIGHT_CLICK):
            if action.x is not None and action.y is not None:
                user32.SetCursorPos(int(action.x), int(action.y))
                time.sleep(_POINTER_SETTLE_S)  # apps such as Flutter need a hover event before the press
            if action.action == ComputerUseActionType.RIGHT_CLICK or action.button == "right":
                user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
                user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
            else:
                clicks = 2 if action.action == ComputerUseActionType.DOUBLE_CLICK else 1
                for _ in range(clicks):
                    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            return True, f"Executed {action.action.value} at ({action.x}, {action.y})"
        if action.action == ComputerUseActionType.DRAG and None not in (action.x, action.y, action.x2, action.y2):
            user32.SetCursorPos(int(action.x), int(action.y))
            user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
            user32.SetCursorPos(int(action.x2), int(action.y2))
            user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            return True, f"Dragged ({action.x}, {action.y}) -> ({action.x2}, {action.y2})"
        if action.action == ComputerUseActionType.SCROLL:
            user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, int(action.dy or 0) * 120, 0)
            return True, f"Scrolled dy={action.dy}"
        if action.action == ComputerUseActionType.PRESS_KEYS and action.keys:
            vks = [_VK_MAP.get(k.lower()) for k in action.keys]
            if any(v is None for v in vks):
                return False, f"Unsupported key in {action.keys}"
            for vk in vks:
                user32.keybd_event(vk, 0, 0, 0)
            for vk in reversed(vks):
                user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
            return True, f"Pressed keys {action.keys}"
        if action.action == ComputerUseActionType.TYPE_TEXT and action.text:
            for ch in action.text:
                vk = user32.VkKeyScanW(ord(ch)) & 0xFF
                if vk != 0xFF:
                    user32.keybd_event(vk, 0, 0, 0)
                    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
            return True, f"Typed {len(action.text)} char(s)"
        if action.action == ComputerUseActionType.FOCUS_WINDOW and action.target_hwnd:
            user32.SetForegroundWindow(int(action.target_hwnd))
            return True, f"Focused hwnd={action.target_hwnd}"
        return False, f"Action '{action.action.value}' missing required parameters"
    except Exception as e:
        return False, f"SendInput execution failed: {e}"


class ComputerUseDriver:
    """
    Executes atomic OS actions across the 4 Freefall modes:
    - `dry_run`: preview exact planned OS events without injecting input
    - `guide`: emit visual highlight/callout coordinates only
    - `background`: target HWND PostMessage/UIA without moving real mouse
    - `drive`: live SendInput with automatic pause when physical user moves mouse/types
    """

    def __init__(
        self,
        *,
        panic: PanicKillSwitch = panic_kill_switch,
        gate: HardcodedSafetyGate = safety_gate,
        tokens: ConfirmTokenManager = confirm_token_manager,
        bg_executor: Optional[Callable[[ComputerUseAction, int], Tuple[bool, str]]] = None,
        drive_executor: Optional[Callable[[ComputerUseAction], Tuple[bool, str]]] = None,
        cursor_pos_fn: Optional[Callable[[], Optional[Tuple[int, int]]]] = None,
        last_input_fn: Optional[Callable[[], Optional[int]]] = None,
        window_provider: Optional[Callable[[], List[WindowBox]]] = None,
        now_tick_fn: Optional[Callable[[], Optional[int]]] = None,
    ) -> None:
        self.panic = panic
        self.gate = gate
        self.tokens = tokens
        self._bg_exec = bg_executor or _default_post_message_bg
        self._drive_exec = drive_executor or _default_send_input_drive
        self._cursor_pos_fn = cursor_pos_fn or _win32_cursor_pos
        self._last_input_fn = last_input_fn or _win32_last_input_tick
        self._window_provider = window_provider or list_visible_windows
        # Only meaningful together with the real input clock, so injected clocks must supply their own.
        self._now_tick_fn = now_tick_fn or (_win32_now_tick if last_input_fn is None else (lambda: None))
        self._expected_cursor: Optional[Tuple[int, int]] = None
        self._expected_input_tick: Optional[int] = None
        self._last_user_drift_check_ts: float = 0.0

    def reset_drive_baseline(self) -> None:
        self._expected_cursor = self._cursor_pos_fn()
        self._expected_input_tick = self._last_input_fn()

    def _user_is_idle(self) -> bool:
        now, last = self._now_tick_fn(), self._last_input_fn()
        if now is None or last is None:
            return False
        return ((now - last) & 0xFFFFFFFF) >= _USER_ACTIVE_WINDOW_MS

    def _detect_user_interference(self) -> Optional[str]:
        if self._user_is_idle():
            return None
        cur = self._cursor_pos_fn()
        if cur is not None and self._expected_cursor is not None:
            dx = abs(cur[0] - self._expected_cursor[0])
            dy = abs(cur[1] - self._expected_cursor[1])
            if dx > 25 or dy > 25:
                return f"physical mouse moved ({dx}px, {dy}px)"
        tick = self._last_input_fn()
        if tick is not None and self._expected_input_tick is not None and tick != self._expected_input_tick:
            return "physical keyboard/mouse activity detected"
        return None

    def _resolve_target_hwnd(self, action: ComputerUseAction) -> Optional[int]:
        if action.target_hwnd:
            return action.target_hwnd
        if action.target_query:
            res = ground_target(action.target_query, windows=self._window_provider())
            if res.found and res.target:
                return res.target.hwnd
        return None

    def execute(self, action: ComputerUseAction) -> ComputerUseResult:
        planned = _plan_events(action)

        # 1. Global double-Esc / verbal panic kill switch
        if self.panic.is_aborted:
            return ComputerUseResult(
                ok=False,
                mode=action.mode,
                action=action.action,
                status="aborted",
                message=f"Aborted by panic kill switch ({self.panic.abort_reason or 'panic'}).",
                planned_events=planned,
            )

        # 2. Dry-run mode: never injects input
        if action.mode == ComputerUseMode.DRY_RUN:
            is_risky, reason = self.gate.evaluate(action)
            ann = GuideAnnotation(
                id=f"ann_{uuid4().hex[:8]}",
                label=action.target_label or action.target_query or action.action.value,
                x=int(action.x or 0),
                y=int(action.y or 0),
                kind="dry_run",
            )
            return ComputerUseResult(
                ok=True,
                mode=action.mode,
                action=action.action,
                status="preview",
                message=f"Dry-run preview for {action.action.value}" + (f" [would require confirm: {reason}]" if is_risky else ""),
                planned_events=planned,
                annotation=ann,
                safety_reason=reason,
                requires_confirmation=is_risky,
            )

        # 3. Guide mode: emits visual highlight/callout coordinates only
        if action.mode == ComputerUseMode.GUIDE:
            ann = GuideAnnotation(
                id=f"ann_{uuid4().hex[:8]}",
                label=action.target_label or action.target_query or f"Do: {action.action.value}",
                x=int(action.x or 0),
                y=int(action.y or 0),
                kind="click_target" if action.x is not None else "callout",
            )
            return ComputerUseResult(
                ok=True,
                mode=action.mode,
                action=action.action,
                status="guided",
                message=f"Guide callout shown at ({ann.x}, {ann.y}): {ann.label}",
                planned_events=planned,
                annotation=ann,
            )

        # 4. Hardcoded safety gate for background & drive modes
        is_risky, reason = self.gate.evaluate(action)
        if is_risky:
            tok = (action.confirm_token or "").strip()
            aid = (action.approval_id or "").strip()
            details = {
                "action": action.action.value,
                "target_label": action.target_label,
                "target_query": action.target_query,
                "keys": action.keys,
            }
            if not tok or not aid:
                return ComputerUseResult(
                    ok=False,
                    mode=action.mode,
                    action=action.action,
                    status="confirmation_required",
                    message=f"Safety gate blocked '{action.action.value}' ({reason}); explicit confirmation required.",
                    planned_events=planned,
                    safety_reason=reason,
                    requires_confirmation=True,
                )
            ok_tok, tok_reason = self.tokens.verify_and_consume(
                tok,
                approval_id=aid,
                action_type="computer_use",
                details=details,
            )
            if not ok_tok:
                return ComputerUseResult(
                    ok=False,
                    mode=action.mode,
                    action=action.action,
                    status="confirmation_required",
                    message=f"Confirm token rejected ({tok_reason}).",
                    planned_events=planned,
                    safety_reason=reason,
                    requires_confirmation=True,
                )

        # 5. Background mode: PostMessage/UIA targeting HWND without moving user mouse
        if action.mode == ComputerUseMode.BACKGROUND:
            hwnd = self._resolve_target_hwnd(action)
            if not hwnd:
                return ComputerUseResult(
                    ok=False,
                    mode=action.mode,
                    action=action.action,
                    status="requires_drive_mode",
                    message="Target window handle unavailable; switch to drive mode or specify target_hwnd.",
                    planned_events=planned,
                )
            ok_bg, msg_bg = self._bg_exec(action, hwnd)
            return ComputerUseResult(
                ok=ok_bg,
                mode=action.mode,
                action=action.action,
                status="executed" if ok_bg else "requires_drive_mode",
                message=msg_bg,
                planned_events=planned,
                data={"hwnd": hwnd},
            )

        # 6. Drive mode: auto-pause if physical user mouse/keyboard moved!
        interference = self._detect_user_interference()
        if interference:
            # Measure the next attempt from here; otherwise one mouse move would pause drive mode for good.
            self.reset_drive_baseline()
            return ComputerUseResult(
                ok=False,
                mode=action.mode,
                action=action.action,
                status="paused_user_input",
                message=f"Drive mode paused because the user is active ({interference}). Nothing was clicked; try again in a moment.",
                planned_events=planned,
            )

        ok_drv, msg_drv = self._drive_exec(action)
        if self._drive_exec is _default_send_input_drive:
            time.sleep(_POINTER_SETTLE_S)  # let Windows count our own input before it becomes the baseline
        if action.x is not None and action.y is not None:
            self._expected_cursor = (int(action.x), int(action.y))
        else:
            self._expected_cursor = self._cursor_pos_fn()
        self._expected_input_tick = self._last_input_fn()
        self._last_user_drift_check_ts = time.monotonic()

        return ComputerUseResult(
            ok=ok_drv,
            mode=action.mode,
            action=action.action,
            status="executed" if ok_drv else "failed",
            message=msg_drv,
            planned_events=planned,
        )


computer_use_driver = ComputerUseDriver()
