from typing import List, Optional
from fastapi import APIRouter, HTTPException, Query, status
from contracts.memory.models import (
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


@router.get(
    "/stats",
    response_model=MemoryStatsResponse,
    summary="Get tier counts, learning stats, and backend info",
)
def get_memory_stats() -> MemoryStatsResponse:
    return contextual_memory_store.repo.stats()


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
