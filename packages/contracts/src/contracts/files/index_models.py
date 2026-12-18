from datetime import datetime
from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class IndexedFileRecord(BaseModel):
    id: Optional[str] = None
    device_id: str = "windows"
    file_name: str
    file_path: str
    parent_dir: str
    drive_letter: str = ""
    file_type: str = ""
    media_kind: str = "other"  # document, code, video, audio, image, archive, other
    size_bytes: int = 0
    ctime_utc: Optional[datetime] = None
    mtime_utc: Optional[datetime] = None
    mtime_ns: int = 0
    file_hash: str = ""
    normalized_tokens: str = ""
    index_status: str = "indexed"  # indexed, metadata_only, skipped_too_large
    last_indexed_at: Optional[datetime] = None


class FileChunkRecord(BaseModel):
    chunk_index: int = 0
    chunk_text: str
    embedding: Optional[List[float]] = None
    embedding_provider: str = "local"  # local, gemini, ollama
    embedding_status: str = "pending_cloud"  # ready, pending_cloud, local_only


class IndexedFileUpsertItem(BaseModel):
    file: IndexedFileRecord
    chunks: List[FileChunkRecord] = Field(default_factory=list)


class FileIndexBatchRequest(BaseModel):
    device_id: str = "windows"
    items: List[IndexedFileUpsertItem] = Field(default_factory=list)


class FileIndexBatchResponse(BaseModel):
    upserted_files: int = 0
    upserted_chunks: int = 0
    skipped_unchanged: int = 0


class FileFingerprintCheckRequest(BaseModel):
    device_id: str = "windows"
    paths: List[str] = Field(default_factory=list)


class FileFingerprintEntry(BaseModel):
    size_bytes: int
    mtime_ns: int
    file_hash: str


class FileFingerprintCheckResponse(BaseModel):
    fingerprints: Dict[str, FileFingerprintEntry] = Field(default_factory=dict)


class FilePruneMissingRequest(BaseModel):
    device_id: str = "windows"
    missing_paths: List[str] = Field(default_factory=list)


class FilePendingChunkItem(BaseModel):
    chunk_id: str
    file_id: str
    file_path: str
    chunk_index: int
    chunk_text: str


class FilePendingEmbeddingsResponse(BaseModel):
    items: List[FilePendingChunkItem] = Field(default_factory=list)
    total_pending: int = 0


class FileChunkEmbeddingPatch(BaseModel):
    chunk_id: str
    embedding: List[float]
    embedding_provider: str = "gemini"


class FileCommitEmbeddingsRequest(BaseModel):
    updates: List[FileChunkEmbeddingPatch] = Field(default_factory=list)


class FileHybridSearchRequest(BaseModel):
    query: str
    query_embedding: Optional[List[float]] = None
    folder_hint: Optional[str] = None
    drive_letter: Optional[str] = None
    file_type: Optional[str] = None
    media_kind: Optional[str] = None
    date_from: Optional[datetime] = None
    date_to: Optional[datetime] = None
    limit: int = Field(default=12, ge=1, le=50)


class FileHybridMatch(BaseModel):
    file: IndexedFileRecord
    matched_chunk: Optional[str] = None
    score: float = 0.0
    match_reasons: List[str] = Field(default_factory=list)


class FileHybridSearchResponse(BaseModel):
    query: str
    results: List[FileHybridMatch] = Field(default_factory=list)
    total_indexed_files: int = 0


class FileIndexStatsResponse(BaseModel):
    backend: str = "sqlite_fts5"
    total_files: int = 0
    total_chunks: int = 0
    cloud_embedded_chunks: int = 0
    pending_cloud_chunks: int = 0
    drives: List[str] = Field(default_factory=list)
    media_counts: Dict[str, int] = Field(default_factory=dict)
    last_indexed_at: Optional[datetime] = None
    paused: bool = False
    online_embedding_enabled: bool = True
    include_paths: List[str] = Field(default_factory=list)
    exclude_paths: List[str] = Field(default_factory=list)
    rescan_requested: bool = False


class FileIndexConfigPatch(BaseModel):
    include_paths: Optional[List[str]] = None
    exclude_paths: Optional[List[str]] = None
    paused: Optional[bool] = None
    online_embedding_enabled: Optional[bool] = None
    trigger_rescan: Optional[bool] = None
