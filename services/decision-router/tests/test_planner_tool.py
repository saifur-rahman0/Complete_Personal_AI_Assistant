from datetime import datetime
from types import SimpleNamespace

import pytest

from contracts.router.models import IntentType, RouteRequest
from decision_router.api.routes.route import _tool_call_to_decision, classify_prompt
from decision_router import planner_tool
from decision_router.memory_coordinator import is_standing_instruction
from decision_router.notes_tool import run_notes
from decision_router.planner_tool import _OPERATIONS, build_planner_call, is_planner_request, repeat_label, run_planner, without_ids
from decision_router.voice.live_relay import build_live_setup_payload
from mcp_hub.namespaces import build_namespaces


def test_every_operation_uses_an_existing_tool_and_argument():
    tools = {t.name: t.input_schema["properties"] for t in build_namespaces()["tasks"].list_tools()}
    for operation, (tool, fields) in _OPERATIONS.items():
        assert set(fields.values()) <= set(tools[tool]), operation


def test_model_arguments_become_tool_arguments():
    tool, args = build_planner_call(
        {"operation": "add_reminder", "title": "ওষুধ", "time_iso": "2026-12-24T09:00:00", "repeat": "weekly", "repeat_weekdays": [6]}
    )
    assert tool == "create_reminder"
    assert args["repeat"] == {"frequency": "weekly", "interval": 1, "weekdays": [6]}
    assert datetime.fromisoformat(args["trigger_at"]) == datetime(2026, 12, 24, 9).astimezone()

    tool, args = build_planner_call({"operation": "change_task", "item": "bill", "due_iso": "none", "repeat": "none"})
    assert (tool, args) == ("update_todo", {"item": "bill", "due_at": None, "repeat": None})


@pytest.mark.parametrize(("due", "all_day"), [("2026-12-24T23:59:00+06:00", True), ("2026-12-24", True), ("2026-12-24T15:00:00", None)])
def test_a_day_without_a_clock_time_is_a_whole_day(due, all_day):
    _, args = build_planner_call({"operation": "add_task", "title": "오ষুধ কেনা", "due_iso": due})
    assert args.get("all_day") is all_day
    assert args["title"] == "ওষুধ কেনা"


def test_people_do_not_see_ids():
    assert repeat_label({"frequency": "hourly", "interval": 2}) == "every 2 hours"
    assert repeat_label({"frequency": "daily"}) == "daily"
    assert without_ids("- Pay | open (id 0175eb6e-2579-4009-8b64-658352bbfb0c)") == "- Pay | open"


@pytest.mark.parametrize(
    "args", [{"operation": "explode"}, {"operation": "delete_task"}, {"operation": "add_reminder", "title": "x", "time_iso": "8 PM"}]
)
def test_senseless_requests_never_reach_the_hub(args):
    outcome = run_planner(args, call_tool=lambda *a, **k: pytest.fail("must not be called"))
    assert outcome["ok"] is False and outcome["message"].startswith("Nothing was changed")


def test_a_refusal_is_reported_as_one():
    refused = SimpleNamespace(ok=False, error="Several items match 'water'.", text="")
    outcome = run_planner({"operation": "delete_reminder", "item": "water"}, call_tool=lambda *a, **k: refused)
    assert outcome == {"ok": False, "message": "Nothing was changed: Several items match 'water'."}


@pytest.mark.parametrize(
    "prompt",
    ["delete my 6am reminder", "remind me every day at 9 to drink water", "আমার রিমাইন্ডারগুলো দেখাও", "সব টাস্ক দেখাও", "reminder ta delete koro"],
)
def test_requests_beyond_one_simple_reminder_go_to_the_model(prompt):
    assert is_planner_request(prompt)
    assert classify_prompt(RouteRequest(prompt=prompt)).intent == IntentType.GENERAL_QUERY


def test_a_simple_reminder_stays_on_the_fast_path():
    decision = classify_prompt(RouteRequest(prompt="Remind me to call Rahim at 6 PM"))
    assert (decision.intent, decision.structured_action) == (IntentType.REMINDER, "create_reminder")


