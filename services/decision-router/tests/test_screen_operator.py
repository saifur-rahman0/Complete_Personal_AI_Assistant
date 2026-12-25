"""The Screen Agent: Google's computer-use loop, and everything that can stand between the model and the mouse."""

from concurrent.futures import Future
import json
import threading
import time

from fastapi.testclient import TestClient
import httpx
import pytest
from test_live_relay_session import _run, _until, registry  # noqa: F401  (registry is a fixture)
from test_screen_agent import _call, screen  # noqa: F401  (screen is a fixture)

from contracts.desktop.models import ComputerUseAction, ComputerUseActionType as Do, ComputerUseMode, ComputerUseResult, ScreenPermission
from decision_router.agents import screen_operator as module
from decision_router.agents.screen_operator import ScreenOperator, to_actions
from decision_router.engines import gemini_interactions
from decision_router.engines.gemini_interactions import ComputerUseConversation, ComputerUseUnavailable
from decision_router.jobs import JobRegistry
from decision_router.main import app
from decision_router.screen_control import ScreenPicture
from decision_router.screen_host import ScreenHost, ScreenHosts
from decision_router.voice import live_relay
from decision_router.voice.screen_approvals import ScreenApprovals
from windows_agent.actions import ui_elements

PICTURE = ScreenPicture("aGk=", "image/jpeg", (0, 0, 2000, 1000), ((1000, 500, 1200, 700),))


def _step(name: str, **arguments) -> dict:
    return {"type": "function_call", "id": f"id_{name}", "name": name, "arguments": arguments}


FINISH = _step("finish_task", reached=True, message="Saved.")


class _Model:
    """Answers with prepared steps and keeps what it was sent."""

    def __init__(self, *turns) -> None:
        self.turns, self.seen = list(turns), []

    def next_steps(self, history, *, system, tools):
        self.seen.append(json.loads(json.dumps(history)))
        turn = self.turns.pop(0)
        return turn if isinstance(turn, list) else [{"type": "thought", "signature": "s"}, turn]


class _Desk:
    """The user's switches, their answers, and a mouse that only writes down what it would do."""

    def __init__(self) -> None:
        self.allowed = ScreenPermission(session_active=True, screen_on=True, mode=ComputerUseMode.DRIVE)
        self.done, self.questions, self.answer, self.needs_yes = [], [], True, set()
        self.after_action = lambda: None
        self.hosts = ScreenHosts()
        self.host = ScreenHost(permission=lambda: self.allowed, ask=self._ask, tell=lambda _line: None)
        self.operator = ScreenOperator(self.hosts)

    def _ask(self, _action, question):
        self.questions.append(question)
        answer: Future = Future()
        if self.answer is not None:
            answer.set_result(self.answer)
        return answer

    def execute(self, action, *, approved=False, own_window_allowed=True):
        assert own_window_allowed is False
        fields = {"mode": action.mode, "action": action.action}
        if action.action in self.needs_yes and not approved:
            return ComputerUseResult(ok=False, status="confirmation_required", message="", safety_reason="sending_message_or_email", **fields)
        self.done.append(action)
        self.after_action()
        return ComputerUseResult(ok=True, status="executed", message="ok", **fields)

    def run(self, *turns, goal="Save the file"):
        self.model = _Model(*turns)
        with self.hosts.present(self.host):
            return self.operator.run(goal, conversation=self.model)


@pytest.fixture
def desk(monkeypatch) -> _Desk:
    made = _Desk()
    monkeypatch.setattr(module, "capture_picture", lambda: PICTURE)
    monkeypatch.setattr(module, "execute_screen_action", made.execute)
    monkeypatch.setattr(module, "_SETTLE_S", 0)
    monkeypatch.setattr(module, "describe", lambda action: action.action.value)
    monkeypatch.setattr(ui_elements, "window_at", lambda _x, _y: 42)
    monkeypatch.setattr(ui_elements, "foreground_window", lambda: 43)
    return made


