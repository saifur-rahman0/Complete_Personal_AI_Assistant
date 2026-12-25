"""Windows UI Automation inspector and 4-mode Freefall Computer Use input driver."""

from __future__ import annotations

import ctypes
import importlib.util
import logging
import sys
import time
from typing import Any, Callable, Collection, Dict, List, Optional, Tuple
from uuid import uuid4

from contracts.desktop.models import (
    FormSnapshot,
    FormValue,
    FormValueResult,
    ComputerUseAction,
    ComputerUseActionType,
    ComputerUseMode,
    ComputerUseResult,
    GuideAnnotation,
    UIElementBox,
)
from core_security.confirm_tokens import ConfirmTokenManager, confirm_token_manager
from windows_agent.actions.gui_grounding import WindowBox, ground_target, list_visible_windows
from windows_agent.actions import forms, ui_elements
from windows_agent.actions.jarvis_cursor import JarvisCursor, jarvis_cursor
from windows_agent.actions.keys import split_keys
from windows_agent.actions.panic_guard import (
    HardcodedSafetyGate,
    PanicKillSwitch,
    panic_kill_switch,
    safety_gate,
    SUBMITTING,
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
    "insert": 0x2D,
    "printscreen": 0x2C,
    "capslock": 0x14,
    "menu": 0x5D,
    "plus": 0xBB,
    "minus": 0xBD,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    ";": 0xBA,
    "`": 0xC0,
    "[": 0xDB,
    "\\": 0xDC,
    "]": 0xDD,
    "'": 0xDE,
    **{chr(code + 32): code for code in range(0x41, 0x5B)},
    **{str(digit): 0x30 + digit for digit in range(10)},
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
}


_POINTER_SETTLE_S = 0.04
_KEY_INTERVAL_S = 0.004
# Drive mode yields only while the user is really using the mouse or keyboard.
_USER_ACTIVE_WINDOW_MS = 1500
# After the user pressed Allow, their hand is still on the mouse. This much rest is enough to go on.
_REST_MS = 600


# How often each kind of click presses its button.
_CLICK_COUNTS = {
    ComputerUseActionType.CLICK: 1,
    ComputerUseActionType.DOUBLE_CLICK: 2,
    ComputerUseActionType.TRIPLE_CLICK: 3,
    ComputerUseActionType.RIGHT_CLICK: 1,
    ComputerUseActionType.MIDDLE_CLICK: 1,
}
# Holding the button down on something is the first half of a click, so it is checked like one.
_CLICK_ACTIONS = {*_CLICK_COUNTS, ComputerUseActionType.MOUSE_DOWN}
_POINTER_ACTIONS = _CLICK_ACTIONS | {ComputerUseActionType.MOVE, ComputerUseActionType.MOUSE_UP}
_LOOKING_ACTIONS = {ComputerUseActionType.WAIT_FOR, ComputerUseActionType.SCROLL_TO, ComputerUseActionType.SWITCH_TAB}
_KEYBOARD_ACTIONS = {ComputerUseActionType.TYPE_TEXT, ComputerUseActionType.PRESS_KEYS, ComputerUseActionType.KEY_DOWN}
_HELD_WITH_A_CLICK = {"ctrl": 0x11, "control": 0x11, "shift": 0x10}
_DRAG_STEPS = 18
_LOOK_AGAIN_S = 0.4
_SCROLL_NOTCHES = 4
_MAX_SCROLLS = 30
_AFTER_SCROLL_S = 0.35
_COMMAND_TYPES = {"button", "splitbutton", "menuitem", "hyperlink"}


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


def confirmation_details(action: ComputerUseAction) -> Dict[str, Any]:
    """What a confirmation token is bound to, so that it only unlocks the action the user saw."""
    return {
        "action": action.action.value,
        "target_label": action.target_label,
        "target_query": action.target_query,
        "keys": action.keys,
    }


def _button_of(action: ComputerUseAction) -> str:
    fixed = {ComputerUseActionType.RIGHT_CLICK: "right", ComputerUseActionType.MIDDLE_CLICK: "middle"}
    return fixed.get(action.action, action.button)


