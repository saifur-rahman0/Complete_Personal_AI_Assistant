"""The user's own to-do list. Work done by agents is described by `contracts.tasks` instead."""

from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field

from contracts.reminders.models import RepeatRule


class TodoStatus(str, Enum):
    OPEN = "open"
    DONE = "done"
    DELETED = "deleted"


class TodoPriority(str, Enum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class Subtask(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:8])
    title: str = Field(..., min_length=1, max_length=200)
    done: bool = False


class TodoCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    notes: str = Field(default="", max_length=4000)
    priority: TodoPriority = TodoPriority.NORMAL
    list_name: str = Field(default="Inbox", min_length=1, max_length=40)
    start_at: Optional[datetime] = Field(default=None, description="Optional start date/time for multi-day spanning tasks")
    due_at: Optional[datetime] = None
    all_day: bool = Field(default=False, description="True when only the date of due_at matters")
    remind_at: Optional[datetime] = Field(default=None, description="Creates a reminder that belongs to this task")
    repeat: Optional[RepeatRule] = Field(default=None, description="Needs due_at; completing it opens the next one")
    subtasks: List[Subtask] = Field(default_factory=list, max_length=50)
    note_id: Optional[str] = Field(default=None, max_length=64, description="The note this belongs to")


class TodoUpdateRequest(BaseModel):
    """Only the fields that are sent are changed; sending null for due_at, remind_at, repeat or note_id clears it."""

    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    notes: Optional[str] = Field(default=None, max_length=4000)
    priority: Optional[TodoPriority] = None
    list_name: Optional[str] = Field(default=None, min_length=1, max_length=40)
    start_at: Optional[datetime] = None
    due_at: Optional[datetime] = None
    all_day: Optional[bool] = None
    remind_at: Optional[datetime] = None
    repeat: Optional[RepeatRule] = None
    subtasks: Optional[List[Subtask]] = Field(default=None, max_length=50)
    note_id: Optional[str] = Field(default=None, max_length=64)


class TodoResponse(BaseModel):
    id: str
    title: str
    notes: str = ""
    status: TodoStatus = TodoStatus.OPEN
    priority: TodoPriority = TodoPriority.NORMAL
    list_name: str = "Inbox"
    start_at: Optional[datetime] = None
    due_at: Optional[datetime] = None
    all_day: bool = False
    remind_at: Optional[datetime] = None
    reminder_id: Optional[str] = None
    repeat: Optional[RepeatRule] = None
    repeat_anchor: Optional[datetime] = None
    subtasks: List[Subtask] = Field(default_factory=list)
    note_id: Optional[str] = None
    completed_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TodoListResponse(BaseModel):
    items: List[TodoResponse]
    total: int
