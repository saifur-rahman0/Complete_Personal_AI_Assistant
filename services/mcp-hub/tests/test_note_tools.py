from datetime import datetime, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from mcp_hub.main import app

client = TestClient(app)
NOW = datetime(2026, 12, 24, tzinfo=timezone.utc).isoformat()


def _note(note_id: str, title: str, content: str = "", **more) -> dict:
    return {
        "id": note_id, "title": title, "content": content, "preview": content, "notebook": "Notes", "tags": [], "state": "active",
        "updated_at": NOW, "version": 3, "steps_total": 0, "steps_done": 0, "pinned": False, **more,
    }


class FakeNotes:
    def __init__(self) -> None:
        self.notes = [_note("n-1", "Shopping list", "- [ ] Milk\n- [ ] Eggs"), _note("n-2", "Trip plan", "Cox's Bazar in January"), _note("n-3", "Old", state="deleted")]
        self.writes: list[tuple] = []
        self.linked: dict[tuple, list] = {}

    def __call__(self, method, path, body=None, params=None, **_):
        if path in ("/api/v1/todos", "/api/v1/reminders"):
            assert params["note_id"]
            return {"items": self.linked.get((path.rsplit("/", 1)[1], params["note_id"]), [])}
        assert params["by"] == "assistant"
        if path.endswith("/overview"):
            return {"active": 2, "notebooks": [{"name": "Notes", "count": 2}], "tags": []}
        if method == "GET" and path == "/api/v1/notes":
            found = [n for n in self.notes if n["state"] == params["state"] and params.get("q", "").lower() in (n["title"] + n["content"]).lower()]
            return {"items": found}
        note = next((n for n in self.notes if n["id"] in path), _note("n-9", (body or {}).get("title", "")))
        if method == "GET":
            return note
        self.writes.append((method, path.removeprefix("/api/v1/notes"), body))
        return note


@pytest.fixture
def notes():
    fake = FakeNotes()
    with patch("mcp_hub.planner_tools.service_call", new=fake):
        yield fake


def call(tool: str, **arguments) -> dict:
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    answer = client.post("/mcp/notes", json=body).json()
    return answer.get("result") or {"ok": False, "error": answer["error"]["message"]}


def test_a_note_is_found_by_title_or_by_its_text(notes):
    assert "Milk" in call("read_note", item="shopping")["text"]
    assert "January" in call("read_note", item="bazar")["text"]
    failed = call("read_note", item="nothing like this")
    assert not failed["ok"] and "Shopping list" in failed["error"]


def test_reading_a_note_names_its_open_tasks_and_reminders(notes):
    notes.linked = {
        ("todos", "n-2"): [{"id": "t-1", "title": "Book the hotel", "status": "open", "note_id": "n-2"}],
        ("reminders", "n-2"): [
            {"id": "r-1", "title": "Pack", "status": "pending", "trigger_at": NOW, "note_id": "n-2"},
            {"id": "r-2", "title": "Old one", "status": "dismissed", "trigger_at": NOW, "note_id": "n-2"},
        ],
    }
    text = call("read_note", item="trip")["text"]
    assert "Task: Book the hotel" in text and "Reminder: Pack" in text and "Old one" not in text
    assert "Linked" not in call("read_note", item="shopping")["text"]


def test_writing_and_adding(notes):
    call("create_note", title="Idea", content="text", tags=["x"])
    call("append_to_note", item="trip", text="Book hotel")
    assert notes.writes == [("POST", "", {"title": "Idea", "content": "text", "tags": ["x"]}), ("POST", "/n-2/append", {"text": "Book hotel"})]


def test_a_part_of_the_text_is_replaced_only_when_it_is_clear_which(notes):
    call("update_note", item="trip", old_text="January", new_text="March")
    assert notes.writes == [("PATCH", "/n-2", {"content": "Cox's Bazar in March", "base_version": 3})]
    assert "2 times" in call("update_note", item="shopping", old_text="- [ ]", new_text="-")["error"]
    assert not call("update_note", item="trip")["ok"]


def test_a_step_is_ticked_off(notes):
    call("check_note_step", item="shopping", step="egg")
    assert notes.writes == [("PATCH", "/n-1", {"content": "- [ ] Milk\n- [x] Eggs", "base_version": 3})]


def test_deleting_restoring_and_undoing(notes):
    call("delete_note", item="trip"), call("restore_note", item="old"), call("undo_note_change", item="trip")
    assert [w[:2] for w in notes.writes] == [("DELETE", "/n-2"), ("POST", "/n-3/restore"), ("POST", "/n-2/undo")]


def test_there_is_no_tool_to_delete_for_good():
    listed = client.post("/mcp/notes", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).json()
    assert "read_note" in str(listed) and "purge" not in str(listed)
