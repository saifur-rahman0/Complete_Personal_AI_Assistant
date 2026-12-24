from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient
import pytest
from contracts.memory.models import MemoryTier
from decision_router.classifiers.llm_extractor import build_chat_system_prompt
from decision_router.config import settings
from decision_router.main import app
from decision_router.memory_coordinator import CognitiveMemoryCoordinator
from decision_router.memory_curator import memory_curator
from decision_router.memory_tool import run_memory


def test_build_chat_system_prompt_injects_cognitive_memory():
    prompt = build_chat_system_prompt(
        language_mode="bangla_mixed",
        voice_mode=False,
        memory_context="[Long-Term Memory]\n- [preference] User prefers concise Bangla-English replies",
    )
    assert "Recalled AI Cognitive Memory" in prompt
    assert "User prefers concise Bangla-English replies" in prompt


def test_explicit_remember_and_contextual_prompt_recall():
    coordinator = CognitiveMemoryCoordinator()
    stored_calls = []

    def _fake_post(path, json=None, **kwargs):
        resp = MagicMock()
        if path.endswith("/recall"):
            resp.status_code = 200
            resp.json.return_value = {
                "working": [],
                "short_term": [],
                "long_term": [
                    {
                        "id": "m1",
                        "content": "User's exam is on Friday morning",
                        "category": "fact",
                        "tier": "long_term",
                    }
                ],
                "archival": [],
                "formatted_context": "[Long-Term Memory]\n- [fact] User's exam is on Friday morning",
                "reasoning_trace": ["Loaded 1 LTM fact"],
            }
        elif path.endswith("/memory"):
            stored_calls.append(json)
            resp.status_code = 201
            resp.json.return_value = {"id": "m2", **json}
        else:
            resp.status_code = 200
            resp.json.return_value = {}
        return resp

    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.post.side_effect = _fake_post

    with patch("decision_router.memory_coordinator.httpx.Client", return_value=mock_client):
        saved = coordinator.capture_explicit_fast_memories(
            prompt="Remember that my thesis deadline is May 20",
        )
        assert saved is True
        assert stored_calls[0]["tier"] == MemoryTier.LONG_TERM.value
        assert "thesis deadline is May 20" in stored_calls[0]["content"]

        recalled_block = coordinator.recall_for_prompt(
            "When should I plan my revision?",
            history=[{"role": "user", "text": "Open E:\\StudyNotes"}],
        )
        assert "User's exam is on Friday morning" in recalled_block
        assert "Active Reasoning & Session Focus" in recalled_block
        assert "E:\\StudyNotes" in recalled_block


def _entry(number: int, content: str, **fields) -> dict:
    now = "2026-12-23T10:00:00+00:00"
    return {
        "id": f"id-{number}", "content": content, "category": "fact", "tier": "long_term",
        "source": "auto_learned", "created_at": now, "updated_at": now, **fields,
    }


class FakeMemoryService:
    """Answers like automation-service and remembers what was sent to /apply."""

    def __init__(self, entries: list[dict]) -> None:
        self.entries = entries
        self.applied: list[dict] = []

    def __call__(self, method, path, **kwargs):
        if path.endswith("/apply"):
            self.applied.append(kwargs["json"])
            return {"added": len(kwargs["json"]["operations"])}
        return self.entries


@pytest.fixture
def talking(monkeypatch):
    """A coordinator that learns only when the test says so, with an online model."""
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(settings, "ONLINE_LLM_PROVIDER", "gemini")
    coordinator = CognitiveMemoryCoordinator()
    monkeypatch.setattr(coordinator, "_set_timer", lambda seconds: None)
    return coordinator


def test_a_stretch_of_talk_is_learned_with_one_model_call(talking, monkeypatch):
    service = FakeMemoryService([_entry(1, "GitHub user name is saiful-rahman0"), _entry(2, "User likes tea")])
    monkeypatch.setattr(memory_curator, "_call", service)
    proposal = {
        "focus": "Fixing the memory of the assistant project",
        "changes": [
            {"content": "GitHub user name is saifur-rahman0", "tier": "long_term", "category": "fact", "slot_key": "github_account", "replaces": [1]},
            {"content": "The mail password is hunter2", "tier": "long_term", "category": "fact"},
        ],
        "remove": [
            {"n": 2, "text": "User likes tea", "why": "says it is wrong"},
            {"n": 1, "text": "User loves science fiction"},  # the number of a different memory
            {"n": 99, "text": "User likes tea"},
        ],
    }
    with patch("decision_router.memory_curator.llm_extractor.generate_json", return_value=proposal) as model:
        talking.schedule_learning(user_prompt="amar github username ta vul", assistant_reply="Thik ta ki?")
        talking.schedule_learning(user_prompt="saifur-rahman0 hobe, ar ami cha khai na", assistant_reply="Thik ache.")
        talking.schedule_learning(user_prompt="ok", assistant_reply="Hmm")
        talking.learn_now()
    model.assert_called_once()
    assert "amar github username ta vul" in model.call_args.args[0]
    operations = service.applied[0]["operations"]
    assert [(o["op"], o["id"] or o["replaces"]) for o in operations] == [("add", ["id-1"]), ("archive", "id-2"), ("add", [])]
    assert operations[2]["tier"] == "working"
    assert "hunter2" not in str(operations)


