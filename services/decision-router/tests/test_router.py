import time
from fastapi.testclient import TestClient
import pytest
from contracts.router.models import IntentType, RouteRequest
from decision_router.classifiers.system_one import system_one_classifier
from decision_router.main import create_app


from decision_router.config import settings


@pytest.fixture(autouse=True)
def disable_neural_for_router_tests(monkeypatch):
    """Ensures test_router.py tests run fast offline heuristics."""
    monkeypatch.setattr(settings, "USE_NEURAL_LAYA", False)
    monkeypatch.setattr(settings, "USE_DECISION_SUPERVISOR", False)


@pytest.fixture
def client():
    app = create_app()
    return TestClient(app)


def test_health_endpoints(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["service"] == "decision-router"

    res_ready = client.get("/ready")
    assert res_ready.status_code == 200
    assert res_ready.json()["status"] == "ok"


def test_system_one_sub_50ms_latency():
    req = RouteRequest(prompt="Organize my downloads folder")
    start = time.perf_counter()
    decision = system_one_classifier.classify(req)
    duration_ms = (time.perf_counter() - start) * 1000

    # Must be sub-50ms (System One standard)
    assert duration_ms < 50.0
    assert decision.intent == IntentType.FILE_MANAGEMENT
    assert decision.structured_action == "organize_folder"


def test_classify_file_organize(client):
    res = client.post("/api/v1/router/classify", json={"prompt": "Please organize my downloads folder"})
    assert res.status_code == 200
    data = res.json()
    assert data["intent"] == "file_management"
    assert data["structured_action"] == "organize_folder"
    assert "downloads" in data["structured_payload"]["directory_path"].lower()


def test_classify_file_search(client):
    res = client.post("/api/v1/router/classify", json={"prompt": "Find all pdf files in documents"})
    assert res.status_code == 200
    data = res.json()
    assert data["intent"] == "file_management"
    assert data["structured_action"] == "search_files"
    assert data["structured_payload"]["pattern"] == "*.pdf"
    assert "documents" in data["structured_payload"]["directory_path"].lower()


def test_classify_file_move(client):
    res = client.post("/api/v1/router/classify", json={"prompt": "Move report.pdf from downloads to documents"})
    assert res.status_code == 200
    data = res.json()
    assert data["intent"] == "file_management"
    assert data["structured_action"] == "move_file"


def test_classify_reminder(client):
    res = client.post("/api/v1/router/classify", json={"prompt": "Remind me to take medication at 8 PM"})
    assert res.status_code == 200
    data = res.json()
    assert data["intent"] == "reminder"
    assert data["target_service"] == "automation-service"


def test_classify_web_research(client):
    res = client.post("/api/v1/router/classify", json={"prompt": "Search the web for latest quantum computing breakthroughs"})
    assert res.status_code == 200
    data = res.json()
    assert data["intent"] == "web_research"
    assert data["target_service"] == "web-research"


def test_classify_general_chat(client):
    res = client.post("/api/v1/router/classify", json={"prompt": "What is the capital of France?"})
    assert res.status_code == 200
    data = res.json()
    assert data["intent"] == "general_query"
    assert data["requires_deep_reasoning"] is True


def test_dispatch_conversational_greeting(client):
    res = client.post("/api/v1/router/dispatch", json={"prompt": "hi"})
    assert res.status_code == 200
    data = res.json()
    assert data["decision"]["intent"] == "general_query"
    assert "Hello! I am Jarvis" in data["message"]


def test_dispatch_web_research(client):
    from unittest.mock import MagicMock, patch

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "id": "mock-report-id",
        "query": "latest quantum computing breakthroughs",
        "summary": "Quantum computing is advancing with new topological qubits.",
        "key_findings": ["Topological qubits show high stability."],
        "sources": [],
        "created_at": "2026-09-29T12:00:00Z",
    }
    mock_resp.raise_for_status = MagicMock()

    mock_client_instance = MagicMock()
    mock_client_instance.post.return_value = mock_resp
    mock_client_instance.__enter__.return_value = mock_client_instance
    mock_client_instance.__exit__.return_value = None

    with patch("decision_router.api.routes.route.httpx.Client", return_value=mock_client_instance):
        res = client.post(
            "/api/v1/router/dispatch",
            json={"prompt": "Search the web for latest quantum computing breakthroughs"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["decision"]["intent"] == "web_research"
        assert "Quantum computing is advancing" in data["message"]


def test_classify_desktop_telemetry(client):
    res = client.post("/api/v1/router/classify", json={"prompt": "Check my system status and battery level"})
    assert res.status_code == 200
    data = res.json()
    assert data["intent"] == "desktop_automation"
    assert data["target_service"] == "windows-agent"
    assert data["structured_action"] == "system_telemetry"


def test_classify_desktop_app_launch(client):
    res = client.post("/api/v1/router/classify", json={"prompt": "Please open notepad"})
    assert res.status_code == 200
    data = res.json()
    assert data["intent"] == "desktop_automation"
    assert data["target_service"] == "windows-agent"
    assert data["structured_action"] == "app_launch"
    assert data["structured_payload"]["app_name"] == "notepad"


def test_dispatch_desktop_automation(client):
    from unittest.mock import MagicMock, patch

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "id": "mock-desktop-task-id",
        "title": "Desktop Action: System Telemetry",
        "description": "Check my system status",
        "target_device": "windows",
        "priority": "normal",
        "status": "pending",
        "payload": {"action": "system_telemetry"},
        "created_at": "2026-09-29T12:00:00Z",
        "updated_at": "2026-09-29T12:00:00Z",
    }
    mock_resp.raise_for_status = MagicMock()

    mock_client_instance = MagicMock()
    mock_client_instance.post.return_value = mock_resp
    mock_client_instance.__enter__.return_value = mock_client_instance
    mock_client_instance.__exit__.return_value = None

    with patch("decision_router.api.routes.route.httpx.Client", return_value=mock_client_instance):
        res = client.post(
            "/api/v1/router/dispatch",
            json={"prompt": "Check my system status"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["decision"]["intent"] == "desktop_automation"
        assert "Dispatched desktop task" in data["message"]
        assert data["task"]["id"] == "mock-desktop-task-id"


def test_llm_extractor_gemini_online():
    from unittest.mock import MagicMock, patch
    from decision_router.classifiers.llm_extractor import llm_extractor
    from decision_router.config import settings

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "candidates": [
            {
                "content": {
                    "parts": [{"text": "Hello! I am Jarvis running on Google Gemini."}]
                }
            }
        ]
    }
    mock_resp.raise_for_status = MagicMock()

    mock_client = MagicMock()
    mock_client.post.return_value = mock_resp
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = None

    with patch.object(settings, "GEMINI_API_KEY", "test-gemini-key"):
        with patch("decision_router.classifiers.llm_extractor.httpx.Client", return_value=mock_client):
            reply = llm_extractor.generate_chat_response("hi")
            assert reply == "Hello! I am Jarvis running on Google Gemini."


def test_llm_extractor_groq_online():
    from unittest.mock import MagicMock, patch
    from decision_router.classifiers.llm_extractor import llm_extractor
    from decision_router.config import settings

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [
            {
                "message": {"content": "Hello! Ultra-fast response from Groq Llama 3.3."}
            }
        ]
    }
    mock_resp.raise_for_status = MagicMock()

    mock_client = MagicMock()
    mock_client.post.return_value = mock_resp
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = None

    with patch.object(settings, "GEMINI_API_KEY", None):
        with patch.object(settings, "GROQ_API_KEY", "test-groq-key"):
            with patch("decision_router.classifiers.llm_extractor.httpx.Client", return_value=mock_client):
                reply = llm_extractor.generate_chat_response("hello")
                assert reply == "Hello! Ultra-fast response from Groq Llama 3.3."


def test_router_defaults_and_gemini4_thinking_config():
    from unittest.mock import MagicMock, patch
    from decision_router.classifiers.llm_extractor import LLMToolExtractor
    from decision_router.config import RouterSettings, settings

    fresh_defaults = RouterSettings(_env_file=None)
    assert fresh_defaults.USE_NEURAL_LAYA is False
    assert fresh_defaults.GEMINI_MODEL == "gemini-flash-lite-latest"

    extractor = LLMToolExtractor()
    unavailable_resp = MagicMock()
    unavailable_resp.status_code = 503
    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": "Fallback ok!"}]}}]
    }
    ok_resp.raise_for_status = MagicMock()

    mock_client = MagicMock()
    mock_client.post.side_effect = [unavailable_resp, ok_resp]
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = None

    with patch.object(settings, "GEMINI_API_KEY", "test-gemini-key"):
        with patch.object(settings, "GEMINI_MODEL", "gemini-4-hydrogen"):
            with patch("decision_router.classifiers.llm_extractor.httpx.Client", return_value=mock_client):
                reply = extractor.generate_chat_response("hello")
                assert reply == "Fallback ok!"
                first_call = mock_client.post.call_args_list[0]
                assert "key=" not in first_call.args[0]
                first_call_json = first_call.kwargs["json"]
                assert first_call_json["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "LOW"}
                assert "gemini-4-hydrogen" not in extractor._get_gemini_models()
                assert extractor._get_gemini_models()[0] == "gemini-flash-lite-latest"

    extracted = extractor._extract_candidate_text({
        "candidates": [{
            "content": {
                "parts": [
                    {"text": "internal reasoning", "thought": True},
                    {"text": "Final answer!"},
                ]
            }
        }]
    })
    assert extracted == "Final answer!"


def test_conversational_quick_tools_classification(client):
    cases = [
        ("Schedule reminder to backup project in 10 minutes", "reminder", "create_reminder"),
        ("Web research about Flutter desktop", "web_research", "search_web"),
        ("Check my CPU and RAM", "desktop_automation", "system_telemetry"),
        ("Open windows terminal", "desktop_automation", "app_launch"),
        ("Preview folder clean", "file_management", "organize_folder"),
    ]
    for prompt, expected_intent, expected_action in cases:
        res = client.post("/api/v1/router/classify", json={"prompt": prompt})
        assert res.status_code == 200
        body = res.json()
        assert body["intent"] == expected_intent, f"{prompt} -> {body}"
        assert body["structured_action"] == expected_action, f"{prompt} -> {body}"


def test_gemini_decision_2_multi_agent_supervisor_and_character_api(client, monkeypatch):
    from unittest.mock import MagicMock, patch
    from decision_router.classifiers.gemini_decision import gemini_decision_supervisor

    monkeypatch.setattr(settings, "USE_DECISION_SUPERVISOR", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(gemini_decision_supervisor, "_down_until", 0.0)

    decision_resp = MagicMock()
    decision_resp.status_code = 200
    decision_resp.raise_for_status = MagicMock()
    decision_resp.json.return_value = {
        "answers": {
            "primary_agent": {"choice": "file_agent", "confidence": 0.94, "type": "choice"},
            "multi_agent": {"noul": 0.92, "confidence": 0.92, "type": "noul"},
            "needs_file_agent": {"noul": 0.95, "confidence": 0.95, "type": "noul"},
            "needs_desktop_agent": {"noul": 0.91, "confidence": 0.91, "type": "noul"},
            "needs_research_agent": {"noul": 0.04, "confidence": 0.96, "type": "noul"},
            "needs_scheduler_agent": {"noul": 0.02, "confidence": 0.98, "type": "noul"},
            "priority": {"choice": "high", "confidence": 0.85, "type": "choice"},
            "requires_deep_extraction": {"noul": 0.1, "confidence": 0.9, "type": "noul"},
            "requires_approval": {"noul": 0.05, "confidence": 0.95, "type": "noul"},
        }
    }
    mock_client = MagicMock()
    mock_client.post.return_value = decision_resp
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = None

    with patch("decision_router.classifiers.gemini_decision.httpx.Client", return_value=mock_client):
        res = client.post(
            "/api/v1/router/classify",
            json={"prompt": "Find all PDFs in Downloads and also check my CPU"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["priority"] == "high"
        assert "file_agent" in body["multi_agent_roles"]
        assert "desktop_agent" in body["multi_agent_roles"]

    # Character profile & agent dashboard status endpoints
    char_res = client.patch(
        "/api/v1/router/character",
        json={"name": "Ayla", "mood": "happy", "awareness_enabled": True, "camera_awareness_enabled": False},
    )
    assert char_res.status_code == 200
    assert char_res.json()["name"] == "Ayla"
    assert char_res.json()["mood"] == "happy"

    status_res = client.get("/api/v1/router/agents/status")
    assert status_res.status_code == 200
    st = status_res.json()
    roles = {w["role"] for w in st["workers"]}
    assert {"supervisor", "file_agent", "desktop_agent", "research_agent", "scheduler_agent", "awareness_agent"}.issubset(roles)
    assert st["character"]["name"] == "Ayla"
    # Restore default name for clean test isolation
    client.patch("/api/v1/router/character", json={"name": "Jarvis", "mood": "calm"})


def test_bangla_time_reminder_and_copy_folder_routing(client):
    from datetime import datetime
    from decision_router.classifiers.llm_extractor import build_chat_system_prompt

    # 1. System prompt injects exact PC local timezone & tool honesty rule
    sys_prompt = build_chat_system_prompt()
    assert "Current Local Date & Time on User's PC:" in sys_prompt
    assert "UTC" in sys_prompt

    # 2. Local clock query returns real PC local time with 0 tokens
    t_res = client.post("/api/v1/router/dispatch", json={"prompt": "এখন কয়টা বাজে?"})
    assert t_res.status_code == 200
    expected_hour = datetime.now().astimezone().strftime("%I").lstrip("0")
    assert expected_hour in t_res.json()["message"]

    # 3. Bangla reminder ("আটটা ছয় মিনিটে ডাক দিও") routes cleanly with parsed local 8:06
    r_res = client.post(
        "/api/v1/router/classify",
        json={"prompt": "আচ্ছা তুমি এবার আটটা ছয় মিনিটে ডাক দিও তো একটু।"},
    )
    assert r_res.status_code == 200
    r_body = r_res.json()
    assert r_body["intent"] == "reminder"
    assert r_body["structured_action"] == "create_reminder"
    assert r_body["structured_payload"]["parsed_time_explicit"] is True
    local_dt = datetime.fromisoformat(r_body["structured_payload"]["trigger_at_local"])
    assert local_dt.hour in (8, 20)
    assert local_dt.minute == 6

    # 4. Copy & create folder in English + Bangla resolve F:\Temporary and history paths
    c1 = client.post(
        "/api/v1/router/classify",
        json={"prompt": "create Temporary folder in F drive"},
    ).json()
    assert c1["intent"] == "file_management"
    assert c1["structured_action"] == "create_folder"
    assert c1["structured_payload"]["directory_path"] == r"F:\Temporary"

    c2 = client.post(
        "/api/v1/router/classify",
        json={
            "prompt": "এফ ড্রাইভের Temporary ফোল্ডারে এই ভিডিও ফাইলগুলো কপি করে দাও",
            "history": [
                {
                    "role": "assistant",
                    "text": "• [demo.mp4](file:///C:/Users/Saifu/Downloads/demo.mp4) — 3.5 MB",
                }
            ],
        },
    ).json()
    assert c2["intent"] == "file_management"
    assert c2["structured_action"] == "copy_file"
    assert c2["structured_payload"]["destination_path"] == r"F:\Temporary"





