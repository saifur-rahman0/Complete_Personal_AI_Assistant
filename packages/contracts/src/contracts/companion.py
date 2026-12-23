from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field


class CharacterMood(str, Enum):
    CALM = "calm"
    WARM = "warm"
    HAPPY = "happy"
    CARING = "caring"
    PLAYFUL = "playful"
    CONCERNED = "concerned"
    CURIOUS = "curious"
    FOCUSED = "focused"


class CharacterProfile(BaseModel):
    name: str = Field(default="Jarvis", min_length=1, max_length=60)
    persona_tagline: str = Field(
        default="A warm, observant companion living inside your workstation."
    )
    warmth: float = Field(default=0.85, ge=0.0, le=1.0)
    playfulness: float = Field(default=0.65, ge=0.0, le=1.0)
    proactive_enabled: bool = Field(default=True)
    awareness_enabled: bool = Field(default=True)
    camera_awareness_enabled: bool = Field(default=False)
    screen_auto_enabled: bool = Field(default=True, description="The assistant may turn on Screen by itself to look")
    confirm_every_message: bool = Field(
        default=False, description="Ask before every chat message, not only before the first one of a voice conversation"
    )
    min_checkin_gap_minutes: int = Field(default=12, ge=1, le=180)
    long_session_alert_hours: float = Field(default=3.0, ge=0.25, le=24.0)
    high_cpu_threshold: float = Field(default=85.0, ge=30.0, le=100.0)
    low_battery_threshold: int = Field(default=20, ge=5, le=60)
    mood: CharacterMood = Field(default=CharacterMood.CALM)
    custom_persona: str = Field(default="", max_length=500)
    bond_level: float = Field(default=0.2, ge=0.0, le=1.0)
    interaction_count: int = Field(default=0, ge=0)
    user_style_notes: str = Field(default="", max_length=600)
    adapted_traits: List[str] = Field(default_factory=list)


class DeviceActivitySnapshot(BaseModel):
    device_id: str = Field(default="windows-laptop-01")
    active_window_title: str = Field(default="")
    active_app_category: str = Field(default="general")
    continuous_active_minutes: float = Field(default=0.0, ge=0.0)
    idle_seconds: float = Field(default=0.0, ge=0.0)
    cpu_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    ram_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    battery_percent: Optional[int] = Field(default=None, ge=0, le=100)
    is_charging: Optional[bool] = None
    downloads_file_count: int = Field(default=0, ge=0)
    camera_enabled: bool = Field(default=False)
    camera_note: Optional[str] = None
    captured_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AgentWorkerStatus(BaseModel):
    role: str
    label: str
    state: str = Field(default="idle")  # idle | working | queued | waiting_approval
    current_task_id: Optional[str] = None
    current_task_title: Optional[str] = None
    queued_count: int = Field(default=0, ge=0)
    completed_count: int = Field(default=0, ge=0)
    last_summary: Optional[str] = None
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AgentTraceEntry(BaseModel):
    id: str
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    agent_role: str
    kind: str = Field(default="thought")  # thought | tool_call | tool_result | handoff | reply | error | status
    title: str
    detail: str = Field(default="")
    target_role: Optional[str] = None
    correlation_id: Optional[str] = None


class AgentMessageEntry(BaseModel):
    id: str
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    from_role: str
    to_role: str
    kind: str = Field(default="handoff")  # handoff | report | question | answer
    content: str
    correlation_id: Optional[str] = None


class ProactiveCheckInEvent(BaseModel):
    event_id: str
    message: str
    mood: CharacterMood = Field(default=CharacterMood.CARING)
    reason: str = Field(default="awareness_monitor")
    speak_aloud: bool = Field(default=True)
    priority: str = Field(default="normal")
    in_live_session: bool = Field(default=False, description="A running voice conversation says it, so the chat needs no copy")
    suggested_action: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
