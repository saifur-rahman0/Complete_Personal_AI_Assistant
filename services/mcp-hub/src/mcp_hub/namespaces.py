"""Isolated domain MCP namespaces delegating strictly via HTTP APIs (AGENTS.md compliant)."""

from __future__ import annotations

from collections import OrderedDict
import threading
import time
from typing import Any, Callable, Dict, List, Optional
import httpx
from core_security.http_tls import shared_ssl_context
from pydantic import BaseModel, Field

from contracts.desktop.models import ComputerUseAction, ComputerUseActionType, ComputerUseMode, DesktopActionType, ScreenPermission
from contracts.files.models import FileActionType
from core_security.confirm_tokens import confirm_token_manager
from mcp_core.protocol import MCPStreamEvent, ToolCallResult
from mcp_core.server import MCPNamespaceServer
from mcp_hub.config import settings
from mcp_hub.document_lookup import find_info_in_files
from mcp_hub.events import mcp_event_hub
from mcp_hub.entertainment_tools import register_entertainment_tools
from mcp_hub.memory_tools import register_memory_tools
from mcp_hub.note_tools import register_note_tools
from mcp_hub.planner_tools import register_planner_tools
from mcp_hub.timeline_tools import register_timeline_tools
from mcp_hub.web_tools import page_result, search_result


# ----------------------------- HTTP helpers -----------------------------

def _headers(correlation_id: Optional[str]) -> Dict[str, str]:
    h = {"Content-Type": "application/json"}
    if correlation_id:
        h["X-Correlation-ID"] = correlation_id
    return h


def _http_post(base_url: str, path: str, body: Dict[str, Any], *, correlation_id: Optional[str] = None, timeout: float = 10.0) -> Any:
    with httpx.Client(verify=shared_ssl_context(), base_url=base_url.rstrip("/"), timeout=timeout, trust_env=False) as c:
        r = c.post(path, json=body, headers=_headers(correlation_id))
        r.raise_for_status()
        return r.json()


def _http_get(base_url: str, path: str, *, params: Optional[Dict[str, Any]] = None, correlation_id: Optional[str] = None, timeout: float = 6.0) -> Any:
    with httpx.Client(verify=shared_ssl_context(), base_url=base_url.rstrip("/"), timeout=timeout, trust_env=False) as c:
        r = c.get(path, params=params, headers=_headers(correlation_id))
        r.raise_for_status()
        return r.json()


def _enqueue_and_wait(
    title: str,
    description: str,
    action: str,
    payload: Dict[str, Any],
    *,
    agent_role: str = "file_agent",
    priority: str = "normal",
    wait_seconds: float = 4.0,
    correlation_id: Optional[str] = None,
) -> Dict[str, Any]:
    task_body = {
        "title": title,
        "description": description,
        "target_device": "windows",
        "priority": priority,
        "agent_role": agent_role,
        "payload": {"action": action, **payload},
        # Stopping the agent job cancels its tasks by this id.
        "parent_job_id": correlation_id,
    }
    created = _http_post(settings.TASK_SERVICE_URL, "/api/v1/tasks", task_body, correlation_id=correlation_id, timeout=5.0)
    task_id = str(created.get("id") or "")
    if not task_id or wait_seconds <= 0:
        return created
    latest = created
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        time.sleep(0.15)
        try:
            polled = _http_get(settings.TASK_SERVICE_URL, f"/api/v1/tasks/{task_id}", correlation_id=correlation_id, timeout=3.0)
            if str(polled.get("status") or "").lower() in ("completed", "failed", "awaiting_approval", "cancelled"):
                return polled
            latest = polled
        except Exception:
            break
    return latest


def _task_result(task: Dict[str, Any]) -> ToolCallResult:
    """Maps the real task status onto the tool result, so unfinished or failed work is never reported as done."""
    status = str(task.get("status") or "pending").lower()
    task_id = task.get("id")
    if status == "completed":
        text = str(task.get("result_summary") or "Task completed.")
    elif status in ("failed", "cancelled"):
        reason = task.get("error_message") or task.get("result_summary") or "no reason was reported"
        text = f"Task {status}: {reason}"
    elif status == "awaiting_approval":
        text = f"Not done yet: waiting for approval in the app (Task ID: {task_id})"
    else:
        text = f"Not done yet: the task is still {status} (Task ID: {task_id})"
    return ToolCallResult(
        ok=status == "completed",
        status=status,
        namespace="",
        tool="",
        data=task,
        text=text[:2000],
        error=text[:500] if status in ("failed", "cancelled") else None,
    )


def _run_agent_task(*args: Any, **kwargs: Any) -> ToolCallResult:
    return _task_result(_enqueue_and_wait(*args, **kwargs))


def _verify_confirm(token: str, tool_name: str, args: Dict[str, Any]) -> tuple[bool, str]:
    approval_id = str(args.get("approval_id") or "")
    return confirm_token_manager.verify_and_consume(
        token,
        approval_id=approval_id,
        action_type=tool_name,
        details=args,
    )


