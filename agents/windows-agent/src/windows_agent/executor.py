import logging
from pathlib import Path
import time
from typing import Any, Callable, Dict, List, Optional
from contracts.approvals.models import ApprovalResponse, ApprovalStatus
from contracts.desktop.models import (
    AllowlistedCommandType,
    ComputerUseAction,
    DesktopActionResult,
    DesktopActionType,
    MediaCommand,
    PowerCommand,
    WindowOperation,
)
from contracts.execution import VerificationStatus
from contracts.files.models import FileActionType
from contracts.tasks.models import TaskResponse, TaskStatus
from core_security.confirm_tokens import ConfirmTokenManager, confirm_token_manager
from windows_agent.actions.computer_use import ComputerUseDriver, computer_use_driver
from windows_agent.client import TaskServiceClient, task_client
from windows_agent.indexer import ColdFileIndexer, cold_indexer
from windows_agent.tools.app_tools import AppTools, app_tools
from windows_agent.tools.file_tools import FileTools, file_tools
from windows_agent.tools.script_tools import ScriptTools, script_tools
from windows_agent.tools.system_tools import POWER_NEEDS_APPROVAL, SystemTools, system_tools
from windows_agent.tools.telemetry_tools import TelemetryTools, telemetry_tools
from windows_agent.tools.window_tools import WindowTools, window_tools
from windows_agent.verification.undo_stack import UndoStack, undo_stack
from windows_agent.verification.verifier import ActionVerifier, action_verifier

logger = logging.getLogger("windows_agent.executor")
_MAX_COMMAND_OUTPUT_CHARS = 4000
_STOP_CHECK_S = 1.0

# Opening one of these runs a program instead of showing a document.
_RUNNABLE_SUFFIXES = {
    ".exe", ".msi", ".msix", ".appx", ".bat", ".cmd", ".com", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
    ".hta", ".scr", ".pif", ".reg", ".jar", ".lnk", ".url", ".py", ".pyw", ".cpl", ".msc",
}


