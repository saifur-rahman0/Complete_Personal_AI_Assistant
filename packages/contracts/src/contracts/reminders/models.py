from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator, model_validator


class ReminderStatus(str, Enum):
    PENDING = "pending"
    DUE = "due"
    DELIVERED = "delivered"
    DISMISSED = "dismissed"
    CANCELLED = "cancelled"


class ReminderTargetDevice(str, Enum):
    ANDROID = "android"
    WINDOWS = "windows"
    ANY = "any"


class RepeatFrequency(str, Enum):
    HOURLY = "hourly"
    DAILY = "daily"
    WEEKDAYS = "weekdays"  # Sunday to Thursday, the working week in Bangladesh
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    YEARLY = "yearly"


class RepeatRule(BaseModel):
    """How often something comes back, in the local time of the computer the service runs on."""

    frequency: RepeatFrequency
    interval: int = Field(default=1, ge=1, le=99, description="Every N hours, days, weeks, months or years")
    weekdays: List[int] = Field(default_factory=list, description="Only for weekly: 0 = Monday to 6 = Sunday")
    until: Optional[datetime] = Field(default=None, description="No repetition after this moment")

    @field_validator("weekdays")
    @classmethod
    def _valid_weekdays(cls, value: List[int]) -> List[int]:
        if any(day < 0 or day > 6 for day in value):
            raise ValueError("weekdays must be between 0 (Monday) and 6 (Sunday)")
        return sorted(set(value))


class ReminderCreateRequest(BaseModel):
    title: str = Field(..., description="Short title of the reminder", min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, description="Optional extra details")
    trigger_at: datetime = Field(..., description="Timestamp when the reminder should trigger")
    cron_expression: Optional[str] = Field(default=None, description="Standard cron expression for recurring reminders")
    repeat: Optional[RepeatRule] = Field(default=None, description="Set when the reminder should come back")
    target_device: ReminderTargetDevice = Field(default=ReminderTargetDevice.ANY, description="Destination device")
    note_id: Optional[str] = Field(default=None, max_length=64, description="The note this belongs to")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="Custom metadata or payload")


class ReminderUpdateRequest(BaseModel):
    """Only the fields that are sent are changed; sending null for `description`, `repeat` or `note_id` clears it."""

    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    trigger_at: Optional[datetime] = None
    repeat: Optional[RepeatRule] = None
    note_id: Optional[str] = Field(default=None, max_length=64)


class ReminderSnoozeRequest(BaseModel):
    minutes: Optional[int] = Field(default=None, ge=1, le=60 * 24 * 30)
    until: Optional[datetime] = None

    @model_validator(mode="after")
    def _one_time_given(self) -> "ReminderSnoozeRequest":
        if (self.minutes is None) == (self.until is None):
            raise ValueError("Send either minutes or until")
        return self


class ReminderResponse(BaseModel):
    id: str = Field(..., description="Unique reminder ID")
    title: str
    description: Optional[str] = None
    trigger_at: datetime
    cron_expression: Optional[str] = None
    repeat: Optional[RepeatRule] = None
    repeat_anchor: Optional[datetime] = Field(default=None, description="First time of a repeating reminder")
    status: ReminderStatus = ReminderStatus.PENDING
    target_device: ReminderTargetDevice = ReminderTargetDevice.ANY
    note_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ReminderListResponse(BaseModel):
    items: List[ReminderResponse]
    total: int