def test_repeat_survives_the_typed_chat_path():
    base = classify_prompt(RouteRequest(prompt="hello"))
    call = {"name": "create_reminder", "args": {"title": "Water", "trigger_at_iso": "2026-12-24T09:00:00+06:00", "repeat": "hourly", "repeat_every": 2}}
    assert _tool_call_to_decision(call, base).structured_payload["repeat"] == {"frequency": "hourly", "interval": 2}


def test_voice_model_gets_the_tool():
    setup = build_live_setup_payload(model_name="gemini-4-live")["setup"]
    names = {d["name"] for t in setup["tools"] for d in t.get("functionDeclarations", [])}
    assert "manage_planner" in names and "create_reminder" not in names  # two tools for one thing confuse the model


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("তুমি এই সেভ করার আগে সবসময় জিজ্ঞাসা করবা কোথায় সেভ করব।", True),
        ("তুমি সবসময় কাজটা শেষ হইছে কিনা কনফার্ম হয়ে দেন বলবা", True),
        ("Always ask me before you delete a file", True),
        ("আমি সবসময় রাতে কাজ করি", False),
        ("I always work late", False),
    ],
)
def test_standing_instructions_are_recognised(text, expected):
    assert is_standing_instruction(text) is expected


def test_a_note_the_user_named_is_linked_when_the_model_forgets_it():
    calls = []

    def call(namespace, tool, args, **_):
        calls.append((namespace, tool, args))
        titles = [{"id": "n-1", "title": "Trip"}, {"id": "n-2", "title": "Trip plan"}]
        return SimpleNamespace(ok=True, text="ok", error=None, data={"items": titles})

    task = {"operation": "add_task", "title": "ticket"}
    run_planner(task, call, said="amar trip plan note er sathe ekta task add koro: ticket")
    assert calls[-1] == ("tasks", "create_todo", {"title": "ticket", "note": "n-2"})
    run_planner(task, call, said="add a task: ticket")
    assert calls[-1][2] == {"title": "ticket"} and len(calls) == 3  # no note was mentioned, so none was looked up
    run_planner({**task, "note": "Trip"}, call, said="Trip plan note")
    assert calls[-1][2]["note"] == "Trip"


def test_a_reminder_takes_its_time_from_any_time_field_and_never_invents_one():
    _, args = build_planner_call({"operation": "add_reminder", "title": "x", "due_iso": "2030-01-01T09:00:00+06:00"})
    assert args["trigger_at"] == "2030-01-01T09:00:00+06:00"
    with pytest.raises(ValueError, match="when it should ring"):
        build_planner_call({"operation": "add_reminder", "title": "x"})


@pytest.fixture
def hub(monkeypatch):
    calls = []
    monkeypatch.setattr(planner_tool, "_recent_note", ("", 0.0))

    def call(namespace, tool, args, **_):
        calls.append((tool, args))
        return SimpleNamespace(ok=True, text="ok", error=None, data={"items": []})

    call.calls = calls
    return call


def test_a_reminder_about_the_note_just_made_is_linked(hub):
    run_notes({"operation": "add", "title": "Today's System Faults", "content": "- [ ] music"}, hub)
    outcome = run_planner({"operation": "add_reminder", "title": "Check system faults", "time_iso": "2030-01-01T12:00:00+06:00"}, hub)
    assert hub.calls[-1][1]["note"] == "Today's System Faults" and "hint" not in outcome


def test_another_reminder_is_not_linked_but_the_model_hears_of_the_note(hub):
    run_notes({"operation": "add", "title": "Shopping list", "content": "milk"}, hub)
    outcome = run_planner({"operation": "add_reminder", "title": "Call Rahim", "time_iso": "2030-01-01T12:00:00+06:00"}, hub)
    assert "note" not in hub.calls[-1][1] and "Shopping list" in outcome["hint"]


def test_an_old_note_is_no_longer_meant(hub, monkeypatch):
    run_notes({"operation": "add", "title": "System faults", "content": "x"}, hub)
    monkeypatch.setattr(planner_tool, "_RECENT_NOTE_S", 0.0)
    outcome = run_planner({"operation": "add_task", "title": "Check system faults"}, hub)
    assert "note" not in hub.calls[-1][1] and "hint" not in outcome


def test_bangla_titles_are_compared_too():
    assert planner_tool._is_about("বাজারের তালিকা দেখা", "বাজারের তালিকা")
    assert not planner_tool._is_about("মাকে ফোন করা", "বাজারের তালিকা")
