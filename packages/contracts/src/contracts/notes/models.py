"""The user's own notes, written by hand in the app or by the assistant."""

from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, List, Optional
from uuid import uuid4

from pydantic import AfterValidator, BaseModel, Field

MAX_NOTE_CHARS = 200_000
DEFAULT_NOTEBOOK = "Notes"


def _clean_tags(tags: Optional[List[str]]) -> Optional[List[str]]:
    """"#Work", "work" and " Work " are the same tag. The first spelling stays."""
    if tags is None:
        return None
    names = [" ".join(tag.replace("#", " ").split()) for tag in tags]
    if any(len(name) > 40 for name in names):
        raise ValueError("A tag may have at most 40 characters.")
    return list({name.lower(): name for name in reversed(names) if name}.values())[::-1]


def _clean_name(name: Optional[str]) -> Optional[str]:
    return name if name is None else " ".join(name.split()) or DEFAULT_NOTEBOOK


Tags = Annotated[List[str], Field(max_length=30), AfterValidator(_clean_tags)]
Notebook = Annotated[str, Field(max_length=60), AfterValidator(_clean_name)]


class NoteState(str, Enum):
    ACTIVE = "active"
    ARCHIVED = "archived"
    DELETED = "deleted"


class NoteColor(str, Enum):
    NONE = "none"
    BLUE = "blue"
    GREEN = "green"
    AMBER = "amber"
    RED = "red"
    PURPLE = "purple"


class NoteAuthor(str, Enum):
    USER = "user"
    ASSISTANT = "assistant"


class NoteCreateRequest(BaseModel):
    title: str = Field(default="", max_length=200)
    content: str = Field(default="", max_length=MAX_NOTE_CHARS, description="Markdown; `- [ ] step` is a line that can be ticked off")
    notebook: Notebook = DEFAULT_NOTEBOOK
    tags: Tags = Field(default_factory=list)
    color: NoteColor = NoteColor.NONE
    pinned: bool = False
    private: bool = Field(default=False, description="Hidden from the assistant and never sent to a language model")


class NoteUpdateRequest(BaseModel):
    """Only the fields that are sent are changed."""

    title: Optional[str] = Field(default=None, max_length=200)
    content: Optional[str] = Field(default=None, max_length=MAX_NOTE_CHARS)
    notebook: Optional[Notebook] = None
    tags: Optional[Tags] = None
    color: Optional[NoteColor] = None
    pinned: Optional[bool] = None
    private: Optional[bool] = None
    base_version: Optional[int] = Field(
        default=None, description="The version this change was made on. When the note changed meanwhile, the update is refused with 409"
    )


class NoteAppendRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_NOTE_CHARS)


class NoteSummary(BaseModel):
    """A note as it appears in a list."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    title: str = ""
    notebook: str = DEFAULT_NOTEBOOK
    tags: List[str] = Field(default_factory=list)
    color: NoteColor = NoteColor.NONE
    pinned: bool = False
    private: bool = False
    state: NoteState = NoteState.ACTIVE
    version: int = 1
    changed_by: NoteAuthor = NoteAuthor.USER
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    preview: str = ""
    steps_done: int = 0
    steps_total: int = 0


class NoteResponse(NoteSummary):
    content: str = ""


class NoteListResponse(BaseModel):
    items: List[NoteSummary]
    total: int


class NoteRevision(BaseModel):
    """How a note looked before a change."""

    version: int
    title: str = ""
    content: str = ""
    changed_by: NoteAuthor = NoteAuthor.USER
    updated_at: datetime


class NoteRevisionsResponse(BaseModel):
    items: List[NoteRevision]


class NameCount(BaseModel):
    name: str
    count: int


class NotesOverview(BaseModel):
    active: int = 0
    archived: int = 0
    deleted: int = 0
    notebooks: List[NameCount] = Field(default_factory=list)
    tags: List[NameCount] = Field(default_factory=list)


class NotebookRenameRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    new_name: str = Field(..., min_length=1, max_length=60)
