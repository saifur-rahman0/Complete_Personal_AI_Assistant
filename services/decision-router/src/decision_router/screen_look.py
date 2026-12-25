"""Lets typed chat look at the screen once: a picture with private windows blacked out goes to the model with the question."""

from __future__ import annotations

import logging
from typing import Any, Dict

from contracts.tasks.models import AgentRole
from decision_router.activity import agent_activity
from decision_router.agents.orchestrator import character_store
from decision_router.classifiers.llm_extractor import LOOK_AT_SCREEN, llm_extractor
from decision_router.screen_control import capture_picture

__all__ = ["LOOK_AT_SCREEN", "look_at_screen"]

logger = logging.getLogger("decision_router.screen_look")


def _capture() -> tuple[str, str]:
    """One picture of the main monitor as (base64, mime type)."""
    picture = capture_picture()
    return picture.data, picture.mime_type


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