def test_the_loop_looks_acts_and_looks_again(desk):
    out = desk.run(_step("click", x=500, y=250, intent="Open the file menu"), FINISH)
    assert out == {"ok": True, "message": "Saved."}
    assert (desk.done[0].x, desk.done[0].y, desk.done[0].mode) == (1000, 250, ComputerUseMode.DRIVE)
    first, second = desk.model.seen
    assert first[0]["type"] == "user_input" and [p["type"] for p in first[0]["content"]] == ["text", "image"]
    assert second[1:3] == [{"type": "thought", "signature": "s"}, _step("click", x=500, y=250, intent="Open the file menu")]
    assert second[3]["type"] == "function_result" and second[3]["call_id"] == "id_click"
    assert json.loads(second[3]["result"][0]["text"])["status"] == "executed" and second[3]["result"][1]["type"] == "image"


def test_only_the_latest_pictures_are_sent_again(desk):
    desk.run(*[_step("wait", seconds=0.5)] * 5, FINISH)
    assert json.dumps(desk.model.seen[-1]).count('"image"') == 3


@pytest.mark.parametrize(
    ("name", "args", "expected"),
    [
        ("triple_click", {"x": 100, "y": 100}, [{"action": Do.TRIPLE_CLICK, "x": 200, "y": 100}]),
        ("middle_click", {"x": 100, "y": 100}, [{"action": Do.MIDDLE_CLICK}]),
        ("mouse_down", {"x": 0, "y": 0}, [{"action": Do.MOUSE_DOWN, "x": 0, "y": 0}]),
        ("mouse_up", {"x": 100, "y": 100}, [{"action": Do.MOUSE_UP}]),
        ("move", {"x": 100, "y": 100}, [{"action": Do.MOVE}]),
        ("drag_and_drop", {"start_x": 100, "start_y": 100, "end_x": 200, "end_y": 200}, [{"action": Do.DRAG, "x2": 400, "y2": 200}]),
        ("scroll", {"x": 1, "y": 1, "direction": "down", "magnitude_in_pixels": 400}, [{"action": Do.SCROLL, "dy": -4, "dx": 0}]),
        ("scroll", {"x": 1, "y": 1, "direction": "right"}, [{"action": Do.SCROLL, "dy": 0, "dx": 3}]),
        ("type", {"text": "hi", "press_enter": True}, [{"action": Do.TYPE_TEXT, "text": "hi"}, {"action": Do.PRESS_KEYS, "keys": ["enter"]}]),
        ("press_key", {"key": "Enter"}, [{"action": Do.PRESS_KEYS, "keys": ["Enter"]}]),
        ("key_down", {"key": "shift"}, [{"action": Do.KEY_DOWN}]),
        ("key_up", {"key": "shift"}, [{"action": Do.KEY_UP}]),
        ("hotkey", {"keys": ["ctrl", "s"]}, [{"action": Do.PRESS_KEYS, "keys": ["ctrl", "s"]}]),
    ],
)
def test_every_desktop_action_of_google_is_understood(name, args, expected):
    actions = to_actions(name, args, PICTURE)
    assert len(actions) == len(expected)
    for action, fields in zip(actions, expected):
        assert {k: getattr(action, k) for k in fields} == fields


@pytest.mark.parametrize(
    "call",
    [
        _step("open_portal"), _step("click", x=5), _step("click", x="a", y=1), _step("scroll", x=1, y=1, direction="in"), _step("hotkey"),
        _step("click", x=550, y=600),  # the blacked out private window
        _step("drag_and_drop", start_x=1, start_y=1, end_x=550, end_y=600),
    ],
)
def test_impossible_requests_do_nothing_and_are_explained(desk, call):
    assert desk.run(call, FINISH)["ok"] is True
    assert desk.done == []
    assert json.loads(desk.model.seen[1][-1]["result"][0]["text"])["status"] == "failed"


def test_a_risky_step_waits_for_allow_and_goes_to_its_own_window(desk):
    desk.needs_yes = {Do.PRESS_KEYS}
    assert desk.run(_step("press_key", key="enter"), FINISH)["ok"] is True
    assert desk.questions == ["Allow the Screen Agent to press_keys? (sending message or email)"]
    assert desk.done[0].target_hwnd == 43  # pressing Allow had brought this app to the front


@pytest.mark.parametrize("answer", [False, None])
def test_without_a_yes_the_work_ends(desk, monkeypatch, answer):
    monkeypatch.setattr(module, "_ANSWER_WAIT_S", 0.1)
    desk.needs_yes, desk.answer = {Do.CLICK}, answer
    out = desk.run(_step("click", x=1, y=1), FINISH)
    assert out["ok"] is False and desk.done == [] and len(desk.model.turns) == 1


