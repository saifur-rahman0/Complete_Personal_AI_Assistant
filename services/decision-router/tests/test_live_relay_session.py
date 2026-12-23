"""Voice relay behaviour across dropped connections, slow tools, and promises made without a tool call."""

import asyncio
import json
import time

import pytest

from decision_router.voice import live_relay
from decision_router.voice.live_workflows import LiveWorkflowRegistry


class FakeUpstream:
    """Stands in for one Gemini Live connection."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.closed = False
        self.close_code = None
        self._events: asyncio.Queue = asyncio.Queue()

    def push(self, event: dict) -> None:
        self._events.put_nowait(event)

    def drop(self, code: int = 1011) -> None:
        self.close_code = code
        self._events.put_nowait(None)

    async def send_str(self, raw: str) -> None:
        self.sent.append(json.loads(raw))

    async def close(self) -> None:
        self.closed = True

    def exception(self):
        return None

    def __aiter__(self):
        return self

    async def __anext__(self):
        event = await self._events.get()
        if event is None:
            raise StopAsyncIteration
        return live_relay.aiohttp.WSMessage(live_relay.aiohttp.WSMsgType.TEXT, json.dumps(event), None)

    def user_turns(self) -> list[str]:
        return [m["clientContent"]["turns"][0]["parts"][0]["text"] for m in self.sent if "clientContent" in m]


class FakeClient:
    def __init__(self) -> None:
        self.events: list[dict] = []
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.gone = False

    async def accept(self) -> None: ...

    async def send_json(self, payload: dict) -> None:
        if self.gone:
            raise RuntimeError("client disconnected")
        self.events.append(payload)

    async def send_bytes(self, data: bytes) -> None:
        self.events.append({"type": "audio", "size": len(data)})

    async def receive(self) -> dict:
        return await self.inbox.get()

    async def close(self, code: int = 1000) -> None:
        self.gone = True

    def types(self) -> list[str]:
        return [e["type"] for e in self.events]


async def _until(condition, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition was not reached in time"
        await asyncio.sleep(0.01)


@pytest.fixture
def registry(monkeypatch) -> LiveWorkflowRegistry:
    fresh = LiveWorkflowRegistry()
    monkeypatch.setattr(live_relay, "live_workflow_registry", fresh)
    monkeypatch.setattr(live_relay.memory_coordinator, "recall_for_prompt", lambda *a, **k: "")
    monkeypatch.setattr(live_relay.memory_coordinator, "schedule_learning", lambda **k: None)
    return fresh


def _run(monkeypatch, scenario) -> None:
    """Runs a scenario against the relay with scripted upstream connections."""

    async def main() -> None:
        upstreams: list[FakeUpstream] = []
        calls: list[dict] = []

        async def connect(_session, **kwargs):
            calls.append(kwargs)
            upstreams.append(FakeUpstream())
            return upstreams[-1], "fake-live"

        monkeypatch.setattr(live_relay, "_connect_gemini_live", connect)
        client = FakeClient()
        relay = asyncio.create_task(live_relay.relay_live_voice_session(client, dispatch_fn=lambda req: None))
        await _until(lambda: "ready" in client.types())
        try:
            await scenario(client, upstreams, calls)
        finally:
            client.gone = True
            client.inbox.put_nowait({"type": "websocket.disconnect"})
            await asyncio.wait_for(relay, timeout=5)

    asyncio.run(main())


def _turn(upstream: FakeUpstream, *, user: str = "", assistant: str = "") -> None:
    if user:
        upstream.push({"serverContent": {"inputTranscription": {"text": user}}})
    if assistant:
        upstream.push({"serverContent": {"outputTranscription": {"text": assistant}}})
    upstream.push({"serverContent": {"turnComplete": True}})


def test_connection_limit_resumes_the_same_conversation(monkeypatch, registry):
    async def scenario(client, upstreams, calls):
        upstreams[0].push({"sessionResumptionUpdate": {"newHandle": "h1", "resumable": True}})
        upstreams[0].push({"goAway": {"timeLeft": "5s"}})
        await _until(lambda: len(upstreams) == 2 and upstreams[0].closed)
        assert calls[1]["resume_handle"] == "h1"

        client.inbox.put_nowait({"type": "websocket.receive", "bytes": b"\x00\x10" * 320})
        await _until(lambda: any("realtimeInput" in m for m in upstreams[1].sent))
        assert not client.gone and "error" not in client.types()

    _run(monkeypatch, scenario)


def test_reply_cut_off_by_a_drop_is_closed_and_session_continues(monkeypatch, registry):
    async def scenario(client, upstreams, calls):
        upstreams[0].push({"serverContent": {"outputTranscription": {"text": "আরে, সরি! নেটওয়ার্কের"}}})
        upstreams[0].drop()
        await _until(lambda: len(upstreams) == 2)
        assert "turn_complete" in client.types()
        assert calls[1]["resume_handle"] is None
        assert "নেটওয়ার্কের" in calls[1]["memory_context"]

    _run(monkeypatch, scenario)


def test_relay_gives_up_when_the_connection_keeps_dropping(monkeypatch, registry):
    async def scenario(client, upstreams, calls):
        for i in range(live_relay._MAX_RECONNECTS_PER_MINUTE + 1):
            await _until(lambda: len(upstreams) == i + 1)
            upstreams[i].drop()
        await _until(lambda: "error" in client.types())
        assert len(upstreams) == live_relay._MAX_RECONNECTS_PER_MINUTE + 1

    _run(monkeypatch, scenario)


def test_slow_tool_does_not_hold_back_speech(monkeypatch, registry):
    def slow_search(*_a, **_k):
        time.sleep(0.6)
        return [{"content": "The project is an assistant"}]  # with no hit the relay would ask the real memory service

    monkeypatch.setattr(live_relay.memory_coordinator, "search_memory_sync", slow_search)

    async def scenario(client, upstreams, calls):
        upstreams[0].push({"toolCall": {"functionCalls": [{"id": "1", "name": "recall_memory", "args": {"query": "project"}}]}})
        upstreams[0].push({"serverContent": {"outputTranscription": {"text": "এক সেকেন্ড"}}})
        await _until(lambda: "output_transcript" in client.types(), timeout=0.4)
        assert not any("toolResponse" in m for m in upstreams[0].sent)
        await _until(lambda: any("toolResponse" in m for m in upstreams[0].sent))

    _run(monkeypatch, scenario)


def test_crashing_tool_still_answers_the_model(monkeypatch, registry):
    def broken(*_a, **_k):
        raise RuntimeError("memory service is down")

    monkeypatch.setattr(live_relay.memory_coordinator, "search_memory_sync", broken)

    async def scenario(client, upstreams, calls):
        upstreams[0].push({"toolCall": {"functionCalls": [{"id": "1", "name": "recall_memory", "args": {"query": "x"}}]}})
        await _until(lambda: any("toolResponse" in m for m in upstreams[0].sent))
        reply = next(m for m in upstreams[0].sent if "toolResponse" in m)["toolResponse"]["functionResponses"][0]
        assert reply["id"] == "1" and reply["response"]["ok"] is False

    _run(monkeypatch, scenario)


def test_promise_without_tool_asks_the_model_and_never_guesses_a_goal(monkeypatch, registry):
    promise = "আমি রিসার্চ এজেন্টকে কাজে লাগিয়ে দিচ্ছি।"

    async def scenario(client, upstreams, calls):
        _turn(upstreams[0], assistant=promise)
        await _until(lambda: len(upstreams[0].user_turns()) == 1)
        assert "delegate_to_agent" in upstreams[0].user_turns()[0]
        assert registry.recent() == []

        _turn(upstreams[0], assistant=promise)
        await _until(lambda: "action_result" in client.types())
        assert len(upstreams[0].user_turns()) == 1
        assert registry.recent() == []

    _run(monkeypatch, scenario)


def test_mentioning_work_that_is_already_running_starts_nothing(monkeypatch, registry):
    registry.start("wf_1", "research_agent", "List GitHub repositories")

    async def scenario(client, upstreams, calls):
        _turn(upstreams[0], user="তাড়াতাড়ি বলো", assistant="রিসার্চ এজেন্টকে কাজে লাগিয়ে দিচ্ছি")
        await _until(lambda: "turn_complete" in client.types())
        assert upstreams[0].user_turns() == []
        assert len(registry.recent()) == 1

    _run(monkeypatch, scenario)


def test_job_finished_after_the_user_left_is_told_in_the_next_session(monkeypatch, registry):
    from decision_router.agents.orchestrator import agent_orchestrator
    from decision_router.agents.supervisor_brain import supervisor_brain

    monkeypatch.setattr(agent_orchestrator, "push_gateway_event", lambda *a, **k: None)

    def slow_job(role, goal, correlation_id=None):
        time.sleep(0.4)
        return {"ok": True, "message": "Found 12 repositories"}

    monkeypatch.setattr(supervisor_brain, "run_mcp_specialist", slow_job)

    async def main() -> None:
        async def connect(_session, **_kwargs):
            upstreams.append(FakeUpstream())
            return upstreams[-1], "fake-live"

        upstreams: list[FakeUpstream] = []
        monkeypatch.setattr(live_relay, "_connect_gemini_live", connect)
        client = FakeClient()
        relay = asyncio.create_task(live_relay.relay_live_voice_session(client, dispatch_fn=lambda req: None))
        await _until(lambda: "ready" in client.types())
        upstreams[0].push({"toolCall": {"functionCalls": [{
            "id": "1", "name": "delegate_to_agent", "args": {"agent_role": "research_agent", "goal": "List repositories"},
        }]}})
        await _until(lambda: registry.has_running())
        client.gone = True
        client.inbox.put_nowait({"type": "websocket.disconnect"})
        await asyncio.wait_for(relay, timeout=5)
        await _until(lambda: not registry.has_running())

    asyncio.run(main())
    assert registry.recent()[0]["status"] == "completed"
    assert "Found 12 repositories" in registry.context_block()
    registry.mark_delivered(registry.recent()[0]["id"])
    assert registry.context_block() == ""


def test_setup_asks_for_long_sessions():
    setup = live_relay.build_live_setup_payload(model_name="m", resume_handle="abc")["setup"]
    assert setup["sessionResumption"] == {"handle": "abc"}
    assert setup["contextWindowCompression"] == {"slidingWindow": {}}
    assert live_relay.build_live_setup_payload(model_name="m")["setup"]["sessionResumption"] == {}


def test_job_result_waits_for_the_current_sentence_to_end(monkeypatch, registry):
    from decision_router.agents.orchestrator import agent_orchestrator
    from decision_router.agents.supervisor_brain import supervisor_brain

    monkeypatch.setattr(agent_orchestrator, "push_gateway_event", lambda *a, **k: None)
    monkeypatch.setattr(supervisor_brain, "run_mcp_specialist", lambda *a, **k: {"ok": True, "message": "Found 12 repositories"})

    async def scenario(client, upstreams, calls):
        upstreams[0].push({"serverContent": {"outputTranscription": {"text": "আমি খুঁজে দেখছি"}}})
        upstreams[0].push({"toolCall": {"functionCalls": [{
            "id": "1", "name": "delegate_to_agent", "args": {"agent_role": "research_agent", "goal": "List repositories"},
        }]}})
        await _until(lambda: "task_completed" in client.types())
        await asyncio.sleep(0.3)
        assert upstreams[0].user_turns() == []
        upstreams[0].push({"serverContent": {"turnComplete": True}})
        await _until(lambda: any("Found 12 repositories" in t for t in upstreams[0].user_turns()))

    _run(monkeypatch, scenario)
