"""Streaming line-by-line multimodal Computer Use planner with fast local step decision gate."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import re
import shlex
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from contracts.desktop.models import (
    ComputerUseAction,
    ComputerUseActionType,
    ComputerUseMode,
    ComputerUseResult,
)
from windows_agent.actions.panic_guard import HardcodedSafetyGate, PanicKillSwitch, panic_kill_switch

logger = logging.getLogger("decision_router.screen_planner")

_PLANNER_SYSTEM_PROMPT = (
    "You are a fast screen computer-use planner. Emit EXACTLY ONE atomic command per line:\n"
    "  click <x> <y> [left|right]\n"
    "  double_click <x> <y>\n"
    "  move <x> <y>\n"
    "  drag <x1> <y1> <x2> <y2>\n"
    "  scroll <up|down|left|right> [amount]\n"
    '  type "<text>"\n'
    "  press <key1+key2>\n"
    '  guide <x> <y> "<label>"\n'
    '  focus "<window query>"\n'
    "  done\n"
    "Never output explanations, markdown, or code fences."
)


@dataclass
class StepDecisionCheck:
    done: bool = False
    risky: bool = False
    risk_reason: Optional[str] = None
    plan_stale: bool = False
    reason: str = "ok"


@dataclass
class StreamPlanRunResult:
    ok: bool
    status: str  # "completed" | "confirmation_required" | "aborted" | "stale_plan" | "failed"
    executed_steps: List[Dict[str, Any]] = field(default_factory=list)
    stopped_reason: Optional[str] = None


def parse_vendor_model(selector: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Parses optional `vendor:model` selector (e.g. `gemini:gemini-flash-lite-latest`, `openai:gpt-4o-mini`)."""
    raw = (selector or "").strip()
    if not raw:
        return (None, None)
    if ":" in raw:
        vendor, model = raw.split(":", 1)
        return (vendor.strip().lower() or None, model.strip() or None)
    return (None, raw)


def parse_atomic_command_line(
    line: str,
    *,
    mode: ComputerUseMode = ComputerUseMode.DRY_RUN,
    target_hwnd: Optional[int] = None,
) -> Tuple[str, Optional[ComputerUseAction]]:
    """
    Parses one streamed command line.
    Returns `("done", None)`, `("action", ComputerUseAction)`, or `("noop", None)`.
    """
    cleaned = (line or "").strip().strip("`").strip()
    if not cleaned or cleaned.startswith("#"):
        return ("noop", None)
    if cleaned.lower() == "done":
        return ("done", None)

    try:
        tokens = shlex.split(cleaned)
    except ValueError:
        tokens = cleaned.split()
    if not tokens:
        return ("noop", None)

    op = tokens[0].lower()
    if op == "click" and len(tokens) >= 3:
        btn = tokens[3].lower() if len(tokens) >= 4 else "left"
        return (
            "action",
            ComputerUseAction(
                action=ComputerUseActionType.RIGHT_CLICK if btn == "right" else ComputerUseActionType.CLICK,
                mode=mode,
                x=int(float(tokens[1])),
                y=int(float(tokens[2])),
                button=btn,
                target_hwnd=target_hwnd,
            ),
        )
    if op == "double_click" and len(tokens) >= 3:
        return (
            "action",
            ComputerUseAction(
                action=ComputerUseActionType.DOUBLE_CLICK,
                mode=mode,
                x=int(float(tokens[1])),
                y=int(float(tokens[2])),
                target_hwnd=target_hwnd,
            ),
        )
    if op == "move" and len(tokens) >= 3:
        return (
            "action",
            ComputerUseAction(
                action=ComputerUseActionType.MOVE,
                mode=mode,
                x=int(float(tokens[1])),
                y=int(float(tokens[2])),
                target_hwnd=target_hwnd,
            ),
        )
    if op == "drag" and len(tokens) >= 5:
        return (
            "action",
            ComputerUseAction(
                action=ComputerUseActionType.DRAG,
                mode=mode,
                x=int(float(tokens[1])),
                y=int(float(tokens[2])),
                x2=int(float(tokens[3])),
                y2=int(float(tokens[4])),
                target_hwnd=target_hwnd,
            ),
        )
    if op == "scroll" and len(tokens) >= 2:
        direction = tokens[1].lower()
        amt = int(float(tokens[2])) if len(tokens) >= 3 else 3
        dx, dy = 0, 0
        if direction == "down":
            dy = -abs(amt)
        elif direction == "up":
            dy = abs(amt)
        elif direction == "left":
            dx = -abs(amt)
        elif direction == "right":
            dx = abs(amt)
        return (
            "action",
            ComputerUseAction(
                action=ComputerUseActionType.SCROLL,
                mode=mode,
                dx=dx,
                dy=dy,
                target_hwnd=target_hwnd,
            ),
        )
    if op == "type" and len(tokens) >= 2:
        text_val = " ".join(tokens[1:])
        return (
            "action",
            ComputerUseAction(
                action=ComputerUseActionType.TYPE_TEXT,
                mode=mode,
                text=text_val,
                target_hwnd=target_hwnd,
            ),
        )
    if op == "press" and len(tokens) >= 2:
        combo = [p.strip().lower() for p in re.split(r"[+]+", tokens[1]) if p.strip()]
        return (
            "action",
            ComputerUseAction(
                action=ComputerUseActionType.PRESS_KEYS,
                mode=mode,
                keys=combo,
                target_hwnd=target_hwnd,
            ),
        )
    if op == "guide" and len(tokens) >= 3:
        lbl = " ".join(tokens[3:]) if len(tokens) >= 4 else "Look here"
        return (
            "action",
            ComputerUseAction(
                action=ComputerUseActionType.CLICK,
                mode=ComputerUseMode.GUIDE,
                x=int(float(tokens[1])),
                y=int(float(tokens[2])),
                target_label=lbl,
                target_hwnd=target_hwnd,
            ),
        )
    if op == "focus" and len(tokens) >= 2:
        return (
            "action",
            ComputerUseAction(
                action=ComputerUseActionType.FOCUS_WINDOW,
                mode=mode,
                target_query=" ".join(tokens[1:]),
                target_hwnd=target_hwnd,
            ),
        )
    return ("noop", None)


