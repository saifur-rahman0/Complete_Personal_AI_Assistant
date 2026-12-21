"""MemoryAgent: independent MCP-scoped specialist targeting `/mcp/memory`."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from contracts.tasks.models import AgentRole
from decision_router.agents.base_agent import BaseSpecialistAgent
from mcp_core import ToolDefinition

_IMPERATIVE_TASK_RE = re.compile(
    r"\b(?:read\s+(?:the|my|this|those|all)|open\s+(?:the|my)|search\s+(?:for|the|my)|"
    r"find\s+(?:the|my|all)|extract\s+|summarize\s+(?:the|my)|copy\s+|move\s+|create\s+(?:a\s+)?(?:folder|task|reminder)|"
    r"schedule\s+(?:a\s+)?reminder|crawl\s+|fetch\s+|and\s+save\s+(?:them|it|those|that|the)|save\s+them\s+into)\b",
    re.IGNORECASE,
)

_EXPLICIT_SAVE_PREFIX_RE = re.compile(
    r"^\s*(?:please\s+)?(?:remember(?:\s+that)?|note\s+that|save\s+(?:this\s+)?(?:fact|note|preference)(?:\s*:|\s+that)|"
    r"মনে\s*রাখ(?:ো|বে)|সেভ\s*করে\s*রাখো)\s+",
    re.IGNORECASE,
)


def is_imperative_instruction(text: str) -> bool:
    """Returns True when text is a multi-step/tool command rather than a durable user fact."""
    cleaned = " ".join((text or "").split()).strip()
    if not cleaned:
        return True
    if _IMPERATIVE_TASK_RE.search(cleaned):
        return True
    return False


class MemoryAgent(BaseSpecialistAgent):
    role = AgentRole.MEMORY_AGENT.value
    label = "Cognitive Memory Agent"
    allowed_namespaces = {"memory"}
    system_prompt = (
        "You are MemoryAgent. You recall, store, and summarize tiered cognitive memories "
        "(Working, Short-Term, Long-Term, Archival) strictly via `/mcp/memory`. "
        "NEVER store raw imperative instructions (like 'Read the CV and save it to memory') as facts—only "
        "store concrete extracted facts, preferences, or context supplied in the goal/context."
    )

    def _fallback_plan(
        self,
        goal: str,
        tools: List[ToolDefinition],
        *,
        correlation_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        cleaned = " ".join((goal or "").split()).strip()
        low = cleaned.lower()

        # Refuse to pollute long_term memory with raw multi-step/tool instructions!
        if is_imperative_instruction(cleaned):
            return {
                "thought": "Refused to store imperative instruction as memory; requires extracted content first",
                "action": "final",
                "answer": (
                    "I didn't save that raw instruction into memory because it asks to read/extract/search first. "
                    "Please let the specialist agent gather the actual information, then pass the extracted facts to me."
                ),
            }

        if _EXPLICIT_SAVE_PREFIX_RE.search(cleaned) or any(
            k in low for k in ("remember that", "note that", "my preference is", "i prefer ", "i always ", "মনে রাখ", "সেভ কর")
        ):
            fact_text = _EXPLICIT_SAVE_PREFIX_RE.sub("", cleaned).strip(" .:")
            if len(fact_text) < 8:
                return {
                    "thought": "Candidate fact is too short to persist reliably",
                    "action": "final",
                    "answer": "Please tell me the exact fact or preference you'd like me to remember.",
                }
            return {
                "thought": "Storing explicit durable user fact via MCP memory namespace",
                "action": "call_tool",
                "namespace": "memory",
                "tool": "remember_fact",
                "arguments": {"content": fact_text, "category": "fact", "tier": "long_term"},
            }

        if any(k in low for k in ("consolidate", "organize memor", "clean up memor", "tidy memor", "গুছিয়ে", "অর্গানাইজ")):
            return {
                "thought": "Organizing and consolidating memory tiers via MCP memory namespace",
                "action": "call_tool",
                "namespace": "memory",
                "tool": "consolidate_memory",
                "arguments": {},
            }

        return {
            "thought": "Recalling cognitive memories via MCP memory namespace",
            "action": "call_tool",
            "namespace": "memory",
            "tool": "recall_memory",
            "arguments": {"query": cleaned, "limit_per_tier": 4},
        }

    def organize_memories(self, *, correlation_id: Optional[str] = None) -> Dict[str, Any]:
        """Periodic self-organization routine run by MemoryAgent via `/mcp/memory`."""
        from uuid import uuid4
        from decision_router.agents.orchestrator import agent_orchestrator

        corr = correlation_id or f"memorg_{uuid4().hex[:8]}"
        agent_orchestrator.mark_worker_started(
            self.role, task_id=corr, task_title="Organizing memory tiers"
        )
        agent_orchestrator.log_trace(
            self.role,
            "thought",
            "Periodic memory organization",
            "Promoting worthy Short-Term memories, expiring stale Working entries, and deduplicating Long-Term facts.",
            correlation_id=corr,
        )
        res = self.call_mcp_tool("memory", "consolidate_memory", {}, correlation_id=corr)
        if res.ok and isinstance(res.data, dict):
            promoted = int(res.data.get("promoted_to_long_term") or 0)
            archived = int(res.data.get("archived_count") or 0)
            deduped = int(res.data.get("deduplicated_count") or 0)
            expired = int(res.data.get("expired_working_count") or 0)
            summary = (
                f"Organized memory: +{promoted} promoted to LTM, {archived} archived, "
                f"{deduped} merged, {expired} stale working expired."
            )
        else:
            summary = f"Memory organization skipped: {res.error or 'mcp-hub unavailable'}"
        agent_orchestrator.log_trace(self.role, "reply", "Organization complete", summary, correlation_id=corr)
        agent_orchestrator.mark_worker_finished(self.role, summary=summary, failed=(not res.ok))
        return {"ok": res.ok, "summary": summary, "data": res.data, "correlation_id": corr}
