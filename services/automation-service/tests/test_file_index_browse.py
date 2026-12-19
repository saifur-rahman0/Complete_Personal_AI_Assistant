from datetime import datetime, timezone
from pathlib import Path
from contracts.files.index_models import FileChunkRecord, FileIndexBatchRequest, IndexedFileRecord, IndexedFileUpsertItem
from automation_service.repository.sqlite_file_index import SqliteFileIndexRepository


def test_sqlite_file_index_browse_and_chunks(tmp_path: Path):
    repo = SqliteFileIndexRepository(db_path=str(tmp_path / "idx.db"))
    now = datetime.now(timezone.utc)
    rec = IndexedFileRecord(
        device_id="win",
        file_name="budget_2026.pdf",
        file_path="E:\\Docs\\budget_2026.pdf",
        parent_dir="E:\\Docs",
        drive_letter="E",
        file_type="pdf",
        media_kind="document",
        size_bytes=4096,
        ctime_utc=now,
        mtime_utc=now,
        mtime_ns=int(now.timestamp() * 1e9),
        file_hash="abc123",
        normalized_tokens="docs budget 2026 pdf",
        index_status="indexed",
    )
    chunk = FileChunkRecord(
        chunk_index=0,
        chunk_text="[File: budget_2026.pdf] Annual cloud hosting plan.",
        embedding=None,
        embedding_provider="local",
        embedding_status="pending_cloud",
    )
    repo.upsert_batch(FileIndexBatchRequest(device_id="win", items=[IndexedFileUpsertItem(file=rec, chunks=[chunk])]))

    browsed = repo.browse_files(drive_letter="E", media_kind="document", query="budget")
    assert browsed["total"] == 1
    assert browsed["items"][0]["file_name"] == "budget_2026.pdf"
    assert browsed["items"][0]["chunk_count"] == 1

    fid = browsed["items"][0]["id"]
    chunks = repo.get_file_chunks(fid)
    assert len(chunks) == 1
    assert "Annual cloud hosting plan" in chunks[0]["chunk_text"]
    assert chunks[0]["embedding_status"] == "pending_cloud"
