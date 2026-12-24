from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class SkillSummary(BaseModel):
    """Lightweight startup discovery metadata (agentskills.io progressive disclosure)."""

    name: str
    description: str
    path: str
    license: Optional[str] = None
    compatibility: Optional[str] = None
    allowed_tools: List[str] = Field(default_factory=list)
    translated_tools: List[str] = Field(default_factory=list)
    blocked_tools: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class SkillActivation(BaseModel):
    """Full SKILL.md payload loaded on demand only when a task matches."""

    summary: SkillSummary
    instructions_markdown: str
    bundled_scripts: List[str] = Field(default_factory=list)
    bundled_references: List[str] = Field(default_factory=list)


class SkillCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    description: str = Field(..., max_length=600, description="When the skill is used")
    instructions_markdown: str = Field(..., max_length=20_000)


class SkillUpdateRequest(BaseModel):
    """Only the fields that are sent are changed."""

    description: Optional[str] = Field(default=None, max_length=600)
    instructions_markdown: Optional[str] = Field(default=None, max_length=20_000)


class PluginManifest(BaseModel):
    """Metadata for a drop-in single-file crash-isolated plugin (Mark-LVIII pattern)."""

    name: str
    description: str = ""
    version: str = "0.1.0"
    entry_function: str = "run"
    timeout_s: float = Field(default=8.0, ge=0.5, le=60.0)
    requires_approval: bool = False
    path: str = ""
    enabled: bool = True
    error: Optional[str] = None
