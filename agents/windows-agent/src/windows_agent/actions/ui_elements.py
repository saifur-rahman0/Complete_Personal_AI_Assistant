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
_CLEAR_MATCH = 0.85
_MAX_PAGE_CHARS = 9000
_MAX_LINKS = 60
_FEW_LINES = 4
_PIXELS_PER_NOTCH = 100
_MAX_DOCUMENT_CHARS = 60_000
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


def _best_match(query: str, boxes: List[UIElementBox]) -> Optional[UIElementBox]:
    scored = [(match_score(query, box.label), box) for box in boxes]
    best = max(scored, key=lambda pair: (pair[0], pair[1].control_type in _CLICKABLE_TYPES), default=(0.0, None))
    return best[1] if best[0] >= _CLEAR_MATCH else None


def survey(query: str) -> Tuple[Optional[UIElementBox], int]:
    """
    The control or text with this name in the front window, and a number that changes when the window shows something else.
    What is loaded but scrolled out of sight is scrolled into view first. The window is read only once.
    """

    def work(auto: Any) -> Tuple[Optional[UIElementBox], int]:
        boxes, visible = _front_boxes(auto)
        signature = hash(tuple((b.label, b.top) for b in visible))
        found = _best_match(query, visible)
        if found is None and (hidden := _best_match(query, [b for b in boxes if b.offscreen])):
            found = _scrolled_into_view(auto, hidden)
        return found, signature

    return with_automation(work, (None, 0))


def view_signature() -> int:
    """A number that changes when the front window shows something else. 0 when it cannot be read."""

    def work(auto: Any) -> int:
        windows, visible = user_windows(), _front_boxes(auto)[1]
        return hash((windows[0].title if windows else "", tuple((b.label, b.top) for b in visible))) if visible else 0

    return with_automation(work, 0)


def _front_boxes(auto: Any) -> Tuple[List[UIElementBox], List[UIElementBox]]:
    """Everything the window in front has loaded, and what of it can be seen."""
    windows = user_windows()
    if not windows:
        return [], []
    front = windows[0]
    boxes = _walk(auto, auto.ControlFromHandle(front.hwnd), front.hwnd, time.monotonic() + _FIND_BUDGET_S)
    visible = [
        b for b in boxes
        if not b.offscreen and front.left <= b.center_x <= front.right and front.top <= b.center_y <= front.bottom
    ]
    return boxes, visible


def find_visible(query: str) -> Optional[UIElementBox]:
    """The control or text with this name that can be seen in the front window right now, without scrolling."""
    return with_automation(lambda auto: _best_match(query, _front_boxes(auto)[1]), None)


