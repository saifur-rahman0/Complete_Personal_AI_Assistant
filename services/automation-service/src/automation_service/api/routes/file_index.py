from fastapi import APIRouter

from contracts.files.index_models import (
    FileCommitEmbeddingsRequest,
    FileFingerprintCheckRequest,
    FileFingerprintCheckResponse,
    FileHybridSearchRequest,
    FileHybridSearchResponse,
    FileIndexBatchRequest,
    FileIndexBatchResponse,
    FileIndexConfigPatch,
    FileIndexStatsResponse,
    FilePendingEmbeddingsResponse,
    FilePruneMissingRequest,
)
from automation_service.repository.sqlite_file_index import sqlite_file_index

router = APIRouter(prefix="/api/v1/files", tags=["file-index"])


@router.post("/index/batch", response_model=FileIndexBatchResponse, summary="Batch upsert indexed file metadata & chunks")
def index_batch(req: FileIndexBatchRequest) -> FileIndexBatchResponse:
    return sqlite_file_index.upsert_batch(req)


@router.post("/index/fingerprints", response_model=FileFingerprintCheckResponse, summary="Check stored size+mtime+hash fingerprints")
def check_fingerprints(req: FileFingerprintCheckRequest) -> FileFingerprintCheckResponse:
    return FileFingerprintCheckResponse(
        fingerprints=sqlite_file_index.get_fingerprints(req.device_id, req.paths)
    )


@router.post("/index/prune-missing", summary="Remove deleted file paths from index")
def prune_missing(req: FilePruneMissingRequest) -> dict:
    removed = sqlite_file_index.prune_missing(req.device_id, req.missing_paths)
    return {"removed": removed}


@router.get("/index/pending-embeddings", response_model=FilePendingEmbeddingsResponse, summary="Fetch chunks awaiting cloud embeddings")
def get_pending_embeddings(limit: int = 50) -> FilePendingEmbeddingsResponse:
    return sqlite_file_index.get_pending_cloud_chunks(limit=max(1, min(limit, 100)))


@router.post("/index/commit-embeddings", summary="Commit quota-safe cloud vectors to indexed chunks")
def commit_embeddings(req: FileCommitEmbeddingsRequest) -> dict:
    updated = sqlite_file_index.commit_cloud_embeddings(req.updates)
    return {"updated": updated}


@router.post("/search", response_model=FileHybridSearchResponse, summary="Hybrid metadata, FTS5, semantic & fuzzy file search")
def hybrid_search(req: FileHybridSearchRequest) -> FileHybridSearchResponse:
    return sqlite_file_index.hybrid_search(req)


@router.get("/index/stats", response_model=FileIndexStatsResponse, summary="Get cold file indexer statistics and settings")
def index_stats() -> FileIndexStatsResponse:
    return sqlite_file_index.get_stats()


@router.patch("/index/config", response_model=FileIndexStatsResponse, summary="Update cold indexer drives, exclusions, pause, or rescan flag")
def patch_index_config(patch: FileIndexConfigPatch) -> FileIndexStatsResponse:
    return sqlite_file_index.patch_config(patch)


@router.post("/index/ack-rescan", response_model=FileIndexStatsResponse, summary="Clear pending rescan flag after worker starts scan")
def ack_rescan() -> FileIndexStatsResponse:
    return sqlite_file_index.patch_config(FileIndexConfigPatch(), clear_rescan=True)


@router.get("/index/browse", summary="Browse indexed files with optional drive, media kind, and query filters")
def browse_indexed_files(
    drive_letter: str = "",
    media_kind: str = "all",
    query: str = "",
    limit: int = 80,
    offset: int = 0,
) -> dict:
    return sqlite_file_index.browse_files(
        drive_letter=drive_letter or None,
        media_kind=media_kind or None,
        query=query or None,
        limit=limit,
        offset=offset,
    )


@router.get("/index/chunks/{file_id}", summary="Inspect extracted text chunks & embedding status for an indexed file")
def get_indexed_file_chunks(file_id: str) -> dict:
    chunks = sqlite_file_index.get_file_chunks(file_id)
    return {"file_id": file_id, "chunks": chunks, "total": len(chunks)}
