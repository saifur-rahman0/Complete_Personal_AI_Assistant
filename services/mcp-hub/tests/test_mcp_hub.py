"""Gate 3 unit tests for packages/mcp-core and services/mcp-hub."""

from unittest.mock import patch
from fastapi.testclient import TestClient
import pytest

from core_security.confirm_tokens import confirm_token_manager
from mcp_core import (
    ERR_CONFIRM_REQUIRED,
    MCPAccessDeniedError,
    MCPClientHub,
    MCPNamespaceServer,
)
from mcp_hub.events import mcp_event_hub
from mcp_hub.main import NAMESPACES, app


def test_mcp_hub_lists_all_namespaces_and_tools():
    client = TestClient(app)
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert set(r_health.json()["namespaces"]) == {
        "filesystem",
        "desktop",
        "tasks",
        "notes",
        "web",
        "memory",
        "workflows",
        "computer_use",
    }

    expected_min_tools = {
        "filesystem": {"search_indexed_files", "live_search_files", "list_directory", "read_file", "open_file", "copy_files", "move_file", "create_folder", "organize_folder", "undo_last"},
        "desktop": {"app_launch", "app_close", "system_telemetry", "list_windows", "run_allowlisted_command"},
        "tasks": {"create_reminder", "list_reminders", "dismiss_reminder", "create_task", "check_task_status", "list_approvals"},
        "web": {"web_search", "extract_page", "get_report"},
        "memory": {"recall_memory", "remember_fact", "memory_stats"},
        "workflows": {"start_subagent_workflow", "get_workflow_status", "cancel_workflow"},
        "computer_use": {"capture_screen", "inspect_ui_tree", "run_computer_action", "run_screen_goal", "set_computer_use_mode", "set_excluded_apps", "panic_stop"},
    }
    for ns, req_tools in expected_min_tools.items():
        res = client.post(f"/mcp/{ns}", json={"jsonrpc": "2.0", "id": "1", "method": "tools/list", "params": {}})
        assert res.status_code == 200
        tools = {t["name"] for t in res.json()["result"]["tools"]}
        assert req_tools.issubset(tools), f"Missing tools in {ns}: {req_tools - tools}"


def test_mcp_client_blocks_cross_namespace_access():
    hub = MCPClientHub()
    for srv in NAMESPACES.values():
        hub.mount_local(srv)

    # FileAgent only allowed filesystem
    fs_tools = hub.discover_tools(["filesystem"], allowed_namespaces={"filesystem"})
    assert len(fs_tools) >= 10

    with pytest.raises(MCPAccessDeniedError):
        hub.call_tool("desktop", "app_launch", {"app_name": "chrome"}, allowed_namespaces={"filesystem"})

    with pytest.raises(MCPAccessDeniedError):
        hub.discover_tools(["tasks"], allowed_namespaces={"filesystem"})

    # Tool-level allowlist enforcement
    with pytest.raises(MCPAccessDeniedError):
        hub.call_tool("filesystem", "move_file", {"source_path": "a", "destination_path": "b"}, allowed_namespaces={"filesystem"}, allowed_tools={"search_indexed_files"})


def test_mcp_confirm_token_enforced_on_privileged_tools():
    client = TestClient(app)

    # Missing token must be rejected with ERR_CONFIRM_REQUIRED
    r_no_tok = client.post(
        "/mcp/desktop",
        json={
            "jsonrpc": "2.0",
            "id": "tok-1",
            "method": "tools/call",
            "params": {"name": "app_close", "arguments": {"app_name": "notepad"}},
        },
    )
    assert r_no_tok.status_code == 200
    assert r_no_tok.json()["error"]["code"] == ERR_CONFIRM_REQUIRED

    # Valid minted token passes verification and executes downstream API
    details = {"app_name": "notepad", "approval_id": "appr-1"}
    token, _nonce, _exp = confirm_token_manager.mint(approval_id="appr-1", action_type="app_close", details=details)
    with patch("mcp_hub.namespaces._enqueue_and_wait", return_value={"id": "t1", "status": "completed"}):
        r_ok = client.post(
            "/mcp/desktop",
            json={
                "jsonrpc": "2.0",
                "id": "tok-2",
                "method": "tools/call",
                "params": {"name": "app_close", "arguments": details, "confirm_token": token},
            },
        )
    assert r_ok.status_code == 200
    assert r_ok.json()["result"]["ok"] is True


