import asyncio
import logging
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, TypeVar
from uuid import uuid4
from fastapi import APIRouter, HTTPException
import httpx
from core_security.http_tls import shared_ssl_context
from pydantic import BaseModel, Field

from contracts.companion import CharacterMood, CharacterProfile, DeviceActivitySnapshot, ProactiveCheckInEvent
from contracts.engine import EngineTelemetryRecord, EngineTelemetrySummary
from contracts.skills import SkillActivation, SkillCreateRequest, SkillSummary, SkillUpdateRequest
from contracts.gateway.models import GatewayEventType
from contracts.router.models import RouteRequest
from contracts.tasks.models import TaskCreateRequest, TaskPriority, TaskTargetDevice
from decision_router.agents.monitor_operative import MonitorOperativeStatus, monitor_operative
from decision_router.agents.orchestrator import agent_orchestrator, character_store
from decision_router.agents.supervisor_brain import supervisor_brain
from decision_router.api.routes.route import dispatch_prompt
from decision_router.classifiers.llm_extractor import llm_extractor
from decision_router.config import settings
from decision_router.engines import engine_telemetry
from decision_router.jobs import jobs
from decision_router.memory_coordinator import memory_coordinator
from decision_router.memory_tool import tidy_memory
from decision_router.skills import skill_registry, skill_store
from decision_router.voice.live_sessions import live_sessions

logger = logging.getLogger("decision_router.api.agents")
router = APIRouter(prefix="/api/v1/router", tags=["agents"])

T = TypeVar("T")

_PROACTIVE_LOCK = threading.Lock()
_LAST_REASON_CHECKIN_AT: Dict[str, float] = {}
_REASON_COOLDOWN_SECONDS: Dict[str, float] = {
    "high_cpu": 3600.0,
    "low_battery": 1800.0,
    "long_session": 3600.0,
}


class ReminderDueRequest(BaseModel):
    reminder_id: str = ""
    title: str
    description: Optional[str] = None
    trigger_at: Optional[str] = None
    device_id: str = "windows"


class CharacterPatchRequest(BaseModel):
    name: Optional[str] = None
    persona_tagline: Optional[str] = None
    warmth: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    playfulness: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    proactive_enabled: Optional[bool] = None
    awareness_enabled: Optional[bool] = None
    camera_awareness_enabled: Optional[bool] = None
    screen_auto_enabled: Optional[bool] = None
    confirm_every_message: Optional[bool] = None
    min_checkin_gap_minutes: Optional[int] = Field(default=None, ge=1, le=180)
    long_session_alert_hours: Optional[float] = Field(default=None, ge=0.25, le=24.0)
    high_cpu_threshold: Optional[float] = Field(default=None, ge=30.0, le=100.0)
    low_battery_threshold: Optional[int] = Field(default=None, ge=5, le=60)
    mood: Optional[CharacterMood] = None
    custom_persona: Optional[str] = None


class ProactiveEvaluateRequest(BaseModel):
    snapshot: DeviceActivitySnapshot
    reason: str = Field(default="awareness_monitor")
    completed_summary: Optional[str] = None
    user_busy_on_call: bool = False
    quiet_mode: bool = False
    recent_checkin_minutes_ago: Optional[float] = None


class ProactiveEvaluateResponse(BaseModel):
    triggered: bool
    event: Optional[ProactiveCheckInEvent] = None
    mood: CharacterMood = CharacterMood.CALM
    gate_reason: str = "no_trigger"


class WorkerReportRequest(BaseModel):
    role: str
    state: str = "working"
    task_id: Optional[str] = "idx_bg"
    task_title: Optional[str] = None
    summary: Optional[str] = None


@router.get("/agents/status", summary="Live status of all specialized worker agents & priority queue")
def get_agents_status() -> Dict[str, Any]:
    return agent_orchestrator.list_status()


@router.post("/agents/worker-report", summary="Report live background worker status (e.g. Cold File Indexer)")
def report_worker_status(req: WorkerReportRequest) -> Dict[str, Any]:
    worker = agent_orchestrator.report_external_activity(
        req.role,
        state=req.state,
        task_id=req.task_id,
        task_title=req.task_title,
        summary=req.summary,
    )
    return {"status": "ok", "worker": worker}


