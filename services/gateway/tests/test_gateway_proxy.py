import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient
import httpx
from gateway.api.routes import agents as agents_route, chats as chats_route, dispatch as dispatch_route, memory as memory_route, voice as voice_route
from gateway.chat_store import ChatMessageStore
from gateway.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolated_chat_store(tmp_path, monkeypatch):
    temp_store = ChatMessageStore(
        persist_path=str(tmp_path / "missing.json"),
        database_url="",
        sqlite_path=str(tmp_path / "test_gateway.db"),
    )
    monkeypatch.setattr(agents_route, "chat_store", temp_store)
    monkeypatch.setattr(chats_route, "chat_store", temp_store)
    monkeypatch.setattr(dispatch_route, "chat_store", temp_store)
    monkeypatch.setattr(voice_route, "chat_store", temp_store)
    yield temp_store


def test_proxy_dispatch_success():
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "decision": {
            "intent": "file_management",
            "confidence": 0.95,
            "target_service": "windows-agent",
            "action_type": "organize_folder",
            "requires_approval": False,
        },
        "task": {
            "id": "task-proxied-1",
            "title": "Clean desktop",
            "status": "pending",
        },
    }

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response

        response = client.post(
            "/api/v1/dispatch",
            json={"prompt": "Clean desktop"},
            headers={"X-Correlation-ID": "corr-gw-proxy", "X-Device-Id": "mobile-1"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["task"]["id"] == "task-proxied-1"
        assert mock_post.called


def test_proxy_tasks_and_approvals():
    mock_tasks = MagicMock()
    mock_tasks.status_code = 200
    mock_tasks.json.return_value = {"items": [{"id": "task-100", "title": "Test"}]}

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_tasks

        response = client.get("/api/v1/tasks")
        assert response.status_code == 200
        assert response.json()["items"][0]["id"] == "task-100"

    # Test approval resolve
    mock_resolve = MagicMock()
    mock_resolve.status_code = 200
    mock_resolve.json.return_value = {"id": "appr-1", "status": "approved"}

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_resolve

        response = client.post(
            "/api/v1/approvals/appr-1/resolve",
            json={"approved": True, "reason": "Authorized by user"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "approved"


def test_proxy_reminders():
    mock_reminders = MagicMock()
    mock_reminders.status_code = 200
    mock_reminders.json.return_value = {"items": [{"id": "rem-1", "title": "Check server"}]}

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_reminders

        response = client.get("/api/v1/reminders")
        assert response.status_code == 200
        assert response.json()["items"][0]["id"] == "rem-1"


def test_proxy_devices_pairing():
    mock_pair_init = MagicMock()
    mock_pair_init.status_code = 200
    mock_pair_init.json.return_value = {
        "pairing_session_id": "sess-xyz",
        "pin_code": "123456",
        "expires_at": "2026-09-29T21:00:00Z",
    }

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_pair_init

        response = client.post(
            "/api/v1/devices/pair/init",
            json={"device_id": "phone-1", "device_name": "Pixel 8", "device_type": "android"},
        )
        assert response.status_code == 200
        assert response.json()["pairing_session_id"] == "sess-xyz"
        assert response.json()["pin_code"] == "123456"


def test_websocket_ping_pong():
    with client.websocket_connect("/ws/events/dev-test-1") as websocket:
        websocket.send_text("ping")
        data = websocket.receive_text()
        assert data == "pong"


def test_chats_get_and_post():
    # 1. Get initial chats
    resp = client.get("/api/v1/chats")
    assert resp.status_code == 200
    assert len(resp.json()) >= 1

    # 2. Post a new chat
    post_resp = client.post(
        "/api/v1/chats",
        json={"role": "user", "text": "Hello from Phone", "device": "android_phone"},
    )
    assert post_resp.status_code == 200
    data = post_resp.json()
    assert data["role"] == "user"
    assert data["text"] == "Hello from Phone"

    # 3. Verify it appears in chat history
    resp2 = client.get("/api/v1/chats")
    assert resp2.status_code == 200
    messages = resp2.json()
    assert any(m["text"] == "Hello from Phone" for m in messages)


def test_live_voice_ws_proxy_persists_turns():
    import json
    import aiohttp
    from types import SimpleNamespace

    class _FakeUpstreamWs:
        def __init__(self):
            self.sent_bytes = []
            self._msgs = [
                SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({"type": "ready", "model": "gemini-4-live", "voice_name": "Aoede"}),
                ),
                SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({"type": "input_transcript", "text": "Hello Jarvis"}),
                ),
                SimpleNamespace(
                    type=aiohttp.WSMsgType.BINARY,
                    data=b"\xAA\xBB",
                ),
                SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({"type": "output_transcript", "text": "Hi! Great to hear from you."}),
                ),
                SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({"type": "turn_complete"}),
                ),
            ]

        async def send_bytes(self, data: bytes):
            self.sent_bytes.append(data)

        async def send_str(self, data: str):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def __aiter__(self):
            return self

        async def __anext__(self):
            import asyncio
            if not self._msgs:
                await asyncio.sleep(0.05)
                raise StopAsyncIteration
            return self._msgs.pop(0)

    fake_upstream = _FakeUpstreamWs()

    with patch("aiohttp.ClientSession.ws_connect", return_value=fake_upstream):
        with client.websocket_connect("/api/v1/voice/ws/live?voice_id=bd_mix_female&device_id=win-test") as ws:
            ready = ws.receive_json()
            assert ready["model"] == "gemini-4-live"
            ws.send_text(json.dumps({"type": "text", "text": "Typed live note"}))
            ws.send_bytes(b"\x01\x02")
            assert ws.receive_json()["type"] == "input_transcript"
            assert ws.receive_bytes() == b"\xAA\xBB"
            assert ws.receive_json()["type"] == "output_transcript"
            assert ws.receive_json()["type"] == "turn_complete"

    chats = client.get("/api/v1/chats").json()
    assert any(m["text"] == "Typed live note" for m in chats)
    assert any(m["text"] == "Hello Jarvis" for m in chats)
    assert any(m["text"] == "Hi! Great to hear from you." for m in chats)


