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

    # Character profile & agent dashboard status endpoints (preserve original profile state)
    orig_char = client.get("/api/v1/router/character").json()
    try:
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
    finally:
        client.patch(
            "/api/v1/router/character",
            json={
                "name": orig_char["name"],
                "mood": orig_char["mood"],
                "awareness_enabled": orig_char["awareness_enabled"],
                "camera_awareness_enabled": orig_char["camera_awareness_enabled"],
            },
        )


def test_bangla_time_reminder_and_copy_folder_routing(client, monkeypatch):
    from datetime import datetime
    from unittest.mock import MagicMock, patch
    from decision_router.classifiers.llm_extractor import build_chat_system_prompt

    # 1. System prompt injects exact PC local timezone & tool honesty rule
    sys_prompt = build_chat_system_prompt()
    assert "Current Local Date & Time on User's PC:" in sys_prompt
    assert "UTC" in sys_prompt

    # 2. Local clock query returns real PC local time with 0 tokens (mini fast-path)
    t_res = client.post("/api/v1/router/dispatch", json={"prompt": "এখন কয়টা বাজে?"})
    assert t_res.status_code == 200
    expected_hour = datetime.now().astimezone().strftime("%I").lstrip("0")
    assert expected_hour in t_res.json()["message"]

    # 3. Bangla natural reminder uses Gemini Native Tool Calling -> calls automation-service
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    rem_tool_resp = MagicMock()
    rem_tool_resp.status_code = 200
    rem_tool_resp.raise_for_status = MagicMock()
    rem_tool_resp.json.return_value = {
        "candidates": [{
            "content": {
                "parts": [{
                    "functionCall": {
                        "name": "create_reminder",
                        "args": {"title": "ডাক দিতে হবে", "trigger_at_iso": "2026-12-18T20:06:00+06:00"},
                    }
                }]
            }
        }]
    }
    mock_http = MagicMock()
    mock_http.post.return_value = rem_tool_resp
    mock_http.__enter__.return_value = mock_http
    mock_http.__exit__.return_value = None

    rem_post_resp = MagicMock()
    rem_post_resp.status_code = 201
    rem_post_resp.raise_for_status = MagicMock()
    rem_post_resp.json.return_value = {
        "id": "rem-bn-1",
        "title": "ডাক দিতে হবে",
        "trigger_at": "2026-12-18T14:06:00+00:00",
    }
    mock_auto = MagicMock()
    mock_auto.post.return_value = rem_post_resp
    mock_auto.__enter__.return_value = mock_auto
    mock_auto.__exit__.return_value = None

    with patch("decision_router.memory_coordinator.memory_coordinator.recall_for_prompt", return_value=""), \
         patch("httpx.Client", side_effect=lambda *a, **kw: mock_auto if kw.get("base_url") else mock_http):
        d_rem = client.post(
            "/api/v1/router/dispatch",
            json={"prompt": "আচ্ছা তুমি এবার আটটা ছয় মিনিটে ডাক দিও তো একটু।"},
        )
        assert d_rem.status_code == 200
        body_rem = d_rem.json()
        assert body_rem["decision"]["intent"] == "reminder"
        assert "Scheduled reminder" in body_rem["message"]
        reminder_calls = [c.kwargs["json"] for c in mock_auto.post.call_args_list if c.args and c.args[0] == "/api/v1/reminders"]
        assert reminder_calls and reminder_calls[0]["trigger_at"].startswith("2026-12-18T14:06:00")

    # 4. Bangla folder copy via Gemini Native Tool Calling dispatches copy_file task with F:\Temporary
    copy_tool_resp = MagicMock()
    copy_tool_resp.status_code = 200
    copy_tool_resp.raise_for_status = MagicMock()
    copy_tool_resp.json.return_value = {
        "candidates": [{
            "content": {
                "parts": [{
                    "functionCall": {
                        "name": "copy_files",
                        "args": {
                            "destination_path": r"F:\Temporary",
                            "source_paths": [r"C:\Users\Saifu\Downloads\demo.mp4"],
                        },
                    }
                }]
            }
        }]
    }
    mock_http_copy = MagicMock()
    mock_http_copy.post.return_value = copy_tool_resp
    mock_http_copy.__enter__.return_value = mock_http_copy
    mock_http_copy.__exit__.return_value = None

    task_resp = MagicMock()
    task_resp.status_code = 201
    task_resp.raise_for_status = MagicMock()
    task_resp.json.return_value = {
        "id": "task-copy-99",
        "title": "File Action: Copy File",
        "status": "completed",
        "priority": "normal",
        "target_device": "windows",
        "result_summary": "Copied 1 item into [Temporary](F:\\Temporary).",
        "created_at": "2026-12-18T14:40:00Z",
        "updated_at": "2026-12-18T14:40:01Z",
    }
    mock_task_cli = MagicMock()
    mock_task_cli.post.return_value = task_resp
    mock_task_cli.__enter__.return_value = mock_task_cli
    mock_task_cli.__exit__.return_value = None

    with patch("decision_router.memory_coordinator.memory_coordinator.recall_for_prompt", return_value=""), \
         patch("httpx.Client", side_effect=lambda *a, **kw: mock_task_cli if kw.get("base_url") else mock_http_copy), \
         patch("decision_router.api.routes.route._wait_for_task_completion", return_value=None):
        d_copy = client.post(
            "/api/v1/router/dispatch",
            json={
                "prompt": "এফ ড্রাইভের Temporary ফোল্ডারে এই ভিডিও ফাইলগুলো কপি করে দাও",
                "history": [{"role": "assistant", "text": "• [demo.mp4](file:///C:/Users/Saifu/Downloads/demo.mp4) — 3.5 MB"}],
            },
        )
        assert d_copy.status_code == 200
        task_calls = [c.kwargs["json"] for c in mock_task_cli.post.call_args_list if c.args and c.args[0] == "/api/v1/tasks"]
        assert task_calls
        sent_task = task_calls[0]
        assert sent_task["payload"]["action"] == "copy_file"
        assert sent_task["payload"]["destination_path"] == r"F:\Temporary"
        assert r"C:\Users\Saifu\Downloads\demo.mp4" in sent_task["payload"]["source_paths"]


