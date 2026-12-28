import sqlite3
from datetime import datetime, timezone
from fastapi.testclient import TestClient

from automation_service.main import app
from automation_service.repository.sqlite_file_index import SqliteFileIndexRepository
from contracts.files.index_models import (
    FileChunkEmbeddingPatch,
    FileChunkRecord,
    FileHybridSearchRequest,
    FileIndexBatchRequest,
    FileIndexConfigPatch,
    IndexedFileRecord,
    IndexedFileUpsertItem,
)


def test_sqlite_file_index_hybrid_search_and_lifecycle(tmp_path):
    repo = SqliteFileIndexRepository(db_path=tmp_path / "file_index.db")

    ep_path = r"D:\Media\Movies\One Punch Men\One Punch Man S01E09 [720p BD x265 10bit Multi Audio] ESub.mkv"
    doc_path = r"C:\Users\Saifu\Documents\Budget_November_2026.pdf"

    now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
    nov_date = datetime(2026, 11, 15, 10, 0, tzinfo=timezone.utc)

    batch = FileIndexBatchRequest(
        device_id="windows",
        items=[
            IndexedFileUpsertItem(
                file=IndexedFileRecord(
                    file_path=ep_path,
                    file_name="One Punch Man S01E09 [720p BD x265 10bit Multi Audio] ESub.mkv",
                    file_type="mkv",
                    drive_letter="D",
                    parent_dir=r"D:\Media\Movies\One Punch Men",
                    media_kind="video",
                    size_bytes=188_743_680,
                    ctime_utc=now,
                    mtime_utc=now,
                    file_hash="stat:188743680:1",
                    normalized_tokens="one punch men movies media one punch man s01e09 season 1 episode 9",
                    index_status="metadata_only",
                ),
                chunks=[],
            ),
            IndexedFileUpsertItem(
                file=IndexedFileRecord(
                    file_path=doc_path,
                    file_name="Budget_November_2026.pdf",
                    file_type="pdf",
                    drive_letter="C",
                    parent_dir=r"C:\Users\Saifu\Documents",
                    media_kind="document",
                    size_bytes=42000,
                    ctime_utc=nov_date,
                    mtime_utc=nov_date,
                    file_hash="sha256-budget-1",
                    normalized_tokens="budget november 2026 documents",
                    index_status="indexed",
                ),
                chunks=[
                    FileChunkRecord(
                        chunk_index=0,
                        chunk_text="[File: Budget_November_2026.pdf | Date: 2026-11-15] Q4 software project budget allocation is 45000 BDT.",
                    )
                ],
            ),
        ],
    )
    upserted = repo.upsert_batch(batch)
    assert upserted.upserted_files == 2
    assert upserted.upserted_chunks == 2

    # 1. Bangla transliterated folder + episode search hits D:\Media\Movies\One Punch Men\...S01E09...mkv
    res_ep = repo.hybrid_search(
        FileHybridSearchRequest(
            query="ওয়ান পাঞ্চ ম্যান ফোল্ডারে সিজন ওয়ানের এপিসোড নাইন কোনটা",
            folder_hint="ওয়ান পাঞ্চ ম্যান",
            drive_letter="D",
            limit=5,
        )
    )
    assert len(res_ep.results) >= 1
    assert res_ep.results[0].file.file_path == ep_path

    # 2. Content search + date range filter hits November Budget PDF and returns snippet
    res_doc = repo.hybrid_search(
        FileHybridSearchRequest(
            query="project budget allocation",
            date_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
            date_to=datetime(2026, 12, 1, tzinfo=timezone.utc),
            limit=5,
        )
    )
    assert len(res_doc.results) == 1
    assert res_doc.results[0].file.file_name == "Budget_November_2026.pdf"
    assert "45000 BDT" in (res_doc.results[0].matched_chunk or "")

    # 3. Cloud embedding queue lifecycle
    pending = repo.get_pending_cloud_chunks(limit=10)
    assert pending.total_pending == 1
    updated_emb = repo.commit_cloud_embeddings(
        [FileChunkEmbeddingPatch(chunk_id=pending.items[0].chunk_id, embedding=[0.5, 0.25, 0.1])]
    )
    assert updated_emb == 1
    assert repo.get_pending_cloud_chunks(limit=10).total_pending == 0

    # 4. Stats & config patching
    patched = repo.patch_config(FileIndexConfigPatch(paused=True, include_paths=[r"D:\Media"], exclude_paths=[r"D:\Temp"], trigger_rescan=True))
    assert patched.paused is True
    assert patched.include_paths == [r"D:\Media"]
    assert patched.rescan_requested is True

    # 5. Prune missing (including nested folder prefix)
    removed = repo.prune_missing("windows", [doc_path])
    assert removed == 1
    assert repo.get_stats().total_files == 1

    repo.upsert_batch(
        FileIndexBatchRequest(
            device_id="windows",
            items=[
                IndexedFileUpsertItem(
                    file=IndexedFileRecord(
                        file_path=r"D:\Backup\Movies\ep.mkv",
                        file_name="ep.mkv",
                        file_type="mkv",
                        drive_letter="D",
                        parent_dir=r"D:\Backup\Movies",
                        media_kind="video",
                        size_bytes=123,
                        ctime_utc=now,
                        mtime_utc=now,
                        file_hash="stat:123:1",
                        normalized_tokens="backup movies ep mkv",
                        index_status="metadata_only",
                    ),
                    chunks=[FileChunkRecord(chunk_index=0, chunk_text="backup movie episode")],
                )
            ],
        )
    )
    assert repo.get_stats().total_files == 2
    assert repo.prune_missing("windows", [r"D:\Backup"]) == 1
    assert repo.get_stats().total_files == 1


def test_file_index_api_routes(tmp_path, monkeypatch):
    from automation_service.api.routes import file_index as fi_routes

    test_repo = SqliteFileIndexRepository(db_path=tmp_path / "api_index.db")
    monkeypatch.setattr(fi_routes, "sqlite_file_index", test_repo)

    client = TestClient(app)
    stats = client.get("/api/v1/files/index/stats")
    assert stats.status_code == 200
    assert stats.json()["total_files"] == 0

    patch_res = client.patch("/api/v1/files/index/config", json={"paused": True, "include_paths": [r"D:\Projects"]})
    assert patch_res.status_code == 200
    assert patch_res.json()["paused"] is True
    assert patch_res.json()["include_paths"] == [r"D:\Projects"]


def test_sending_files_to_gemini_is_off_until_the_user_turns_it_on(tmp_path):
    db = tmp_path / "old.db"
    assert SqliteFileIndexRepository(db_path=db).get_stats().online_embedding_enabled is False

    # A database from before the question was asked: the switch was on by default and has to go off once.
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE indexer_config DROP COLUMN online_allowed_at")
        conn.execute("UPDATE indexer_config SET online_embedding_enabled = 1, paused = 1")
    migrated = SqliteFileIndexRepository(db_path=db)
    assert migrated.get_stats().online_embedding_enabled is False and migrated.get_stats().paused is True

    # What the user chooses afterwards stays, also after a restart.
    migrated.patch_config(FileIndexConfigPatch(online_embedding_enabled=True))
    assert SqliteFileIndexRepository(db_path=db).get_stats().online_embedding_enabled is True
