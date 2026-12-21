import logging
import os
import shutil
import subprocess
from typing import Dict, List, Optional, Set
from contracts.desktop.models import DesktopActionResult, DesktopActionType
from contracts.execution import VerificationStatus
from windows_agent.verification.verifier import ActionVerifier, action_verifier

logger = logging.getLogger("windows_agent.tools.app")

# Strict, non-negotiable application allowlist
APPROVED_APPLICATIONS: Dict[str, List[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "code": ["code.cmd", "code.exe"],
    "vscode": ["code.cmd", "code.exe"],
    "explorer": ["explorer.exe"],
    "taskmgr": ["taskmgr.exe"],
    "edge": ["msedge.exe"],
    "chrome": ["chrome.exe", "google-chrome"],
    "google-chrome": ["chrome.exe", "google-chrome"],
    "terminal": ["wt.exe", "powershell.exe"],
}

# Mark-LVIII self-protection: never terminate, minimize, or hijack our own assistant/client
PROTECTED_SELF_PROCESSES: Set[str] = {
    "personal_ai_assistant_apps.exe",
    "personal_ai_assistant_apps",
    "jarvis.exe",
    "jarvis",
    "windows_agent.exe",
    "python.exe",
    "pythonw.exe",
}

PROTECTED_SELF_TITLE_KEYWORDS: Set[str] = {
    "personal_ai_assistant_apps",
    "jarvis ai",
}


class AppTools:
    """
    Safely launches and controls desktop applications from a strictly verified allowlist.
    Prevents command injection, execution of arbitrary binaries, and self-termination.
    """

    def __init__(
        self,
        allowlist: Optional[Dict[str, List[str]]] = None,
        verifier: ActionVerifier = action_verifier,
        protected_pids: Optional[Set[int]] = None,
    ) -> None:
        self.allowlist = allowlist or APPROVED_APPLICATIONS
        self._verifier = verifier
        self._protected_pids: Set[int] = set(protected_pids or set()) | {os.getpid()}

    def is_self_or_protected_target(
        self,
        target: str,
        *,
        pid: Optional[int] = None,
        window_title: Optional[str] = None,
    ) -> bool:
        """Returns True if target refers to this agent, the Flutter client UI, or a protected PID."""
        if pid is not None and int(pid) in self._protected_pids:
            return True
        norm = (target or "").strip().lower()
        if norm in PROTECTED_SELF_PROCESSES:
            return True
        if window_title:
            wt = window_title.strip().lower()
            if any(k in wt for k in PROTECTED_SELF_TITLE_KEYWORDS):
                return True
        if any(k in norm for k in PROTECTED_SELF_TITLE_KEYWORDS):
            return True
        return False

    def filter_controllable_windows(self, windows: List[Dict]) -> List[Dict]:
        """Filters out the assistant's own windows from controllable window lists."""
        safe = []
        for w in windows:
            title = str(w.get("title") or "")
            proc = str(w.get("process_name") or "")
            pid = w.get("pid")
            if self.is_self_or_protected_target(proc, pid=pid, window_title=title):
                continue
            safe.append(w)
        return safe

    def resolve_application_binary(self, app_name: str) -> str:
        """
        Validates app_name against the allowlist and resolves its absolute executable path.
        Raises ValueError if the application is not approved.
        """
        normalized_name = app_name.strip().lower()
        candidates = self.allowlist.get(normalized_name)

        if not candidates:
            raise ValueError(
                f"Application '{app_name}' is not in the approved desktop allowlist. "
                f"Approved applications: {list(self.allowlist.keys())}"
            )

        for candidate in candidates:
            resolved = shutil.which(candidate)
            if resolved:
                return resolved

        # Check standard Windows install locations for Chrome
        if normalized_name in ("chrome", "google-chrome"):
            chrome_paths = [
                os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), r"Google\Chrome\Application\chrome.exe"),
                os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), r"Google\Chrome\Application\chrome.exe"),
                os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
            ]
            for cp in chrome_paths:
                if cp and os.path.isfile(cp):
                    return cp

        # Fallback to candidate binary name if on Windows system path
        return candidates[0]

    def launch_app(self, app_name: str, arguments: Optional[List[str]] = None) -> DesktopActionResult:
        """Launches an approved desktop application safely without shell interpretation and verifies PID."""
        binary_path = self.resolve_application_binary(app_name)
        safe_args = arguments or []

        for arg in safe_args:
            if ";" in arg or "&" in arg or "|" in arg:
                raise ValueError(f"Dangerous character in application argument: '{arg}'")

        cmd = [binary_path] + safe_args
        logger.info(f"Launching approved application: {cmd}")

        try:
            proc = subprocess.Popen(
                cmd,
                shell=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            verified = self._verifier.verify_process_running("app_launch", proc.pid, app_name)
            return DesktopActionResult(
                action=DesktopActionType.APP_LAUNCH,
                status="failed" if verified.status == VerificationStatus.FAILED else "success",
                message=verified.message,
                data={
                    "pid": proc.pid,
                    "executable": binary_path,
                    "verification_status": verified.status.value,
                },
            )
        except Exception as e:
            logger.error(f"Failed to launch '{app_name}': {e}")
            return DesktopActionResult(
                action=DesktopActionType.APP_LAUNCH,
                status="failed",
                message=f"Failed to launch application '{app_name}': {str(e)}",
                data={"verification_status": VerificationStatus.FAILED.value},
            )

    def close_app(self, target: str, force: bool = False) -> DesktopActionResult:
        """
        Safely closes an approved desktop application by process name.
        Strictly refuses self/protected assistant processes and verifies process exit afterward.
        """
        normalized_target = target.strip().lower()

        if self.is_self_or_protected_target(normalized_target):
            raise ValueError(
                f"Refused to close protected assistant process or window '{target}'."
            )

        is_approved = any(
            normalized_target in key or any(normalized_target in c.lower() for c in candidates)
            for key, candidates in self.allowlist.items()
        )

        if not is_approved:
            raise ValueError(
                f"Target application '{target}' is not an approved controllable app. "
                f"Allowed applications: {list(self.allowlist.keys())}"
            )

        image_name = (
            normalized_target if normalized_target.endswith(".exe") else f"{normalized_target}.exe"
        )
        cmd = ["taskkill", "/IM", image_name]
        if force:
            cmd.append("/F")

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=5.0,
                shell=False,
            )
            if result.returncode == 0:
                verified = self._verifier.verify_process_absent(image_name, target)
                return DesktopActionResult(
                    action=DesktopActionType.APP_CLOSE,
                    status="failed" if verified.status == VerificationStatus.FAILED else "success",
                    message=verified.message,
                    data={
                        "output": result.stdout.strip(),
                        "verification_status": verified.status.value,
                    },
                )
            else:
                return DesktopActionResult(
                    action=DesktopActionType.APP_CLOSE,
                    status="failed",
                    message=f"Could not close '{target}': {result.stderr.strip() or 'Process not found.'}",
                    data={"verification_status": VerificationStatus.FAILED.value},
                )
        except Exception as e:
            return DesktopActionResult(
                action=DesktopActionType.APP_CLOSE,
                status="failed",
                message=f"Error closing '{target}': {str(e)}",
                data={"verification_status": VerificationStatus.FAILED.value},
            )


app_tools = AppTools()
