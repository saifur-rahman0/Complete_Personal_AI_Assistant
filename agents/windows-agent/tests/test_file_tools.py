from pathlib import Path
import pytest
from windows_agent.tools.file_tools import FileTools


@pytest.fixture
def sandbox_tools(tmp_path):
    # Isolated FileTools restricted only to tmp_path
    return FileTools(allowed_roots=[tmp_path.resolve()])


def test_list_and_search_directory(sandbox_tools, tmp_path):
    # Setup test files
    (tmp_path / "report.pdf").write_text("pdf content")
    (tmp_path / "photo.png").write_text("png content")
    sub = tmp_path / "subfolder"
    sub.mkdir()
    (sub / "nested.pdf").write_text("nested pdf")

    # List non-recursive
    items = sandbox_tools.list_directory(tmp_path, recursive=False)
    names = [i.name for i in items]
    assert "report.pdf" in names
    assert "photo.png" in names
    assert "subfolder" in names
    assert "nested.pdf" not in names

    # Search recursive
    pdf_results = sandbox_tools.search_files(tmp_path, pattern="*.pdf", recursive=True)
    pdf_names = [p.name for p in pdf_results]
    assert "report.pdf" in pdf_names
    assert "nested.pdf" in pdf_names
    assert "photo.png" not in pdf_names


def test_preview_and_execute_organize(sandbox_tools, tmp_path):
    # Setup unorganized files
    (tmp_path / "document1.pdf").write_text("content")
    (tmp_path / "document2.docx").write_text("content")
    (tmp_path / "photo1.png").write_text("content")
    (tmp_path / "archive.zip").write_text("content")

    # 1. Preview organize (Dry-run)
    preview = sandbox_tools.preview_organize(tmp_path, strategy="by_extension")
    assert preview["total_files"] == 4
    assert preview["categories"]["Documents"] == 2
    assert preview["categories"]["Images"] == 1
    assert preview["categories"]["Archives"] == 1

    # Files must still be at root (not moved yet)
    assert (tmp_path / "document1.pdf").exists()

    # 2. Execute organize
    result = sandbox_tools.execute_organize(tmp_path, strategy="by_extension")
    assert result.success is True
    assert result.affected_count == 4

    # Verify new folder structure
    assert (tmp_path / "Documents" / "document1.pdf").exists()
    assert (tmp_path / "Documents" / "document2.docx").exists()
    assert (tmp_path / "Images" / "photo1.png").exists()
    assert (tmp_path / "Archives" / "archive.zip").exists()
    assert not (tmp_path / "document1.pdf").exists()


def test_move_file(sandbox_tools, tmp_path):
    src = tmp_path / "source.txt"
    src.write_text("move me")
    dest_dir = tmp_path / "destination_folder"
    dest_dir.mkdir()

    res = sandbox_tools.move_file(src, dest_dir)
    assert res.success is True
    assert not src.exists()
    assert (dest_dir / "source.txt").exists()


