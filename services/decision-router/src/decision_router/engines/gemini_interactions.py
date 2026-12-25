"""Gemini Interactions API for computer use: https://aistudio.google.com/docs/computer-use

Every request carries the whole conversation and asks Google not to store it (`store: false`), because it holds
pictures of the user's screen.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
from typing import Any, Callable, Dict, List, Optional

import httpx

from core_security.http_tls import shared_ssl_context
from decision_router.config import settings

logger = logging.getLogger("decision_router.engines.gemini_interactions")

_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
_API_REVISION = "2026-05-20"
# Only models that also look for hidden instructions in the screenshots (3.5 Flash-Lite and later).
_FALLBACK_MODELS = ("gemini-3.8-flash", "gemini-4-hydrogen")
_TIMEOUT_S = 60.0
_POLL_S = 0.2
_RETRY_WAITS_S = (2.0, 6.0)
_BUSY = {429, 500, 502, 503, 504}


class ComputerUseUnavailable(RuntimeError):
    """No model answered. The text says why, in words for the user."""


def _problem_of(response: httpx.Response) -> str:
    try:
        return str(response.json()["error"]["message"])[:300]
    except (ValueError, KeyError, TypeError):
        return f"HTTP {response.status_code}"


class ComputerUseConversation:
    """One goal. Another model can take over in the middle, as long as it gets all earlier steps unchanged."""

    def __init__(self, *, pause: Callable[[float], None], client_factory: Optional[Callable[..., Any]] = None) -> None:
        self._pause = pause  # waits, and ends the work when the user says stop meanwhile
        self._missing: set[str] = set()
        self._client_factory = client_factory or (lambda **kw: httpx.Client(verify=shared_ssl_context(), **kw))
        self.model: Optional[str] = None  # the one that answered last

    def _models(self) -> List[str]:
        """Best first. One that does not exist for this key is not asked again."""
        wanted = [self.model or settings.COMPUTER_USE_MODEL, settings.COMPUTER_USE_MODEL, *_FALLBACK_MODELS]
        return [m for m in dict.fromkeys(wanted) if m not in self._missing]

    def _post(self, client: Any, body: Dict[str, Any]) -> httpx.Response:
        """An answer can take a minute. A stop does not wait for it; what still arrives is thrown away."""
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="computer-use")
        try:
            request = pool.submit(client.post, _URL, json=body)
            while not request.done():
                self._pause(_POLL_S)
            return request.result()
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    def next_steps(self, history: List[Dict[str, Any]], *, system: str, tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Sends everything so far and returns the new steps of the model."""
        if not settings.GEMINI_API_KEY:
            raise ComputerUseUnavailable("There is no Gemini API key, and working on the screen needs one.")
        headers = {
            "x-goog-api-key": settings.GEMINI_API_KEY, "Api-Revision": _API_REVISION, "Content-Type": "application/json",
        }
        body = {"input": history, "tools": tools, "system_instruction": system, "store": False}
        problem = ""
        with self._client_factory(timeout=_TIMEOUT_S, headers=headers) as client:
            for wait in (*_RETRY_WAITS_S, None):
                for model in self._models():
                    try:
                        response = self._post(client, {"model": model, **body})
                    except httpx.HTTPError as e:
                        problem = f"Google could not be reached ({type(e).__name__})"
                        continue
                    if response.status_code == 200:
                        self.model = model
                        return self._steps_of(response.json())
                    problem = _problem_of(response)
                    logger.warning("Computer use with %s: HTTP %s", model, response.status_code)
                    if response.status_code == 404:
                        self._missing.add(model)
                    elif response.status_code not in _BUSY:
                        # Also Google's safety refusals. Asking another model until one agrees would be the wrong way out.
                        raise ComputerUseUnavailable(f"Google refused the request: {problem}")
                if wait is not None:
                    self._pause(wait)
        raise ComputerUseUnavailable(f"The model for screen work does not answer: {problem}")

    @staticmethod
    def _steps_of(data: Dict[str, Any]) -> List[Dict[str, Any]]:
        steps = [s for s in data.get("steps") or [] if isinstance(s, dict)]
        if not steps or data.get("status") in ("failed", "cancelled"):
            error = data.get("error")
            detail = error.get("message") if isinstance(error, dict) else error
            raise ComputerUseUnavailable(f"The model stopped: {str(detail or data.get('status') or 'no answer')[:300]}")
        return steps