def test_google_asks_for_confirmation_and_hears_that_it_was_given(desk):
    decision = {"decision": "require_confirmation", "explanation": "This accepts the terms"}
    desk.run(_step("click", x=1, y=1, safety_decision=decision), FINISH)
    assert desk.questions == ["Allow the Screen Agent to click? (This accepts the terms)"]
    assert json.loads(desk.model.seen[1][-1]["result"][0]["text"])["safety_acknowledgement"] is True
    assert desk.done[0].target_hwnd == 42


def test_a_step_blocked_by_google_ends_the_work(desk):
    out = desk.run(_step("click", x=1, y=1, safety_decision={"decision": "blocked", "explanation": "Harmful"}))
    assert out["ok"] is False and "Harmful" in out["message"] and desk.done == desk.questions == []


@pytest.mark.parametrize("change", [{"mode": ComputerUseMode.GUIDE}, {"screen_on": False}])
def test_taking_the_permission_back_ends_the_work_at_once(desk, change):
    desk.after_action = lambda: setattr(desk, "allowed", desk.allowed.model_copy(update=change))
    out = desk.run([_step("click", x=1, y=1), _step("click", x=2, y=2)])
    assert out["ok"] is False and "off" in out["message"] and len(desk.done) == 1


def test_nothing_starts_without_a_conversation_or_control(desk):
    assert "voice conversation" in desk.operator.run("Save it", conversation=_Model())["message"]
    desk.allowed = ScreenPermission(session_active=True, screen_on=True, mode=ComputerUseMode.GUIDE)
    assert "Control" in desk.run()["message"]


def test_stop_ends_the_goal_even_while_the_model_thinks(desk, monkeypatch):
    jobs, asked, go_on = JobRegistry(), threading.Event(), threading.Event()
    monkeypatch.setattr("decision_router.jobs._stop_screen_in_hub", lambda: None)
    monkeypatch.setattr("decision_router.jobs._cancel_device_tasks", lambda _job: None)

    class _Client:
        def __init__(self, **_kw): ...
        def __enter__(self): return self
        def __exit__(self, *_a): ...
        def post(self, _url, json):
            asked.set()
            go_on.wait(10)
            return httpx.Response(200, json={"steps": [_step("click", x=1, y=1)]})

    monkeypatch.setattr(gemini_interactions.settings, "GEMINI_API_KEY", "test")
    real = ComputerUseConversation
    monkeypatch.setattr(module, "ComputerUseConversation", lambda *, pause: real(pause=pause, client_factory=_Client))
    with desk.hosts.present(desk.host):
        jobs.submit("goal", "screen_agent", "g", lambda: desk.operator.run("Save the file"))
        assert asked.wait(5)
        jobs.stop_all()
        deadline = time.monotonic() + 3
        while jobs.get("goal").status.value != "cancelled":
            assert time.monotonic() < deadline
            time.sleep(0.02)
    go_on.set()
    assert desk.done == [] and desk.operator.is_busy is False


def test_an_end_without_a_result_is_not_called_a_success(desk):
    text = [{"type": "model_output", "content": [{"type": "text", "text": "All good"}]}]
    assert desk.run(text, text) == {"ok": False, "message": "All good"}


def _conversation(monkeypatch, *answers):
    """A conversation whose requests get these answers, and the list of what was sent."""
    sent, left = [], list(answers)

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append((request, json.loads(request.content)))
        return left.pop(0)

    monkeypatch.setattr(gemini_interactions.settings, "GEMINI_API_KEY", "secret-key")
    monkeypatch.setattr(gemini_interactions.settings, "COMPUTER_USE_MODEL", "first")
    monkeypatch.setattr(gemini_interactions, "_POLL_S", 0.005)
    monkeypatch.setattr(gemini_interactions, "_RETRY_WAITS_S", (0.0,))
    factory = lambda **kw: httpx.Client(transport=httpx.MockTransport(handle), **kw)  # noqa: E731
    return ComputerUseConversation(pause=time.sleep, client_factory=factory), sent


def _ok():
    return httpx.Response(200, json={"status": "requires_action", "steps": [FINISH]})


