"""Undo must never replace a newer file, and one dead record must not block the older ones."""

import shutil

import pytest

from contracts.execution import VerificationStatus
from windows_agent.verification.undo_stack import UndoStack


@pytest.fixture
def undo(tmp_path) -> UndoStack:
    return UndoStack(db_path=tmp_path / "db" / "undo.db")


def _moved(undo, tmp_path, name: str):
    src, dst = tmp_path / name, tmp_path / "archive" / name
    dst.parent.mkdir(exist_ok=True)
    src.write_text(f"old {name}")
    shutil.move(src, dst)
    return src, dst


def test_undo_leaves_a_newer_file_alone_and_works_once_the_way_is_free(undo, tmp_path):
    src, dst = _moved(undo, tmp_path, "a.txt")
    rec_id = undo.record_file_move(src, dst)
    src.write_text("NEW")

    res = undo.undo_last()
    assert res.status == VerificationStatus.FAILED and "another file" in res.message
    assert (src.read_text(), dst.read_text()) == ("NEW", "old a.txt")

    src.unlink()
    assert undo.undo_last(rec_id).status == VerificationStatus.DONE
    assert src.read_text() == "old a.txt"
    assert undo.undo_last(rec_id).status == VerificationStatus.FAILED  # only once


def test_a_blocked_undo_does_not_block_the_one_before(undo, tmp_path):
    older = _moved(undo, tmp_path, "older.txt")
    undo.record_file_move(*older)
    newer = _moved(undo, tmp_path, "newer.txt")
    undo.record_file_move(*newer)
    newer[0].write_text("NEW")

    assert undo.undo_last().status == VerificationStatus.FAILED
    assert not older[0].exists()  # the failed undo did not silently take another one
    assert undo.undo_last().status == VerificationStatus.DONE
    assert older[0].exists()


def test_records_whose_files_are_gone_are_passed_over(undo, tmp_path):
    good = _moved(undo, tmp_path, "good.txt")
    undo.record_file_move(*good)
    for n in range(13):
        undo.record_file_move(tmp_path / f"x{n}", tmp_path / "gone" / f"x{n}")
    undo.record_folder_create(tmp_path / "gone")

    res = undo.undo_last()
    assert res.status == VerificationStatus.DONE and good[0].exists()
    assert "14 newer" in res.message
    assert undo.list_records() == []
    assert undo.undo_last().status == VerificationStatus.FAILED


def test_batch_undo_restores_what_it_can_and_keeps_the_rest(undo, tmp_path):
    pairs = [_moved(undo, tmp_path, name) for name in ("1.txt", "2.txt", "3.txt")]
    rec_id = undo.record_batch_move([{"src": str(s), "dst": str(d)} for s, d in pairs])
    pairs[1][0].write_text("NEW")
    pairs[2][1].unlink()

    res = undo.undo_last()
    assert res.status == VerificationStatus.UNVERIFIED and res.data == {"restored": 1, "failed": 2}
    assert pairs[1][0].read_text() == "NEW" and pairs[1][1].read_text() == "old 2.txt"

    pairs[1][0].unlink()
    assert undo.undo_last(rec_id).status == VerificationStatus.DONE
    assert pairs[1][0].read_text() == "old 2.txt"
