"""Opening apps and controlling the screen from chat and live voice."""

import json

import pytest

from contracts.desktop.models import ComputerUseAction, ComputerUseMode, ComputerUseResult
from contracts.router.models import IntentType, RouteDecision
from decision_router.api.routes import route
from decision_router.desktop_tool import build_desktop_payload
from decision_router import screen_control
from decision_router.voice import live_relay
from test_live_relay_session import _run, _turn, _until, registry  # noqa: F401
from windows_agent.actions import computer_use, ui_elements
from windows_agent.actions.panic_guard import panic_kill_switch


@pytest.fixture(autouse=True)
def _no_stop_left_over():
    panic_kill_switch.reset()
    yield
    panic_kill_switch.reset()


class FakeDriver:
    """Records screen actions instead of performing them."""

    def __init__(self, *statuses: str) -> None:
        self.seen: list[ComputerUseAction] = []
        self.statuses = list(statuses)
        self.done: list[ComputerUseAction] = []
        self.own_window_allowed: list[bool] = []
        self.reason = "closing_window_alt_f4"

    def wait_until_user_rests(self, seconds: float) -> bool:
        return True

    def execute(self, action: ComputerUseAction, *, own_window_allowed: bool = True) -> ComputerUseResult:
        self.seen.append(action)
        self.own_window_allowed.append(own_window_allowed)
        status = self.statuses.pop(0) if self.statuses else "executed"
        if status == "executed":
            self.done.append(action)
        return ComputerUseResult(
            ok=status == "executed", mode=action.mode, action=action.action, status=status, message=status,
            requires_confirmation=status == "confirmation_required", safety_reason=self.reason,
        )


@pytest.fixture
def driver(monkeypatch) -> FakeDriver:
    fake = FakeDriver()
    monkeypatch.setattr(computer_use, "computer_use_driver", fake)
    monkeypatch.setattr(ui_elements, "foreground_window", lambda: 42)
    monkeypatch.setattr(screen_control, "_USER_BUSY_WAIT_S", 0.0)
    return fake


def _call(upstream, name: str, args: dict, call_id: str = "c1") -> None:
    upstream.push({"toolCall": {"functionCalls": [{"id": call_id, "name": name, "args": args}]}})


def _answers(upstream) -> list[dict]:
    return [r["response"] for m in upstream.sent if "toolResponse" in m for r in m["toolResponse"]["functionResponses"]]


def _send(client, **payload) -> None:
    client.inbox.put_nowait({"type": "websocket.receive", "text": json.dumps(payload)})


async def _use_control(client) -> None:
    _send(client, type="screen_watch_config", mode="drive")
    await _until(lambda: "screen_watch_state" in client.types())


def test_voice_says_an_app_opened_when_it_opened(monkeypatch, registry):  # noqa: F811
    decision = RouteDecision(intent=IntentType.DESKTOP_AUTOMATION, confidence=0.9, target_service="windows-agent")
    monkeypatch.setattr(
        route, "_execute_single_decision", lambda req, mapped: route.DispatchResponse(decision=decision, message="Opened notepad.")
    )

    async def scenario(client, upstreams, calls):
        _call(upstreams[0], "desktop_action", {"action": "app_launch", "app_name": "notepad"})
        await _until(lambda: _answers(upstreams[0]))
        answer = _answers(upstreams[0])[0]
        assert (answer["ok"], answer["status"], answer["result"]) == (True, "completed", "Opened notepad.")
        assert "do it now" in answer["next"]  # so that writing in it is not only promised
        assert "action_result" in client.types()

    _run(monkeypatch, scenario)


def test_voice_click_uses_the_mode_chosen_in_the_app(monkeypatch, registry, driver):  # noqa: F811
    async def scenario(client, upstreams, calls):
        await _use_control(client)
        _call(upstreams[0], "computer_use_action", {"action": "click", "target_query": "Claude"})
        await _until(lambda: _answers(upstreams[0]))
        assert _answers(upstreams[0])[0]["actually_executed"] is True
        assert driver.seen[0].mode == ComputerUseMode.DRIVE and driver.seen[0].target_query == "Claude"

    _run(monkeypatch, scenario)


def test_model_cannot_turn_screen_control_on(monkeypatch, registry, driver):  # noqa: F811
    async def scenario(client, upstreams, calls):
        _call(upstreams[0], "set_computer_use_mode", {"mode": "drive"})
        await _until(lambda: _answers(upstreams[0]))
        assert _answers(upstreams[0])[0]["ok"] is False
        _call(upstreams[0], "computer_use_action", {"action": "click", "mode": "drive", "target_query": "Claude"}, "c2")
        await _until(lambda: driver.seen)
        assert driver.seen[0].mode == ComputerUseMode.DRY_RUN

    _run(monkeypatch, scenario)