def _plan_events(action: ComputerUseAction) -> List[Dict[str, Any]]:
    a = action.action
    if a in _CLICK_ACTIONS or a == ComputerUseActionType.MOUSE_UP:
        return [{"event": a.value, "x": action.x, "y": action.y, "button": _button_of(action)}]
    if a == ComputerUseActionType.MOVE:
        return [{"event": "move", "x": action.x, "y": action.y}]
    if a == ComputerUseActionType.DRAG:
        return [{"event": "drag", "x1": action.x, "y1": action.y, "x2": action.x2, "y2": action.y2, "button": action.button}]
    if a == ComputerUseActionType.SCROLL:
        return [{"event": "scroll", "x": action.x, "y": action.y, "dx": action.dx, "dy": action.dy}]
    if a == ComputerUseActionType.TYPE_TEXT:
        return [{"event": "type_text", "length": len(action.text or ""), "redacted": action.is_password_field}]
    if a in (ComputerUseActionType.PRESS_KEYS, ComputerUseActionType.KEY_DOWN, ComputerUseActionType.KEY_UP):
        return [{"event": a.value, "keys": list(action.keys)}]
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
        if (
            action.action == ComputerUseActionType.CLICK
            and _button_of(action) == "left"
            and action.x is not None
            and action.y is not None
        ):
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
        if action.action == ComputerUseActionType.SCROLL and not action.dx:
            delta = (int(action.dy or 0) * 120) & 0xFFFF
            wp = delta << 16
            lp = _lparam(int(action.x or 0), int(action.y or 0))
            user32.PostMessageW(hwnd, WM_MOUSEWHEEL, wp, lp)
            return True, f"Sent background scroll dy={action.dy} to hwnd={hwnd}"
        return False, f"Action '{action.action.value}' requires drive mode"
    except Exception as e:
        return False, f"Background PostMessage failed: {e}"


