from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator


class VisualKind(str, Enum):
    FLOW = "flow"
    CYCLE = "cycle"
    MINDMAP = "mindmap"
    TIMELINE = "timeline"
    COMPARISON = "comparison"
    BARS = "bars"


class VisualItem(BaseModel):
    label: str = Field(..., min_length=1, max_length=60)
    detail: str = Field(default="", max_length=140)
    group: str = Field(default="", max_length=40, description="Branch (mindmap), column (comparison) or date (timeline)")
    value: Optional[float] = Field(default=None, allow_inf_nan=False, description="Bar length (bars)")


class VisualLink(BaseModel):
    source: int = Field(..., ge=0, description="Index of the item where the arrow starts")
    target: int = Field(..., ge=0, description="Index of the item where the arrow ends")
    label: str = Field(default="", max_length=30)


class Visual(BaseModel):
    """A diagram described as data. Clients draw it themselves; it never carries code or markup."""

    id: str = Field(default_factory=lambda: f"vis_{uuid4().hex[:12]}", min_length=1, max_length=40)
    kind: VisualKind
    title: str = Field(..., min_length=1, max_length=80)
    summary: str = Field(default="", max_length=400)
    unit: str = Field(default="", max_length=16, description="Unit of the values (bars)")
    items: List[VisualItem] = Field(..., min_length=2, max_length=14)
    links: List[VisualLink] = Field(default_factory=list, max_length=24)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @model_validator(mode="after")
    def _check_consistency(self) -> "Visual":
        if any(max(link.source, link.target) >= len(self.items) for link in self.links):
            raise ValueError("A link points to an item that does not exist.")
        if self.kind == VisualKind.BARS and any(item.value is None or item.value < 0 for item in self.items):
            raise ValueError("Every bar needs a value of zero or more.")
        return self
