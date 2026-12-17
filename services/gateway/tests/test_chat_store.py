import json
from fastapi.testclient import TestClient
from gateway.api.routes import chats as chats_route
from gateway.chat_store import ChatMessageStore
from gateway.main import app


def test_sqlite_chat_store_persistence_and_migration(tmp_path):
    legacy_json = tmp_path / "chat_history.json"
    legacy_json.write_text(
        json.dumps([
            {
                "id": "msg_old_1",
                "role": "user",
                "text": "Find my PDF in Downloads",
                "device": "windows",
                "created_at": "2026-10-01T06:00:00+00:00",
            },
            {
                "id": "msg_old_2",
                "role": "assistant",
                "text": "Dispatched task (Task ID: task-99)",
                "device": "assistant",
                "created_at": "2026-10-01T06:00:02+00:00",
            },
        ]),
        encoding="utf-8",
    )
    db_file = tmp_path / "data" / "chat_history.db"

    store1 = ChatMessageStore(
        persist_path=str(legacy_json),
        database_url="",
        sqlite_path=str(db_file),
    )
    assert store1.backend_name == "sqlite"
    assert db_file.exists()
    assert store1.count_messages() == 2

    # Update task message and add a fresh turn
    assert store1.update_task_message("task-99", "Found 3 PDFs in Downloads!") is True
    added = store1.add_message("user", "Thanks Jarvis", device="android")
    assert added["id"].startswith("msg_")

    # Reload a brand-new instance from the same SQLite DB (ensure no re-migration overwrites updates)
    store2 = ChatMessageStore(
        persist_path=str(legacy_json),
        database_url="",
        sqlite_path=str(db_file),
    )
    msgs = store2.get_messages(limit=10)
    assert [m["text"] for m in msgs] == [
        "Find my PDF in Downloads",
        "Found 3 PDFs in Downloads!",
        "Thanks Jarvis",
    ]
    assert [m["id"] for m in msgs[:2]] == ["msg_old_1", "msg_old_2"]

    # Search, pagination, delete, and clear
    matches = store2.get_messages(query="downloads")
    assert len(matches) == 2
    assert store2.count_messages(query="jarvis") == 1

    paged = store2.get_messages(limit=1, offset=1)
    assert len(paged) == 1
    assert paged[0]["text"] == "Found 3 PDFs in Downloads!"

    assert store2.delete_message(added["id"]) is True
    assert store2.count_messages() == 2

    cleared = store2.clear_messages(keep_greeting=True)
    assert cleared == 2
    assert store2.count_messages() == 1
    assert store2.get_messages()[0]["id"] == "msg_initial"


def test_chat_routes_search_stats_and_clear(tmp_path, monkeypatch):
    temp_store = ChatMessageStore(
        persist_path=str(tmp_path / "missing.json"),
        database_url="",
        sqlite_path=str(tmp_path / "chats.db"),
    )
    monkeypatch.setattr(chats_route, "chat_store", temp_store)
    client = TestClient(app)

    r_stats = client.get("/api/v1/chats/stats")
    assert r_stats.status_code == 200
    assert r_stats.json()["backend"] == "sqlite"
    assert r_stats.json()["total_messages"] == 1

    r_post = client.post("/api/v1/chats", json={"role": "user", "text": "Organize desktop files", "device": "windows"})
    assert r_post.status_code == 200
    msg_id = r_post.json()["id"]

    r_search = client.get("/api/v1/chats", params={"q": "desktop"})
    assert r_search.status_code == 200
    assert len(r_search.json()) == 1
    assert r_search.json()[0]["id"] == msg_id

    r_del_one = client.delete(f"/api/v1/chats/{msg_id}")
    assert r_del_one.status_code == 200

    r_clear = client.delete("/api/v1/chats")
    assert r_clear.status_code == 200
    assert client.get("/api/v1/chats/stats").json()["total_messages"] == 1