def test_mcp_workflow_tools_and_sse_events():
    client = TestClient(app)
    r_start = client.post(
        "/mcp/workflows",
        json={
            "jsonrpc": "2.0",
            "id": "wf-1",
            "method": "tools/call",
            "params": {
                "name": "start_subagent_workflow",
                "arguments": {"agent_role": "file_agent", "goal": "find pdfs"},
            },
        },
        headers={"X-Correlation-ID": "corr-test-99"},
    )
    assert r_start.status_code == 200
    wf = r_start.json()["result"]["data"]
    assert wf["status"] == "running"
    assert wf["correlation_id"] == "corr-test-99"

    r_get = client.post(
        "/mcp/workflows",
        json={
            "jsonrpc": "2.0",
            "id": "wf-2",
            "method": "tools/call",
            "params": {"name": "get_workflow_status", "arguments": {"workflow_id": wf["workflow_id"]}},
        },
    )
    assert r_get.json()["result"]["data"]["workflow_id"] == wf["workflow_id"]

    r_cancel = client.post(
        "/mcp/workflows",
        json={
            "jsonrpc": "2.0",
            "id": "wf-3",
            "method": "tools/call",
            "params": {"name": "cancel_workflow", "arguments": {"workflow_id": wf["workflow_id"]}},
        },
    )
    assert r_cancel.json()["result"]["data"]["status"] == "cancelled"

    recent = mcp_event_hub.recent(limit=10)
    assert any(e["event_type"] == "workflow_updated" for e in recent)
    assert any(e["event_type"] == "tool_completed" for e in recent)


def test_mcp_computer_use_consent_modes_safety_and_panic():
    from mcp_hub.namespaces import computer_use_hub_state
    from windows_agent.actions.panic_guard import panic_kill_switch
    from windows_agent.actions.screen_stream import screen_stream_service

    client = TestClient(app)
    panic_kill_switch.reset()
    with computer_use_hub_state._lock:
        computer_use_hub_state.screen_consent_granted = False
    screen_stream_service.set_consent(False)

    # 1. capture_screen blocked before explicit privacy consent
    r_denied = client.post(
        "/mcp/computer_use",
        json={"jsonrpc": "2.0", "id": "cu-1", "method": "tools/call", "params": {"name": "capture_screen", "arguments": {}}},
    )
    assert r_denied.status_code == 200
    assert "error" in r_denied.json()
    assert "consent" in r_denied.json()["error"]["message"].lower()

    # 2. Switch mode & configure excluded apps + private scope
    r_mode = client.post(
        "/mcp/computer_use",
        json={"jsonrpc": "2.0", "id": "cu-2", "method": "tools/call", "params": {"name": "set_computer_use_mode", "arguments": {"mode": "guide"}}},
    )
    assert r_mode.json()["result"]["data"]["mode"] == "guide"

    r_excl = client.post(
        "/mcp/computer_use",
        json={
            "jsonrpc": "2.0",
            "id": "cu-3",
            "method": "tools/call",
            "params": {"name": "set_excluded_apps", "arguments": {"excluded_apps": ["bitwarden", "keepass"], "target_app": "VS Code"}},
        },
    )
    assert r_excl.json()["result"]["data"]["target_app"] == "VS Code"

    # 3. Guide action emits guide_highlight SSE event cleanly
    r_guide = client.post(
        "/mcp/computer_use",
        json={
            "jsonrpc": "2.0",
            "id": "cu-4",
            "method": "tools/call",
            "params": {"name": "run_computer_action", "arguments": {"action": "click", "x": 300, "y": 150, "target_label": "Run"}},
        },
    )
    assert r_guide.json()["result"]["data"]["status"] == "guided"

    # 4. Panic stop aborts and emits panic_stopped SSE event
    r_panic = client.post(
        "/mcp/computer_use",
        json={"jsonrpc": "2.0", "id": "cu-5", "method": "tools/call", "params": {"name": "panic_stop", "arguments": {"reason": "unit_test"}}},
    )
    assert r_panic.json()["result"]["data"]["aborted"] is True
    assert panic_kill_switch.is_aborted is True
    recent_types = {e["event_type"] for e in mcp_event_hub.recent(limit=25)}
    assert "guide_highlight" in recent_types
    assert "panic_stopped" in recent_types
    # Restore clean state for sibling tests
    panic_kill_switch.reset()
    client.post(
        "/mcp/computer_use",
        json={"jsonrpc": "2.0", "id": "cu-6", "method": "tools/call", "params": {"name": "set_computer_use_mode", "arguments": {"mode": "dry_run"}}},
    )
