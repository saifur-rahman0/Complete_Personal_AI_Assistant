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

    with patch("mcp_hub.planner_tools.service_call", return_value=fake_rem) as mock_post:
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
        patch("decision_router.agents.supervisor_brain.supervisor_brain.register_mcp_workflow", return_value="wf_mock_1"),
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


def test_memory_agent_refuses_raw_imperative_instruction():
    from decision_router.agents.memory_agent import MemoryAgent, is_imperative_instruction

    raw_cmd = "Read the CV documents found for Saifur Rahman, extract personal and professional information, and save them into cognitive memory."
    assert is_imperative_instruction(raw_cmd) is True
    assert is_imperative_instruction("Remember that I prefer concise Banglish answers") is False

    hub = _mounted_hub()
    agent = MemoryAgent(mcp_client=hub, llm_fn=lambda _s, _u: None)
    with patch("mcp_hub.namespaces._http_post") as mock_post:
        out = agent.run(raw_cmd, correlation_id="corr-mem-guard")
    # Must NOT write the raw command sentence into long_term memory!
    mock_post.assert_not_called()
    assert "didn't save" in out["message"].lower()


def test_supervisor_compound_handoff_logs_bus_messages_and_passes_context():
    from decision_router.agents.supervisor_brain import SupervisorBrain

    brain = SupervisorBrain()
    calls = []

    class _StubAgent:
        def __init__(self, role):
            self.role = role

        def run(self, goal, *, context=None, correlation_id=None):
            calls.append((self.role, goal, context))
            if self.role == AgentRole.FILE_AGENT.value:
                return {"ok": True, "message": "Found CV: B.Sc in CSE, 3 years Python experience."}
            return {"ok": True, "message": "Saved extracted CV facts cleanly."}

    with (
        patch.object(brain, "register_mcp_workflow", return_value="wf_cmp_1"),
        patch("decision_router.agents.registry.get_specialist_agent", side_effect=lambda r: _StubAgent(r)),
    ):
        res = brain.coordinate_compound_goal(
            "Read the CV documents found for Saifur Rahman, extract personal info, and save into memory.",
            correlation_id="corr-cmp-1",
        )

    assert res["pipeline"] == [AgentRole.FILE_AGENT.value, AgentRole.MEMORY_AGENT.value]
    assert len(calls) == 2
    assert calls[1][2] is not None and "B.Sc in CSE" in calls[1][2]["previous_agent_output"]

    msgs = [m for m in agent_orchestrator.get_messages(limit=30) if m.get("correlation_id") == "corr-cmp-1"]
    assert any(m["from_role"] == AgentRole.SUPERVISOR.value and m["to_role"] == AgentRole.FILE_AGENT.value and m["kind"] == "handoff" for m in msgs)
    assert any(m["from_role"] == AgentRole.FILE_AGENT.value and m["to_role"] == AgentRole.SUPERVISOR.value and m["kind"] == "report" for m in msgs)
    assert any(m["from_role"] == AgentRole.SUPERVISOR.value and m["to_role"] == AgentRole.MEMORY_AGENT.value and m["kind"] == "handoff" for m in msgs)


def test_unified_db_persists_traces_messages_and_mcp_events(tmp_path):
    from decision_router.agents.orchestrator import AgentOrchestrator
    from mcp_core.protocol import MCPStreamEvent
    from mcp_hub.events import MCPEventHub

    db_file = tmp_path / "unified_test.db"

    orch1 = AgentOrchestrator(db_path=db_file)
    orch1.log_trace("file_agent", "thought", "Checking drive", "Testing DB persistence", correlation_id="cid-1")
    orch1.send_agent_message("supervisor", "file_agent", "Search E:\\", kind="handoff", correlation_id="cid-1")

    # Reload a brand-new orchestrator instance against the same SQLite DB
    orch2 = AgentOrchestrator(db_path=db_file)
    assert any(t["title"] == "Checking drive" for t in orch2.get_traces(limit=10))
    assert any(m["content"] == "Search E:\\" for m in orch2.get_messages(limit=10))

    ev1 = MCPEventHub(db_path=db_file)
    ev1.publish(MCPStreamEvent(event_type="tool_completed", namespace="memory", tool="remember_fact", correlation_id="cid-1"))
    ev2 = MCPEventHub(db_path=db_file)
    assert any(e["tool"] == "remember_fact" for e in ev2.recent(limit=10))


def test_mcp_server_extracts_meaningful_text_for_remember_fact():
    hub = _mounted_hub()
    with patch("mcp_hub.namespaces._http_post", return_value={"id": "m1", "content": "User lives in Dhaka", "tier": "long_term"}):
        res = hub.call_tool(
            "memory",
            "remember_fact",
            {"content": "User lives in Dhaka"},
            allowed_namespaces={"memory"},
        )
    assert res.ok is True
    assert "User lives in Dhaka" in res.text


