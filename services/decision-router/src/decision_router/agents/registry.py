"""Registry of all 5 independent MCP-scoped specialist agents."""

from __future__ import annotations

from typing import Dict, List, Optional

from contracts.tasks.models import AgentRole
from decision_router.agents.base_agent import BaseSpecialistAgent
from decision_router.agents.desktop_agent import DesktopAgent
from decision_router.agents.file_agent import FileAgent
from decision_router.agents.memory_agent import MemoryAgent
from decision_router.agents.task_reminder_agent import TaskReminderAgent
from decision_router.agents.web_research_agent import WebResearchAgent
from mcp_core import MCPClientHub


def build_specialists(*, mcp_client: Optional[MCPClientHub] = None) -> Dict[str, BaseSpecialistAgent]:
    return {
        AgentRole.FILE_AGENT.value: FileAgent(mcp_client=mcp_client),
        AgentRole.DESKTOP_AGENT.value: DesktopAgent(mcp_client=mcp_client),
        AgentRole.SCHEDULER_AGENT.value: TaskReminderAgent(mcp_client=mcp_client),
        AgentRole.RESEARCH_AGENT.value: WebResearchAgent(mcp_client=mcp_client),
        AgentRole.MEMORY_AGENT.value: MemoryAgent(mcp_client=mcp_client),
    }


specialist_registry: Dict[str, BaseSpecialistAgent] = build_specialists()


def get_specialist_agent(role: str, *, mcp_client: Optional[MCPClientHub] = None) -> BaseSpecialistAgent:
    key = (role or "").strip().lower()
    if mcp_client is not None:
        fresh = build_specialists(mcp_client=mcp_client)
        if key in fresh:
            return fresh[key]
        return fresh[AgentRole.FILE_AGENT.value]
    return specialist_registry.get(key) or specialist_registry[AgentRole.FILE_AGENT.value]


def list_specialist_roles() -> List[str]:
    return list(specialist_registry.keys())
