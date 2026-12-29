from datetime import datetime, timezone
import logging
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, status
import httpx
from core_security.http_tls import shared_ssl_context
from pydantic import BaseModel, Field
from contracts.router.models import IntentType, RouteDecision, RouteRequest
from contracts.tasks.models import AgentRole, TaskCreateRequest, TaskPriority, TaskResponse, TaskStatus, TaskTargetDevice
from decision_router.agents.file_agent import (
    autonomous_file_agent,
    extract_episode_code,
    normalize_drive_letter,
)
from decision_router.activity import agent_activity
from decision_router.agents.orchestrator import agent_orchestrator, character_store
from decision_router.agents.supervisor_brain import supervisor_brain
from decision_router.classifiers.instant_grammar import instant_grammar
from decision_router.classifiers.laya_classifier import neural_laya_classifier
from decision_router.classifiers.llm_extractor import llm_extractor
from decision_router.classifiers.system_one import system_one_classifier
from decision_router.config import settings
from decision_router.desktop_tool import build_desktop_payload
from decision_router.entertainment_tool import MANAGE_ENTERTAINMENT, entertainment_title, is_entertainment_request, run_entertainment
from decision_router.jobs import jobs
from decision_router.memory_deletion import is_yes, memory_deletions
from decision_router.memory_tool import CHAT, MANAGE_MEMORY, is_memory_deletion_request, run_memory
from decision_router.notes_tool import MANAGE_NOTES, is_note_request, note_title, run_notes
from decision_router.skill_tool import MANAGE_SKILL, run_skill, skill_title
from decision_router.planner_tool import MANAGE_PLANNER, fix_bangla, is_planner_request, planner_title, repeat_label, repeat_rule, run_planner, without_ids
from decision_router.screen_look import LOOK_AT_SCREEN, look_at_screen
from decision_router.visuals import SHOW_VISUAL, is_drawing, is_visual_request, make_visual, publish_visual
from decision_router.memory_coordinator import memory_coordinator

_INTENT_TO_AGENT_ROLE: Dict[IntentType, str] = {
    IntentType.FILE_MANAGEMENT: AgentRole.FILE_AGENT.value,
    IntentType.DESKTOP_AUTOMATION: AgentRole.DESKTOP_AGENT.value,
    IntentType.WEB_RESEARCH: AgentRole.RESEARCH_AGENT.value,
    IntentType.REMINDER: AgentRole.SCHEDULER_AGENT.value,
    IntentType.GENERAL_QUERY: "companion_chat",
}

logger = logging.getLogger("decision_router.api")

# Opening an application is only reported once its window is there, which can take a few seconds.
_DESKTOP_WAIT_SECONDS = 9.0
_SLOW_ACTIONS_WAIT_SECONDS = {
    "play_video": 16.0,  # it is searched for, opened, and watched until it plays
    "run_allowlisted_command": 22.0,  # systeminfo alone takes about ten seconds
}
router = APIRouter(prefix="/api/v1/router", tags=["router"])


def _sanitize_file_action_payload(action: str, payload: Dict[str, Any], prompt: str = "") -> Dict[str, Any]:
    """Strips accidental CMD/PowerShell strings (e.g. `dir "D:\\" /ad /b`, `| findstr`) from path/pattern fields."""
    out = dict(payload or {})
    for key in ("directory_path", "source_path", "destination_path"):
        val = out.get(key)
        if not isinstance(val, str):
            continue
        cleaned = val.strip()
        if re.match(r"^(?:dir|ls|cmd|powershell)\b", cleaned, re.IGNORECASE) or " /" in cleaned or "|" in cleaned:
            m_quoted = re.search(r'"([A-Za-z]:\\[^"]*)"', cleaned)
            m_drive = re.search(r"([A-Za-z]:\\[^\s|\"']*)", cleaned)
            if m_quoted:
                cleaned = m_quoted.group(1)
            elif m_drive:
                cleaned = m_drive.group(1)
            else:
                drive = normalize_drive_letter(cleaned) or normalize_drive_letter(prompt)
                cleaned = f"{drive}:\\" if drive else str(Path.home() / "Downloads")
        out[key] = cleaned

    pat = out.get("pattern")
    if isinstance(pat, str) and (
        re.search(r"\b(?:dir|findstr|grep)\b", pat, re.IGNORECASE) or "|" in pat
    ):
        m_q = re.search(r'"([^"]+)"\s*$', pat.split("|")[-1])
        out["pattern"] = f"*{m_q.group(1)}*" if m_q else "*"

    if action in ("list_directory", "search_files") and not out.get("directory_path"):
        drive = normalize_drive_letter(prompt)
        out["directory_path"] = f"{drive}:\\" if drive else str(Path.home() / "Downloads")
    return out


class DispatchResponse(BaseModel):
    decision: RouteDecision
    task: Optional[TaskResponse] = Field(default=None, description="Created task if dispatched")
    message: str


