"""
Reads and fills in the form in the window the user is looking at, through Windows UI Automation.

Fields are set directly instead of by mouse, so nothing is typed into the wrong place, and every value is read back.
Forms are never submitted here, and passwords, codes, card and identity numbers are left to the user.
"""

from __future__ import annotations

import calendar
from collections import Counter
from dataclasses import dataclass, field as dataclass_field
from datetime import date
import logging
import re
import time
from typing import Any, Callable, Collection, Dict, List, Optional, Sequence, Tuple

from contracts.desktop.models import FormField, FormSnapshot, FormValue, FormValueResult
from windows_agent.actions import ui_elements
from windows_agent.actions.panic_guard import HardcodedSafetyGate, PanicKillSwitch, panic_kill_switch
from windows_agent.actions.ui_elements import FocusInfo, Node, match_score

logger = logging.getLogger("windows_agent.forms")

_MAX_FIELDS = 60
_MAX_OPTIONS = 40
_MATCH = 0.6
_LABEL_LEFT_PX = 420
_LABEL_ABOVE_PX = 70
_SAME_QUESTION_PX = 90
_SETTLE_S = 0.2
_PAGE_TRIES = 5
_PAGE_WAIT_S = 0.4
_OPEN_S = 0.35
_TRUE = {"yes", "true", "on", "1", "checked", "check", "tick", "হ্যাঁ", "ha", "hae"}
_FALSE = {"no", "false", "off", "0", "unchecked", "uncheck", "untick", "না", "na"}
_PRIVATE_LABEL = re.compile(
    r"\b(?:pass\s*word|pass\s*code|passphrase|pin(?:\s*(?:code|number))?|otp|one[\s-]time|verification code|security (?:code|answer)"
    r"|cvv|cvc|card\s*(?:number|no)|(?:credit|debit) card|iban|account\s*(?:number|no)|routing number|nid|national id\w*"
    r"|passport\s*(?:number|no)|ssn|social security|birth (?:certificate|registration)(?: number| no)?|tax id|tin)\b"
    r"|পাসওয়ার্ড|পাসওয়ার্ড|পিন কোড|ওটিপি|কার্ড নম্বর|এনআইডি|জাতীয় পরিচয়|জাতীয় পরিচয়|পাসপোর্ট নম্বর|অ্যাকাউন্ট নম্বর",
    re.IGNORECASE,
)


# Names such as "Your answer" are the same for every question, so the question itself is the label.
_VAGUE_NAME = re.compile(r"^(?:your answer|short answer text|enter\b.*|type\b.*|select\b.*|choose\b.*|input|text ?(?:box|field)?)$", re.IGNORECASE)


@dataclass
class _Found:
    """A field together with the controls that change it."""

    info: FormField
    node: Node
    parts: List[Node] = dataclass_field(default_factory=list)  # radio buttons, options, or the parts of a date


def is_private_field(label: str) -> bool:
    return bool(_PRIVATE_LABEL.search(label or ""))


def _inside(inner: Node, outer: Node) -> bool:
    return outer.left <= inner.center_x <= outer.right and outer.top <= inner.center_y <= outer.bottom


def _text_near(node: Node, texts: Sequence[Node]) -> str:
    """The words that a person would read as the label: on the same line to the left, otherwise just above."""
    best, best_distance = "", float("inf")
    for text in texts:
        if len(text.name.strip(" *:-•")) < 2:
            continue
        if text.right <= node.left + 6 and text.top < node.bottom and text.bottom > node.top:
            distance = float(node.left - text.right)
            if distance > _LABEL_LEFT_PX:
                continue
        elif text.bottom <= node.top + 6 and node.top - text.bottom <= _LABEL_ABOVE_PX and text.left < node.right and text.right > node.left:
            distance = float(node.top - text.bottom) + abs(text.left - node.left) / 4
        else:
            continue
        if distance < best_distance:
            best, best_distance = text.name, distance
    return best


def _clean(label: str) -> str:
    return " ".join(label.split()).strip(" *:")[:120]


