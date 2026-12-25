"""Hardcoded safety gate and global double-Esc panic kill switch for Computer Use."""

from __future__ import annotations

import ctypes
import logging
import re
import sys
import threading
import time
from typing import TYPE_CHECKING, Callable, List, Optional, Tuple

from contracts.desktop.models import ComputerUseAction, ComputerUseActionType
from windows_agent.actions.keys import canonical_key

if TYPE_CHECKING:
    from windows_agent.actions.ui_elements import FocusInfo

logger = logging.getLogger("windows_agent.panic_guard")

# Virtual key codes for Windows panic polling & modifier release
_VK_ESCAPE = 0x1B
_MODIFIER_VKS: Tuple[int, ...] = (0x11, 0x12, 0x10, 0x5B, 0x5C)  # Ctrl, Alt, Shift, LWin, RWin

SENDING = "sending_message_or_email"
SUBMITTING = "submitting_a_form"

_RISKY_LABEL_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\b(?:post publicly|publish)\b", re.IGNORECASE),
        "publishing_publicly",
    ),
    (
        re.compile(r"\b(?:send|send email|send message|reply all)\b", re.IGNORECASE),
        SENDING,
    ),
    (
        re.compile(
            r"\b(?:submit|apply now|sign up|register|create account|confirm)\b|জমা দিন|সাবমিট|নিবন্ধন করুন", re.IGNORECASE
        ),
        SUBMITTING,
    ),
    (
        re.compile(r"\b(?:delete|remove permanently|empty trash|empty recycle|format drive|erase all|uninstall)\b", re.IGNORECASE),
        "deleting_files_or_data",
    ),
    (
        re.compile(r"\b(?:checkout|pay now|place order|purchase|buy now|confirm payment|transfer money|billing|card number|cvv|cvc)\b", re.IGNORECASE),
        "checkout_or_payment",
    ),
    (
        re.compile(r"\b(?:password|passwd|passphrase|pin code|otp|secret key|api key|private key|seed phrase)\b", re.IGNORECASE),
        "password_or_credential_field",
    ),
    (
        re.compile(r"\b(?:quit|exit app|close app|shut down|shutdown|restart pc|sign out|log off|close tab)\b", re.IGNORECASE),
        "quitting_or_closing_app",
    ),
)

_RISKY_TEXT_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:rm\s+-rf|del\s+/|format\s+[a-z]:|remove-item)\b", re.IGNORECASE), "destructive_command_text"),
)

_RISKY_KEY_COMBOS: Tuple[Tuple[Tuple[str, ...], str], ...] = (
    (("alt", "f4"), "closing_window_alt_f4"),
    (("ctrl", "q"), "quitting_app_ctrl_q"),
    (("ctrl", "w"), "closing_tab_ctrl_w"),
    (("shift", "delete"), "permanent_delete_shift_del"),
    (("ctrl", "shift", "delete"), "clear_data_shortcut"),
)


# Typing here would run whatever the model wrote as a command.
_COMMAND_WINDOW_CLASSES = {"cascadia_hosting_window_class", "consolewindowclass", "mintty", "virtualconsoleclass"}
_COMMAND_FOCUS_RE = re.compile(r"^terminal\b|\bterminal input\b", re.IGNORECASE)
_MESSAGING_WINDOW_RE = re.compile(
    r"\b(?:whatsapp|telegram|messenger|discord|slack|teams|signal|gmail|outlook|inbox|instagram|facebook|linkedin)\b",
    re.IGNORECASE,
)
# Chats with people the user picked. In a mail program or a social network, Enter can do much more than that.
_CHAT_APP_RE = re.compile(r"\b(whatsapp|telegram|messenger|discord|slack|teams|signal)\b", re.IGNORECASE)
# Typing changes nothing outside the field, so only what is typed into matters, not words such as "send" in the reason.
_TYPING_REASONS = {"password_or_credential_field", "checkout_or_payment"}
# Keys that move the cursor or change text in the field; in a file list "delete" removes files.
_EDITING_KEYS = {
    "backspace", "left", "right", "up", "down", "home", "end", "pageup", "pagedown", "tab", "esc", "escape", "space",
    "shift", "ctrl", "control", "a", "c", "x", "v", "z", "y",
}
_TEXT_FIELD_TYPES = {"edit", "document", "combobox", "spinner"}


def chat_app(window_title: str) -> str:
    """The chat program a window belongs to, or an empty text."""
    match = _CHAT_APP_RE.search(window_title or "")
    return match.group(1).lower() if match else ""


def release_held_modifiers() -> List[str]:
    """Releases Ctrl, Alt, Shift, and Win keys on Windows so nothing stays stuck after panic abort."""
    names = ["ctrl", "alt", "shift", "lwin", "rwin"]
    if sys.platform != "win32":
        return names
    try:
        user32 = ctypes.windll.user32
        KEYEVENTF_KEYUP = 0x0002
        for vk in _MODIFIER_VKS:
            user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
    except Exception as e:
        logger.debug("Modifier release failed: %s", e)
    return names


