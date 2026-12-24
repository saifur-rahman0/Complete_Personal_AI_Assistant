"""What is read out of files: metadata, words in pictures, visits, and finding files by meaning."""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

import pytest

from automation_service.repository.sqlite_file_index import SqliteFileIndexRepository
from contracts.files import FileChunkRecord, FileHybridSearchRequest, FileIndexBatchRequest, IndexedFileRecord, IndexedFileUpsertItem
from contracts.files.index_models import CONTENT_VERSION, FileIndexConfigPatch

DEVICE = "pc"


@pytest.fixture
def index(tmp_path: Path) -> SqliteFileIndexRepository:
    return SqliteFileIndexRepository(str(tmp_path / "files.db"))


def _item(path: str, text: str = "", *, kind: str = "image", version: int = CONTENT_VERSION, vector=None, mtime_ns: int = 1, **metadata):
    name = path.rsplit("\\", 1)[-1]
    chunk = FileChunkRecord(
        chunk_text=text, embedding=vector or [], embedding_provider="gemini" if vector else "local",
        embedding_status="ready" if vector else "local_only",
    )
    return IndexedFileUpsertItem(
        file=IndexedFileRecord(
            device_id=DEVICE, file_name=name, file_path=path, parent_dir=path.rsplit("\\", 1)[0], drive_letter=path[0],
            file_type=name.rsplit(".", 1)[-1], media_kind=kind, size_bytes=10, mtime_ns=mtime_ns,
            mtime_utc=datetime(2026, 1, 1, tzinfo=timezone.utc), content_version=version, metadata=metadata,
        ),
        chunks=[chunk] if text else [],
    )


def _add(index, *items):
    return index.upsert_batch(FileIndexBatchRequest(device_id=DEVICE, items=list(items)))


def _vector(position: int) -> list[float]:
    return [1.0 if i == position else 0.0 for i in range(768)]


def test_an_older_database_gets_the_new_columns_and_keeps_its_files(tmp_path: Path):
    path = str(tmp_path / "old.db")
    index = SqliteFileIndexRepository(path)
    _add(index, _item(r"D:\Photos\a.jpg", "a photo"))
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("DROP INDEX idx_files_visit")
        conn.execute("DROP INDEX idx_files_unread")
        for column in ("metadata_json", "content_version", "visited_at", "visit_count", "visit_pending"):
            conn.execute(f"ALTER TABLE files DROP COLUMN {column}")

    found = SqliteFileIndexRepository(path).content(DEVICE, r"D:\Photos\a.jpg")

    assert found.chunks == ["a photo"]
    assert found.file.content_version == 0 and found.file.metadata == {}


def test_a_quick_look_does_not_replace_what_was_read_before(index):
    path = r"D:\Photos\a.jpg"
    _add(index, _item(path, "Invoice 2041", camera="Canon"))
    _add(index, _item(path, "a.jpg", version=0))
    assert index.content(DEVICE, path).chunks == ["Invoice 2041"]
    assert index.content(DEVICE, path).file.metadata == {"camera": "Canon"}

    _add(index, _item(path, "a.jpg", version=0, mtime_ns=2))  # the picture itself changed
    assert index.content(DEVICE, path).chunks == ["a.jpg"]


def test_text_that_did_not_change_keeps_its_vector(index):
    path = r"E:\Work\plan.pdf"
    _add(index, _item(path, "the plan", kind="document", vector=_vector(3), version=0))
    _add(index, _item(path, "the plan", kind="document", pages=4))
    found = index.content(DEVICE, path)
    assert found.embedded and found.file.metadata == {"pages": 4}


def test_unread_files_come_in_a_useful_order(index):
    _add(
        index,
        _item(r"D:\Photos\camera.jpg", "x", version=0), _item(r"D:\Shots\screen.png", "x", version=0),
        _item(r"D:\Films\film.mkv", "x", kind="video", version=0), _item(r"D:\Scan\scan.pdf", "x", kind="document", version=0),
        _item(r"D:\Code\main.py", "x", kind="code", version=0), _item(r"D:\Photos\known.jpg", "x"),
        _item(r"D:\Private\secret.png", "x", version=0),
    )
    index.patch_config(FileIndexConfigPatch(exclude_paths=[r"D:\Private"]))

    unread = index.unread(DEVICE)

    assert [i.file_path.rsplit("\\", 1)[-1] for i in unread.items] == ["scan.pdf", "screen.png", "camera.jpg", "film.mkv"]
    assert unread.total == 4


def test_a_visit_waits_until_the_file_was_read(index):
    _add(index, _item(r"D:\Photos\a.jpg", "x"))
    index.mark_visited("", r"D:\Photos\a.jpg")
    index.mark_visited(DEVICE, r"D:\New\b.png")  # not indexed yet

    waiting = index.unread(DEVICE, visited_only=True).items
    assert {i.file_path for i in waiting} == {r"D:\Photos\a.jpg", r"D:\New\b.png"} and all(i.visited for i in waiting)

    index.visit_done(DEVICE, r"D:\Photos\a.jpg")
    assert [i.file_path for i in index.unread(DEVICE, visited_only=True).items] == [r"D:\New\b.png"]
    _add(index, _item(r"D:\Photos\a.jpg", "y", mtime_ns=5))
    assert index.content(DEVICE, r"D:\Photos\a.jpg").file.visit_count == 1


def test_a_file_is_found_by_meaning_without_a_common_word(index):
    _add(
        index,
        _item(r"D:\Photos\IMG_1.jpg", "a birthday party with a cake", vector=_vector(1)),
        _item(r"D:\Photos\IMG_2.jpg", "a parked motorcycle", vector=_vector(2)),
    )
    found = index.hybrid_search(FileHybridSearchRequest(query="jonmodin utsob", query_embedding=_vector(1)))
    assert found.results[0].file.file_name == "IMG_1.jpg" and "meaning" in found.results[0].match_reasons

    _add(index, _item(r"D:\Photos\IMG_3.jpg", "candles and balloons", vector=_vector(5)))  # the vectors in memory are renewed
    assert index.hybrid_search(FileHybridSearchRequest(query="alo", query_embedding=_vector(5))).results[0].file.file_name == "IMG_3.jpg"


def test_bangla_words_in_a_picture_are_found(index):
    _add(index, _item(r"D:\Photos\IMG_1.jpg", "মোট টাকা ১২৫০০"), _item(r"D:\Photos\IMG_2.jpg", "একটি নদীর ছবি"))
    assert index.hybrid_search(FileHybridSearchRequest(query="টাকা")).results[0].file.file_name == "IMG_1.jpg"
    assert index.browse_files(query="টাকা")["total"] == 1