def test_compound_create_and_copy_never_drops_copy_and_worker_reconciles(client, monkeypatch):
    from unittest.mock import MagicMock, patch
    from decision_router.agents.orchestrator import agent_orchestrator

    # If file parameter extractor mistakenly picks create_folder on a create+copy prompt,
    # route.classify_prompt must reject create_folder so tool calling handles copy_files.
    with patch(
        "decision_router.api.routes.route.llm_extractor.extract_file_parameters",
        return_value={"action": "create_folder", "directory_path": r"F:\Saifur"},
    ):
        res = client.post(
            "/api/v1/router/classify",
            json={"prompt": "Create a folder named Saifur in the F drive and copy all video files from Downloads into it"},
        )
        assert res.status_code == 200
        assert res.json()["structured_action"] != "create_folder"

    # Worker state marked 'working' reconciles cleanly back to 'idle' once task-service has no active task
    agent_orchestrator.mark_worker_started("file_agent", task_id="t-done-1", task_title="File Action: Create Folder")
    mock_tasks_resp = MagicMock()
    mock_tasks_resp.status_code = 200
    mock_tasks_resp.json.return_value = {
        "items": [
            {"id": "t-done-1", "title": "File Action: Create Folder", "status": "completed", "agent_role": "file_agent"}
        ]
    }
    mock_cli = MagicMock()
    mock_cli.get.return_value = mock_tasks_resp
    mock_cli.__enter__.return_value = mock_cli
    mock_cli.__exit__.return_value = None

    with patch("decision_router.agents.orchestrator.httpx.Client", return_value=mock_cli):
        st = agent_orchestrator.list_status()
        file_w = next(w for w in st["workers"] if w["role"] == "file_agent")
        assert file_w["state"] == "idle"
        assert file_w["current_task_id"] is None


