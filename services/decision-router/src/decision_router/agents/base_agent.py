"""BaseSpecialistAgent: reusable MCP-scoped ReAct agent brain with taint stripping & trace logging."""

from __future__ import annotations

from datetime import datetime
import json
import logging
from typing import Any, Callable, Dict, List, Optional, Set
from uuid import uuid4

from contracts.execution import TaintLevel
from core_security.taint import filter_tools_for_taint, wrap_untrusted_content
from decision_router.agents.orchestrator import agent_orchestrator
from decision_router.config import settings
from decision_router.jobs import check_stopped
from mcp_core import MCPAccessDeniedError, MCPClientHub, ToolCallResult, ToolDefinition

logger = logging.getLogger("decision_router.agents.base")


def _extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    raw = (text or "").strip()
    if not raw:
        return None
    if raw.startswith("```"):
        parts = raw.split("```")
        for p in parts[1:]:
            p = p.strip()
            if p.lower().startswith("json"):
                p = p[4:].strip()
            if p.startswith("{"):
                raw = p
                break
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(raw[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _filter_names_for_taint(tool_names: List[str], taint_level: TaintLevel) -> Set[str]:
    if taint_level != TaintLevel.UNTRUSTED:
        return set(tool_names)
    wrapped = [{"functionDeclarations": [{"name": n} for n in tool_names]}]
    kept = filter_tools_for_taint(wrapped, taint_level)
    out: Set[str] = set()
    for block in kept:
        for decl in block.get("functionDeclarations") or []:
            nm = decl.get("name")
            if nm:
                out.add(str(nm))
    return out


_PLAN_TOKENS = 1500  # the arguments can hold a whole note
_PLAN_TIMEOUT_S = 20.0
_UNFINISHED = ("pending", "running", "awaiting_approval")


def _all_work_succeeded(results: List[ToolCallResult], read_only_tools: set[str]) -> bool:
    """True only when the last call worked and no changing tool's most recent call failed."""
    if not results or not results[-1].ok:
        return False
    latest = {r.tool: r.ok for r in results}
    return all(ok for tool, ok in latest.items() if tool not in read_only_tools)


class BaseSpecialistAgent:
    """
    Independent LLM-powered specialist agent scoped strictly to its allowed MCP
    namespace(s). Discovers tools dynamically, enforces `core_security.taint`
    stripping on untrusted outputs, logs real thoughts/tool calls/results into
    `agent_orchestrator`, and never hallucinates success without an `ok=True`
    MCP result.
    """

    role: str = "specialist"
    label: str = "Specialist Agent"
    allowed_namespaces: Set[str] = set()
    allowed_tools: Optional[Set[str]] = None
    system_prompt: str = "You are a concise, honest specialist sub-agent."
    max_steps: int = 5

    def __init__(
        self,
        *,
        mcp_client: Optional[MCPClientHub] = None,
        llm_fn: Optional[Callable[[str, str], Optional[str]]] = None,
    ) -> None:
        self.mcp = mcp_client or MCPClientHub(hub_base_url=settings.MCP_HUB_URL)
        self._llm_fn = llm_fn

    def discover_tools(self, *, correlation_id: Optional[str] = None) -> List[ToolDefinition]:
        return self.mcp.discover_tools(
            sorted(self.allowed_namespaces),
            allowed_namespaces=self.allowed_namespaces,
            allowed_tools=self.allowed_tools,
            correlation_id=correlation_id,
        )

    def _call_llm(self, system_prompt: str, user_prompt: str) -> Optional[str]:
        if self._llm_fn is not None:
            return self._llm_fn(system_prompt, user_prompt)
        try:
            from decision_router.classifiers.llm_extractor import llm_extractor

            resp = llm_extractor._router.run_with_fallback(
                system_prompt=system_prompt,
                contents=[{"role": "user", "parts": [{"text": user_prompt}]}],
                max_output_tokens=_PLAN_TOKENS,
                temperature=0.2,
                timeout=_PLAN_TIMEOUT_S,
            )
            return resp.text if resp else None
        except Exception as e:
            logger.warning("[%s] The language model could not be asked: %s: %s", self.role, type(e).__name__, e)
            return None

    def call_mcp_tool(
        self,
        namespace: str,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
        *,
        turn_taint: TaintLevel = TaintLevel.TRUSTED,
        confirm_token: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> ToolCallResult:
        """Executes a single tool strictly within this agent's MCP namespace & taint boundary."""
        check_stopped()
        if turn_taint == TaintLevel.UNTRUSTED:
            # Strip privileged tools when context contains untrusted content
            allowed_names = _filter_names_for_taint([tool_name], turn_taint)
            if tool_name not in allowed_names:
                msg = f"Blocked privileged tool '{namespace}.{tool_name}' under untrusted taint."
                agent_orchestrator.log_trace(
                    self.role, "error", f"Taint blocked {tool_name}", msg, correlation_id=correlation_id
                )
                return ToolCallResult(
                    ok=False,
                    namespace=namespace,
                    tool=tool_name,
                    error=msg,
                    text=msg,
                    taint_level=TaintLevel.UNTRUSTED.value,
                    correlation_id=correlation_id,
                )

        agent_orchestrator.log_trace(
            self.role,
            "tool_call",
            f"MCP {namespace}.{tool_name}",
            json.dumps(arguments or {}, ensure_ascii=False)[:350],
            correlation_id=correlation_id,
        )
        try:
            res = self.mcp.call_tool(
                namespace,
                tool_name,
                arguments or {},
                allowed_namespaces=self.allowed_namespaces,
                allowed_tools=self.allowed_tools,
                confirm_token=confirm_token,
                correlation_id=correlation_id,
            )
        except MCPAccessDeniedError as e:
            res = ToolCallResult(
                ok=False,
                namespace=namespace,
                tool=tool_name,
                error=str(e),
                text=str(e),
                correlation_id=correlation_id,
            )
        except Exception as e:
            res = ToolCallResult(
                ok=False,
                namespace=namespace,
                tool=tool_name,
                error=str(e),
                text=str(e),
                correlation_id=correlation_id,
            )

        agent_orchestrator.log_trace(
            self.role,
            "tool_result" if res.ok or res.status in _UNFINISHED else "error",
            f"{namespace}.{tool_name} -> {'ok' if res.ok else res.status if res.status in _UNFINISHED else 'failed'}",
            (res.text or res.error or "")[:350],
            correlation_id=correlation_id,
        )
        return res

    def _fallback_plan(
        self,
        goal: str,
        tools: List[ToolDefinition],
        *,
        correlation_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Optional deterministic fallback when LLM is offline/unavailable."""
        return None

    def run(
        self,
        goal: str,
        *,
        context: Optional[Dict[str, Any]] = None,
        correlation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Runs a bounded ReAct loop over discovered MCP tools with full brain tracing."""
        corr_id = correlation_id or f"ag_{uuid4().hex[:8]}"
        agent_orchestrator.mark_worker_started(self.role, task_id=corr_id, task_title=goal[:70])
        agent_orchestrator.log_trace(self.role, "thought", "Received goal", goal, correlation_id=corr_id)

        try:
            tools = self.discover_tools(correlation_id=corr_id)
        except Exception as e:
            tools = []
            agent_orchestrator.log_trace(
                self.role, "error", "MCP discovery unavailable", str(e), correlation_id=corr_id
            )

        tool_catalog_lines = [
            f"- {t.namespace}.{t.name}: {t.description} (schema: {json.dumps(t.input_schema.get('properties', {}))})"
            for t in tools
        ]
        turn_taint = TaintLevel.TRUSTED
        scratchpad: List[str] = []
        tool_results: List[ToolCallResult] = []
        final_reply = ""
        warned_no_tool = False
        changed: Dict[str, str] = {}  # what was done already, with its outcome
        read_only_tools = {t.name for t in tools if t.read_only}
        now_local = datetime.now().astimezone().isoformat()

        for step in range(1, self.max_steps + 1):
            check_stopped()
            available_tool_names = sorted(_filter_names_for_taint([t.name for t in tools], turn_taint))
            tool_catalog_lines = [
                f"- {t.namespace}.{t.name}: {t.description} (schema: {json.dumps(t.input_schema.get('properties', {}))})"
                for t in tools
                if t.name in available_tool_names
            ]
            sys_block = (
                f"{self.system_prompt}\n"
                f"Current local time: {now_local}\n"
                f"Allowed MCP namespaces: {sorted(self.allowed_namespaces)}\n"
                f"Available tools (current taint={turn_taint.value}):\n"
                + ("\n".join(tool_catalog_lines) if tool_catalog_lines else "(none reachable)")
                + "\nRespond with ONLY JSON:\n"
                '{"thought": "short step", "action": "call_tool" | "final", '
                '"namespace": "...", "tool": "...", "arguments": {}, "answer": "..."}\n'
                "Previous steps already happened. As soon as they reach the goal, answer with \"final\" and never repeat one."
            )
            user_block = (
                f"Goal: {goal}\n"
                + (f"Context: {json.dumps(context, ensure_ascii=False)}\n" if context else "")
                + (f"Previous steps:\n" + "\n".join(scratchpad[-4:]) if scratchpad else "")
            )
            raw_llm = self._call_llm(sys_block, user_block)
            plan = _extract_json_object(raw_llm or "")
            plan_from_llm = plan is not None

            if plan is None and step == 1:
                plan = self._fallback_plan(goal, tools, correlation_id=corr_id)

            if plan is None:
                if tool_results:
                    last = tool_results[-1]
                    final_reply = last.text or (f"Completed {last.tool}." if last.ok else f"Failed: {last.error}")
                else:
                    final_reply = f"I couldn't plan a verified tool step for '{goal}' right now."
                break

            thought = str(plan.get("thought") or "").strip()
            if thought:
                agent_orchestrator.log_trace(self.role, "thought", f"Step {step}", thought, correlation_id=corr_id)

            if str(plan.get("action") or "").lower() == "final":
                if plan_from_llm and not tool_results and tools and not warned_no_tool and step < self.max_steps:
                    # Without a tool result nothing has happened yet: give the model one chance to act.
                    warned_no_tool = True
                    scratchpad.append(
                        "No tool has been called, so nothing has been done or looked up. "
                        "Call a tool now, or answer final stating clearly that you did not do it."
                    )
                    continue
                final_reply = str(plan.get("answer") or "").strip() or (
                    tool_results[-1].text if tool_results else "Done."
                )
                break

            ns = str(plan.get("namespace") or (next(iter(self.allowed_namespaces), ""))).strip()
            t_name = str(plan.get("tool") or "").strip()
            t_args = plan.get("arguments") or {}
            if not t_name:
                final_reply = str(plan.get("answer") or "No valid tool selected.")
                break

            call = json.dumps([ns, t_name, t_args], sort_keys=True, ensure_ascii=False, default=str)
            if call in changed:
                # Models sometimes ask for the same change again. A second reminder or copy is never what was meant.
                final_reply = changed[call]
                break

            res = self.call_mcp_tool(
                ns,
                t_name,
                t_args if isinstance(t_args, dict) else {},
                turn_taint=turn_taint,
                correlation_id=corr_id,
            )
            tool_results.append(res)
            if res.ok and t_name not in read_only_tools:
                changed[call] = res.text or f"Completed {t_name}."
            if res.status in _UNFINISHED:
                # Still queued or waiting for approval: report that instead of retrying and duplicating it.
                final_reply = res.text
                break
            if res.final_answer:
                # A complete list or lookup: rewriting it would cost an LLM call and drop items.
                final_reply = res.text
                turn_taint = TaintLevel.UNTRUSTED if res.taint_level == TaintLevel.UNTRUSTED.value else turn_taint
                break
            if res.taint_level == TaintLevel.UNTRUSTED.value:
                turn_taint = TaintLevel.UNTRUSTED
                safe_obs = wrap_untrusted_content(res.text or json.dumps(res.data)[:600], source=f"mcp:{ns}.{t_name}")
            else:
                safe_obs = (res.text or json.dumps(res.data, ensure_ascii=False))[:2000]
            shown_args = json.dumps(t_args, ensure_ascii=False, default=str)[:300]
            scratchpad.append(f"Step {step} ({ns}.{t_name} {shown_args}, ok={res.ok}): {safe_obs}")

        if not final_reply:
            if tool_results:
                final_reply = tool_results[-1].text or (
                    f"Completed {tool_results[-1].tool}." if tool_results[-1].ok else f"Failed: {tool_results[-1].error}"
                )
            else:
                final_reply = f"No verified result produced for '{goal}'."

        unfinished = bool(tool_results) and tool_results[-1].status in _UNFINISHED
        ok = _all_work_succeeded(tool_results, read_only_tools)
        if not tool_results and not final_reply.startswith("I couldn't plan"):
            final_reply = f"No action was taken. {final_reply}"

        agent_orchestrator.log_trace(self.role, "reply", "Final report", final_reply[:300], correlation_id=corr_id)
        agent_orchestrator.mark_worker_finished(
            self.role,
            summary=final_reply[:240],
            failed=not ok and not unfinished,
            awaiting_approval=unfinished,
        )
        return {
            "ok": ok,
            "status": tool_results[-1].status if unfinished else ("completed" if ok else "failed"),
            "role": self.role,
            "message": final_reply,
            "tool_results": [r.model_dump(mode="json") for r in tool_results],
            "taint_level": turn_taint.value,
            "correlation_id": corr_id,
        }