def test_waits_while_the_user_moves_the_mouse(monkeypatch, registry, driver):  # noqa: F811
    driver.statuses = ["paused_user_input", "executed"]

    async def scenario(client, upstreams, calls):
        await _use_control(client)
        _call(upstreams[0], "computer_use_action", {"action": "click", "target_query": "Claude"})
        await _until(lambda: _answers(upstreams[0]))
        assert _answers(upstreams[0])[0]["actually_executed"] is True and len(driver.seen) == 2

    _run(monkeypatch, scenario)


@pytest.mark.parametrize("allow", [True, False])
def test_allow_button_runs_the_waiting_action(monkeypatch, registry, driver, allow):  # noqa: F811
    driver.statuses = ["confirmation_required"]

    async def scenario(client, upstreams, calls):
        await _use_control(client)
        _call(upstreams[0], "computer_use_action", {"action": "press_keys", "keys": ["alt", "f4"]})
        await _until(lambda: _answers(upstreams[0]))
        asked = next(e for e in client.events if e.get("event") == "safety_confirm_required")
        assert asked["requires_confirmation"] is True and "alt + f4" in asked["label"]

        for _ in range(2):  # a second press must not repeat the action
            _send(client, type="screen_confirm", confirm_id=asked["confirm_id"], allow=allow)
        await _until(lambda: len(upstreams[0].user_turns()) == 2)
        told = sorted(upstreams[0].user_turns(), key=lambda turn: "expired" in turn)
        assert ("pressed Allow. Done" if allow else "pressed Deny") in told[0] and "expired" in told[1]
        assert len(driver.seen) == (2 if allow else 1)
        if allow:
            assert driver.seen[1].confirm_token and driver.seen[1].target_hwnd == 42

    _run(monkeypatch, scenario)


def test_stop_ends_with_the_next_request_or_session(monkeypatch, registry, driver):  # noqa: F811
    panic_kill_switch.trigger_abort("client_stop")

    async def scenario(client, upstreams, calls):
        assert not panic_kill_switch.is_aborted  # the previous session's end does not block this one
        upstreams[0].push({"serverContent": {"inputTranscription": {"text": "stop"}}})
        await _until(lambda: panic_kill_switch.is_aborted)
        upstreams[0].push({"serverContent": {"inputTranscription": {"text": " now"}}})
        await _until(lambda: len([e for e in client.events if e["type"] == "input_transcript"]) == 2)
        assert panic_kill_switch.is_aborted  # still the same sentence
        _turn(upstreams[0])
        _turn(upstreams[0], user="open notepad")
        await _until(lambda: not panic_kill_switch.is_aborted)

    _run(monkeypatch, scenario)


@pytest.mark.parametrize(
    ("args", "payload"),
    [
        ({"action": "app_launch", "app_name": "WhatsApp"}, {"action": "app_launch", "app_name": "WhatsApp"}),
        ({"action": "app_close", "app_name": "x"}, {"action": "app_close", "target": "x", "require_approval": True}),
        ({"action": "open_url", "url": "youtube.com"}, {"action": "open_url", "url": "youtube.com"}),
        ({"action": "play_video", "query": " bangla songs "}, {"action": "play_video", "query": "bangla songs"}),
        ({"action": "play_video"}, None),
        ({"action": "window_control", "operation": "show_desktop"}, {"action": "window_control", "operation": "show_desktop", "target": ""}),
        ({"action": "media_control", "command": "volume_set", "level": 300}, {"action": "media_control", "command": "volume_set", "level": 100}),
        ({"action": "power_control", "command": "lock"}, {"action": "power_control", "command": "lock"}),
        ({"action": "app_launch"}, None),
        ({"action": "power_control", "command": "format"}, None),
        ({"action": "run_allowlisted_command", "command": "x"}, None),
        ({"action": "run_allowlisted_command", "command": "flush_dns"}, None),  # it changes something
        ({"action": "run_allowlisted_command", "command": "battery_report"}, {"action": "run_allowlisted_command", "command": "battery_report"}),
        ({"action": "computer_use"}, None),
        ({"action": "shell", "command": "dir"}, None),
    ],
)
def test_desktop_payload(args, payload):
    assert build_desktop_payload(args) == payload
