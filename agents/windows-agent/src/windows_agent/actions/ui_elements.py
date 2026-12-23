"""Finds buttons, icons and fields by name through Windows UI Automation, and brings windows to the front."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import importlib.util
import logging
import re
import sys
import time
from typing import Any, Callable, Collection, Dict, List, Optional, Tuple

from contracts.desktop.models import UIElementBox
from windows_agent.actions.gui_grounding import WindowBox, list_visible_windows

logger = logging.getLogger("windows_agent.ui_elements")

_TASKBAR_CLASSES = ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")
_ASSISTANT_TITLES = ("personal_ai_assistant_apps", "jarvis ai")
_SHELL_TITLES = {"program manager", "windows input experience"}
_CLICKABLE_TYPES = {
    "button", "splitbutton", "menuitem", "hyperlink", "tabitem", "listitem", "treeitem", "checkbox", "radiobutton",
    "combobox", "edit", "dataitem",
}
_TEXT_TYPES = {"text", "listitem", "dataitem", "document", "header", "headeritem"}
# People name the kind of thing they mean ("the WhatsApp tab"), but the label on the screen does not contain it.
_KIND_WORDS = re.compile(r"\s+(?:tab|button|window|link|icon|field|box|menu)$", re.IGNORECASE)
_MIN_SCORE = 0.6
_FIND_BUDGET_S = 2.5
_STATE_BUDGET_S = 0.6
_DIALOG_CLASS = "#32770"
_SCROLL_S = 0.3
_SELECT_S = 0.5
_MAX_DEPTH = 28
_MAX_NODES = 6000


@dataclass
class FocusInfo:
    """The control that would receive typed text."""

    name: str = ""
    control_type: str = ""
    is_password: bool = False
    window_title: str = ""
    window_class: str = ""


def _available() -> bool:
    return sys.platform == "win32" and importlib.util.find_spec("uiautomation") is not None


def with_automation(work: Callable[[Any], Any], default: Any) -> Any:
    """Runs UI Automation work on the current thread. COM has to be initialised once for every worker thread."""
    if not _available():
        return default
    try:
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            return work(auto)
    except Exception as e:
        logger.warning("UI Automation request failed: %s", e)
        return default


def is_assistant_window(title: str) -> bool:
    low = (title or "").lower()
    return any(name in low for name in _ASSISTANT_TITLES)


def _is_really_visible(hwnd: int) -> bool:
    """Skips minimized windows and the hidden store-app windows that Windows still reports as visible."""
    if sys.platform != "win32":
        return True
    if ctypes.windll.user32.IsIconic(hwnd):
        return False
    cloaked = ctypes.c_int(0)
    ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(hwnd), 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
    return cloaked.value == 0


def user_windows() -> List[WindowBox]:
    """Windows the user can see, front to back, without the desktop itself. The assistant's own window comes last."""
    seen = [
        w for w in list_visible_windows() if w.title.lower() not in _SHELL_TITLES and _is_really_visible(w.hwnd)
    ]
    return sorted(seen, key=lambda w: is_assistant_window(w.title))


def _words(text: str) -> List[str]:
    return re.findall(r"[^\W_]+", (text or "").lower())


def match_score(query: str, label: str) -> float:
    """How well an on-screen label answers the requested name, from 0 to 1."""
    wanted, have = _words(query), _words(label)
    if not wanted or not have:
        return 0.0
    if wanted == have:
        return 1.0
    if have[: len(wanted)] == wanted:
        return 0.95
    padded = f" {' '.join(have)} "
    if f" {' '.join(wanted)} " in padded:
        return 0.85
    return 0.75 * sum(w in have for w in wanted) / len(wanted)


@dataclass
class Node:
    """One control, read together with all others in a single request, which is far faster than one by one."""

    element: Any
    name: str
    kind: str
    left: int
    top: int
    right: int
    bottom: int
    is_password: bool = False
    enabled: bool = True
    offscreen: bool = False
    value: str = ""
    toggle: Optional[int] = None  # 1 = checked
    selected: Optional[bool] = None
    required: bool = False
    read_only: bool = False
    help_text: str = ""

    @property
    def center_x(self) -> int:
        return (self.left + self.right) // 2

    @property
    def center_y(self) -> int:
        return (self.top + self.bottom) // 2


def _client(auto: Any) -> Any:
    from uiautomation import uiautomation as core

    return core._AutomationClient.instance().IUIAutomation


