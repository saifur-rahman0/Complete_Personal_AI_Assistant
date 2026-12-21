"""MemoryAgent: independent MCP-scoped specialist targeting `/mcp/memory`."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from contracts.tasks.models import AgentRole
from decision_router.agents.base_agent import BaseSpecialistAgent
from mcp_core import ToolDefinition


class MemoryAgent(BaseSpecialistAgent):
    role = AgentRole.MEMORY_AGENT.value
    label = "Cognitive Memory Agent"
    allowed_namespaces = {"memory"}
    system_prompt = (
        "You are MemoryAgent. You recall, store, and summarize tiered cognitive memories "
        "(Working, Short-Term, Long-Term, Archival) strictly via `/mcp/memory`."
    )

    def _fallback_plan(
        self,
        goal: str,
        tools: List[ToolDefinition],
        *,
        correlation_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        low = goal.lower()
        if any(k in low for k in ("remember", "save", "note that", "মনে রাখ", "সেভ কর")):
            return {
                "thought": "Storing durable user fact via MCP memory namespace",
                "action": "call_tool",
                "namespace": "memory",
                "tool": "remember_fact",
                "arguments": {"content": goal, "category": "fact", "tier": "long_term"},
            }
        return {
            "thought": "Recalling cognitive memories via MCP memory namespace",
            "action": "call_tool",
            "namespace": "memory",
            "tool": "recall_memory",
            "arguments": {"query": goal, "limit_per_tier": 4},
        }