def test_proactive_cpu_cooldown_and_conversational_due_reminder(client):
    from unittest.mock import MagicMock, patch
    from decision_router.api.routes import agents as agents_route

    # Clean title extraction strips robotic "Set a reminder for X to" prefix
    rem_cls = client.post(
        "/api/v1/router/classify",
        json={"prompt": "Set a reminder for 9:45 pm to get up from the table"},
    ).json()
    assert rem_cls["intent"] == "reminder"
    assert rem_cls["structured_payload"]["title"] == "Get up from the table"

    # Reset server-side proactive cooldown state
    agents_route._LAST_REASON_CHECKIN_AT.clear()

    snap = {
        "device_id": "windows",
        "active_window_title": "VS Code",
        "active_app_category": "coding",
        "continuous_active_minutes": 10.0,
        "idle_seconds": 1.0,
        "cpu_percent": 98.0,
        "ram_percent": 75.0,
        "battery_percent": 60,
        "is_charging": True,
    }
    with patch("decision_router.api.routes.agents.memory_coordinator.recall_for_prompt", return_value=""), \
         patch("decision_router.api.routes.agents.gemini_decision_supervisor.evaluate_proactive_checkin", return_value={"should_speak": True, "mood": "caring", "urgency": "normal"}), \
         patch("decision_router.api.routes.agents.llm_extractor.generate_chat_response", return_value="CPU একটু বেশি চলছে, খেয়াল রেখো।"), \
         patch("decision_router.api.routes.agents.agent_orchestrator.push_gateway_event"):
        first = client.post("/api/v1/router/proactive/evaluate", json={"snapshot": snap})
        assert first.status_code == 200
        assert first.json()["triggered"] is True

        # Second high-CPU check within 60 minutes must be blocked even without caller cooldown
        second = client.post("/api/v1/router/proactive/evaluate", json={"snapshot": snap})
        assert second.status_code == 200
        assert second.json()["triggered"] is False

    # Conversational due reminder generates warm Bangla/English friend message instead of "Reminder: ..."
    gw_chats = MagicMock()
    gw_chats.status_code = 200
    gw_chats.json.return_value = [{"role": "user", "text": "কী অবস্থা তোর?"}]
    gw_cli = MagicMock()
    gw_cli.get.return_value = gw_chats
    gw_cli.__enter__.return_value = gw_cli
    gw_cli.__exit__.return_value = None

    with patch("decision_router.api.routes.agents.httpx.Client", return_value=gw_cli), \
         patch("decision_router.api.routes.agents.llm_extractor.generate_chat_response", return_value=None), \
         patch("decision_router.api.routes.agents.agent_orchestrator.push_gateway_event") as push_mock:
        due_res = client.post(
            "/api/v1/router/proactive/reminder-due",
            json={
                "reminder_id": "r123",
                "title": "Set a reminder for 9:45 pm to get up from the table",
                "description": "Set a reminder for 9:45 pm to get up from the table",
                "device_id": "any",
            },
        )
        assert due_res.status_code == 200
        msg = due_res.json()["message"]
        assert "Reminder:" not in msg
        assert "get up from the table" in msg
        assert push_mock.called