def _group_of(node: Node, groups: Sequence[Node]) -> Optional[Node]:
    around = [g for g in groups if g.name and _inside(node, g)]
    return min(around, key=lambda g: (g.right - g.left) * (g.bottom - g.top), default=None)


def collect_fields(nodes: Sequence[Node], *, with_lists: bool = False) -> List[_Found]:
    """Turns the controls of a window, in reading order, into the fields a person would see."""
    option_names = {n.name for n in nodes if n.kind in ("radiobutton", "checkbox", "listitem")}
    texts = [n for n in nodes if n.kind == "text" and n.name and n.name not in option_names]
    groups = [n for n in nodes if n.kind == "group"]
    found: List[_Found] = []
    radio_sets: Dict[Any, _Found] = {}
    previous_radio: Optional[Node] = None
    loose_sets = 0
    taken: set[int] = set()

    names = Counter(n.name for n in nodes if n.kind in ("edit", "combobox", "spinner", "list"))

    def label_of(node: Node) -> str:
        says_little = node.name == node.help_text or names[node.name] > 1 or _VAGUE_NAME.match(node.name)
        own = "" if says_little else node.name
        return _clean(own or _text_near(node, texts) or node.name)

    for i, node in enumerate(nodes):
        if i in taken or not node.enabled or node.right - node.left < 3 or node.bottom - node.top < 3:
            continue
        if node.kind == "radiobutton":
            group = _group_of(node, groups)
            if group is None:
                if previous_radio is None or abs(node.top - previous_radio.top) >= _SAME_QUESTION_PX:
                    loose_sets += 1
                previous_radio = node
            key: Any = ("group", id(group)) if group else ("loose", loose_sets)
            entry = radio_sets.get(key)
            if entry is None:
                label = _clean(group.name if group else _text_near(node, texts)) or "Choice"
                entry = _Found(FormField(label=label, kind="choice", required=node.required), node)
                radio_sets[key] = entry
                found.append(entry)
            entry.parts.append(node)
            entry.info.options.append(node.name)
            if node.selected:
                entry.info.value = node.name
        elif node.kind == "checkbox":
            group = _group_of(node, groups)
            found.append(_Found(FormField(
                label=_clean(node.name) or label_of(node), kind="checkbox", value="yes" if node.toggle == 1 else "no",
                group=_clean(group.name) if group else "", required=node.required,
            ), node))
        elif node.kind in ("edit", "combobox", "spinner") and not (node.read_only and node.kind == "edit"):
            kind, parts = ("choice" if node.kind == "combobox" else "text"), []
            if node.kind == "edit":
                for j in range(i + 1, min(len(nodes), i + 14)):
                    if nodes[j].kind == "spinner" and _inside(nodes[j], node):
                        parts.append(nodes[j])
                        taken.add(j)
                kind = "date" if parts else kind
            label = label_of(node)
            private = node.is_password or is_private_field(label)
            found.append(_Found(FormField(
                label=label or "Unnamed field", kind=kind, required=node.required, private=private,
                value="" if private else _date_text(parts) if parts else node.value[:300],
                hint=node.help_text[:80] if node.help_text != label else "",
            ), node, parts))
        elif node.kind == "list" and with_lists:
            items = [(j, n) for j, n in enumerate(nodes[i + 1 : i + 80], start=i + 1) if n.kind == "listitem" and (n.name and n.selected is not None)]
            label = label_of(node)
            if not items or not label:
                continue
            items = items[:_MAX_OPTIONS]
            found.append(_Found(FormField(
                label=label, kind="choice", required=node.required, options=[n.name for _, n in items],
                value=next((n.name for _, n in items if n.selected), ""),
            ), node, [n for _, n in items]))
    seen: Dict[str, int] = {}
    for entry in found:
        count = seen[entry.info.label] = seen.get(entry.info.label, 0) + 1
        if count > 1:
            entry.info.label = f"{entry.info.label} ({count})"
    return found[:_MAX_FIELDS]


