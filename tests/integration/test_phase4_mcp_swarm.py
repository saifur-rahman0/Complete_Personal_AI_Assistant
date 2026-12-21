"""Gate 4 E2E tests: MCP-scoped specialist agents, taint stripping & non-blocking Live delegation."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import aiohttp
from fastapi.testclient import TestClient

from contracts.execution import TaintLevel
from contracts.tasks.models import AgentRole
from decision_router.agents.desktop_agent import DesktopAgent
from decision_router.agents.orchestrator import agent_orchestrator
from decision_router.agents.registry import build_specialists
from decision_router.agents.task_reminder_agent import TaskReminderAgent
from decision_router.agents.web_research_agent import WebResearchAgent
from decision_router.main import create_app
from mcp_core import MCPClientHub
from mcp_hub.main import NAMESPACES


def _mounted_hub() -> MCPClientHub:
    hub = MCPClientHub()
    for srv in NAMESPACES.values():
        hub.mount_local(srv)
    return hub


def test_all_five_specialists_enforce_strict_mcp_namespace_isolation():
    hub = _mounted_hub()
    specs = build_specialists(mcp_client=hub)
    assert set(specs.keys()) == {
        AgentRole.FILE_AGENT.value,
        AgentRole.DESKTOP_AGENT.value,
        AgentRole.SCHEDULER_AGENT.value,
        AgentRole.RESEARCH_AGENT.value,
        AgentRole.MEMORY_AGENT.value,
    }

    # DesktopAgent cannot call filesystem
    res = specs[AgentRole.DESKTOP_AGENT.value].call_mcp_tool("filesystem", "list_directory", {"directory_path": "D:\\"})
    assert res.ok is False
    assert "Access denied" in (res.error or "")

    # FileAgent cannot call tasks
    res2 = specs[AgentRole.FILE_AGENT.value].call_mcp_tool("tasks", "list_reminders", {})
    assert res2.ok is False
    assert "Access denied" in (res2.error or "")


def test_task_reminder_agent_creates_real_reminder_and_logs_brain_traces():
    hub = _mounted_hub()
    agent = TaskReminderAgent(mcp_client=hub, llm_fn=lambda _s, _u: None)
    fake_rem = {"id": "rem-42", "title": "Drink water", "status": "pending", "trigger_at": "2026-12-21T15:00:00+00:00"}

    with patch("mcp_hub.namespaces._http_post", return_value=fake_rem) as mock_post:
        out = agent.run("Remind me in 10 minutes to drink water", correlation_id="corr-rem-42")

    assert out["ok"] is True
    assert mock_post.called
    traces = [t for t in agent_orchestrator.get_traces(limit=60) if t.get("correlation_id") == "corr-rem-42"]
    assert any(t["agent_role"] == AgentRole.SCHEDULER_AGENT.value and t["kind"] == "tool_call" for t in traces)
    assert any(t["agent_role"] == AgentRole.SCHEDULER_AGENT.value and t["kind"] == "tool_result" for t in traces)


def test_desktop_agent_launches_chrome_via_mcp_desktop():
    hub = _mounted_hub()
    agent = DesktopAgent(mcp_client=hub, llm_fn=lambda _s, _u: None)
    with patch("mcp_hub.namespaces._enqueue_and_wait", return_value={"id": "t-chrome", "status": "completed", "result_summary": "Launched chrome"}) as mock_eq:
        out = agent.run("Open Chrome", correlation_id="corr-chrome-1")
    assert out["ok"] is True
    assert mock_eq.call_args[0][2] == "app_launch"
    assert mock_eq.call_args[0][3]["app_name"] == "chrome"


def test_web_research_agent_taint_blocks_privileged_tools():
    hub = _mounted_hub()
    agent = WebResearchAgent(mcp_client=hub, llm_fn=lambda _s, _u: None)
    with patch("mcp_hub.namespaces._http_post", return_value={"summary": "Clean web answer", "prompt_safe_summary": "<untrusted_content>...</untrusted_content>"}):
        out = agent.run("FastAPI SSE streaming", correlation_id="corr-web-1")
    assert out["taint_level"] == TaintLevel.UNTRUSTED.value

    # Privileged tool must be blocked once taint is UNTRUSTED
    blocked = agent.call_mcp_tool(
        "desktop",
        "app_close",
        {"app_name": "notepad"},
        turn_taint=TaintLevel.UNTRUSTED,
        correlation_id="corr-web-1",
    )
    assert blocked.ok is False


def test_live_relay_non_blocking_delegate_to_agent():
    client = TestClient(create_app())

    class _FakeSpecialist:
        def run(self, goal: str, *, correlation_id=None):
            return {"ok": True, "message": f"Completed background work: {goal}", "correlation_id": correlation_id}

    class _FakeGeminiWs:
        def __init__(self):
            self.closed = False
            self.sent = []
            self._msgs = [
                SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({
                        "toolCall": {
                            "functionCalls": [
                                {
                                    "id": "del-1",
                                    "name": "delegate_to_agent",
                                    "args": {"agent_role": "research_agent", "goal": "Compare FastAPI vs Litestar"},
                                }
                            ]
                        }
                    }),
                ),
            ]

        async def send_str(self, payload: str):
            self.sent.append(json.loads(payload))

        async def close(self):
            self.closed = True

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self._msgs:
                # Yield control briefly so the background task pushes completion before stream ends
                await asyncio.sleep(0.15)
                raise StopAsyncIteration
            return self._msgs.pop(0)

    fake_ws = _FakeGeminiWs()
    with (
        patch("decision_router.voice.live_relay._connect_gemini_live", new=AsyncMock(return_value=(fake_ws, "gemini-4-live"))),
        patch("decision_router.agents.registry.get_specialist_agent", return_value=_FakeSpecialist()),
        patch("decision_router.agents.orchestrator.agent_orchestrator.push_gateway_event"),
    ):
        with client.websocket_connect("/api/v1/router/voice/ws/live") as ws:
            assert ws.receive_json()["type"] == "ready"
            ev1 = ws.receive_json()
            ev2 = ws.receive_json()

    types = {ev1["type"], ev2["type"]}
    assert "agent_update" in types
    assert "task_completed" in types
    tool_frames = [f for f in fake_ws.sent if "toolResponse" in f]
    assert len(tool_frames) == 1
    del_resp = tool_frames[0]["toolResponse"]["functionResponses"][0]["response"]
    assert del_resp["status"] == "running"
    assert del_resp["workflow_id"].startswith("wf_")
