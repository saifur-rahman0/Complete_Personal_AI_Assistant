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

    # Telling the app takes a moment, and the loop ends meanwhile. That must not turn the finished job into a cancelled one.
    monkeypatch.setattr(agent_orchestrator, "push_gateway_event", lambda *a, **k: time.sleep(0.3))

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


def test_quick_calls_are_answered_together_and_never_done_twice(monkeypatch, registry):
    done = []

    def notes(args):
        time.sleep(0.15)
        done.append(args["operation"])
        return {"ok": True, "message": "ok"}

    monkeypatch.setattr(live_relay, "run_notes", notes)
    heard = []
    monkeypatch.setattr(live_relay, "run_planner", lambda args, said="": heard.append(said) or {"ok": True, "message": "Reminder set"})

    async def scenario(client, upstreams, calls):
        upstreams[0].push({"serverContent": {"inputTranscription": {"text": "Test Note muche dao"}}})
        delete = {"operation": "delete", "item": "Test Note"}
        wanted = [("manage_notes", delete), ("manage_notes", delete), ("manage_notes", {"operation": "add", "title": "Faults"}),
                  ("manage_planner", {"operation": "add_reminder", "title": "Check"})]
        for i, (name, args) in enumerate(wanted):
            upstreams[0].push({"toolCall": {"functionCalls": [{"id": str(i), "name": name, "args": args}]}})
        upstreams[0].push({"serverContent": {"turnComplete": True}})  # comes at once, while the tools still run
        await _until(lambda: any("toolResponse" in m for m in upstreams[0].sent))
        await asyncio.sleep(0.1)
        assert heard == ["Test Note muche dao"]
        answers = [m["toolResponse"]["functionResponses"] for m in upstreams[0].sent if "toolResponse" in m]
        assert [[r["id"] for r in a] for a in answers] == [["0", "1", "2", "3"]]  # one answer, so one spoken reply
        assert done == ["delete", "add"] and answers[0][1]["response"]["already_done"]

    _run(monkeypatch, scenario)


def test_an_unknown_tool_is_answered(monkeypatch, registry):
    async def scenario(client, upstreams, calls):
        upstreams[0].push({"toolCall": {"functionCalls": [{"id": "1", "name": "make_coffee", "args": {}}]}})
        await _until(lambda: any("toolResponse" in m for m in upstreams[0].sent))

    _run(monkeypatch, scenario)


@pytest.mark.parametrize(
    ("said", "is_empty_promise"),
    [
        ("আমি এখনই ইউটিউব উইন্ডোটা ফোকাস করে গানটা চালু করে দিচ্ছি।", True),
        ("একটু অপেক্ষা করুন, আমি বিষয়টি দেখে নিচ্ছি।", True),
        ("আমি আরেকবার চেষ্টা করছি, অথবা আপনি চাইলে অন্য কিছু করতে পারি।", False),
        ("I'll try that again.", True),
        ("কোন বিষয় নিয়ে রিসার্চ করতে হবে বলো, আমি এখনই গুছিয়ে নিচ্ছি।", False),
        ("আমি স্ক্রিনটা দেখে প্লে বাটনে ক্লিক করে দিচ্ছি।", True),
        ("গানটা এখন চলছে।", False),
        ("গানটা চালিয়ে দিয়েছি।", False),
    ],
)
def test_saying_it_is_being_done_without_doing_it(said, is_empty_promise):
    found = live_relay.detect_missed_live_action("গানটা চালাও", said, turn_called_tool=False)
    assert (found == {"kind": "act"}) is is_empty_promise
    assert live_relay.detect_missed_live_action("গানটা চালাও", said, turn_called_tool=True) is None


