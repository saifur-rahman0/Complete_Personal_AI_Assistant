"""Background jobs started from voice, kept for the whole process so a voice reconnect does not lose them."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import threading
from typing import Any, Dict, List, Optional

_MAX_WORKFLOWS = 30
_CONTEXT_SUMMARY_CHARS = 900


@dataclass
class LiveWorkflow:
    id: str
    agent: str
    goal: str
    status: str = "running"  # running | completed | needs_follow_up | failed | cancelled
    summary: Optional[str] = None
    delivered: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "agent": self.agent,
            "goal": self.goal,
            "status": self.status,
            "summary": self.summary,
        }


class LiveWorkflowRegistry:
    """Thread-safe, bounded record of voice-started jobs and whether the user has heard the outcome."""

    def __init__(self, max_items: int = _MAX_WORKFLOWS) -> None:
        self._max_items = max_items
        self._items: "OrderedDict[str, LiveWorkflow]" = OrderedDict()
        self._lock = threading.Lock()

    def start(self, workflow_id: str, agent: str, goal: str) -> None:
        with self._lock:
            self._items[workflow_id] = LiveWorkflow(id=workflow_id, agent=agent, goal=goal[:300])
            while len(self._items) > self._max_items:
                self._items.popitem(last=False)

    def finish(self, workflow_id: str, status: str, summary: str) -> None:
        with self._lock:
            item = self._items.get(workflow_id)
            if item is not None:
                item.status = status
                item.summary = summary[:2000]

    def mark_delivered(self, workflow_id: str) -> None:
        with self._lock:
            item = self._items.get(workflow_id)
            if item is not None:
                item.delivered = True

    def recent(self, limit: int = 5) -> List[Dict[str, Any]]:
        with self._lock:
            return [item.as_dict() for item in list(self._items.values())[-limit:]]

    def has_running(self) -> bool:
        with self._lock:
            return any(item.status == "running" for item in self._items.values())

    def context_block(self) -> str:
        """Describes running jobs and results the user has not heard yet, for the start of a new voice session."""
        with self._lock:
            items = [i for i in self._items.values() if i.status == "running" or not i.delivered][-4:]
            if not items:
                return ""
            lines = ["Background work from just before this voice connection (tell the user if they ask):"]
            for item in items:
                outcome = f" Result: {(item.summary or '')[:_CONTEXT_SUMMARY_CHARS]}" if item.summary else ""
                lines.append(f"- {item.agent} [{item.status}] goal: {item.goal}.{outcome}")
            return "\n".join(lines)


live_workflow_registry = LiveWorkflowRegistry()