@router.get("/supervisor/overview", summary="Unified Main Agent read-only snapshot across all system databases")
def get_supervisor_overview() -> Dict[str, Any]:
    return supervisor_brain.hub.get_system_overview()


@router.get(
    "/monitor/status",
    response_model=MonitorOperativeStatus,
    summary="Get continuous monitor operative state and rolling compressed observations",
)
def get_monitor_status() -> MonitorOperativeStatus:
    return monitor_operative.get_status()


@router.post(
    "/monitor/tick",
    response_model=MonitorOperativeStatus,
    summary="Pull a live awareness observation (CPU, battery, active focus, pending cloud embeddings)",
)
def tick_monitor_operative() -> MonitorOperativeStatus:
    return monitor_operative.tick_from_hub(supervisor_brain.hub)


@router.get(
    "/engines/status",
    response_model=EngineTelemetrySummary,
    summary="Live HybridModelRouter engine health, cooldowns, fallback ladder, and telemetry summary",
)
def get_engines_status(recent_limit: int = 25) -> EngineTelemetrySummary:
    return llm_extractor._router.get_status_summary(recent_limit=recent_limit)


@router.get(
    "/engines/telemetry",
    response_model=List[EngineTelemetryRecord],
    summary="Recent model routing latency, token usage, and success/error records",
)
def get_engines_telemetry(limit: int = 50, engine_name: Optional[str] = None) -> List[EngineTelemetryRecord]:
    return engine_telemetry.recent(limit=limit, engine_name=engine_name)


@router.get(
    "/skills",
    response_model=List[SkillSummary],
    summary="List discovered agentskills.io skills (lightweight frontmatter metadata only)",
)
def list_skills() -> List[SkillSummary]:
    return skill_registry.list_skills()


@router.get("/skills/{skill_name}", response_model=SkillActivation, summary="One skill with its full instructions")
def activate_skill_endpoint(skill_name: str) -> SkillActivation:
    activated = skill_registry.activate(skill_name)
    if activated is None:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_name}' not found.")
    return activated


def _changed(work: Callable[[], T]) -> T:
    try:
        return work()
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.post("/skills", response_model=SkillActivation, status_code=201, summary="Add a skill")
def create_skill(req: SkillCreateRequest) -> SkillActivation:
    return _changed(lambda: skill_store.create(req.name, req.description, req.instructions_markdown, "user"))


@router.patch("/skills/{skill_name}", response_model=SkillActivation, summary="Change a skill; the former version is kept")
def update_skill(skill_name: str, req: SkillUpdateRequest) -> SkillActivation:
    return _changed(
        lambda: skill_store.change(skill_name, "user", description=req.description, instructions=req.instructions_markdown)
    )


@router.delete("/skills/{skill_name}", summary="Remove a skill; undo brings it back")
def remove_skill(skill_name: str) -> Dict[str, str]:
    return {"removed": _changed(lambda: skill_store.remove(skill_name))}


@router.post("/skills/{skill_name}/undo", response_model=SkillActivation, summary="Take the last change or removal back")
def undo_skill(skill_name: str) -> SkillActivation:
    return _changed(lambda: skill_store.undo(skill_name))


@router.get("/character", response_model=CharacterProfile, summary="Get the in-PC companion character profile")
def get_character_profile() -> CharacterProfile:
    return character_store.get()


@router.patch("/character", response_model=CharacterProfile, summary="Update companion personality & awareness preferences")
def update_character_profile(req: CharacterPatchRequest) -> CharacterProfile:
    updated = character_store.update(req.model_dump(exclude_none=True))
    agent_orchestrator.push_gateway_event(
        GatewayEventType.CHARACTER_STATE_CHANGED,
        {"character": updated.model_dump(mode="json")},
    )
    return updated


