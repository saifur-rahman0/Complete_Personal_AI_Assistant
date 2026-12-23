from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
import httpx
import pytest

from gateway.main import app

client = TestClient(app)


def answer(status_code: int, body=None) -> httpx.Response:
    return httpx.Response(status_code, json=body) if body is not None else httpx.Response(status_code)


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/v1/todos", {"title": "Bazar"}),
        ("PATCH", "/api/v1/todos/t-1", {"due_at": None}),
        ("POST", "/api/v1/todos/t-1/complete", None),
        ("DELETE", "/api/v1/reminders/r-1", None),
        ("POST", "/api/v1/reminders/r-1/snooze", {"minutes": 10}),
    ],
)
def test_writes_are_forwarded_once_with_their_body(method, path, body):
    with patch("gateway.api.routes.reminders.proxy_request", new=AsyncMock(return_value=answer(200, {"id": "1"}))) as proxy:
        response = client.request(method, path, json=body)
    assert response.status_code in (200, 201)
    args, kwargs = proxy.await_args
    assert args[1:] == (method, path)
    assert kwargs["json_body"] == body
    assert kwargs["retries"] == 0


def test_the_reason_for_a_refusal_reaches_the_app():
    refused = answer(422, {"detail": "A repeating task needs a due date."})
    with patch("gateway.api.routes.reminders.proxy_request", new=AsyncMock(return_value=refused)):
        response = client.post("/api/v1/todos", json={"title": "x"})
    assert (response.status_code, response.json()["detail"]) == (422, "A repeating task needs a due date.")


def test_deleting_a_reminder_and_a_missing_service():
    with patch("gateway.api.routes.reminders.proxy_request", new=AsyncMock(return_value=answer(204))):
        assert client.delete("/api/v1/reminders/r-1").json() == {"ok": True}
    with patch("gateway.api.routes.reminders.proxy_request", new=AsyncMock(side_effect=httpx.ConnectError("down"))):
        assert client.get("/api/v1/todos").status_code == 502


def test_unknown_actions_are_not_forwarded():
    with patch("gateway.api.routes.reminders.proxy_request", new=AsyncMock()) as proxy:
        assert client.post("/api/v1/todos/t-1/explode").status_code == 404
        assert client.get("/api/v1/todos/..%5Cmemory").status_code == 404
    proxy.assert_not_awaited()


def test_the_app_can_refresh_several_times_at_once():
    for _ in range(4 * 10):
        assert client.get("/api/v1/unknown", headers={"X-Device-Id": "burst-test"}).status_code == 404