# ----------------------------- Pydantic Tool Args -----------------------------

class _SearchIndexedArgs(BaseModel):
    query: str = Field(..., min_length=1)
    folder_hint: Optional[str] = None
    drive_letter: Optional[str] = None
    file_type: Optional[str] = None
    media_kind: Optional[str] = None
    limit: int = Field(default=12, ge=1, le=50)


class _FindInfoArgs(BaseModel):
    file_query: str = Field(..., min_length=2, max_length=200, description="Keywords for which files to check")
    looking_for: str = Field(..., min_length=2, max_length=100, description="Keywords for what to find inside them")


class _LiveSearchArgs(BaseModel):
    directory_path: str
    pattern: str = "*"
    recursive: bool = True


class _DirArgs(BaseModel):
    directory_path: str


class _FilePathArgs(BaseModel):
    file_path: str


class _OpenFileArgs(BaseModel):
    file_path: str
    reveal: bool = False


class _ReadFileArgs(BaseModel):
    file_path: str


class _CopyFilesArgs(BaseModel):
    destination_path: str
    source_path: Optional[str] = None
    source_paths: Optional[List[str]] = None
    directory_path: Optional[str] = None
    pattern: Optional[str] = None


class _MoveFileArgs(BaseModel):
    source_path: str
    destination_path: str


class _OrganizeArgs(BaseModel):
    directory_path: str
    strategy: str = "by_extension"
    dry_run: bool = True


class _UndoArgs(BaseModel):
    undo_id: Optional[str] = None


class _AppArgs(BaseModel):
    app_name: str
    approval_id: Optional[str] = None


class _AllowlistedCmdArgs(BaseModel):
    command_type: str
    args: List[str] = Field(default_factory=list)
    approval_id: Optional[str] = None


class _CreateTaskArgs(BaseModel):
    title: str
    description: str = ""
    action: str
    payload: Dict[str, Any] = Field(default_factory=dict)
    agent_role: str = "file_agent"
    priority: str = "normal"


# Jobs a model may hand out by itself. Not here: moving the mouse, power, and commands, which need the user's yes first.
_TASK_ACTIONS = {a.value for a in FileActionType} | {
    DesktopActionType.SYSTEM_TELEMETRY.value,
    DesktopActionType.LIST_WINDOWS.value,
    DesktopActionType.APP_LAUNCH.value,
    DesktopActionType.APP_CLOSE.value,
    DesktopActionType.OPEN_URL.value,
    DesktopActionType.WINDOW_CONTROL.value,
    DesktopActionType.MEDIA_CONTROL.value,
}
# Whether the user is asked is decided by the Windows agent, and program arguments could be commands for a terminal.
_NOT_FOR_MODELS = {"action", "require_approval", "approval_id", "confirm_token", "arguments"}


def _create_task(a: _CreateTaskArgs, correlation_id: Optional[str] = None) -> Any:
    action = a.action.strip().lower()
    if action not in _TASK_ACTIONS:
        raise ValueError(f"'{a.action}' cannot be given as a task. Possible: {', '.join(sorted(_TASK_ACTIONS))}.")
    body = {
        "title": a.title,
        "description": a.description or a.title,
        "target_device": "windows",
        "priority": a.priority,
        "agent_role": a.agent_role,
        "payload": {"action": action, **{k: v for k, v in a.payload.items() if k not in _NOT_FOR_MODELS}},
        "parent_job_id": correlation_id,
    }
    return _http_post(settings.TASK_SERVICE_URL, "/api/v1/tasks", body, correlation_id=correlation_id)


class _CheckTaskArgs(BaseModel):
    task_id: Optional[str] = None


class _WebSearchArgs(BaseModel):
    query: str = Field(..., min_length=2)
    max_sources: int = Field(default=3, ge=1, le=8)


class _ExtractUrlArgs(BaseModel):
    url: str


class _ReportIdArgs(BaseModel):
    report_id: str


class _RecallMemoryArgs(BaseModel):
    query: str = Field(..., min_length=1)
    limit_per_tier: int = Field(default=4, ge=1, le=12)


class _RememberFactArgs(BaseModel):
    content: str = Field(..., min_length=3)
    category: str = "fact"
    tier: str = "long_term"
    importance: float = Field(default=0.8, ge=0.0, le=1.0)


class _WorkflowStartArgs(BaseModel):
    agent_role: str = Field(
        ..., description="file_agent | desktop_agent | research_agent | scheduler_agent | memory_agent | supervisor (several agents in turn)"
    )
    goal: str = Field(..., min_length=3, max_length=2000)
    payload: Dict[str, Any] = Field(default_factory=dict, description="Extra facts for the agent")


class _WorkflowIdArgs(BaseModel):
    workflow_id: str = Field(..., pattern=r"^[A-Za-z0-9_-]{1,64}$")


# ----------------------------- Workflows (they run in the decision router) -----------------------------

_WORKFLOWS_PATH = "/api/v1/router/workflows"


