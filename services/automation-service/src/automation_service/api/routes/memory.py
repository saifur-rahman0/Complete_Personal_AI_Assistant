from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from contracts.memory.models import (
    ArchiveCleanRequest,
    ArchiveCleanResponse,
    MemoryApplyRequest,
    MemoryApplyResponse,
    MemoryCategory,
    MemoryConsolidateRequest,
    MemoryConsolidateResponse,
    MemoryEntryCreate,
    MemoryEntryResponse,
    MemoryEntryUpdate,
    MemoryEventResponse,
    MemoryRecallRequest,
    MemoryRecallResponse,
    MemorySearchRequest,
    MemorySearchResponse,
    MemoryStatsResponse,
    MemoryTier,
)
from automation_service.domain.memory_store import contextual_memory_store

router = APIRouter(prefix="/api/v1/memory", tags=["memory"])


class SessionCloseRequest(BaseModel):
    turns: List[Dict[str, Any]] = Field(default_factory=list, description="Recent conversation turns {role, text}")
    summary_override: Optional[str] = Field(default=None, description="Optional pre-generated summary string")
    session_label: Optional[str] = Field(default=None, description="Optional session identifier")


class CoreBlockResponse(BaseModel):
    block: str
    char_count: int
    max_chars: int


class TierDocumentUpdateRequest(BaseModel):
    text: str = Field(default="", description="Full edited text for this memory tier (one memory per line)")


@router.get(
    "/tier-documents",
    summary="Get all 4 memory tiers compiled into one editable text block per section",
)
def get_tier_documents() -> Dict[str, Any]:
    return contextual_memory_store.get_tier_documents()


@router.put(
    "/tier-document/{tier}",
    summary="Replace a memory tier with the user's single edited text box",
)
def replace_tier_document(tier: MemoryTier, req: TierDocumentUpdateRequest) -> Dict[str, Any]:
    return contextual_memory_store.replace_tier_document(tier, req.text)


@router.get(
    "/core-block",
    response_model=CoreBlockResponse,
    summary="Get strictly budgeted Core Memory block for system-prompt injection",
)
def get_core_memory_block(max_chars: int = Query(default=1200, ge=100, le=6000)) -> CoreBlockResponse:
    block = contextual_memory_store.get_core_memory_block(max_chars=max_chars)
    return CoreBlockResponse(block=block, char_count=len(block), max_chars=max_chars)


@router.post(
    "/session-close",
    summary="Persist a concise episodic summary on graceful shutdown for next-launch recall",
)
def close_session_memory(req: SessionCloseRequest) -> Dict[str, Any]:
    saved = contextual_memory_store.close_session(
        turns=req.turns,
        summary_override=req.summary_override,
        session_label=req.session_label,
    )
    return {
        "saved": saved is not None,
        "entry": saved.model_dump(mode="json") if saved else None,
    }


@router.post(
    "",
    response_model=MemoryEntryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Store or reinforce a cognitive memory entry",
)
def store_memory(req: MemoryEntryCreate) -> MemoryEntryResponse:
    return contextual_memory_store.store_memory(req)


@router.post(
    "/search",
    response_model=MemorySearchResponse,
    summary="Hybrid semantic + lexical retrieval across memories",
)
def search_memory(req: MemorySearchRequest) -> MemorySearchResponse:
    results = contextual_memory_store.search_memory(req)
    return MemorySearchResponse(results=results, total=len(results))


@router.post(
    "/recall",
    response_model=MemoryRecallResponse,
    summary="Cognitive multi-tier recall returning formatted contextual prompt block",
)
def recall_memory(req: MemoryRecallRequest) -> MemoryRecallResponse:
    return contextual_memory_store.recall_context(req)


@router.post(
    "/consolidate",
    response_model=MemoryConsolidateResponse,
    summary="Run AI memory consolidation (working aging, STM->LTM promotion, archival compression)",
)
def consolidate_memory(req: MemoryConsolidateRequest = MemoryConsolidateRequest()) -> MemoryConsolidateResponse:
    return contextual_memory_store.consolidate(req)


@router.post(
    "/apply",
    response_model=MemoryApplyResponse,
    summary="Add, merge, archive or restore several memories at once; nothing is deleted",
)
def apply_memory_operations(req: MemoryApplyRequest) -> MemoryApplyResponse:
    return contextual_memory_store.apply_operations(req)


@router.post(
    "/archive/clean",
    response_model=ArchiveCleanResponse,
    summary="Count, or after confirmation delete, archived session notes and copies",
)
def clean_archive(req: ArchiveCleanRequest) -> ArchiveCleanResponse:
    return contextual_memory_store.clean_archive(confirmed=req.confirmed, everything=req.everything)


@router.get(
    "/stats",
    response_model=MemoryStatsResponse,
    summary="Get tier counts, learning stats, and backend info",
)
def get_memory_stats() -> MemoryStatsResponse:
    return contextual_memory_store.stats()


@router.get(
    "/events",
    response_model=List[MemoryEventResponse],
    summary="Get AI memory self-learning & consolidation reasoning events",
)
def list_memory_events(limit: int = Query(default=30, ge=1, le=200)) -> List[MemoryEventResponse]:
    return contextual_memory_store.repo.list_events(limit=limit)


@router.get(
    "",
    response_model=List[MemoryEntryResponse],
    summary="List memories with optional tier/category/archival filters",
)
def list_memories(
    category: Optional[MemoryCategory] = Query(default=None, description="Filter by category"),
    tier: Optional[MemoryTier] = Query(default=None, description="Filter by cognitive tier"),
    include_archived: bool = Query(default=True, description="Include archival memories"),
) -> List[MemoryEntryResponse]:
    return contextual_memory_store.repo.list(
        category=category,
        tier=tier,
        include_archived=include_archived,
    )


@router.get(
    "/{entry_id}",
    response_model=MemoryEntryResponse,
    summary="Get single memory entry",
)
def get_memory(entry_id: str) -> MemoryEntryResponse:
    entry = contextual_memory_store.repo.get(entry_id)
    if not entry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Memory entry '{entry_id}' not found")
    return entry


@router.patch(
    "/{entry_id}",
    response_model=MemoryEntryResponse,
    summary="Update, promote, archive, or restore a memory entry",
)
def update_memory(entry_id: str, patch: MemoryEntryUpdate) -> MemoryEntryResponse:
    updated = contextual_memory_store.update_memory(entry_id, patch)
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Memory entry '{entry_id}' not found")
    return updated


@router.delete(
    "/{entry_id}",
    summary="Delete a memory entry",
)
def delete_memory(entry_id: str):
    if not contextual_memory_store.delete_memory(entry_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Memory entry '{entry_id}' not found")
    return {"deleted": entry_id}
