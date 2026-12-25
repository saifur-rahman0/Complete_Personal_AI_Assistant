"""Sending a message asks once; filling in a form needs no yes, but sending it does."""

import asyncio
from types import SimpleNamespace

import pytest

from contracts.desktop.models import FormField, FormSnapshot, FormValueResult
from decision_router import form_tool
from decision_router.voice import live_relay
from decision_router.voice.screen_approvals import is_spoken_yes
from test_live_relay_session import _run, _turn, _until, registry  # noqa: F401
from test_pc_control_tools import _answers, _call, _no_stop_left_over, _send, _use_control, driver  # noqa: F401
from windows_agent.actions import ui_elements
from windows_agent.actions.panic_guard import SENDING


@pytest.fixture
def whatsapp(monkeypatch, driver):  # noqa: F811
    """WhatsApp is in front, and pressing Enter there is a risky action."""
    desk = SimpleNamespace(field="", every=False, sends=lambda: [a for a in driver.done if a.keys == ["enter"]], driver=driver)
    driver.reason = SENDING
    monkeypatch.setattr(ui_elements, "focused_control", lambda: ui_elements.FocusInfo(window_title="(2) WhatsApp"))
    monkeypatch.setattr(live_relay, "_screen_after_action", lambda: {"front_window": "WhatsApp", "field_contains": desk.field})
    monkeypatch.setattr(live_relay, "_SPOKEN_YES_PAUSE_S", 0.05)
    monkeypatch.setattr(
        live_relay, "character_store",
        SimpleNamespace(get=lambda: SimpleNamespace(screen_auto_enabled=True, confirm_every_message=desk.every)),
    )
    return desk


def _write(upstream, text: str, call_id: str) -> None:
    args = {"action": "type_text", "target_query": "Type a message", "text": text, "submit": True}
    _call(upstream, "computer_use_action", args, call_id)


def _questions(client) -> list[dict]:
    return [e for e in client.events if e.get("event") == "safety_confirm_required"]


def _said(upstream, text: str) -> None:
    upstream.push({"serverContent": {"inputTranscription": {"text": text}}})


def test_one_allow_covers_the_chat_for_the_whole_conversation(monkeypatch, registry, whatsapp):  # noqa: F811
    whatsapp.driver.statuses = ["executed", "confirmation_required"]

    async def scenario(client, upstreams, calls):
        up = upstreams[0]
        await _use_control(client)
        _write(up, "ki koro?", "a")
        await _until(lambda: _questions(client))
        assert _questions(client)[0]["label"] == 'Send this message in Whatsapp? "ki koro?"'
        await _until(lambda: _answers(up))
        assert _answers(up)[0]["actually_executed"] is False and "NOT done yet" in _answers(up)[0]["message"]

        _write(up, "ki koro?", "b")  # the model is impatient: nothing is typed or asked twice
        await _until(lambda: len(_answers(up)) == 2)
        assert "already typed" in _answers(up)[1]["message"]
        _call(up, "computer_use_action", {"action": "press_keys", "keys": ["enter"]}, "c")
        whatsapp.driver.statuses = ["confirmation_required"]
        await _until(lambda: len(_answers(up)) == 3)
        assert len(_questions(client)) == 1 and whatsapp.sends() == []
        assert whatsapp.driver.own_window_allowed == [True, True, False]  # with an open question it cannot press Allow itself

        _send(client, type="screen_confirm", confirm_id=_questions(client)[0]["confirm_id"], allow=True)
        await _until(lambda: any("pressed Allow. Done" in t for t in up.user_turns()))
        assert len(whatsapp.sends()) == 1

        _write(up, "ki koro?", "d")  # sent a moment ago
        await _until(lambda: len(_answers(up)) == 4)
        assert "was sent a moment ago" in _answers(up)[3]["message"]

        whatsapp.driver.statuses = ["executed", "confirmation_required"]
        _write(up, "bhalo achi", "e")
        await _until(lambda: len(_answers(up)) == 5)
        assert _answers(up)[4]["actually_executed"] is True
        assert len(_questions(client)) == 1 and len(whatsapp.sends()) == 2

        whatsapp.every = True  # the setting for those who want to be asked every time
        whatsapp.driver.statuses = ["executed", "confirmation_required"]
        _write(up, "ar ekta", "f")
        await _until(lambda: len(_questions(client)) == 2)
        assert len(whatsapp.sends()) == 2

    _run(monkeypatch, scenario)


def test_a_message_that_stays_in_the_field_is_reported_as_not_sent(monkeypatch, registry, whatsapp):  # noqa: F811
    whatsapp.driver.statuses = ["executed", "confirmation_required"]
    whatsapp.field = "ki koro?"

    async def scenario(client, upstreams, calls):
        await _use_control(client)
        _write(upstreams[0], "ki koro?", "a")
        await _until(lambda: _questions(client))
        _send(client, type="screen_confirm", confirm_id=_questions(client)[0]["confirm_id"], allow=True)
        await _until(lambda: any("NOT sent" in t for t in upstreams[0].user_turns()))

    _run(monkeypatch, scenario)