def _error(code: int, text: str = "no"):
    return httpx.Response(code, json={"error": {"message": text}})


def test_the_request_follows_the_documentation_and_is_not_stored(monkeypatch):
    conversation, sent = _conversation(monkeypatch, _ok())
    history = [{"type": "user_input", "content": "Hi"}]
    assert conversation.next_steps(history, system="rules", tools=module._TOOLS) == [FINISH]
    request, body = sent[0]
    assert str(request.url).endswith("/v1beta/interactions") and request.headers["x-goog-api-key"] == "secret-key"
    assert "secret-key" not in str(request.url)
    assert body["store"] is False and body["model"] == "first" and body["input"] == history and body["system_instruction"] == "rules"
    assert body["tools"][0] == {"type": "computer_use", "environment": "desktop", "enable_prompt_injection_detection": True}


def test_a_busy_or_missing_model_is_replaced(monkeypatch):
    conversation, sent = _conversation(monkeypatch, _error(404), _error(503), _ok(), _ok())
    for _ in range(2):
        conversation.next_steps([], system="", tools=[])
    fallback = gemini_interactions._FALLBACK_MODELS
    assert [body["model"] for _, body in sent] == ["first", fallback[0], fallback[1], fallback[1]]


def test_a_refusal_of_google_is_not_tried_with_another_model(monkeypatch):
    conversation, sent = _conversation(monkeypatch, _error(400, "Request blocked due to safety violations"))
    with pytest.raises(ComputerUseUnavailable, match="safety violations"):
        conversation.next_steps([], system="", tools=[])
    assert len(sent) == 1


def test_an_answer_nobody_waits_for_any_more_counts_as_no():
    approvals, heard = ScreenApprovals(), []
    action = ComputerUseAction(action=Do.CLICK, x=1, y=1)
    first = approvals.ask_for(action, lambda yes: heard.append(("first", yes)))
    approvals.ask_for(action, lambda yes: heard.append(("second", yes)))
    assert approvals.any_waiting and approvals.waiting_message() is None
    assert approvals.take(first.confirm_id) is first
    approvals.drop_all()
    assert heard == [("second", False)] and not approvals.any_waiting


def test_voice_starts_a_goal_only_with_control_and_shows_its_question(monkeypatch, screen, desk):  # noqa: F811
    monkeypatch.setattr(live_relay, "jobs", JobRegistry())
    monkeypatch.setattr(live_relay, "screen_operator", operator := ScreenOperator())
    model = _Model(_step("click", x=1, y=1), FINISH)
    run = operator.run
    monkeypatch.setattr(operator, "run", lambda goal, *, correlation_id: run(goal, correlation_id=correlation_id, conversation=model))
    desk.needs_yes = {Do.CLICK}

    async def scenario(client, upstreams, calls):
        refused = await _call(upstreams[0], "run_screen_goal", goal="Save the file")
        assert refused["ok"] is False and "Control" in refused["message"]

        client.inbox.put_nowait({
            "type": "websocket.receive",
            "text": json.dumps({"type": "screen_watch_config", "screen_consent_granted": True, "screen_watch_enabled": True, "mode": "drive"}),
        })
        await _until(lambda: "screen_watch_state" in client.types())
        permission = TestClient(app).get("/api/v1/router/screen/permission").json()
        assert permission == {"session_active": True, "screen_on": True, "mode": "drive"}

        assert (await _call(upstreams[0], "run_screen_goal", goal="Save the file"))["status"] == "running"
        await _until(lambda: "safety_confirm_required" in [e.get("event") for e in client.events])
        busy = await _call(upstreams[0], "computer_use_action", action="click", x=1, y=1)
        assert busy["actually_executed"] is False and desk.done == []

        question = next(e for e in client.events if e.get("event") == "safety_confirm_required")
        answer = {"type": "screen_confirm", "confirm_id": question["confirm_id"], "allow": True}
        client.inbox.put_nowait({"type": "websocket.receive", "text": json.dumps(answer)})
        await _until(lambda: "task_completed" in client.types())
        finished = next(e for e in client.events if e["type"] == "task_completed")
        assert finished["ok"] is True and finished["text"] == "Saved." and len(desk.done) == 1

    _run(monkeypatch, scenario)
    assert TestClient(app).get("/api/v1/router/screen/permission").json()["session_active"] is False
