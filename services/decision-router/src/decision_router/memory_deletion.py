"""
Deleting memories for good. It cannot be undone, so it takes two steps: Jarvis says what would go, and the user's yes in a
later turn lets it happen. The model cannot give that yes itself, because both steps in one turn are refused.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional
import unicodedata

import httpx

from core_security.http_tls import shared_ssl_context
from decision_router.config import settings

_VALID_SECONDS = 600.0
_MAX_NAMED = 8
_YES_WORDS = (
    "yes yeah yep sure ok okay confirm confirmed please go ahead do it delete them all remove "
    "ha haa hae hya hyan ji thik ache koro kore dao dau daw diba muche felo felao shob sob "
    "হ্যাঁ হ্যা হুম হুঁ জি ওকে ঠিক আছে আচ্ছা করো কর করে দাও দেও মুছে ফেলো ফেল ডিলিট সব সবগুলো গুলো জার্ভিস jarvis"
)


def _composed(text: str) -> str:
    return unicodedata.normalize("NFC", text).lower()


_YES = frozenset(_composed(_YES_WORDS).split())


def is_yes(words: str) -> bool:
    """True when a short answer is nothing but agreement. A longer sentence, or one with a 'no' in it, is not."""
    said = re.sub(r"[.,!?।'\"…-]+", " ", _composed(words)).split()
    return 0 < len(said) <= 6 and all(word in _YES for word in said)


def _automation(method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=15.0) as client:
        response = client.request(method, path, json=body)
    if response.status_code == 404:
        return {}  # it is gone already
    response.raise_for_status()
    return response.json() if response.content else {}


@dataclass
class _Request:
    turn: str
    expires: float
    entries: Dict[str, str] = field(default_factory=dict)  # id -> content
    everything: Optional[bool] = None  # clean the archive; True empties it


class MemoryDeletions:
    """What waits for the user's yes, per conversation."""

    def __init__(self, call: Callable[..., Dict[str, Any]] = _automation) -> None:
        self._call = call
        self._waiting: Dict[str, _Request] = {}
        self._lock = threading.Lock()

    def is_waiting(self, conversation: str) -> bool:
        with self._lock:
            return self._current(conversation) is not None

    def ask_entry(self, conversation: str, turn: str, entry_id: str, content: str) -> str:
        """Several entries named in one turn wait together."""
        with self._lock:
            request = self._current(conversation)
            if request is None or request.turn != turn or request.everything is not None:
                request = self._start(conversation, turn)
            request.entries[entry_id] = content
            names: List[str] = list(request.entries.values())
        more = f"\n…and {len(names) - _MAX_NAMED} more" if len(names) > _MAX_NAMED else ""
        listed = "\n".join(f"- {name}" for name in names[:_MAX_NAMED])
        return f"This would be deleted for good and cannot be undone:\n{listed}{more}\nShall I delete it?"

    def ask_archive(self, conversation: str, turn: str, *, everything: bool) -> str:
        found = self._call("POST", "/api/v1/memory/archive/clean", {"confirmed": False, "everything": everything})
        if not found["removable"]:
            return "The archive is empty." if everything else f"Nothing useless is in the archive. {found['kept']} entries are worth keeping."
        with self._lock:
            self._start(conversation, turn).everything = everything
        if everything:
            return f"All {found['removable']} archived memories would be deleted for good, also old facts and preferences. This cannot be undone. Shall I do it?"
        return (
            f"{found['removable']} archived entries are only old session notes and copies. They would be deleted for good; "
            f"{found['kept']} facts, preferences and rules stay. Shall I do it?"
        )

    def confirm(self, conversation: str, turn: str) -> Dict[str, Any]:
        with self._lock:
            request = self._current(conversation)
            if request is None:
                return {"ok": False, "message": "Nothing was deleted: nothing is waiting for a yes. Say first what should go."}
            if not turn or request.turn == turn:
                return {"ok": False, "message": "Nothing was deleted yet: ask the user and wait for their answer."}
            del self._waiting[conversation]
        if request.everything is not None:
            done = self._call("POST", "/api/v1/memory/archive/clean", {"confirmed": True, "everything": request.everything})
            return {"ok": True, "message": f"Deleted {done['removed']} archived memories for good."}
        for entry_id in request.entries:
            self._call("DELETE", f"/api/v1/memory/{entry_id}")
        return {"ok": True, "message": "Deleted for good: " + "; ".join(request.entries.values())}

    def _start(self, conversation: str, turn: str) -> _Request:
        request = self._waiting[conversation] = _Request(turn, time.monotonic() + _VALID_SECONDS)
        return request

    def _current(self, conversation: str) -> Optional[_Request]:
        request = self._waiting.get(conversation)
        if request and request.expires < time.monotonic():
            del self._waiting[conversation]
            return None
        return request


memory_deletions = MemoryDeletions()
