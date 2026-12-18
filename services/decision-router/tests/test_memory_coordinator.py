from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient
from contracts.memory.models import MemoryCategory, MemoryTier
from decision_router.classifiers.llm_extractor import build_chat_system_prompt
from decision_router.main import app
from decision_router.memory_coordinator import CognitiveMemoryCoordinator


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
            intent="general_query",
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


def test_continuous_learning_stores_extracted_tiers():
    coordinator = CognitiveMemoryCoordinator()
    saved_payloads = []

    def _fake_store(**kwargs):
        saved_payloads.append(kwargs)
        return {"id": "mem-x"}

    extracted = {
        "working_note": "Debugging invoice PDFs in Downloads",
        "items": [
            {
                "content": "User stores tax receipts under Downloads/Taxes",
                "category": "procedural",
                "tier": "long_term",
                "importance": 0.85,
                "slot_key": "tax_receipts_dir",
                "tags": ["taxes", "files"],
            }
        ],
    }

    with patch("decision_router.memory_coordinator.llm_extractor.extract_learned_memories", return_value=extracted):
        with patch.object(coordinator, "store_memory_sync", side_effect=_fake_store):
            coordinator._run_continuous_learning(
                user_prompt="Keep my tax receipts inside Downloads/Taxes from now on",
                assistant_reply="Got it, I will remember that workflow.",
                history=[],
                intent="general_query",
                action_taken=None,
                source="auto_learned",
            )

    assert len(saved_payloads) == 2
    assert saved_payloads[0]["tier"] == MemoryTier.WORKING
    assert saved_payloads[1]["tier"] == MemoryTier.LONG_TERM
    assert saved_payloads[1]["category"] == MemoryCategory.PROCEDURAL
    assert saved_payloads[1]["metadata"] == {"slot_key": "tax_receipts_dir"}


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
