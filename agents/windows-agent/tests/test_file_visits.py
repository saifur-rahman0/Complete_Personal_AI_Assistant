"""A file that is used for the user is read well and embedded at once."""

from pathlib import Path
from unittest.mock import MagicMock

from PIL import Image
import pytest

from contracts.files.index_models import CONTENT_VERSION, FileChunkEmbeddingPatch, FileUnreadItem
import windows_agent.indexer
from windows_agent.indexer.cold_indexer import ColdFileIndexer
from windows_agent.indexer.image_text import BY_MODEL, BY_WINDOWS, ImageReading, image_reader
from windows_agent.tools.file_tools import FileTools


class _Index(ColdFileIndexer):
    """Keeps in memory what would be sent to the automation service."""

    def __init__(self) -> None:
        super().__init__()
        self.running = True
        self.online = True
        self.uploaded: dict = {}
        self.calls: list = []

    def _upload_batch(self, items):
        self.uploaded.update({i.file.file_path: i for i in items})
        return True

    def _fetch_remote_config(self):
        return {"online_embedding_enabled": self.online, "paused": False}

    def _ask_index(self, method, path, **request):
        self.calls.append(path)
        item = self.uploaded.get((request.get("params") or {}).get("file_path"))
        if path != "content" or not item:
            return None
        return {
            "file": item.file.model_dump(mode="json"), "chunks": [c.chunk_text for c in item.chunks],
            "embedded": all(c.embedding_status == "ready" for c in item.chunks),
        }


@pytest.fixture
def index(monkeypatch) -> _Index:
    index = _Index()
    index.asked = []

    def read(images, *, use_model):
        index.asked.append(use_model)
        return ImageReading("মোট টাকা", "A bill on a table.", "receipt", ["bill"], BY_MODEL) if use_model else ImageReading("Total 500 taka", read_by=BY_WINDOWS)

    monkeypatch.setattr(image_reader, "read", read)
    index._cloud_embedder = MagicMock()
    index._cloud_embedder.embed_batch.side_effect = lambda items: [
        FileChunkEmbeddingPatch(chunk_id=i.chunk_id, embedding=[0.1] * 768, embedding_provider="gemini") for i in items
    ]
    return index


@pytest.fixture
def photo(tmp_path: Path) -> Path:
    Image.new("RGB", (50, 40), "white").save(tmp_path / "IMG_1.jpg")
    return tmp_path / "IMG_1.jpg"


def test_a_visited_picture_is_read_by_the_model_and_embedded_once(index, photo):
    assert index.read_visited(photo, online=True)
    item = index.uploaded[str(photo)]
    text = item.chunks[0].chunk_text
    assert "মোট টাকা" in text and "A bill on a table." in text and "50x40" in text
    assert item.chunks[0].embedding_status == "ready" and len(item.chunks[0].embedding) == 768
    assert item.file.metadata["read_by"] == BY_MODEL and item.file.content_version == CONTENT_VERSION
    assert "visit-done" in index.calls

    index.read_visited(photo, online=True)
    assert index.asked == [True]


def test_nothing_leaves_the_pc_when_online_embedding_is_off(index, photo):
    index.online = False
    index.read_visited(photo, online=False)
    assert "Total 500 taka" in index.text_in_pictures(photo)
    assert index.asked == [False]
    index._cloud_embedder.embed_batch.assert_not_called()


def test_background_reading_keeps_pictures_on_the_pc_until_they_are_visited(index, photo):
    index._read_quietly(photo)
    item = index.uploaded[str(photo)]
    assert "Total 500 taka" in item.chunks[0].chunk_text
    assert item.chunks[0].embedding_status == "local_only" and index.asked == [False]

    index.read_visited(photo, online=True)
    assert "মোট টাকা" in index.uploaded[str(photo)].chunks[0].chunk_text


def test_without_quota_a_visited_file_waits_for_its_vector(index, tmp_path):
    index._cloud_embedder.embed_batch.side_effect = lambda _items: []
    (tmp_path / "plan.md").write_text("The plan for March", encoding="utf-8")
    index.read_visited(tmp_path / "plan.md", online=True)
    assert index.uploaded[str(tmp_path / "plan.md")].chunks[0].embedding_status == "pending_cloud"


def test_the_quick_walk_does_not_open_pictures(index, photo):
    item = index._build_upsert_item(photo, photo.stat())
    assert item.file.content_version == 0 and not index.asked


def test_a_file_that_is_gone_leaves_the_index(index, tmp_path):
    index.read_visited(tmp_path / "gone.jpg", online=True)
    assert index.calls == ["prune-missing"]


def test_a_visited_folder_is_listed_in_the_index(index, photo, monkeypatch):
    monkeypatch.setattr(index, "_check_existing_fingerprints", lambda _paths: {})
    index.note_visit(photo.parent, photo)
    index._hand_in_visits()
    assert str(photo) in index.uploaded and index.calls == ["visited"]


def test_unread_files_that_failed_are_not_offered_again(index, monkeypatch):
    items = [{"file_path": "a.jpg", "media_kind": "image"}, {"file_path": "b.jpg", "media_kind": "image"}]
    monkeypatch.setattr(index, "_ask_index", lambda *_a, **_k: {"items": items})
    index._not_readable.add("a.jpg")
    assert index._unread(visited_only=False, limit=5) == [FileUnreadItem(file_path="b.jpg", media_kind="image")]


def test_reading_and_searching_in_a_picture(index, photo, monkeypatch):
    monkeypatch.setattr(windows_agent.indexer, "cold_indexer", index)
    tools = FileTools(allowed_roots=[photo.parent])
    assert "মোট টাকা" in tools.read_file_content(photo)["content"]
    assert tools.find_in_documents([str(photo)], "টাকা")[0]["matches"]


def test_a_file_is_never_deleted_for_good_when_the_recycle_bin_fails(tmp_path, monkeypatch):
    import send2trash

    monkeypatch.setattr(send2trash, "send2trash", MagicMock(side_effect=OSError("no recycle bin")))
    (tmp_path / "keep.txt").write_text("x")
    with pytest.raises(OSError, match="nothing was deleted"):
        FileTools(allowed_roots=[tmp_path]).delete_file(tmp_path / "keep.txt")
    assert (tmp_path / "keep.txt").exists()


def test_the_reader_knows_how_long_the_computer_was_left_alone():
    from windows_agent.indexer.cold_indexer import ColdFileIndexer

    assert ColdFileIndexer._idle_seconds() >= 0.0