def read_nodes(auto: Any, hwnd: Optional[int] = None, *, below: Any = None) -> List[Node]:
    """All controls of a window, or below one of its controls, in reading order. Those without a size are left out."""
    client, prop = _client(auto), auto.PropertyId
    kinds = {number: name.replace("Control", "").lower() for name, number in vars(auto.ControlType).items() if isinstance(number, int)}
    wanted = (
        prop.NameProperty, prop.ControlTypeProperty, prop.BoundingRectangleProperty, prop.IsPasswordProperty,
        prop.IsEnabledProperty, prop.IsOffscreenProperty, prop.ValueValueProperty, prop.ToggleToggleStateProperty,
        prop.SelectionItemIsSelectedProperty, prop.IsRequiredForFormProperty, prop.HelpTextProperty,
        prop.ValueIsReadOnlyProperty, prop.IsTogglePatternAvailableProperty, prop.IsSelectionItemPatternAvailableProperty,
    )
    request = client.CreateCacheRequest()
    for item in wanted:
        request.AddProperty(item)
    root = below if below is not None else client.ElementFromHandle(hwnd)
    found = root.FindAllBuildCache(4, client.CreateTrueCondition(), request)  # 4 = all descendants
    nodes: List[Node] = []
    for i in range(min(found.Length, _MAX_NODES)):
        element = found.GetElement(i)
        name, kind, rect, password, enabled, offscreen, value, toggle, selected, required, hint, read_only, toggles, selects = (
            element.GetCachedPropertyValue(item) for item in wanted
        )
        if not rect or rect[2] <= 0 or rect[3] <= 0:
            continue
        nodes.append(Node(
            element=element, name=" ".join(str(name or "").split()), kind=kinds.get(kind, "control"),
            left=int(rect[0]), top=int(rect[1]), right=int(rect[0] + rect[2]), bottom=int(rect[1] + rect[3]),
            is_password=bool(password), enabled=bool(enabled), offscreen=bool(offscreen),
            value="" if password else str(value or ""), toggle=int(toggle) if toggles else None,
            selected=bool(selected) if selects else None, required=bool(required),
            read_only=read_only is True or read_only == 1, help_text=" ".join(str(hint or "").split()),
        ))
    return nodes


def _pattern(auto: Any, element: Any, name: str) -> Any:
    control = auto.Control.CreateControlFromElement(element)
    return control.GetPattern(getattr(auto.PatternId, name)) if control else None


def same_element(auto: Any, one: Any, other: Any) -> bool:
    return bool(_client(auto).CompareElements(one, other))


def set_value(auto: Any, element: Any, text: str) -> bool:
    pattern = _pattern(auto, element, "ValuePattern")
    if not pattern or pattern.IsReadOnly:
        return False
    return bool(pattern.SetValue(text, waitTime=0))


def get_value(auto: Any, element: Any) -> str:
    pattern = _pattern(auto, element, "ValuePattern")
    return str(pattern.Value or "") if pattern else ""


def toggle(auto: Any, element: Any) -> None:
    pattern = _pattern(auto, element, "TogglePattern")
    if pattern:
        pattern.Toggle(waitTime=0)
    else:
        press(auto, element)


def press(auto: Any, element: Any) -> bool:
    pattern = _pattern(auto, element, "InvokePattern")
    return bool(pattern and pattern.Invoke(waitTime=0))


def select_item(auto: Any, element: Any) -> None:
    pattern = _pattern(auto, element, "SelectionItemPattern")
    if not pattern:
        press(auto, element)
        return
    pattern.Select(waitTime=0)
    deadline = time.monotonic() + _SELECT_S  # browsers report the change a moment later
    while time.monotonic() < deadline:
        time.sleep(0.05)
        try:
            if pattern.IsSelected:
                return
        except Exception:  # the list closed after the choice
            return
    press(auto, element)


def open_list(auto: Any, element: Any) -> bool:
    """Opens a dropdown. False for lists that only react to a mouse click."""
    pattern = _pattern(auto, element, "ExpandCollapsePattern")
    if pattern:
        return bool(pattern.Expand(waitTime=0))
    return press(auto, element)


def close_list(auto: Any, element: Any) -> None:
    try:
        pattern = _pattern(auto, element, "ExpandCollapsePattern")
        if pattern and pattern.ExpandCollapseState == auto.ExpandCollapseState.Expanded:
            pattern.Collapse(waitTime=0)
    except Exception as e:  # the list closed and disappeared by itself
        logger.debug("The list was already closed: %s", e)


def window_class(hwnd: int) -> str:
    if sys.platform != "win32":
        return ""
    name = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetClassNameW(ctypes.c_void_p(hwnd), name, 256)
    return name.value


def is_browser(hwnd: int) -> bool:
    return window_class(hwnd) in ("Chrome_WidgetWin_1", "MozillaWindowClass")