def test_memory_agent_periodic_organize_via_mcp():
    from decision_router.agents.memory_agent import MemoryAgent

    hub = _mounted_hub()
    agent = MemoryAgent(mcp_client=hub, llm_fn=lambda _s, _u: None)
    fake_res = {
        "promoted_to_long_term": 2,
        "archived_count": 1,
        "deduplicated_count": 3,
        "expired_working_count": 1,
    }
    with patch("mcp_hub.namespaces._http_post", return_value=fake_res) as mock_post, patch(
        "decision_router.memory_curator.memory_curator.is_tidy_due", return_value=False
    ):
        out = agent.organize_memories(correlation_id="corr-memorg-1")
    assert out["ok"] is True
    assert mock_post.called
    assert "+2 promoted to LTM" in out["summary"]
    assert "3 merged" in out["summary"]
    traces = [t for t in agent_orchestrator.get_traces(limit=30) if t.get("correlation_id") == "corr-memorg-1"]
    assert any(t["title"] == "MCP memory.consolidate_memory" for t in traces)


def test_memory_agent_blocks_destructive_clear_and_inspects_cleanly():
    from decision_router.agents.memory_agent import MemoryAgent, is_memory_inspection_request

    hub = _mounted_hub()
    called_tools = []
    agent = MemoryAgent(mcp_client=hub, llm_fn=lambda _s, _u: None)

    def _spy_post(base_url, path, body, **kwargs):
        called_tools.append(path)
        return {"working": [{"content": "Should not be called"}]}

    with patch("mcp_hub.namespaces._http_post", side_effect=_spy_post):
        out = agent.run(
            "Clear all stored memories and reset user profile data.",
            correlation_id="corr-clear-guard",
        )
    assert out["ok"] is False
    assert out.get("needs_confirmation") is True
    assert "Memory & Knowledge" in out["message"]
    assert called_tools == []  # Never misrouted to recall_memory!

    assert is_memory_inspection_request("তোমার মেমোরিতে কি কি আছে?") is True
    with patch(
        "mcp_hub.namespaces._http_get",
        return_value={
            "counts": {"long_term": 2, "short_term": 1, "working": 0, "archival": 0},
            "documents": {
                "long_term": "Name: Saifur Rahman\nPrefers Banglish",
                "short_term": "Developing Jarvis",
                "working": "",
                "archival": "",
            },
        },
    ):
        plan = agent._fallback_plan("তোমার মেমোরিতে কি কি আছে?", agent.discover_tools())
        assert plan is not None and plan["tool"] == "get_tier_documents"
        inspect_out = agent.run("তোমার মেমোরিতে কি কি আছে?", correlation_id="corr-inspect-mem")
    assert inspect_out["ok"] is True
    assert "Memory overview" in inspect_out["message"]
    assert "Saifur Rahman" in inspect_out["message"]
    assert not inspect_out["message"].strip().startswith("{")


def test_mcp_server_formats_recall_dict_human_readably():
    from mcp_core.server import _format_tool_output_text

    recall_payload = {
        "working": [{"id": "w1", "content": "Developing Jarvis assistant"}],
        "long_term": [{"id": "l1", "content": "Prefers Banglish replies"}],
        "short_term": [],
        "archival": [],
    }
    text = _format_tool_output_text(recall_payload)
    assert not text.strip().startswith("{")
    assert "Long-Term (1): Prefers Banglish replies" in text
    assert "Working (1): Developing Jarvis assistant" in text


def test_gateway_skips_raw_json_agent_completed_messages():
    from gateway.api.routes.agents import _is_raw_json_blob

    assert _is_raw_json_blob('{"working": [{"id": "1"}]}') is True
    assert _is_raw_json_blob('  [{"a": 1}]  ') is True
    assert _is_raw_json_blob("Memory overview — Long-Term: 2, Short-Term: 1.") is False


def test_detect_missed_live_action_catches_roleplay_lies():
    from decision_router.voice.live_relay import detect_missed_live_action

    # 1. Clear-memory lie without tool call
    res1 = detect_missed_live_action(
        "আমার সব মেমোরি ডিলিট করে দাও।",
        "আমি এখনই আমার সব মেমোরি রিসেট করে দিচ্ছি যাতে তুমি ফ্রেশ শুরু করতে পারো।",
        turn_called_tool=False,
    )
    assert res1 is not None and res1["kind"] == "clear_memory_lie"

    # 2. Research delegation promise without tool call
    res2 = detect_missed_live_action(
        "বাংলাদেশে ব্যাংকের অবস্থান ডিটেইলসে নোট আকারে সেভ করে রাখো।",
        "এই কাজটার জন্য আমি রিসার্চ এজেন্টকে কাজে লাগিয়ে দিচ্ছি। তারা বিস্তারিত তথ্য খুঁজে নোট তৈরি করে ফেলবে।",
        turn_called_tool=False,
    )
    assert res2 is not None and res2["kind"] == "delegate" and res2["role"] == "research_agent"

    # 3. Follow-up status check without tool call
    res3 = detect_missed_live_action(
        "রিসার্চ কি শেষ হইছে?",
        "আমি খেয়াল রাখছি, কাজটা শেষ হওয়া মাত্রই জানিয়ে দেব।",
        turn_called_tool=False,
    )
    assert res3 is not None and res3["kind"] == "status_check"

    # 4. Never triggers when Gemini actually called a tool!
    assert detect_missed_live_action("রিসার্চ কি শেষ হইছে?", "চলছে", turn_called_tool=True) is None


