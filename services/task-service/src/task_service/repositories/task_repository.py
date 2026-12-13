from datetime import datetime, timezone
import json
import logging
import os
from typing import Dict, List, Optional
from uuid import uuid4
from contracts.tasks.models import TaskCreateRequest, TaskResponse, TaskStatus, TaskTargetDevice, TaskUpdateRequest
from contracts.approvals.models import ApprovalResponse, ApprovalStatus

logger = logging.getLogger("task_service.repository")


class InMemoryTaskRepository:
    """Thread-safe in-memory task repository suitable for development and initial integration."""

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
        return sorted(tasks, key=lambda t: t.created_at, reverse=True)

    def update_task(self, task_id: str, req: TaskUpdateRequest) -> Optional[TaskResponse]:
        task = self._tasks.get(task_id)
        if not task:
            return None

        update_data = req.model_dump(exclude_unset=True)
        new_task = task.model_copy(update={
            **update_data,
            "updated_at": datetime.now(timezone.utc),
        })
        self._tasks[task_id] = new_task
        return new_task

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
                INSERT INTO tasks (id, title, description, status, priority, target_device, payload, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                """,
                (
                    task_id,
                    req.title,
                    req.description,
                    TaskStatus.PENDING.value,
                    req.priority.value if hasattr(req.priority, "value") else str(req.priority),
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
            target_device=req.target_device,
            payload=req.payload,
            created_at=now,
            updated_at=now,
        )

    def get_task(self, task_id: str) -> Optional[TaskResponse]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, title, description, status, priority, target_device, payload, result_summary, result_data, error_message, created_at, updated_at FROM tasks WHERE id = %s",
                (task_id,),
            ).fetchone()
        return self._row_to_task(row) if row else None

    def list_tasks(self, status: Optional[TaskStatus] = None) -> List[TaskResponse]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT id, title, description, status, priority, target_device, payload, result_summary, result_data, error_message, created_at, updated_at FROM tasks WHERE status = %s ORDER BY created_at DESC",
                    (status.value,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, title, description, status, priority, target_device, payload, result_summary, result_data, error_message, created_at, updated_at FROM tasks ORDER BY created_at DESC"
                ).fetchall()
        return [self._row_to_task(r) for r in rows]

    def update_task(self, task_id: str, req: TaskUpdateRequest) -> Optional[TaskResponse]:
        existing = self.get_task(task_id)
        if not existing:
            return None
        update_data = req.model_dump(exclude_unset=True)
        now = datetime.now(timezone.utc)
        new_status = update_data.get("status", existing.status)
        new_status_val = new_status.value if hasattr(new_status, "value") else str(new_status)
        new_summary = update_data.get("result_summary", existing.result_summary)
        new_data = update_data.get("result_data", existing.result_data)
        new_err = update_data.get("error_message", existing.error_message)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE tasks
                SET status = %s, result_summary = %s, result_data = %s::jsonb, error_message = %s, updated_at = %s
                WHERE id = %s
                """,
                (
                    new_status_val,
                    new_summary,
                    json.dumps(new_data) if new_data is not None else None,
                    new_err,
                    now,
                    task_id,
                ),
            )
        return self.get_task(task_id)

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
            logger.warning(f"PostgreSQL task repository init failed ({e}); falling back to InMemoryTaskRepository.")
    return InMemoryTaskRepository()


# Global repository instance
task_repository = _create_task_repository()
