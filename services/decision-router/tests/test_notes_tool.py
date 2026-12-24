from types import SimpleNamespace
from unittest.mock import patch

import pytest

from contracts.router.models import IntentType, RouteDecision, RouteRequest
from decision_router.api.routes import route
from decision_router.notes_tool import MANAGE_NOTES, _OPERATIONS, build_note_call, is_note_request, is_reading_notes, note_title, run_notes


def _asked(calls: list, ok: bool = True, text: str = "Note saved: Ideas (id 12345678-aaaa)"):
    def call(namespace, tool, args, *, allowed_namespaces):
        calls.append((namespace, tool, args))
        return SimpleNamespace(ok=ok, text=text, error=None if ok else text)

    return call


@pytest.mark.parametrize("args,expected", [
    ({"operation": "add", "title": "বাজার", "content": "- [ ] ডিম"}, ("create_note", {"title": "বাজার", "content": "- [ ] ডিম"})),
    ({"operation": "add", "content": "# Trip plan\nday 1"}, ("create_note", {"title": "Trip plan", "content": "# Trip plan\nday 1"})),
    ({"operation": "append", "item": "trip", "content": "day 2"}, ("append_to_note", {"item": "trip", "text": "day 2"})),
    ({"operation": "change", "item": "trip", "old_text": "day 1", "new_text": ""}, ("update_note", {"item": "trip", "old_text": "day 1", "new_text": ""})),
    ({"operation": "change", "item": "trip", "title": "Tour", "new_text": ""}, ("update_note", {"item": "trip", "title": "Tour"})),
    ({"operation": "search", "text": "hotel", "item": "ignored"}, ("list_notes", {"text": "hotel"})),
    ({"operation": "check_step", "item": "trip", "step": "pack", "done": False}, ("check_note_step", {"item": "trip", "step": "pack", "done": False})),
])
def test_arguments_become_one_tool_call(args, expected):
    assert build_note_call(args) == expected


@pytest.mark.parametrize("args", [{"operation": "burn"}, {"operation": "delete"}, {"operation": "add"}])
def test_unclear_requests_change_nothing(args):
    calls: list = []
    assert not run_notes(args, _asked(calls))["ok"] and not calls


def test_a_failure_is_reported_as_one():
    out = run_notes({"operation": "read", "item": "x"}, _asked([], ok=False, text="Nothing matches 'x'"))
    assert out == {"ok": False, "message": "It did not work: Nothing matches 'x'"}


def test_every_operation_has_its_tool():
    from mcp_hub.namespaces import build_namespaces

    known = {tool.name for tool in build_namespaces()["notes"].list_tools()}
    assert {tool for tool, _ in _OPERATIONS.values()} <= known


@pytest.mark.parametrize("prompt,expected", [
    ("ekta note likho", True), ("আমার নোটগুলো দেখাও", True), ("show my notes", True),
    ("open notepad", False), ("নোটিশটা পড়ো", False), ("notification off koro", False),
])
def test_note_requests_are_recognized(prompt, expected):
    assert is_note_request(prompt) is expected


def test_typed_chat_runs_the_tool_and_hides_ids():
    base = RouteDecision(intent=IntentType.GENERAL_QUERY, confidence=0.9, target_service="llm-chat")
    decision = route._tool_call_to_decision({"name": MANAGE_NOTES, "args": {"operation": "add", "title": "Ideas"}}, base)
    calls: list = []
    with patch.object(route, "run_notes", lambda args: run_notes(args, _asked(calls))):
        answer = route._execute_single_decision(RouteRequest(prompt="note: ideas"), decision)
    assert answer.message == "Note saved: Ideas" and calls[0][:2] == ("notes", "create_note")


def test_titles_for_the_activity_list():
    assert note_title({"operation": "check_step", "item": "Trip"}) == "Notes: check step Trip"
    assert is_reading_notes({"operation": "search"}) and not is_reading_notes({"operation": "add"})


def test_new_lines_written_as_two_characters_become_real_ones():
    _, sent = build_note_call({"operation": "add", "title": "x", "content": r"- [ ] egg\n- [ ] milk"})
    assert sent["content"] == "- [ ] egg\n- [ ] milk"
    _, sent = build_note_call({"operation": "add", "title": "x", "content": "path C:\\new\nsecond line"})
    assert sent["content"] == "path C:\\new\nsecond line"