def _date_part(spinner: Node) -> str:
    """Which part of a date this is: browsers call them 'Day Date of birth', 'Month Date of birth' and so on."""
    first = spinner.name.lower().split(" ", 1)[0]
    return first if first in ("day", "month", "year") else ""


def _date_text(parts: Sequence[Node]) -> str:
    values = [p.value for p in parts]
    return "" if not values or any(v in ("", "0") for v in values) else "-".join(values)


def parse_date(raw: str) -> Optional[date]:
    """Accepts 2026-12-24 and, as people in Bangladesh write it, 24/12/2026."""
    numbers = [int(n) for n in re.findall(r"\d+", raw)]
    try:
        if len(numbers) == 3 and numbers[0] > 31:
            return date(*numbers)
        if len(numbers) == 3 and numbers[2] > 31:
            return date(numbers[2], numbers[1], numbers[0])
    except ValueError:
        return None
    return None


def _match(wanted: str, fields: Sequence[_Found]) -> Optional[_Found]:
    name = _clean(wanted)
    exact = next((f for f in fields if f.info.label.casefold() == name.casefold()), None)
    if exact:
        return exact
    scored = [(max(match_score(name, f.info.label), 0.9 * match_score(f.info.label, name)), -i, f) for i, f in enumerate(fields)]
    best = max(scored, default=(0.0, 0, None))
    return best[2] if best[0] >= _MATCH else None


def _pick(wanted: str, names: Sequence[str]) -> Optional[int]:
    """The option that was meant. Close calls are refused rather than guessed."""
    text = " ".join(wanted.split()).casefold()
    for i, name in enumerate(names):
        if " ".join(name.split()).casefold() == text:
            return i
    scores = sorted(((match_score(wanted, name), -i) for i, name in enumerate(names)), reverse=True)
    if scores and scores[0][0] >= 0.85 and (len(scores) == 1 or scores[1][0] < scores[0][0]):
        return -scores[0][1]
    return None


