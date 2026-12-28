"""SQLite-backed task and approval repository so local work survives a restart."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import sqlite3
import threading
from typing import Dict, List, Optional
from uuid import uuid4

from contracts.approvals.models import ApprovalResponse, ApprovalStatus
from contracts.db import connect_sqlite_wal, resolve_unified_db_path
from contracts.tasks.models import (
    TaskCreateRequest,
    TaskPriority,
    TaskResponse,
    TaskStatus,
    TaskUpdateRequest,
)

_PRIORITY_RANK = {
    TaskPriority.CRITICAL: 4,
    TaskPriority.HIGH: 3,
    TaskPriority.NORMAL: 2,
    TaskPriority.LOW: 1,
}
_FINISHED = (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED)
_FINISHED_SQL = ", ".join(f"'{s.value}'" for s in _FINISHED)

# Confirmation tokens authorize destructive actions, so they are never written to disk.
_SECRET_FIELDS = {"confirm_token", "confirm_token_expires_at", "args_hash"}


class SqliteTaskRepository:
    """Stores each task/approval as a validated JSON document plus the columns used in queries."""

    def __init__(
        self,
        db_path: Optional[str] = None,
        *,
        finished_list_limit: int = 100,
        finished_keep_limit: int = 500,
    ) -> None:
        self.db_path = str(db_path or resolve_unified_db_path())
        self._finished_list_limit = finished_list_limit
        self._finished_keep_limit = finished_keep_limit
        self._lock = threading.RLock()
        self._token_approvals: Dict[str, ApprovalResponse] = {}
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    doc_json TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status_created ON tasks(status, created_at DESC)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS approvals (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    doc_json TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals(status, created_at DESC)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_approvals_task ON approvals(task_id)")

    def _connect(self) -> sqlite3.Connection:
        return connect_sqlite_wal(self.db_path)

    @staticmethod
    def _save_task(conn: sqlite3.Connection, task: TaskResponse) -> None:
        conn.execute(
            "INSERT INTO tasks (id, status, created_at, doc_json) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET status = excluded.status, doc_json = excluded.doc_json",
            (task.id, task.status.value, task.created_at.isoformat(), task.model_dump_json()),
        )

    @staticmethod
    def _save_approval(conn: sqlite3.Connection, approval: ApprovalResponse) -> None:
        conn.execute(
            "INSERT INTO approvals (id, task_id, status, created_at, doc_json) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET status = excluded.status, doc_json = excluded.doc_json",
            (
                approval.id,
                approval.task_id,
                approval.status.value,
                approval.created_at.isoformat(),
                approval.model_dump_json(exclude=_SECRET_FIELDS),
            ),
        )

    # ------------------------------- tasks -------------------------------

    def create_task(self, req: TaskCreateRequest) -> TaskResponse:
        now = datetime.now(timezone.utc)
        task = TaskResponse(
            id=str(uuid4()),
            status=TaskStatus.PENDING,
            created_at=now,
            updated_at=now,
            **req.model_dump(),
        )
        with self._lock, closing(self._connect()) as conn, conn:
            self._save_task(conn, task)
        return task

    def get_task(self, task_id: str) -> Optional[TaskResponse]:
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute("SELECT doc_json FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return TaskResponse.model_validate_json(row[0]) if row else None

    def list_tasks(self, status: Optional[TaskStatus] = None) -> List[TaskResponse]:
        """Returns every active task, but only the most recent finished ones (clients poll this)."""
        with self._lock, closing(self._connect()) as conn:
            if status is not None:
                limit = self._finished_list_limit if status in _FINISHED else -1
                rows = conn.execute(
                    "SELECT doc_json FROM tasks WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status.value, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    f"SELECT doc_json FROM tasks WHERE status NOT IN ({_FINISHED_SQL})"
                ).fetchall()
                rows += conn.execute(
                    f"SELECT doc_json FROM tasks WHERE status IN ({_FINISHED_SQL}) ORDER BY created_at DESC LIMIT ?",
                    (self._finished_list_limit,),
                ).fetchall()
        tasks = [TaskResponse.model_validate_json(r[0]) for r in rows]
        if status == TaskStatus.PENDING:
            # Highest priority first, FIFO within the same priority
            return sorted(tasks, key=lambda t: (-_PRIORITY_RANK[t.priority], t.created_at))
        return sorted(tasks, key=lambda t: (t.created_at, _PRIORITY_RANK[t.priority]), reverse=True)

    def update_task(self, task_id: str, req: TaskUpdateRequest) -> Optional[TaskResponse]:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT doc_json FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                return None
            task = TaskResponse.model_validate_json(row[0])
            changes = req.model_dump(exclude_unset=True)
            for non_null in ("progress_pct", "status", "priority", "result_data"):
                if non_null in changes and changes[non_null] is None:
                    del changes[non_null]
            if "progress_pct" not in changes and "status" in changes:
                if changes["status"] in _FINISHED:
                    changes["progress_pct"] = 100
                elif changes["status"] == TaskStatus.RUNNING and task.progress_pct < 25:
                    changes["progress_pct"] = 25
            updated = task.model_copy(update={**changes, "updated_at": datetime.now(timezone.utc)})
            self._save_task(conn, updated)
        return updated

    def delete_task(self, task_id: str) -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM approvals WHERE task_id = ?", (task_id,))
            return conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,)).rowcount > 0

    # ----------------------------- approvals -----------------------------

    def create_approval(
        self,
        task_id: str,
        action_type: str,
        description: str,
        details: Optional[Dict] = None,
    ) -> ApprovalResponse:
        approval = ApprovalResponse(
            id=str(uuid4()),
            task_id=task_id,
            action_type=action_type,
            description=description,
            details=details or {},
            status=ApprovalStatus.PENDING,
            created_at=datetime.now(timezone.utc),
        )
        with self._lock, closing(self._connect()) as conn, conn:
            self._save_approval(conn, approval)
        return approval

    def get_approval(self, approval_id: str) -> Optional[ApprovalResponse]:
        with self._lock:
            if approval_id in self._token_approvals:
                return self._token_approvals[approval_id]
            with closing(self._connect()) as conn:
                row = conn.execute("SELECT doc_json FROM approvals WHERE id = ?", (approval_id,)).fetchone()
        return ApprovalResponse.model_validate_json(row[0]) if row else None

    def list_approvals(self, status: Optional[ApprovalStatus] = None) -> List[ApprovalResponse]:
        where, params = ("WHERE status = ?", (status.value,)) if status else ("", ())
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                f"SELECT doc_json FROM approvals {where} ORDER BY created_at DESC LIMIT 200", params
            ).fetchall()
        return [ApprovalResponse.model_validate_json(r[0]) for r in rows]

    def resolve_approval(
        self,
        approval_id: str,
        approved: bool,
        reason: Optional[str] = None,
    ) -> Optional[ApprovalResponse]:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT doc_json FROM approvals WHERE id = ?", (approval_id,)).fetchone()
            if not row:
                return None
            resolved = ApprovalResponse.model_validate_json(row[0]).model_copy(
                update={
                    "status": ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED,
                    "resolved_at": datetime.now(timezone.utc),
                    "rejection_reason": reason if not approved else None,
                }
            )
            self._save_approval(conn, resolved)
        return resolved

    def attach_confirm_token(self, approval: ApprovalResponse) -> None:
        """Keeps the token-bearing approval in memory for the waiting agent; disk gets it without the token."""
        with self._lock, closing(self._connect()) as conn, conn:
            self._save_approval(conn, approval)
            self._token_approvals[approval.id] = approval

    # ------------------------------ restart ------------------------------

    def recover_after_restart(self, *, max_pending_age: timedelta = timedelta(minutes=10)) -> int:
        """
        Closes work that the previous run left behind, and returns how many tasks were closed.

        Running/approval-waiting tasks lost the agent thread that owned them. Old pending tasks are
        cancelled instead of executed, so a stale command never runs unexpectedly hours later.
        """
        now = datetime.now(timezone.utc)
        closed = 0
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(f"SELECT doc_json FROM tasks WHERE status NOT IN ({_FINISHED_SQL})").fetchall()
            for (doc,) in rows:
                task = TaskResponse.model_validate_json(doc)
                if task.status == TaskStatus.PENDING:
                    if now - task.created_at <= max_pending_age:
                        continue
                    status, note = TaskStatus.CANCELLED, "Cancelled: it was still waiting when the assistant restarted."
                else:
                    status, note = TaskStatus.FAILED, "Interrupted: the assistant restarted before this finished."
                self._save_task(
                    conn,
                    task.model_copy(
                        update={"status": status, "error_message": note, "progress_pct": 100, "updated_at": now}
                    ),
                )
                closed += 1
            for (doc,) in conn.execute(
                "SELECT doc_json FROM approvals WHERE status = ?", (ApprovalStatus.PENDING.value,)
            ).fetchall():
                approval = ApprovalResponse.model_validate_json(doc)
                self._save_approval(
                    conn, approval.model_copy(update={"status": ApprovalStatus.EXPIRED, "resolved_at": now})
                )
            conn.execute(
                f"DELETE FROM tasks WHERE status IN ({_FINISHED_SQL}) AND id NOT IN ("
                f"SELECT id FROM tasks WHERE status IN ({_FINISHED_SQL}) ORDER BY created_at DESC LIMIT ?)",
                (self._finished_keep_limit,),
            )
            conn.execute("DELETE FROM approvals WHERE task_id NOT IN (SELECT id FROM tasks)")
        return closed