def test_autonomous_file_agent_recovery_and_cmd_sanitization(client):
    from datetime import datetime, timezone
    from unittest.mock import patch
    from contracts.files.index_models import FileHybridSearchResponse
    from contracts.tasks.models import TaskPriority, TaskResponse, TaskStatus, TaskTargetDevice
    from decision_router.agents.file_agent import AutonomousFileAgent, parse_date_hint
    from decision_router.api.routes.route import _sanitize_file_action_payload

    # 1. CMD-string sanitization prevents LLM shell strings like dir "D:\" /ad /b
    clean_dir = _sanitize_file_action_payload(
        "list_directory",
        {"directory_path": 'dir "D:\\" /ad /b', "pattern": 'DIR "D:\\Movies" /S /B | findstr /i "One Punch Man"'},
        "scan D drive",
    )
    assert clean_dir["directory_path"] == "D:\\"
    assert clean_dir["pattern"] == "*One Punch Man*"

    # 2. Natural English/Bangla date hint parser
    ref = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
    d_from, d_to = parse_date_hint("গত মাসে বাজেটের ফাইল কোনটা", now=ref)
    assert d_from is not None and d_to is not None
    assert "2026-11-01" in d_from

    # 3. AutonomousFileAgent multi-step fallback: index miss -> D:\ root -> recursive discovery of S01E09
    def _mock_search(_req):
        return FileHybridSearchResponse(query=_req.query, results=[], total_indexed_files=0)

    def _mock_task_runner(action, payload, _timeout):
        dir_p = str(payload.get("directory_path") or "")
        now_dt = datetime(2026, 12, 18, tzinfo=timezone.utc)
        if action == "list_directory" and "One Punch" in dir_p:
            return TaskResponse(
                id="t-fail",
                title="List Directory",
                description="list",
                target_device=TaskTargetDevice.WINDOWS,
                priority=TaskPriority.HIGH,
                status=TaskStatus.FAILED,
                error_message=f"Directory not found: {dir_p}",
                created_at=now_dt,
                updated_at=now_dt,
            )
        if action == "list_directory" and dir_p.rstrip("\\") == "D:":
            return TaskResponse(
                id="t-root",
                title="List D:\\",
                description="list root",
                target_device=TaskTargetDevice.WINDOWS,
                priority=TaskPriority.HIGH,
                status=TaskStatus.COMPLETED,
                result_data={
                    "folder": "D:\\",
                    "files": [
                        {"name": "Media", "path": r"D:\Media", "is_dir": True, "size_formatted": "Folder"},
                        {"name": "Backups", "path": r"D:\Backups", "is_dir": True, "size_formatted": "Folder"},
                    ],
                },
                created_at=now_dt,
                updated_at=now_dt,
            )
        if action == "search_files" and dir_p == r"D:\Media":
            return TaskResponse(
                id="t-search",
                title="Search Media",
                description="search",
                target_device=TaskTargetDevice.WINDOWS,
                priority=TaskPriority.HIGH,
                status=TaskStatus.COMPLETED,
                result_data={
                    "folder": r"D:\Media",
                    "files": [
                        {
                            "name": "One Punch Man S01E09 [720p BD x265 10bit Multi Audio] ESub.mkv",
                            "path": r"D:\Media\Movies\One Punch Men\One Punch Man S01E09 [720p BD x265 10bit Multi Audio] ESub.mkv",
                            "is_dir": False,
                            "size_formatted": "180.0 MB",
                        },
                        {
                            "name": "One Punch Man S01E08 [720p].mkv",
                            "path": r"D:\Media\Movies\One Punch Men\One Punch Man S01E08 [720p].mkv",
                            "is_dir": False,
                            "size_formatted": "175.0 MB",
                        },
                    ],
                },
                created_at=now_dt,
                updated_at=now_dt,
            )
        return None

    agent = AutonomousFileAgent(search_fn=_mock_search, task_runner=_mock_task_runner)
    with patch("decision_router.agents.file_agent.settings.ONLINE_LLM_PROVIDER", "none"):
        resolved = agent.resolve_file_query(
            prompt="ডি ড্রাইভের ওয়ান পাঞ্চ ম্যান ফোল্ডারের সিজন ওয়ানের এপিসোড নাইন কোনটা",
            query="One Punch Man Season 1 Episode 9",
            folder_hint="One Punch Man",
            drive_letter="D",
        )
    assert resolved["steps_used"] <= 4
    assert "One Punch Man S01E09" in resolved["message"]
    assert "D:/Media/Movies/One Punch Men/" in resolved["message"]

    # 4. Dispatch endpoint delegates Bangla episode lookup cleanly without shell commands
    with patch("decision_router.api.routes.route.autonomous_file_agent.resolve_file_query", return_value=resolved):
        cls_res = client.post(
            "/api/v1/router/dispatch",
            json={"prompt": "ডি ড্রাইভের ওয়ান পাঞ্চ ম্যান ফোল্ডারের সিজন ওয়ানের এপিসোড নাইন কোনটা"},
        )
        # With offline supervisor disabled, check classify directly routes when intent=file_management
        assert cls_res.status_code == 200


