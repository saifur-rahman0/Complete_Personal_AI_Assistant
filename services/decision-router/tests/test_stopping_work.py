""""Stop" ends the work of every agent, and MCP workflows are real work that can be stopped too."""

import asyncio
import threading
import time

import pytest
from fastapi.testclient import TestClient

from contracts.router.models import RouteRequest
from contracts.workflows import WorkflowStatus
from decision_router import jobs as jobs_module
from decision_router.agents import workflows
from decision_router.agents.base_agent import BaseSpecialistAgent
from decision_router.agents.orchestrator import agent_orchestrator
from decision_router.agents.supervisor_brain import supervisor_brain
from decision_router.api.routes import route
from decision_router.jobs import JobRegistry, TooManyJobs, check_stopped, current_job_id, in_this_job
from decision_router.main import app
from decision_router.voice import live_relay
from mcp_core import ToolCallResult, ToolDefinition
from test_live_relay_session import _run, _turn, _until, registry  # noqa: F401


@pytest.fixture
def told(monkeypatch) -> list:
    """What the task service and the hub are told."""
    seen: list = []
    monkeypatch.setattr(jobs_module, "_cancel_device_tasks", seen.append)
    monkeypatch.setattr(jobs_module, "_stop_screen_in_hub", lambda: seen.append("hub"))
    return seen


@pytest.fixture
def jobs(monkeypatch, told) -> JobRegistry:
    fresh = JobRegistry()
    for module in (live_relay, workflows, route):
        monkeypatch.setattr(module, "jobs", fresh)
    monkeypatch.setattr("decision_router.api.routes.workflows.jobs", fresh)
    return fresh