class FormFiller:
    """
    Sets the fields of one window. The real mouse and keyboard are only used for date boxes, for lists that open on a click
    and for fields that refuse a value.
    """

    def __init__(
        self,
        *,
        type_text: Callable[[str], None],
        click: Callable[[int, int], None],
        select_all: Callable[[], None],
        user_is_quiet: Callable[[], bool],
        panic: PanicKillSwitch = panic_kill_switch,
    ) -> None:
        self._type_text = type_text
        self._click = click
        self._select_all = select_all
        self._user_is_quiet = user_is_quiet
        self._panic = panic

    def _may_use_input(self, hwnd: int) -> bool:
        return not self._panic.is_aborted and self._user_is_quiet() and ui_elements.bring_to_front(hwnd)

    def _click_on(self, auto: Any, node: Node, hwnd: int) -> bool:
        place = ui_elements.scroll_into_view(auto, node.element)
        if not place or not self._may_use_input(hwnd):
            return False
        self._click((place["left"] + place["right"]) // 2, (place["top"] + place["bottom"]) // 2)
        return True

    def _type_into(self, auto: Any, node: Node, hwnd: int, text: str, *, replace: bool) -> bool:
        """Types into one control, and only while that control really has the keyboard."""
        if not self._may_use_input(hwnd):
            return False
        node.element.SetFocus()
        time.sleep(0.15)
        focused = auto.GetFocusedControl()
        if ui_elements.foreground_window() != hwnd or not focused or not ui_elements.same_element(auto, focused.Element, node.element):
            return False
        if replace:
            self._select_all()
        self._type_text(text)
        time.sleep(0.1)
        return True

    def _set_date(self, auto: Any, found: _Found, hwnd: int, raw: str) -> str:
        wanted = parse_date(raw)
        parts = {_date_part(p): p for p in found.parts}
        if not wanted or not {"day", "month", "year"} <= set(parts):
            return "Give the date as YYYY-MM-DD." if not wanted else "This kind of date box has to be filled in by hand."
        for name, text in (("day", f"{wanted.day:02d}"), ("month", f"{wanted.month:02d}"), ("year", f"{wanted.year:04d}")):
            if not self._type_into(auto, parts[name], hwnd, text, replace=False):
                return "The date could not be typed, because the window did not stay in front."
        return ""

    def _set_choice(self, auto: Any, found: _Found, hwnd: int, raw: str) -> str:
        if found.node.kind == "radiobutton":
            index = _pick(raw, found.info.options)
            if index is None:
                return f"No option '{raw}'."
            ui_elements.select_item(auto, found.parts[index].element)
            return ""
        element = found.node.element
        if ui_elements.set_value(auto, element, raw):
            time.sleep(_SETTLE_S)
            if _same(ui_elements.get_value(auto, element), raw):
                return ""
        opened = ui_elements.open_list(auto, element) or self._click_on(auto, found.node, hwnd)
        time.sleep(_OPEN_S)
        try:
            # Read again: many lists only fill up, or only show all their options, once they are open.
            around = ui_elements.read_nodes(auto, hwnd)
            items = [n for n in around if n.kind in ("listitem", "menuitem") and n.name and not n.offscreen] or found.parts
            if not items and not opened:
                return "The list could not be opened."
            names = [n.name for n in items]
            found.info.options = names[:_MAX_OPTIONS]
            index = _pick(raw, names)
            if index is None:
                return f"No option '{raw}'."
            ui_elements.select_item(auto, items[index].element)
            return ""
        finally:
            ui_elements.close_list(auto, element)

    def _set(self, auto: Any, found: _Found, hwnd: int, raw: str) -> str:
        """Sets one field. Returns the problem, or an empty text."""
        kind, element = found.info.kind, found.node.element
        if kind == "checkbox":
            wanted = raw.strip().casefold()
            if wanted not in _TRUE | _FALSE:
                return "Give yes or no."
            if (found.info.value == "yes") != (wanted in _TRUE):
                ui_elements.toggle(auto, element)
            return ""
        if kind == "date":
            return self._set_date(auto, found, hwnd, raw)
        if kind == "choice":
            return self._set_choice(auto, found, hwnd, raw)
        if ui_elements.set_value(auto, element, raw):
            time.sleep(0.05)
            if _same(ui_elements.get_value(auto, element), raw):
                return ""
        return "" if self._type_into(auto, found.node, hwnd, raw, replace=True) else "This field did not accept the text."

    def fill(self, auto: Any, hwnd: int, values: Sequence[FormValue]) -> List[FormValueResult]:
        fields = _read_fields(auto, hwnd)
        results: List[FormValueResult] = []
        for value in values:
            result = FormValueResult(label=value.label)
            results.append(result)
            if self._panic.is_aborted:
                result.problem = "Stopped by the user."
                continue
            found = _match(value.label, fields)
            if found is None:
                result.problem = "There is no such field in the form."
                continue
            result.label = found.info.label
            if found.info.private:
                result.problem = "Private: the user has to type this one."
                continue
            try:
                result.problem = self._set(auto, found, hwnd, value.value)
            except Exception as e:  # COM errors: the page changed or the control refuses it
                logger.info("A form field could not be set (%s): %s", found.info.kind, type(e).__name__)
                result.problem = "This field could not be changed."
            if result.problem.startswith("No option"):
                result.options = found.info.options
        time.sleep(_SETTLE_S)
        after = _read_fields(auto, hwnd)
        for value, result in zip(values, results):
            if result.problem:
                continue
            now = next((f.info for f in after if f.info.label == result.label), None)
            result.value = now.value if now else ""
            result.ok = now is not None and _took_effect(now, value.value)
            if not result.ok:
                result.problem = f"The field now shows '{result.value}'." if now else "The field is gone, so this could not be checked."
        return results


def _same(shown: str, wanted: str) -> bool:
    def plain(text: str) -> str:
        return re.sub(r"[\s\-()]+", "", text).casefold()

    return plain(shown) == plain(wanted)


def _took_effect(now: FormField, wanted: str) -> bool:
    if now.kind == "checkbox":
        return (now.value == "yes") == (wanted.strip().casefold() in _TRUE)
    if now.kind == "date":
        day = parse_date(wanted)
        shown = [part.lstrip("0") for part in now.value.casefold().split("-")]
        if not day or len(shown) != 3:
            return False
        month = {str(day.month), calendar.month_name[day.month].casefold(), calendar.month_abbr[day.month].casefold()}
        return str(day.year) in shown and str(day.day) in shown and bool(month & set(shown))
    return _same(now.value, wanted) or (now.kind == "choice" and bool(now.value) and match_score(wanted, now.value) >= 0.85)


def _read_fields(auto: Any, hwnd: int) -> List[_Found]:
    nodes = ui_elements.read_nodes(auto, hwnd)
    for _ in range(_PAGE_TRIES):
        # A browser only starts describing its page when somebody asks for the first time.
        if not ui_elements.is_browser(hwnd) or any(n.kind == "document" for n in nodes):
            break
        time.sleep(_PAGE_WAIT_S)
        nodes = ui_elements.read_nodes(auto, hwnd)
    # In a browser only the page is the form, not the address bar around it.
    pages = [n for n in nodes if n.kind == "document" and not n.offscreen]
    if pages:
        page = max(pages, key=lambda n: (n.right - n.left) * (n.bottom - n.top))
        fields = collect_fields(ui_elements.read_nodes(auto, hwnd, below=page.element), with_lists=True)
        if fields:
            return fields
    return collect_fields(nodes)


def _front_form_window(private_windows: Collection[int]) -> Optional[Any]:
    windows = ui_elements.user_windows()
    if not windows or windows[0].hwnd in private_windows or ui_elements.is_assistant_window(windows[0].title):
        return None
    window = windows[0]
    focus = FocusInfo(window_title=window.title, window_class=ui_elements.window_class(window.hwnd))
    return None if HardcodedSafetyGate.is_command_prompt(focus) else window


def read_form(private_windows: Collection[int] = ()) -> Optional[FormSnapshot]:
    """The fields of the window in front. None when there is no window whose form may be read."""
    window = _front_form_window(private_windows)
    if window is None:
        return None

    def work(auto: Any) -> FormSnapshot:
        return FormSnapshot(title=window.title[:160], hwnd=window.hwnd, fields=[f.info for f in _read_fields(auto, window.hwnd)])

    return ui_elements.with_automation(work, None)


def focus_field(query: str, private_windows: Collection[int] = ()) -> Tuple[bool, List[str]]:
    """Puts the cursor into the text field with this name in the front window. Also returns the names of its fields."""
    window = _front_form_window(private_windows)

    def work(auto: Any) -> Tuple[bool, List[str]]:
        fields = [f for f in _read_fields(auto, window.hwnd) if f.node.kind != "list" and f.info.kind in ("text", "date", "choice")]
        fields = [f for f in fields if f.node.kind != "radiobutton"]
        short = re.sub(r"\s+(?:field|box|input)$", "", query, flags=re.IGNORECASE)

        def score(found: _Found) -> float:
            return max(match_score(q, name) for q in (query, short) for name in (found.info.label, found.node.name, found.node.help_text))

        best = max(fields, key=score, default=None)
        names = [f.info.label[:60] for f in fields][:15]
        if best is None or score(best) < _MATCH or not ui_elements.bring_to_front(window.hwnd):
            return False, names
        best.node.element.SetFocus()
        time.sleep(0.15)
        focused = auto.GetFocusedControl()
        return bool(focused and ui_elements.same_element(auto, focused.Element, best.node.element)), names

    return ui_elements.with_automation(work, (False, [])) if window else (False, [])


def fill_form(
    values: Sequence[FormValue], filler: FormFiller, private_windows: Collection[int] = (), hwnd: Optional[int] = None
) -> Optional[List[FormValueResult]]:
    """Fills in the window in front (or `hwnd`) and reports what each field shows afterwards. None when there is none."""
    window = _front_form_window(private_windows)
    if window is None or (hwnd and window.hwnd != hwnd):
        return None
    return ui_elements.with_automation(lambda auto: filler.fill(auto, window.hwnd, values), None)