@router.post(
    "/classify",
    response_model=RouteDecision,
    summary="Classify user prompt into intent and structured tool call",
)
def classify_prompt(req: RouteRequest, use_neural: Optional[bool] = None) -> RouteDecision:
    prompt_clean = req.prompt.strip()
    prompt_lower = prompt_clean.lower()

    # 0. Fast-path conversational greetings, identity, and pleasantries (<0.01ms, 0 tokens)
    if (
        re.match(r"^(hi|hello|hey|greetings|howdy|good\s+(morning|afternoon|evening))[!.,? ]*$", prompt_lower)
        or any(q == prompt_lower.rstrip("?!., ") for q in ["who are you", "what can you do", "help", "capabilities", "what are you", "how are you", "thank you", "thanks", "thanks a lot", "great job", "awesome"])
    ):
        return RouteDecision(
            intent=IntentType.GENERAL_QUERY,
            confidence=1.0,
            target_service="llm-chat",
            requires_deep_reasoning=False,
            structured_action="chat_completion",
            structured_payload={"prompt": prompt_clean},
            latency_ms=0.01,
        )

    # Requests for a drawing go to the model, whatever the drawing is about ("a chart of my folders" is not a file search).
    # So does everything about notes, about deleting memories, and about reminders and tasks beyond setting one simple reminder.
    if any(
        is_for_model(prompt_clean)
        for is_for_model in (is_visual_request, is_planner_request, is_note_request, is_entertainment_request, is_memory_deletion_request)
    ):
        return RouteDecision(
            intent=IntentType.GENERAL_QUERY,
            confidence=0.9,
            target_service="llm-chat",
            agent_role=_INTENT_TO_AGENT_ROLE.get(IntentType.GENERAL_QUERY, "companion_chat"),
            requires_deep_reasoning=True,
            structured_action="chat_completion",
            structured_payload={"prompt": prompt_clean},
        )

    # 1. Neural Laya or Fast Heuristic System One decision
    active_use_neural = use_neural if use_neural is not None else settings.USE_NEURAL_LAYA
    if active_use_neural and neural_laya_classifier.is_available():
        decision = neural_laya_classifier.classify(req)
    else:
        decision = system_one_classifier.classify(req)

    if decision.agent_role == "supervisor":
        decision.agent_role = _INTENT_TO_AGENT_ROLE.get(decision.intent, "companion_chat")

    # Ensure REMINDER decisions always have valid title + trigger_at in local timezone
    if decision.intent == IntentType.REMINDER:
        if not decision.structured_action:
            decision.structured_action = "create_reminder"
        payload_rem = dict(decision.structured_payload or {})
        if not payload_rem.get("trigger_at"):
            parsed_rem = system_one_classifier._extract_reminder_payload(req.prompt)
            payload_rem = {**parsed_rem, **payload_rem}
        if not payload_rem.get("parsed_time_explicit") and settings.ONLINE_LLM_PROVIDER != "none":
            llm_rem = llm_extractor.extract_reminder_parameters(req.prompt, history=req.history)
            if llm_rem and llm_rem.get("trigger_at"):
                payload_rem["trigger_at"] = llm_rem["trigger_at"]
                if llm_rem.get("title"):
                    payload_rem["title"] = llm_rem["title"]
        decision.structured_payload = payload_rem

    # 2. If System One requires deep reasoning or has low confidence, try LLM extraction for file candidates
    prompt_lower = req.prompt.lower()
    has_file_history = any(
        ("file" in h.get("text", "").lower() or "[" in h.get("text", "") or "found" in h.get("text", "").lower())
        for h in req.history[-3:]
    ) if req.history else False

    is_non_file_intent = decision.intent in (
        IntentType.WEB_RESEARCH,
        IntentType.DESKTOP_AUTOMATION,
        IntentType.REMINDER,
    )
    is_file_candidate = (
        not is_non_file_intent
        and (
            decision.intent == IntentType.FILE_MANAGEMENT
            or any(w in prompt_lower for w in [
                "file", "folder", "directory", "download", "document", "desktop", "pdf",
                "doc", "docx", "txt", "xlsx", "csv", "image", "photo", "video",
                "resume", "invoice", "receipt", "organize", "sort", "move", "clean"
            ])
            or (has_file_history and any(w in prompt_lower for w in [
                "open", "read", "view", "see", "show", "preview", "delete", "remove", "rename", "first", "second", "last", "it", "that", "which"
            ]))
        )
    )
    if is_file_candidate and (
        decision.intent == IntentType.FILE_MANAGEMENT
        and (
            decision.requires_deep_reasoning
            or decision.confidence < settings.CONFIDENCE_THRESHOLD
            or (
                decision.structured_action in ("copy_file", "move_file", "create_folder")
                and not (decision.structured_payload or {}).get("destination_path")
                and not (decision.structured_payload or {}).get("directory_path")
            )
        )
    ):
        # Prioritize zero-token Neural Laya decision classifier before LLM
        if active_use_neural and neural_laya_classifier.is_available():
            laya_decision = neural_laya_classifier.classify(req)
            if laya_decision.intent == IntentType.FILE_MANAGEMENT and not laya_decision.requires_deep_reasoning:
                return laya_decision

        # Only fallback to LLM if explicitly configured and Laya is unavailable
        if settings.ONLINE_LLM_PROVIDER != "none":
            llm_params = llm_extractor.extract_file_parameters(req.prompt, history=req.history)
            if llm_params and "action" in llm_params:
                action = llm_params["action"]
                # Validate required parameters per action
                if action == "search_indexed_files":
                    decision.intent = IntentType.FILE_MANAGEMENT
                    decision.confidence = 0.96
                    decision.target_service = "windows-agent"
                    decision.structured_action = "search_indexed_files"
                    decision.structured_payload = {
                        "query": llm_params.get("pattern") or llm_params.get("file_path") or req.prompt,
                        "folder_hint": llm_params.get("directory_path"),
                        "drive_letter": normalize_drive_letter(llm_params.get("directory_path") or req.prompt),
                    }
                elif action in ("read_file", "open_file", "rename_file", "delete_file") and not (llm_params.get("file_path") or llm_params.get("path")):
                    pass
                elif action in ("copy_file", "move_file") and not llm_params.get("destination_path"):
                    pass
                elif action == "create_folder" and re.search(r"\b(copy|duplicate|move|transfer)\b|(কপি|সরাও|পাঠা)", req.prompt, re.IGNORECASE):
                    # Compound create+copy/move must flow to multi-argument tool calling rather than dropping copy
                    decision.structured_action = None
                else:
                    llm_params = _sanitize_file_action_payload(action, llm_params, req.prompt)
                    if action == "copy_file" and "require_approval" not in llm_params:
                        llm_params["require_approval"] = False
                    decision.intent = IntentType.FILE_MANAGEMENT
                    decision.confidence = 0.95
                    decision.target_service = "windows-agent"
                    decision.structured_action = action
                    decision.structured_payload = llm_params

    if (
        decision.intent == IntentType.FILE_MANAGEMENT
        and not decision.structured_action
        and not re.search(r"\b(copy|move|delete|remove|rename|create folder|organize|open|read)\b|(কপি|সরাও|ডিলিট|রিনেম)", req.prompt, re.IGNORECASE)
        and (
            normalize_drive_letter(req.prompt) is not None
            or extract_episode_code(req.prompt) is not None
            or re.search(r"(বাজেট|গত\s*মাস|last\s+month|folder|ফোল্ডার|ভিতরে|কোনটা|কোথায়|কোথায়|which\s+file|inside)", req.prompt, re.IGNORECASE)
        )
    ):
        decision.structured_action = "search_indexed_files"
        decision.structured_payload = {
            "query": req.prompt,
            "drive_letter": normalize_drive_letter(req.prompt),
        }

    return decision


