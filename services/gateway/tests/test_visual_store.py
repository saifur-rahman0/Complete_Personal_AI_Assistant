from contracts.visuals import Visual, VisualItem, VisualKind
from fastapi.testclient import TestClient
import pytest

from gateway.api.routes import agents as agents_route
from gateway.api.routes import visuals as visuals_route
from gateway.main import app
from gateway.visual_store import VisualStore


@pytest.fixture
def store(tmp_path, monkeypatch) -> VisualStore:
    fresh = VisualStore(db_path=str(tmp_path / "visuals.db"), max_visuals=3)
    monkeypatch.setattr(agents_route, "visual_store", fresh)
    monkeypatch.setattr(visuals_route, "visual_store", fresh)
    return fresh


def _visual(title: str) -> Visual:
    return Visual(kind=VisualKind.FLOW, title=title, items=[VisualItem(label="Start"), VisualItem(label="শেষ")])


def test_new_visual_is_pushed_to_the_app_and_kept(store):
    client = TestClient(app)
    visual = _visual("চা বানানো").model_dump(mode="json")
    event = {"event_type": "visual.created", "payload": {"visual": visual}}
    with client.websocket_connect("/ws/events/windows") as ws:
        assert client.post("/api/v1/internal/events", json=event).status_code == 200
        pushed = ws.receive_json()
    assert pushed["event_type"] == "visual.created"
    assert pushed["payload"]["visual"]["title"] == "চা বানানো"

    assert client.post("/api/v1/internal/events", json=event).status_code == 200
    assert client.get("/api/v1/visuals").json() == [visual]
    assert client.delete(f"/api/v1/visuals/{visual['id']}").status_code == 200
    assert client.delete(f"/api/v1/visuals/{visual['id']}").status_code == 404
    assert client.get("/api/v1/visuals").json() == []


def test_broken_visual_is_refused(store):
    visual = _visual("Broken").model_dump(mode="json")
    visual["links"] = [{"source": 0, "target": 9}]
    event = {"event_type": "visual.created", "payload": {"visual": visual}}
    client = TestClient(app)
    assert client.post("/api/v1/internal/events", json=event).status_code == 422
    assert client.post("/api/v1/internal/events", json={"event_type": "visual.created"}).status_code == 422
    assert client.get("/api/v1/visuals").json() == []


def test_only_the_newest_visuals_are_kept(store):
    for n in range(5):
        store.add(_visual(f"Drawing {n}"))
    assert [v.title for v in store.list_newest()] == ["Drawing 4", "Drawing 3", "Drawing 2"]
