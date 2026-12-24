from typing import List, Optional
from fastapi import APIRouter, HTTPException, Query, status
from contracts.reminders.models import (
    ReminderCreateRequest,
    ReminderListResponse,
    ReminderResponse,
    ReminderSnoozeRequest,
    ReminderStatus,
    ReminderUpdateRequest,
)
from automation_service.domain.note_links import check_note
from automation_service.domain.scheduler import reminder_scheduler
from automation_service.repository.in_memory import reminder_repo

router = APIRouter(prefix="/api/v1/reminders", tags=["reminders"])


def _check_note(note_id: Optional[str]) -> None:
    try:
        check_note(note_id)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.post(
    "",
    response_model=ReminderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Schedule a new reminder",
)
def create_reminder(req: ReminderCreateRequest) -> ReminderResponse:
    _check_note(req.note_id)
    return reminder_scheduler.create_reminder(req)


@router.get(
    "",
    response_model=ReminderListResponse,
    summary="List all reminders",
)
def list_reminders(
    status: Optional[ReminderStatus] = Query(default=None, description="Filter by status"),
    note_id: Optional[str] = Query(default=None, max_length=64, description="Only those that belong to this note"),
) -> ReminderListResponse:
    items = [r for r in reminder_repo.list(status=status) if not note_id or r.note_id == note_id]
    return ReminderListResponse(items=items, total=len(items))


@router.get(
    "/due",
    response_model=List[ReminderResponse],
    summary="Get and update currently due reminders",
)
def get_due_reminders() -> List[ReminderResponse]:
    return reminder_scheduler.check_due_reminders()


@router.get(
    "/{reminder_id}",
    response_model=ReminderResponse,
    summary="Get reminder details",
)
def get_reminder(reminder_id: str) -> ReminderResponse:
    item = reminder_repo.get(reminder_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Reminder '{reminder_id}' not found")
    return item


@router.patch("/{reminder_id}", response_model=ReminderResponse, summary="Change the fields that are sent")
def update_reminder(reminder_id: str, req: ReminderUpdateRequest) -> ReminderResponse:
    _check_note(req.note_id)
    item = reminder_scheduler.update_reminder(reminder_id, req)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Reminder '{reminder_id}' not found")
    return item


@router.post("/{reminder_id}/snooze", response_model=ReminderResponse, summary="Ring again later")
def snooze_reminder(reminder_id: str, req: ReminderSnoozeRequest) -> ReminderResponse:
    try:
        item = reminder_scheduler.snooze_reminder(reminder_id, req)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Reminder '{reminder_id}' not found")
    return item


@router.post("/{reminder_id}/restore", response_model=ReminderResponse, summary="Bring back a deleted reminder")
def restore_reminder(reminder_id: str) -> ReminderResponse:
    item = reminder_scheduler.restore_reminder(reminder_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Reminder '{reminder_id}' not found")
    return item


@router.post(
    "/{reminder_id}/dismiss",
    response_model=ReminderResponse,
    summary="Acknowledge / dismiss a due reminder",
)
def dismiss_reminder(reminder_id: str) -> ReminderResponse:
    item = reminder_scheduler.dismiss_reminder(reminder_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Reminder '{reminder_id}' not found")
    return item


@router.delete(
    "/{reminder_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Cancel a scheduled reminder",
)
def cancel_reminder(reminder_id: str) -> None:
    success = reminder_scheduler.cancel_reminder(reminder_id)
    if not success:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Reminder '{reminder_id}' not found")