class FastStepDecisionGate:
    """
    Lightweight local step-validation gate run between streamed lines:
    checks completion, hardcoded safety risk, and screen-change staleness
    (no external `gemini-decision-2` dependency).
    """

    def check(
        self,
        action: ComputerUseAction,
        *,
        initial_frame_hash: Optional[str] = None,
        current_frame_hash: Optional[str] = None,
        is_last_line_done: bool = False,
        allow_frame_drift: bool = False,
    ) -> StepDecisionCheck:
        if is_last_line_done:
            return StepDecisionCheck(done=True, reason="planner_done")
        risky, reason = HardcodedSafetyGate.evaluate(action)
        if risky:
            return StepDecisionCheck(
                risky=True,
                risk_reason=reason,
                reason=f"blocked_risky_step:{reason}",
            )
        if (
            not allow_frame_drift
            and initial_frame_hash
            and current_frame_hash
            and initial_frame_hash != current_frame_hash
        ):
            return StepDecisionCheck(
                plan_stale=True,
                reason="screen_changed_plan_stale",
            )
        return StepDecisionCheck(reason="ok")


class StreamingScreenPlanner:
    """
    Streams atomic computer-use commands from `HybridModelRouter` (or an injected chunk stream)
    and executes EACH complete line immediately instead of waiting for the full LLM response.
    """

    def __init__(
        self,
        *,
        action_executor: Optional[Callable[[ComputerUseAction], ComputerUseResult]] = None,
        stream_fn: Optional[Callable[[str, str, Optional[str]], Iterator[str]]] = None,
        frame_hash_fn: Optional[Callable[[], Optional[str]]] = None,
        on_step: Optional[Callable[[Dict[str, Any]], None]] = None,
        panic: PanicKillSwitch = panic_kill_switch,
        decision_gate: Optional[FastStepDecisionGate] = None,
        max_steps: int = 12,
    ) -> None:
        self._action_executor = action_executor
        self._stream_fn = stream_fn
        self._frame_hash_fn = frame_hash_fn
        self._on_step = on_step
        self.panic = panic
        self.decision_gate = decision_gate or FastStepDecisionGate()
        self.max_steps = max(1, int(max_steps))

    def _default_stream(self, goal: str, ui_context: str, model_selector: Optional[str]) -> Iterator[str]:
        vendor, _model = parse_vendor_model(model_selector)
        try:
            from decision_router.classifiers.llm_extractor import llm_extractor

            prompt = f"Goal: {goal}\nVisible UI elements:\n{ui_context or '(none)'}"
            resp = llm_extractor._router.generate(
                system_prompt=_PLANNER_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=300,
                temperature=0.1,
                preferred_engine=vendor,
            )
            if resp and resp.text:
                for ln in resp.text.splitlines():
                    yield ln + "\n"
        except Exception as e:
            logger.debug("StreamingScreenPlanner model call failed: %s", e)

    def _emit_step(self, payload: Dict[str, Any]) -> None:
        if self._on_step:
            try:
                self._on_step(payload)
            except Exception:
                pass

    def run_goal(
        self,
        goal: str,
        *,
        mode: ComputerUseMode = ComputerUseMode.DRY_RUN,
        ui_context: str = "",
        target_hwnd: Optional[int] = None,
        model_selector: Optional[str] = None,
        allow_frame_drift: bool = False,
    ) -> StreamPlanRunResult:
        stream_iter = (
            self._stream_fn(goal, ui_context, model_selector)
            if self._stream_fn is not None
            else self._default_stream(goal, ui_context, model_selector)
        )
        initial_hash = self._frame_hash_fn() if self._frame_hash_fn else None
        buffer = ""
        executed: List[Dict[str, Any]] = []

        def _process_complete_line(raw_line: str) -> Optional[StreamPlanRunResult]:
            if self.panic.is_aborted:
                return StreamPlanRunResult(
                    ok=False,
                    status="aborted",
                    executed_steps=executed,
                    stopped_reason=self.panic.abort_reason or "panic_abort",
                )
            kind, action = parse_atomic_command_line(raw_line, mode=mode, target_hwnd=target_hwnd)
            if kind == "noop":
                return None
            if kind == "done":
                self._emit_step({"event": "done", "line": raw_line.strip()})
                return StreamPlanRunResult(ok=True, status="completed", executed_steps=executed)
            if action is None:
                return None

            cur_hash = self._frame_hash_fn() if self._frame_hash_fn else None
            # Only apply stale-frame check after at least one action ran or before step 1 if screen changed
            gate = self.decision_gate.check(
                action,
                initial_frame_hash=initial_hash,
                current_frame_hash=cur_hash,
                allow_frame_drift=allow_frame_drift or bool(executed),
            )
            if gate.plan_stale:
                self._emit_step({"event": "stale_plan", "line": raw_line.strip(), "reason": gate.reason})
                return StreamPlanRunResult(
                    ok=False,
                    status="stale_plan",
                    executed_steps=executed,
                    stopped_reason=gate.reason,
                )
            if gate.risky and mode not in (ComputerUseMode.DRY_RUN, ComputerUseMode.GUIDE):
                self._emit_step({
                    "event": "safety_confirm_required",
                    "line": raw_line.strip(),
                    "action": action.model_dump(mode="json"),
                    "reason": gate.risk_reason,
                })
                return StreamPlanRunResult(
                    ok=False,
                    status="confirmation_required",
                    executed_steps=executed,
                    stopped_reason=gate.risk_reason,
                )

            self._emit_step({"event": "screen_action_planned", "line": raw_line.strip(), "action": action.model_dump(mode="json")})
            res_dict: Dict[str, Any]
            if self._action_executor is not None:
                res = self._action_executor(action)
                res_dict = res.model_dump(mode="json")
                if res.requires_confirmation and res.status == "confirmation_required":
                    executed.append({"line": raw_line.strip(), "result": res_dict})
                    self._emit_step({"event": "safety_confirm_required", "line": raw_line.strip(), "reason": res.safety_reason})
                    return StreamPlanRunResult(
                        ok=False,
                        status="confirmation_required",
                        executed_steps=executed,
                        stopped_reason=res.safety_reason,
                    )
            else:
                res_dict = {"ok": True, "status": "preview", "message": f"Planned: {raw_line.strip()}"}

            executed.append({"line": raw_line.strip(), "result": res_dict})
            self._emit_step({"event": "screen_action_executed", "line": raw_line.strip(), "result": res_dict})
            if len(executed) >= self.max_steps:
                return StreamPlanRunResult(ok=True, status="completed", executed_steps=executed, stopped_reason="max_steps_reached")
            return None

        for chunk in stream_iter:
            if self.panic.is_aborted:
                return StreamPlanRunResult(
                    ok=False,
                    status="aborted",
                    executed_steps=executed,
                    stopped_reason=self.panic.abort_reason or "panic_abort",
                )
            buffer += chunk or ""
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                stop = _process_complete_line(line)
                if stop is not None:
                    return stop

        if buffer.strip():
            stop = _process_complete_line(buffer)
            if stop is not None:
                return stop

        return StreamPlanRunResult(ok=True, status="completed", executed_steps=executed)
