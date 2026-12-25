"""Work that agents do in the background for the user, and the one place that stops it.

A thread cannot be killed from outside. So a job carries a stop mark, and the work looks at it with `check_stopped()`
before every step that costs something or changes something.
"""

from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from datetime import datetime, timezone
import logging
import threading
from typing import Any, Callable, Dict, List, Optional

import httpx

from contracts.workflows import WorkflowResponse, WorkflowStatus
from core_security.http_tls import shared_ssl_context
from decision_router.config import settings

logger = logging.getLogger("decision_router.jobs")

STOPPED_MESSAGE = "Stopped by the user. Steps that were already done stay done."
_MAX_REMEMBERED = 60
_MAX_ACTIVE = 12
_WORKERS = 3
_ACTIVE = (WorkflowStatus.QUEUED, WorkflowStatus.RUNNING)


class JobStopped(BaseException):
    """The user stopped this job. Not an `Exception`, so the many places that carry on after an error do not swallow it."""


class TooManyJobs(RuntimeError):
    """More work is waiting than anybody would ask for on purpose."""


class _Job:
    def __init__(self, job_id: str, agent_role: str, goal: str) -> None:
        now = datetime.now(timezone.utc)
        self.stop = threading.Event()
        self.record = WorkflowResponse(
            workflow_id=job_id, agent_role=agent_role, goal=goal[:2000], status=WorkflowStatus.QUEUED, created_at=now, updated_at=now
        )

    def update(self, status: WorkflowStatus, message: Optional[str] = None) -> None:
        self.record = self.record.model_copy(
            update={"status": status, "message": message, "updated_at": datetime.now(timezone.utc)}
        )


_current: ContextVar[Optional[_Job]] = ContextVar("current_job", default=None)


def current_job_id() -> Optional[str]:
    job = _current.get()
    return job.record.workflow_id if job else None


def check_stopped() -> None:
    """Ends the work here when the user stopped the job it belongs to."""
    job = _current.get()
    if job is not None and job.stop.is_set():
        raise JobStopped()


def in_this_job(work: Callable[..., Any]) -> Callable[..., Any]:
    """Wraps work for another thread, so that it still belongs to the current job there."""
    context = copy_context()
    return lambda *args, **kwargs: context.run(work, *args, **kwargs)


def _cancel_device_tasks(job_id: str) -> None:
    """Tasks that wait in the queue or for an approval would otherwise still be done later."""
    try:
        with httpx.Client(verify=shared_ssl_context(), base_url=settings.TASK_SERVICE_URL, timeout=4.0, trust_env=False) as client:
            client.post(f"/api/v1/tasks/jobs/{job_id}/cancel").raise_for_status()
    except httpx.HTTPError as e:
        logger.warning("Could not cancel the queued tasks of job %s: %s", job_id, e)


def _stop_screen_in_hub() -> None:
    """The hub moves the mouse in its own process, so it has a stop switch of its own."""
    from mcp_core import MCPClientHub

    try:
        MCPClientHub(hub_base_url=settings.MCP_HUB_URL, timeout_s=3.0).call_tool("computer_use", "panic_stop", {"reason": "user_stop"})
    except Exception as e:  # the hub may not run at all
        logger.info("The MCP hub did not take the stop: %s", e)


class JobRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: "OrderedDict[str, _Job]" = OrderedDict()
        self._pool = ThreadPoolExecutor(max_workers=_WORKERS, thread_name_prefix="agent-job")

    def _add(self, job_id: str, agent_role: str, goal: str) -> _Job:
        with self._lock:
            active = [j for j in self._jobs.values() if j.record.status in _ACTIVE]
            if len(active) >= _MAX_ACTIVE:
                raise TooManyJobs(f"{len(active)} jobs are already running or waiting. Wait for one, or stop one.")
            job = self._jobs[job_id] = _Job(job_id, agent_role, goal)
            for old_id in [i for i, j in self._jobs.items() if j.record.status not in _ACTIVE][: max(0, len(self._jobs) - _MAX_REMEMBERED)]:
                del self._jobs[old_id]
        return job

    def _run(self, job: _Job, work: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
        token = _current.set(job)
        try:
            check_stopped()
            job.update(WorkflowStatus.RUNNING)
            out = work()
            done = bool(out.get("ok"))
            job.update(WorkflowStatus.COMPLETED if done else WorkflowStatus.NEEDS_FOLLOW_UP, str(out.get("message") or "")[:4000])
            return out
        except JobStopped:
            job.update(WorkflowStatus.CANCELLED, STOPPED_MESSAGE)
            return {"ok": False, "status": WorkflowStatus.CANCELLED.value, "message": STOPPED_MESSAGE}
        except Exception as e:
            job.update(WorkflowStatus.FAILED, str(e)[:500] or type(e).__name__)
            raise
        finally:
            _current.reset(token)

    def run(self, job_id: str, agent_role: str, goal: str, work: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
        """Does the work in this thread, as a job that can be stopped from any other."""
        return self._run(self._add(job_id, agent_role, goal), work)

    def submit(
        self,
        job_id: str,
        agent_role: str,
        goal: str,
        work: Callable[[], Dict[str, Any]],
        on_done: Optional[Callable[[WorkflowResponse], None]] = None,
    ) -> WorkflowResponse:
        """Starts the work in the background and returns at once."""
        job = self._add(job_id, agent_role, goal)

        def _work() -> None:
            try:
                self._run(job, work)
            except Exception:
                logger.exception("Job %s of %s failed", job_id, agent_role)
            if on_done is not None:
                on_done(job.record)

        self._pool.submit(_work)
        return job.record

    def get(self, job_id: str) -> Optional[WorkflowResponse]:
        with self._lock:
            job = self._jobs.get(job_id)
        return job.record if job else None

    def list(self) -> List[WorkflowResponse]:
        with self._lock:
            return [job.record for job in reversed(self._jobs.values())]

    def _stop(self, jobs: List[_Job]) -> None:
        for job in jobs:
            job.stop.set()

        def _tell_the_others() -> None:
            _stop_screen_in_hub()
            for job in jobs:
                _cancel_device_tasks(job.record.workflow_id)

        if jobs:
            threading.Thread(target=_tell_the_others, daemon=True, name="stop-jobs").start()

    def stop(self, job_id: str) -> Optional[WorkflowResponse]:
        """Stops one job. Returns it, or None when there is no such job. A finished job stays as it is."""
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            return None
        if job.record.status in _ACTIVE:
            self._stop([job])
        return job.record

    def stop_all(self) -> List[WorkflowResponse]:
        """Stops everything that runs or waits. Marking is instant; queued device tasks are cancelled right after."""
        with self._lock:
            active = [j for j in self._jobs.values() if j.record.status in _ACTIVE and not j.stop.is_set()]
        self._stop(active)
        return [job.record for job in active]


jobs = JobRegistry()