def test_memory_upkeep_copies_no_chat_text_and_organize_goes_to_the_router(isolated_chat_store):
    for i in range(12):
        isolated_chat_store.add_message(role="user", text=f"Discussed project topic #{i}", device="windows")

    captured = {}

    async def _fake_request(method, url, **kwargs):
        captured["method"] = method
        captured["url"] = url
        captured["json"] = kwargs.get("json")
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {
            "promoted_to_long_term": 1,
            "archived_count": 0,
            "deduplicated_count": 0,
            "expired_working_count": 0,
            "notes": ["ok"],
        }
        return resp

    with patch("httpx.AsyncClient.request", side_effect=_fake_request):
        res = client.post("/api/v1/memory/consolidate", json={})

    assert res.status_code == 200
    assert captured["method"] == "POST"
    assert captured["url"] == "/api/v1/memory/consolidate"
    assert "Discussed project topic" not in str(captured["json"])

    with patch("httpx.AsyncClient.request", side_effect=_fake_request):
        assert client.post("/api/v1/memory/organize").status_code == 200
    assert captured["url"] == "/api/v1/router/memory/organize"


def test_internal_proactive_event_persists_chat_and_pushes_ws(isolated_chat_store):
    with client.websocket_connect("/ws/events/windows") as ws:
        res = client.post(
            "/api/v1/internal/events",
            json={
                "event_type": "proactive.checkin",
                "device_id": "windows",
                "payload": {
                    "event_id": "pro_123",
                    "message": "Take a 5 minute water break!",
                    "mood": "caring",
                    "speak_aloud": True,
                },
            },
        )
        assert res.status_code == 200
        pushed = ws.receive_json()
        assert pushed["event_type"] == "proactive.checkin"
        assert pushed["payload"]["message"] == "Take a 5 minute water break!"

    chats = client.get("/api/v1/chats").json()
    assert any(m["text"] == "Take a 5 minute water break!" for m in chats)

    snap_res = client.post(
        "/api/v1/activity/snapshot",
        json={
            "device_id": "windows-laptop-01",
            "active_window_title": "VS Code",
            "active_app_category": "coding",
            "continuous_active_minutes": 42.5,
            "idle_seconds": 3.0,
            "cpu_percent": 31.2,
            "ram_percent": 58.0,
        },
    )
    assert snap_res.status_code == 200
    latest = client.get("/api/v1/activity/latest").json()
    assert latest["active_app_category"] == "coding"
    assert latest["continuous_active_minutes"] == 42.5


