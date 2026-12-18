import asyncio
import logging
from typing import Any, Dict, List, Optional
from uuid import uuid4
from fastapi import APIRouter
from pydantic import BaseModel, Field

from contracts.companion import CharacterMood, CharacterProfile, DeviceActivitySnapshot, ProactiveCheckInEvent
from contracts.gateway.models import GatewayEventType
from contracts.router.models import RouteRequest
from contracts.tasks.models import TaskCreateRequest, TaskPriority, TaskTargetDevice
from decision_router.agents.orchestrator import agent_orchestrator, character_store
from decision_router.api.routes.route import dispatch_prompt
from decision_router.classifiers.gemini_decision import gemini_decision_supervisor
from decision_router.classifiers.llm_extractor import llm_extractor
from decision_router.memory_coordinator import memory_coordinator

logger = logging.getLogger("decision_router.api.agents")
router = APIRouter(prefix="/api/v1/router", tags=["agents"])


class CharacterPatchRequest(BaseModel):
    name: Optional[str] = None
    persona_tagline: Optional[str] = None
    warmth: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    playfulness: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    proactive_enabled: Optional[bool] = None
    awareness_enabled: Optional[bool] = None
    camera_awareness_enabled: Optional[bool] = None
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


@router.get("/agents/status", summary="Live status of all specialized worker agents & priority queue")
def get_agents_status() -> Dict[str, Any]:
    return agent_orchestrator.list_status()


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
        try:
            res = await asyncio.to_thread(dispatch_prompt, req)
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
    if (
        req.recent_checkin_minutes_ago is not None
        and req.recent_checkin_minutes_ago < profile.min_checkin_gap_minutes
        and not req.completed_summary
    ):
        return ProactiveEvaluateResponse(triggered=False, mood=profile.mood, gate_reason="cooldown_active")

    snap = req.snapshot
    triggers: List[str] = []
    if req.completed_summary:
        triggers.append(f"Completed background task: {req.completed_summary}")
    if snap.continuous_active_minutes >= profile.long_session_alert_hours * 60.0:
        hrs = round(snap.continuous_active_minutes / 60.0, 1)
        triggers.append(f"Continuous active workstation time reached {hrs} hours ({snap.active_app_category})")
    if snap.battery_percent is not None and not snap.is_charging and snap.battery_percent <= profile.low_battery_threshold:
        triggers.append(f"Battery dropped to {snap.battery_percent}% and is unplugged")
    if snap.cpu_percent >= profile.high_cpu_threshold:
        triggers.append(f"Sustained high CPU usage at {snap.cpu_percent:.0f}%")

    if not triggers:
        return ProactiveEvaluateResponse(triggered=False, mood=profile.mood, gate_reason="healthy_baseline")

    summary_block = (
        f"Active App: {snap.active_window_title or snap.active_app_category} | "
        f"Active mins: {snap.continuous_active_minutes:.0f} | CPU: {snap.cpu_percent:.0f}% | "
        f"RAM: {snap.ram_percent:.0f}% | Battery: {snap.battery_percent}% (charging={snap.is_charging})\n"
        f"Triggers: {'; '.join(triggers)}"
    )
    mem_ctx = memory_coordinator.recall_for_prompt(summary_block, device_context=snap.device_id, limit_per_tier=2)
    gate = gemini_decision_supervisor.evaluate_proactive_checkin(summary_block, memory_context=mem_ctx)
    if not gate.get("should_speak", False):
        return ProactiveEvaluateResponse(triggered=False, mood=profile.mood, gate_reason="decision_suppressed")

    try:
        chosen_mood = CharacterMood(gate.get("mood", "caring"))
    except ValueError:
        chosen_mood = CharacterMood.CARING
    character_store.set_mood(chosen_mood)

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
        character_profile=profile,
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
        priority=gate.get("urgency", "normal"),
    )
    agent_orchestrator.push_gateway_event(
        GatewayEventType.PROACTIVE_CHECKIN,
        ev.model_dump(mode="json"),
        device_id=snap.device_id,
    )
    return ProactiveEvaluateResponse(triggered=True, event=ev, mood=chosen_mood, gate_reason="; ".join(triggers))