@router.post("/agents/dispatch-async", summary="Queue a background prompt into the multi-agent pipeline")
async def dispatch_async(req: RouteRequest) -> Dict[str, Any]:
    job_id = f"job_{uuid4().hex[:8]}"

    async def _bg() -> None:
        agent_orchestrator.mark_worker_started("supervisor", task_id=job_id, task_title=req.prompt[:70])
        answers: List[Any] = []

        def _work() -> Dict[str, Any]:
            answers.append(dispatch_prompt(req))
            return {"ok": True, "message": answers[0].message}

        try:
            out = await asyncio.to_thread(jobs.run, job_id, "supervisor", req.prompt, _work)
            if not answers:
                agent_orchestrator.mark_worker_finished("supervisor", summary=out["message"], failed=True)
                return
            res = answers[0]
            agent_orchestrator.mark_worker_finished("supervisor", summary=res.message)
            agent_orchestrator.push_gateway_event(
                GatewayEventType.AGENT_COMPLETED,
                {
                    "job_id": job_id,
                    "prompt": req.prompt,
                    "message": res.message,
                    "task": res.task.model_dump(mode="json") if res.task else None,
                    "speak_aloud": not req.voice_mode,
                },
                device_id=req.device_context,
            )
        except Exception as e:
            agent_orchestrator.mark_worker_finished("supervisor", summary=str(e), failed=True)

    asyncio.create_task(_bg())
    return {"status": "queued", "job_id": job_id, "prompt": req.prompt}


