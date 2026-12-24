from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class MemoryTier(str, Enum):
    WORKING = "working"
    SHORT_TERM = "short_term"
    LONG_TERM = "long_term"
    ARCHIVAL = "archival"


class MemoryCategory(str, Enum):
    PREFERENCE = "preference"
    FACT = "fact"
    NOTE = "note"
    CONTEXT = "context"
    EPISODIC = "episodic"
    PROCEDURAL = "procedural"
    REASONING = "reasoning"
    SUMMARY = "summary"


class MemoryEntryCreate(BaseModel):
    content: str = Field(..., description="Fact, preference, episode, or reasoning content", min_length=1)
    category: Optional[MemoryCategory] = Field(default=None, description="Worked out from the text when left out")
    tier: Optional[MemoryTier] = Field(default=None, description="Target cognitive tier (auto-inferred if omitted)")
    importance: float = Field(default=0.6, ge=0.0, le=1.0, description="Retention priority between 0.0 and 1.0")
    confidence: float = Field(default=0.85, ge=0.0, le=1.0, description="Confidence score between 0.0 and 1.0")
    source: str = Field(default="manual", description="Origin (manual, auto_learned, consolidated, voice_live, working_state)")
    tags: List[str] = Field(default_factory=list, description="Topical tags for recall and grouping")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="Arbitrary metadata attributes")


class MemoryEntryUpdate(BaseModel):
    content: Optional[str] = Field(default=None, min_length=1)
    category: Optional[MemoryCategory] = None
    tier: Optional[MemoryTier] = None
    importance: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    archived: Optional[bool] = None
    tags: Optional[List[str]] = None
    metadata: Optional[Dict[str, Any]] = None


class MemoryEntryResponse(BaseModel):
    id: str = Field(..., description="Unique memory entry ID")
    content: str
    category: MemoryCategory
    tier: MemoryTier = Field(default=MemoryTier.LONG_TERM)
    importance: float = Field(default=0.6, ge=0.0, le=1.0)
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    recall_count: int = Field(default=0, ge=0)
    source: str = Field(default="manual")
    tags: List[str] = Field(default_factory=list)
    archived: bool = Field(default=False)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    similarity: Optional[float] = Field(default=None, description="Relevance score between 0.0 and 1.0 when queried")
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_accessed_at: Optional[datetime] = Field(default=None)


class MemorySearchRequest(BaseModel):
    query: str = Field(..., description="Search query or context to match against memory", min_length=1)
    category: Optional[MemoryCategory] = Field(default=None, description="Optional category filter")
    tier: Optional[MemoryTier] = Field(default=None, description="Optional memory tier filter")
    include_archived: bool = Field(default=True, description="Include archival tier results in search")
    limit: int = Field(default=5, ge=1, le=50, description="Maximum number of items to return")
    min_similarity: float = Field(default=0.2, ge=0.0, le=1.0, description="Minimum relevance score threshold")


class MemorySearchResponse(BaseModel):
    results: List[MemoryEntryResponse]
    total: int


class MemoryRecallRequest(BaseModel):
    query: str = Field(..., min_length=1, description="Current prompt or query requiring contextual recall")
    device_context: str = Field(default="windows")
    limit_per_tier: int = Field(default=4, ge=1, le=15)
    include_archival: bool = Field(default=True)
    reinforce: bool = Field(default=True, description="Increment recall_count & refresh access timestamp for recalled entries")


class MemoryRecallResponse(BaseModel):
    working: List[MemoryEntryResponse] = Field(default_factory=list)
    short_term: List[MemoryEntryResponse] = Field(default_factory=list)
    long_term: List[MemoryEntryResponse] = Field(default_factory=list)
    archival: List[MemoryEntryResponse] = Field(default_factory=list)
    formatted_context: str = Field(default="", description="Structured prompt block ready for LLM injection")
    reasoning_trace: List[str] = Field(default_factory=list, description="Explanation of recall selection & reinforcement")


class ArchiveCleanRequest(BaseModel):
    confirmed: bool = Field(default=False, description="False only counts; true deletes for good")
    everything: bool = Field(default=False, description="Also archived facts, preferences and rules, which empties the archive")


class ArchiveCleanResponse(BaseModel):
    removable: int = Field(default=0, description="Old session notes and copies that are in another entry")
    kept: int = Field(default=0, description="Archived facts, preferences, rules and recent events, which stay")
    removed: int = 0


class MemoryConsolidateRequest(BaseModel):
    stm_promotion_threshold: int = Field(default=2, ge=1, description="Times the user must have said it to promote STM -> LTM")
    stm_max_active: int = Field(default=20, ge=5, description="Max unarchived STM episodes before archiving older low-importance items")
    stm_ttl_days: int = Field(default=7, ge=1, description="Days without a change before a short-term entry is archived")
    working_ttl_hours: int = Field(default=4, ge=1, description="Hours without a change before a working entry is archived")
    summary_notes: List[str] = Field(default_factory=list, description="Optional pre-computed session summaries to store as archival/STM")


class MemoryConsolidateResponse(BaseModel):
    promoted_to_long_term: int = 0
    archived_count: int = 0
    deduplicated_count: int = 0
    expired_working_count: int = 0
    notes: List[str] = Field(default_factory=list)


class MemoryOperation(BaseModel):
    """One change to the memories. Nothing is ever deleted: whatever is replaced goes to the archive."""

    op: Literal["add", "archive", "restore"]
    id: Optional[str] = Field(default=None, description="The entry to archive or restore")
    content: Optional[str] = Field(default=None, min_length=1, max_length=1000, description="Text of the entry to add")
    category: MemoryCategory = MemoryCategory.FACT
    tier: MemoryTier = MemoryTier.LONG_TERM
    importance: float = Field(default=0.7, ge=0.0, le=1.0)
    slot_key: Optional[str] = Field(default=None, max_length=60)
    replaces: List[str] = Field(default_factory=list, description="Ids of the entries that the added one stands for")
    reason: str = Field(default="", max_length=200)
    forget: bool = Field(default=False, description="With archive: never recall it again")


class MemoryApplyRequest(BaseModel):
    operations: List[MemoryOperation] = Field(default_factory=list, max_length=400)
    source: str = Field(default="auto_learned")
    organized: bool = Field(default=False, description="True when this tidied the whole memory, so the next tidy-up can wait")


class MemoryApplyResponse(BaseModel):
    added: int = 0
    archived: int = 0
    restored: int = 0
    skipped: List[str] = Field(default_factory=list, description="Operations that made no sense, with the reason")
    entries: List[MemoryEntryResponse] = Field(default_factory=list, description="The entries that were added or restored")


class MemoryEventResponse(BaseModel):
    id: str
    memory_id: Optional[str] = None
    event_type: str
    detail: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class MemoryStatsResponse(BaseModel):
    backend: str = "sqlite"
    total: int = 0
    working: int = 0
    short_term: int = 0
    long_term: int = 0
    archival: int = 0
    auto_learned: int = 0
    total_recalls: int = 0
    last_organized_at: Optional[datetime] = None
    stored_since_organized: int = Field(default=0, description="Entries stored since the last tidy-up")
