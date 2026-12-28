from datetime import datetime, timezone
import json
import logging
import os
from typing import Dict, List, Optional
from uuid import uuid4
from contracts.tasks.models import (
    AgentRole,
    TaskCreateRequest,
    TaskPriority,
    TaskResponse,
    TaskStatus,
    TaskTargetDevice,
    TaskUpdateRequest,
)
from contracts.approvals.models import ApprovalResponse, ApprovalStatus
from task_service.repositories.sqlite_task_repository import SqliteTaskRepository

logger = logging.getLogger("task_service.repository")

_PRIORITY_RANK: Dict[str, int] = {
    TaskPriority.CRITICAL.value: 4,
    TaskPriority.HIGH.value: 3,
    TaskPriority.NORMAL.value: 2,
    TaskPriority.LOW.value: 1,
}


def _priority_weight(val) -> int:
    key = val.value if hasattr(val, "value") else str(val or "normal").lower()
    return _PRIORITY_RANK.get(key, 2)


class InMemoryTaskRepository:
    """Thread-safe in-memory task repository with priority ordering."""

    def __init__(self) -> None:
        self._tasks: Dict[str, TaskResponse] = {}
        self._approvals: Dict[str, ApprovalResponse] = {}

    def create_task(self, req: TaskCreateRequest) -> TaskResponse:
        now = datetime.now(timezone.utc)
        task_id = str(uuid4())
        task = TaskResponse(
            id=task_id,
            title=req.title,
            description=req.description,
            status=TaskStatus.PENDING,
            priority=req.priority,
            agent_role=req.agent_role,
            parent_job_id=req.parent_job_id,
            progress_pct=0,
            target_device=req.target_device,
            payload=req.payload,
            created_at=now,
            updated_at=now,
        )
        self._tasks[task_id] = task
        return task

    def get_task(self, task_id: str) -> Optional[TaskResponse]:
        return self._tasks.get(task_id)

    def list_tasks(self, status: Optional[TaskStatus] = None) -> List[TaskResponse]:
        tasks = list(self._tasks.values())
        if status:
            tasks = [t for t in tasks if t.status == status]
        if status == TaskStatus.PENDING:
            # Highest priority first, FIFO within same priority tier
            return sorted(tasks, key=lambda t: (-_priority_weight(t.priority), t.created_at.timestamp()))
        return sorted(tasks, key=lambda t: (t.created_at.timestamp(), _priority_weight(t.priority)), reverse=True)

    def update_task(self, task_id: str, req: TaskUpdateRequest) -> Optional[TaskResponse]:
        task = self._tasks.get(task_id)
        if not task:
            return None

        update_data = req.model_dump(exclude_unset=True)
        for non_null in ("progress_pct", "status", "priority", "result_data"):
            if non_null in update_data and update_data[non_null] is None:
                del update_data[non_null]
        if "progress_pct" not in update_data and "status" in update_data:
            st = update_data["status"]
            if st in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED):
                update_data["progress_pct"] = 100
            elif st == TaskStatus.RUNNING and task.progress_pct < 25:
                update_data["progress_pct"] = 25
        new_task = task.model_copy(update={
            **update_data,
            "updated_at": datetime.now(timezone.utc),
        })
        self._tasks[task_id] = new_task
        return new_task

    def delete_task(self, task_id: str) -> bool:
        return self._tasks.pop(task_id, None) is not None

    def create_approval(
        self,
        task_id: str,
        action_type: str,
        description: str,
        details: Optional[Dict] = None,
    ) -> ApprovalResponse:
        now = datetime.now(timezone.utc)
        approval_id = str(uuid4())
        approval = ApprovalResponse(
            id=approval_id,
            task_id=task_id,
            action_type=action_type,
            description=description,
            details=details or {},
            status=ApprovalStatus.PENDING,
            created_at=now,
        )
        self._approvals[approval_id] = approval
        return approval

    def get_approval(self, approval_id: str) -> Optional[ApprovalResponse]:
        return self._approvals.get(approval_id)

    def list_approvals(self, status: Optional[ApprovalStatus] = None) -> List[ApprovalResponse]:
        approvals = list(self._approvals.values())
        if status:
            approvals = [a for a in approvals if a.status == status]
        return sorted(approvals, key=lambda a: a.created_at, reverse=True)

    def resolve_approval(
        self,
        approval_id: str,
        approved: bool,
        reason: Optional[str] = None,
    ) -> Optional[ApprovalResponse]:
        approval = self._approvals.get(approval_id)
        if not approval:
            return None

        new_status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
        resolved = approval.model_copy(update={
            "status": new_status,
            "resolved_at": datetime.now(timezone.utc),
            "rejection_reason": reason if not approved else None,
        })
        self._approvals[approval_id] = resolved
        return resolved

    def attach_confirm_token(self, approval: ApprovalResponse) -> None:
        self._approvals[approval.id] = approval


