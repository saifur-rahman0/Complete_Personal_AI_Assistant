from unittest.mock import patch
from fastapi.testclient import TestClient

from decision_router.agents.monitor_operative import MonitorOperative
from decision_router.main import app


def test_monitor_operative_rolling_compression_and_alerts():
    op = MonitorOperative(max_recent=6, compress_batch=3, max_summary_chars=240)
    for i in range(10):
        status = op.ingest_observation(
            cpu_pct=92.0 if i == 9 else 35.0 + i,
            battery_pct=18 if i == 9 else 80,
            charging=False,
            active_focus="VS Code",
            pending_embeddings=185,
            indexed_vectors=0,
            timestamp=f"2026-12-19T10:0{i}:00Z",
        )

    assert status.total_ticks == 10
    assert len(status.recent_observations) <= 6
    assert status.compressed_count >= 3
    assert len(status.rolling_summary) <= 240
    assert "CPU avg" in status.rolling_summary
    assert any("High CPU" in a for a in status.alerts)
    assert any("Low battery" in a for a in status.alerts)
    assert any("185 file chunks" in a for a in status.alerts)


def test_monitor_operative_routes():
    client = TestClient(app)
    r_status = client.get("/api/v1/router/monitor/status")
    assert r_status.status_code == 200
    assert "recent_observations" in r_status.json()

    with patch("decision_router.agents.supervisor_brain.supervisor_brain.hub._safe_get", return_value={"cpu_percent": 42, "battery_percent": 75, "is_charging": True, "active_app": "Chrome"}):
        with patch("decision_router.agents.supervisor_brain.supervisor_brain.hub.get_file_index_stats", return_value={"pending_cloud_embeddings": 185, "cloud_vectors": 0}):
            r_tick = client.post("/api/v1/router/monitor/tick")
            assert r_tick.status_code == 200
            body = r_tick.json()
            assert body["total_ticks"] >= 1
            assert any("185" in a for a in body["alerts"])
