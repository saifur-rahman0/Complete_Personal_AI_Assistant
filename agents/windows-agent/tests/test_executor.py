from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional
import pytest
from contracts.approvals.models import ApprovalResponse, ApprovalStatus
from contracts.tasks.models import TaskPriority, TaskResponse, TaskStatus, TaskTargetDevice
from windows_agent.executor import TaskExecutor
from windows_agent.tools.file_tools import FileTools


class FakeTaskClient:
    def __init__(self, should_approve: bool = True) -> None:
        self.should_approve = should_approve
        self.task_updates: List[Dict] = []
        self.approvals_requested: List[Dict] = []

    def update_task(
        self,
        task_id: str,
        status: Optional[TaskStatus] = None,
        progress_pct: Optional[int] = None,
        result_summary: Optional[str] = None,
        error_message: Optional[str] = None,
        result_data: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.task_updates.append({
            "task_id": task_id,
            "status": status,
            "progress_pct": progress_pct,
            "result_summary": result_summary,
            "error_message": error_message,
            "result_data": result_data,
        })

    def request_approval(self, task_id: str, action_type: str, description: str, details: dict = None) -> ApprovalResponse:
        self.approvals_requested.append({
            "task_id": task_id,
            "action_type": action_type,
            "description": description,
        })
        return ApprovalResponse(
            id="appr-123",
            task_id=task_id,
            action_type=action_type,
            description=description,
            status=ApprovalStatus.PENDING,
            created_at=datetime.now(timezone.utc),
        )

    def poll_approval(self, approval_id: str, timeout_seconds: float = 60.0) -> ApprovalResponse:
        status = ApprovalStatus.APPROVED if self.should_approve else ApprovalStatus.REJECTED
        return ApprovalResponse(
            id=approval_id,
            task_id="t-1",
            action_type="file_move",
            description="desc",
            status=status,
            created_at=datetime.now(timezone.utc),
            rejection_reason="User denied action" if not self.should_approve else None,
        )


@pytest.fixture
def sandbox_env(tmp_path):
    tools = FileTools(allowed_roots=[tmp_path.resolve()])
    return tmp_path, tools


def test_executor_read_only_task(sandbox_env):
    tmp_path, tools = sandbox_env
    (tmp_path / "notes.txt").write_text("content")

    fake_client = FakeTaskClient()
    executor = TaskExecutor(client=fake_client, tools=tools)

    task = TaskResponse(
        id="task-1",
        title="List files",
        status=TaskStatus.PENDING,
        priority=TaskPriority.NORMAL,
        target_device=TaskTargetDevice.WINDOWS,
        payload={"action": "list_directory", "directory_path": str(tmp_path)},
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    executor.execute(task)

    # Verify no approvals were needed for read-only operation
    assert len(fake_client.approvals_requested) == 0

    # Verify completed
    final_update = fake_client.task_updates[-1]
    assert final_update["status"] == TaskStatus.COMPLETED
    assert "1 item" in final_update["result_summary"]


def test_executor_move_file_approved(sandbox_env):
    tmp_path, tools = sandbox_env
    src = tmp_path / "source.txt"
    src.write_text("move me")
    dest_dir = tmp_path / "archive"
    dest_dir.mkdir()

    fake_client = FakeTaskClient(should_approve=True)
    executor = TaskExecutor(client=fake_client, tools=tools)

    task = TaskResponse(
        id="task-2",
        title="Move source.txt to archive",
        status=TaskStatus.PENDING,
        priority=TaskPriority.NORMAL,
        target_device=TaskTargetDevice.WINDOWS,
        payload={
            "action": "move_file",
            "source_path": str(src),
            "destination_path": str(dest_dir),
            "require_approval": True,
        },
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    executor.execute(task)

    # Approval requested
    assert len(fake_client.approvals_requested) == 1
    assert fake_client.approvals_requested[0]["action_type"] == "file_move"

    # Execution succeeded
    assert not src.exists()
    assert (dest_dir / "source.txt").exists()
    assert fake_client.task_updates[-1]["status"] == TaskStatus.COMPLETED


def test_executor_move_file_rejected(sandbox_env):
    tmp_path, tools = sandbox_env
    src = tmp_path / "critical.txt"
    src.write_text("do not move")
    dest_dir = tmp_path / "somewhere"
    dest_dir.mkdir()

    fake_client = FakeTaskClient(should_approve=False)  # User clicks Reject
    executor = TaskExecutor(client=fake_client, tools=tools)

    task = TaskResponse(
        id="task-3",
        title="Move critical.txt",
        status=TaskStatus.PENDING,
        priority=TaskPriority.NORMAL,
        target_device=TaskTargetDevice.WINDOWS,
        payload={
            "action": "move_file",
            "source_path": str(src),
            "destination_path": str(dest_dir),
            "require_approval": True,
        },
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    executor.execute(task)

    # Approval requested
    assert len(fake_client.approvals_requested) == 1

    # File NOT moved because user rejected
    assert src.exists()
    assert not (dest_dir / "critical.txt").exists()

    # Task marked as failed due to rejection
    final_update = fake_client.task_updates[-1]
    assert final_update["status"] == TaskStatus.FAILED
    assert "rejected" in final_update["error_message"].lower()


def test_parallel_worker_and_activity_monitor():
    from unittest.mock import patch
    from windows_agent.activity_monitor import DeviceActivityMonitor, _categorize_window
    from windows_agent.worker import WindowsAgentWorker

    assert _categorize_window("main.py - Visual Studio Code") == "coding"
    assert _categorize_window("Google Chrome") == "browser"

    mon = DeviceActivityMonitor()
    with patch.object(mon, "get_foreground_window_title", return_value="VS Code"), patch.object(
        mon, "get_idle_seconds", return_value=2.0
    ):
        snap = mon.sample()
        assert snap.active_app_category == "coding"
        assert snap.cpu_percent >= 0.0

    executed = []

    class _FakeExecutor:
        def execute(self, task):
            executed.append(task.id)

    now = datetime.now(timezone.utc)
    fake_tasks = [
        TaskResponse(
            id=f"t-{i}",
            title=f"Parallel task {i}",
            status=TaskStatus.PENDING,
            priority=TaskPriority.HIGH if i == 0 else TaskPriority.NORMAL,
            target_device=TaskTargetDevice.WINDOWS,
            payload={"action": "system_telemetry"},
            created_at=now,
            updated_at=now,
        )
        for i in range(3)
    ]

    worker = WindowsAgentWorker(max_workers=3)
    worker.running = True
    try:
        with patch("windows_agent.worker.task_client.list_tasks", return_value=fake_tasks), patch(
            "windows_agent.worker.task_executor", _FakeExecutor()
        ):
            count = worker.poll_and_execute()
            assert count == 3
            worker._executor_pool.shutdown(wait=True)
            assert set(executed) == {"t-0", "t-1", "t-2"}
    finally:
        worker.running = False


class _StoppingClient(FakeTaskClient):
    """The user stops the task: before it starts, or after the first file."""

    def __init__(self, *, before_start: bool) -> None:
        super().__init__()
        self.before_start = before_start

    def update_task(self, task_id, status=None, **kwargs):
        super().update_task(task_id, status=status, **kwargs)
        now = datetime.now(timezone.utc)
        return TaskResponse(
            id=task_id, title="t", status=TaskStatus.CANCELLED if self.before_start else status or TaskStatus.RUNNING,
            priority=TaskPriority.NORMAL, target_device=TaskTargetDevice.WINDOWS, created_at=now, updated_at=now,
        )

    def is_cancelled(self, _task_id):
        return True


def _copy_task(folder: Path) -> TaskResponse:
    now = datetime.now(timezone.utc)
    return TaskResponse(
        id="t-stop", title="Copy", status=TaskStatus.PENDING, priority=TaskPriority.NORMAL, target_device=TaskTargetDevice.WINDOWS,
        payload={"action": "copy_file", "source_path": str(folder / "src"), "destination_path": str(folder / "out")},
        created_at=now, updated_at=now,
    )


def test_search_files_preserves_newest_first_and_includes_modified_at(tmp_path):
    import os
    from windows_agent.tools.file_tools import FileTools

    old_f = tmp_path / "alpha_old.mkv"
    new_f = tmp_path / "zeta_new.mkv"
    old_f.write_bytes(b"old")
    new_f.write_bytes(b"new")
    os.utime(old_f, (1700000000, 1700000000))
    os.utime(new_f, (1766900000, 1766900000))

    fake_client = FakeTaskClient()
    executor = TaskExecutor(tools=FileTools(allowed_roots=[tmp_path]), client=fake_client)
    now = datetime.now(timezone.utc)
    task = TaskResponse(
        id="t-search-mtime",
        title="Search",
        status=TaskStatus.PENDING,
        priority=TaskPriority.NORMAL,
        target_device=TaskTargetDevice.WINDOWS,
        payload={"action": "search_files", "directory_path": str(tmp_path), "pattern": "*", "recursive": True},
        created_at=now,
        updated_at=now,
    )
    executor.execute(task)
    final_update = fake_client.task_updates[-1]
    assert final_update["status"] == TaskStatus.COMPLETED
    files = final_update["result_data"]["files"]
    assert [f["name"] for f in files] == ["zeta_new.mkv", "alpha_old.mkv"]
    assert all(f["modified_at"] for f in files)


def test_recycle_bin_delete_skips_approval_when_confirmed_but_permanent_forces_approval(tmp_path):
    target = tmp_path / "bye.txt"
    target.write_text("bye")
    fake_client = FakeTaskClient(should_approve=False)
    executor = TaskExecutor(tools=FileTools(allowed_roots=[tmp_path]), client=fake_client)
    now = datetime.now(timezone.utc)

    # Permanent delete MUST still require approval even if require_approval=False is passed
    perm_task = TaskResponse(
        id="t-del-perm",
        title="Delete perm",
        status=TaskStatus.PENDING,
        priority=TaskPriority.NORMAL,
        target_device=TaskTargetDevice.WINDOWS,
        payload={"action": "delete_file", "file_path": str(target), "permanent": True, "require_approval": False},
        created_at=now,
        updated_at=now,
    )
    executor.execute(perm_task)
    assert len(fake_client.approvals_requested) == 1
    assert target.exists()

    # Recycle Bin delete with require_approval=False runs without requesting an approval card
    fake_client2 = FakeTaskClient(should_approve=False)
    executor2 = TaskExecutor(tools=FileTools(allowed_roots=[tmp_path]), client=fake_client2)
    bin_task = TaskResponse(
        id="t-del-bin",
        title="Delete bin",
        status=TaskStatus.PENDING,
        priority=TaskPriority.NORMAL,
        target_device=TaskTargetDevice.WINDOWS,
        payload={"action": "delete_file", "file_path": str(target), "permanent": False, "require_approval": False},
        created_at=now,
        updated_at=now,
    )
    from unittest.mock import patch
    from contracts.files.models import FileActionResult, FileActionType

    def _fake_del(path, permanent=False):
        Path(path).unlink()
        return FileActionResult(action=FileActionType.DELETE_FILE, success=True, message="Moved to Recycle Bin.")

    with patch.object(executor2.tools, "delete_file", side_effect=_fake_del):
        executor2.execute(bin_task)
    assert fake_client2.approvals_requested == []
    assert fake_client2.task_updates[-1]["status"] == TaskStatus.COMPLETED
    assert not target.exists()


@pytest.mark.parametrize("before_start", [True, False])
def test_a_cancelled_task_copies_nothing_more(tmp_path, monkeypatch, before_start):
    import windows_agent.executor as module

    (tmp_path / "src").mkdir()
    for name in "abc":
        (tmp_path / "src" / f"{name}.txt").write_text(name)
    monkeypatch.setattr(module, "_STOP_CHECK_S", 0.0)
    client = _StoppingClient(before_start=before_start)
    index = type("Index", (), {"note_visit": lambda self, *paths: None})()
    TaskExecutor(client=client, tools=FileTools(allowed_roots=[tmp_path.resolve()]), index=index).execute(_copy_task(tmp_path))

    assert not list((tmp_path / "out").rglob("*.txt"))
    if before_start:
        assert len(client.task_updates) == 1
    else:
        assert client.task_updates[-1]["status"] == TaskStatus.CANCELLED
        assert client.task_updates[-1]["result_summary"].startswith("Stopped.")
