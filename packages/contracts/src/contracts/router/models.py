from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class IntentType(str, Enum):
    FILE_MANAGEMENT = "file_management"
    REMINDER = "reminder"
    WEB_RESEARCH = "web_research"
    SYSTEM_AUTOMATION = "system_automation"
    DESKTOP_AUTOMATION = "desktop_automation"
    GENERAL_QUERY = "general_query"



class RouteRequest(BaseModel):
    prompt: str = Field(..., min_length=1, description="Raw user prompt or command")
    device_context: str = Field(default="windows", description="Device initiating the request ('windows', 'android')")
    history: List[Dict[str, Any]] = Field(default_factory=list, description="Recent conversation turns for context")
    voice_mode: bool = Field(default=False, description="Whether request came from spoken conversation")
    language_mode: str = Field(default="bangla_mixed", description="Conversation language preference ('auto', 'english', 'bangla_mixed')")
    emotional_intensity: float = Field(default=0.65, ge=0.0, le=1.0, description="Personality emotional expressiveness scale")


class RouteDecision(BaseModel):
    intent: IntentType = Field(..., description="Classified intent")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Classification confidence score")
    target_service: str = Field(..., description="Target service/agent for execution")
    agent_role: str = Field(default="supervisor", description="Assigned primary worker agent role")
    priority: str = Field(default="normal", description="Assigned task queue priority (low, normal, high, critical)")
    multi_agent_roles: List[str] = Field(default_factory=list, description="Additional parallel worker agent roles when split")
    requires_deep_reasoning: bool = Field(default=False, description="Whether LLM deep reasoning is needed")
    structured_action: Optional[str] = Field(default=None, description="Suggested action, e.g. organize_folder, move_file")
    structured_payload: Dict[str, Any] = Field(default_factory=dict, description="Extracted tool parameters")
    latency_ms: float = Field(default=0.0, description="Routing computation latency in milliseconds")
