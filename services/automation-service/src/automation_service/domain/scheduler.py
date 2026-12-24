import logging
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from contracts.reminders.models import (
    ReminderCreateRequest,
    ReminderResponse,
    ReminderSnoozeRequest,
    ReminderStatus,
    ReminderUpdateRequest,
)
from automation_service.domain.notifications import PlannerNotifier, planner_notifier
from automation_service.domain.repeat import next_occurrence
from automation_service.repository.in_memory import InMemoryReminderRepository, reminder_repo

logger = logging.getLogger("automation_service.scheduler")


def as_utc(value: datetime) -> datetime:
    """Times without a zone are taken as UTC."""
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


class ReminderScheduler:
    def __init__(
        self, repo: InMemoryReminderRepository = reminder_repo, notifier: PlannerNotifier = planner_notifier
    ) -> None:
        self.repo = repo
        self._notifier = notifier
        # The monitor loop and the API both read, change and save the same reminders.
        self._lock = threading.RLock()

    def _save(self, reminder: ReminderResponse) -> ReminderResponse:
        reminder.updated_at = datetime.now(timezone.utc)
        saved = self.repo.save(reminder)
        self._notifier.changed("reminder", reminder.id)
        return saved

    def create_reminder(self, req: ReminderCreateRequest) -> ReminderResponse:
        trigger = as_utc(req.trigger_at)
        reminder = ReminderResponse(
            id=str(uuid.uuid4()),
            title=req.title,
            description=req.description,
            trigger_at=trigger,
            cron_expression=req.cron_expression,
            repeat=req.repeat,
            repeat_anchor=trigger if req.repeat else None,
            target_device=req.target_device,
            note_id=req.note_id,
            metadata=req.metadata,
        )
        logger.info("Created reminder %s for %s", reminder.id, reminder.trigger_at)
        with self._lock:
            return self._save(reminder)

    def update_reminder(self, reminder_id: str, req: ReminderUpdateRequest) -> Optional[ReminderResponse]:
        sent = req.model_fields_set
        with self._lock:
            reminder = self.repo.get(reminder_id)
            if not reminder:
                return None
            if req.title:
                reminder.title = req.title
            if "description" in sent:
                reminder.description = req.description
            if "repeat" in sent:
                reminder.repeat = req.repeat
            if "note_id" in sent:
                reminder.note_id = req.note_id
            if req.trigger_at:
                reminder.trigger_at = as_utc(req.trigger_at)
                reminder.status = ReminderStatus.PENDING
            if req.trigger_at or "repeat" in sent:
                reminder.repeat_anchor = reminder.trigger_at if reminder.repeat else None
            return self._save(reminder)

    def snooze_reminder(self, reminder_id: str, req: ReminderSnoozeRequest) -> Optional[ReminderResponse]:
        now = datetime.now(timezone.utc)
        moment = as_utc(req.until) if req.until else now + timedelta(minutes=req.minutes or 0)
        if moment <= now:
            raise ValueError("The new time has already passed.")
        with self._lock:
            reminder = self.repo.get(reminder_id)
            if not reminder:
                return None
            reminder.trigger_at = moment
            reminder.status = ReminderStatus.PENDING
            return self._save(reminder)

    def check_due_reminders(self, now: Optional[datetime] = None) -> List[ReminderResponse]:
        """Marks reminders whose time has come as DUE, announces them once and returns everything that is due."""
        current_time = now or datetime.now(timezone.utc)
        with self._lock:
            due_items = self.repo.get_due(current_time)
            for reminder in due_items:
                if reminder.status == ReminderStatus.DUE and not self._move_to_newer_occurrence(reminder, current_time):
                    continue
                reminder.status = ReminderStatus.DUE
                self._save(reminder)
                logger.info("Reminder %s is due on device '%s'", reminder.id, reminder.target_device.value)
                self._notifier.reminder_due(reminder)
        return due_items

    @staticmethod
    def _move_to_newer_occurrence(reminder: ReminderResponse, now: datetime) -> bool:
        """A repeating reminder that nobody answered rings again at its next time instead of staying silent."""
        moved = False
        while reminder.repeat:
            following = next_occurrence(reminder.repeat_anchor or reminder.trigger_at, reminder.repeat, reminder.trigger_at)
            if following is None or following > now:
                break
            reminder.trigger_at = following
            moved = True
        return moved

    def dismiss_reminder(self, reminder_id: str) -> Optional[ReminderResponse]:
        """Finishes this occurrence. A repeating reminder then waits for its next time."""
        now = datetime.now(timezone.utc)
        with self._lock:
            reminder = self.repo.get(reminder_id)
            if not reminder:
                return None
            following = None
            if reminder.repeat and reminder.status in (ReminderStatus.DUE, ReminderStatus.PENDING):
                following = next_occurrence(
                    reminder.repeat_anchor or reminder.trigger_at, reminder.repeat, max(now, reminder.trigger_at)
                )
            reminder.status = ReminderStatus.PENDING if following else ReminderStatus.DISMISSED
            reminder.trigger_at = following or reminder.trigger_at
            logger.info("Reminder %s done, next time: %s", reminder.id, following)
            return self._save(reminder)

    def cancel_reminder(self, reminder_id: str) -> bool:
        with self._lock:
            reminder = self.repo.get(reminder_id)
            if not reminder:
                return False
            reminder.status = ReminderStatus.CANCELLED
            self._save(reminder)
            logger.info("Reminder %s cancelled", reminder.id)
            return True

    def restore_reminder(self, reminder_id: str) -> Optional[ReminderResponse]:
        """Brings back a deleted or finished reminder. If its time has passed, it shows as due without ringing."""
        now = datetime.now(timezone.utc)
        with self._lock:
            reminder = self.repo.get(reminder_id)
            if not reminder or reminder.status not in (ReminderStatus.CANCELLED, ReminderStatus.DISMISSED):
                return reminder
            if reminder.repeat and reminder.trigger_at <= now:
                anchor = reminder.repeat_anchor or reminder.trigger_at
                reminder.trigger_at = next_occurrence(anchor, reminder.repeat, now) or reminder.trigger_at
            reminder.status = ReminderStatus.PENDING if reminder.trigger_at > now else ReminderStatus.DUE
            return self._save(reminder)


reminder_scheduler = ReminderScheduler()
