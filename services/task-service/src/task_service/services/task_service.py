from collections import OrderedDict
import threading
from typing import Any, Dict, List, Optional
import httpx
from core_security.http_tls import shared_ssl_context
from contracts.gateway.models import GatewayEventType
from contracts.tasks.models import (
    TaskCreateRequest,
    TaskListResponse,
    TaskResponse,
    TaskStatus,
    TaskUpdateRequest,
)
from contracts.approvals.models import (
    ApprovalResolveRequest,
    ApprovalResponse,
    ApprovalStatus,
)
from core_security.confirm_tokens import confirm_token_manager
from task_service.config import settings
from task_service.notifier import task_notifier
from task_service.repositories.task_repository import task_repository


def _emit_gateway_event(event_type: GatewayEventType, payload: Dict[str, Any]) -> None:
    gateway_url = (settings.GATEWAY_URL or "").strip().rstrip("/")
    if not gateway_url:
        return

    def _send() -> None:
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=gateway_url, timeout=2.0) as client:
                client.post(
                    "/api/v1/internal/events",
                    json={"event_type": event_type.value, "payload": payload},
                )
        except Exception:
            pass

    threading.Thread(target=_send, daemon=True).start()


_FINISHED = (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED)
_CANCELLED_BY_USER = "Cancelled by user."
_REMEMBERED_JOBS = 200


class TaskService:
    def __init__(self) -> None:
        # Makes "is it cancelled?" and the change that follows one step.
        self._state_lock = threading.RLock()
        self._stopped_jobs: "OrderedDict[str, None]" = OrderedDict()

    def create_task(self, req: TaskCreateRequest) -> TaskResponse:
        with self._state_lock:
            task = task_repository.create_task(req)
            if req.parent_job_id and req.parent_job_id in self._stopped_jobs:
                # The agent was just about to create it when the user stopped the job.
                return self.cancel_task(task.id) or task
        task_notifier.notify("task_available", task_id=task.id)
        _emit_gateway_event(GatewayEventType.QUEUE_UPDATED, {"task": task.model_dump(mode="json")})
        return task

    def get_task(self, task_id: str) -> Optional[TaskResponse]:
        return task_repository.get_task(task_id)

    def list_tasks(self, status: Optional[TaskStatus] = None) -> TaskListResponse:
        items = task_repository.list_tasks(status=status)
        return TaskListResponse(items=items, total=len(items))

    def update_task(self, task_id: str, req: TaskUpdateRequest) -> Optional[TaskResponse]:
        with self._state_lock:
            current = task_repository.get_task(task_id)
            if current and current.status == TaskStatus.CANCELLED and req.status not in (
                None, TaskStatus.CANCELLED, TaskStatus.COMPLETED
            ):
                return current  # A cancelled task never starts again. That it was finished anyway is still worth knowing.
            updated = task_repository.update_task(task_id, req)
        if updated:
            task_notifier.notify("task_updated", task_id=updated.id)
            ev_type = (
                GatewayEventType.AGENT_COMPLETED
                if updated.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED)
                else GatewayEventType.TASK_STATUS_CHANGED
            )
            _emit_gateway_event(ev_type, {"task": updated.model_dump(mode="json")})
        return updated

    def cancel_task(self, task_id: str) -> Optional[TaskResponse]:
        with self._state_lock:
            task = task_repository.get_task(task_id)
            if task is None or task.status in _FINISHED:
                return task
            for approval in task_repository.list_approvals(status=ApprovalStatus.PENDING):
                if approval.task_id == task_id:
                    task_repository.resolve_approval(approval.id, False, _CANCELLED_BY_USER)
            return self.update_task(
                task_id,
                TaskUpdateRequest(status=TaskStatus.CANCELLED, error_message=_CANCELLED_BY_USER),
            )

    def cancel_job(self, job_id: str) -> TaskListResponse:
        """Cancels every unfinished task that an agent created for one job, and those it might still create."""
        with self._state_lock:
            self._stopped_jobs[job_id] = None
            while len(self._stopped_jobs) > _REMEMBERED_JOBS:
                self._stopped_jobs.popitem(last=False)
            open_tasks = [
                t for t in task_repository.list_tasks() if t.parent_job_id == job_id and t.status not in _FINISHED
            ]
            cancelled = [task for t in open_tasks if (task := self.cancel_task(t.id))]
        return TaskListResponse(items=cancelled, total=len(cancelled))

    def delete_task(self, task_id: str) -> bool:
        deleted = task_repository.delete_task(task_id)
        if deleted:
            _emit_gateway_event(GatewayEventType.QUEUE_UPDATED, {"deleted_task_id": task_id})
        return deleted

    def create_approval(
        self,
        task_id: str,
        action_type: str,
        description: str,
        details: Optional[dict] = None,
    ) -> ApprovalResponse:
        with self._state_lock:
            task = task_repository.get_task(task_id)
            approval = task_repository.create_approval(task_id, action_type, description, details)
            if task and task.status == TaskStatus.CANCELLED:
                # Nobody has to be asked any more.
                return task_repository.resolve_approval(approval.id, False, _CANCELLED_BY_USER) or approval
            task_repository.update_task(
                task_id,
                TaskUpdateRequest(status=TaskStatus.AWAITING_APPROVAL),
            )
        _emit_gateway_event(
            GatewayEventType.APPROVAL_REQUESTED,
            {"approval": approval.model_dump(mode="json")},
        )
        return approval

    def get_approval(self, approval_id: str) -> Optional[ApprovalResponse]:
        return task_repository.get_approval(approval_id)

    def list_approvals(self, status: Optional[ApprovalStatus] = None) -> List[ApprovalResponse]:
        return task_repository.list_approvals(status=status)

    def resolve_approval(self, approval_id: str, req: ApprovalResolveRequest) -> Optional[ApprovalResponse]:
        with self._state_lock:
            known = task_repository.get_approval(approval_id)
            task = task_repository.get_task(known.task_id) if known else None
            if known and task and task.status == TaskStatus.CANCELLED:
                return known  # Pressing Allow must not wake up what was stopped.
            approval = task_repository.resolve_approval(approval_id, req.approved, req.reason)
        if approval:
            # Mint single-use HMAC confirmation token bound to action_type + canonical details
            if req.approved:
                tok, args_hash, expires_at = confirm_token_manager.mint(
                    approval_id=approval.id,
                    action_type=approval.action_type,
                    details=approval.details,
                )
                approval = approval.model_copy(
                    update={
                        "resolved_by": req.resolved_by or "ui_user",
                        "confirm_token": tok,
                        "confirm_token_expires_at": expires_at,
                        "args_hash": args_hash,
                    }
                )
                # Hand the single-use token to the agent polling this approval
                if hasattr(task_repository, "attach_confirm_token"):
                    task_repository.attach_confirm_token(approval)
            # If approved, move task back to RUNNING or PENDING
            new_status = TaskStatus.RUNNING if req.approved else TaskStatus.FAILED
            task_repository.update_task(
                approval.task_id,
                TaskUpdateRequest(
                    status=new_status,
                    error_message=f"Action rejected by user: {req.reason}" if not req.approved else None,
                ),
            )
            if req.approved:
                task_notifier.notify("task_available", task_id=approval.task_id)
        return approval


task_service = TaskService()