def test_file_agent_llm_react_brain_and_supervisor_oversight(client):
    from unittest.mock import patch
    from contracts.files.index_models import FileHybridSearchResponse
    from decision_router.agents.file_agent import AutonomousFileAgent
    from decision_router.agents.orchestrator import agent_orchestrator
    from decision_router.agents.supervisor_brain import SupervisorBrain, SystemAccessHub

    # 1. File Agent LLM ReAct Brain decides tool calls step by step
    step_calls = []

    def _fake_file_brain_step(system_prompt, contents, tools):
        step_calls.append(len(contents))
        if len(step_calls) == 1:
            return {
                "content": {"role": "model", "parts": [{"functionCall": {"name": "search_file_index", "args": {"query": "budget", "drive_letter": "D"}}}]},
                "tool_calls": [{"name": "search_file_index", "args": {"query": "budget", "drive_letter": "D"}}],
                "text": "",
            }
        return {
            "content": {"role": "model", "parts": [{"text": "Found nothing in D drive index yet."}]},
            "tool_calls": [],
            "text": "Found nothing in D drive index yet.",
        }

    file_brain = AutonomousFileAgent(
        search_fn=lambda req: FileHybridSearchResponse(query=req.query, results=[], total_indexed_files=120),
        tool_step_fn=_fake_file_brain_step,
    )
    brain_res = file_brain.resolve_file_query(prompt="find budget file on D drive", drive_letter="D")
    assert brain_res["source"] == "file_agent_brain"
    assert brain_res["steps_used"] == 2
    assert "Found nothing" in brain_res["message"]

    # 2. SupervisorBrain unified DB access & outcome verification
    hub = SystemAccessHub()
    sup_calls = []

    def _fake_sup_step(system_prompt, contents, tools):
        sup_calls.append(len(contents))
        if len(sup_calls) == 1:
            return {
                "content": {"role": "model", "parts": [{"functionCall": {"name": "get_system_overview", "args": {}}}]},
                "tool_calls": [{"name": "get_system_overview", "args": {}}],
                "text": "",
            }
        return {
            "content": {"role": "model", "parts": [{"text": "All agents checked: File Index has 2520 files."}]},
            "tool_calls": [],
            "text": "All agents checked: File Index has 2520 files.",
        }

    fake_overview = {
        "swarm_workers": [{"role": "file_agent", "label": "File & Workspace Agent", "state": "working", "current_task_title": "Scanning D:\\"}],
        "total_queued_tasks": 0,
        "file_index": {"total_files": 2520, "drives": ["C", "D"], "pending_cloud_chunks": 176, "paused": False},
        "memories_count": 12,
        "reminders_count": 1,
        "tasks_and_approvals": {"tasks_total": 3, "pending_approvals_count": 0},
    }
    sup = SupervisorBrain(hub=hub, tool_step_fn=_fake_sup_step)
    with patch.object(hub, "get_system_overview", return_value=fake_overview), \
         patch.object(hub, "get_file_index_stats", return_value=fake_overview["file_index"]):
        ov_res = sup.answer_oversight_query("which agents are working?")
        assert ov_res["source"] == "supervisor_brain"
        assert "2520" in ov_res["message"]

        verified = sup.verify_worker_outcome(
            prompt="find xyz",
            worker_role="file_agent",
            worker_message="Action failed: could not find xyz",
            task_status="failed",
        )
        assert "Supervisor check:" in verified
        assert "2520" in verified

    # 3. Live Cold File Indexer heartbeat stays visible as 'working' even when task-service has 0 active tasks
    rep = client.post(
        "/api/v1/router/agents/worker-report",
        json={
            "role": "file_agent",
            "state": "working",
            "task_id": "idx_bg",
            "task_title": "Scanning D:\\Media",
            "summary": "Cold Indexer updating files",
        },
    )
    assert rep.status_code == 200
    assert rep.json()["worker"]["state"] == "working"

    status_resp = client.get("/api/v1/router/agents/status")
    assert status_resp.status_code == 200
    fa_row = next(w for w in status_resp.json()["workers"] if w["role"] == "file_agent")
    assert fa_row["state"] == "working"
    assert fa_row["current_task_title"] == "Scanning D:\\Media"

    # Also keep internal brain_file_* runs visible
    agent_orchestrator.mark_worker_started("file_agent", task_id="brain_file_test1", task_title="Brain: search_file_index")
    status_brain = client.get("/api/v1/router/agents/status").json()
    fa_brain = next(w for w in status_brain["workers"] if w["role"] == "file_agent")
    assert fa_brain["state"] == "working"
    assert fa_brain["current_task_id"] == "brain_file_test1"
    agent_orchestrator.mark_worker_finished("file_agent", summary="Done test")
    agent_orchestrator.report_external_activity("file_agent", state="idle", summary="Cold Indexer idle")