def test_consolidate_does_not_promote_non_durable_stm_to_ltm(tmp_path):
    from automation_service.domain.memory_store import ContextualMemoryStore
    from automation_service.repository.sqlite_memory import SqliteMemoryRepository
    from contracts.memory.models import (
        MemoryCategory,
        MemoryConsolidateRequest,
        MemoryEntryCreate,
        MemoryTier,
    )

    repo = SqliteMemoryRepository(db_path=str(tmp_path / "gate_consolidate.db"))
    store = ContextualMemoryStore(repo=repo)
    noisy = store.store_memory(
        MemoryEntryCreate(
            content="User requested to open Notepad",
            category=MemoryCategory.CONTEXT,
            tier=MemoryTier.SHORT_TERM,
            importance=0.9,
            confidence=0.95,
            source="auto_learned",
        )
    )
    durable = store.store_memory(
        MemoryEntryCreate(
            content="User prefers concise Banglish replies during coding.",
            category=MemoryCategory.PREFERENCE,
            tier=MemoryTier.SHORT_TERM,
            importance=0.9,
            confidence=0.95,
            source="auto_learned",
        )
    )
    res = store.consolidate(MemoryConsolidateRequest(stm_promotion_threshold=1))
    assert res.promoted_to_long_term == 1
    assert repo.get(noisy.id).tier == MemoryTier.SHORT_TERM
    assert repo.get(durable.id).tier == MemoryTier.LONG_TERM


def test_noise_is_no_lasting_fact_and_bangla_compound_detection():
    from automation_service.domain.memory_budget import is_durable_fact
    from decision_router.agents.supervisor_brain import SupervisorBrain

    assert is_durable_fact("User asked if the research is finished in Bengali.")[0] is False
    assert is_durable_fact("User is feeling impatient about agent progress.")[0] is False
    assert is_durable_fact("User builds a FastAPI microservice for bank data.")[0] is True

    pipeline = SupervisorBrain.detect_compound_pipeline(
        "বাংলাদেশে ব্যাংকের অবস্থান নিয়ে ওয়েব রিসার্চ করে নোট আকারে সেভ করে রাখো"
    )
    assert "research_agent" in pipeline
    assert "memory_agent" in pipeline


def test_missed_live_action_ignores_complaints_and_honest_status():
    from decision_router.voice.live_relay import detect_missed_live_action

    # Complaint mentioning "ওয়েব রিসার্চ" MUST NOT re-spawn research_agent!
    assert detect_missed_live_action(
        "আবার আমি দেখতেছি যে তুমি ওয়েব রিসার্চও করছো যে সার্চ দিছো সাইফুর রহমান গিটহাব দিয়া। এগুলো কেন?",
        "আমি সত্যিই দুঃখিত, কোনো ওয়েব সার্চ করিনি।",
        turn_called_tool=False,
    ) is None

    # Already-honest "no background work running" reply MUST NOT trigger duplicate status_check!
    assert detect_missed_live_action(
        "কতদূর আগাইলে? শেষ হইছে?",
        "কোনো ব্যাকগ্রাউন্ড কাজ তো এখন চলছে না।",
        turn_called_tool=False,
    ) is None


def test_mcp_server_formats_search_indexed_files_cleanly():
    from mcp_core.server import _format_tool_output_text

    payload = {
        "query": "github",
        "results": [
            {
                "file": {
                    "file_name": "Saifur_CV.pdf",
                    "file_path": r"E:\Documents\Saifur_CV.pdf",
                },
                "matched_chunk": "GitHub: https://github.com/saifurrahman",
            }
        ],
    }
    text = _format_tool_output_text(payload)
    assert not text.strip().startswith("{")
    assert "Saifur_CV.pdf" in text
    assert "https://github.com/saifurrahman" in text


def test_web_research_skips_ollama_by_default_and_uses_gemini():
    from web_research.config import settings as wr_settings
    from web_research.synthesizer import ResearchSynthesizer
    from contracts.research.models import WebSourceResult

    assert wr_settings.USE_OLLAMA is False
    synth = ResearchSynthesizer()
    src = [
        WebSourceResult(
            url="https://example.com",
            title="Test",
            status="success",
            content_markdown="Bangladesh Bank overview text.",
        )
    ]
    with (
        patch.object(synth, "_call_gemini_synthesis", return_value=("Cloud summary", ["Point 1"])),
        patch.object(synth, "_call_ollama_synthesis") as mock_ollama,
    ):
        report = synth.synthesize_report("Bangladesh Bank", src)
    assert report.summary == "Cloud summary"
    mock_ollama.assert_not_called()
