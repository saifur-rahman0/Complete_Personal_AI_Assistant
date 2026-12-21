"""DesktopAgent: independent MCP-scoped specialist targeting `/mcp/desktop`."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from contracts.tasks.models import AgentRole
from decision_router.agents.base_agent import BaseSpecialistAgent
from decision_router.classifiers.system_one import system_one_classifier
from mcp_core import ToolDefinition


class DesktopAgent(BaseSpecialistAgent):
    role = AgentRole.DESKTOP_AGENT.value
    label = "Desktop & Telemetry Agent"
    allowed_namespaces = {"desktop"}
    system_prompt = (
        "You are DesktopAgent. You manage allowlisted Windows apps (chrome, notepad, calculator, vscode, "
        "terminal, explorer, edge), read system telemetry (CPU/RAM/battery), and list visible windows "
        "strictly through the `/mcp/desktop` namespace. Never fabricate status or claim an app launched "
        "unless the MCP tool returned ok=True."
    )

    def _fallback_plan(
        self,
        goal: str,
        tools: List[ToolDefinition],
        *,
        correlation_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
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
