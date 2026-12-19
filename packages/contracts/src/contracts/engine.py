from datetime import datetime, timezone
from typing import List, Optional
from pydantic import BaseModel, Field


class ModelBudget(BaseModel):
    """Per-engine context and tool-calling budget to protect smaller local models."""

    max_input_tokens: int = Field(default=32768, ge=512)
    max_output_tokens: int = Field(default=1024, ge=64)
    max_tools_per_turn: int = Field(default=16, ge=0)
    allow_parallel_tools: bool = Field(default=True)
    supports_native_audio: bool = Field(default=False)
    local_only: bool = Field(default=False)
    cost_tier: int = Field(default=1, ge=0, le=5)  # 0=free/local, 1=cheap/free-tier, 2=standard, 3=frontier

    model_config = {"frozen": True}


class EngineTelemetryRecord(BaseModel):
    id: str
    engine_name: str
    model: str = ""
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    success: bool = True
    error_code: Optional[str] = None
    complexity: str = "normal"  # simple | normal | complex
    privacy_sensitive: bool = False
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class EngineStatusSnapshot(BaseModel):
    name: str
    kind: str  # gemini | groq | openai | ollama
    model: str = ""
    healthy: bool = False
    in_cooldown: bool = False
    cooldown_remaining_s: float = 0.0
    local_only: bool = False
    cost_tier: int = 1
    max_tools_per_turn: int = 16
    total_calls: int = 0
    success_rate: float = 0.0
    avg_latency_ms: float = 0.0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0


class EngineTelemetrySummary(BaseModel):
    total_calls: int = 0
    success_count: int = 0
    error_count: int = 0
    avg_latency_ms: float = 0.0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    engines: List[EngineStatusSnapshot] = Field(default_factory=list)
    voice_live_ladder: List[str] = Field(default_factory=list)
    recent_records: List[EngineTelemetryRecord] = Field(default_factory=list)
