"""Shows a tool call as work of one agent: its card says what it is doing, and the activity list keeps the outcome."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Dict, Iterator

_TARGETED = {"click", "double_click", "right_click", "move", "drag", "focus_window"}
_LABELS = {"double_click": "Double-click", "right_click": "Right-click", "focus_window": "Switch to"}


@dataclass
class AgentActivity:
    """What the tool found out while it ran. The caller fills it in before the block ends."""

    summary: str = ""
    failed: bool = False
    awaiting_approval: bool = False


@contextmanager
def agent_activity(role: str, title: str) -> Iterator[AgentActivity]:
    # Imported here because the orchestrator itself loads the modules that use this one.
    from decision_router.agents.orchestrator import agent_orchestrator

    activity = AgentActivity()
    agent_orchestrator.mark_worker_started(role, task_title=title[:120])
    try:
        yield activity
    except BaseException as e:
        activity.failed, activity.summary = True, activity.summary or f"{title}: {e}"
        raise
    finally:
        agent_orchestrator.mark_worker_finished(
            role,
            summary=activity.summary or title,
            failed=activity.failed,
            awaiting_approval=activity.awaiting_approval,
        )


def screen_action_title(args: Dict[str, Any]) -> str:
    """One readable line for the activity list. Typed text stays out of it, because it can be a password."""
    action = str(args.get("action") or "click").strip().lower()
    label = _LABELS.get(action, action.replace("_", " ").capitalize())
    target = str(args.get("target_query") or args.get("target_label") or "").strip()
    if action == "type_text":
        return f"Type {len(str(args.get('text') or ''))} characters" + (f" into {target}" if target else "")
    if action == "press_keys":
        return "Press " + " + ".join(str(key) for key in args.get("keys") or [])
    if action == "scroll":
        return "Scroll " + ("up" if int(args.get("dy") or 0) > 0 else "down")
    if action in _TARGETED and target:
        return f"{label} {target}"
    return f"{label} at ({args.get('x')}, {args.get('y')})" if args.get("x") is not None else label