def test_an_empty_promise_is_followed_up_once(monkeypatch, registry):
    async def scenario(client, upstreams, calls):
        for _ in range(2):
            _turn(upstreams[0], user="গানটা চালাও", assistant="আমি এখনই চালু করে দিচ্ছি।")
        await _until(lambda: "action_result" in client.types())
        assert len(upstreams[0].user_turns()) == 1 and "NOTHING is happening" in upstreams[0].user_turns()[0]

    _run(monkeypatch, scenario)


def test_a_click_without_any_effect_is_noticed(monkeypatch):
    monkeypatch.setattr(live_relay, "_CLICK_EFFECT_S", -1.0)
    views = iter([1, 2])
    monkeypatch.setattr(live_relay, "_view_signature", lambda: next(views, 2))
    assert live_relay._nothing_changed(1) is True  # the first look still shows the old view and the time is up
    assert live_relay._nothing_changed(1) is False


def test_only_a_video_that_stands_still_needs_another_step():
    assert "Play" in live_relay._what_is_next("play_video", True, "Opened 'Song' on YouTube, but it does NOT play yet.")["next"]
    assert live_relay._what_is_next("play_video", True, "'Song' is playing on YouTube.") == {}
    assert "wait_for" in live_relay._what_is_next("open_url", True, "Opened")["next"]


def test_live_setup_declares_open_file_visual_tools_and_prompt_guards():
    setup = live_relay.build_live_setup_payload(model_name="m")["setup"]
    decls = {d["name"]: d for d in setup["tools"][0]["functionDeclarations"]}
    assert "open_file" in decls
    assert decls["open_file"]["parameters"]["required"] == ["file_path"]
    assert "reveal" in decls["open_file"]["parameters"]["properties"]
    assert "move_files" in decls
    assert "delete_file" in decls
    assert decls["delete_file"]["parameters"]["required"] == ["file_path"]
    assert "confirmed" in decls["delete_file"]["parameters"]["properties"]
    assert "delete_visual" in decls
    assert "clear_visuals" in decls
    assert "save_visual" in decls

    prompt = setup["systemInstruction"]["parts"][0]["text"]
    assert "DELETE RULE" in prompt
    # Tone rule: তুমি/তোমার enforced, formal আপনি/আপনার and scripted apologies banned
    assert "তুমি/তোমার" in prompt
    assert "আপনি/আপনার" in prompt
    for banned in ("আমি আন্তরিকভাবে দুঃখিত", "আপনার মেজাজ খারাপ হওয়াটা স্বাভাবিক", "আমার সৃষ্টি"):
        assert banned in prompt
    # open_file rule
    assert "OPEN FILE RULE" in prompt
    assert "file:///" in prompt
    assert "battery-report.html" in prompt
    # WhatsApp / draft edit honesty rule
    assert "WHATSAPP / DRAFT EDIT HONESTY RULE" in prompt
    assert "মেসেজটা বদলে লিখছি" in prompt
    assert "computer_use_action" in prompt
    # Battery report fact rule
    assert "BATTERY REPORT FACT RULE" in prompt
    assert "run_allowlisted_command('battery_report')" in prompt
    assert "browser cache" in prompt
    # Memory fact rule
    assert "MEMORY FACT RULE" in prompt
    assert "recall_memory" in prompt
    # Language lock against noisy non-Bangla/English transcriptions
    assert "LANGUAGE LOCK" in prompt
    assert "Spanish" in prompt
    # Visual tools mentioned in drawing rule
    assert "delete_visual" in prompt and "clear_visuals" in prompt and "save_visual" in prompt


