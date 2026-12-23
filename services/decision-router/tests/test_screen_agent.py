"""The Screen Agent in the agents list, and Jarvis turning Screen on by himself."""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest
from test_live_relay_session import _run, _until, registry  # noqa: F401  (registry is a fixture)

from contracts.router.models import IntentType, RouteDecision, RouteRequest
from contracts.tasks.models import AgentRole
from decision_router import screen_look
from decision_router.activity import agent_activity, screen_action_title
from decision_router.agents.orchestrator import agent_orchestrator
from decision_router.api.routes import route
from decision_router.main import app
from decision_router.planner_tool import MANAGE_PLANNER
from decision_router.voice import live_relay
from decision_router.voice.live_sessions import live_sessions

SCREEN = AgentRole.SCREEN_AGENT.value


def _profile(monkeypatch, *, allowed: bool) -> None:
    for module in (live_relay, screen_look):
        monkeypatch.setattr(module, "character_store", SimpleNamespace(get=lambda: SimpleNamespace(screen_auto_enabled=allowed)))


@pytest.fixture
def screen(monkeypatch, registry):  # noqa: F811
    """The real screen is never captured: a small fake picture with two names takes its place."""
    from windows_agent.actions import ui_elements
    from windows_agent.actions.screen_stream import screen_stream_service

    picture = SimpleNamespace(
        image_base64="aGk=", format="jpeg", masked_rects=[{"hwnd": 7}], source_width=1920, source_height=1080, width=1280, height=720,
        offset_x=0, offset_y=0, frame_id="f1", backend="fake",
    )
    asked: dict = {}

    def read_screen(max_elements, private_windows=()):
        asked["private"] = set(private_windows)
        return [], ["Masud Alam", "Rahim"]

    monkeypatch.setattr(screen_stream_service, "capture_frame", lambda **_k: picture)
    monkeypatch.setattr(screen_stream_service, "set_consent", lambda _on: None)
    monkeypatch.setattr(ui_elements, "read_screen", read_screen)
    _profile(monkeypatch, allowed=True)
    return asked


async def _call(upstream, name: str, **args) -> dict:
    """Lets the model call a tool and returns the answer it gets."""
    before = sum("toolResponse" in m for m in upstream.sent)
    upstream.push({"toolCall": {"functionCalls": [{"id": f"c{before}", "name": name, "args": args}]}})
    await _until(lambda: sum("toolResponse" in m for m in upstream.sent) > before)
    return [m for m in upstream.sent if "toolResponse" in m][-1]["toolResponse"]["functionResponses"][0]["response"]


def test_screen_agent_is_listed_with_its_task_and_result():
    with agent_activity(SCREEN, "Look at the screen") as activity:
        working = next(w for w in agent_orchestrator.list_status()["workers"] if w["role"] == SCREEN)
        assert working["current_task_title"] == "Look at the screen"
        activity.summary = "Looked at the screen: 12 buttons"
    status = TestClient(app).get("/api/v1/router/agents/status").json()
    listed = next(w for w in status["workers"] if w["role"] == SCREEN)
    assert listed["label"] == "Screen Agent"
    assert listed["current_task_title"] is None
    assert any(t["agent_role"] == SCREEN and "12 buttons" in t["detail"] for t in status["traces"])


def test_typed_text_stays_out_of_the_activity_list():
    title = screen_action_title({"action": "type_text", "text": "my secret 123", "target_query": "Password"})
    assert title == "Type 13 characters into Password"


def test_jarvis_turns_screen_on_when_he_wants_to_look(monkeypatch, screen):
    async def scenario(client, upstreams, calls):
        answer = await _call(upstreams[0], "inspect_screen")
        assert answer["ok"] is True
        assert answer["text_on_screen"] == ["Masud Alam", "Rahim"]
        assert screen["private"] == {7}
        assert "screen_turned_on" in [e.get("event") for e in client.events]

    _run(monkeypatch, scenario)