@router.post("/proactive/evaluate", response_model=ProactiveEvaluateResponse, summary="Evaluate whether the living character should speak proactively")
def evaluate_proactive(req: ProactiveEvaluateRequest) -> ProactiveEvaluateResponse:
    profile = character_store.get()
    if not profile.awareness_enabled or not profile.proactive_enabled:
        return ProactiveEvaluateResponse(triggered=False, mood=profile.mood, gate_reason="awareness_disabled")
    if req.quiet_mode or req.user_busy_on_call:
        return ProactiveEvaluateResponse(triggered=False, mood=profile.mood, gate_reason="user_quiet_or_busy")

    now_mono = time.monotonic()
    min_gap_sec = max(float(profile.min_checkin_gap_minutes), 15.0) * 60.0
    if not req.completed_summary:
        if req.recent_checkin_minutes_ago is not None and req.recent_checkin_minutes_ago < profile.min_checkin_gap_minutes:
            return ProactiveEvaluateResponse(triggered=False, mood=profile.mood, gate_reason="cooldown_active")
        with _PROACTIVE_LOCK:
            if (now_mono - _LAST_REASON_CHECKIN_AT.get("__global__", -1e9)) < min_gap_sec:
                return ProactiveEvaluateResponse(triggered=False, mood=profile.mood, gate_reason="cooldown_active")

    snap = req.snapshot
    triggers: List[str] = []
    fired_reason_keys: List[str] = []
    with _PROACTIVE_LOCK:
        if req.completed_summary:
            triggers.append(f"Completed background task: {req.completed_summary}")
        if snap.continuous_active_minutes >= profile.long_session_alert_hours * 60.0:
            if (now_mono - _LAST_REASON_CHECKIN_AT.get("long_session", -1e9)) >= _REASON_COOLDOWN_SECONDS["long_session"]:
                hrs = round(snap.continuous_active_minutes / 60.0, 1)
                triggers.append(f"Continuous active workstation time reached {hrs} hours ({snap.active_app_category})")
                fired_reason_keys.append("long_session")
        if snap.battery_percent is not None and not snap.is_charging and snap.battery_percent <= profile.low_battery_threshold:
            if (now_mono - _LAST_REASON_CHECKIN_AT.get("low_battery", -1e9)) >= _REASON_COOLDOWN_SECONDS["low_battery"]:
                triggers.append(f"Battery dropped to {snap.battery_percent}% and is unplugged")
                fired_reason_keys.append("low_battery")
        if snap.cpu_percent >= profile.high_cpu_threshold:
            if (now_mono - _LAST_REASON_CHECKIN_AT.get("high_cpu", -1e9)) >= _REASON_COOLDOWN_SECONDS["high_cpu"]:
                triggers.append(f"Sustained high CPU usage at {snap.cpu_percent:.0f}%")
                fired_reason_keys.append("high_cpu")

    if not triggers:
        return ProactiveEvaluateResponse(triggered=False, mood=profile.mood, gate_reason="reason_cooldown_or_healthy")

    summary_block = (
        f"Active App: {snap.active_window_title or snap.active_app_category} | "
        f"Active mins: {snap.continuous_active_minutes:.0f} | CPU: {snap.cpu_percent:.0f}% | "
        f"RAM: {snap.ram_percent:.0f}% | Battery: {snap.battery_percent}% (charging={snap.is_charging})\n"
        f"Triggers: {'; '.join(triggers)}"
    )
    mem_ctx = memory_coordinator.recall_for_prompt(summary_block, device_context=snap.device_id, limit_per_tier=2)
    # Deterministic local mood/urgency gate (no extra decision-model API call)
    if "low_battery" in fired_reason_keys or "high_cpu" in fired_reason_keys:
        chosen_mood = CharacterMood.CONCERNED
        urgency = "high"
    elif "long_session" in fired_reason_keys:
        chosen_mood = CharacterMood.CARING
        urgency = "normal"
    elif req.completed_summary:
        chosen_mood = CharacterMood.HAPPY
        urgency = "normal"
    else:
        chosen_mood = CharacterMood.CARING
        urgency = "normal"
    # Use transient mood only for this proactive check-in so CPU/battery alerts
    # never permanently lock character_profile.mood to 'concerned'.
    transient_profile = profile.model_copy(update={"mood": chosen_mood})

    prompt_for_friend = (
        f"[Proactive check-in ({chosen_mood.value}) as close in-PC companion '{profile.name}'] "
        f"Based on: {'; '.join(triggers)}. "
        f"Write 1-2 short, warm, caring sentences talking naturally to the user like a human friend "
        f"(Bangla+English mixed if helpful). Do NOT ask to run destructive commands without permission."
    )
    friendly_text = llm_extractor.generate_chat_response(
        prompt_for_friend,
        language_mode="bangla_mixed",
        voice_mode=True,
        emotional_intensity=profile.warmth,
        memory_context=mem_ctx,
        character_profile=transient_profile,
    )
    if not friendly_text:
        if snap.battery_percent is not None and not snap.is_charging and snap.battery_percent <= profile.low_battery_threshold:
            friendly_text = f"Hey, battery {snap.battery_percent}% এ নেমে গেছে আর charger লাগানো নেই—কাজ হারাতে না চাইলে এখনই plug in করে নাও।"
        elif snap.continuous_active_minutes >= profile.long_session_alert_hours * 60.0:
            hrs = round(snap.continuous_active_minutes / 60.0, 1)
            friendly_text = f"তুমি একটানা প্রায় {hrs} ঘণ্টা ধরে PC-তে কাজ করছো। একটু পানি খেয়ে ৫ মিনিট break নাও না?"
        elif req.completed_summary:
            friendly_text = f"হয়ে গেছে! {req.completed_summary}"
        else:
            friendly_text = f"Heads up—system CPU {snap.cpu_percent:.0f}% এ চলছে, একটু খেয়াল রেখো।"

    ev = ProactiveCheckInEvent(
        event_id=f"pro_{uuid4().hex[:8]}",
        message=friendly_text,
        mood=chosen_mood,
        reason=req.reason,
        speak_aloud=not req.quiet_mode and not req.user_busy_on_call,
        priority=urgency,
    )
    with _PROACTIVE_LOCK:
        ts_now = time.monotonic()
        _LAST_REASON_CHECKIN_AT["__global__"] = ts_now
        for k in fired_reason_keys:
            _LAST_REASON_CHECKIN_AT[k] = ts_now
    agent_orchestrator.push_gateway_event(
        GatewayEventType.PROACTIVE_CHECKIN,
        ev.model_dump(mode="json"),
        device_id=snap.device_id,
    )
    return ProactiveEvaluateResponse(triggered=True, event=ev, mood=chosen_mood, gate_reason="; ".join(triggers))


def _target_device(device_id: Optional[str]) -> str:
    return "windows" if device_id in ("any", "", None) else str(device_id)


@router.post("/memory/organize", summary="Let the language model merge duplicates and archive noise in the whole memory")
def organize_memory() -> Dict[str, Any]:
    return tidy_memory()