def test_create_folder_and_copy_files(sandbox_tools, tmp_path):
    # Create target folder & copy multiple video files by pattern and explicit list
    (tmp_path / "clip1.mp4").write_bytes(b"video1")
    (tmp_path / "clip2.mkv").write_bytes(b"video2")
    (tmp_path / "note.txt").write_text("ignore")

    dest_folder = tmp_path / "Temporary"
    mk_res = sandbox_tools.create_folder(dest_folder)
    assert mk_res.success is True
    assert dest_folder.is_dir()

    copy_res = sandbox_tools.copy_files(
        destination_path=dest_folder,
        directory_path=tmp_path,
        pattern="*.mp4,*.mkv,*.mov",
    )
    assert copy_res.success is True
    assert copy_res.affected_count == 2
    assert (dest_folder / "clip1.mp4").exists()
    assert (dest_folder / "clip2.mkv").exists()
    assert not (dest_folder / "note.txt").exists()
    # Originals must still exist on copy
    assert (tmp_path / "clip1.mp4").exists()

    # Single-file + subfolder copy via TaskExecutor
    from datetime import datetime, timezone
    from unittest.mock import MagicMock
    from contracts.tasks.models import TaskPriority, TaskResponse, TaskStatus, TaskTargetDevice
    from windows_agent.executor import TaskExecutor

    mock_client = MagicMock()
    executor = TaskExecutor(client=mock_client, tools=sandbox_tools)
    dest2 = tmp_path / "Temporary2"
    task = TaskResponse(
        id="task-copy-1",
        title="File Action: Copy File",
        status=TaskStatus.PENDING,
        priority=TaskPriority.NORMAL,
        target_device=TaskTargetDevice.WINDOWS,
        payload={
            "action": "copy_file",
            "source_paths": [str(tmp_path / "clip1.mp4")],
            "destination_path": str(dest2),
            "require_approval": False,
        },
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    executor.execute(task)
    assert (dest2 / "clip1.mp4").read_bytes() == b"video1"
    last_call = mock_client.update_task.call_args_list[-1]
    assert last_call.kwargs["status"] == TaskStatus.COMPLETED
    assert last_call.kwargs["result_data"]["type"] == "copy_result"


def test_search_files_prunes_heavy_dirs(sandbox_tools, tmp_path):
    (tmp_path / "good_clip.mp4").write_bytes(b"ok")
    sub = tmp_path / "Movies"
    sub.mkdir()
    (sub / "movie.mkv").write_bytes(b"ok2")

    nm = tmp_path / "node_modules" / "pkg"
    nm.mkdir(parents=True)
    (nm / "ignored.mp4").write_bytes(b"skip")

    venv_dir = tmp_path / ".venv" / "lib"
    venv_dir.mkdir(parents=True)
    (venv_dir / "ignored2.mp4").write_bytes(b"skip2")

    found = sandbox_tools.search_files(tmp_path, pattern="*.mp4,*.mkv,*.mov", recursive=True)
    names = {f.name for f in found}
    assert names == {"good_clip.mp4", "movie.mkv"}




def test_moving_into_a_folder_that_does_not_exist_creates_it(sandbox_tools, tmp_path):
    for folder in ("New", "Archive 2.0", "deep/er"):
        src = tmp_path / "report.pdf"
        src.write_text("text")
        sandbox_tools.move_file(src, tmp_path / folder)
        assert (tmp_path / folder / "report.pdf").read_text() == "text"

    src = tmp_path / "report.pdf"
    src.write_text("text")
    sandbox_tools.move_file(src, f"{tmp_path / 'my.files'}/")
    assert (tmp_path / "my.files" / "report.pdf").exists()


def test_moving_to_a_new_file_name_still_renames(sandbox_tools, tmp_path):
    src = tmp_path / "report.pdf"
    src.write_text("text")
    sandbox_tools.move_file(src, tmp_path / "sub" / "final.pdf")
    assert (tmp_path / "sub" / "final.pdf").is_file()

    bare = tmp_path / "LICENSE"
    bare.write_text("text")
    sandbox_tools.move_file(bare, tmp_path / "other" / "LICENSE")
    assert (tmp_path / "other" / "LICENSE").is_file()


def test_copying_a_folder_keeps_existing_files_unless_overwrite(sandbox_tools, tmp_path):
    src = tmp_path / "project"
    (src / "docs").mkdir(parents=True)
    (src / "docs" / "plan.txt").write_text("OLD")
    (src / "docs" / "extra.txt").write_text("extra")
    backup = tmp_path / "backup" / "project" / "docs"
    backup.mkdir(parents=True)
    (backup / "plan.txt").write_text("NEWER WORK")

    res = sandbox_tools.copy_files(source_path=src, destination_path=tmp_path / "backup")
    assert (backup / "plan.txt").read_text() == "NEWER WORK"
    assert (backup / "extra.txt").read_text() == "extra"
    assert res.affected_count == 1 and any("plan.txt" in name for name in res.details["skipped"])

    again = sandbox_tools.copy_files(source_path=src, destination_path=tmp_path / "backup")
    assert again.affected_count == 0 and len(again.details["skipped"]) == 2

    sandbox_tools.copy_files(source_path=src, destination_path=tmp_path / "backup", overwrite=True)
    assert (backup / "plan.txt").read_text() == "OLD"


def test_fuzzy_directory_skips_dot_caches_and_tiny_substrings(sandbox_tools, tmp_path):
    (tmp_path / ".pytest_cache" / "v" / "cache").mkdir(parents=True)
    real = tmp_path / "Media" / "Movies"
    real.mkdir(parents=True)
    found = sandbox_tools._resolve_fuzzy_directory(tmp_path / "Movies")
    assert found == real.resolve()


def test_fuzzy_directory_does_not_redirect_missing_explicit_parent(sandbox_tools, tmp_path):
    (tmp_path / "Media" / "Movies").mkdir(parents=True)
    with pytest.raises(FileNotFoundError):
        sandbox_tools._resolve_fuzzy_directory(tmp_path / "Backup" / "Movies")


def test_copy_files_reports_chunked_progress_and_stops_cleanly(sandbox_tools, tmp_path):
    src = tmp_path / "video.bin"
    dst_dir = tmp_path / "dest"
    src.write_bytes(b"A" * (2 * 1024 * 1024 + 123))
    updates = []

    res = sandbox_tools.copy_files(
        source_path=src,
        destination_path=dst_dir,
        on_progress=lambda info: updates.append(info),
    )
    assert res.success is True
    assert (dst_dir / "video.bin").stat().st_size == src.stat().st_size
    assert any(u["progress_pct"] == 100 and u["files_done"] == 1 and u["files_total"] == 1 for u in updates)
    assert any(u["current_file"] == "video.bin" and u["bytes_total"] == src.stat().st_size for u in updates)

    # Mid-copy cancellation cleans up partial destination file
    dst_cancel = tmp_path / "cancel_dest"
    ticks = {"n": 0}

    def _stop_after_first_chunk():
        ticks["n"] += 1
        return ticks["n"] >= 3

    cancelled = sandbox_tools.copy_files(
        source_path=src,
        destination_path=dst_cancel,
        is_stopped=_stop_after_first_chunk,
    )
    assert cancelled.details["stopped"] is True
    assert not (dst_cancel / "video.bin").exists()
