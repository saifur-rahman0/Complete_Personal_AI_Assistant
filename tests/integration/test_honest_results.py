"""Agents must never report work as done unless a tool actually finished it."""

from unittest.mock import MagicMock, patch

import pytest

from contracts.tasks.models import TaskStatus
from contracts.router.models import RouteRequest
from decision_router.agents.base_agent import BaseSpecialistAgent, _all_work_succeeded
from decision_router.classifiers.system_one import KNOWN_FOLDERS, system_one_classifier
from mcp_core.protocol import JsonRpcRequest, ToolCallResult, ToolDefinition
from mcp_core.server import MCPNamespaceServer
from mcp_hub.namespaces import build_namespaces


@pytest.mark.parametrize(
    "status,ok", [("completed", True), ("failed", False), ("awaiting_approval", False), ("pending", False)]
)
def test_mcp_tool_result_follows_task_status(status, ok):
    task = {"id": "t1", "status": status, "error_message": "disk full" if status == "failed" else None}
    with patch("mcp_hub.namespaces._enqueue_and_wait", return_value=task):
        resp = build_namespaces()["filesystem"].handle_jsonrpc(
            JsonRpcRequest(
                id=1,
                method="tools/call",
                params={"name": "list_directory", "arguments": {"directory_path": "D:\\Media"}},
            )
        )
    result = resp.result
    assert (result["ok"], result["status"], result["tool"]) == (ok, status, "list_directory")
    if status == "failed":
        assert "disk full" in result["text"]
    elif not ok:
        assert "Not done yet" in result["text"]


class _Agent(BaseSpecialistAgent):
    role = "file_agent"
    allowed_namespaces = {"filesystem"}

    def __init__(self, plans, result=None):
        super().__init__(mcp_client=MagicMock())
        self.plans, self.result, self.calls = list(plans), result, 0

    def discover_tools(self, **_):
        return [ToolDefinition(name="copy_files", namespace="filesystem", description="copy")]

    def _call_llm(self, *_a, **_k):
        return self.plans.pop(0)

    def call_mcp_tool(self, *_a, **_k):
        self.calls += 1
        return self.result


def test_agent_claim_without_tool_is_not_success():
    claim = '{"action": "final", "answer": "I copied everything!"}'
    out = _Agent([claim, claim]).run("copy my files")
    assert out["ok"] is False
    assert out["message"].startswith("No action was taken.")


def test_agent_stops_and_reports_when_task_awaits_approval():
    pending = ToolCallResult(
        ok=False, status="awaiting_approval", namespace="filesystem", tool="copy_files", text="Not done yet: approval"
    )
    agent = _Agent(['{"action": "call_tool", "namespace": "filesystem", "tool": "copy_files"}'], pending)
    out = agent.run("copy my files")
    assert (out["ok"], out["status"], agent.calls) == (False, "awaiting_approval", 1)
    assert "Not done yet" in out["message"]


def test_failed_change_is_not_hidden_by_a_later_lookup():
    def r(tool, ok):
        return ToolCallResult(ok=ok, namespace="filesystem", tool=tool)

    assert not _all_work_succeeded([r("copy_files", False), r("search", True)], {"search"})
    assert _all_work_succeeded([r("search", False), r("copy_files", True)], {"search"})
    assert _all_work_succeeded([r("copy_files", False), r("copy_files", True)], {"search"})


def test_untrusted_tool_output_stays_marked_untrusted():
    server = MCPNamespaceServer("demo", description="demo")
    server.register_tool(
        "peek", "peek", lambda _a: ToolCallResult(namespace="", tool="", text="x"), taint_output="untrusted"
    )
    resp = server.handle_jsonrpc(JsonRpcRequest(id=1, method="tools/call", params={"name": "peek", "arguments": {}}))
    assert resp.result["taint_level"] == "untrusted"


@pytest.mark.parametrize(
    "prompt,folder",
    [
        ('Organize folder "D:\\Work\\tmp\\Downloads"', "D:\\Work\\tmp\\Downloads"),
        ("organize D:\\My Work\\cleaned please", "D:\\My Work\\cleaned"),
        ("Organize my Desktop", KNOWN_FOLDERS["desktop"]),
    ],
)
def test_organize_targets_the_folder_the_user_named(prompt, folder):
    decision = system_one_classifier.classify(RouteRequest(prompt=prompt))
    assert decision.structured_action == "organize_folder"
    assert decision.structured_payload["directory_path"] == folder
    assert decision.structured_payload["dry_run"] is False


def test_organize_never_guesses_an_unknown_folder():
    decision = system_one_classifier.classify(RouteRequest(prompt="organize the invoices folder"))
    assert decision.structured_action != "organize_folder"


def test_failed_task_replaces_dispatched_chat_message(tmp_path):
    from gateway.chat_store import ChatMessageStore

    store = ChatMessageStore(
        persist_path=str(tmp_path / "none.json"), database_url="", sqlite_path=str(tmp_path / "chat.db")
    )
    store.add_message(role="assistant", text="Dispatched task 'Copy' (Task ID: t-1)", device="assistant")
    store.add_message(role="assistant", text="Dispatched task 'Move' (Task ID: t-2)", device="assistant")
    store.apply_task_outcomes(
        [{"id": "t-1", "status": "failed", "error_message": "disk full"}, {"id": "t-2", "status": "running"}]
    )
    texts = [m["text"] for m in store.get_messages(limit=10)]
    assert "Task failed: disk full" in texts
    assert "Dispatched task 'Move' (Task ID: t-2)" in texts


def test_batch_move_reports_partial_failure(tmp_path):
    from windows_agent.executor import TaskExecutor
    from windows_agent.tools.file_tools import FileTools
    from windows_agent.verification.undo_stack import UndoStack

    src, dest = tmp_path / "src", tmp_path / "dest"
    src.mkdir()
    dest.mkdir()
    for name in ("a.txt", "b.txt"):
        (src / name).write_text(name)
    (dest / "a.txt").write_text("already here")

    client = MagicMock()
    executor = TaskExecutor(client=client, tools=FileTools(allowed_roots=[tmp_path]))
    executor.undo = UndoStack(db_path=tmp_path / "undo.db")
    executor._handle_move(
        MagicMock(id="t1"),
        {
            "source_paths": [str(src / "a.txt"), str(src / "b.txt")],
            "destination_path": str(dest),
            "require_approval": False,
        },
    )
    kwargs = client.update_task.call_args.kwargs
    assert kwargs["status"] == TaskStatus.FAILED
    assert "Moved 1 of 2" in kwargs["result_summary"] and "a.txt" in kwargs["error_message"]
    assert (dest / "a.txt").read_text() == "already here" and (dest / "b.txt").exists()
