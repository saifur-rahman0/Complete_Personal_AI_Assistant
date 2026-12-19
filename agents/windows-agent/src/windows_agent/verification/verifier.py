"""Post-action verification layer (Mark-LVIII pattern: done | unverified | failed)."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Dict, Optional

from contracts.execution import VerificationStatus, VerifiedActionResult


class ActionVerifier:
    """
    Verifies real OS/filesystem state after an action executes.
    Forces honest reporting:
      - DONE: post-action readback confirmed the expected state.
      - UNVERIFIED: action dispatched without reliable readback (e.g., blind external command/UI).
      - FAILED: post-action state contradicts expected outcome or raised an error.
    """

    def verify_exists(
        self,
        action: str,
        path: str | Path,
        *,
        undo_id: Optional[str] = None,
        expect_dir: Optional[bool] = None,
        message: str = "",
        data: Optional[Dict[str, Any]] = None,
    ) -> VerifiedActionResult:
        p = Path(path)
        exists = p.exists()
        if exists and expect_dir is True:
            ok = p.is_dir()
        elif exists and expect_dir is False:
            ok = p.is_file()
        else:
            ok = exists
        return VerifiedActionResult(
            action=action,
            status=VerificationStatus.DONE if ok else VerificationStatus.FAILED,
            message=message or (f"Verified '{p}' exists." if ok else f"Verification failed: '{p}' not found."),
            undo_id=undo_id,
            data={"path": str(p), **(data or {})},
        )

    def verify_move(
        self,
        src: str | Path,
        dst: str | Path,
        *,
        undo_id: Optional[str] = None,
        message: str = "",
    ) -> VerifiedActionResult:
        src_p = Path(src)
        dst_p = Path(dst)
        dst_ok = dst_p.exists()
        src_gone = not src_p.exists()
        if dst_ok and src_gone:
            return VerifiedActionResult(
                action="move_file",
                status=VerificationStatus.DONE,
                message=message or f"Verified move: '{src_p}' -> '{dst_p}'.",
                undo_id=undo_id,
                data={"src": str(src_p), "dst": str(dst_p)},
            )
        if dst_ok and not src_gone:
            return VerifiedActionResult(
                action="move_file",
                status=VerificationStatus.UNVERIFIED,
                message=f"Destination '{dst_p}' exists, but source '{src_p}' is still present.",
                undo_id=undo_id,
                data={"src": str(src_p), "dst": str(dst_p)},
            )
        return VerifiedActionResult(
            action="move_file",
            status=VerificationStatus.FAILED,
            message=f"Move verification failed: destination '{dst_p}' does not exist.",
            undo_id=undo_id,
            data={"src": str(src_p), "dst": str(dst_p)},
        )

    def verify_absent(
        self,
        action: str,
        path: str | Path,
        *,
        message: str = "",
        data: Optional[Dict[str, Any]] = None,
    ) -> VerifiedActionResult:
        p = Path(path)
        absent = not p.exists()
        return VerifiedActionResult(
            action=action,
            status=VerificationStatus.DONE if absent else VerificationStatus.FAILED,
            message=message or (f"Verified '{p}' was removed." if absent else f"Verification failed: '{p}' still exists."),
            data={"path": str(p), **(data or {})},
        )

    def verify_process_running(self, action: str, pid: Optional[int], app_name: str) -> VerifiedActionResult:
        if pid is None:
            return VerifiedActionResult(
                action=action,
                status=VerificationStatus.UNVERIFIED,
                message=f"Launched '{app_name}', but no PID was returned to verify.",
            )
        try:
            if sys.platform == "win32":
                res = subprocess.run(
                    ["tasklist", "/FI", f"PID eq {int(pid)}", "/NH"],
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                    shell=False,
                )
                running = str(pid) in (res.stdout or "")
                return VerifiedActionResult(
                    action=action,
                    status=VerificationStatus.DONE if running else VerificationStatus.UNVERIFIED,
                    message=(
                        f"Application '{app_name}' launched and verified running (PID: {pid})."
                        if running
                        else f"Application '{app_name}' launched (PID: {pid}), status unverified (process may have exited or delegated)."
                    ),
                    data={"pid": pid},
                )
        except Exception:
            pass
        return VerifiedActionResult(
            action=action,
            status=VerificationStatus.UNVERIFIED,
            message=f"Application '{app_name}' launched (PID: {pid}); post-launch check unavailable.",
            data={"pid": pid},
        )

    def verify_process_absent(self, image_name: str, target: str) -> VerifiedActionResult:
        if sys.platform != "win32" or not shutil.which("tasklist"):
            return VerifiedActionResult(
                action="app_close",
                status=VerificationStatus.UNVERIFIED,
                message=f"Close command dispatched for '{target}', unable to verify process exit on this OS.",
            )
        try:
            res = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq {image_name}", "/NH"],
                capture_output=True,
                text=True,
                timeout=3.0,
                shell=False,
            )
            still_running = image_name.lower() in (res.stdout or "").lower()
            return VerifiedActionResult(
                action="app_close",
                status=VerificationStatus.FAILED if still_running else VerificationStatus.DONE,
                message=(
                    f"Application '{target}' was closed and verified not running."
                    if not still_running
                    else f"Close sent to '{target}', but process '{image_name}' is still running."
                ),
                data={"image_name": image_name, "still_running": still_running},
            )
        except Exception:
            return VerifiedActionResult(
                action="app_close",
                status=VerificationStatus.UNVERIFIED,
                message=f"Close sent to '{target}', but post-action verification failed to run.",
                data={"image_name": image_name},
            )


action_verifier = ActionVerifier()