def _send_unicode_text(text: str) -> None:
    """Types any script, including Bangla and capital letters, whatever keyboard layout is active."""
    from ctypes import wintypes

    class _KeyInput(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _InputUnion(ctypes.Union):
        # Windows checks the size of the whole union, whose largest member is the 32-byte mouse input.
        _fields_ = [("ki", _KeyInput), ("padding", ctypes.c_byte * 32)]

    class _Input(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("union", _InputUnion)]

    key_up, unicode_key, enter = 0x0002, 0x0004, 0x0D
    data = text.replace("\r\n", "\n").encode("utf-16-le")
    for unit in (int.from_bytes(data[i : i + 2], "little") for i in range(0, len(data), 2)):
        press = (enter, 0, 0) if unit == 0x0A else (0, unit, unicode_key)
        events = (_Input * 2)()
        for event, extra in zip(events, (0, key_up)):
            event.type = 1
            event.union.ki = _KeyInput(press[0], press[1], press[2] | extra, 0, 0)
        if ctypes.windll.user32.SendInput(2, events, ctypes.sizeof(_Input)) != 2:
            raise OSError("Windows did not accept the typed text")
        time.sleep(_KEY_INTERVAL_S)


def _default_send_input_drive(action: ComputerUseAction) -> Tuple[bool, str]:
    """Injects real Win32 mouse/keyboard input during `drive` mode."""
    if sys.platform != "win32":
        return False, "drive SendInput requires Windows"
    user32 = ctypes.windll.user32
    MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
    buttons = {"left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
    MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x1000
    KEYEVENTF_KEYUP = 0x0002
    try:
        if action.action == ComputerUseActionType.MOVE and action.x is not None and action.y is not None:
            user32.SetCursorPos(int(action.x), int(action.y))
            return True, f"Moved cursor to ({action.x}, {action.y})"
        if action.action in (ComputerUseActionType.MOUSE_DOWN, ComputerUseActionType.MOUSE_UP):
            if action.x is not None and action.y is not None:
                user32.SetCursorPos(int(action.x), int(action.y))
                time.sleep(_POINTER_SETTLE_S)
            holding = action.action == ComputerUseActionType.MOUSE_DOWN
            user32.mouse_event(MOUSEEVENTF_LEFTDOWN if holding else MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            return True, "Holding the left mouse button" if holding else "Released the left mouse button"
        if action.action in _CLICK_COUNTS:
            if action.x is not None and action.y is not None:
                user32.SetCursorPos(int(action.x), int(action.y))
                time.sleep(_POINTER_SETTLE_S)  # apps such as Flutter need a hover event before the press
            held = {_HELD_WITH_A_CLICK[k] for k in (key.strip().lower() for key in action.keys) if k in _HELD_WITH_A_CLICK}
            for vk in held:
                user32.keybd_event(vk, 0, 0, 0)
            try:
                button = _button_of(action)
                if button not in buttons:
                    return False, f"There is no mouse button '{button}'"
                down, up = buttons[button]
                for _ in range(_CLICK_COUNTS[action.action]):
                    user32.mouse_event(down, 0, 0, 0, 0)
                    user32.mouse_event(up, 0, 0, 0, 0)
            finally:
                for vk in held:
                    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
            return True, f"Executed {action.action.value} at ({action.x}, {action.y})"
        if action.action == ComputerUseActionType.DRAG and None not in (action.x, action.y, action.x2, action.y2):
            user32.SetCursorPos(int(action.x), int(action.y))
            time.sleep(_POINTER_SETTLE_S)
            user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
            try:
                # Programs start a drag only when they see the mouse move on the way.
                for step in range(1, _DRAG_STEPS + 1):
                    part = step / _DRAG_STEPS
                    user32.SetCursorPos(
                        round(action.x + (action.x2 - action.x) * part), round(action.y + (action.y2 - action.y) * part)
                    )
                    time.sleep(0.015)
                time.sleep(_POINTER_SETTLE_S)
            finally:
                user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            return True, f"Dragged ({action.x}, {action.y}) -> ({action.x2}, {action.y2})"
        if action.action == ComputerUseActionType.SCROLL:
            if action.x is not None and action.y is not None:  # Windows scrolls what is under the mouse
                user32.SetCursorPos(int(action.x), int(action.y))
                time.sleep(_POINTER_SETTLE_S)
            if action.dy or not action.dx:
                user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, int(action.dy or 0) * 120, 0)
            if action.dx:
                user32.mouse_event(MOUSEEVENTF_HWHEEL, 0, 0, int(action.dx) * 120, 0)
            return True, f"Scrolled dy={action.dy}" + (f" dx={action.dx}" if action.dx else "")
        if action.action in (ComputerUseActionType.PRESS_KEYS, ComputerUseActionType.KEY_DOWN, ComputerUseActionType.KEY_UP) and action.keys:
            vks = [_VK_MAP.get(k.lower()) for k in action.keys]
            if any(v is None for v in vks):
                return False, f"Unsupported key in {action.keys}"
            if action.action != ComputerUseActionType.KEY_UP:
                for vk in vks:
                    user32.keybd_event(vk, 0, 0, 0)
            if action.action != ComputerUseActionType.KEY_DOWN:
                for vk in reversed(vks):
                    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
            done = {ComputerUseActionType.KEY_DOWN: "Holding", ComputerUseActionType.KEY_UP: "Released"}.get(action.action, "Pressed")
            return True, f"{done} keys {action.keys}"
        if action.action == ComputerUseActionType.TYPE_TEXT and action.text:
            _send_unicode_text(action.text)
            return True, f"Typed {len(action.text)} char(s)"
        if action.action == ComputerUseActionType.FOCUS_WINDOW and action.target_hwnd:
            if ui_elements.bring_to_front(int(action.target_hwnd)):
                return True, f"Brought '{action.target_query or action.target_hwnd}' to the front"
            return False, "Windows did not let the window come to the front"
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
        element_finder: Optional[Callable[[str], Optional[UIElementBox]]] = None,
        element_at_fn: Optional[Callable[[int, int], Optional[UIElementBox]]] = None,
        focus_fn: Optional[Callable[[], ui_elements.FocusInfo]] = None,
        raise_window_fn: Optional[Callable[[int], bool]] = None,
        focus_field_fn: Optional[Callable[[str], Tuple[bool, List[str]]]] = None,
        front_window_fn: Optional[Callable[[], int]] = None,
        find_visible_fn: Optional[Callable[[str], Optional[UIElementBox]]] = None,
        survey_fn: Optional[Callable[[str], Tuple[Optional[UIElementBox], int]]] = None,
        show_tab_fn: Optional[Callable[[Callable[[str], float]], Optional[str]]] = None,
        pointer: Optional[JarvisCursor] = None,
        title_at_fn: Optional[Callable[[int, int], str]] = None,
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
        # A driver with an injected executor never touches the real desktop, so it only sees what it is given.
        self._is_live = drive_executor is None and bg_executor is None
        self._find_element = element_finder or (ui_elements.find_element if self._is_live else (lambda _q: None))
        self._element_at = element_at_fn or (ui_elements.element_at if self._is_live else (lambda _x, _y: None))
        self._focus = focus_fn or (ui_elements.focused_control if self._is_live else ui_elements.FocusInfo)
        self._raise_window = raise_window_fn or (ui_elements.bring_to_front if self._is_live else (lambda _h: True))
        self._focus_field = focus_field_fn or (forms.focus_field if self._is_live else (lambda _q: (True, [])))
        self._front_window = front_window_fn or (ui_elements.foreground_window if self._is_live else (lambda: 0))
        self._find_visible = find_visible_fn or (ui_elements.find_visible if self._is_live else (lambda _q: None))
        self._survey = survey_fn or (ui_elements.survey if self._is_live else (lambda _q: (None, 0)))
        self._show_tab = show_tab_fn or (ui_elements.show_tab if self._is_live else (lambda _m: None))
        self._pointer = pointer or (jarvis_cursor if self._is_live else None)
        self._title_at = title_at_fn or (ui_elements.window_title_at if self._is_live else (lambda _x, _y: ""))
        self._held_keys: List[str] = []  # pressed with key_down and not yet released
        self._holds_button = False
        self.panic.register_callback(lambda _reason: self.release_held())  # nothing may stay pressed after a stop
        self._form_hwnd = 0  # a window in which a form was filled in: Enter may submit it there
        self._expected_cursor: Optional[Tuple[int, int]] = None
        self._expected_input_tick: Optional[int] = None
        self._last_user_drift_check_ts: float = 0.0

    def release_held(self) -> None:
        """Lets go of every key and of the mouse button that an earlier action still holds."""
        keys, self._held_keys = self._held_keys, []
        holds_button, self._holds_button = self._holds_button, False
        if holds_button:
            self._drive_exec(ComputerUseAction(action=ComputerUseActionType.MOUSE_UP, mode=ComputerUseMode.DRIVE))
        if keys:
            self._drive_exec(
                ComputerUseAction(action=ComputerUseActionType.KEY_UP, mode=ComputerUseMode.DRIVE, keys=list(reversed(keys)))
            )

    def _remember_held(self, action: ComputerUseAction) -> None:
        if action.action == ComputerUseActionType.KEY_DOWN:
            self._held_keys += [k for k in action.keys if k not in self._held_keys]
        elif action.action == ComputerUseActionType.KEY_UP:
            self._held_keys = [k for k in self._held_keys if k not in action.keys]
        elif action.action in (ComputerUseActionType.MOUSE_DOWN, ComputerUseActionType.MOUSE_UP):
            self._holds_button = action.action == ComputerUseActionType.MOUSE_DOWN

    def _presses_own_button(self, action: ComputerUseAction) -> bool:
        """True when this lands in the assistant's own window, where the user answers its questions."""
        if action.action in _KEYBOARD_ACTIONS:
            title = ui_elements.window_title(action.target_hwnd) if action.target_hwnd else self._focus().window_title
            return ui_elements.is_assistant_window(title)
        points = [(action.x, action.y), (action.x2, action.y2)]
        if action.action not in _CLICK_ACTIONS | {ComputerUseActionType.DRAG, ComputerUseActionType.MOUSE_UP}:
            return False
        if points[0][0] is None:
            points[0] = self._cursor_pos_fn() or (None, None)
        return any(ui_elements.is_assistant_window(self._title_at(x, y)) for x, y in points if x is not None and y is not None)

    def _goes_to_command_prompt(self, action: ComputerUseAction) -> bool:
        if action.mode == ComputerUseMode.BACKGROUND and self._is_live and (hwnd := self._resolve_target_hwnd(action)):
            return self.gate.is_command_prompt(
                ui_elements.FocusInfo(window_class=ui_elements.window_class(hwnd), window_title=ui_elements.window_title(hwnd))
            )
        return self.gate.is_command_prompt(self._focus())

    def reset_drive_baseline(self) -> None:
        self._expected_cursor = self._cursor_pos_fn()
        self._expected_input_tick = self._last_input_fn()

    def _user_is_idle(self) -> bool:
        now, last = self._now_tick_fn(), self._last_input_fn()
        if now is None or last is None:
            return False
        return ((now - last) & 0xFFFFFFFF) >= _USER_ACTIVE_WINDOW_MS

    def wait_until_user_rests(self, seconds: float) -> bool:
        """Waits until the mouse and keyboard were left alone for a moment. Returns False when that did not happen."""
        deadline = time.monotonic() + seconds
        while True:
            now, last = self._now_tick_fn(), self._last_input_fn()
            if now is None or last is None or ((now - last) & 0xFFFFFFFF) >= _REST_MS:
                self.reset_drive_baseline()
                return True
            if self.panic.is_aborted or time.monotonic() >= deadline:
                return False
            time.sleep(0.1)

    def read_form(self, private_windows: Collection[int] = ()) -> Optional[FormSnapshot]:
        return forms.read_form(private_windows)

    def fill_form(self, values: List[FormValue], private_windows: Collection[int] = ()) -> Optional[List[FormValueResult]]:
        """Fills in the fields of the window in front, without submitting. None when there is no form to fill in."""
        if self.panic.is_aborted:
            return [FormValueResult(label=v.label, problem="Stopped by the user.") for v in values]

        def press(**fields: Any) -> None:
            action = ComputerUseAction(mode=ComputerUseMode.DRIVE, **fields)
            self._point_at(action)
            self._drive_exec(action)

        self.panic.start_background_listener()
        filler = forms.FormFiller(
            type_text=_send_unicode_text,
            click=lambda x, y: press(action=ComputerUseActionType.CLICK, x=x, y=y),
            select_all=lambda: press(action=ComputerUseActionType.PRESS_KEYS, keys=["ctrl", "a"]),
            user_is_quiet=lambda: self.wait_until_user_rests(4.0),
            panic=self.panic,
        )
        self._form_hwnd = self._front_window()
        results = forms.fill_form(values, filler, private_windows)
        self.reset_drive_baseline()
        return results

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

    def _locate(self, action: ComputerUseAction) -> Tuple[ComputerUseAction, Optional[str]]:
        """Turns a named target into its real position. Returns the action and an error when it is not on screen."""
        named_only = bool(action.target_query) and (action.x is None or action.y is None)
        if action.action == ComputerUseActionType.FOCUS_WINDOW and not action.target_hwnd:
            hwnd = self._resolve_target_hwnd(action)
            return action.model_copy(update={"target_hwnd": hwnd}), None if hwnd else (
                f"No open window matches '{action.target_query}'."
            )
        if not named_only or action.action not in _POINTER_ACTIONS:
            return action, None
        element = self._find_element(str(action.target_query))
        if element is None:
            return action, f"Nothing named '{action.target_query}' is visible on the screen."
        update = {"x": element.center_x, "y": element.center_y, "target_hwnd": action.target_hwnd or element.hwnd}
        return action.model_copy(update=update), None

    def _evaluate_risk(self, action: ComputerUseAction) -> Tuple[bool, Optional[str]]:
        """Checks the request and also what is really on screen, because the model may mislabel its target."""
        if action.action in (ComputerUseActionType.PRESS_KEYS, ComputerUseActionType.KEY_DOWN):
            # Alt held down and then F4 closes the window just like both together.
            held = [k for k in self._held_keys if k not in action.keys]
            action = action.model_copy(update={"action": ComputerUseActionType.PRESS_KEYS, "keys": held + list(action.keys)})
        risky, reason = self.gate.evaluate(action)
        if risky:
            return risky, reason
        if action.action in _CLICK_ACTIONS and action.x is not None and action.y is not None:
            element = self._element_at(action.x, action.y)
            if element and element.control_type in _COMMAND_TYPES and len(element.label) <= 60:
                return self.gate.evaluate(action.model_copy(update={"target_label": element.label}))
        if action.action in _KEYBOARD_ACTIONS:
            focus = self._focus()
            risky, reason = self.gate.evaluate_focus(action, focus)
            enter = "\n" in (action.text or "") or any(k.strip().lower() in ("enter", "return") for k in action.keys)
            if not risky and enter and self._form_hwnd and self._front_window() == self._form_hwnd and focus.control_type == "edit":
                return True, SUBMITTING
            return risky, reason
        return False, None

    def _point_at(self, action: ComputerUseAction) -> None:
        """Shows Jarvis's own pointer where this action happens. It only shows; the action itself comes afterwards."""
        if self._pointer is None:
            return
        try:
            if action.action in _KEYBOARD_ACTIONS:
                place = ui_elements.focused_place() or self._cursor_pos_fn()
                label = "Jarvis types…" if action.action == ComputerUseActionType.TYPE_TEXT else f"Jarvis: {' + '.join(action.keys)}"
            else:
                place = (action.x, action.y) if action.x is not None and action.y is not None else None
                label = {ComputerUseActionType.SCROLL: "Jarvis scrolls", ComputerUseActionType.DRAG: "Jarvis drags"}.get(action.action, "Jarvis")
            if place is None:
                return
            self._pointer.show(*place, label)
            if action.action in _CLICK_ACTIONS:
                self._pointer.click()
            elif action.action == ComputerUseActionType.DRAG and action.x2 is not None and action.y2 is not None:
                self._pointer.show(action.x2, action.y2, label, wait=False)
        except Exception as e:  # a picture must never stop the work
            logger.info("The pointer of Jarvis was not shown: %s", e)

    def _look(self, action: ComputerUseAction) -> ComputerUseResult:
        """The actions that find something: wait_for, scroll_to and switch_tab. They press and type nothing."""

        def answer(status: str, message: str) -> ComputerUseResult:
            ok = status == "executed"
            return ComputerUseResult(ok=ok, mode=action.mode, action=action.action, status=status, message=message)

        name = str(action.target_query or "").strip()
        if not name:
            return answer("failed", f"'{action.action.value}' needs target_query: the name to look for.")
        if action.action == ComputerUseActionType.WAIT_FOR:
            deadline = time.monotonic() + action.seconds
            while not self.panic.is_aborted:
                if found := self._find_visible(name):
                    return answer("executed", f"'{found.label}' is on the screen now.")
                if time.monotonic() >= deadline:
                    return answer("not_found", f"'{name}' did not appear within {action.seconds:g} seconds.")
                time.sleep(_LOOK_AGAIN_S)
            return answer("aborted", "Stopped by the user.")
        if action.mode not in (ComputerUseMode.DRIVE, ComputerUseMode.BACKGROUND):
            return answer("preview", f"Would do {action.action.value} for '{name}', but screen control is off.")
        if action.action == ComputerUseActionType.SWITCH_TAB:
            tab = self._show_tab(lambda label: score if (score := ui_elements.match_score(name, label)) >= 0.7 else 0.0)
            self.reset_drive_baseline()
            return answer("executed", f"Switched to the tab '{tab}'.") if tab else answer("not_found", f"No open tab matches '{name}'.")
        if action.mode != ComputerUseMode.DRIVE:
            return answer("requires_drive_mode", "Scrolling to something needs full screen control.")
        return answer(*self._scroll_until_visible(action, name))

    def _scroll_until_visible(self, action: ComputerUseAction, name: str) -> Tuple[str, str]:
        # `dy` says the direction; the step is about one page, so that nothing in between is missed.
        page = ui_elements.notches_for_a_page() if self._is_live else abs(action.dy) or _SCROLL_NOTCHES
        way, notches = ("up", page) if action.dy > 0 else ("down", -page)
        step = self._with_scroll_place(
            action.model_copy(update={"action": ComputerUseActionType.SCROLL, "dy": notches, "target_query": None})
        )
        self._point_at(step)
        before: Optional[int] = None
        for _ in range(_MAX_SCROLLS):
            if self.panic.is_aborted:
                return "aborted", "Stopped by the user."
            found, view = self._survey(name)
            if found:
                return "executed", f"'{found.label}' is visible now."
            if view and view == before:
                break  # the end of the page
            before = view
            if interference := self._detect_user_interference():
                self.reset_drive_baseline()
                return "paused_user_input", f"Stopped scrolling because the user is active ({interference})."
            if self._pointer is not None:
                self._pointer.tell("Jarvis scrolls")  # keeps it on the screen
            self._drive_exec(step)
            time.sleep(_AFTER_SCROLL_S if self._is_live else 0)  # chats and feeds load more when they are scrolled
            self.reset_drive_baseline()
        return "not_found", f"'{name}' was not found while scrolling {way}. Try the other direction with dy, or another name."

    def _with_scroll_place(self, action: ComputerUseAction) -> ComputerUseAction:
        """Without a place, scrolling happens in the middle of the front window and not wherever the mouse was left."""
        if action.x is not None and action.y is not None or not self._is_live:
            return action
        named = self._find_visible(action.target_query) if action.target_query else None
        place = (named.center_x, named.center_y) if named else ui_elements.front_window_centre()
        return action.model_copy(update={"x": place[0], "y": place[1]}) if place else action

    def execute(self, action: ComputerUseAction, *, own_window_allowed: bool = True) -> ComputerUseResult:
        """With `own_window_allowed=False`, nothing is pressed in the assistant's own window, such as an Allow button."""
        if action.action in _LOOKING_ACTIONS and not self.panic.is_aborted:
            if self._is_live:
                self.panic.start_background_listener()
            return self._look(action)
        if action.action == ComputerUseActionType.SCROLL and action.mode == ComputerUseMode.DRIVE:
            action = self._with_scroll_place(action)
        requested = action
        if action.keys:
            action = action.model_copy(update={"keys": split_keys(action.keys)})
        located_error: Optional[str] = None
        if not self.panic.is_aborted:
            action, located_error = self._locate(action)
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

        if located_error:
            return ComputerUseResult(
                ok=False,
                mode=action.mode,
                action=action.action,
                status="not_found",
                message=located_error,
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

        # The checks below look at the window in front, so the one that gets the keys has to be there already.
        types_somewhere = action.mode == ComputerUseMode.DRIVE and action.action in _KEYBOARD_ACTIONS
        if types_somewhere and action.target_hwnd and not self._detect_user_interference():
            self._raise_window(action.target_hwnd)
            self.reset_drive_baseline()

        # Typing into a named field: put the cursor there first, unless the user is busy with the mouse or keyboard.
        if action.mode == ComputerUseMode.DRIVE and action.action == ComputerUseActionType.TYPE_TEXT and action.target_query:
            if not self._detect_user_interference():
                focused, names = self._focus_field(action.target_query)
                if not focused:
                    return ComputerUseResult(
                        ok=False,
                        mode=action.mode,
                        action=action.action,
                        status="not_found",
                        message=(
                            f"No text field named '{action.target_query}' could be selected, so nothing was typed. "
                            + (f"Fields here: {', '.join(names)}." if names else "Click the field first, then type without target_query.")
                        ),
                        planned_events=planned,
                    )
                self.reset_drive_baseline()

        # 4. Hardcoded safety gate for background & drive modes
        if self._is_live:
            self.panic.start_background_listener()  # double Esc has to work whenever input can be sent
        if not own_window_allowed and self._presses_own_button(action):
            return ComputerUseResult(
                ok=False,
                mode=action.mode,
                action=action.action,
                status="blocked",
                message="That is the assistant's own window. Only the user presses buttons there, so nothing was done.",
                planned_events=planned,
                safety_reason="own_window",
            )
        if action.action in _KEYBOARD_ACTIONS and self._goes_to_command_prompt(action):
            return ComputerUseResult(
                ok=False,
                mode=action.mode,
                action=action.action,
                status="blocked",
                message="Typing into a terminal or the Run box is not allowed, so nothing was typed. `desktop_action` `run_allowlisted_command` runs the "
                    "common ones without a window; any other command the user types.",
                planned_events=planned,
                safety_reason="command_prompt",
            )
        self._point_at(action)
        is_risky, reason = self._evaluate_risk(action)
        if is_risky:
            tok = (action.confirm_token or "").strip()
            aid = (action.approval_id or "").strip()
            details = confirmation_details(requested)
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

        if action.target_hwnd and action.action != ComputerUseActionType.FOCUS_WINDOW:
            self._raise_window(action.target_hwnd)

        if action.action == ComputerUseActionType.TYPE_TEXT and self._held_keys:
            self.release_held()  # letters typed while Ctrl is down would be shortcuts
        ok_drv, msg_drv = self._drive_exec(action)
        if ok_drv:
            self._remember_held(action)
        if self._drive_exec is _default_send_input_drive:
            time.sleep(_POINTER_SETTLE_S)  # let Windows count our own input before it becomes the baseline
        if action.x is not None and action.y is not None and action.action != ComputerUseActionType.DRAG:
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