def _format_local_file_reply(prompt: str, files: List[Dict[str, Any]], folder: str = "Downloads") -> str:
    """
    Zero-token, instant, deterministic markdown file results formatter.
    Generates clickable markdown links `• [filename](file:///path) — size` that
    the Flutter dynamic_chat_bubble.dart parses into interactive cards with Quick Actions.
    """
    if not files:
        return f"No matching files found in **{folder}**."

    count = len(files)
    header = f"Found **{count}** matching file{'s' if count != 1 else ''} in **{folder}**:\n"
    lines = [header]
    for f in files[:25]:
        name = f.get("name", "file")
        path = f.get("path", "")
        # Normalize path for markdown file link
        norm_path = path.replace("\\", "/")
        if not norm_path.startswith("/"):
            norm_path = "/" + norm_path
        size = f.get("size_formatted", "")
        size_tag = f" — {size}" if size else ""
        lines.append(f"• [{name}](file://{norm_path}){size_tag}")

    if count > 25:
        lines.append(f"\n_...and {count - 25} more files._")

    return "\n".join(lines)


def _format_conversational_response(
    prompt: str,
    history: Optional[List[Dict[str, Any]]] = None,
    language_mode: str = "bangla_mixed",
    voice_mode: bool = False,
    emotional_intensity: float = 0.65,
    device_context: str = "windows",
    memory_context: Optional[str] = None,
) -> str:
    lower = prompt.strip().lower()

    # 1. Zero-token fast-path for common greetings, identity, and appreciation
    if re.search(r"^(hi|hello|hey|greetings|howdy|good\s+(morning|afternoon|evening))\b", lower):
        if "morning" in lower:
            return "Good morning! Hello! I am Jarvis, glad to catch up with you. What's on your mind today?"
        if "afternoon" in lower:
            return "Good afternoon! Hello! I am Jarvis, ready whenever you are. How is your day going?"
        if "evening" in lower:
            return "Good evening! Hello! I am Jarvis. Hope your day went well—how can I help tonight?"
        return (
            "Hello! I am Jarvis, your personal AI companion. It's always good to hear from you. "
            "How can I make things easier for you today?"
        )

    if any(q in lower for q in ["who are you", "what can you do", "help", "capabilities", "what are you"]):
        if voice_mode:
            return (
                "I'm Jarvis, your personal companion across your computer and phone. "
                "I can chat with you naturally in English or Bangla, search and organize your files, "
                "monitor system health, set reminders, or research things online. Just tell me what you need."
            )
        return (
            "I'm Jarvis, your personal AI companion across your workstation and phone. Here's how I can help:\n"
            "• File & Folder Management (organizing, searching, moving files)\n"
            "• Desktop Automation (monitoring CPU/battery, launching/closing apps)\n"
            "• Scheduled Reminders & Contextual Memory\n"
            "• SSRF-Safe Web Research\n"
            "Try saying 'Find my PDFs in Downloads' or just talk to me naturally!"
        )

    if re.search(r"\b(thank|thanks|great job|awesome|good job|dhonnobad|ধন্যবাদ)\b", lower):
        return "You're always welcome! Anytime you need a hand, I'm right here."

    if "how are you" in lower or "kemon acho" in lower or "কেমন আছ" in lower:
        return "I'm doing great, thank you for asking! Everything is running smoothly here. How are you doing today?"

    # 2. Recall Working/STM/LTM/Archival memory & working reasoning, then call LLM
    if memory_context is None:
        memory_context = memory_coordinator.recall_for_prompt(
            prompt,
            history=history,
            device_context=device_context,
        )
    llm_reply = llm_extractor.generate_chat_response(
        prompt,
        history=history,
        language_mode=language_mode,
        voice_mode=voice_mode,
        emotional_intensity=emotional_intensity,
        memory_context=memory_context,
        character_profile=character_store.get(),
    )
    if llm_reply:
        return llm_reply

    # 3. Fallback when LLM is unreachable or offline
    return (
        f"I heard you say \"{prompt}\", though my cloud conversation model isn't reachable right now. "
        "You can still ask me to organize Downloads, check system telemetry, or set a reminder."
    )


def _wait_for_task_completion(task_id: str, timeout_seconds: float = 3.0) -> Optional[TaskResponse]:
    """Polls task-service briefly for fast-completing actions so the chat receives live results immediately."""
    start = time.time()
    try:
        with httpx.Client(verify=shared_ssl_context(), base_url=settings.TASK_SERVICE_URL, timeout=timeout_seconds + 1.0) as client:
            while time.time() - start < timeout_seconds:
                time.sleep(0.15)
                resp = client.get(f"/api/v1/tasks/{task_id}")
                if resp.status_code == 200:
                    task = TaskResponse(**resp.json())
                    if task.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.AWAITING_APPROVAL):
                        return task
    except Exception as e:
        logger.warning(f"Error while polling task completion for {task_id}: {e}")
    return None


def _finalize_dispatch(
    req: RouteRequest,
    decision: RouteDecision,
    response: DispatchResponse,
) -> DispatchResponse:
    """Updates working memory, deepens companion bond/style mirroring, and schedules autonomous learning."""
    try:
        character_store.record_interaction(req.prompt, response.message)
        memory_coordinator.capture_explicit_fast_memories(
            prompt=req.prompt,
            source="auto_learned",
        )
        memory_coordinator.schedule_learning(
            user_prompt=req.prompt,
            assistant_reply=response.message,
            action_taken=decision.structured_action,
            source="auto_learned",
        )
    except Exception:
        pass
    return response