def test_supervisor_parallel_bus_traces_and_evolving_bond(client, tmp_path):
    import decision_router.agents.file_agent as file_agent_mod
    from decision_router.agents.orchestrator import CharacterProfileStore, agent_orchestrator
    from decision_router.agents.supervisor_brain import SupervisorBrain

    # 1. Hardcoded Bangla phonetic replacement list is removed
    assert not hasattr(file_agent_mod, "_BANGLA_PHONETIC_REPLACEMENTS")

    # 2. Companion bond & style mirroring evolve with real chat turns
    char_store = CharacterProfileStore(path=tmp_path / "char_profile.json")
    start_bond = char_store.get().bond_level
    updated = char_store.record_interaction("vai tumi kemon acho? eta keno hoy?")
    assert updated.interaction_count == 1
    assert updated.bond_level > start_bond
    assert "casual-banglish" in updated.adapted_traits
    assert "close-friendly" in updated.adapted_traits
    assert "curious" in updated.adapted_traits

    # 3. Supervisor parallel fan-out + inter-agent message bus + thought trace stream
    calls = []

    def _sup_parallel_step(system_prompt, contents, tools):
        calls.append(1)
        if len(calls) == 1:
            return {
                "content": {
                    "role": "model",
                    "parts": [
                        {
                            "functionCall": {
                                "name": "dispatch_subagents_parallel",
                                "args": {
                                    "tasks": [
                                        {"role": "file_agent", "instruction": "Check D:\\Media"},
                                        {"role": "memory_agent", "instruction": "Recall user preferences"},
                                    ]
                                },
                            }
                        }
                    ],
                },
                "tool_calls": [
                    {
                        "name": "dispatch_subagents_parallel",
                        "args": {
                            "tasks": [
                                {"role": "file_agent", "instruction": "Check D:\\Media"},
                                {"role": "memory_agent", "instruction": "Recall user preferences"},
                            ]
                        },
                    }
                ],
                "text": "Running File Agent and Memory Agent simultaneously to verify both sources.",
            }
        return {
            "content": {"role": "model", "parts": [{"text": "Both specialists reported back successfully."}]},
            "tool_calls": [],
            "text": "Both specialists reported back successfully.",
        }

    sup = SupervisorBrain(
        tool_step_fn=_sup_parallel_step,
        specialist_fn=lambda role, instr, cid: {"message": f"{role} finished: {instr}"},
    )
    out = sup.answer_oversight_query("Check D:\\Media and recall my preferences simultaneously")
    assert out["source"] == "supervisor_brain"
    assert "Both specialists reported back" in out["message"]

    status_json = client.get("/api/v1/router/agents/status").json()
    assert len(status_json["traces"]) >= 3
    assert any(t["kind"] == "thought" for t in status_json["traces"])
    assert any(t["kind"] == "handoff" for t in status_json["traces"])
    assert any(m["from_role"] == "supervisor" and m["to_role"] == "file_agent" for m in status_json["messages"])
    assert any(m["from_role"] == "file_agent" and m["to_role"] == "supervisor" for m in status_json["messages"])
    assert agent_orchestrator.get_traces(role="memory_agent")









