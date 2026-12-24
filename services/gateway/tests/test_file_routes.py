from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import pytest

from gateway.api.routes import files
from gateway.main import app


@pytest.fixture
def index(monkeypatch) -> MagicMock:
    index = MagicMock(return_value={"file": {"metadata": {"camera": "Canon"}}, "chunks": ["[File: a.jpg]\nTotal 500 taka"]})
    monkeypatch.setattr(files, "_file_index", index)
    return index


def test_the_preview_of_a_picture_shows_its_words_and_counts_as_a_visit(tmp_path, index):
    (tmp_path / "a.jpg").write_bytes(b"\xff\xd8\xff")
    answer = TestClient(app).post("/api/v1/files/read", json={"file_path": str(tmp_path / "a.jpg")}).json()
    assert answer["content"] == "Total 500 taka" and answer["metadata"] == {"camera": "Canon"}
    assert index.call_args.args == ("POST", "visited")


def test_text_files_are_still_read_from_disk(tmp_path, index):
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
    assert TestClient(app).post("/api/v1/files/read", json={"file_path": str(tmp_path / "a.txt")}).json()["content"] == "hello"


def test_a_file_is_never_deleted_for_good_when_the_recycle_bin_fails(tmp_path, monkeypatch):
    import send2trash

    monkeypatch.setattr(send2trash, "send2trash", MagicMock(side_effect=OSError("no recycle bin")))
    (tmp_path / "keep.txt").write_text("x")
    answer = TestClient(app).post("/api/v1/files/delete", json={"file_path": str(tmp_path / "keep.txt")})
    assert answer.status_code == 500 and "nothing was deleted" in answer.json()["detail"]
    assert (tmp_path / "keep.txt").exists()