def _to_box(ctrl: Any, hwnd: Optional[int]) -> Optional[UIElementBox]:
    rect = ctrl.BoundingRectangle
    name = (ctrl.Name or "").strip()
    if not name or rect.width() <= 4 or rect.height() <= 4:
        return None
    return UIElementBox(
        label=" ".join(name.split())[:120],
        control_type=(ctrl.ControlTypeName or "control").replace("Control", "").lower(),
        left=int(rect.left),
        top=int(rect.top),
        right=int(rect.right),
        bottom=int(rect.bottom),
        hwnd=hwnd,
        is_password=bool(getattr(ctrl, "IsPassword", False)),
        source="uiautomation",
    )


def _walk(auto: Any, root: Any, hwnd: Optional[int], deadline: float) -> List[UIElementBox]:
    found: List[UIElementBox] = []
    if root is None:
        return found
    try:
        return [
            UIElementBox(
                label=n.name[:120], control_type=n.kind, left=n.left, top=n.top, right=n.right, bottom=n.bottom, hwnd=hwnd,
                is_password=n.is_password, offscreen=n.offscreen, source="uiautomation",
            )
            for n in read_nodes(auto, below=root.Element)
            if n.name and n.right - n.left > 4 and n.bottom - n.top > 4
        ]
    except Exception as e:
        logger.info("Reading the window at once failed, so its controls are read one by one: %s", type(e).__name__)
    for ctrl, _depth in auto.WalkControl(root, includeTop=False, maxDepth=_MAX_DEPTH):
        if time.monotonic() > deadline:
            break
        try:
            box = _to_box(ctrl, hwnd)
        except Exception:  # the control disappeared while it was being read
            continue
        if box:
            found.append(box)
    return found


def _taskbar(auto: Any, deadline: float) -> List[UIElementBox]:
    buttons: List[UIElementBox] = []
    for class_name in _TASKBAR_CLASSES:
        hwnd = ctypes.windll.user32.FindWindowW(class_name, None)
        if hwnd:
            # No window handle: the taskbar is always on top, so it never has to be brought to the front.
            elements = _walk(auto, auto.ControlFromHandle(hwnd), None, deadline)
            buttons.extend(b for b in elements if b.control_type == "button")
    return buttons


def taskbar_elements() -> List[UIElementBox]:
    """The taskbar buttons, which show pinned and running applications by name."""
    return with_automation(lambda auto: _taskbar(auto, time.monotonic() + _FIND_BUDGET_S), [])


def _readable_texts(elements: List[UIElementBox], window: WindowBox, limit: int) -> List[str]:
    """Texts inside the window from top to bottom, each once. Parts that are scrolled away are left out."""
    texts: Dict[str, None] = {}
    for e in sorted(elements, key=lambda e: (e.top, e.left)):
        inside = window.left <= e.center_x <= window.right and window.top <= e.center_y <= window.bottom
        if inside and e.control_type in _TEXT_TYPES and not e.is_password and len(e.label) > 1:
            texts.setdefault(e.label)
    return list(texts)[:limit]


def read_screen(
    max_elements: int = 40, max_texts: int = 70, private_windows: Collection[int] = ()
) -> Tuple[List[UIElementBox], List[str]]:
    """
    What the user can act on (the taskbar plus the controls of the window they are looking at) and what that window says.
    Nothing is read from a window whose handle is in `private_windows`.
    """
    windows = user_windows()

    def work(auto: Any) -> Tuple[List[UIElementBox], List[str]]:
        deadline = time.monotonic() + _FIND_BUDGET_S
        bar = _taskbar(auto, deadline)
        if not windows or windows[0].hwnd in private_windows:
            return bar, []
        front = _walk(auto, auto.ControlFromHandle(windows[0].hwnd), windows[0].hwnd, deadline)
        front = [e for e in front if not e.offscreen]
        usable = [e for e in front if e.control_type in _CLICKABLE_TYPES]
        return bar + usable[: max(5, max_elements - len(bar))], _readable_texts(front, windows[0], max_texts)

    return with_automation(work, ([], []))


def find_element(query: str) -> Optional[UIElementBox]:
    """
    Finds the control with this name, looking at the front window, then the taskbar, then other windows.
    A name that includes the word "taskbar" is only looked for there.
    """
    name = re.sub(r"\b(?:taskbar|icon)\b", " ", query, flags=re.IGNORECASE).strip() or query
    short_name = _KIND_WORDS.sub("", name).strip() or name
    windows = [] if re.search(r"\btaskbar\b", query, re.IGNORECASE) else user_windows()

    def work(auto: Any) -> Optional[UIElementBox]:
        deadline = time.monotonic() + _FIND_BUDGET_S
        best: Tuple[float, Optional[UIElementBox]] = (0.0, None)

        def consider(elements: List[UIElementBox]) -> None:
            nonlocal best
            for element in elements:
                score = max(match_score(name, element.label), 0.95 * match_score(short_name, element.label))
                if element.control_type not in _CLICKABLE_TYPES:
                    score -= 0.2
                if element.offscreen:
                    score -= 0.05
                if score > best[0]:
                    best = (score, element)

        bar = _taskbar(auto, deadline)
        if windows:
            consider(_walk(auto, auto.ControlFromHandle(windows[0].hwnd), windows[0].hwnd, deadline))
        consider(bar)
        for window in windows[1:4]:
            if best[0] >= 0.85 or time.monotonic() > deadline:
                break
            consider(_walk(auto, auto.ControlFromHandle(window.hwnd), window.hwnd, deadline))
        if best[1] is None or best[0] < _MIN_SCORE:
            return None
        return _scrolled_into_view(auto, best[1]) if best[1].offscreen else best[1]

    return with_automation(work, None)


