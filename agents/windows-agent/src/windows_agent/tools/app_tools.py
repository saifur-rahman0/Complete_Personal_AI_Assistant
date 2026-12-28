import logging
import os
import shutil
import subprocess
from typing import Dict, List, Optional, Set
from contracts.desktop.models import DesktopActionResult, DesktopActionType
from contracts.execution import VerificationStatus
from windows_agent.tools.installed_apps import InstalledAppCatalog, installed_apps
from windows_agent.tools.window_tools import WindowTools, window_tools
from windows_agent.verification.verifier import ActionVerifier, action_verifier

logger = logging.getLogger("windows_agent.tools.app")

# Short names that map straight to a program. Every other name is looked up among the installed applications.
APPROVED_APPLICATIONS: Dict[str, List[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "code": ["code.cmd", "code.exe"],
    "vscode": ["code.cmd", "code.exe"],
    "explorer": ["explorer.exe"],
    "file explorer": ["explorer.exe"],
    "windows explorer": ["explorer.exe"],
    "my computer": ["explorer.exe"],
    "this pc": ["explorer.exe"],
    "taskmgr": ["taskmgr.exe"],
    "edge": ["msedge.exe"],
    "chrome": ["chrome.exe", "google-chrome"],
    "google-chrome": ["chrome.exe", "google-chrome"],
    "terminal": ["wt.exe", "powershell.exe"],
}

# What people say -> the name in the Start menu. "cmd" would otherwise find "Git CMD".
_START_MENU_NAMES: Dict[str, str] = {
    "cmd": "Command Prompt", "cmd.exe": "Command Prompt", "command line": "Command Prompt", "command prompt": "Command Prompt",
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
    Launches and closes applications that are installed on this PC (known short names or the Start menu).
    Never runs a path or command given by a model, and never closes the assistant itself.
    """

    def __init__(
        self,
        allowlist: Optional[Dict[str, List[str]]] = None,
        verifier: ActionVerifier = action_verifier,
        protected_pids: Optional[Set[int]] = None,
        catalog: InstalledAppCatalog = installed_apps,
        windows: WindowTools = window_tools,
    ) -> None:
        self.allowlist = allowlist or APPROVED_APPLICATIONS
        self._catalog = catalog
        self._windows = windows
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
        """Opens an installed application without a shell, then checks that its window is really there."""
        safe_args = arguments or []
        for arg in safe_args:
            if ";" in arg or "&" in arg or "|" in arg:
                raise ValueError(f"Dangerous character in application argument: '{arg}'")

        name = app_name.strip().lower()
        if name in self.allowlist:
            label, cmd = app_name.strip(), [self.resolve_application_binary(name), *safe_args]
        else:
            app = self._catalog.find(_START_MENU_NAMES.get(name, app_name))
            label, cmd = app.name, ["explorer.exe", f"shell:AppsFolder\\{app.app_id}"]
        logger.info("Launching application: %s", cmd)

        before = self._windows.open_handles()
        try:
            proc = subprocess.Popen(cmd, shell=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            logger.error(f"Failed to launch '{app_name}': {e}")
            return DesktopActionResult(
                action=DesktopActionType.APP_LAUNCH,
                status="failed",
                message=f"Failed to launch application '{app_name}': {str(e)}",
                data={"verification_status": VerificationStatus.FAILED.value},
            )
        # Chrome, store apps and others hand over to another process and exit, so the window is the proof, not the PID.
        window = self._windows.wait_for_app_window(label, before)
        return DesktopActionResult(
            action=DesktopActionType.APP_LAUNCH,
            status="success",
            message=(
                f"Opened {label}. Its window is on the screen."
                if window
                else f"Started {label}. Windows accepted it, and its window may take a few more seconds to appear."
            ),
            data={
                "pid": proc.pid,
                "executable": cmd[0],
                "window_title": window.title if window else None,
                "verification_status": (VerificationStatus.DONE if window else VerificationStatus.UNVERIFIED).value,
            },
        )

    def close_app(self, target: str, force: bool = False) -> DesktopActionResult:
        """
        Asks an application to close, by process name or by its open windows.
        Strictly refuses self/protected assistant processes and verifies process exit afterward.
        """
        normalized_target = target.strip().lower()

        if self.is_self_or_protected_target(normalized_target):
            raise ValueError(
                f"Refused to close protected assistant process or window '{target}'."
            )

        known = next((c for key, c in self.allowlist.items() if normalized_target in (key, *map(str.lower, c))), None)
        # Ending explorer.exe would take the taskbar with it, so File Explorer is closed by its windows instead.
        if not known or "explorer.exe" in known:
            also = "cmd" if normalized_target in _START_MENU_NAMES else ""  # its window is titled "Command Prompt" or "...\\cmd.exe"
            return self._windows.close_windows(
                _START_MENU_NAMES.get(normalized_target, target), also=also, is_protected=self.is_self_or_protected_target
            )

        image_name = next((c for c in known if c.endswith(".exe")), known[0])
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
