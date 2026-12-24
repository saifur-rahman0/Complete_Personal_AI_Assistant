from datetime import datetime, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from mcp_hub.main import app
from mcp_hub.planner_tools import _line, find_item

client = TestClient(app)
WATER = {"id": "r-1", "title": "Drink water", "status": "pending", "trigger_at": "2026-12-24T03:00:00Z"}
CALL = {"id": "r-2", "title": "মাকে ফোন করা", "status": "due", "trigger_at": "2026-12-24T04:00:00Z"}
BILL = {
    "id": "t-1", "title": "Pay gas bill", "status": "open", "priority": "high", "list_name": "Home",
    "subtasks": [{"id": "s1", "title": "Find the card", "done": False}, {"id": "s2", "title": "Log in", "done": False}],
}


class FakeService:
    """Answers like automation-service and remembers what was asked."""

    def __init__(self) -> None:
        self.writes: list[tuple] = []

    def __call__(self, method, path, body=None, **kwargs):
        if path == "/api/v1/notes" and (kwargs.get("params") or {}).get("q"):
            return {"items": []}  # no note contains it
        if path == "/api/v1/notes":
            return {"items": [{"id": "n-1", "title": "Trip plan", "content": "", "preview": "", "updated_at": WATER["trigger_at"], "status": ""}]}
        if method == "GET":
            return {"items": [WATER, CALL] if path.endswith("reminders") else [BILL]}
        self.writes.append((method, path, body))
        return {} if method == "DELETE" and "reminders" in path else {**WATER, **(body or {})}


@pytest.fixture
def service():
    fake = FakeService()
    with patch("mcp_hub.planner_tools.service_call", new=fake):
        yield fake


def call(tool: str, **arguments) -> dict:
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    return client.post("/mcp/tasks", json=body).json()


def test_reminders_can_be_named_by_their_title(service):
    assert call("snooze_reminder", item="water", minutes=5)["result"]["ok"]
    assert call("delete_reminder", item="ফোন")["result"]["ok"]
    assert call("dismiss_reminder", reminder_id="r-1")["result"]["ok"]
    assert service.writes == [
        ("POST", "/api/v1/reminders/r-1/snooze", {"minutes": 5}),
        ("DELETE", "/api/v1/reminders/r-2", None),
        ("POST", "/api/v1/reminders/r-1/dismiss", None),
    ]


def test_only_sent_fields_are_changed_and_null_clears(service):
    call("update_todo", item="gas", due_at=None, priority="urgent", subtasks=["Pay"])
    [(method, path, body)] = service.writes
    assert (method, path) == ("PATCH", "/api/v1/todos/t-1")
    assert body == {"due_at": None, "priority": "urgent", "subtasks": [{"title": "Pay"}]}


def test_one_step_is_ticked_and_the_others_stay(service):
    call("set_subtask_done", item="gas bill", subtask="card")
    [(_, _, body)] = service.writes
    assert [s["done"] for s in body["subtasks"]] == [True, False]


def test_a_time_without_offset_is_the_local_clock(service):
    call("create_reminder", title="x", trigger_at="2026-12-24T09:00:00")
    sent = datetime.fromisoformat(service.writes[0][2]["trigger_at"])
    assert sent.astimezone(timezone.utc) == datetime(2026, 12, 24, 9).astimezone(timezone.utc)


def test_a_task_names_its_reminder_time():
    line = _line({**BILL, "remind_at": "2026-12-24T09:23:00Z"})
    assert "no due date" in line and "reminds Thu 24 Dec 2026" in line
    assert "| no date |" in _line(BILL)


def test_unclear_names_change_nothing(service):
    assert "Nothing matches" in call("complete_todo", item="homework")["error"]["message"]
    assert service.writes == []
    with pytest.raises(ValueError, match="Several items match"):
        find_item([WATER, {**WATER, "id": "r-9", "title": "Water the plants"}], "water")


def test_other_mcp_clients_can_connect(service):
    hello = client.post("/mcp/tasks", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}).json()
    assert hello["result"]["protocolVersion"]
    assert client.post("/mcp/tasks", json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
    assert client.post("/mcp/tasks", json={"jsonrpc": "2.0", "id": 2, "method": "ping"}).json()["result"] == {}
    result = call("list_reminders")["result"]
    assert result["isError"] is False
    assert "Drink water" in result["content"][0]["text"]


def test_web_pages_cannot_use_the_hub():
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert client.post("/mcp/tasks", json=body, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/mcp/tasks", json=body, headers={"Origin": "http://localhost.evil.example"}).status_code == 403
    assert client.post("/mcp/tasks", json=body, headers={"Origin": "http://localhost:3000"}).status_code == 200


def test_an_item_can_be_linked_to_a_note_and_taken_off_again(service):
    assert call("create_reminder", title="Pack", trigger_at="2026-12-25T10:00:00+06:00", note="trip")["result"]["ok"]
    assert call("update_todo", item="gas", note="Trip plan")["result"]["ok"]
    assert call("update_todo", item="gas", note="none")["result"]["ok"]
    assert [body["note_id"] for _, _, body in service.writes] == ["n-1", "n-1", None]
    assert "error" in call("update_todo", item="gas", note="no such note") and len(service.writes) == 3


def test_a_list_names_the_note(service, monkeypatch):
    monkeypatch.setitem(BILL, "note_id", "n-1")
    assert "note: Trip plan" in call("list_todos")["result"]["text"]
    monkeypatch.setitem(BILL, "note_id", "hidden")
    assert "private" in call("list_todos")["result"]["text"]