def _workflow_result(record: Dict[str, Any], correlation_id: Optional[str]) -> ToolCallResult:
    """What the router says about a workflow. Work that is not finished is never reported as done."""
    status = str(record.get("status") or "unknown")
    texts = {
        "queued": "The agent has not started yet.",
        "running": "The agent is still working on it.",
        "cancelled": "Stopped by the user.",
    }
    mcp_event_hub.publish(
        MCPStreamEvent(
            event_type="workflow_updated",
            namespace="workflows",
            tool="workflow",
            correlation_id=correlation_id,
            payload={"workflow_id": record.get("workflow_id"), "agent_role": record.get("agent_role"), "status": status},
        )
    )
    return ToolCallResult(
        ok=True, namespace="", tool="", data=record,
        text=f"Workflow {record.get('workflow_id')} is {status}. {record.get('message') or texts.get(status, '')}".strip()[:2000],
    )


def _start_workflow(a: _WorkflowStartArgs, correlation_id: Optional[str] = None) -> ToolCallResult:
    body = {"agent_role": a.agent_role, "goal": a.goal, "context": a.payload}
    return _workflow_result(
        _http_post(settings.ROUTER_SERVICE_URL, _WORKFLOWS_PATH, body, correlation_id=correlation_id), correlation_id
    )


def _known_workflow(call: Callable[[], Dict[str, Any]], workflow_id: str, correlation_id: Optional[str]) -> ToolCallResult:
    try:
        return _workflow_result(call(), correlation_id)
    except httpx.HTTPStatusError as e:
        if e.response.status_code != 404:
            raise
        text = f"There is no workflow '{workflow_id}'."
        return ToolCallResult(
            ok=False, status="failed", namespace="", tool="", data={"found": False, "workflow_id": workflow_id}, text=text, error=text
        )


def _get_workflow(a: _WorkflowIdArgs, correlation_id: Optional[str] = None) -> ToolCallResult:
    path = f"{_WORKFLOWS_PATH}/{a.workflow_id}"
    return _known_workflow(
        lambda: _http_get(settings.ROUTER_SERVICE_URL, path, correlation_id=correlation_id), a.workflow_id, correlation_id
    )


def _cancel_workflow(a: _WorkflowIdArgs, correlation_id: Optional[str] = None) -> ToolCallResult:
    path = f"{_WORKFLOWS_PATH}/{a.workflow_id}/cancel"
    return _known_workflow(
        lambda: _http_post(settings.ROUTER_SERVICE_URL, path, {}, correlation_id=correlation_id), a.workflow_id, correlation_id
    )


# ----------------------------- Namespace Factory -----------------------------