class PanicKillSwitch:
    """
    Global abort latch triggered by pressing Esc twice within `double_esc_window_s`
    (default 1.0 s) OR by verbal stop ("stop" / "থামো") OR UI Stop button.
    """

    def __init__(
        self,
        *,
        double_esc_window_s: float = 1.0,
        release_fn: Optional[Callable[[], List[str]]] = None,
    ) -> None:
        self._window_s = max(0.2, float(double_esc_window_s))
        self._release_fn = release_fn or release_held_modifiers
        self._lock = threading.Lock()
        self._last_esc_ts: float = -1e9
        self._aborted: bool = False
        self._abort_reason: Optional[str] = None
        self._callbacks: List[Callable[[str], None]] = []
        self._poll_thread: Optional[threading.Thread] = None
        self._stop_polling = threading.Event()

    @property
    def is_aborted(self) -> bool:
        with self._lock:
            return self._aborted

    @property
    def abort_reason(self) -> Optional[str]:
        with self._lock:
            return self._abort_reason

    def register_callback(self, cb: Callable[[str], None]) -> None:
        with self._lock:
            self._callbacks.append(cb)

    def reset(self) -> None:
        with self._lock:
            self._aborted = False
            self._abort_reason = None
            self._last_esc_ts = -1e9

    def trigger_abort(self, reason: str = "manual_stop") -> List[str]:
        with self._lock:
            self._aborted = True
            self._abort_reason = reason
            cbs = list(self._callbacks)
        released = self._release_fn()
        logger.warning("PANIC ABORT triggered (%s); released modifiers=%s", reason, released)
        for cb in cbs:
            try:
                cb(reason)
            except Exception as e:
                logger.debug("Panic callback error: %s", e)
        return released

    def record_esc_press(self, *, now: Optional[float] = None) -> bool:
        """
        Records a single Escape key press. Returns True and fires abort if a second
        Escape occurs within `double_esc_window_s` (1.0 s).
        """
        ts = time.monotonic() if now is None else float(now)
        should_abort = False
        with self._lock:
            if (ts - self._last_esc_ts) <= self._window_s:
                should_abort = True
                self._last_esc_ts = -1e9
            else:
                self._last_esc_ts = ts
        if should_abort:
            self.trigger_abort(reason="double_esc_panic")
            return True
        return False

    def start_background_listener(self, poll_interval_s: float = 0.03) -> bool:
        """Starts a lightweight Windows polling loop watching `VK_ESCAPE` transitions."""
        if sys.platform != "win32":
            return False
        with self._lock:
            if self._poll_thread and self._poll_thread.is_alive():
                return True
            self._stop_polling.clear()

        def _loop() -> None:
            user32 = ctypes.windll.user32
            was_down = False
            while not self._stop_polling.is_set():
                try:
                    is_down = bool(user32.GetAsyncKeyState(_VK_ESCAPE) & 0x8000)
                    if is_down and not was_down:
                        self.record_esc_press()
                    was_down = is_down
                except Exception:
                    pass
                time.sleep(poll_interval_s)

        t = threading.Thread(target=_loop, daemon=True, name="panic-esc-guard")
        with self._lock:
            self._poll_thread = t
        t.start()
        return True

    def stop_background_listener(self) -> None:
        self._stop_polling.set()
        t = self._poll_thread
        if t and t.is_alive():
            t.join(timeout=0.5)


class HardcodedSafetyGate:
    """
    Deterministic Python policy gate (never left to an LLM).
    Blocks risky computer-use actions unless backed by a valid single-use
    `core_security.confirm_tokens` token.
    """

    @staticmethod
    def evaluate(action: ComputerUseAction) -> Tuple[bool, Optional[str]]:
        """Returns (requires_confirmation, reason)."""
        if action.is_password_field:
            return True, "password_or_credential_field"

        # Inspect target label and query
        label_blob = " ".join(
            part for part in (action.target_label or "", action.target_query or "") if part
        ).strip()
        pressed = {k.strip().lower() for k in action.keys if k.strip()}
        only_edits = action.action == ComputerUseActionType.PRESS_KEYS and bool(pressed) and pressed <= _EDITING_KEYS
        if label_blob and not only_edits:
            for pat, reason in _RISKY_LABEL_PATTERNS:
                if action.action == ComputerUseActionType.TYPE_TEXT and reason not in _TYPING_REASONS:
                    continue
                if pat.search(label_blob):
                    return True, reason

        # Inspect typed text for destructive shell patterns
        if action.action == ComputerUseActionType.TYPE_TEXT and action.text:
            for pat, reason in _RISKY_TEXT_PATTERNS:
                if pat.search(action.text):
                    return True, reason

        # Inspect key combinations (Ctrl+Q, Alt+F4, Ctrl+W, Shift+Delete, etc.)
        if action.action == ComputerUseActionType.PRESS_KEYS and action.keys:
            norm = {canonical_key(k) for k in action.keys if k.strip()}
            for combo, reason in _RISKY_KEY_COMBOS:
                if all(k in norm for k in combo):
                    return True, reason

        return False, None

    @staticmethod
    def is_command_prompt(focus: "FocusInfo") -> bool:
        """True when typed text would be run as a command (a terminal or the Windows Run box)."""
        window_class, title = focus.window_class.lower(), focus.window_title.strip().lower()
        return (
            window_class in _COMMAND_WINDOW_CLASSES
            or (window_class == "#32770" and title == "run")
            or bool(_COMMAND_FOCUS_RE.search(focus.name))
        )

    @staticmethod
    def evaluate_focus(action: ComputerUseAction, focus: "FocusInfo") -> Tuple[bool, Optional[str]]:
        """Checks where the keys go: password fields, Delete outside a text field, and Enter where it sends something."""
        if focus.is_password and action.action == ComputerUseActionType.TYPE_TEXT:
            return True, "password_or_credential_field"
        pressed = {k.strip().lower() for k in action.keys}
        if pressed & {"delete", "del"} and focus.control_type not in _TEXT_FIELD_TYPES:
            return True, "deleting_files_or_data"
        presses_enter = "\n" in (action.text or "") or any(k.strip().lower() in ("enter", "return") for k in action.keys)
        if presses_enter and _MESSAGING_WINDOW_RE.search(focus.window_title):
            return True, "sending_message_or_email"
        return False, None


panic_kill_switch = PanicKillSwitch()
safety_gate = HardcodedSafetyGate()
