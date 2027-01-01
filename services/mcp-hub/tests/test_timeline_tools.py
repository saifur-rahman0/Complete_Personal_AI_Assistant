"""JSON-RPC 2.0 tests for /mcp/timeline tools in mcp-hub."""

from unittest.mock import patch

from fastapi.testclient import TestClient

from mcp_hub.main import app


def _rpc(client: TestClient, tool: str, args: dict):
    r = client.post(
        "/mcp/timeline",
        json={"jsonrpc": "2.0", "id": "1", "method": "tools/call", "params": {"name": tool, "arguments": args}},
    )
    assert r.status_code == 200
    return r.json()["result"]


def test_timeline_mcp_tools_delegate_to_automation_service():
    client = TestClient(app)
    r_list = client.post("/mcp/timeline", json={"jsonrpc": "2.0", "id": "0", "method": "tools/list", "params": {}})
    assert r_list.status_code == 200
    tools = {t["name"] for t in r_list.json()["result"]["tools"]}
    assert {
        "list_tracked_items",
        "create_tracked_item",
        "update_tracked_item",
        "delete_tracked_item",
        "add_phase",
        "advance_phase",
        "list_deadlines",
        "get_unified_calendar",
        "get_timeline_metrics",
        "check_free_busy",
        "sync_google_calendar",
    }.issubset(tools)

    def fake_service_call(base_url, method, path, params=None, body=None, correlation_id=None, timeout=15.0):
        if path.endswith("/advance"):
            return {"id": "ti_1", "title": "ML Engineer", "current_phase_label": "Tech Interview"}
        if path.endswith("/free-busy"):
            return {"busy": [{"calendar_id": "primary", "start_at": "2027-01-05T10:00:00+00:00", "end_at": "2027-01-05T11:00:00+00:00"}]}
        if path.endswith("/calendar"):
            return {"items": [{"source": "job_phase", "title": "Pathao — ML Engineer", "start_at": "2027-01-05T10:00:00+00:00"}]}
        if path.endswith("/google/sync"):
            return {"pushed": 2, "pulled": 1, "applied_local": 0}
        return []

    with patch("mcp_hub.timeline_tools.planner_tools.service_call", side_effect=fake_service_call):
        adv = _rpc(client, "advance_phase", {"item_id": "ti_1", "to_phase_type": "tech_interview", "create_prep_reminder_hours_before": 24})
        assert adv["ok"] is True
        assert "Tech Interview" in adv["text"]
        assert "24h before" in adv["text"]

        fb = _rpc(client, "check_free_busy", {"start": "2027-01-05T08:00:00+00:00", "end": "2027-01-05T18:00:00+00:00"})
        assert fb["ok"] is True
        assert "1 busy slot" in fb["text"]

        cal = _rpc(client, "get_unified_calendar", {})
        assert cal["ok"] is True
        assert "Pathao — ML Engineer" in cal["text"]

        sync = _rpc(client, "sync_google_calendar", {})
        assert sync["ok"] is True
        assert "pushed 2" in sync["text"]