def test_open_file_routes_through_mcp_hub_and_rejects_file_urls(monkeypatch):
    from mcp_core.protocol import ToolCallResult

    calls = []

    class FakeHub:
        def __init__(self, hub_base_url, timeout_s=10.0):
            self.hub_base_url = hub_base_url

        def call_tool(self, namespace, tool, args, allowed_namespaces=None):
            calls.append((namespace, tool, args, allowed_namespaces))
            return ToolCallResult(ok=True, namespace=namespace, tool=tool, text="Opened report.", data={"status": "success"})

    monkeypatch.setattr(live_relay, "MCPClientHub", FakeHub)

    # Rejects file:/// URLs without calling MCP hub
    bad = live_relay._open_local_file_via_mcp("file:///C:/Users/saifu/battery-report.html")
    assert bad["ok"] is False and calls == []

    # Routes local Windows path through /mcp/filesystem open_file (with reveal support)
    ok = live_relay._open_local_file_via_mcp(r"C:\Users\saifu\battery-report.html")
    assert ok["ok"] is True
    assert calls == [("filesystem", "open_file", {"file_path": r"C:\Users\saifu\battery-report.html", "reveal": False}, {"filesystem"})]

    revealed = live_relay._open_local_file_via_mcp(r"C:\Users\saifu\Pictures\cake.svg", reveal=True)
    assert revealed["ok"] is True and revealed["revealed"] is True
    assert calls[-1] == ("filesystem", "open_file", {"file_path": r"C:\Users\saifu\Pictures\cake.svg", "reveal": True}, {"filesystem"})


def test_voice_relay_handles_open_file_tool_call(monkeypatch, registry):
    seen = []
    monkeypatch.setattr(
        live_relay,
        "_open_local_file_via_mcp",
        lambda path, reveal=False: seen.append((path, reveal)) or {"ok": True, "path": path, "revealed": reveal, "result": f"Revealed {path}" if reveal else f"Opened {path}"},
    )

    async def scenario(client, upstreams, calls):
        up = upstreams[0]
        up.push({
            "toolCall": {
                "functionCalls": [{
                    "id": "of1",
                    "name": "open_file",
                    "args": {"file_path": r"C:\Users\saifu\battery-report.html", "reveal": True},
                }]
            }
        })
        await _until(lambda: any("toolResponse" in m for m in up.sent))
        reply = next(m for m in up.sent if "toolResponse" in m)["toolResponse"]["functionResponses"][0]
        assert reply["id"] == "of1" and reply["name"] == "open_file" and reply["response"]["ok"] is True
        assert seen == [(r"C:\Users\saifu\battery-report.html", True)]
        assert any(e.get("type") == "action_result" and e.get("command") == "open_file" for e in client.events)

    _run(monkeypatch, scenario)


def test_voice_relay_delete_file_confirms_then_skips_popup(monkeypatch, registry):
    from types import SimpleNamespace
    import decision_router.api.routes.route as route_mod

    dispatched = []

    def _fake_exec(req, decision):
        dispatched.append(decision.structured_payload)
        return SimpleNamespace(decision=decision, message="Moved to Recycle Bin.", task=None)

    monkeypatch.setattr(route_mod, "_execute_single_decision", _fake_exec)

    async def scenario(client, upstreams, calls):
        up = upstreams[0]
        # 1. Unconfirmed Recycle Bin delete -> asks confirmation, dispatches nothing
        up.push({
            "toolCall": {
                "functionCalls": [{
                    "id": "d1",
                    "name": "delete_file",
                    "args": {"file_path": r"D:\Media\Movies\Test"},
                }]
            }
        })
        await _until(lambda: any("toolResponse" in m for m in up.sent))
        r1 = next(m for m in up.sent if "toolResponse" in m)["toolResponse"]["functionResponses"][0]["response"]
        assert r1["status"] == "confirmation_required"
        assert dispatched == []

        # 2. Confirmed Recycle Bin delete -> dispatches with require_approval=False
        up.push({
            "toolCall": {
                "functionCalls": [{
                    "id": "d2",
                    "name": "delete_file",
                    "args": {"file_path": r"D:\Media\Movies\Test", "confirmed": True},
                }]
            }
        })
        await _until(lambda: len(dispatched) == 1)
        assert dispatched[0] == {"file_path": r"D:\Media\Movies\Test", "permanent": False, "require_approval": False}

    _run(monkeypatch, scenario)
