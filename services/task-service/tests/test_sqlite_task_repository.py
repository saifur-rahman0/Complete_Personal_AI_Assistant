from datetime import timedelta
import sqlite3

from contracts.approvals.models import ApprovalStatus
from contracts.tasks.models import TaskCreateRequest, TaskPriority, TaskStatus, TaskUpdateRequest
from task_service.repositories.sqlite_task_repository import SqliteTaskRepository


def _repo(tmp_path, **kw):
    return SqliteTaskRepository(str(tmp_path / "tasks.db"), **kw)


def test_tasks_and_approvals_survive_reopen(tmp_path):
    repo = _repo(tmp_path)
    task = repo.create_task(TaskCreateRequest(title="Copy", priority=TaskPriority.HIGH, payload={"action": "copy_file"}))
    repo.update_task(task.id, TaskUpdateRequest(status=TaskStatus.COMPLETED, result_summary="Copied 2"))
    approval = repo.create_approval(task.id, "file_move", "Move x", {"source": "x"})

    again = _repo(tmp_path)
    loaded = again.get_task(task.id)
    assert (loaded.status, loaded.progress_pct, loaded.result_summary) == (TaskStatus.COMPLETED, 100, "Copied 2")
    assert loaded.payload == {"action": "copy_file"}
    assert again.get_approval(approval.id).details == {"source": "x"}


def test_confirm_token_reaches_agent_but_not_disk(tmp_path):
    repo = _repo(tmp_path)
    task = repo.create_task(TaskCreateRequest(title="Move"))
    approval = repo.create_approval(task.id, "file_move", "Move x")
    resolved = repo.resolve_approval(approval.id, True)
    repo.attach_confirm_token(resolved.model_copy(update={"confirm_token": "secret-token"}))

    assert repo.get_approval(approval.id).confirm_token == "secret-token"
    assert repo.list_approvals()[0].confirm_token is None
    with sqlite3.connect(repo.db_path) as conn:
        assert "secret-token" not in "".join(r[0] for r in conn.execute("SELECT doc_json FROM approvals"))


def test_restart_closes_orphaned_and_stale_work(tmp_path):
    repo = _repo(tmp_path)
    running, waiting, fresh = (repo.create_task(TaskCreateRequest(title=t)) for t in ("run", "wait", "fresh"))
    repo.update_task(running.id, TaskUpdateRequest(status=TaskStatus.RUNNING))
    repo.update_task(waiting.id, TaskUpdateRequest(status=TaskStatus.AWAITING_APPROVAL))
    approval = repo.create_approval(waiting.id, "file_move", "Move x")

    again = _repo(tmp_path)
    assert again.recover_after_restart() == 2
    assert again.get_task(running.id).status == TaskStatus.FAILED
    assert again.get_task(waiting.id).status == TaskStatus.FAILED
    assert again.get_approval(approval.id).status == ApprovalStatus.EXPIRED
    assert again.get_task(fresh.id).status == TaskStatus.PENDING

    again.recover_after_restart(max_pending_age=timedelta(0))
    assert again.get_task(fresh.id).status == TaskStatus.CANCELLED


def test_old_finished_tasks_are_limited_but_active_ones_are_not(tmp_path):
    repo = _repo(tmp_path, finished_list_limit=2, finished_keep_limit=3)
    active = repo.create_task(TaskCreateRequest(title="active"))
    done = [repo.create_task(TaskCreateRequest(title=f"d{i}")) for i in range(5)]
    for t in done:
        repo.update_task(t.id, TaskUpdateRequest(status=TaskStatus.COMPLETED))
    assert {t.id for t in repo.list_tasks()} == {active.id, done[4].id, done[3].id}
    repo.recover_after_restart()
    assert repo.get_task(done[0].id) is None and repo.get_task(done[2].id) is not None


def test_update_task_ignores_explicit_null_for_non_nullable_fields(tmp_path):
    from task_service.repositories.task_repository import InMemoryTaskRepository

    for repo in (SqliteTaskRepository(tmp_path / "null_guard.db"), InMemoryTaskRepository()):
        t = repo.create_task(TaskCreateRequest(title="guard"))
        updated = repo.update_task(
            t.id,
            TaskUpdateRequest(status=TaskStatus.RUNNING, progress_pct=None, result_data=None),
        )
        assert updated is not None
        assert updated.progress_pct == 25
        assert updated.result_data == {}
        assert len(repo.list_tasks()) == 1
