import logging
import threading
import uuid
from datetime import datetime, timezone
from typing import List, Optional
import httpx
from core_security.http_tls import shared_ssl_context
from contracts.gateway.models import GatewayEventType
from contracts.reminders.models import (
    ReminderCreateRequest,
    ReminderResponse,
    ReminderStatus,
)
from automation_service.config import settings
from automation_service.repository.in_memory import InMemoryReminderRepository, reminder_repo

logger = logging.getLogger("automation_service.scheduler")


class ReminderScheduler:
    def __init__(self, repo: InMemoryReminderRepository = reminder_repo) -> None:
        self.repo = repo
        self._due_lock = threading.Lock()

    def create_reminder(self, req: ReminderCreateRequest) -> ReminderResponse:
        now = datetime.now(timezone.utc)
        reminder_id = str(uuid.uuid4())

        # If trigger_at doesn't have timezone info, assume UTC
        trigger = req.trigger_at
        if trigger.tzinfo is None:
            trigger = trigger.replace(tzinfo=timezone.utc)

        reminder = ReminderResponse(
            id=reminder_id,
            title=req.title,
            description=req.description,
            trigger_at=trigger,
            cron_expression=req.cron_expression,
            status=ReminderStatus.PENDING,
            target_device=req.target_device,
            metadata=req.metadata,
            created_at=now,
            updated_at=now,
        )

        logger.info(f"Created reminder '{reminder.title}' (ID: {reminder.id}) triggering at {reminder.trigger_at}")
        return self.repo.save(reminder)

    def check_due_reminders(self, now: Optional[datetime] = None) -> List[ReminderResponse]:
        """Scans for due reminders and marks them as DUE (locked: the monitor loop and API both call this)."""
        with self._due_lock:
            return self._mark_due(now)

    def _mark_due(self, now: Optional[datetime]) -> List[ReminderResponse]:
        current_time = now or datetime.now(timezone.utc)
        due_items = self.repo.get_due(current_time)

        newly_due = []
        for r in due_items:
            if r.status == ReminderStatus.PENDING:
                r.status = ReminderStatus.DUE
                r.updated_at = current_time
                self.repo.save(r)
                newly_due.append(r)
                logger.info(f"Reminder DUE: '{r.title}' (ID: {r.id}) for target device '{r.target_device}'")
                router_url = (settings.ROUTER_SERVICE_URL or "").strip().rstrip("/")
                gw = (settings.GATEWAY_URL or "").strip().rstrip("/")
                if router_url or gw:
                    def _push_due(rem: ReminderResponse = r, r_base: str = router_url, gw_base: str = gw) -> None:
                        dev_id = rem.target_device.value if hasattr(rem.target_device, "value") else str(rem.target_device)
                        if r_base:
                            try:
                                with httpx.Client(verify=shared_ssl_context(), base_url=r_base, timeout=5.0) as client:
                                    res = client.post(
                                        "/api/v1/router/proactive/reminder-due",
                                        json={
                                            "reminder_id": rem.id,
                                            "title": rem.title,
                                            "description": rem.description,
                                            "trigger_at": rem.trigger_at.isoformat(),
                                            "device_id": dev_id,
                                        },
                                    )
                                    if res.status_code == 200:
                                        return
                            except Exception:
                                pass
                        if gw_base:
                            try:
                                with httpx.Client(verify=shared_ssl_context(), base_url=gw_base, timeout=2.5) as client:
                                    client.post(
                                        "/api/v1/internal/events",
                                        json={
                                            "event_type": GatewayEventType.PROACTIVE_CHECKIN.value,
                                            "device_id": dev_id,
                                            "payload": {
                                                "event_id": f"rem_{rem.id[:8]}",
                                                "message": f"Hey, it's time right now: {rem.title}",
                                                "mood": "caring",
                                                "reason": "reminder_due",
                                                "speak_aloud": True,
                                                "priority": "high",
                                            },
                                        },
                                    )
                            except Exception:
                                pass
                    threading.Thread(target=_push_due, daemon=True).start()

        return due_items

    def dismiss_reminder(self, reminder_id: str) -> Optional[ReminderResponse]:
        reminder = self.repo.get(reminder_id)
        if not reminder:
            return None

        reminder.status = ReminderStatus.DISMISSED
        reminder.updated_at = datetime.now(timezone.utc)
        logger.info(f"Reminder dismissed: '{reminder.title}' (ID: {reminder.id})")
        return self.repo.save(reminder)

    def cancel_reminder(self, reminder_id: str) -> bool:
        reminder = self.repo.get(reminder_id)
        if not reminder:
            return False

        reminder.status = ReminderStatus.CANCELLED
        reminder.updated_at = datetime.now(timezone.utc)
        self.repo.save(reminder)
        logger.info(f"Reminder cancelled: '{reminder.title}' (ID: {reminder.id})")
        return True


reminder_scheduler = ReminderScheduler()