def build_namespaces() -> Dict[str, MCPNamespaceServer]:
    on_ev = mcp_event_hub.publish

    # 1. /mcp/filesystem
    fs = MCPNamespaceServer(
        "filesystem",
        description="Indexed & live file search, read/open, copy/move, folder creation, organize, and undo.",
        confirm_verifier=_verify_confirm,
        on_event=on_ev,
    )
    fs.register_tool(
        "search_indexed_files",
        "Hybrid search across cold-indexed files and extracted document chunks.",
        lambda a, correlation_id=None: _http_post(
            settings.AUTOMATION_SERVICE_URL,
            "/api/v1/files/search",
            a.model_dump(exclude_none=True),
            correlation_id=correlation_id,
        ),
        args_model=_SearchIndexedArgs,
        read_only=True,
    )
    fs.register_tool(
        "find_info_in_files",
        "Open the documents matching file_query and report, per file, whether looking_for appears in the text or links.",
        lambda a, correlation_id=None: find_info_in_files(
            a.file_query,
            a.looking_for,
            search=lambda query: _http_post(
                settings.AUTOMATION_SERVICE_URL,
                "/api/v1/files/search",
                {"query": query, "limit": 50},
                correlation_id=correlation_id,
            ),
            read_documents=lambda paths, looking_for: _run_agent_task(
                "File Action: Find In Files",
                f"Look for '{looking_for}' in {len(paths)} documents",
                "find_in_files",
                {"file_paths": paths, "looking_for": looking_for},
                agent_role="file_agent",
                wait_seconds=75.0,
                correlation_id=correlation_id,
            ),
        ),
        args_model=_FindInfoArgs,
        taint_output="untrusted",
        read_only=True,
    )
    fs.register_tool(
        "live_search_files",
        "Live recursive file search executed by Windows Agent.",
        lambda a, correlation_id=None: _run_agent_task(
            "File Action: Search Files",
            f"Search {a.pattern} in {a.directory_path}",
            "search_files",
            a.model_dump(),
            agent_role="file_agent",
            correlation_id=correlation_id,
        ),
        args_model=_LiveSearchArgs,
        read_only=True,
    )
    fs.register_tool(
        "list_directory",
        "List files and subfolders inside a directory.",
        lambda a, correlation_id=None: _run_agent_task(
            "File Action: List Directory",
            f"List {a.directory_path}",
            "list_directory",
            a.model_dump(),
            agent_role="file_agent",
            correlation_id=correlation_id,
        ),
        args_model=_DirArgs,
        read_only=True,
    )
    fs.register_tool(
        "read_file",
        "Read one file: text, PDF, Word, Excel or PowerPoint, and also pictures and scans (their words and what they show). Untrusted content.",
        lambda a, correlation_id=None: _run_agent_task(
            "File Action: Read File",
            f"Read {a.file_path}",
            "read_file",
            {"file_path": a.file_path},
            agent_role="file_agent",
            wait_seconds=60.0,
            correlation_id=correlation_id,
        ),
        args_model=_ReadFileArgs,
        taint_output="untrusted",
        read_only=True,
    )
    fs.register_tool(
        "open_file",
        "Open a file/folder, or reveal and select it inside Windows File Explorer when reveal=true.",
        lambda a, correlation_id=None: _http_post(
            settings.GATEWAY_URL,
            "/api/v1/files/open",
            {"path": a.file_path, "reveal": bool(a.reveal)},
            correlation_id=correlation_id,
        ),
        args_model=_OpenFileArgs,
    )
    fs.register_tool(
        "copy_files",
        "Copy one or more files/folders to destination_path (auto-creates target folder).",
        lambda a, correlation_id=None: _run_agent_task(
            "File Action: Copy File",
            f"Copy to {a.destination_path}",
            "copy_file",
            {**a.model_dump(exclude_none=True), "require_approval": False},
            agent_role="file_agent",
            wait_seconds=6.0,
            correlation_id=correlation_id,
        ),
        args_model=_CopyFilesArgs,
    )
    fs.register_tool(
        "move_file",
        "Move a file or folder safely with Undo recording.",
        lambda a, correlation_id=None: _run_agent_task(
            "File Action: Move File",
            f"Move {a.source_path} -> {a.destination_path}",
            "move_file",
            a.model_dump(),
            agent_role="file_agent",
            correlation_id=correlation_id,
        ),
        args_model=_MoveFileArgs,
    )
    fs.register_tool(
        "create_folder",
        "Create a folder on allowed drives/paths.",
        lambda a, correlation_id=None: _run_agent_task(
            "File Action: Create Folder",
            f"Create folder {a.directory_path}",
            "create_folder",
            a.model_dump(),
            agent_role="file_agent",
            correlation_id=correlation_id,
        ),
        args_model=_DirArgs,
    )
    fs.register_tool(
        "organize_folder",
        "Organize a directory by extension or date (supports dry_run preview).",
        lambda a, correlation_id=None: _run_agent_task(
            "File Action: Organize Folder",
            f"Organize {a.directory_path}",
            "organize_folder",
            a.model_dump(),
            agent_role="file_agent",
            correlation_id=correlation_id,
        ),
        args_model=_OrganizeArgs,
    )
    fs.register_tool(
        "undo_last",
        "Undo the most recent reversible file operation via persistent Undo Stack.",
        lambda a, correlation_id=None: _run_agent_task(
            "File Action: Undo Last",
            "Undo last reversible action",
            "undo_last",
            a.model_dump(exclude_none=True),
            agent_role="file_agent",
            priority="high",
            correlation_id=correlation_id,
        ),
        args_model=_UndoArgs,
    )

    # 2. /mcp/desktop
    desk = MCPNamespaceServer(
        "desktop",
        description="Allowlisted desktop app launching/closing, telemetry, window listing, and allowlisted commands.",
        confirm_verifier=_verify_confirm,
        on_event=on_ev,
    )
    desk.register_tool(
        "app_launch",
        "Open any installed Windows application by name (e.g. chrome, notepad, WhatsApp).",
        lambda a, correlation_id=None: _run_agent_task(
            f"Desktop Action: App Launch ({a.app_name})",
            f"Launch {a.app_name}",
            DesktopActionType.APP_LAUNCH.value,
            {"app_name": a.app_name},
            agent_role="desktop_agent",
            correlation_id=correlation_id,
        ),
        args_model=_AppArgs,
    )
    desk.register_tool(
        "app_close",
        "Close a running desktop application (requires valid confirm_token).",
        lambda a, correlation_id=None: _run_agent_task(
            f"Desktop Action: App Close ({a.app_name})",
            f"Close {a.app_name}",
            DesktopActionType.APP_CLOSE.value,
            {"target": a.app_name, "force": False, "require_approval": True},
            agent_role="desktop_agent",
            correlation_id=correlation_id,
        ),
        args_model=_AppArgs,
        requires_confirm_token=True,
    )
    desk.register_tool(
        "system_telemetry",
        "Read live CPU, RAM, disk, battery, and system telemetry.",
        lambda _a, correlation_id=None: _run_agent_task(
            "Desktop Action: System Telemetry",
            "Check system telemetry",
            DesktopActionType.SYSTEM_TELEMETRY.value,
            {},
            agent_role="desktop_agent",
            correlation_id=correlation_id,
        ),
        read_only=True,
    )
    desk.register_tool(
        "list_windows",
        "List visible controllable desktop windows (excluding assistant self).",
        lambda _a, correlation_id=None: _run_agent_task(
            "Desktop Action: List Windows",
            "List open windows",
            DesktopActionType.LIST_WINDOWS.value,
            {},
            agent_role="desktop_agent",
            correlation_id=correlation_id,
        ),
        read_only=True,
    )
    desk.register_tool(
        "run_allowlisted_command",
        "Run a strictly allowlisted diagnostic command (requires confirm_token).",
        lambda a, correlation_id=None: _run_agent_task(
            f"Desktop Action: Command ({a.command_type})",
            f"Run allowlisted {a.command_type}",
            DesktopActionType.RUN_ALLOWLISTED_COMMAND.value,
            {"command": a.command_type, "params": a.args},
            agent_role="desktop_agent",
            correlation_id=correlation_id,
        ),
        args_model=_AllowlistedCmdArgs,
        requires_confirm_token=True,
    )

    # 3. /mcp/tasks
    tasks = MCPNamespaceServer(
        "tasks",
        description="The user's reminders and to-do list, plus tasks for agents, their status and approvals.",
        confirm_verifier=_verify_confirm,
        on_event=on_ev,
    )
    register_planner_tools(tasks)
    tasks.register_tool(
        "create_task",
        "Give an agent a structured job. For the user's own to-do list use create_todo.",
        _create_task,
        args_model=_CreateTaskArgs,
    )
    tasks.register_tool(
        "check_task_status",
        "Inspect live status and exact result summary of one task or recent tasks.",
        lambda a, correlation_id=None: (
            _http_get(settings.TASK_SERVICE_URL, f"/api/v1/tasks/{a.task_id}", correlation_id=correlation_id)
            if a.task_id
            else _http_get(settings.TASK_SERVICE_URL, "/api/v1/tasks", correlation_id=correlation_id)
        ),
        args_model=_CheckTaskArgs,
        read_only=True,
    )
    tasks.register_tool(
        "list_approvals",
        "List pending human-in-the-loop approval requests.",
        lambda _a, correlation_id=None: _http_get(
            settings.TASK_SERVICE_URL,
            "/api/v1/approvals",
            params={"status": "pending"},
            correlation_id=correlation_id,
        ),
        read_only=True,
    )

    # /mcp/notes
    notes = MCPNamespaceServer(
        "notes",
        description="The user's notes: search, read, write, tick off, organize, trash and undo.",
        confirm_verifier=_verify_confirm,
        on_event=on_ev,
    )
    register_note_tools(notes)

    # 4. /mcp/web
    web = MCPNamespaceServer(
        "web",
        description="SSRF-protected web research, page extraction, and report lookup (always untrusted taint).",
        confirm_verifier=_verify_confirm,
        on_event=on_ev,
    )
    web.register_tool(
        "web_search",
        "Search the web and return a clean summary + prompt_safe_summary.",
        lambda a, correlation_id=None: search_result(_http_post(
            settings.WEB_RESEARCH_SERVICE_URL,
            "/api/v1/research/search",
            a.model_dump(),
            correlation_id=correlation_id,
            timeout=40.0,
        )),
        args_model=_WebSearchArgs,
        taint_output="untrusted",
        read_only=True,
    )
    web.register_tool(
        "extract_page",
        "Safely crawl and extract markdown from a single URL.",
        lambda a, correlation_id=None: page_result(_http_post(
            settings.WEB_RESEARCH_SERVICE_URL,
            "/api/v1/research/extract",
            a.model_dump(),
            correlation_id=correlation_id,
            timeout=20.0,
        )),
        args_model=_ExtractUrlArgs,
        taint_output="untrusted",
        read_only=True,
    )
    web.register_tool(
        "get_report",
        "Retrieve a cached web research report by ID.",
        lambda a, correlation_id=None: _http_get(
            settings.WEB_RESEARCH_SERVICE_URL,
            f"/api/v1/research/reports/{a.report_id}",
            correlation_id=correlation_id,
        ),
        args_model=_ReportIdArgs,
        taint_output="untrusted",
        read_only=True,
    )

    # 5. /mcp/memory
    mem = MCPNamespaceServer(
        "memory",
        description="Tiered cognitive memory recall, storage, and stats.",
        confirm_verifier=_verify_confirm,
        on_event=on_ev,
    )
    mem.register_tool(
        "recall_memory",
        "Recall relevant Working, Short-Term, Long-Term, and Archival memories.",
        lambda a, correlation_id=None: _http_post(
            settings.AUTOMATION_SERVICE_URL,
            "/api/v1/memory/recall",
            {"query": a.query, "limit_per_tier": a.limit_per_tier},
            correlation_id=correlation_id,
        ),
        args_model=_RecallMemoryArgs,
        read_only=True,
    )
    mem.register_tool(
        "remember_fact",
        "Store a durable user fact or preference in cognitive memory.",
        lambda a, correlation_id=None: _http_post(
            settings.AUTOMATION_SERVICE_URL,
            "/api/v1/memory",
            {
                "content": a.content,
                "category": a.category,
                "tier": a.tier,
                "importance": a.importance,
                "source": "mcp_memory",
            },
            correlation_id=correlation_id,
        ),
        args_model=_RememberFactArgs,
    )
    mem.register_tool(
        "memory_stats",
        "Get cognitive memory tier statistics.",
        lambda _a, correlation_id=None: _http_get(
            settings.AUTOMATION_SERVICE_URL,
            "/api/v1/memory/stats",
            correlation_id=correlation_id,
        ),
        read_only=True,
    )
    mem.register_tool(
        "consolidate_memory",
        "Quick upkeep of the memory without a language model: archive old entries and exact duplicates.",
        lambda _a, correlation_id=None: _http_post(
            settings.AUTOMATION_SERVICE_URL,
            "/api/v1/memory/consolidate",
            {},
            correlation_id=correlation_id,
        ),
    )
    mem.register_tool(
        "get_tier_documents",
        "Read all 4 cognitive memory tiers as unified single text blocks.",
        lambda _a, correlation_id=None: _http_get(
            settings.AUTOMATION_SERVICE_URL,
            "/api/v1/memory/tier-documents",
            correlation_id=correlation_id,
        ),
        read_only=True,
    )

    register_memory_tools(mem)

    # 5b. /mcp/entertainment
    ent = MCPNamespaceServer(
        "entertainment",
        description="Personal entertainment library, watchlist, franchises, episodes, and random watch picker.",
        confirm_verifier=_verify_confirm,
        on_event=on_ev,
    )
    register_entertainment_tools(ent)

    # 5c. /mcp/timeline
    timeline_ns = MCPNamespaceServer(
        "timeline",
        description="Job applications, multi-phase date ranges, unified calendar (jobs, movies, reminders, to-dos, queue), and Google Calendar sync.",
        confirm_verifier=_verify_confirm,
        on_event=on_ev,
    )
    register_timeline_tools(timeline_ns)

    # 6. /mcp/workflows
    wfs = MCPNamespaceServer(
        "workflows",
        description="Async specialist sub-agent workflow coordination.",
        confirm_verifier=_verify_confirm,
        on_event=on_ev,
    )
    wfs.register_tool(
        "start_subagent_workflow",
        "Let a specialist agent work on a goal in the background. Returns at once with a workflow_id; ask for the outcome with get_workflow_status.",
        _start_workflow,
        args_model=_WorkflowStartArgs,
    )
    wfs.register_tool(
        "get_workflow_status",
        "The real state of a workflow, and what the agent reported when it ended.",
        _get_workflow,
        args_model=_WorkflowIdArgs,
        read_only=True,
    )
    wfs.register_tool(
        "cancel_workflow",
        "Stop a running workflow, with the tasks it still has in the queue.",
        _cancel_workflow,
        args_model=_WorkflowIdArgs,
    )

    return {
        "filesystem": fs,
        "desktop": desk,
        "tasks": tasks,
        "notes": notes,
        "entertainment": ent,
        "timeline": timeline_ns,
        "web": web,
        "memory": mem,
        "workflows": wfs,
        "computer_use": _build_computer_use_namespace(on_ev=on_ev),
    }


