"""Background work of the specialist agents: start it, look at it, stop it."""

from typing import Optional

from fastapi import APIRouter, Header, HTTPException, status

from contracts.workflows import WorkflowListResponse, WorkflowResponse, WorkflowStartRequest
from decision_router.agents.workflows import UnknownAgent, start_workflow
from decision_router.jobs import TooManyJobs, jobs

router = APIRouter(prefix="/api/v1/router/workflows", tags=["workflows"])


def _found(record: Optional[WorkflowResponse], workflow_id: str) -> WorkflowResponse:
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"There is no workflow '{workflow_id}'.")
    return record


@router.post("", response_model=WorkflowResponse, status_code=status.HTTP_202_ACCEPTED, summary="Let an agent work on a goal")
def start(req: WorkflowStartRequest, x_correlation_id: Optional[str] = Header(default=None)) -> WorkflowResponse:
    try:
        return start_workflow(req, correlation_id=x_correlation_id)
    except UnknownAgent as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e))
    except TooManyJobs as e:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail=str(e))


@router.get("", response_model=WorkflowListResponse, summary="Recent and running work, newest first")
def list_workflows() -> WorkflowListResponse:
    return WorkflowListResponse(items=jobs.list())


@router.post("/stop-all", response_model=WorkflowListResponse, summary="Stop everything the agents are doing")
def stop_all() -> WorkflowListResponse:
    return WorkflowListResponse(items=jobs.stop_all())


@router.get("/{workflow_id}", response_model=WorkflowResponse, summary="The state of one workflow")
def get(workflow_id: str) -> WorkflowResponse:
    return _found(jobs.get(workflow_id), workflow_id)


@router.post("/{workflow_id}/cancel", response_model=WorkflowResponse, summary="Stop one workflow")
def cancel(workflow_id: str) -> WorkflowResponse:
    return _found(jobs.stop(workflow_id), workflow_id)