class TaskExecutor:
    def __init__(
        self,
        client: TaskServiceClient = task_client,
        tools: FileTools = file_tools,
        telemetry: TelemetryTools = telemetry_tools,
        apps: AppTools = app_tools,
        scripts: ScriptTools = script_tools,
        verifier: ActionVerifier = action_verifier,
        undo: UndoStack = undo_stack,
        tokens: ConfirmTokenManager = confirm_token_manager,
        windows: WindowTools = window_tools,
        system: SystemTools = system_tools,
        index: ColdFileIndexer = cold_indexer,
    ) -> None:
        self.index = index
        self.windows = windows
        self.system = system
        self.client = client
        self.tools = tools
        self.telemetry = telemetry
        self.apps = apps
        self.scripts = scripts
        self.verifier = verifier
        self.undo = undo
        self.tokens = tokens

    def _verify_approval_token(
        self,
        resolved: ApprovalResponse,
        action_type: str,
        details: Dict[str, Any],
    ) -> Optional[str]:
        """
        Verifies single-use HMAC confirmation token if issued by task-service.
        Returns None on success, or an error message string if token verification fails.
        """
        tok = getattr(resolved, "confirm_token", None)
        if not tok:
            return None
        ok, reason = self.tokens.verify_and_consume(
            tok,
            approval_id=resolved.id,
            action_type=action_type,
            details=details,
        )
        return None if ok else reason


    def _ask_approval(self, task: TaskResponse, action_type: str, description: str, details: Dict[str, Any]) -> bool:
        """Waits for the user's decision. When it is not a yes, the task is closed as failed."""
        approval = self.client.request_approval(
            task_id=task.id, action_type=action_type, description=description, details=details
        )
        resolved = self.client.poll_approval(approval.id, timeout_seconds=300.0)
        error: Optional[str] = None
        if resolved.status != ApprovalStatus.APPROVED:
            error = resolved.rejection_reason or "Not approved by the user."
        else:
            error = self._verify_approval_token(resolved, action_type, details)
        if error:
            self.client.update_task(task.id, status=TaskStatus.FAILED, error_message=error)
        return error is None

    def _finish_desktop(self, task: TaskResponse, result: DesktopActionResult) -> None:
        ok = result.status == "success"
        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED if ok else TaskStatus.FAILED,
            result_summary=result.message,
            error_message=None if ok else result.message,
        )

    def _handle_power(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        command = PowerCommand(str(payload.get("command") or ""))
        if command in POWER_NEEDS_APPROVAL and not self._ask_approval(
            task, "power_control", f"{command.value.replace('_', ' ').capitalize()} this PC", {"command": command.value}
        ):
            return
        self._finish_desktop(task, self.system.power(command))

    def execute(self, task: TaskResponse) -> None:
        """Executes a single task dispatched to this Windows worker."""
        logger.info(f"Starting execution of task {task.id}: '{task.title}'")
        started = self.client.update_task(task.id, status=TaskStatus.RUNNING)
        if started is not None and started.status == TaskStatus.CANCELLED:
            logger.info(f"Task {task.id} was cancelled while it waited; nothing was done.")
            return

        try:
            payload = task.payload or {}
            action_str = payload.get("action")

            if not action_str:
                raise ValueError("Task payload missing required 'action' field.")

            # Resolve action to either FileActionType or DesktopActionType
            action = None
            try:
                action = FileActionType(action_str)
            except ValueError:
                try:
                    action = DesktopActionType(action_str)
                except ValueError:
                    raise ValueError(f"Unsupported action: '{action_str}'")

            # Route file actions
            if isinstance(action, FileActionType):
                if action == FileActionType.LIST_DIRECTORY:
                    self._handle_list(task, payload)
                elif action == FileActionType.SEARCH_FILES:
                    self._handle_search(task, payload)
                elif action == FileActionType.READ_FILE:
                    self._handle_read_file(task, payload)
                elif action == FileActionType.FIND_IN_FILES:
                    self._handle_find_in_files(task, payload)
                elif action == FileActionType.OPEN_FILE:
                    self._handle_open_file(task, payload)
                elif action == FileActionType.MOVE_FILE:
                    self._handle_move(task, payload)
                elif action == FileActionType.COPY_FILE:
                    self._handle_copy(task, payload)
                elif action == FileActionType.CREATE_FOLDER:
                    self._handle_create_folder(task, payload)
                elif action == FileActionType.RENAME_FILE:
                    self._handle_rename(task, payload)
                elif action == FileActionType.DELETE_FILE:
                    self._handle_delete(task, payload)
                elif action == FileActionType.ORGANIZE_FOLDER:
                    self._handle_organize(task, payload)
                elif action == FileActionType.UNDO_LAST:
                    self._handle_undo_last(task, payload)
                else:
                    raise NotImplementedError(f"File action '{action}' is not implemented.")

            # Route desktop actions
            elif isinstance(action, DesktopActionType):
                if action == DesktopActionType.SYSTEM_TELEMETRY:
                    self._handle_system_telemetry(task, payload)
                elif action == DesktopActionType.APP_LAUNCH:
                    self._handle_app_launch(task, payload)
                elif action == DesktopActionType.APP_CLOSE:
                    self._handle_app_close(task, payload)
                elif action == DesktopActionType.LIST_WINDOWS:
                    self._handle_list_windows(task, payload)
                elif action == DesktopActionType.RUN_ALLOWLISTED_COMMAND:
                    self._handle_allowlisted_command(task, payload)
                elif action == DesktopActionType.COMPUTER_USE:
                    self._handle_computer_use(task, payload)
                elif action == DesktopActionType.OPEN_URL:
                    self._finish_desktop(task, self.system.open_url(str(payload.get("url") or "")))
                elif action == DesktopActionType.PLAY_VIDEO:
                    self._finish_desktop(task, self.system.play_video(str(payload.get("query") or "")))
                elif action == DesktopActionType.WINDOW_CONTROL:
                    operation = WindowOperation(str(payload.get("operation") or "focus"))
                    self._finish_desktop(task, self.windows.control(operation, str(payload.get("target") or "")))
                elif action == DesktopActionType.MEDIA_CONTROL:
                    command = MediaCommand(str(payload.get("command") or ""))
                    self._finish_desktop(task, self.system.media(command, payload.get("level")))
                elif action == DesktopActionType.POWER_CONTROL:
                    self._handle_power(task, payload)
                else:
                    raise NotImplementedError(f"Desktop action '{action}' is not implemented.")

        except Exception as e:
            logger.error(f"Task {task.id} failed: {str(e)}", exc_info=True)
            self.client.update_task(
                task.id,
                status=TaskStatus.FAILED,
                error_message=str(e),
            )

    @staticmethod
    def _format_file_size(size_bytes: int) -> str:
        if size_bytes < 1024:
            return f"{size_bytes} B"
        elif size_bytes < 1024 * 1024:
            return f"{size_bytes / 1024:.1f} KB"
        elif size_bytes < 1024 * 1024 * 1024:
            return f"{size_bytes / (1024 * 1024):.1f} MB"
        else:
            return f"{size_bytes / (1024 * 1024 * 1024):.1f} GB"

    def _handle_list(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        folder = payload.get("directory_path")
        recursive = payload.get("recursive", False)
        items = self.tools.list_directory(folder, recursive=recursive)

        if items:
            self.index.note_visit(Path(items[0].path).parent)
        # Sort: directories first, then alphabetical
        items = sorted(items, key=lambda x: (not x.is_directory, x.name.lower()))

        lines = [f"Found {len(items)} item(s) in `{folder}`:\n"]
        for it in items[:60]:
            icon = "📁" if it.is_directory else "📄"
            size_label = "Folder" if it.is_directory else self._format_file_size(it.size_bytes)
            lines.append(f"{icon} [{it.name}]({it.path}) — `{size_label}`")

        if len(items) > 60:
            lines.append(f"\n*... and {len(items) - 60} more items.*")
        elif not items:
            lines.append("*(This folder is empty)*")

        summary = "\n".join(lines)
        result_data = {
            "type": "folder_list",
            "folder": str(folder),
            "count": len(items),
            "files": [
                {
                    "name": it.name,
                    "path": it.path,
                    "is_directory": it.is_directory,
                    "size_bytes": it.size_bytes,
                    "size_formatted": "Folder" if it.is_directory else self._format_file_size(it.size_bytes),
                    "modified_at": it.modified_at.isoformat() if it.modified_at else None,
                }
                for it in items
            ],
        }

        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED,
            result_summary=summary,
            result_data=result_data,
        )

    def _handle_search(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        folder = payload.get("directory_path")
        pattern = payload.get("pattern", "*")
        recursive = payload.get("recursive", True)
        matches = self.tools.search_files(folder, pattern=pattern, recursive=recursive)

        pat_clean = str(pattern or "*").strip()
        if pat_clean in ("", "*", "*.*"):
            matches = sorted(
                matches,
                key=lambda x: (
                    x.is_directory,
                    -(x.modified_at.timestamp() if x.modified_at else 0.0),
                    x.name.lower(),
                ),
            )
        else:
            matches = sorted(matches, key=lambda x: (not x.is_directory, x.name.lower()))

        folder_label = f"`{folder}`" if folder and str(folder).strip() else "Downloads & Documents"
        lines = [f"Found {len(matches)} file(s) matching `{pattern}` in {folder_label}:\n"]
        for it in matches[:60]:
            icon = "📁" if it.is_directory else "📄"
            size_label = "Folder" if it.is_directory else self._format_file_size(it.size_bytes)
            date_part = f" • {it.modified_at.astimezone().strftime('%Y-%m-%d')}" if it.modified_at else ""
            lines.append(f"{icon} [{it.name}]({it.path}) — `{size_label}`{date_part}")

        if not matches:
            lines.append(f"*No files found matching '{pattern}' in {folder_label}.*")
        elif len(matches) > 60:
            lines.append(f"\n*... and {len(matches) - 60} more items.*")

        summary = "\n".join(lines)
        result_data = {
            "type": "search_results",
            "pattern": pattern,
            "folder": str(folder) if folder else "all_roots",
            "count": len(matches),
            "files": [
                {
                    "name": it.name,
                    "path": it.path,
                    "is_directory": it.is_directory,
                    "size_bytes": it.size_bytes,
                    "size_formatted": "Folder" if it.is_directory else self._format_file_size(it.size_bytes),
                    "modified_at": it.modified_at.isoformat() if it.modified_at else None,
                }
                for it in matches
            ],
        }

        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED,
            result_summary=summary,
            result_data=result_data,
        )

    def _handle_read_file(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        file_path = payload.get("file_path") or payload.get("path") or payload.get("source_path")
        if not file_path:
            raise ValueError("Missing required 'file_path' parameter.")

        result = self.tools.read_file_content(file_path)
        self.index.note_visit(result["path"])
        content_preview = result["content"]
        trunc_note = f"\n\n*(Preview truncated: total size {self._format_file_size(result['size_bytes'])})*" if result["truncated"] else ""
        summary = f"📄 **File Content: `{result['name']}`**\n\n```\n{content_preview}\n```{trunc_note}"

        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED,
            result_summary=summary,
            result_data={"type": "file_content", **result},
        )

    def _handle_find_in_files(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        paths = payload.get("file_paths")
        looking_for = str(payload.get("looking_for") or "").strip()
        if not isinstance(paths, list) or not paths or not looking_for:
            raise ValueError("Both 'file_paths' and 'looking_for' are required.")
        files = self.tools.find_in_documents([str(p) for p in paths[:20]], looking_for)
        matched = sum(bool(f["matches"]) for f in files)
        self.index.note_visit(*(f["path"] for f in files if f["readable"]))
        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED,
            result_summary=f"Checked {len(files)} document(s) for '{looking_for}': found in {matched}.",
            result_data={"type": "find_in_files", "files": files},
        )

    def _stop_check(self, task: TaskResponse) -> Callable[[], bool]:
        """Tells long work whether its task was cancelled meanwhile. Asks at most once in `_STOP_CHECK_S`."""
        asked_at = time.monotonic()
        stopped = False

        def is_stopped() -> bool:
            nonlocal asked_at, stopped
            if not stopped and time.monotonic() - asked_at >= _STOP_CHECK_S:
                asked_at = time.monotonic()
                try:
                    stopped = self.client.is_cancelled(task.id)
                except Exception as e:  # no answer is not a reason to leave work half done
                    logger.debug("Could not ask whether task %s was cancelled: %s", task.id, e)
            return stopped

        return is_stopped

    def _handle_move(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        src = payload.get("source_path")
        src_list = payload.get("source_paths") or []
        dest = payload.get("destination_path")
        pattern = payload.get("pattern")
        dir_path = payload.get("directory_path")
        overwrite = payload.get("overwrite", False)
        require_approval = payload.get("require_approval", True)

        if not dest:
            raise ValueError("Missing required 'destination_path' parameter.")

        if src_list or (not src and pattern):
            sources = self.tools.resolve_batch_sources(
                source_path=src,
                source_paths=src_list,
                directory_path=dir_path,
                pattern=pattern,
            )
            if not sources:
                raise FileNotFoundError("No matching files found to move.")
            desc = f"Move {len(sources)} item(s) to '{dest}'"
            details_batch = {"sources": [str(s) for s in sources[:20]], "destination": dest, "overwrite": overwrite}
            if require_approval:
                approval = self.client.request_approval(
                    task_id=task.id,
                    action_type="file_move",
                    description=desc,
                    details=details_batch,
                )
                resolved = self.client.poll_approval(approval.id, timeout_seconds=300.0)
                if resolved.status != ApprovalStatus.APPROVED:
                    reason = resolved.rejection_reason or "Action was not approved by user."
                    self.client.update_task(
                        task.id,
                        status=TaskStatus.FAILED,
                        error_message=f"Move operation rejected: {reason}",
                    )
                    return
                tok_err = self._verify_approval_token(resolved, "file_move", details_batch)
                if tok_err:
                    self.client.update_task(task.id, status=TaskStatus.FAILED, error_message=f"Move token rejected: {tok_err}")
                    return
            moved_pairs = []
            errors: List[str] = []
            is_stopped = self._stop_check(task)
            stopped = False
            for s in sources:
                if is_stopped():
                    stopped = True
                    break
                try:
                    res_m = self.tools.move_file(s, dest, overwrite=overwrite, into_folder=True)
                except Exception as e:
                    errors.append(f"{Path(s).name}: {e}")
                    continue
                dst_actual = (res_m.details or {}).get("destination") or str(Path(dest) / Path(s).name)
                verified = self.verifier.verify_move(s, dst_actual, message=res_m.message)
                if verified.status == VerificationStatus.FAILED:
                    errors.append(f"{Path(s).name}: {verified.message}")
                else:
                    moved_pairs.append({"src": str(s), "dst": str(dst_actual)})
            self.index.note_visit(*(path for pair in moved_pairs[:40] for path in (pair["src"], pair["dst"])))
            undo_id = self.undo.record_batch_move(moved_pairs, description=desc) if moved_pairs else None
            self.client.update_task(
                task.id,
                status=TaskStatus.CANCELLED if stopped else TaskStatus.FAILED if errors else TaskStatus.COMPLETED,
                result_summary=f"{'Stopped. ' if stopped else ''}Moved {len(moved_pairs)} of {len(sources)} item(s) to '{dest}'.",
                error_message=f"{len(errors)} item(s) not moved: {'; '.join(errors[:3])}" if errors else None,
                result_data={
                    "type": "move_result",
                    "verification_status": (VerificationStatus.FAILED if errors else VerificationStatus.DONE).value,
                    "errors": errors[:20],
                    "undo_id": undo_id,
                    "count": len(moved_pairs),
                },
            )
            return

        if not src:
            raise ValueError("Missing required 'source_path' parameter.")

        details_single = {"source": src, "destination": dest, "overwrite": overwrite}
        if require_approval:
            approval = self.client.request_approval(
                task_id=task.id,
                action_type="file_move",
                description=f"Move '{src}' to '{dest}'",
                details=details_single,
            )
            resolved = self.client.poll_approval(approval.id, timeout_seconds=300.0)
            if resolved.status != ApprovalStatus.APPROVED:
                reason = resolved.rejection_reason or "Action was not approved by user."
                self.client.update_task(
                    task.id,
                    status=TaskStatus.FAILED,
                    error_message=f"Move operation rejected: {reason}",
                )
                return
            tok_err = self._verify_approval_token(resolved, "file_move", details_single)
            if tok_err:
                self.client.update_task(task.id, status=TaskStatus.FAILED, error_message=f"Move token rejected: {tok_err}")
                return

        result = self.tools.move_file(src, dest, overwrite=overwrite)
        dst_actual = (result.details or {}).get("destination") or str(Path(dest) / Path(src).name)
        verified = self.verifier.verify_move(src, dst_actual, message=result.message)
        self.index.note_visit(src, dst_actual)
        undo_id = self.undo.record_file_move(src, dst_actual) if verified.status == VerificationStatus.DONE else None
        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED if verified.status != VerificationStatus.FAILED else TaskStatus.FAILED,
            result_summary=verified.message,
            result_data={
                "type": "move_result",
                "verification_status": verified.status.value,
                "undo_id": undo_id,
                **result.model_dump(),
            },
        )

    def _handle_copy(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        dest = payload.get("destination_path")
        if not dest:
            raise ValueError("Missing required 'destination_path' parameter for copy.")
        overwrite = bool(payload.get("overwrite", False))
        require_approval = bool(payload.get("require_approval", False)) or overwrite

        if require_approval:
            approval = self.client.request_approval(
                task_id=task.id,
                action_type="file_copy",
                description=f"Copy files/folders to '{dest}' (overwrite={overwrite})",
                details={
                    "source": payload.get("source_path"),
                    "source_paths": payload.get("source_paths") or [],
                    "pattern": payload.get("pattern"),
                    "destination": dest,
                    "overwrite": overwrite,
                },
            )
            resolved = self.client.poll_approval(approval.id, timeout_seconds=300.0)
            if resolved.status != ApprovalStatus.APPROVED:
                reason = resolved.rejection_reason or "Copy operation rejected by user."
                self.client.update_task(
                    task.id,
                    status=TaskStatus.FAILED,
                    error_message=f"Copy operation rejected: {reason}",
                )
                return

        last_report = {"ts": 0.0, "pct": -1}

        def _report_copy_progress(info: Dict[str, Any]) -> None:
            now = time.monotonic()
            pct = int(info.get("progress_pct") or 0)
            force = bool(info.get("force"))
            if not force and (now - last_report["ts"] < 0.6) and pct == last_report["pct"]:
                return
            if not force and (now - last_report["ts"] < 0.35):
                return
            last_report["ts"] = now
            last_report["pct"] = pct
            clean_info = {k: v for k, v in info.items() if k != "force"}
            try:
                self.client.update_task(
                    task.id,
                    status=TaskStatus.RUNNING,
                    progress_pct=pct,
                    result_data=clean_info,
                )
            except Exception:
                pass

        result = self.tools.copy_files(
            destination_path=dest,
            source_path=payload.get("source_path"),
            source_paths=payload.get("source_paths") or None,
            directory_path=payload.get("directory_path"),
            pattern=payload.get("pattern"),
            recursive=bool(payload.get("recursive", True)),
            overwrite=overwrite,
            is_stopped=self._stop_check(task),
            on_progress=_report_copy_progress,
        )
        stopped = bool((result.details or {}).get("stopped"))
        copied_files = [
            {
                "name": item["name"],
                "path": item["destination"],
                "is_directory": False,
                "size_bytes": 0,
                "size_formatted": "Copied",
            }
            for item in (result.details or {}).get("copied", [])
        ]
        self.index.note_visit(*(item["path"] for item in copied_files[:40]))
        self.client.update_task(
            task.id,
            status=TaskStatus.CANCELLED if stopped else TaskStatus.COMPLETED if result.success else TaskStatus.FAILED,
            progress_pct=last_report["pct"] if stopped and last_report["pct"] >= 0 else (100 if result.success else None),
            result_summary=result.message,
            result_data={
                "type": "copy_result",
                "folder": (result.details or {}).get("destination", str(dest)),
                "count": len(copied_files),
                "files": copied_files,
                **result.model_dump(),
            },
        )

    def _handle_create_folder(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        folder = payload.get("directory_path") or payload.get("destination_path")
        if not folder:
            raise ValueError("Missing required 'directory_path' parameter.")
        result = self.tools.create_folder(folder)
        folder_path = (result.details or {}).get("path", str(folder))
        folder_name = (result.details or {}).get("name", str(folder))
        verified = self.verifier.verify_exists(
            "create_folder", folder_path, expect_dir=True, message=result.message
        )
        undo_id = self.undo.record_folder_create(folder_path) if verified.status == VerificationStatus.DONE else None
        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED if verified.status != VerificationStatus.FAILED else TaskStatus.FAILED,
            result_summary=verified.message,
            result_data={
                "type": "create_folder",
                "verification_status": verified.status.value,
                "undo_id": undo_id,
                "folder": folder_path,
                "count": 1,
                "files": [
                    {
                        "name": folder_name,
                        "path": folder_path,
                        "is_directory": True,
                        "size_bytes": 0,
                        "size_formatted": "Folder",
                    }
                ],
                **result.model_dump(),
            },
        )

    def _handle_organize(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        folder = payload.get("directory_path")
        strategy = payload.get("strategy", "by_extension")
        dry_run = payload.get("dry_run", False)

        preview = self.tools.preview_organize(folder, strategy=strategy)
        total_files = preview["total_files"]

        if dry_run or total_files == 0:
            summary = f"Preview: {total_files} files would be organized into {len(preview['categories'])} categories."
            self.client.update_task(
                task.id,
                status=TaskStatus.COMPLETED,
                result_summary=summary,
            )
            return

        approval = self.client.request_approval(
            task_id=task.id,
            action_type="folder_organize",
            description=f"Organize {total_files} files in '{folder}' into category folders ({list(preview['categories'].keys())})",
            details=preview,
        )

        resolved = self.client.poll_approval(approval.id, timeout_seconds=300.0)
        if resolved.status != ApprovalStatus.APPROVED:
            reason = resolved.rejection_reason or "Folder reorganization rejected by user."
            self.client.update_task(
                task.id,
                status=TaskStatus.FAILED,
                error_message=f"Reorganization rejected: {reason}",
            )
            return

        result = self.tools.execute_organize(folder, strategy=strategy)
        errors = (result.details or {}).get("errors") or []
        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED if result.success else TaskStatus.FAILED,
            result_summary=result.message,
            error_message=None if result.success else f"{result.message} {'; '.join(errors[:3])}",
        )

    def _handle_open_file(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        file_path = payload.get("path") or payload.get("file_path")
        if not file_path:
            raise ValueError("Missing required 'file_path' or 'path' parameter.")
        reveal = payload.get("reveal", False)
        if not reveal and Path(str(file_path).rstrip(". ")).suffix.lower() in _RUNNABLE_SUFFIXES and not self._ask_approval(
            task, "run_program", f"Run the program '{file_path}'", {"path": str(file_path)}
        ):
            return
        result = self.tools.open_file(file_path, reveal=reveal)
        self.index.note_visit((result.details or {}).get("path") or file_path)
        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED,
            result_summary=result.message,
            result_data={"type": "open_file", **result.model_dump()},
        )

    def _handle_rename(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        file_path = payload.get("file_path") or payload.get("path")
        new_name = payload.get("new_name")
        if not file_path or not new_name:
            raise ValueError("Missing required 'file_path' or 'new_name' parameter.")

        result = self.tools.rename_file(file_path, new_name)
        new_path = (result.details or {}).get("new_path") or str(Path(file_path).with_name(new_name))
        verified = self.verifier.verify_move(file_path, new_path, message=result.message)
        verified.action = "rename_file"
        self.index.note_visit(file_path, new_path)
        undo_id = self.undo.record_file_rename(file_path, new_path) if verified.status == VerificationStatus.DONE else None
        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED if verified.status != VerificationStatus.FAILED else TaskStatus.FAILED,
            result_summary=verified.message,
            result_data={
                "type": "rename_file",
                "verification_status": verified.status.value,
                "undo_id": undo_id,
                **result.model_dump(),
            },
        )

    def _handle_delete(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        file_path = payload.get("file_path") or payload.get("path")
        if not file_path:
            raise ValueError("Missing required 'file_path' parameter.")
        permanent = bool(payload.get("permanent", False))
        # Permanent deletes ALWAYS require human approval + confirm token; Recycle Bin deletes may run with chat confirmation (require_approval=False).
        require_approval = True if permanent else bool(payload.get("require_approval", True))
        details = {"file_path": str(file_path), "permanent": permanent}

        if require_approval:
            approval = self.client.request_approval(
                task_id=task.id,
                action_type="file_delete",
                description=f"Delete file '{file_path}' (permanent={permanent})",
                details=details,
            )
            resolved = self.client.poll_approval(approval.id, timeout_seconds=300.0)
            if resolved.status != ApprovalStatus.APPROVED:
                reason = resolved.rejection_reason or "File deletion rejected by user."
                self.client.update_task(
                    task.id,
                    status=TaskStatus.FAILED,
                    error_message=f"File deletion was rejected: {reason}",
                )
                return
            tok_err = self._verify_approval_token(resolved, "file_delete", details)
            if tok_err:
                self.client.update_task(
                    task.id,
                    status=TaskStatus.FAILED,
                    error_message=f"Delete confirmation token rejected: {tok_err}",
                )
                return

        result = self.tools.delete_file(file_path, permanent=permanent)
        verified = self.verifier.verify_absent("delete_file", file_path, message=result.message)
        self.index.note_visit(file_path)
        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED if verified.status != VerificationStatus.FAILED else TaskStatus.FAILED,
            result_summary=verified.message,
            result_data={
                "type": "delete_file",
                "verification_status": verified.status.value,
                **result.model_dump(),
            },
        )

    def _handle_undo_last(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        undo_id = payload.get("undo_id")
        res = self.undo.undo_last(undo_id=undo_id)
        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED if res.status == VerificationStatus.DONE else TaskStatus.FAILED,
            result_summary=res.message,
            error_message=None if res.status == VerificationStatus.DONE else res.message,
            result_data={"type": "undo_result", "verification_status": res.status.value, **res.model_dump()},
        )

    # --- Desktop Action Handlers ---

    def _handle_system_telemetry(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        snapshot = self.telemetry.collect_telemetry()
        bat = f", Battery: {snapshot.battery_percent}%" if snapshot.battery_percent is not None else ""
        charging = " (Charging)" if snapshot.is_charging else ""
        summary = (
            f"System Telemetry: CPU: {snapshot.cpu_percent}%, RAM: {snapshot.memory_used_percent}% "
            f"({snapshot.memory_total_gb} GB){bat}{charging}, Windows: {len(snapshot.open_windows)}"
        )
        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED,
            result_summary=summary,
            result_data={"type": "system_telemetry", **snapshot.model_dump(mode="json")},
        )

    def _handle_app_launch(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        app_name = payload.get("app_name")
        args = payload.get("arguments", [])
        if not app_name:
            raise ValueError("Missing required 'app_name' parameter.")

        self._finish_desktop(task, self.apps.launch_app(app_name, arguments=args))

    def _handle_app_close(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        target = payload.get("target")
        force = payload.get("force", False)
        require_approval = payload.get("require_approval", True)

        if not target:
            raise ValueError("Missing required 'target' parameter for app_close.")

        details_close = {"target": target, "force": force}
        if require_approval:
            approval = self.client.request_approval(
                task_id=task.id,
                action_type="app_close",
                description=f"Terminate desktop application '{target}'",
                details=details_close,
            )
            resolved = self.client.poll_approval(approval.id, timeout_seconds=300.0)
            if resolved.status != ApprovalStatus.APPROVED:
                reason = resolved.rejection_reason or "App termination rejected by user."
                self.client.update_task(
                    task.id,
                    status=TaskStatus.FAILED,
                    error_message=f"Termination rejected: {reason}",
                )
                return
            tok_err = self._verify_approval_token(resolved, "app_close", details_close)
            if tok_err:
                self.client.update_task(
                    task.id,
                    status=TaskStatus.FAILED,
                    error_message=f"App close token rejected: {tok_err}",
                )
                return

        res = self.apps.close_app(target, force=force)
        status = TaskStatus.COMPLETED if res.status == "success" else TaskStatus.FAILED
        self.client.update_task(
            task.id,
            status=status,
            result_summary=res.message,
            error_message=None if res.status == "success" else res.message,
            result_data=res.data or {},
        )

    def _handle_list_windows(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        raw_windows = self.telemetry.get_open_windows()
        safe_windows = self.apps.filter_controllable_windows([w.model_dump() for w in raw_windows])
        titles = [str(w.get("title") or "") for w in safe_windows if w.get("title")]
        summary = f"Active Windows ({len(titles)}): {', '.join(titles[:5])}" if titles else "No active desktop windows found."
        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED,
            result_summary=summary,
            result_data={
                "type": "window_list",
                "verification_status": VerificationStatus.DONE.value,
                "windows": safe_windows,
            },
        )

    def _handle_allowlisted_command(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        cmd_str = payload.get("command")
        if not cmd_str:
            raise ValueError("Missing required 'command' parameter.")

        cmd_type = AllowlistedCommandType(cmd_str)
        res = self.scripts.execute_command(cmd_type, params=payload.get("params"))

        output = str((res.data or {}).get("output") or "")[:_MAX_COMMAND_OUTPUT_CHARS]
        status = TaskStatus.COMPLETED if res.status == "success" else TaskStatus.FAILED
        self.client.update_task(
            task.id,
            status=status,
            result_summary="\n".join(filter(None, (res.message, output))),
            error_message=None if status == TaskStatus.COMPLETED else f"{res.message} {output}".strip(),
        )

    def _handle_computer_use(self, task: TaskResponse, payload: Dict[str, Any]) -> None:
        raw_cu = payload.get("computer_use") or {
            k: v for k, v in payload.items() if k != "action"
        }
        cu_action = ComputerUseAction(**raw_cu)
        driver: ComputerUseDriver = getattr(self, "computer_use", computer_use_driver)
        res = driver.execute(cu_action)
        if res.requires_confirmation and res.status == "confirmation_required":
            self.client.update_task(
                task.id,
                status=TaskStatus.AWAITING_APPROVAL,
                result_summary=res.message,
                result_data={"type": "computer_use_result", **res.model_dump(mode="json")},
            )
            return
        self.client.update_task(
            task.id,
            status=TaskStatus.COMPLETED if res.ok else TaskStatus.FAILED,
            result_summary=res.message,
            error_message=None if res.ok else res.message,
            result_data={"type": "computer_use_result", **res.model_dump(mode="json")},
        )


task_executor = TaskExecutor()
