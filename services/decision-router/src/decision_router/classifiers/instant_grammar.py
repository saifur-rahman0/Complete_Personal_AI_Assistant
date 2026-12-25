"""Zero-LLM <2 ms instant voice/text command grammar for Computer Use (EN + Bangla/Banglish)."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Optional

from contracts.desktop.models import (
    ComputerUseAction,
    ComputerUseActionType,
    ComputerUseMode,
)
from windows_agent.actions.panic_guard import HardcodedSafetyGate

_STOP_WORD = r"(?:stop|halt|abort|cancel|freeze|thamo|thamao|bondho\s*koro|থামো|থামাও|থাম|বন্ধ\s*(?:করো|কর)|বাদ\s*দাও)"
_STOP_ALL = r"(?:all|everything|it|now|please|jarvis|সব|সবকিছু|সব\s*কিছু|সব\s*কাজ|জার্ভিস|shob|sob)"
# The whole sentence has to be a stop: "stop the music" is a request of its own.
_STOP_RE = re.compile(
    rf"^\s*(?:{_STOP_ALL}[\s,]+)*{_STOP_WORD}(?:[\s,!।.]+(?:{_STOP_WORD}|{_STOP_ALL}))*\s*[!।.]*\s*$",
    re.IGNORECASE,
)
_REPEAT_RE = re.compile(
    r"^\s*(?:again|do\s+it\s+again|a\s+little\s+more|more|one\s+more\s+time|আরেকটু|আরো\s*একটু|আবার|আবার\s*করো)\s*[!।.]*\s*$",
    re.IGNORECASE,
)
_SCROLL_DOWN_RE = re.compile(
    r"^\s*(?:scroll\s+down|page\s+down|go\s+down|নিচে\s*নামো|নিচে\s*যাও|নিচে\s*স্ক্রল(?:\s*করো)?)\s*(?:(\d+))?\s*[!।.]*\s*$",
    re.IGNORECASE,
)
_SCROLL_UP_RE = re.compile(
    r"^\s*(?:scroll\s+up|page\s+up|go\s+up|উপরে\s*যাও|উপরে\s*উঠো|উপরে\s*স্ক্রল(?:\s*করো)?)\s*(?:(\d+))?\s*[!।.]*\s*$",
    re.IGNORECASE,
)
_NEXT_TAB_RE = re.compile(r"^\s*(?:next\s+tab|পরের\s*ট্যাব)\s*[!।.]*\s*$", re.IGNORECASE)
_PREV_TAB_RE = re.compile(r"^\s*(?:previous\s+tab|prev\s+tab|আগের\s*ট্যাব)\s*[!।.]*\s*$", re.IGNORECASE)
_CLOSE_TAB_RE = re.compile(r"^\s*(?:close\s+tab|ট্যাব\s*বন্ধ\s*করো)\s*[!।.]*\s*$", re.IGNORECASE)
_ZOOM_IN_RE = re.compile(r"^\s*(?:zoom\s+in|জুম\s*ইন|বড়\s*করো|বড়\s*করো)\s*[!।.]*\s*$", re.IGNORECASE)
_ZOOM_OUT_RE = re.compile(r"^\s*(?:zoom\s+out|জুম\s*আউট|ছোট\s*করো)\s*[!।.]*\s*$", re.IGNORECASE)
_GO_BACK_RE = re.compile(r"^\s*(?:go\s+back|back|পেছনে\s*যাও|পিছনে\s*যাও)\s*[!।.]*\s*$", re.IGNORECASE)
_DOUBLE_CLICK_RE = re.compile(r"^\s*(?:double\s+click|ডাবল\s*ক্লিক)(?:\s+(?:at\s+)?(\d+)[,\s]+(\d+))?\s*[!।.]*\s*$", re.IGNORECASE)
_RIGHT_CLICK_RE = re.compile(r"^\s*(?:right\s+click|রাইট\s*ক্লিক)(?:\s+(?:at\s+)?(\d+)[,\s]+(\d+))?\s*[!।.]*\s*$", re.IGNORECASE)
_CLICK_RE = re.compile(r"^\s*(?:click|ক্লিক)(?:\s+(?:at\s+)?(\d+)[,\s]+(\d+))?\s*[!।.]*\s*$", re.IGNORECASE)
_TYPE_RE = re.compile(r"^\s*(?:type|টাইপ\s*করো|লেখো)\s+(.+?)\s*$", re.IGNORECASE)
_PRESS_RE = re.compile(r"^\s*(?:press|hit|প্রেস\s*করো)\s+([a-zA-Z0-9+\-\s]+?)\s*[!।.]*\s*$", re.IGNORECASE)


@dataclass
class InstantCommand:
    kind: str  # "panic_stop" | "action"
    matched_rule: str
    action: Optional[ComputerUseAction] = None
    requires_confirmation: bool = False
    safety_reason: Optional[str] = None
    replayed: bool = False


class InstantCommandGrammar:
    """
    Deterministic zero-LLM grammar parser for common screen/navigation commands.
    Keeps repeat memory for safe instant actions ("again" / "আরেকটু").
    """

    def __init__(self) -> None:
        self._last_safe_action: Optional[ComputerUseAction] = None

    def clear_history(self) -> None:
        self._last_safe_action = None

    def _finalize(
        self,
        rule: str,
        action: ComputerUseAction,
        *,
        replayed: bool = False,
    ) -> InstantCommand:
        risky, reason = HardcodedSafetyGate.evaluate(action)
        if not risky:
            self._last_safe_action = action.model_copy(deep=True)
        return InstantCommand(
            kind="action",
            matched_rule=rule,
            action=action,
            requires_confirmation=risky,
            safety_reason=reason,
            replayed=replayed,
        )

    def parse(
        self,
        text: str,
        *,
        mode: ComputerUseMode = ComputerUseMode.DRY_RUN,
        target_hwnd: Optional[int] = None,
    ) -> Optional[InstantCommand]:
        raw = (text or "").strip()
        if not raw:
            return None

        # 1. Emergency verbal stop always wins
        if _STOP_RE.match(raw):
            return InstantCommand(kind="panic_stop", matched_rule="verbal_stop")

        # 2. Repeat last safe instant action ("again", "a little more", "আরেকটু")
        if _REPEAT_RE.match(raw):
            if self._last_safe_action is None:
                return None
            replayed_act = self._last_safe_action.model_copy(update={"mode": mode, "target_hwnd": target_hwnd or self._last_safe_action.target_hwnd})
            return self._finalize("repeat_last", replayed_act, replayed=True)

        # 3. Scroll & navigation
        if m := _SCROLL_DOWN_RE.match(raw):
            amt = int(m.group(1)) if m.group(1) else 3
            return self._finalize(
                "scroll_down",
                ComputerUseAction(action=ComputerUseActionType.SCROLL, mode=mode, dy=-abs(amt), target_hwnd=target_hwnd),
            )
        if m := _SCROLL_UP_RE.match(raw):
            amt = int(m.group(1)) if m.group(1) else 3
            return self._finalize(
                "scroll_up",
                ComputerUseAction(action=ComputerUseActionType.SCROLL, mode=mode, dy=abs(amt), target_hwnd=target_hwnd),
            )
        if _NEXT_TAB_RE.match(raw):
            return self._finalize(
                "next_tab",
                ComputerUseAction(action=ComputerUseActionType.PRESS_KEYS, mode=mode, keys=["ctrl", "tab"], target_hwnd=target_hwnd),
            )
        if _PREV_TAB_RE.match(raw):
            return self._finalize(
                "previous_tab",
                ComputerUseAction(action=ComputerUseActionType.PRESS_KEYS, mode=mode, keys=["ctrl", "shift", "tab"], target_hwnd=target_hwnd),
            )
        if _CLOSE_TAB_RE.match(raw):
            # Intentionally goes through HardcodedSafetyGate (ctrl+w -> closing_tab_ctrl_w)
            return self._finalize(
                "close_tab",
                ComputerUseAction(
                    action=ComputerUseActionType.PRESS_KEYS,
                    mode=mode,
                    keys=["ctrl", "w"],
                    target_label="close tab",
                    target_hwnd=target_hwnd,
                ),
            )
        if _ZOOM_IN_RE.match(raw):
            return self._finalize(
                "zoom_in",
                ComputerUseAction(action=ComputerUseActionType.PRESS_KEYS, mode=mode, keys=["ctrl", "plus"], target_hwnd=target_hwnd),
            )
        if _ZOOM_OUT_RE.match(raw):
            return self._finalize(
                "zoom_out",
                ComputerUseAction(action=ComputerUseActionType.PRESS_KEYS, mode=mode, keys=["ctrl", "minus"], target_hwnd=target_hwnd),
            )
        if _GO_BACK_RE.match(raw):
            return self._finalize(
                "go_back",
                ComputerUseAction(action=ComputerUseActionType.PRESS_KEYS, mode=mode, keys=["alt", "left"], target_hwnd=target_hwnd),
            )

        # 4. Pointer actions
        if m := _DOUBLE_CLICK_RE.match(raw):
            return self._finalize(
                "double_click",
                ComputerUseAction(
                    action=ComputerUseActionType.DOUBLE_CLICK,
                    mode=mode,
                    x=int(m.group(1)) if m.group(1) else None,
                    y=int(m.group(2)) if m.group(2) else None,
                    target_hwnd=target_hwnd,
                ),
            )
        if m := _RIGHT_CLICK_RE.match(raw):
            return self._finalize(
                "right_click",
                ComputerUseAction(
                    action=ComputerUseActionType.RIGHT_CLICK,
                    mode=mode,
                    x=int(m.group(1)) if m.group(1) else None,
                    y=int(m.group(2)) if m.group(2) else None,
                    button="right",
                    target_hwnd=target_hwnd,
                ),
            )
        if m := _CLICK_RE.match(raw):
            return self._finalize(
                "click",
                ComputerUseAction(
                    action=ComputerUseActionType.CLICK,
                    mode=mode,
                    x=int(m.group(1)) if m.group(1) else None,
                    y=int(m.group(2)) if m.group(2) else None,
                    target_hwnd=target_hwnd,
                ),
            )

        # 5. Text & key combos
        if m := _TYPE_RE.match(raw):
            typed = m.group(1).strip().strip('"').strip("'")
            if typed:
                return self._finalize(
                    "type_text",
                    ComputerUseAction(
                        action=ComputerUseActionType.TYPE_TEXT,
                        mode=mode,
                        text=typed,
                        target_hwnd=target_hwnd,
                    ),
                )
        if m := _PRESS_RE.match(raw):
            combo = [p.strip().lower() for p in re.split(r"[+\s]+", m.group(1)) if p.strip()]
            if combo:
                return self._finalize(
                    "press_keys",
                    ComputerUseAction(
                        action=ComputerUseActionType.PRESS_KEYS,
                        mode=mode,
                        keys=combo,
                        target_hwnd=target_hwnd,
                    ),
                )

        return None


instant_grammar = InstantCommandGrammar()
