"""Tells the other services about due reminders and changed items, without making the caller wait."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
from typing import Any, Dict, Optional

import httpx

from automation_service.config import settings
from contracts.gateway.models import GatewayEventType
from contracts.reminders.models import ReminderResponse
from core_security.http_tls import shared_ssl_context

logger = logging.getLogger("automation_service.notifications")

_EVENT_TIMEOUT_S = 2.5
_SPOKEN_TIMEOUT_S = 12.0  # the router asks a language model for the wording


class PlannerNotifier:
    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="planner-notify")

    def _post(self, base_url: Optional[str], path: str, body: Dict[str, Any], timeout: float) -> bool:
        base = (base_url or "").strip().rstrip("/")
        if not base:
            return False
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=base, timeout=timeout, trust_env=False) as client:
                response = client.post(path, json=body)
                response.raise_for_status()
            return True
        except httpx.HTTPError as e:
            logger.warning("Could not reach %s%s: %s", base, path, e)
            return False

    def _event(self, event_type: GatewayEventType, payload: Dict[str, Any], device_id: str = "any") -> bool:
        body = {"event_type": event_type.value, "device_id": device_id, "payload": payload}
        return self._post(settings.GATEWAY_URL, "/api/v1/internal/events", body, _EVENT_TIMEOUT_S)

    def changed(self, kind: str, item_id: str) -> None:
        """Lets open screens reload. `kind` is "reminder", "todo" or "note"."""
        if settings.GATEWAY_URL:
            self._pool.submit(self._event, GatewayEventType.PLANNER_UPDATED, {"kind": kind, "id": item_id})

    def reminder_due(self, reminder: ReminderResponse) -> None:
        if settings.GATEWAY_URL or settings.ROUTER_SERVICE_URL:
            self._pool.submit(self._announce, reminder)

    def _announce(self, reminder: ReminderResponse) -> None:
        device = reminder.target_device.value
        # The alert itself comes first and never depends on a language model.
        self._event(GatewayEventType.REMINDER_DUE, {"reminder": reminder.model_dump(mode="json")}, device)
        spoken = self._post(
            settings.ROUTER_SERVICE_URL,
            "/api/v1/router/proactive/reminder-due",
            {
                "reminder_id": reminder.id,
                "title": reminder.title,
                "description": reminder.description,
                "trigger_at": reminder.trigger_at.isoformat(),
                "device_id": device,
            },
            _SPOKEN_TIMEOUT_S,
        )
        if not spoken:
            self._event(
                GatewayEventType.PROACTIVE_CHECKIN,
                {
                    "event_id": f"rem_{reminder.id[:8]}",
                    "message": f"Hey, it's time right now: {reminder.title}",
                    "mood": "caring",
                    "reason": "reminder_due",
                    "speak_aloud": True,
                    "priority": "high",
                },
                device,
            )


planner_notifier = PlannerNotifier()
