"""Memories are deleted for good only after the user said yes in a later message."""

from types import SimpleNamespace

import pytest

from decision_router import memory_tool
from decision_router.memory_deletion import MemoryDeletions, is_yes
from decision_router.memory_tool import is_memory_deletion_request, run_memory


@pytest.fixture
def service(monkeypatch):
    calls: list[tuple] = []

    def call(method, path, body=None):
        calls.append((method, path, body))
        removed = 5 if body and body["confirmed"] else 0
        return {"removable": 5, "kept": 2, "removed": removed}

    monkeypatch.setattr(memory_tool, "memory_deletions", MemoryDeletions(call))
    monkeypatch.setattr(memory_tool, "_learn_what_was_just_said", lambda: None)
    return calls


def _find(_namespace, tool, args, **_):
    assert tool == "find_memory"
    return SimpleNamespace(ok=True, text="", error=None, data={"id": f"id-{args['item']}", "content": f"User likes {args['item']}"})


def _run(operation, turn, **args):
    return run_memory({"operation": operation, **args}, _find, turn=turn)


def test_a_named_memory_goes_after_the_yes(service):
    asked = _run("delete", "1", item="tea")
    assert asked["ok"] and "User likes tea" in asked["message"] and service == []
    _run("delete", "1", item="coffee")  # named in the same message, so both wait together
    assert not _run("confirm_delete", "1")["ok"] and service == []  # the model cannot answer for the user
    assert not _run("confirm_delete", "")["ok"] and service == []
    assert _run("confirm_delete", "2")["ok"]
    assert [path for _, path, _ in service] == ["/api/v1/memory/id-tea", "/api/v1/memory/id-coffee"]
    assert not _run("confirm_delete", "3")["ok"] and len(service) == 2  # once only


def test_a_new_question_replaces_the_old_one(service):
    _run("delete", "1", item="tea")
    _run("clean_archive", "2")
    assert "5 archived" in _run("confirm_delete", "3")["message"]
    assert service[-1] == ("POST", "/api/v1/memory/archive/clean", {"confirmed": True, "everything": False})
    assert all(method == "POST" for method, _, _ in service)


def test_emptying_the_archive_says_that_facts_go_too(service):
    assert "facts" in _run("empty_archive", "1")["message"]
    _run("confirm_delete", "2")
    assert service[-1][2] == {"confirmed": True, "everything": True}


def test_a_yes_of_another_conversation_does_not_count(service):
    _run("clean_archive", "1")
    assert not run_memory({"operation": "confirm_delete"}, _find, conversation="voice_1", turn="9")["ok"]


@pytest.mark.parametrize("words", ["yes", "Ha, delete koro", "হ্যাঁ", "হ্যাঁ, ডিলিট করে দাও।", "ok", "হ্যাঁ সব মুছে দাও"])
def test_a_clear_yes(words):
    assert is_yes(words)


@pytest.mark.parametrize("words", ["na", "না", "delete koro na", "yes but keep the one about tea", "", "ha, ar kalke 5 tay reminder dao to amake"])
def test_everything_else_is_no_yes(words):
    assert not is_yes(words)


def test_deleting_memories_reaches_the_model_and_other_requests_do_not():
    assert is_memory_deletion_request("archive memory gula delete koro")
    assert is_memory_deletion_request("অপ্রয়োজনীয় মেমোরি ডিলিট করো")
    assert not is_memory_deletion_request("delete the file budget.pdf")
    assert not is_memory_deletion_request("what is in your memory?")
