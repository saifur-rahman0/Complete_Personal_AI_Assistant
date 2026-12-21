import logging
import time
from typing import Any, Dict, List, Optional
import httpx
from contracts.router.models import IntentType, RouteDecision, RouteRequest
from decision_router.config import settings

logger = logging.getLogger("decision_router.gemini_decision")

_DECISIONS_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"

_AGENT_TO_INTENT: Dict[str, tuple[IntentType, str]] = {
    "file_agent": (IntentType.FILE_MANAGEMENT, "windows-agent"),
    "desktop_agent": (IntentType.DESKTOP_AUTOMATION, "windows-agent"),
    "research_agent": (IntentType.WEB_RESEARCH, "web-research"),
    "scheduler_agent": (IntentType.REMINDER, "automation-service"),
    "memory_agent": (IntentType.GENERAL_QUERY, "automation-service"),
    "companion_chat": (IntentType.GENERAL_QUERY, "llm-chat"),
}


class GeminiDecisionSupervisor:
    """
    Fast single-pass multimodal routing & proactive supervisor powered by `gemini-decision-2`.
    Evaluates typed `choice`, `noul`, and `score` questions in ~150 ms with 0 output tokens.
    """

    def __init__(self) -> None:
        self._down_until: float = 0.0

    def is_enabled(self) -> bool:
        return (
            bool(settings.GEMINI_API_KEY)
            and settings.USE_DECISION_SUPERVISOR
            and time.monotonic() >= self._down_until
        )

    def _create_decision(self, shared_input: str, questions: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not self.is_enabled():
            return None

        payload = {
            "model": settings.GEMINI_DECISION_MODEL or "gemini-decision-2",
            "input": shared_input,
            "questions": questions,
        }
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": settings.GEMINI_API_KEY or "",
        }
        try:
            with httpx.Client(timeout=4.0, headers=headers) as client:
                resp = client.post(_DECISIONS_URL, json=payload)
                if resp.status_code in (429, 500, 502, 503, 504):
                    self._down_until = time.monotonic() + 20.0
                    logger.warning("Gemini Decision 2 returned %s; cooling down 20s.", resp.status_code)
                    return None
                resp.raise_for_status()
                return resp.json().get("answers") or {}
        except Exception as e:
            self._down_until = time.monotonic() + 15.0
            logger.debug("Gemini Decision 2 unavailable (%s); using local fallback.", e)
            return None

    def classify_work(
        self,
        req: RouteRequest,
        *,
        confidence_threshold: float = 0.55,
    ) -> Optional[RouteDecision]:
        t0 = time.perf_counter()
        history_snip = ""
        if req.history:
            turns = [
                f"{'User' if h.get('role') == 'user' else 'Companion'}: {str(h.get('text', ''))[:160]}"
                for h in req.history[-3:]
                if h.get("text")
            ]
            if turns:
                history_snip = "Recent Context:\n" + "\n".join(turns) + "\n\n"

        shared_input = f"{history_snip}Device: {req.device_context}\nCurrent User Request: {req.prompt}"
        questions = {
            "primary_agent": {
                "type": "choice",
                "instructions": "Which specialized worker agent owns the user's primary request?",
                "criteria": {
                    "file_agent": "Search, list, open, read, copy, move, rename, delete, organize files, or create folders on C/D/E/F drives (English or Bangla: কপি, ফোল্ডার তৈরি)",
                    "desktop_agent": "Check CPU/RAM/battery/open windows telemetry or launch/close Windows apps",
                    "research_agent": "Search the internet, crawl URLs, or summarize live online web information",
                    "scheduler_agent": "Create or schedule timed reminders and alarms (English or Bangla: ডাক দিও, মনে করিয়ে দিও, রিমাইন্ডার)",
                    "memory_agent": "Explicitly save or recall user facts, preferences, or long-term notes",
                    "companion_chat": "Natural friendship conversation, greetings, questions, or emotional check-ins without local tools",
                },
            },
            "multi_agent": {
                "type": "noul",
                "instructions": "Does this request combine 2+ distinct tasks needing multiple parallel agents?",
            },
            "needs_file_agent": {"type": "noul", "instructions": "Does this involve local files or folders?"},
            "needs_desktop_agent": {"type": "noul", "instructions": "Does this involve system telemetry or desktop apps?"},
            "needs_research_agent": {"type": "noul", "instructions": "Does this involve online web research?"},
            "needs_scheduler_agent": {"type": "noul", "instructions": "Does this involve setting a reminder?"},
            "priority": {
                "type": "choice",
                "instructions": "Assign execution priority for the background task queue.",
                "criteria": {
                    "critical": "Urgent alert, safety/system problem, or immediate cancellation",
                    "high": "Interactive user command expected right away",
                    "normal": "Standard assistant file, research, or reminder work",
                    "low": "Background maintenance, passive summary, or non-urgent cleanup",
                },
            },
            "requires_deep_extraction": {
                "type": "noul",
                "instructions": "Are file paths or ambiguous references missing and needing LLM argument extraction?",
            },
            "requires_approval": {
                "type": "noul",
                "instructions": "Does this require destructive file deletion, OS shutdown, or closing running apps?",
            },
        }

        answers = self._create_decision(shared_input, questions)
        if not answers:
            return None

        primary_ans = answers.get("primary_agent") or {}
        primary_role = str(primary_ans.get("choice") or "companion_chat")
        conf = float(primary_ans.get("confidence") or 0.0)
        if conf < confidence_threshold:
            return None

        intent, target_service = _AGENT_TO_INTENT.get(
            primary_role, (IntentType.GENERAL_QUERY, "llm-chat")
        )
        priority = str((answers.get("priority") or {}).get("choice") or "normal")
        multi_flag = float((answers.get("multi_agent") or {}).get("noul") or 0.0) >= 0.68
        needs_deep = float((answers.get("requires_deep_extraction") or {}).get("noul") or 0.0) >= 0.65
        requires_approval = float((answers.get("requires_approval") or {}).get("noul") or 0.0) >= 0.70

        multi_roles: List[str] = []
        role_checks = [
            ("needs_file_agent", "file_agent"),
            ("needs_desktop_agent", "desktop_agent"),
            ("needs_research_agent", "research_agent"),
            ("needs_scheduler_agent", "scheduler_agent"),
        ]
        for q_key, r_name in role_checks:
            if float((answers.get(q_key) or {}).get("noul") or 0.0) >= 0.68:
                multi_roles.append(r_name)
        if primary_role not in ("companion_chat", "memory_agent") and primary_role not in multi_roles:
            multi_roles.insert(0, primary_role)
        if not multi_flag and len(multi_roles) > 1:
            multi_roles = [primary_role] if primary_role != "companion_chat" else multi_roles[:1]

        action_map = {
            "research_agent": "search_web",
            "scheduler_agent": "create_reminder",
            "companion_chat": "chat_completion",
            "memory_agent": "chat_completion",
        }
        structured_action = action_map.get(primary_role)
        payload: Dict[str, Any] = {}
        if primary_role == "desktop_agent":
            # Ensure desktop_agent always resolves a valid DesktopActionType (never chat_completion)
            from decision_router.classifiers.system_one import system_one_classifier
            desk_hit = system_one_classifier._match_quick_desktop(req.prompt)
            if desk_hit:
                structured_action, desk_payload, _ = desk_hit
                payload.update(desk_payload)
            elif any(w in req.prompt.lower() for w in ("cpu", "ram", "battery", "telemetry", "system status", "system health")):
                structured_action = "system_telemetry"
                payload["action"] = "system_telemetry"
            elif any(w in req.prompt.lower() for w in ("open windows", "list windows", "running windows")):
                structured_action = "list_windows"
                payload["action"] = "list_windows"
            else:
                structured_action = None
        if primary_role == "research_agent":
            payload["query"] = req.prompt
        elif primary_role in ("companion_chat", "memory_agent"):
            payload["prompt"] = req.prompt
        if requires_approval:
            payload["require_approval"] = True

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return RouteDecision(
            intent=intent,
            confidence=round(min(1.0, max(0.0, conf)), 3),
            target_service=target_service,
            agent_role=primary_role,
            priority=priority,
            multi_agent_roles=multi_roles,
            requires_deep_reasoning=needs_deep or primary_role in ("file_agent", "desktop_agent"),
            structured_action=structured_action,
            structured_payload=payload,
            latency_ms=latency_ms,
        )

    def evaluate_proactive_checkin(
        self,
        snapshot_summary: str,
        *,
        memory_context: str = "",
    ) -> Dict[str, Any]:
        """
        Decides whether the living character should speak unprompted based on PC activity,
        task completions, or device health. Falls back safely to deterministic thresholds.
        """
        shared_input = (
            f"User Workstation Activity & Condition:\n{snapshot_summary}\n\n"
            f"Relevant Companion Memory:\n{memory_context[:600] if memory_context else 'None'}"
        )
        questions = {
            "should_speak": {
                "type": "noul",
                "instructions": "Should the companion proactively speak to the user right now like a caring friend?",
                "criteria": {
                    "true_description": "A milestone task completed, battery is critically low, CPU is spiking heavily, or the user worked hours continuously without a break.",
                    "false_description": "User is casually browsing/working normally and recently checked in.",
                },
            },
            "mood": {
                "type": "choice",
                "instructions": "Select the most natural emotional tone for the companion.",
                "criteria": {
                    "caring": "Gentle empathy when user has worked very long hours",
                    "concerned": "Warm concern for low battery or extreme system load",
                    "happy": "Warm pride/cheerfulness when background work succeeds",
                    "playful": "Light friendly banter for casual milestones",
                    "calm": "Quiet steady check-in",
                },
            },
            "urgency": {
                "type": "choice",
                "instructions": "Urgency level of this check-in.",
                "criteria": {
                    "low": "Casual observation or friendly reminder",
                    "normal": "Helpful status report or wellness nudge",
                    "high": "Critically low battery or failed urgent background task",
                },
            },
        }
        answers = self._create_decision(shared_input, questions)
        if not answers:
            return {"should_speak": True, "mood": "caring", "urgency": "normal", "confidence": 0.75}

        speak_prob = float((answers.get("should_speak") or {}).get("noul") or 0.0)
        mood = str((answers.get("mood") or {}).get("choice") or "caring")
        urgency = str((answers.get("urgency") or {}).get("choice") or "normal")
        return {
            "should_speak": speak_prob >= 0.55,
            "speak_probability": round(speak_prob, 3),
            "mood": mood,
            "urgency": urgency,
        }


gemini_decision_supervisor = GeminiDecisionSupervisor()
