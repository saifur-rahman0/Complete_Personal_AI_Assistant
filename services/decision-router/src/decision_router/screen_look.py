"""Lets typed chat look at the screen once: a picture with private windows blacked out goes to the model with the question."""

from __future__ import annotations

import logging
import threading
from typing import Any, Dict

from contracts.tasks.models import AgentRole
from decision_router.activity import agent_activity
from decision_router.agents.orchestrator import character_store
from decision_router.classifiers.llm_extractor import LOOK_AT_SCREEN, llm_extractor

__all__ = ["LOOK_AT_SCREEN", "look_at_screen"]

logger = logging.getLogger("decision_router.screen_look")
_IMAGE_FORMATS = {"jpeg", "webp", "png"}
_IMAGE_WIDTH = 1280
_capture_lock = threading.Lock()


def _capture() -> tuple[str, str]:
    """One picture of the main monitor as (base64, mime type). Leaves the Screen switch as it was."""
    from windows_agent.actions.screen_stream import screen_stream_service as screen

    with _capture_lock:
        consent_before, width_before = screen.screen_consent_granted, screen.max_width
        screen.set_consent(True)
        screen.max_width = _IMAGE_WIDTH
        try:
            packet = screen.capture_frame(include_unchanged=True, include_image=True)
        finally:
            screen.max_width = width_before
            screen.set_consent(consent_before)
    if not packet.image_base64 or packet.format not in _IMAGE_FORMATS:
        raise RuntimeError("no picture of the screen came back")
    return packet.image_base64, f"image/{packet.format}"


def look_at_screen(args: Dict[str, Any]) -> str:
    """Answers one question about what is on the screen right now."""
    question = str(args.get("question") or "").strip() or "What is on the screen?"
    if not character_store.get().screen_auto_enabled:
        return "I may not look at the screen by myself: turn on 'Jarvis may turn on Screen himself' in Settings first."
    with agent_activity(AgentRole.SCREEN_AGENT.value, "Look at the screen") as activity:
        try:
            image, mime_type = _capture()
        except Exception as e:
            logger.warning("Could not capture the screen: %s", e)
            activity.failed, activity.summary = True, f"Could not take a picture of the screen: {e}"
            return "I could not take a picture of the screen just now."
        answer = llm_extractor.answer_about_image(question, image, mime_type)
        if not answer:
            activity.failed, activity.summary = True, "Took a picture, but the model did not answer"
            return "I took a look, but the model did not answer. Please ask me again in a moment."
        activity.summary = f"Looked at the screen to answer: {question[:120]}"
        return answer