def _scrolled_into_view(auto: Any, box: UIElementBox) -> Optional[UIElementBox]:
    """Scrolls to a control that is out of sight. A click at its old position would hit something else."""
    if box.hwnd is None:
        return None
    for node in read_nodes(auto, box.hwnd):
        if node.name[:120] == box.label and node.kind == box.control_type and (node.left, node.top) == (box.left, box.top):
            place = scroll_into_view(auto, node.element)
            return box.model_copy(update={**place, "offscreen": False}) if place else None
    return None


def scroll_into_view(auto: Any, element: Any) -> Optional[Dict[str, int]]:
    """Where a control is after scrolling to it, or None when it stays out of sight."""
    if element.CurrentIsOffscreen:
        pattern = _pattern(auto, element, "ScrollItemPattern")
        if not pattern:
            return None
        pattern.ScrollIntoView(waitTime=0)
        time.sleep(_SCROLL_S)
        if element.CurrentIsOffscreen:
            return None
    rect = element.CurrentBoundingRectangle
    return {"left": rect.left, "top": rect.top, "right": rect.right, "bottom": rect.bottom}


def element_at(x: int, y: int) -> Optional[UIElementBox]:
    """The control that is really under a screen point."""

    def work(auto: Any) -> Optional[UIElementBox]:
        ctrl = auto.ControlFromPoint(int(x), int(y))
        return _to_box(ctrl, None) if ctrl else None

    return with_automation(work, None)


def focused_control() -> FocusInfo:
    """Describes where typed text would go."""

    def work(auto: Any) -> FocusInfo:
        ctrl = auto.GetFocusedControl()
        window = auto.ControlFromHandle(auto.GetForegroundWindow())
        return FocusInfo(
            name=(ctrl.Name or "") if ctrl else "",
            control_type=(ctrl.ControlTypeName or "").replace("Control", "").lower() if ctrl else "",
            is_password=bool(getattr(ctrl, "IsPassword", False)) if ctrl else False,
            window_title=(window.Name or "") if window else "",
            window_class=(window.ClassName or "") if window else "",
        )

    return with_automation(work, FocusInfo())


def screen_state() -> Dict[str, Any]:
    """What is in front after an action, so that nobody has to guess whether it worked. Empty when unknown."""

    def work(auto: Any) -> Dict[str, Any]:
        front = auto.ControlFromHandle(auto.GetForegroundWindow())
        if not front:
            return {}
        state: Dict[str, Any] = {"front_window": (front.Name or "")[:120]}
        if front.ClassName == _DIALOG_CLASS:
            # Message boxes and Save As windows: the text says what they are waiting for.
            boxes = _walk(auto, front, None, time.monotonic() + _STATE_BUDGET_S)
            state["open_dialog"] = {
                "title": state["front_window"],
                "text": [b.label for b in boxes if b.control_type == "text"][:4],
                "buttons": [b.label for b in boxes if b.control_type == "button"][-6:],
            }
        focused = auto.GetFocusedControl()
        if focused:
            state["cursor_in"] = f"{focused.Name or 'unnamed'} ({(focused.ControlTypeName or '').replace('Control', '').lower()})"[:140]
            if not getattr(focused, "IsPassword", False):
                pattern = focused.GetPattern(auto.PatternId.ValuePattern)
                if pattern and pattern.Value:
                    state["field_contains"] = pattern.Value[:200]
        return state

    return with_automation(work, {})


def foreground_window() -> int:
    return int(ctypes.windll.user32.GetForegroundWindow() or 0) if sys.platform == "win32" else 0


def bring_to_front(hwnd: int) -> bool:
    """Shows a window and gives it the keyboard. Returns whether Windows really did so."""
    if sys.platform != "win32" or not hwnd:
        return False
    user32 = ctypes.windll.user32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    if foreground_window() == hwnd:
        return True
    # Windows only lets the process with the latest input change the front window; 0xE8 is an unassigned key.
    user32.keybd_event(0xE8, 0, 0, 0)
    user32.keybd_event(0xE8, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)
    for _ in range(10):
        if foreground_window() == hwnd:
            return True
        time.sleep(0.03)
    return False