def front_window_centre() -> Optional[Tuple[int, int]]:
    windows = user_windows()
    return ((windows[0].left + windows[0].right) // 2, (windows[0].top + windows[0].bottom) // 2) if windows else None


def notches_for_a_page() -> int:
    """How far the wheel turns to show the next part of the front window; a little of the last part stays."""
    windows = user_windows()
    return max(3, min(9, int((windows[0].bottom - windows[0].top) * 0.7 / _PIXELS_PER_NOTCH))) if windows else 4


def focused_place() -> Optional[Tuple[int, int]]:
    """A point at the beginning of the field that has the cursor."""

    def work(auto: Any) -> Optional[Tuple[int, int]]:
        ctrl = auto.GetFocusedControl()
        rect = ctrl.BoundingRectangle if ctrl else None
        if not rect or rect.width() <= 0 or rect.height() <= 0:
            return None
        return int(rect.left + min(14, rect.width() // 2)), int(rect.top + min(rect.height() // 2, 40))

    return with_automation(work, None)


def show_tab(matches: Callable[[str], float]) -> Optional[str]:
    """
    Brings the open browser tab with the best score to the front and returns its name. None when no tab scores at all.
    """

    def work(auto: Any) -> Optional[str]:
        best: Tuple[float, Optional[Node], int] = (0.0, None, 0)
        for window in [w for w in user_windows() if is_browser(w.hwnd) and not is_assistant_window(w.title)][:4]:
            for node in read_nodes(auto, window.hwnd):
                if node.kind == "tabitem" and node.name and (score := matches(node.name)) > best[0]:
                    best = (score, node, window.hwnd)
        score, tab, hwnd = best
        if tab is None:
            return None
        select_item(auto, tab.element)
        bring_to_front(hwnd)
        return tab.name

    return with_automation(work, None)


def _whole_text(auto: Any, element: Any) -> str:
    pattern = _pattern(auto, element, "TextPattern")
    return str(pattern.DocumentRange.GetText(_MAX_DOCUMENT_CHARS) or "").replace("\r\n", "\n").replace("\r", "\n") if pattern else ""


def read_page(private_windows: Collection[int] = (), about: str = "") -> Optional[Dict[str, Any]]:
    """
    The whole text and the links of the front window, also what is scrolled away, as far as the program has loaded it.
    With `about` only the lines and links that contain one of these words, each with its neighbours. None for a private window.
    """

    def work(auto: Any) -> Optional[Dict[str, Any]]:
        windows = user_windows()
        if not windows or windows[0].hwnd in private_windows or is_assistant_window(windows[0].title):
            return None
        lines: List[str] = []
        links: Dict[str, str] = {}
        nodes = read_nodes(auto, windows[0].hwnd)
        # The page or document itself, without the bars and buttons of the program around it.
        page = max(
            (n for n in nodes if n.kind in ("document", "edit") and not n.offscreen and not n.is_password),
            key=lambda n: (n.right - n.left) * (n.bottom - n.top),
            default=None,
        )
        if page and page.kind == "document":
            nodes = read_nodes(auto, below=page.element) or nodes
        for node in nodes:
            if node.is_password or not node.name:
                continue
            if node.kind == "hyperlink" and node.value.startswith(("http://", "https://")):
                links.setdefault(node.value, node.name[:120])
            if node.kind in _TEXT_TYPES and node.kind != "document" and (not lines or lines[-1] != node.name):
                lines.append(node.name)
        if page and len(lines) < _FEW_LINES:  # Word and Notepad hand out their text only as a whole
            lines = _whole_text(auto, page.element).splitlines() or lines
        return {"window": windows[0].title, **pick_lines(lines, links, about)}

    return with_automation(work, None)


def pick_lines(lines: List[str], links: Dict[str, str], about: str) -> Dict[str, Any]:
    """What of a page is passed on. The end of a long page is kept too, because in a chat that is the newest."""
    wanted = _words(about)
    if wanted:
        hits = [i for i, line in enumerate(lines) if any(w in line.lower() for w in wanted)]
        near = sorted({n for i in hits for n in (i - 1, i, i + 1) if 0 <= n < len(lines)})
        lines = [lines[i] for i in near]
        links = {url: name for url, name in links.items() if any(w in f"{name} {url}".lower() for w in wanted)}
    text = "\n".join(lines)
    if len(text) > _MAX_PAGE_CHARS:
        text = f"{text[:_MAX_PAGE_CHARS // 2]}\n…(left out)…\n{text[-_MAX_PAGE_CHARS // 2:]}"
    return {"text": text, "links": [{"text": name, "url": url} for url, name in list(links.items())[-_MAX_LINKS:]]}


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


def window_title(hwnd: int) -> str:
    if sys.platform != "win32" or not hwnd:
        return ""
    text = ctypes.create_unicode_buffer(512)
    ctypes.windll.user32.GetWindowTextW(ctypes.c_void_p(hwnd), text, 512)
    return text.value


def window_at(x: int, y: int) -> int:
    """The window that a click at this point would go to, or 0."""
    if sys.platform != "win32":
        return 0
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
    user32.GetAncestor.argtypes, user32.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
    hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    return int(user32.GetAncestor(hwnd, 2) or 0) if hwnd else 0  # 2 = the whole window, not a part of it


def window_title_at(x: int, y: int) -> str:
    return window_title(window_at(x, y))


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