def test_the_setting_keeps_screen_off(monkeypatch, screen):
    _profile(monkeypatch, allowed=False)

    async def scenario(client, upstreams, calls):
        answer = await _call(upstreams[0], "inspect_screen")
        assert answer["consent_required"] is True
        answer = await _call(upstreams[0], "set_screen_watch", enabled=True, user_agreed=True)
        assert answer["consent_required"] is True
        assert "screen_turned_on" not in [e.get("event") for e in client.events]

    _run(monkeypatch, scenario)


def test_screen_stays_off_after_the_user_turned_it_off_until_they_agree(monkeypatch, screen):
    async def scenario(client, upstreams, calls):
        assert (await _call(upstreams[0], "set_screen_watch", enabled=False))["screen_on"] is False
        assert (await _call(upstreams[0], "inspect_screen"))["consent_required"] is True
        assert (await _call(upstreams[0], "inspect_screen", user_agreed=True))["ok"] is True

    _run(monkeypatch, scenario)


def test_typed_chat_can_look_once(monkeypatch):
    _profile(monkeypatch, allowed=True)
    monkeypatch.setattr(screen_look, "_capture", lambda: ("aGk=", "image/jpeg"))
    with patch.object(screen_look.llm_extractor, "answer_about_image", return_value="Notepad is open.") as model:
        assert screen_look.look_at_screen({"question": "What is open?"}) == "Notepad is open."
    assert model.call_args.args == ("What is open?", "aGk=", "image/jpeg")
    _profile(monkeypatch, allowed=False)
    monkeypatch.setattr(screen_look, "_capture", lambda: pytest.fail("the screen must not be captured"))
    assert "Settings" in screen_look.look_at_screen({"question": "What is open?"})


def test_the_model_may_leave_out_which_memory_or_the_language():
    def run(action: str, prompt: str, **payload):
        decision = RouteDecision(
            intent=IntentType.GENERAL_QUERY, confidence=0.9, target_service="automation-service",
            structured_action=action, structured_payload=payload,
        )
        route._execute_single_decision(RouteRequest(prompt=prompt), decision)

    with (
        patch.object(route, "run_memory", return_value={"ok": True, "message": "Forgotten"}) as memory,
        patch.object(route, "look_at_screen", return_value="Notepad") as look,
    ):
        run(route.MANAGE_MEMORY, "forget that I like tea", operation="forget")
        run(route.LOOK_AT_SCREEN, "screen e ki ache?", question="What is on the screen?")
    assert memory.call_args.args[0]["item"] == "forget that I like tea"
    assert look.call_args.args[0]["question"].startswith("screen e ki ache?")


@pytest.mark.parametrize("talking", [True, False])
def test_a_due_reminder_is_said_only_once(talking):
    body = {"reminder_id": "r1", "title": "Drink water", "description": "", "device_id": "windows"}
    with (
        live_sessions.running() if talking else nullcontext(),
        patch("decision_router.api.routes.agents.llm_extractor.generate_chat_response", return_value="Pani khao!") as model,
        patch("decision_router.api.routes.agents.agent_orchestrator.push_gateway_event") as push,
    ):
        assert TestClient(app).post("/api/v1/router/proactive/reminder-due", json=body).status_code == 200
    event = push.call_args.args[1]
    assert event["in_live_session"] is talking
    assert event["speak_aloud"] is not talking
    assert model.called is not talking


def test_planner_work_shows_under_its_agent():
    decision = RouteDecision(
        intent=IntentType.GENERAL_QUERY, confidence=0.9, target_service="automation-service",
        structured_action=MANAGE_PLANNER, structured_payload={"operation": "add_task", "title": "Buy brown rice"},
    )
    with patch.object(route, "run_planner", return_value={"ok": True, "message": "Task added: Buy brown rice"}):
        route._execute_single_decision(RouteRequest(prompt="add brown rice to my list"), decision)
    traces = agent_orchestrator.get_traces(limit=20)
    assert any(t["agent_role"] == AgentRole.SCHEDULER_AGENT.value and "brown rice" in t["title"] + t["detail"] for t in traces)