def _wait(condition, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition was not reached in time"
        time.sleep(0.01)


class _SlowAgent(BaseSpecialistAgent):
    """Wants to call a tool again and again. Stop comes while it is busy with the first one."""

    role = "file_agent"
    allowed_namespaces = {"filesystem"}

    def __init__(self) -> None:
        self.busy, self.go_on = threading.Event(), threading.Event()
        self.calls: list = []
        outer = self

        class _Hub:
            def call_tool(self, _namespace, tool, _arguments, **kwargs):
                outer.calls.append((tool, kwargs["correlation_id"]))
                outer.busy.set()
                assert outer.go_on.wait(5)
                return ToolCallResult(ok=True, namespace="filesystem", tool=tool, text="copied")

        plan = '{"action": "call_tool", "namespace": "filesystem", "tool": "copy_files", "arguments": {}}'
        super().__init__(mcp_client=_Hub(), llm_fn=lambda _s, _u: plan)

    def discover_tools(self, *, correlation_id=None):
        return [ToolDefinition(name="copy_files", namespace="filesystem", description="copy")]


@pytest.fixture
def agent(monkeypatch) -> _SlowAgent:
    slow = _SlowAgent()
    monkeypatch.setattr("decision_router.agents.registry.get_specialist_agent", lambda _role: slow)
    yield slow
    slow.go_on.set()


def test_a_stopped_agent_takes_no_further_step(jobs, told, agent):
    record = workflows.start_workflow(workflows.WorkflowStartRequest(agent_role="file_agent", goal="copy my photos"))
    assert agent.busy.wait(5)
    assert jobs.get(record.workflow_id).status == WorkflowStatus.RUNNING

    assert [j.workflow_id for j in jobs.stop_all()] == [record.workflow_id]
    agent.go_on.set()
    _wait(lambda: jobs.get(record.workflow_id).status == WorkflowStatus.CANCELLED)
    assert agent.calls == [("copy_files", record.workflow_id)]
    _wait(lambda: set(told) == {"hub", record.workflow_id})
    assert not agent_orchestrator.is_working("file_agent")
    assert jobs.stop_all() == []


def test_a_job_stopped_while_it_waits_never_starts(jobs):
    release, ran = threading.Event(), []

    def block():
        release.wait(5)
        return {"ok": True}

    for n in range(jobs_module._WORKERS):
        jobs.submit(f"busy{n}", "file_agent", "g", block)
    jobs.submit("late", "file_agent", "g", lambda: ran.append(1) or {"ok": True})
    jobs.stop("late")
    release.set()
    _wait(lambda: jobs.get("late").status == WorkflowStatus.CANCELLED)
    assert ran == [] and jobs.get("busy0").status == WorkflowStatus.COMPLETED
    assert jobs.stop("nothing") is None


def test_outcomes_are_reported_as_they_are(jobs):
    assert jobs.run("good", "a", "g", lambda: {"ok": True, "message": "Found 3"})["ok"]
    jobs.run("half", "a", "g", lambda: {"ok": False, "message": "Waits for approval"})
    with pytest.raises(ValueError):
        jobs.run("bad", "a", "g", lambda: int("x"))
    assert [(jobs.get(i).status.value) for i in ("good", "half", "bad")] == ["completed", "needs_follow_up", "failed"]
    assert jobs.stop("good").status == WorkflowStatus.COMPLETED


def test_work_in_other_threads_belongs_to_the_job(jobs):
    from concurrent.futures import ThreadPoolExecutor

    def work():
        with ThreadPoolExecutor(1) as pool:
            return {"ok": True, "message": pool.submit(in_this_job(current_job_id)).result()}

    assert jobs.run("j1", "a", "g", work)["message"] == "j1"
    assert current_job_id() is None
    check_stopped()  # outside of a job there is nothing to stop


def test_too_many_jobs_are_refused(jobs):
    release = threading.Event()
    for n in range(jobs_module._MAX_ACTIVE):
        jobs.submit(f"j{n}", "a", "g", lambda: release.wait(5) and {"ok": True})
    with pytest.raises(TooManyJobs):
        jobs.submit("more", "a", "g", dict)
    release.set()


def test_a_compound_job_stops_between_two_agents(jobs, monkeypatch):
    started = []

    class _Agent:
        def __init__(self, role):
            self.role = role

        def run(self, _goal, *, context=None, correlation_id=None):
            started.append(self.role)
            jobs.stop(correlation_id)
            return {"ok": True, "message": "Found the CV"}

    monkeypatch.setattr("decision_router.agents.registry.get_specialist_agent", _Agent)
    goal = "Read the CV documents and save into memory"
    out = jobs.run("c1", "supervisor", goal, lambda: supervisor_brain.coordinate_compound_goal(goal, correlation_id="c1"))
    assert started == ["file_agent"] and out["status"] == "cancelled"
    assert not agent_orchestrator.is_working("supervisor")


def test_the_workflow_api(jobs, monkeypatch):
    seen = {}

    def specialist(role, goal, *, context=None, correlation_id=None):
        seen.update(role=role, goal=goal, context=context, job=current_job_id())
        return {"ok": True, "message": "Found 2 PDFs"}

    monkeypatch.setattr(supervisor_brain, "run_mcp_specialist", specialist)
    client = TestClient(app)
    base = "/api/v1/router/workflows"
    started = client.post(base, json={"agent_role": "file_agent", "goal": "find pdfs", "context": {"drive": "E"}})
    assert started.status_code == 202
    wf_id = started.json()["workflow_id"]
    _wait(lambda: client.get(f"{base}/{wf_id}").json()["status"] == "completed")
    assert client.get(f"{base}/{wf_id}").json()["message"] == "Found 2 PDFs"
    assert seen == {"role": "file_agent", "goal": "find pdfs", "context": {"drive": "E"}, "job": wf_id}
    assert [w["workflow_id"] for w in client.get(base).json()["items"]] == [wf_id]

    assert client.post(base, json={"agent_role": "cook", "goal": "make tea"}).status_code == 422
    assert client.get(f"{base}/nope").status_code == client.post(f"{base}/nope/cancel").status_code == 404
    assert client.post(f"{base}/stop-all").json() == {"items": []}


def test_typing_stop_in_the_chat_stops_the_jobs(jobs, agent, monkeypatch):
    monkeypatch.setattr(route, "classify_prompt", lambda _req: pytest.fail("a stop needs no language model"))
    workflows.start_workflow(workflows.WorkflowStartRequest(agent_role="file_agent", goal="copy my photos"))
    assert agent.busy.wait(5)
    res = route._dispatch_prompt_inner(RouteRequest(prompt="থামো"))
    assert "Stopped 1" in res.message and "copy my photos" in res.message
    assert route._stop_background_work("stop") is None  # nothing left, so the sentence is handled as usual
    assert route._stop_background_work("stop the music") is None


def _delegate(upstream) -> None:
    upstream.push({"toolCall": {"functionCalls": [{
        "id": "1", "name": "delegate_to_agent", "args": {"agent_role": "file_agent", "goal": "Copy my photos"},
    }]}})


@pytest.mark.parametrize("pieces", [["থামো"], ["থা", "মো"], [" Stop."]])
def test_saying_stop_ends_delegated_work(monkeypatch, registry, jobs, agent, pieces):  # noqa: F811
    async def scenario(client, upstreams, calls):
        _delegate(upstreams[0])
        await _until(agent.busy.is_set)
        for piece in pieces:
            upstreams[0].push({"serverContent": {"inputTranscription": {"text": piece}}})
        await _until(lambda: "panic_stopped" in client.types())
        await _until(lambda: "task_completed" in client.types())
        agent.go_on.set()
        await _until(lambda: jobs.list()[0].status == WorkflowStatus.CANCELLED)
        assert "1 background job" in next(e for e in client.events if e["type"] == "panic_stopped")["label"]
        assert registry.recent()[0]["status"] == "cancelled" and len(agent.calls) == 1

    _run(monkeypatch, scenario)
    live_relay._clear_emergency_stop()


@pytest.mark.parametrize("pieces", [["Stop", " the music"], ["Don't", " stop"]])
def test_a_longer_sentence_with_stop_in_it_leaves_the_jobs_alone(monkeypatch, registry, jobs, agent, pieces):  # noqa: F811
    monkeypatch.setattr(live_relay, "_STOP_PAUSE_S", 0.2)

    async def scenario(client, upstreams, calls):
        _delegate(upstreams[0])
        await _until(agent.busy.is_set)
        for piece in pieces:
            upstreams[0].push({"serverContent": {"inputTranscription": {"text": piece}}})
        await asyncio.sleep(0.5)
        assert "panic_stopped" not in client.types()
        assert jobs.list()[0].status == WorkflowStatus.RUNNING
        jobs.stop_all()
        agent.go_on.set()

    _run(monkeypatch, scenario)
    live_relay._clear_emergency_stop()


def test_the_stop_button_ends_delegated_work(monkeypatch, registry, jobs, agent):  # noqa: F811
    async def scenario(client, upstreams, calls):
        _delegate(upstreams[0])
        await _until(agent.busy.is_set)
        client.inbox.put_nowait({"type": "websocket.receive", "text": '{"type": "stop"}'})
        await _until(lambda: registry.recent()[0]["status"] == "cancelled")
        agent.go_on.set()
        await _until(lambda: jobs.list()[0].status == WorkflowStatus.CANCELLED)

    _run(monkeypatch, scenario)
    live_relay._clear_emergency_stop()