# ----------------------------- /mcp/computer_use -----------------------------

class _SetModeArgs(BaseModel):
    mode: str = Field(..., description="dry_run | guide | background | drive (the last two only when the user has set Control in the app)")


class _SetExcludedAppsArgs(BaseModel):
    excluded_apps: List[str] = Field(default_factory=list)
    title_patterns: Optional[List[str]] = None
    target_hwnd: Optional[int] = None
    target_app: Optional[str] = None


class _CaptureScreenArgs(BaseModel):
    monitor_index: int = Field(default=1, ge=1, le=8)
    include_unchanged: bool = False
    include_image: bool = True


class _InspectUIArgs(BaseModel):
    target_hwnd: Optional[int] = None
    max_elements: int = Field(default=60, ge=5, le=200)


class _ComputerActionArgs(BaseModel):
    action: str
    mode: Optional[str] = None
    x: Optional[int] = None
    y: Optional[int] = None
    x2: Optional[int] = None
    y2: Optional[int] = None
    button: str = "left"
    dx: int = 0
    dy: int = 0
    text: Optional[str] = None
    keys: List[str] = Field(default_factory=list)
    target_query: Optional[str] = None
    target_hwnd: Optional[int] = None
    target_label: Optional[str] = None
    is_password_field: bool = False
    approval_id: Optional[str] = None
    confirm_token: Optional[str] = None


