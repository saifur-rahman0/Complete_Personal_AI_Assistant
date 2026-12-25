"""Runs a specialist agent in the background for the MCP tools `start_subagent_workflow` and `run_screen_goal`."""

from __future__ import annotations

from typing import Any, Dict, Optional
from uuid import uuid4

from contracts.gateway.models import GatewayEventType
from contracts.tasks.models import AgentRole
from contracts.workflows import WorkflowResponse, WorkflowStartRequest
from decision_router.agents.orchestrator import agent_orchestrator
from decision_router.agents.registry import list_specialist_roles
from decision_router.agents.screen_operator import screen_operator
from decision_router.agents.supervisor_brain import supervisor_brain
from decision_router.jobs import jobs


class UnknownAgent(ValueError):
    """There is no agent with this role."""


def _tell_the_app(record: WorkflowResponse) -> None:
    agent_orchestrator.push_gateway_event(
        GatewayEventType.AGENT_COMPLETED,
        {"job_id": record.workflow_id, "agent_role": record.agent_role, "message": record.message or "", "speak_aloud": False},
    )


def start_workflow(req: WorkflowStartRequest, *, correlation_id: Optional[str] = None) -> WorkflowResponse:
    role = req.agent_role.strip().lower()
    known = [*list_specialist_roles(), AgentRole.SCREEN_AGENT.value, AgentRole.SUPERVISOR.value]
    if role not in known:
        raise UnknownAgent(f"There is no agent '{role}'. Choose one of: {', '.join(known)}.")
    workflow_id = f"wf_{uuid4().hex[:10]}"
    if correlation_id:
        agent_orchestrator.log_trace(role, "status", f"Workflow {workflow_id} requested", req.goal[:300], correlation_id=correlation_id)

    def work() -> Dict[str, Any]:
        if role == AgentRole.SCREEN_AGENT.value:
            return screen_operator.run(req.goal, correlation_id=workflow_id)
        if role == AgentRole.SUPERVISOR.value:
            return supervisor_brain.coordinate_compound_goal(req.goal, context=req.context, correlation_id=workflow_id)
        return supervisor_brain.run_mcp_specialist(role, req.goal, context=req.context, correlation_id=workflow_id)

    return jobs.submit(workflow_id, role, req.goal, work, on_done=_tell_the_app)
