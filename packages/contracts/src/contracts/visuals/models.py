from datetime import datetime, timezone
from enum import Enum
from typing import List, Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator


# The area a drawing is made in, in its own units. Clients scale it to the space they have.
DRAWING_WIDTH = 320
DRAWING_HEIGHT = 200
MAX_SHAPES = 300


class VisualKind(str, Enum):
    FLOW = "flow"
    CYCLE = "cycle"
    MINDMAP = "mindmap"
    TIMELINE = "timeline"
    COMPARISON = "comparison"
    BARS = "bars"
    DRAWING = "drawing"


class VisualItem(BaseModel):
    label: str = Field(..., min_length=1, max_length=60)
    detail: str = Field(default="", max_length=140)
    group: str = Field(default="", max_length=40, description="Branch (mindmap), column (comparison) or date (timeline)")
    value: Optional[float] = Field(default=None, allow_inf_nan=False, description="Bar length (bars)")


class VisualLink(BaseModel):
    source: int = Field(..., ge=0, description="Index of the item where the arrow starts")
    target: int = Field(..., ge=0, description="Index of the item where the arrow ends")
    label: str = Field(default="", max_length=30)


class VisualShape(BaseModel):
    """One outline or one line of words in a drawing, in the units of the drawing area."""

    path: str = Field(default="", max_length=6000, pattern=r"^[MLCZ0-9 .\-]*$", description="Absolute move, line, curve and close")
    text: str = Field(default="", max_length=60)
    x: float = Field(default=0, allow_inf_nan=False, description="Where the words are, on their baseline")
    y: float = Field(default=0, allow_inf_nan=False)
    size: float = Field(default=12, gt=0, le=200)
    anchor: Literal["start", "middle", "end"] = "start"
    bold: bool = False
    fill: str = Field(default="", pattern=r"^(?:#[0-9a-f]{6})?$")
    fill_opacity: float = Field(default=1, ge=0, le=1)
    stroke: str = Field(default="", pattern=r"^(?:#[0-9a-f]{6})?$")
    stroke_width: float = Field(default=0, ge=0, le=100)
    stroke_opacity: float = Field(default=1, ge=0, le=1)

    @model_validator(mode="after")
    def _has_content(self) -> "VisualShape":
        if bool(self.path) == bool(self.text):
            raise ValueError("A shape is either an outline or words.")
        return self


class Visual(BaseModel):
    """A diagram described as data. Clients draw it themselves; it never carries code or markup."""

    id: str = Field(default_factory=lambda: f"vis_{uuid4().hex[:12]}", min_length=1, max_length=40)
    kind: VisualKind
    title: str = Field(..., min_length=1, max_length=80)
    summary: str = Field(default="", max_length=400)
    unit: str = Field(default="", max_length=16, description="Unit of the values (bars)")
    items: List[VisualItem] = Field(default_factory=list, max_length=14, description="At least 2, except for a drawing")
    links: List[VisualLink] = Field(default_factory=list, max_length=24)
    shapes: List[VisualShape] = Field(default_factory=list, max_length=MAX_SHAPES, description="The drawing, back to front")
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @model_validator(mode="after")
    def _check_consistency(self) -> "Visual":
        if self.kind == VisualKind.DRAWING and not self.shapes:
            raise ValueError("A drawing needs shapes.")
        if self.kind != VisualKind.DRAWING and len(self.items) < 2:
            raise ValueError("A diagram needs at least 2 items.")
        if any(max(link.source, link.target) >= len(self.items) for link in self.links):
            raise ValueError("A link points to an item that does not exist.")
        if self.kind == VisualKind.BARS and any(item.value is None or item.value < 0 for item in self.items):
            raise ValueError("Every bar needs a value of zero or more.")
        return self