class PostgresTaskRepository:
    """PostgreSQL-backed task and approval repository."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self._init_tables()

    def _connect(self):
        import psycopg
        return psycopg.connect(self.database_url, autocommit=True)

    def _init_tables(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    priority TEXT NOT NULL DEFAULT 'normal',
                    agent_role TEXT NOT NULL DEFAULT 'file_agent',
                    parent_job_id TEXT,
                    progress_pct INTEGER NOT NULL DEFAULT 0,
                    target_device TEXT NOT NULL DEFAULT 'windows',
                    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
                    result_summary TEXT,
                    result_data JSONB,
                    error_message TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            conn.execute("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS agent_role TEXT NOT NULL DEFAULT 'file_agent'")
            conn.execute("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS parent_job_id TEXT")
            conn.execute("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS progress_pct INTEGER NOT NULL DEFAULT 0")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS approvals (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                    action_type TEXT NOT NULL,
                    description TEXT NOT NULL,
                    details JSONB NOT NULL DEFAULT '{}'::jsonb,
                    status TEXT NOT NULL DEFAULT 'pending',
                    approved_by TEXT,
                    rejection_reason TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    resolved_at TIMESTAMPTZ
                )
                """
            )

    @staticmethod
    def _row_to_task(row) -> TaskResponse:
        raw_role = row[12] if len(row) > 12 and row[12] else "file_agent"
        try:
            agent_role = AgentRole(raw_role)
        except ValueError:
            agent_role = AgentRole.FILE_AGENT
        return TaskResponse(
            id=row[0],
            title=row[1],
            description=row[2],
            status=TaskStatus(row[3]),
            priority=row[4],
            target_device=TaskTargetDevice(row[5]),
            payload=row[6] or {},
            result_summary=row[7],
            result_data=row[8],
            error_message=row[9],
            created_at=row[10],
            updated_at=row[11],
            agent_role=agent_role,
            parent_job_id=row[13] if len(row) > 13 else None,
            progress_pct=int(row[14]) if len(row) > 14 and row[14] is not None else 0,
        )

    @staticmethod
    def _row_to_approval(row) -> ApprovalResponse:
        return ApprovalResponse(
            id=row[0],
            task_id=row[1],
            action_type=row[2],
            description=row[3],
            details=row[4] or {},
            status=ApprovalStatus(row[5]),
            approved_by=row[6],
            rejection_reason=row[7],
            created_at=row[8],
            resolved_at=row[9],
        )

    def create_task(self, req: TaskCreateRequest) -> TaskResponse:
        now = datetime.now(timezone.utc)
        task_id = str(uuid4())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tasks (id, title, description, status, priority, agent_role, parent_job_id, progress_pct, target_device, payload, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                """,
                (
                    task_id,
                    req.title,
                    req.description,
                    TaskStatus.PENDING.value,
                    req.priority.value if hasattr(req.priority, "value") else str(req.priority),
                    req.agent_role.value if hasattr(req.agent_role, "value") else str(req.agent_role),
                    req.parent_job_id,
                    0,
                    req.target_device.value if hasattr(req.target_device, "value") else str(req.target_device),
                    json.dumps(req.payload or {}),
                    now,
                    now,
                ),
            )
        return TaskResponse(
            id=task_id,
            title=req.title,
            description=req.description,
            status=TaskStatus.PENDING,
            priority=req.priority,
            agent_role=req.agent_role,
            parent_job_id=req.parent_job_id,
            progress_pct=0,
            target_device=req.target_device,
            payload=req.payload,
            created_at=now,
            updated_at=now,
        )

    def get_task(self, task_id: str) -> Optional[TaskResponse]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, title, description, status, priority, target_device, payload, result_summary, result_data, error_message, created_at, updated_at, agent_role, parent_job_id, progress_pct FROM tasks WHERE id = %s",
                (task_id,),
            ).fetchone()
        return self._row_to_task(row) if row else None

    def list_tasks(self, status: Optional[TaskStatus] = None) -> List[TaskResponse]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT id, title, description, status, priority, target_device, payload, result_summary, result_data, error_message, created_at, updated_at, agent_role, parent_job_id, progress_pct FROM tasks WHERE status = %s ORDER BY created_at ASC",
                    (status.value,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, title, description, status, priority, target_device, payload, result_summary, result_data, error_message, created_at, updated_at, agent_role, parent_job_id, progress_pct FROM tasks ORDER BY created_at DESC"
                ).fetchall()
        tasks = [self._row_to_task(r) for r in rows]
        if status == TaskStatus.PENDING:
            return sorted(tasks, key=lambda t: (-_priority_weight(t.priority), t.created_at.timestamp()))
        return tasks

    def update_task(self, task_id: str, req: TaskUpdateRequest) -> Optional[TaskResponse]:
        existing = self.get_task(task_id)
        if not existing:
            return None
        update_data = req.model_dump(exclude_unset=True)
        now = datetime.now(timezone.utc)
        new_status = update_data.get("status", existing.status)
        new_status_val = new_status.value if hasattr(new_status, "value") else str(new_status)
        new_priority = update_data.get("priority", existing.priority)
        new_priority_val = new_priority.value if hasattr(new_priority, "value") else str(new_priority)
        new_progress = update_data.get("progress_pct", existing.progress_pct)
        if "progress_pct" not in update_data and "status" in update_data:
            if new_status_val in (TaskStatus.COMPLETED.value, TaskStatus.FAILED.value, TaskStatus.CANCELLED.value):
                new_progress = 100
            elif new_status_val == TaskStatus.RUNNING.value and new_progress < 25:
                new_progress = 25
        new_summary = update_data.get("result_summary", existing.result_summary)
        new_data = update_data.get("result_data", existing.result_data)
        new_err = update_data.get("error_message", existing.error_message)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE tasks
                SET status = %s, priority = %s, progress_pct = %s, result_summary = %s, result_data = %s::jsonb, error_message = %s, updated_at = %s
                WHERE id = %s
                """,
                (
                    new_status_val,
                    new_priority_val,
                    int(new_progress),
                    new_summary,
                    json.dumps(new_data) if new_data is not None else None,
                    new_err,
                    now,
                    task_id,
                ),
            )
        return self.get_task(task_id)

    def delete_task(self, task_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM tasks WHERE id = %s", (task_id,))
            return cur.rowcount > 0

    def create_approval(
        self,
        task_id: str,
        action_type: str,
        description: str,
        details: Optional[Dict] = None,
    ) -> ApprovalResponse:
        now = datetime.now(timezone.utc)
        approval_id = str(uuid4())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO approvals (id, task_id, action_type, description, details, status, created_at)
                VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s)
                """,
                (
                    approval_id,
                    task_id,
                    action_type,
                    description,
                    json.dumps(details or {}),
                    ApprovalStatus.PENDING.value,
                    now,
                ),
            )
        return ApprovalResponse(
            id=approval_id,
            task_id=task_id,
            action_type=action_type,
            description=description,
            details=details or {},
            status=ApprovalStatus.PENDING,
            created_at=now,
        )

    def get_approval(self, approval_id: str) -> Optional[ApprovalResponse]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, task_id, action_type, description, details, status, approved_by, rejection_reason, created_at, resolved_at FROM approvals WHERE id = %s",
                (approval_id,),
            ).fetchone()
        return self._row_to_approval(row) if row else None

    def list_approvals(self, status: Optional[ApprovalStatus] = None) -> List[ApprovalResponse]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT id, task_id, action_type, description, details, status, approved_by, rejection_reason, created_at, resolved_at FROM approvals WHERE status = %s ORDER BY created_at DESC",
                    (status.value,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, task_id, action_type, description, details, status, approved_by, rejection_reason, created_at, resolved_at FROM approvals ORDER BY created_at DESC"
                ).fetchall()
        return [self._row_to_approval(r) for r in rows]

    def resolve_approval(
        self,
        approval_id: str,
        approved: bool,
        reason: Optional[str] = None,
    ) -> Optional[ApprovalResponse]:
        existing = self.get_approval(approval_id)
        if not existing:
            return None
        new_status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            conn.execute(
                "UPDATE approvals SET status = %s, resolved_at = %s, rejection_reason = %s WHERE id = %s",
                (new_status.value, now, reason if not approved else None, approval_id),
            )
        return self.get_approval(approval_id)


def _create_task_repository():
    db_url = os.environ.get("DATABASE_URL")
    if db_url:
        try:
            return PostgresTaskRepository(db_url)
        except Exception as e:
            logger.warning(f"PostgreSQL task repository init failed ({e}); falling back to SQLite.")
    try:
        return SqliteTaskRepository()
    except Exception as e:
        logger.error(f"SQLite task repository init failed ({e}); tasks will be lost on restart.")
        return InMemoryTaskRepository()


# Global repository instance
task_repository = _create_task_repository()