@router.post("/proactive/reminder-due", summary="Generate a warm natural-language reminder alert matching user chat language")
def notify_reminder_due(req: ReminderDueRequest) -> Dict[str, Any]:
    if live_sessions.any_active:
        # The live voice says it in its own words, so this only tells it what is due.
        ev = ProactiveCheckInEvent(
            event_id=f"rem_{(req.reminder_id or uuid4().hex)[:8]}",
            message=f"{req.title.strip()} ({req.description.strip()})" if req.description else req.title.strip(),
            mood=CharacterMood.CARING,
            reason="reminder_due",
            speak_aloud=False,
            priority="high",
            in_live_session=True,
        )
        agent_orchestrator.push_gateway_event(
            GatewayEventType.PROACTIVE_CHECKIN, ev.model_dump(mode="json"), device_id=_target_device(req.device_id)
        )
        return {"status": "ok", "message": ev.message, "event_id": ev.event_id}

    profile = character_store.get()
    recent_msgs: List[Dict[str, Any]] = []
    gw = (settings.GATEWAY_URL or "").strip().rstrip("/")
    if gw:
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=gw, timeout=2.0) as client:
                r = client.get("/api/v1/chats", params={"limit": 6})
                if r.status_code == 200:
                    data = r.json()
                    if isinstance(data, list):
                        recent_msgs = data[-6:]
        except Exception:
            pass

    recent_text = " ".join(str(m.get("text") or "") for m in recent_msgs)
    is_bangla_context = bool(re.search(r"[\u0980-\u09FF]", f"{recent_text} {req.title} {req.description or ''}"))
    is_banglish = any(w in recent_text.lower() for w in ("kemon", "ki obostha", "korcho", "korte", "amar", "tumi", "bolo"))
    clean_task = re.sub(
        r"^(?:set\s+a\s+reminder(?:\s+for\s+[^to]+)?\s+to\s+|remind\s+me\s+to\s+)",
        "",
        req.title.strip(),
        flags=re.IGNORECASE,
    ).strip() or req.title.strip()

    lang_hint = (
        "Respond in warm, friendly conversational Bangla (natural spoken Bengali, matching the user's current chat tone)."
        if is_bangla_context
        else (
            "Respond in natural casual Banglish / Bangla-English mix matching the user's chat tone."
            if is_banglish
            else "Respond in warm, caring conversational English matching the user's tone (or Bangla-English mix if natural)."
        )
    )
    prompt = (
        f"[Natural due reminder as close companion '{profile.name}'] "
        f"It is now exact time for the user's scheduled reminder: '{clean_task}' "
        f"(original request: '{req.description or clean_task}'). "
        f"{lang_hint} "
        f"Speak directly in 1-2 short natural caring sentences like a close friend reminding them right now—NEVER start with 'Reminder:' or robotic labels."
    )
    transient_profile = profile.model_copy(update={"mood": CharacterMood.CARING})
    friendly = llm_extractor.generate_chat_response(
        prompt,
        history=[{"role": m.get("role", "user"), "text": m.get("text", "")} for m in recent_msgs[-4:]],
        language_mode="bangla_mixed" if (is_bangla_context or is_banglish) else "english",
        voice_mode=True,
        emotional_intensity=profile.warmth,
        character_profile=transient_profile,
    )
    if not friendly:
        friendly = (
            f"এই যে, এখন কিন্তু সময় হয়ে গেছে—'{clean_task}' করার কথা ছিল তোমার!"
            if is_bangla_context
            else f"Hey, it's time right now—don't forget: {clean_task}."
        )

    ev = ProactiveCheckInEvent(
        event_id=f"rem_{(req.reminder_id or uuid4().hex)[:8]}",
        message=friendly,
        mood=CharacterMood.CARING,
        reason="reminder_due",
        speak_aloud=True,
        priority="high",
    )
    agent_orchestrator.push_gateway_event(
        GatewayEventType.PROACTIVE_CHECKIN,
        ev.model_dump(mode="json"),
        device_id=_target_device(req.device_id),
    )
    return {"status": "ok", "message": friendly, "event_id": ev.event_id}
