"""DesktopAgent: independent MCP-scoped specialist targeting `/mcp/desktop` and `/mcp/computer_use`."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from contracts.tasks.models import AgentRole
from decision_router.agents.base_agent import BaseSpecialistAgent
from decision_router.classifiers.instant_grammar import instant_grammar
from decision_router.classifiers.system_one import system_one_classifier
from mcp_core import ToolDefinition


class DesktopAgent(BaseSpecialistAgent):
    role = AgentRole.DESKTOP_AGENT.value
    label = "Desktop & Telemetry Agent"
    allowed_namespaces = {"desktop", "computer_use"}
    system_prompt = (
        "You are DesktopAgent. You open and close installed Windows apps by name, read system telemetry (CPU/RAM/battery), list visible windows via "
        "`/mcp/desktop`, and work on the screen via `/mcp/computer_use`: `run_screen_goal` for a job with several steps (the Screen "
        "Agent then does it in the background, so report it as started and not as done), `run_computer_action` for a single click, "
        "text or key, and `capture_screen` or `inspect_ui_tree` to look. When a tool says that only the user can allow it, tell them "
        "which switch to press and stop. Never fabricate status or bypass safety confirmations."
    )

    def _fallback_plan(
        self,
        goal: str,
        tools: List[ToolDefinition],
        *,
        correlation_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        # 1. Check <2ms instant screen grammar first (stop, scroll, click, tab nav, etc.)
        inst = instant_grammar.parse(goal)
        if inst is not None:
            if inst.kind == "panic_stop":
                return {
                    "thought": "Emergency verbal stop detected — firing computer_use.panic_stop",
                    "action": "call_tool",
                    "namespace": "computer_use",
                    "tool": "panic_stop",
                    "arguments": {"reason": "verbal_stop"},
                }
            if inst.action is not None:
                return {
                    "thought": f"Instant screen grammar matched '{inst.matched_rule}'",
                    "action": "call_tool",
                    "namespace": "computer_use",
                    "tool": "run_computer_action",
                    "arguments": inst.action.model_dump(mode="json", exclude_none=True),
                }

        # 2. Classic quick desktop launch/telemetry
        hit = system_one_classifier._match_quick_desktop(goal)
        if not hit:
            return None
        action, payload, _ = hit
        if action == "app_launch":
            return {
                "thought": f"Deterministic launch of allowlisted app '{payload.get('app_name')}'",
                "action": "call_tool",
                "namespace": "desktop",
                "tool": "app_launch",
                "arguments": {"app_name": payload.get("app_name", "notepad")},
            }
        if action == "system_telemetry":
            return {
                "thought": "Fetching live PC telemetry via MCP desktop namespace",
                "action": "call_tool",
                "namespace": "desktop",
                "tool": "system_telemetry",
                "arguments": {},
            }
        return None
