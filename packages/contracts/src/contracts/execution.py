from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field


class VerificationStatus(str, Enum):
    DONE = "done"              # Verified by OS/filesystem post-action readback
    UNVERIFIED = "unverified"  # Action dispatched blindly; outcome could not be confirmed
    FAILED = "failed"          # Explicit error or post-action verification failed


class TaintLevel(str, Enum):
    TRUSTED = "trusted"
    UNTRUSTED = "untrusted"


class VerifiedActionResult(BaseModel):
    action: str
    status: VerificationStatus
    message: str
    undo_id: Optional[str] = None
    data: Dict[str, Any] = Field(default_factory=dict)


class UndoRecord(BaseModel):
    id: str
    kind: str  # file_move | file_rename | file_create | folder_create | setting_change
    description: str
    payload: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    undone: bool = False


class ConfirmTokenPayload(BaseModel):
    token: str
    approval_id: str
    action_type: str
    args_hash: str
    expires_at: datetime
    used: bool = False
