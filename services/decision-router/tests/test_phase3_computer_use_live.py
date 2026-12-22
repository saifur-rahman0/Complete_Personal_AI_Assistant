"""Phase 3 Gate tests: DesktopAgent dual-namespace binding & Live Voice+Screen consent/barge-in."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient
from decision_router.agents.desktop_agent import DesktopAgent
from decision_router.voice.live_relay import (
    relay_live_voice_session,
    should_forward_live_screen_frame,
)
from mcp_core import MCPClientHub
from mcp_hub.main import NAMESPACES
from windows_agent.actions.panic_guard import panic_kill_switch


def test_desktop_agent_binds_desktop_and_computer_use_namespaces():
    hub = MCPClientHub()
    for srv in NAMESPACES.values():
        hub.mount_local(srv)
    agent = DesktopAgent(mcp_client=hub, llm_fn=lambda _s, _u: None)
    assert agent.allowed_namespaces == {"desktop", "computer_use"}
    tools = agent.discover_tools()
    namespaces_seen = {t.namespace for t in tools}
    assert "desktop" in namespaces_seen
    assert "computer_use" in namespaces_seen

    # Instant screen command falls back directly to computer_use.run_computer_action
    plan = agent._fallback_plan("scroll down", tools)
    assert plan is not None
    assert plan["namespace"] == "computer_use"
    assert plan["tool"] == "run_computer_action"

    # Verbal stop routes directly to computer_use.panic_stop
    stop_plan = agent._fallback_plan("থামো", tools)
    assert stop_plan is not None
    assert stop_plan["namespace"] == "computer_use"
    assert stop_plan["tool"] == "panic_stop"


def test_live_screen_frame_requires_both_consent_and_watch_toggle():
    assert should_forward_live_screen_frame(screen_consent_granted=False, screen_watch_enabled=False) is False
    assert should_forward_live_screen_frame(screen_consent_granted=True, screen_watch_enabled=False) is False
    assert should_forward_live_screen_frame(screen_consent_granted=False, screen_watch_enabled=True) is False
    assert should_forward_live_screen_frame(screen_consent_granted=True, screen_watch_enabled=True) is True


def test_live_relay_verbal_stop_aborts_active_screen_actions(monkeypatch):
    import decision_router.voice.live_relay as lr

    panic_kill_switch.reset()
    sent_to_client = []
    sent_to_gemini = []

    class _FakeGeminiWS:
        closed = False

        async def send_str(self, s):
            sent_to_gemini.append(json.loads(s))

        async def close(self):
            self.closed = True

        def __aiter__(self):
            return self

        async def __anext__(self):
            await asyncio.sleep(0.2)
            raise StopAsyncIteration

    client_msgs = iter([
        {"type": "websocket.receive", "text": json.dumps({"type": "screen_frame", "data": "abc", "mimeType": "image/jpeg"})},
        {"type": "websocket.receive", "text": json.dumps({"type": "text", "text": "থামো"})},
        {"type": "websocket.disconnect"},
    ])

    fake_client = MagicMock()
    fake_client.accept = AsyncMock()
    fake_client.close = AsyncMock()

    async def _recv():
        return next(client_msgs)

    async def _send_json(payload):
        sent_to_client.append(payload)

    fake_client.receive = _recv
    fake_client.send_json = _send_json
    fake_client.send_bytes = AsyncMock()

    async def _fake_connect(*args, **kwargs):
        return _FakeGeminiWS(), "gemini-4-live"

    monkeypatch.setattr(lr, "_connect_gemini_live", _fake_connect)
    monkeypatch.setattr(lr.memory_coordinator, "recall_for_prompt", lambda *a, **kw: "")

    asyncio.run(
        relay_live_voice_session(
            fake_client,
            dispatch_fn=lambda r: None,
            screen_consent_granted=False,
            screen_watch_enabled=True,
        )
    )
    # Unconsented screen frame must be dropped, never sent to Gemini!
    assert any(m.get("type") == "screen_frame_dropped" for m in sent_to_client)
    assert all("mediaChunks" not in json.dumps(m) for m in sent_to_gemini)
    # Verbal stop ("থামো") must immediately fire panic abort!
    assert any(m.get("type") == "panic_stopped" for m in sent_to_client)
    assert panic_kill_switch.is_aborted is True
    panic_kill_switch.reset()


def test_live_setup_declares_screen_agent_tools():
    from decision_router.voice.live_relay import build_live_setup_payload

    setup = build_live_setup_payload(model_name="gemini-4-live")
    decls = setup["setup"]["tools"][0]["functionDeclarations"]
    names = {d["name"] for d in decls}
    assert {"inspect_screen", "computer_use_action", "set_computer_use_mode", "panic_stop"}.issubset(names)
    instr = setup["setup"]["systemInstruction"]["parts"][0]["text"]
    assert "NEVER say 'no screen agent is connected'" in instr

