"""Background work of one agent, started over MCP or by voice."""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class WorkflowStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    NEEDS_FOLLOW_UP = "needs_follow_up"  # ended without success, or waits for an approval
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkflowStartRequest(BaseModel):
    agent_role: str = Field(..., min_length=1, max_length=60)
    goal: str = Field(..., min_length=3, max_length=2000)
    context: Dict[str, Any] = Field(default_factory=dict, description="Extra facts for the agent; not instructions")


class WorkflowResponse(BaseModel):
    workflow_id: str
    agent_role: str
    goal: str
    status: WorkflowStatus
    message: Optional[str] = Field(default=None, description="What the agent reported at the end")
    created_at: datetime
    updated_at: datetime


class WorkflowListResponse(BaseModel):
    items: List[WorkflowResponse] = Field(default_factory=list)
