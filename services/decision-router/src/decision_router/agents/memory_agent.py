"""MemoryAgent: independent MCP-scoped specialist targeting `/mcp/memory`."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional
from contracts.tasks.models import AgentRole
from decision_router.agents.base_agent import BaseSpecialistAgent
from mcp_core import ToolDefinition

logger = logging.getLogger("decision_router.agents.memory")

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


_CLEAR_OR_WIPE_RE = re.compile(
    r"\b(?:clear|wipe|erase|delete|remove|reset|purge)\s+(?:all|every|my|the|stored|profile)?\s*"
    r"(?:memor(?:y|ies)|user\s+profile|profile\s+data)\b|"
    r"(?:সব\s*মেমোরি|মেমোরি(?:গুলা|গুলো)?\s*(?:ক্লিয়ার|মুছে|ডিলিট|রিসেট)|ক্লিয়ার\s*করো\s*মেমোরি)",
    re.IGNORECASE,
)

_INSPECT_ALL_RE = re.compile(
    r"\b(?:what(?:'s|\s+is)\s+in\s+(?:your|my)\s+memor|show\s+(?:all\s+)?(?:your|my)?\s*memor|"
    r"list\s+(?:all\s+)?(?:your|my)?\s*memor|inspect\s+(?:your|my)?\s*memor|memory\s+overview|memory\s+stats)\b|"
    r"(?:মেমোরিতে\s*কি\s*কি|মেমোরি(?:গুলা|গুলো)?\s*দেখাও)",
    re.IGNORECASE,
)


def is_destructive_clear_request(text: str) -> bool:
    return bool(_CLEAR_OR_WIPE_RE.search(" ".join((text or "").split())))


def is_memory_inspection_request(text: str) -> bool:
    return bool(_INSPECT_ALL_RE.search(" ".join((text or "").split())))


def is_organize_request(text: str) -> bool:
    low = (text or "").lower()
    return any(k in low for k in ("consolidate", "organize memor", "clean up memor", "tidy memor", "গুছিয়ে", "গুছিয়ে", "অর্গানাইজ"))


class MemoryAgent(BaseSpecialistAgent):
    role = AgentRole.MEMORY_AGENT.value
    label = "Cognitive Memory Agent"
    allowed_namespaces = {"memory"}
    system_prompt = (
        "You are MemoryAgent. You recall, inspect, store, and organize tiered cognitive memories "
        "(Working, Short-Term, Long-Term, Archival) strictly via `/mcp/memory`. "
        "NEVER store raw imperative instructions (like 'Read the CV and save it to memory') as facts—only "
        "store concrete extracted facts, preferences, or context supplied in the goal/context. "
        "NEVER pretend you cleared or deleted all memories (there is no destructive wipe tool here); "
        "if the user asks to clear/wipe all memories, respond with action='final' explaining honestly "
        "that they must confirm clearing inside Memory & Knowledge -> Clear. "
        "Always return concise human-readable text, never raw JSON."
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

        # 1. Never fake destructive memory wipes or misroute them to recall_memory!
        if is_destructive_clear_request(cleaned):
            return {
                "thought": "Destructive clear/wipe requested — requires explicit user confirmation in UI",
                "action": "final",
                "answer": (
                    "I cannot wipe all memories automatically from background chat without explicit confirmation. "
                    "Please open **Memory & Knowledge** and click **Clear** on the section you want to erase "
                    "(Long-Term, Short-Term, Working, or Archived)."
                ),
            }

        # 2. Broad inspection / overview requests -> get_tier_documents
        if is_memory_inspection_request(cleaned):
            return {
                "thought": "Fetching full tiered memory overview via MCP memory namespace",
                "action": "call_tool",
                "namespace": "memory",
                "tool": "get_tier_documents",
                "arguments": {},
            }

        # 3. Refuse to pollute long_term memory with raw multi-step/tool instructions!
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

        return {
            "thought": "Recalling cognitive memories via MCP memory namespace",
            "action": "call_tool",
            "namespace": "memory",
            "tool": "recall_memory",
            "arguments": {"query": cleaned, "limit_per_tier": 4},
        }

    def run(
        self,
        goal: str,
        *,
        context: Optional[Dict[str, Any]] = None,
        correlation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if is_destructive_clear_request(goal):
            from uuid import uuid4
            from decision_router.agents.orchestrator import agent_orchestrator

            corr_id = correlation_id or f"ag_{uuid4().hex[:8]}"
            msg = (
                "I cannot wipe all memories automatically from background chat without explicit confirmation. "
                "Please open **Memory & Knowledge** and click **Clear** on the section you want to erase "
                "(Long-Term, Short-Term, Working, or Archived)."
            )
            agent_orchestrator.mark_worker_started(self.role, task_id=corr_id, task_title=goal[:70])
            agent_orchestrator.log_trace(
                self.role,
                "thought",
                "Confirmation gate",
                "Blocked destructive clear-all request; asked user to confirm in Memory & Knowledge UI.",
                correlation_id=corr_id,
            )
            agent_orchestrator.log_trace(self.role, "reply", "Final report", msg, correlation_id=corr_id)
            agent_orchestrator.mark_worker_finished(self.role, summary=msg[:240], failed=False)
            return {
                "ok": False,
                "role": self.role,
                "message": msg,
                "needs_confirmation": True,
                "tool_results": [],
                "taint_level": "trusted",
                "correlation_id": corr_id,
            }
        if is_organize_request(goal):
            # Going over the whole memory takes longer than a tool call may, so it does not go through the hub.
            outcome = self.organize_memories(correlation_id=correlation_id, force=True)
            return {
                "ok": outcome["ok"],
                "role": self.role,
                "message": outcome["summary"],
                "tool_results": [],
                "taint_level": "trusted",
                "correlation_id": outcome["correlation_id"],
            }
        return super().run(goal, context=context, correlation_id=correlation_id)

    def organize_memories(self, *, correlation_id: Optional[str] = None, force: bool = False) -> Dict[str, Any]:
        """
        Upkeep of the whole memory. The quick part follows fixed rules and runs every time. The language model goes over
        everything only when enough is new, or when the user asks for it (`force`), because the free quota is small.
        """
        from uuid import uuid4
        from decision_router.agents.orchestrator import agent_orchestrator
        from decision_router.memory_curator import memory_curator

        corr = correlation_id or f"memorg_{uuid4().hex[:8]}"
        try:
            with_model = force or memory_curator.is_tidy_due()
        except Exception as e:
            logger.info("Could not find out whether the memory needs tidying: %s", type(e).__name__)
            with_model = False
        agent_orchestrator.mark_worker_started(
            self.role, task_id=corr, task_title="Tidying the memory" if with_model else "Memory upkeep"
        )
        res = self.call_mcp_tool("memory", "consolidate_memory", {}, correlation_id=corr)
        ok = res.ok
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
        if with_model:
            try:
                ok, summary = memory_curator.tidy()
            except Exception as e:
                logger.warning("Tidying the memory failed: %s", type(e).__name__)
                ok, summary = False, "Tidying the memory did not work, so it was left as it is."
        agent_orchestrator.mark_worker_finished(self.role, summary=summary, failed=not ok)
        return {"ok": ok, "summary": summary, "data": res.data, "correlation_id": corr}