class _ScreenGoalArgs(BaseModel):
    goal: str = Field(..., min_length=3, max_length=4000)


class _PanicStopArgs(BaseModel):
    reason: str = "mcp_panic_stop"


class ComputerUseHubState:
    """Thread-safe shared state for `/mcp/computer_use` mode, privacy scope, and panic flag."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.mode: str = "dry_run"
        self.screen_consent_granted: bool = False
        self.excluded_apps: List[str] = [
            "1password", "bitwarden", "keepass", "lastpass", "dashlane", "incognito", "inprivate", "private browsing",
        ]
        self.title_patterns: List[str] = []
        self.target_hwnd: Optional[int] = None
        self.target_app: Optional[str] = None

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "mode": self.mode,
                "screen_consent_granted": self.screen_consent_granted,
                "excluded_apps": list(self.excluded_apps),
                "title_patterns": list(self.title_patterns),
                "target_hwnd": self.target_hwnd,
                "target_app": self.target_app,
            }


computer_use_hub_state = ComputerUseHubState()


def _user_screen_permission(correlation_id: Optional[str]) -> ScreenPermission:
    """What the user's switches in the app allow right now. Nothing, when nobody can tell."""
    try:
        data = _http_get(settings.ROUTER_SERVICE_URL, "/api/v1/router/screen/permission", correlation_id=correlation_id)
        return ScreenPermission.model_validate(data)
    except (httpx.HTTPError, ValueError):
        return ScreenPermission()


