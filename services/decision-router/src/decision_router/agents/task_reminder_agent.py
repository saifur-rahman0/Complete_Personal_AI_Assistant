"""TaskReminderAgent: independent MCP-scoped specialist targeting `/mcp/tasks`."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from contracts.tasks.models import AgentRole
from decision_router.agents.base_agent import BaseSpecialistAgent
from decision_router.classifiers.system_one import system_one_classifier
from mcp_core import ToolDefinition


class TaskReminderAgent(BaseSpecialistAgent):
    role = AgentRole.SCHEDULER_AGENT.value
    label = "Reminder & Scheduler Agent"
    allowed_namespaces = {"tasks", "notes", "entertainment"}
    system_prompt = (
        "You are TaskReminderAgent. You parse Bangla and English dates/times accurately using the "
        "user's local clock and look after the user's reminders (`*_reminder`) and to-do list (`*_todo`) through "
        "`/mcp/tasks`: add, change, snooze, finish, delete and restore them. You also keep the user's notes through `/mcp/notes`, and manage movies/TV series/anime/watchlist through `/mcp/entertainment`. `create_task` is only for jobs of other "
        "agents, never for the to-do list. You also check live agent task status (`tasks.check_task_status`) and "
        "approvals. Never claim that something was changed unless its tool returned ok=True."
    )

    def _fallback_plan(
        self,
        goal: str,
        tools: List[ToolDefinition],
        *,
        correlation_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        low = goal.lower()
        if any(k in low for k in ("status", "finished", "done", "শেষ", "হয়েছে")):
            return {
                "thought": "Checking live task status via MCP tasks namespace",
                "action": "call_tool",
                "namespace": "tasks",
                "tool": "check_task_status",
                "arguments": {},
            }
        if any(k in low for k in ("list reminder", "my reminders", "upcoming reminder", "রিমাইন্ডার দেখাও")):
            return {
                "thought": "Listing scheduled reminders via MCP tasks namespace",
                "action": "call_tool",
                "namespace": "tasks",
                "tool": "list_reminders",
                "arguments": {},
            }
        rem = system_one_classifier._extract_reminder_payload(goal)
        return {
            "thought": f"Parsed reminder '{rem.get('title')}' for {rem.get('trigger_at')}",
            "action": "call_tool",
            "namespace": "tasks",
            "tool": "create_reminder",
            "arguments": {
                "title": rem.get("title") or goal[:80],
                "trigger_at": rem.get("trigger_at"),
                "description": goal,
                "target_device": "windows",
            },
        }
