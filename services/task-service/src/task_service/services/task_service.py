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


class TaskService:
    def create_task(self, req: TaskCreateRequest) -> TaskResponse:
        task = task_repository.create_task(req)
        task_notifier.notify("task_available", task_id=task.id)
        _emit_gateway_event(GatewayEventType.QUEUE_UPDATED, {"task": task.model_dump(mode="json")})
        return task

    def get_task(self, task_id: str) -> Optional[TaskResponse]:
        return task_repository.get_task(task_id)

    def list_tasks(self, status: Optional[TaskStatus] = None) -> TaskListResponse:
        items = task_repository.list_tasks(status=status)
        return TaskListResponse(items=items, total=len(items))

    def update_task(self, task_id: str, req: TaskUpdateRequest) -> Optional[TaskResponse]:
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
        return self.update_task(
            task_id,
            TaskUpdateRequest(status=TaskStatus.CANCELLED, error_message="Cancelled by user."),
        )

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
        approval = task_repository.create_approval(task_id, action_type, description, details)
        # Update task state to AWAITING_APPROVAL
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