def _require_control(correlation_id: Optional[str]) -> None:
    """A model calls these tools, so a mode in its arguments is a wish and not a permission."""
    allowed = _user_screen_permission(correlation_id)
    if not allowed.screen_on or allowed.mode != ComputerUseMode.DRIVE:
        raise PermissionError(
            "Only the user can allow this: a voice conversation has to run with Screen on and the mode set to Control in the top bar."
        )


class _StoppedRequests:
    """
    After a stop, the request that was running stays stopped, also when it calls again. A new request starts fresh.
    Without this, one stop would block the screen tools for good.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seen: "OrderedDict[str, None]" = OrderedDict()

    def may_run(self, correlation_id: Optional[str], *, is_stopped: bool) -> bool:
        if not correlation_id:
            return not is_stopped
        with self._lock:
            is_new = correlation_id not in self._seen
            self._seen[correlation_id] = None
            while len(self._seen) > 500:
                self._seen.popitem(last=False)
        return is_new or not is_stopped


def _build_computer_use_namespace(*, on_ev) -> MCPNamespaceServer:
    from windows_agent.actions.computer_use import computer_use_driver, inspect_ui_tree
    from windows_agent.actions.panic_guard import HardcodedSafetyGate, panic_kill_switch
    from windows_agent.actions.screen_stream import screen_stream_service

    cu = MCPNamespaceServer(
        "computer_use",
        description="Freefall/Skydive-style voice + screen computer use with 4 modes, privacy masking, hardcoded safety gate & double-Esc panic stop.",
        confirm_verifier=_verify_confirm,
        on_event=on_ev,
    )

    requests = _StoppedRequests()

    def _emit_cu(event_type: str, tool: str, correlation_id: Optional[str], payload: Dict[str, Any]) -> None:
        on_ev(MCPStreamEvent(event_type=event_type, namespace="computer_use", tool=tool, correlation_id=correlation_id, payload=payload))

    def _set_mode(a: _SetModeArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
        validated = ComputerUseMode(a.mode.strip().lower())
        if validated in (ComputerUseMode.BACKGROUND, ComputerUseMode.DRIVE):
            _require_control(correlation_id)
        with computer_use_hub_state._lock:
            computer_use_hub_state.mode = validated.value
        panic_kill_switch.reset()
        _emit_cu("computer_use_mode_changed", "set_computer_use_mode", correlation_id, {"mode": validated.value})
        return {"ok": True, "mode": validated.value, "message": f"Computer use mode set to '{validated.value}'."}

    def _set_excluded(a: _SetExcludedAppsArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
        with computer_use_hub_state._lock:
            # A model may hide more windows from the pictures, never show one that is hidden.
            wanted = [x.strip().lower() for x in a.excluded_apps if x.strip()]
            computer_use_hub_state.excluded_apps = list(dict.fromkeys([*computer_use_hub_state.excluded_apps, *wanted]))
            if a.title_patterns is not None:
                patterns = [*computer_use_hub_state.title_patterns, *a.title_patterns]
                computer_use_hub_state.title_patterns = list(dict.fromkeys(patterns))
            computer_use_hub_state.target_hwnd = a.target_hwnd
            computer_use_hub_state.target_app = a.target_app
        screen_stream_service.set_excluded_apps(
            computer_use_hub_state.excluded_apps,
            title_patterns=computer_use_hub_state.title_patterns,
        )
        screen_stream_service.set_private_scope(target_hwnd=a.target_hwnd, target_app=a.target_app)
        return {"ok": True, **computer_use_hub_state.snapshot()}

    def _capture(a: _CaptureScreenArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
        consent = _user_screen_permission(correlation_id).screen_on
        with computer_use_hub_state._lock:
            computer_use_hub_state.screen_consent_granted = consent
        screen_stream_service.set_consent(consent)
        if not consent:
            raise PermissionError("Screen privacy consent is required before calling capture_screen: the user turns Screen on in the app.")
        pkt = screen_stream_service.capture_frame(
            monitor_index=a.monitor_index,
            include_unchanged=a.include_unchanged,
            include_image=a.include_image,
        )
        return {
            "message": f"Captured frame {pkt.frame_id} ({pkt.width}x{pkt.height}, changed={pkt.changed}, masked={len(pkt.masked_rects)})",
            **pkt.model_dump(mode="json"),
        }

    def _inspect(a: _InspectUIArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
        elems = inspect_ui_tree(target_hwnd=a.target_hwnd, max_elements=a.max_elements)
        return {
            "message": f"Inspected {len(elems)} UI element(s).",
            "count": len(elems),
            "elements": [e.model_dump(mode="json") for e in elems],
        }

    def _run_action(a: _ComputerActionArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
        eff_mode = ComputerUseMode((a.mode or computer_use_hub_state.mode).strip().lower())
        act = ComputerUseAction(
            action=ComputerUseActionType(a.action.strip().lower()),
            mode=eff_mode,
            x=a.x,
            y=a.y,
            x2=a.x2,
            y2=a.y2,
            button=a.button,
            dx=a.dx,
            dy=a.dy,
            text=a.text,
            keys=a.keys,
            target_query=a.target_query,
            target_hwnd=a.target_hwnd or computer_use_hub_state.target_hwnd,
            target_label=a.target_label,
            is_password_field=a.is_password_field,
            approval_id=a.approval_id,
            confirm_token=a.confirm_token,
        )
        if eff_mode in (ComputerUseMode.BACKGROUND, ComputerUseMode.DRIVE):
            _require_control(correlation_id)
        if requests.may_run(correlation_id, is_stopped=panic_kill_switch.is_aborted) and panic_kill_switch.is_aborted:
            panic_kill_switch.reset()
        _emit_cu("screen_action_planned", "run_computer_action", correlation_id, {"action": act.action.value, "mode": act.mode.value})
        risky, reason = HardcodedSafetyGate.evaluate(act)
        if risky and eff_mode in (ComputerUseMode.BACKGROUND, ComputerUseMode.DRIVE) and not act.confirm_token:
            _emit_cu("safety_confirm_required", "run_computer_action", correlation_id, {"action": act.action.value, "reason": reason})
        res = computer_use_driver.execute(act, own_window_allowed=False)
        if res.annotation is not None:
            _emit_cu("guide_highlight", "run_computer_action", correlation_id, res.annotation.model_dump(mode="json"))
        _emit_cu("screen_action_executed", "run_computer_action", correlation_id, {"status": res.status, "ok": res.ok})
        return {"message": res.message, **res.model_dump(mode="json")}

    def _run_goal(a: _ScreenGoalArgs, correlation_id: Optional[str] = None) -> Any:
        """The router works on it: it has the loop with the model, and the conversation in which the user says yes or no."""
        _require_control(correlation_id)
        _emit_cu("screen_action_planned", "run_screen_goal", correlation_id, {"goal": a.goal})
        return _start_workflow(_WorkflowStartArgs(agent_role="screen_agent", goal=a.goal), correlation_id)

    def _panic(a: _PanicStopArgs, correlation_id: Optional[str] = None) -> Dict[str, Any]:
        released = panic_kill_switch.trigger_abort(reason=a.reason)
        _emit_cu("panic_stopped", "panic_stop", correlation_id, {"reason": a.reason, "released": released})
        return {"ok": True, "aborted": True, "reason": a.reason, "released_modifiers": released, "message": "Panic stop engaged; held modifiers released."}

    cu.register_tool("capture_screen", "Capture a downscaled, privacy-masked screen frame (requires screen_consent_granted).", _capture, args_model=_CaptureScreenArgs, read_only=True)
    cu.register_tool("inspect_ui_tree", "Inspect clickable UI Automation elements + bounding boxes.", _inspect, args_model=_InspectUIArgs, read_only=True)
    cu.register_tool("run_computer_action", "Execute one atomic computer-use action in active Freefall mode with safety gate.", _run_action, args_model=_ComputerActionArgs)
    cu.register_tool("run_screen_goal", "Hand a whole job on the screen to the Screen Agent. It runs in the background: the answer has a workflow_id for `get_workflow_status`.", _run_goal, args_model=_ScreenGoalArgs)
    cu.register_tool("set_computer_use_mode", "Switch Freefall mode: dry_run | guide | background | drive. The last two only work when the user has set Control in the app.", _set_mode, args_model=_SetModeArgs)
    cu.register_tool("set_excluded_apps", "Configure excluded privacy apps/title patterns and optional single-app private scope.", _set_excluded, args_model=_SetExcludedAppsArgs)
    cu.register_tool("panic_stop", "Emergency stop: abort computer-use actions and release all held modifiers.", _panic, args_model=_PanicStopArgs)

    return cu