@router.post(
    "/dispatch",
    response_model=DispatchResponse,
    summary="Classify prompt and automatically create task in task-service",
)
def dispatch_prompt(req: RouteRequest) -> DispatchResponse:
    result = _dispatch_prompt_inner(req)
    return _finalize_dispatch(req, result.decision, result)


def _tool_call_to_decision(call: Dict[str, Any], base_decision: RouteDecision) -> Optional[RouteDecision]:
    """Maps a Gemini Native Function Call into a canonical RouteDecision for execution."""
    name = str(call.get("name") or "").strip()
    args = call.get("args") or {}
    prio = base_decision.priority or "normal"

    if name == "create_reminder":
        title = fix_bangla(str(args.get("title") or "Reminder").strip())
        raw_iso = str(args.get("trigger_at_iso") or "").strip()
        trigger_iso: Optional[str] = None
        if raw_iso:
            try:
                dt = datetime.fromisoformat(raw_iso.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
                trigger_iso = dt.astimezone(timezone.utc).isoformat()
            except ValueError:
                trigger_iso = None
        if not trigger_iso:
            trigger_iso = system_one_classifier._extract_reminder_payload(title)["trigger_at"]
        return RouteDecision(
            intent=IntentType.REMINDER,
            confidence=0.96,
            target_service="automation-service",
            agent_role=AgentRole.SCHEDULER_AGENT.value,
            priority=prio,
            structured_action="create_reminder",
            structured_payload={
                "title": title, "trigger_at": trigger_iso, "parsed_time_explicit": True, "repeat": repeat_rule(args),
            },
        )

    if name == MANAGE_PLANNER:
        return RouteDecision(
            intent=IntentType.REMINDER,
            confidence=0.96,
            target_service="mcp-hub",
            agent_role=AgentRole.SCHEDULER_AGENT.value,
            priority=prio,
            structured_action=MANAGE_PLANNER,
            structured_payload=dict(args),
        )

    if name == MANAGE_SKILL:
        return RouteDecision(
            intent=IntentType.GENERAL_QUERY,
            confidence=0.96,
            target_service="decision-router",
            agent_role=AgentRole.MEMORY_AGENT.value,
            priority=prio,
            structured_action=MANAGE_SKILL,
            structured_payload=dict(args),
        )

    if name == MANAGE_NOTES:
        return RouteDecision(
            intent=IntentType.GENERAL_QUERY,
            confidence=0.96,
            target_service="mcp-hub",
            agent_role=AgentRole.SCHEDULER_AGENT.value,
            priority=prio,
            structured_action=MANAGE_NOTES,
            structured_payload=dict(args),
        )

    if name == MANAGE_ENTERTAINMENT:
        return RouteDecision(
            intent=IntentType.GENERAL_QUERY,
            confidence=0.96,
            target_service="mcp-hub",
            agent_role=AgentRole.SCHEDULER_AGENT.value,
            priority=prio,
            structured_action=MANAGE_ENTERTAINMENT,
            structured_payload=dict(args),
        )

    if name == SHOW_VISUAL:
        return RouteDecision(
            intent=IntentType.GENERAL_QUERY,
            confidence=0.96,
            target_service="gateway",
            agent_role=base_decision.agent_role,
            priority=prio,
            structured_action=SHOW_VISUAL,
            structured_payload=dict(args),
        )

    if name == "copy_files":
        payload = {k: v for k, v in args.items() if v is not None}
        payload.setdefault("require_approval", False)
        return RouteDecision(
            intent=IntentType.FILE_MANAGEMENT,
            confidence=0.96,
            target_service="windows-agent",
            agent_role=AgentRole.FILE_AGENT.value,
            priority=prio,
            structured_action="copy_file",
            structured_payload=payload,
        )

    if name == "create_folder":
        return RouteDecision(
            intent=IntentType.FILE_MANAGEMENT,
            confidence=0.96,
            target_service="windows-agent",
            agent_role=AgentRole.FILE_AGENT.value,
            priority=prio,
            structured_action="create_folder",
            structured_payload={"directory_path": args.get("directory_path")},
        )

    if name == "search_indexed_files":
        return RouteDecision(
            intent=IntentType.FILE_MANAGEMENT,
            confidence=0.96,
            target_service="windows-agent",
            agent_role=AgentRole.FILE_AGENT.value,
            priority=prio,
            structured_action="search_indexed_files",
            structured_payload={k: v for k, v in args.items() if v is not None},
        )

    if name == "search_or_list_files":
        act = str(args.get("action") or "search_files")
        if act not in ("search_files", "list_directory"):
            act = "search_files"
        clean_payload = _sanitize_file_action_payload(
            act,
            {
                "directory_path": args.get("directory_path"),
                "pattern": args.get("pattern") or "*",
                "recursive": act == "search_files",
            },
        )
        return RouteDecision(
            intent=IntentType.FILE_MANAGEMENT,
            confidence=0.95,
            target_service="windows-agent",
            agent_role=AgentRole.FILE_AGENT.value,
            priority=prio,
            structured_action=act,
            structured_payload=clean_payload,
        )

    if name == "manage_file":
        act = str(args.get("action") or "open_file")
        payload = {k: v for k, v in args.items() if k != "action" and v is not None}
        return RouteDecision(
            intent=IntentType.FILE_MANAGEMENT,
            confidence=0.95,
            target_service="windows-agent",
            agent_role=AgentRole.FILE_AGENT.value,
            priority=prio,
            structured_action=act,
            structured_payload=payload,
        )

    if name == "desktop_action":
        payload = build_desktop_payload(args)
        if payload is None:
            return None
        return RouteDecision(
            intent=IntentType.DESKTOP_AUTOMATION,
            confidence=0.95,
            target_service="windows-agent",
            agent_role=AgentRole.DESKTOP_AGENT.value,
            priority=prio,
            structured_action=payload["action"],
            structured_payload=payload,
        )

    if name == MANAGE_MEMORY:
        return RouteDecision(
            intent=IntentType.GENERAL_QUERY,
            confidence=0.95,
            target_service="automation-service",
            agent_role=AgentRole.MEMORY_AGENT.value,
            priority=prio,
            structured_action=MANAGE_MEMORY,
            structured_payload={k: v for k, v in args.items() if v is not None},
        )

    if name == LOOK_AT_SCREEN:
        return RouteDecision(
            intent=IntentType.DESKTOP_AUTOMATION,
            confidence=0.95,
            target_service="windows-agent",
            agent_role=AgentRole.SCREEN_AGENT.value,
            priority=prio,
            structured_action=LOOK_AT_SCREEN,
            structured_payload={"question": str(args.get("question") or base_decision.structured_payload.get("prompt") or "")},
        )

    if name == "web_research":
        return RouteDecision(
            intent=IntentType.WEB_RESEARCH,
            confidence=0.95,
            target_service="web-research",
            agent_role=AgentRole.RESEARCH_AGENT.value,
            priority=prio,
            structured_action="search_web",
            structured_payload={"query": str(args.get("query") or "")},
        )
    return None


def _draw_visual(args: Dict[str, Any]) -> str:
    """Shows a diagram or picture in the app and returns the chat reply for it."""
    try:
        visual = make_visual(args)
    except ValueError as e:
        logger.info("Diagram from the model was not usable: %s", e)
        if is_drawing(args):
            return "I could not draw that picture right now, so nothing new is in the Visual tab. Please ask me again in a minute."
        return "I tried to draw that, but the diagram came out incomplete. Please ask me again."
    if not publish_visual(visual):
        return "I made the diagram, but could not send it to the app."
    return visual.summary or f"Here it is in the Visual tab: {visual.title}"


def _stop_background_work(prompt: str) -> Optional[DispatchResponse]:
    """A typed "stop" stops what the agents are doing. None when it is something else, or when nothing is running."""
    command = instant_grammar.parse(prompt)
    if command is None or command.kind != "panic_stop":
        return None
    stopped = jobs.stop_all()
    if not stopped:
        return None
    what = "\n".join(f"- {job.goal[:120]}" for job in stopped)
    return DispatchResponse(
        decision=RouteDecision(
            intent=IntentType.GENERAL_QUERY, confidence=1.0, target_service="decision-router", agent_role=AgentRole.SUPERVISOR.value
        ),
        message=f"Stopped {len(stopped)} background job(s). Steps that were already done stay done.\n{what}",
    )


def _dispatch_prompt_inner(req: RouteRequest, *, allow_multi_agent: bool = True) -> DispatchResponse:
    if allow_multi_agent and (stopped := _stop_background_work(req.prompt)):
        return stopped
    if memory_deletions.is_waiting(CHAT) and is_yes(req.prompt):
        confirmed = RouteDecision(
            intent=IntentType.GENERAL_QUERY, confidence=1.0, target_service="automation-service",
            agent_role=AgentRole.MEMORY_AGENT.value, structured_action=MANAGE_MEMORY, structured_payload={"operation": "confirm_delete"},
        )
        return _execute_single_decision(req, confirmed)
    try:
        decision = classify_prompt(req)
    except Exception as e:
        logger.warning(f"Classification encountered an error ({e}); gracefully falling back to System One.")
        decision = system_one_classifier.classify(req)

    # Parallel multi-agent fan-out when 2+ distinct roles are assigned
    if allow_multi_agent and len(decision.multi_agent_roles) > 1:
        multi_out = agent_orchestrator.run_multi_agent(
            req=req,
            decision=decision,
            single_dispatch_fn=lambda sub_r: _dispatch_prompt_inner(sub_r, allow_multi_agent=False),
        )
        if multi_out:
            return DispatchResponse(
                decision=decision,
                task=multi_out.get("primary_task"),
                message=multi_out["combined_message"],
            )

    return _execute_single_decision(req, decision)


def _execute_single_decision(req: RouteRequest, decision: RouteDecision, *, allow_tool_calling: bool = True) -> DispatchResponse:
    if decision.structured_action == SHOW_VISUAL:
        return DispatchResponse(decision=decision, task=None, message=_draw_visual(decision.structured_payload))

    try:
        task_prio = TaskPriority(str(decision.priority or "normal").lower())
    except ValueError:
        task_prio = TaskPriority.NORMAL

    # If it is a file management action for the Windows agent, create the task (or run autonomous indexed lookup)
    if decision.intent == IntentType.FILE_MANAGEMENT and decision.structured_action:
        if decision.structured_action == "search_indexed_files":
            pl = dict(decision.structured_payload or {})
            try:
                res = autonomous_file_agent.resolve_file_query(
                    prompt=req.prompt,
                    query=str(pl.get("query") or req.prompt),
                    folder_hint=pl.get("folder_hint"),
                    drive_letter=pl.get("drive_letter"),
                    file_type=pl.get("file_type"),
                    media_kind=pl.get("media_kind"),
                    date_hint=pl.get("date_hint"),
                    limit=int(pl.get("limit") or 12),
                )
                raw_msg = str(res.get("message") or "No matching files found.")
                msg = supervisor_brain.verify_worker_outcome(
                    prompt=req.prompt,
                    worker_role=AgentRole.FILE_AGENT.value,
                    worker_message=raw_msg,
                    task_status=(res.get("task").status.value if res.get("task") else None),
                )
                return DispatchResponse(
                    decision=decision,
                    task=res.get("task"),
                    message=msg,
                )
            except Exception as e:
                return DispatchResponse(
                    decision=decision,
                    task=None,
                    message=f"File Agent search encountered an error: {e}",
                )

        # Validate that single-file actions have an actual target file path
        if decision.structured_action in ("open_file", "read_file", "delete_file", "rename_file"):
            f_path = (decision.structured_payload or {}).get("file_path") or (decision.structured_payload or {}).get("path")
            if not f_path:
                action_name = decision.structured_action.replace("_", " ")
                return DispatchResponse(
                    decision=decision,
                    task=None,
                    message=f"Which file would you like me to {action_name}? Please specify the filename or search for files first.",
                )

        sanitized_pl = _sanitize_file_action_payload(
            decision.structured_action,
            dict(decision.structured_payload or {}),
            req.prompt,
        )
        task_payload = {
            "action": decision.structured_action,
            **sanitized_pl,
        }

        task_create = TaskCreateRequest(
            title=f"File Action: {decision.structured_action.replace('_', ' ').title()}",
            description=req.prompt,
            target_device=TaskTargetDevice.WINDOWS,
            priority=task_prio,
            agent_role=AgentRole.FILE_AGENT,
            payload=task_payload,
        )
        agent_orchestrator.mark_worker_started(AgentRole.FILE_AGENT.value, task_title=task_create.title)

        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.TASK_SERVICE_URL, timeout=5.0) as client:
                resp = client.post("/api/v1/tasks", json=task_create.model_dump())
                resp.raise_for_status()
                created_task = TaskResponse(**resp.json())
                agent_orchestrator.mark_worker_started(
                    AgentRole.FILE_AGENT.value, task_id=created_task.id, task_title=task_create.title
                )

                # Await quick task completion for instant results in chat
                completed = _wait_for_task_completion(created_task.id, timeout_seconds=12.0)
                if completed and completed.status == TaskStatus.COMPLETED:
                    agent_orchestrator.mark_worker_finished(
                        AgentRole.FILE_AGENT.value, summary=completed.result_summary
                    )
                    files_list = (completed.result_data or {}).get("files", [])
                    folder_label = (completed.result_data or {}).get("folder", "Downloads")
                    local_file_reply = None
                    if files_list and decision.structured_action in ("search_files", "list_directory"):
                        # Format locally with zero tokens and zero latency
                        local_file_reply = _format_local_file_reply(
                            prompt=req.prompt,
                            files=files_list,
                            folder=folder_label,
                        )

                    return DispatchResponse(
                        decision=decision,
                        task=completed,
                        message=local_file_reply or completed.result_summary or f"Task '{completed.title}' completed successfully.",
                    )
                elif completed and completed.status == TaskStatus.AWAITING_APPROVAL:
                    agent_orchestrator.mark_worker_finished(
                        AgentRole.FILE_AGENT.value, summary="Awaiting user approval", awaiting_approval=True
                    )
                    return DispatchResponse(
                        decision=decision,
                        task=completed,
                        message=f"Action '{created_task.title}' requires your authorization. Please check Pending Approvals. (Task ID: {created_task.id})",
                    )
                elif completed and completed.status == TaskStatus.FAILED:
                    if decision.structured_action in ("list_directory", "search_files"):
                        recovery = autonomous_file_agent.resolve_file_query(
                            prompt=req.prompt,
                            query=req.prompt,
                            folder_hint=str(sanitized_pl.get("directory_path") or ""),
                            drive_letter=normalize_drive_letter(str(sanitized_pl.get("directory_path") or req.prompt)),
                        )
                        if recovery.get("source") != "not_found":
                            msg_rec = str(recovery.get("message") or "")
                            agent_orchestrator.mark_worker_finished(AgentRole.FILE_AGENT.value, summary=msg_rec[:160])
                            return DispatchResponse(
                                decision=decision,
                                task=recovery.get("task") or completed,
                                message=msg_rec,
                            )
                    agent_orchestrator.mark_worker_finished(
                        AgentRole.FILE_AGENT.value, summary=completed.error_message, failed=True
                    )
                    return DispatchResponse(
                        decision=decision,
                        task=completed,
                        message=f"Action failed: {completed.error_message or 'Unknown error'}",
                    )

                return DispatchResponse(
                    decision=decision,
                    task=created_task,
                    message=f"Dispatched task '{created_task.title}' to Windows Agent (Task ID: {created_task.id})",
                )
        except Exception as e:
            agent_orchestrator.mark_worker_finished(AgentRole.FILE_AGENT.value, summary=str(e), failed=True)
            logger.warning(f"Could not forward to task-service: {e}")
            return DispatchResponse(
                decision=decision,
                task=None,
                message=f"Classified successfully, but task-service is unreachable: {e}",
            )

    if decision.structured_action == LOOK_AT_SCREEN:
        # The user's own words come along, so that the answer is in their language.
        wanted = str((decision.structured_payload or {}).get("question") or "").strip()
        look_args = {"question": f"{req.prompt}\n(What to look for: {wanted})" if wanted and wanted != req.prompt else req.prompt}
        return DispatchResponse(decision=decision, task=None, message=look_at_screen(look_args))

    if decision.structured_action == MANAGE_MEMORY:
        memory_args = dict(decision.structured_payload or {})
        if memory_args.get("operation") in ("forget", "restore", "delete") and not memory_args.get("content"):
            memory_args.setdefault("item", req.prompt)  # the user's own words say which memory is meant
        # One message of the user is one turn, so a yes has to come in another message.
        outcome = run_memory(memory_args, turn=f"{len(req.history)}:{req.prompt}")
        return DispatchResponse(decision=decision, task=None, message=without_ids(outcome["message"]))

    if decision.structured_action == MANAGE_PLANNER:
        planner_args = decision.structured_payload or {}
        with agent_activity(AgentRole.SCHEDULER_AGENT.value, planner_title(planner_args)) as activity:
            outcome = run_planner(planner_args, said=req.prompt)
            activity.summary, activity.failed = without_ids(outcome["message"]), not outcome["ok"]
        return DispatchResponse(decision=decision, task=None, message=without_ids(outcome["message"]))

    if decision.structured_action == MANAGE_SKILL:
        skill_args = decision.structured_payload or {}
        with agent_activity(AgentRole.MEMORY_AGENT.value, skill_title(skill_args)) as activity:
            outcome = run_skill(skill_args)
            activity.summary, activity.failed = outcome["message"][:200], not outcome["ok"]
        return DispatchResponse(decision=decision, task=None, message=outcome["message"])

    if decision.structured_action == MANAGE_NOTES:
        note_args = decision.structured_payload or {}
        with agent_activity(AgentRole.SCHEDULER_AGENT.value, note_title(note_args)) as activity:
            outcome = run_notes(note_args)
            activity.summary, activity.failed = without_ids(outcome["message"]), not outcome["ok"]
        return DispatchResponse(decision=decision, task=None, message=without_ids(outcome["message"]))

    if decision.structured_action == MANAGE_ENTERTAINMENT:
        ent_args = decision.structured_payload or {}
        with agent_activity(AgentRole.SCHEDULER_AGENT.value, entertainment_title(ent_args)) as activity:
            outcome = run_entertainment(ent_args)
            activity.summary, activity.failed = outcome["message"][:300], not outcome["ok"]
        return DispatchResponse(decision=decision, task=None, message=outcome["message"])

    # If it is a reminder, dispatch to automation-service
    if decision.intent == IntentType.REMINDER:
        reminder_payload = decision.structured_payload or {}
        reminder_create = {
            "title": reminder_payload.get("title", req.prompt),
            "description": req.prompt,
            "trigger_at": reminder_payload.get("trigger_at"),
            "repeat": reminder_payload.get("repeat"),
            "target_device": "any",
        }

        agent_orchestrator.mark_worker_started(AgentRole.SCHEDULER_AGENT.value, task_title=reminder_create["title"])
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=5.0) as client:
                resp = client.post("/api/v1/reminders", json=reminder_create)
                resp.raise_for_status()
                data = resp.json()
                local_label = str(data.get("trigger_at") or "")
                try:
                    dt_local = datetime.fromisoformat(local_label.replace("Z", "+00:00")).astimezone()
                    local_label = dt_local.strftime("%I:%M %p, %b %d (%Z)").lstrip("0")
                except Exception:
                    pass
                repeats = f", repeats {repeat_label(data['repeat'])}" if data.get("repeat") else ""
                msg = f"Scheduled reminder: '{data['title']}' (triggers at {local_label}{repeats})"
                agent_orchestrator.mark_worker_finished(AgentRole.SCHEDULER_AGENT.value, summary=msg)
                return DispatchResponse(
                    decision=decision,
                    task=None,
                    message=msg,
                )
        except Exception as e:
            agent_orchestrator.mark_worker_finished(AgentRole.SCHEDULER_AGENT.value, summary=str(e), failed=True)
            logger.warning(f"Could not forward to automation-service: {e}")
            return DispatchResponse(
                decision=decision,
                task=None,
                message=f"Reminder classified, but automation-service is unreachable: {e}",
            )

    # If it is a web research request, dispatch to web-research service
    if decision.intent == IntentType.WEB_RESEARCH:
        raw_query = decision.structured_payload.get("query", req.prompt)
        research_query = re.sub(
            r"^(?:search\s+the\s+web\s+for|web\s+research(?:\s+on|\s+for|\s+about)?|research(?:\s+about|\s+on|\s+for)?|search\s+online\s+for|look\s+up\s+online|find\s+on\s+the\s+internet\s+for)\s+",
            "",
            str(raw_query).strip(),
            flags=re.IGNORECASE,
        ).strip() or str(raw_query).strip()
        agent_orchestrator.mark_worker_started(AgentRole.RESEARCH_AGENT.value, task_title=research_query[:70])
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.WEB_RESEARCH_SERVICE_URL, timeout=15.0) as client:
                resp = client.post("/api/v1/research/search", json={"query": research_query, "max_sources": 3})
                resp.raise_for_status()
                data = resp.json()
                msg = f"Web Research: {data['summary']}"
                agent_orchestrator.mark_worker_finished(
                    AgentRole.RESEARCH_AGENT.value, summary=msg, failed=data.get("status") == "failed"
                )
                return DispatchResponse(
                    decision=decision,
                    task=None,
                    message=msg,
                )
        except Exception as e:
            agent_orchestrator.mark_worker_finished(AgentRole.RESEARCH_AGENT.value, summary=str(e), failed=True)
            logger.warning(f"Could not forward to web-research: {e}")
            return DispatchResponse(
                decision=decision,
                task=None,
                message=f"Web research classified, but web-research service is unreachable: {e}",
            )

    # If it is desktop automation, dispatch task to Windows Agent via task-service
    if decision.intent == IntentType.DESKTOP_AUTOMATION and decision.structured_action:
        from contracts.desktop.models import DesktopActionType

        valid_desktop_actions = {a.value for a in DesktopActionType}
        if decision.structured_action not in valid_desktop_actions:
            # Never enqueue chat_completion or invalid actions to windows-agent!
            logger.warning(
                "Blocked invalid desktop action '%s'; attempting quick desktop resolution or falling back to chat.",
                decision.structured_action,
            )
            desk_hit = system_one_classifier._match_quick_desktop(req.prompt)
            if desk_hit:
                act_name, desk_pl, _ = desk_hit
                decision = decision.model_copy(
                    update={"structured_action": act_name, "structured_payload": desk_pl}
                )
            else:
                decision = decision.model_copy(
                    update={
                        "intent": IntentType.GENERAL_QUERY,
                        "target_service": "llm-chat",
                        "structured_action": "chat_completion",
                        "structured_payload": {"prompt": req.prompt},
                    }
                )

    if decision.intent == IntentType.DESKTOP_AUTOMATION and decision.structured_action:
        task_payload = {
            "action": decision.structured_action,
            **decision.structured_payload,
        }

        task_create = TaskCreateRequest(
            title=f"Desktop Action: {decision.structured_action.replace('_', ' ').title()}",
            description=req.prompt,
            target_device=TaskTargetDevice.WINDOWS,
            priority=task_prio,
            agent_role=AgentRole.DESKTOP_AGENT,
            payload=task_payload,
        )
        agent_orchestrator.mark_worker_started(AgentRole.DESKTOP_AGENT.value, task_title=task_create.title)

        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.TASK_SERVICE_URL, timeout=5.0) as client:
                resp = client.post("/api/v1/tasks", json=task_create.model_dump())
                resp.raise_for_status()
                created_task = TaskResponse(**resp.json())

                # Await quick task completion for instant telemetry/status results in chat
                wait_s = _SLOW_ACTIONS_WAIT_SECONDS.get(decision.structured_action, _DESKTOP_WAIT_SECONDS)
                completed = _wait_for_task_completion(created_task.id, timeout_seconds=wait_s)
                if completed and completed.status == TaskStatus.COMPLETED:
                    agent_orchestrator.mark_worker_finished(
                        AgentRole.DESKTOP_AGENT.value, summary=completed.result_summary
                    )
                    return DispatchResponse(
                        decision=decision,
                        task=completed,
                        message=completed.result_summary or f"Action '{completed.title}' completed successfully.",
                    )
                elif completed and completed.status == TaskStatus.AWAITING_APPROVAL:
                    agent_orchestrator.mark_worker_finished(
                        AgentRole.DESKTOP_AGENT.value, summary="Awaiting user approval", awaiting_approval=True
                    )
                    return DispatchResponse(
                        decision=decision,
                        task=completed,
                        message=f"Action '{created_task.title}' requires your authorization. Please check Pending Approvals. (Task ID: {created_task.id})",
                    )
                elif completed and completed.status == TaskStatus.FAILED:
                    agent_orchestrator.mark_worker_finished(
                        AgentRole.DESKTOP_AGENT.value, summary=completed.error_message, failed=True
                    )
                    return DispatchResponse(
                        decision=decision,
                        task=completed,
                        message=f"Action failed: {completed.error_message or 'Unknown error'}",
                    )

                return DispatchResponse(
                    decision=decision,
                    task=created_task,
                    message=f"Dispatched desktop task '{created_task.title}' to Windows Agent (Task ID: {created_task.id})",
                )
        except Exception as e:
            agent_orchestrator.mark_worker_finished(AgentRole.DESKTOP_AGENT.value, summary=str(e), failed=True)
            logger.warning(f"Could not forward to task-service: {e}")
            return DispatchResponse(
                decision=decision,
                task=None,
                message=f"Desktop action classified, but task-service is unreachable: {e}",
            )

    if decision.intent == IntentType.GENERAL_QUERY or (
        decision.intent == IntentType.FILE_MANAGEMENT and not decision.structured_action
    ):
        # Main Agent (Supervisor) oversight & parallel multi-agent coordination
        if re.search(
            r"\b(which\s+agents?\s+(?:are|is)\s+(?:working|running|active)|agent\s+status|swarm\s+status|supervisor\s+status|database\s+status|index\s+status|pending\s+vectors?|show\s+(?:me\s+)?agent\s+thoughts|coordinate|superagent)\b"
            r"|(কোন\s*এজেন্ট.*(?:কাজ|চল)|এজেন্ট.*কি\s*করছে|সব\s*ঠিকমতো\s*(?:চলছে|হচ্ছে)|ডাটাবেজ.*(?:কি|কী)\s*আছে|সুপার\s*এজেন্ট|সব\s*এজেন্ট)",
            req.prompt,
            re.IGNORECASE,
        ):
            sup_out = supervisor_brain.answer_oversight_query(req.prompt, history=req.history)
            return DispatchResponse(
                decision=decision.model_copy(update={"agent_role": AgentRole.SUPERVISOR.value}),
                task=None,
                message=str(sup_out.get("message") or ""),
            )

        if decision.structured_action == "local_time_query":
            now_local = datetime.now().astimezone()
            time_12 = now_local.strftime("%I:%M %p").lstrip("0")
            date_str = now_local.strftime("%A, %B %d, %Y")
            has_bangla = bool(re.search(r"[\u0980-\u09FF]", req.prompt)) or "koyta" in req.prompt.lower()
            msg_time = (
                f"এখন স্থানীয় সময় {time_12} ({date_str})।"
                if has_bangla
                else f"It is currently {time_12} on {date_str}."
            )
            return DispatchResponse(
                decision=decision,
                task=None,
                message=msg_time,
            )

        # Gemini Native Function Calling: handles Bangla/English/Banglish tools + conversation in one pass
        recalled_memory: Optional[str] = None
        is_exact_greeting = (decision.confidence >= 0.99 and decision.structured_action == "chat_completion")
        if allow_tool_calling and not is_exact_greeting and settings.GEMINI_API_KEY and settings.ONLINE_LLM_PROVIDER != "none":
            recalled_memory = memory_coordinator.recall_for_prompt(
                req.prompt,
                history=req.history,
                device_context=req.device_context,
            )
            tool_res = llm_extractor.chat_with_tools(
                req.prompt,
                history=req.history,
                language_mode=req.language_mode,
                voice_mode=req.voice_mode,
                emotional_intensity=req.emotional_intensity,
                memory_context=recalled_memory,
                character_profile=character_store.get(),
            )
            if tool_res is not None:
                calls = tool_res.get("tool_calls") or []
                if calls:
                    tool_outputs: List[str] = []
                    primary_task: Optional[TaskResponse] = None
                    primary_decision: Optional[RouteDecision] = None
                    for call in calls:
                        mapped = _tool_call_to_decision(call, decision)
                        if mapped is None:
                            continue
                        exec_res = _execute_single_decision(req, mapped, allow_tool_calling=False)
                        if exec_res.message:
                            tool_outputs.append(exec_res.message)
                        if primary_task is None and exec_res.task is not None:
                            primary_task = exec_res.task
                        if primary_decision is None:
                            primary_decision = exec_res.decision
                    if tool_outputs:
                        return DispatchResponse(
                            decision=primary_decision or decision,
                            task=primary_task,
                            message="\n".join(tool_outputs),
                        )
                if tool_res.get("text"):
                    return DispatchResponse(
                        decision=decision,
                        task=None,
                        message=str(tool_res["text"]),
                    )

        conversational_reply = _format_conversational_response(
            req.prompt,
            history=req.history,
            language_mode=req.language_mode,
            voice_mode=req.voice_mode,
            emotional_intensity=req.emotional_intensity,
            device_context=req.device_context,
            memory_context=recalled_memory,
        )
        return DispatchResponse(
            decision=decision,
            task=None,
            message=conversational_reply,
        )

    return DispatchResponse(
        decision=decision,
        task=None,
        message=f"Prompt classified as '{decision.intent.value}'. No automated task created.",
    )