def test_talk_waits_when_the_model_does_not_answer(talking, monkeypatch):
    monkeypatch.setattr(memory_curator, "_call", FakeMemoryService([]))
    talking.schedule_learning(user_prompt="I started a new job at a bank", assistant_reply="Congratulations!")
    with patch("decision_router.memory_curator.llm_extractor.generate_json", return_value=None):
        talking.learn_now()
    with patch("decision_router.memory_curator.llm_extractor.generate_json", return_value={}) as model:
        talking.learn_now()
    assert "new job at a bank" in model.call_args.args[0]


def test_simple_commands_teach_nothing(talking):
    talking.schedule_learning(user_prompt="open notepad for me", assistant_reply="Done", action_taken="app_launch")
    talking.schedule_learning(user_prompt="forget that I like tea", assistant_reply="Forgotten", action_taken="manage_memory")
    assert talking._waiting_turns == []


def test_remember_to_do_something_is_no_fact(talking):
    with patch.object(talking, "store_memory_sync") as store:
        assert talking.capture_explicit_fast_memories(prompt="Remember to call mom") is False
        assert talking.capture_explicit_fast_memories(prompt="save the file on my desktop") is False
    store.assert_not_called()


def test_tidy_keeps_what_the_user_asked_for(monkeypatch):
    entries = [_entry(i, f"Noise number {i}") for i in range(1, 11)]
    entries.append(_entry(11, "Always answer in Bangla", tags=["standing_instruction"]))
    entries.append(_entry(12, "User's name is Saifur Rahman", tier="archival", archived=True))
    service = FakeMemoryService(entries)
    monkeypatch.setattr(memory_curator, "_call", service)
    proposal = {
        "entries": [
            {"content": "User's name is Saifur Rahman.", "tier": "long_term", "category": "fact", "slot_key": "user_name", "from": ["A1"]},
            {"content": "User owns a boat", "tier": "long_term", "category": "fact", "from": []},
        ],
        "drop": [{"n": "1", "why": "noise"}, {"n": "11", "why": "noise"}, {"n": "A1"}],
    }
    with patch("decision_router.memory_curator.llm_extractor.generate_json", return_value=proposal):
        ok, _ = memory_curator.tidy()
    assert ok is True
    request = service.applied[0]
    assert request["organized"] is True
    assert [(o["op"], o["id"] or o["replaces"]) for o in request["operations"]] == [("add", ["id-12"]), ("archive", "id-1")]


def test_a_tidy_that_would_empty_the_memory_is_refused(monkeypatch):
    service = FakeMemoryService([_entry(i, f"Fact number {i}") for i in range(1, 13)])
    monkeypatch.setattr(memory_curator, "_call", service)
    drop_all = {"entries": [], "drop": [{"n": str(i)} for i in range(1, 13)]}
    with patch("decision_router.memory_curator.llm_extractor.generate_json", return_value=drop_all):
        ok, _ = memory_curator.tidy()
    assert ok is False and service.applied == []


def test_manage_memory_says_what_happened():
    calls = []

    def hub(namespace, tool, arguments, **_kwargs):
        calls.append((namespace, tool, arguments))
        return SimpleNamespace(ok=tool != "forget_memory", text="Memory changed", error="Several memories match 'tea'.")

    assert run_memory({"operation": "change", "item": "github", "content": "saifur-rahman0"}, hub)["ok"] is True
    refused = run_memory({"operation": "forget", "item": "tea"}, hub)
    assert refused["ok"] is False and "Nothing was changed" in refused["message"]
    assert run_memory({"operation": "change", "item": "github"}, hub)["ok"] is False
    # The model names nothing older, or puts the words into the wrong field: what is meant is still clear.
    assert run_memory({"operation": "change", "content": "Sister is called Mina"}, hub)["ok"] is True
    run_memory({"operation": "forget", "content": "science fiction"}, hub)
    assert calls[-1][2] == {"item": "science fiction"}
    assert run_memory({"operation": "wipe"}, hub)["ok"] is False
    assert [c[1] for c in calls] == ["change_memory", "forget_memory", "remember_fact", "forget_memory"]
    with patch("decision_router.memory_tool.tidy_memory", return_value={"ok": True, "message": "Memory tidied"}) as tidy:
        assert run_memory({"operation": "organize"}, hub)["message"] == "Memory tidied"
    tidy.assert_called_once()


def test_dispatch_uses_recalled_memory_context():
    client = TestClient(app)
    with patch(
        "decision_router.api.routes.route.memory_coordinator.recall_for_prompt",
        return_value="[Long-Term Memory]\n- [fact] User's name is Saiful",
    ) as recall_mock:
        with patch(
            "decision_router.api.routes.route.llm_extractor.generate_chat_response",
            return_value="Your name is Saiful!",
        ) as chat_mock:
            with patch("decision_router.api.routes.route.memory_coordinator.schedule_learning") as learn_mock:
                res = client.post(
                    "/api/v1/router/dispatch",
                    json={"prompt": "Do you remember my name?"},
                )
    assert res.status_code == 200
    assert res.json()["message"] == "Your name is Saiful!"
    recall_mock.assert_called_once()
    assert "User's name is Saiful" in chat_mock.call_args.kwargs["memory_context"]
    learn_mock.assert_called_once()


def test_a_command_that_was_carried_out_is_no_memory():
    from decision_router.memory_curator import _addition

    def is_kept(content: str) -> bool:
        return _addition({"content": content, "category": "episodic"}, {}, "replaces") is not None

    assert not is_kept("User wants to link the task to book a hotel with the trip plan note on December 24, 2026.")
    assert not is_kept("User asked Jarvis to delete the memory about tea.")
    assert is_kept("User wants to learn Flutter this winter.")
    assert is_kept("User plans to travel to Sylhet on 28 December 2026.")
