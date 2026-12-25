"""
Which screen actions wait for the user's yes, and when a yes also covers the next ones.

Only sending in a chat program is covered by an earlier yes, and only within one voice conversation. Everything else
that is risky (deleting, paying, posting publicly, submitting a form, closing programs) is asked every time.
"""

from collections import OrderedDict
from dataclasses import dataclass
import re
import time
from typing import Any, Callable, Optional, Set, Tuple
import unicodedata
from uuid import uuid4

_CONFIRM_SECONDS = 120.0
_MAX_PENDING = 4


def _composed(text: str) -> str:
    return unicodedata.normalize("NFC", text)


_FILLER = r"(?:হ্যাঁ|হ্যা|হুম|জি|ওকে|ওকেই|ঠিক আছে|আচ্ছা|জার্ভিস|আমি|তোমাকে|মেসেজটা|মেসেজ|টা|এটা|yes|yeah|ok|okay|jarvis|please|ha|ami|tomake|message|ta|i)"
_YES = (
    r"(?:অনুমতি (?:দিলাম|দিচ্ছি|দিয়েছি|দিয়ে দিলাম)|পারমিশন (?:দিলাম|দিচ্ছি|দিয়েছি)|পাঠাও|পাঠিয়ে দাও|পাঠিয়ে দেন|সেন্ড করো|সেন্ড করে দাও|সেন্ড কর"
    r"|onumoti dilam|permission dilam|pathao|pathiye dao|send koro|send kore dao|send it|send|allow|allow it|i allow it|go ahead)"
)
_SPOKEN_YES = re.compile(_composed(rf"^(?:{_FILLER}\s+)*{_YES}(?:\s+{_FILLER})*$"), re.IGNORECASE)


def is_spoken_yes(words: str) -> bool:
    """True when the whole sentence is a clear yes to sending. 'পাঠাও না' or a longer request is not."""
    plain = " ".join(re.sub(r"[.,!?।'\"…-]+", " ", _composed(words)).split())
    return bool(_SPOKEN_YES.match(plain))


@dataclass
class PendingAction:
    confirm_id: str
    action: Any
    expires: float
    chat: str = ""  # the chat program a message is waiting in
    text: str = ""  # the message, as far as it is known
    # Set when the screen agent waits for the answer and does the action itself. It hears False when nobody answers.
    answer: Optional[Callable[[bool], None]] = None

    def refuse(self) -> None:
        if self.answer is not None:
            self.answer(False)


def _same_request(one: Any, other: Any) -> bool:
    def key(action: Any) -> Tuple[Any, ...]:
        return action.action, tuple(k.lower() for k in action.keys), action.text, action.target_query, action.x, action.y

    return key(one) == key(other)


class ScreenApprovals:
    """The approvals of one voice conversation."""

    def __init__(self) -> None:
        self._pending: "OrderedDict[str, PendingAction]" = OrderedDict()
        self._chats: Set[str] = set()

    def ask(self, action: Any, *, chat: str = "", text: str = "") -> Tuple[PendingAction, bool]:
        """Registers an action that needs a yes. The second value is False when exactly this is already waiting."""
        self._drop_expired()
        for waiting in [p for p in self._pending.values() if p.answer is None]:
            # Clicking Send while Enter is already waiting would be the same message twice.
            same_message = bool(chat and text) and (waiting.chat, waiting.text) == (chat, text)
            if same_message or _same_request(waiting.action, action):
                waiting.expires = time.monotonic() + _CONFIRM_SECONDS
                return waiting, False
        return self._add(PendingAction(f"confirm_{uuid4().hex[:10]}", action, 0.0, chat, text)), True

    def ask_for(self, action: Any, answer: Callable[[bool], None]) -> PendingAction:
        """Registers a question whose answer goes to the one who asked. A spoken yes does not count for it."""
        self._drop_expired()
        return self._add(PendingAction(f"confirm_{uuid4().hex[:10]}", action, 0.0, answer=answer))

    def _add(self, pending: PendingAction) -> PendingAction:
        pending.expires = time.monotonic() + _CONFIRM_SECONDS
        self._pending[pending.confirm_id] = pending
        while len(self._pending) > _MAX_PENDING:
            self._pending.popitem(last=False)[1].refuse()
        return pending

    @property
    def any_waiting(self) -> bool:
        self._drop_expired()
        return bool(self._pending)

    def take(self, confirm_id: str) -> Optional[PendingAction]:
        """Removes a waiting action, so that it can run once at most. None when it is unknown or too old."""
        self._drop_expired()
        return self._pending.pop(confirm_id, None)

    def drop_all(self) -> None:
        """After a stop, pressing an older Allow button must do nothing."""
        dropped = list(self._pending.values())
        self._pending.clear()
        for pending in dropped:
            pending.refuse()

    def waiting_message(self) -> Optional[PendingAction]:
        """The message that a spoken yes would send. None when it is not clear which one is meant."""
        self._drop_expired()
        messages = [p for p in self._pending.values() if p.chat]
        return messages[0] if len(messages) == 1 else None

    def allow_chat(self, chat: str) -> None:
        if chat:
            self._chats.add(chat)

    def covers(self, chat: str) -> bool:
        return bool(chat) and chat in self._chats

    def _drop_expired(self) -> None:
        now = time.monotonic()
        for confirm_id in [i for i, p in self._pending.items() if p.expires < now]:
            self._pending.pop(confirm_id).refuse()