@pytest.mark.parametrize(("words", "sent"), [(["আমি তোমাকে ", "অনুমতি দিলাম।"], True), (["পাঠাও", " না, থামো না"], False)])
def test_a_spoken_yes_sends_the_waiting_message(monkeypatch, registry, whatsapp, words, sent):  # noqa: F811
    whatsapp.driver.statuses = ["executed", "confirmation_required"]

    async def scenario(client, upstreams, calls):
        up = upstreams[0]
        await _use_control(client)
        _write(up, "ki koro?", "a")
        await _until(lambda: _answers(up))
        for part in words:
            _said(up, part)
        if sent:
            await _until(lambda: any("said yes. Done" in t for t in up.user_turns()))
            closed = next(e for e in client.events if e.get("resolved_confirm_id"))
            assert closed["resolved_confirm_id"] == _questions(client)[0]["confirm_id"]
        else:
            await asyncio.sleep(0.2)
        assert len(whatsapp.sends()) == int(sent)

    _run(monkeypatch, scenario)


@pytest.mark.parametrize(
    ("words", "yes"),
    [
        ("পাঠাও", True), ("হ্যাঁ, পাঠিয়ে দাও।", True), ("অনুমতি দিলাম", True), ("yes send it", True), ("ha pathao", True),
        ("পাঠাও না", False), ("হ্যাঁ", False), ("don't send it", False), ("মাসুদকে একটা মেসেজ পাঠাও যে আমি আসছি", False), ("", False),
    ],
)
def test_only_a_clear_yes_counts(words, yes):
    assert is_spoken_yes(words) is yes


def test_other_risky_actions_are_never_covered_or_said(monkeypatch, registry, whatsapp):  # noqa: F811
    whatsapp.driver.reason = "deleting_files_or_data"
    whatsapp.driver.statuses = ["confirmation_required"]

    async def scenario(client, upstreams, calls):
        await _use_control(client)
        _call(upstreams[0], "computer_use_action", {"action": "click", "target_query": "Delete"})
        await _until(lambda: _answers(upstreams[0]))
        _said(upstreams[0], "অনুমতি দিলাম")
        await asyncio.sleep(0.2)
        assert whatsapp.driver.done == [] and "Allow: click Delete?" in _questions(client)[0]["label"]

    _run(monkeypatch, scenario)


class FormDriver:
    def __init__(self) -> None:
        self.filled: list = []

    def read_form(self, private_windows):
        return FormSnapshot(title="Job", hwnd=1, fields=[
            FormField(label="Full name", required=True), FormField(label="Password", private=True),
            FormField(label="Country", kind="choice", value="India", options=["India", "Bangladesh"]),
        ])

    def fill_form(self, values, private_windows):
        self.filled.append([(v.label, v.value) for v in values])
        return [
            FormValueResult(label="Full name", ok=True, value="Rahim"),
            FormValueResult(label="Country", problem="No option 'Mars'.", options=["India", "Bangladesh"]),
        ]


def test_the_same_message_is_asked_for_once_and_a_yes_sends_it():
    from contracts.desktop.models import ComputerUseAction, ComputerUseActionType
    from decision_router.voice.screen_approvals import ScreenApprovals

    approvals = ScreenApprovals()
    enter = ComputerUseAction(action=ComputerUseActionType.PRESS_KEYS, keys=["enter"])
    send = ComputerUseAction(action=ComputerUseActionType.CLICK, target_query="Send")
    first, asked = approvals.ask(enter, chat="Whatsapp", text="ki koro?")
    again, asked_again = approvals.ask(send, chat="Whatsapp", text="ki koro?")
    assert asked and not asked_again and again is first
    assert approvals.waiting_message() is first
    other, asked_other = approvals.ask(send, chat="Whatsapp", text="another message")
    assert asked_other and other is not first and approvals.waiting_message() is None


def test_forms_are_read_and_filled_only_with_control_on(monkeypatch):
    from windows_agent.actions import computer_use

    fake = FormDriver()
    monkeypatch.setattr(computer_use, "computer_use_driver", fake)
    monkeypatch.setattr(form_tool, "private_windows", lambda: set())
    fields = form_tool.use_form("read_form", {}, "dry_run")["fields"]
    assert fields[0] == "[text] Full name = empty (required)"
    assert "private" in fields[1] and "options: India, Bangladesh" in fields[2]

    wanted = {"fields": [{"label": "Full name", "value": "Rahim"}, {"label": "Country", "value": "Mars"}]}
    assert form_tool.use_form("fill_form", wanted, "dry_run")["status"] == "preview" and fake.filled == []
    result = form_tool.use_form("fill_form", wanted, "drive")
    assert (result["ok"], result["filled"], result["submitted"]) == (False, ["Full name"], False)
    assert result["not_filled"][0]["options"] == ["India", "Bangladesh"]
    assert "Rahim" not in result["summary"]
    assert form_tool.use_form("fill_form", {"fields": [{"label": "x"}]}, "drive")["ok"] is False


def test_voice_can_fill_in_a_form(monkeypatch, registry, driver):  # noqa: F811
    seen = []
    monkeypatch.setattr(live_relay, "use_form", lambda name, args, mode: seen.append((name, mode)) or {"ok": True, "summary": "Done"})

    async def scenario(client, upstreams, calls):
        await _use_control(client)
        _call(upstreams[0], "fill_form", {"fields": []})
        await _until(lambda: _answers(upstreams[0]))
        assert seen == [("fill_form", "drive")] and _answers(upstreams[0])[0] == {"ok": True}

    _run(monkeypatch, scenario)
