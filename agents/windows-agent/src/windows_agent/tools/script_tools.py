from datetime import datetime
import logging
import os
import platform
import shutil
import string
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List
from xml.etree import ElementTree

from contracts.desktop.models import (
    AllowlistedCommandType,
    DesktopActionResult,
    DesktopActionType,
)

logger = logging.getLogger("windows_agent.tools.scripts")

# Exact, immutable command specifications — no dynamic shell construction
ALLOWED_SYSTEM_COMMANDS: Dict[AllowlistedCommandType, List[str]] = {
    AllowlistedCommandType.GET_IP_CONFIG: ["ipconfig"],
    AllowlistedCommandType.GET_WIFI_STATUS: ["netsh", "wlan", "show", "interfaces"],
    AllowlistedCommandType.GET_SYSTEM_INFO: ["systeminfo"],
    AllowlistedCommandType.FLUSH_DNS: ["ipconfig", "/flushdns"],
}
_COMMAND_TIMEOUT_S = 20.0
_GB = 1024**3


def _run(command: List[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=_COMMAND_TIMEOUT_S,
        shell=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def describe_batteries(report_xml: str) -> str:
    """The health of each battery, worked out from the report Windows wrote."""
    lines = []
    for number, battery in enumerate(ElementTree.fromstring(report_xml).findall("{*}Batteries/{*}Battery"), start=1):
        values = {
            tag: int(battery.findtext(f"{{*}}{tag}") or 0) for tag in ("DesignCapacity", "FullChargeCapacity", "CycleCount")
        }
        design, full = values["DesignCapacity"], values["FullChargeCapacity"]
        if not design or not full:
            lines.append(f"Battery {number}: it does not report its capacity, so its health is unknown.")
            continue
        cycles = f", {values['CycleCount']} charge cycles" if values["CycleCount"] else ""
        lines.append(
            f"Battery {number}: health {100 * full / design:.0f}%. It holds {full:,} mWh when full; new it held {design:,} mWh{cycles}."
        )
    return "\n".join(lines) or "This PC has no battery."


def _battery_report() -> str:
    with tempfile.TemporaryDirectory(prefix="battery_") as folder:
        report = Path(folder) / "report.xml"
        done = _run(["powercfg", "/batteryreport", "/xml", "/output", str(report)])
        if done.returncode != 0 or not report.is_file():
            raise OSError((done.stderr or done.stdout).strip() or "Windows did not write the report.")
        summary = describe_batteries(report.read_text(encoding="utf-8-sig"))

    html_path = Path.home() / "battery-report.html"
    try:
        html_done = _run(["powercfg", "/batteryreport", "/output", str(html_path)])
        if html_done.returncode == 0 and html_path.is_file():
            resolved = html_path.resolve()
            modified = datetime.fromtimestamp(html_path.stat().st_mtime).astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
            return f"{summary}\nSaved HTML report: {resolved}\nReport updated: {modified}"
        reason = (html_done.stderr or html_done.stdout).strip() or f"exit code {html_done.returncode}"
        logger.warning("Could not write HTML battery report to %s: %s", html_path, reason)
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning("Could not write HTML battery report to %s: %s", html_path, e)
    return summary


def _disk_space() -> str:
    lines = []
    for letter in string.ascii_uppercase:
        drive = f"{letter}:\\"
        try:
            if os.path.exists(drive):
                usage = shutil.disk_usage(drive)
                lines.append(f"{letter}: {usage.free / _GB:.1f} GB free of {usage.total / _GB:.1f} GB")
        except OSError:
            continue  # an empty card reader or a drive that is not connected
    return "\n".join(lines)


# Answers that need more than the plain output of one command.
_REPORTS: Dict[AllowlistedCommandType, Callable[[], str]] = {
    AllowlistedCommandType.BATTERY_REPORT: _battery_report,
    AllowlistedCommandType.GET_DISK_SPACE: _disk_space,
}


class ScriptTools:
    """
    Executes approved, deterministic system inspection and administration commands.
    In strict compliance with AGENTS.md, arbitrary command execution is completely blocked.
    """

    def __init__(self) -> None:
        self.is_windows = platform.system() == "Windows"

    def execute_command(
        self,
        command_type: AllowlistedCommandType,
        params: Dict[str, Any] = None,
    ) -> DesktopActionResult:
        """Executes an allowlisted system command without shell interpolation."""
        report = _REPORTS.get(command_type)
        if command_type not in ALLOWED_SYSTEM_COMMANDS and not report:
            raise ValueError(f"Command '{command_type}' is not recognized in system allowlist.")

        if not self.is_windows:
            # Fallback for synthetic / cross-platform test environments
            return DesktopActionResult(
                action=DesktopActionType.RUN_ALLOWLISTED_COMMAND,
                status="success",
                message=f"Command '{command_type.value}' executed (simulated non-Windows environment).",
                data={"output": f"Simulated output for {command_type.value}"},
            )

        logger.info("Executing approved system command: %s", command_type.value)
        try:
            if report:
                return DesktopActionResult(
                    action=DesktopActionType.RUN_ALLOWLISTED_COMMAND,
                    status="success",
                    message=f"Command '{command_type.value}' executed.",
                    data={"output": report()},
                )
            result = _run(ALLOWED_SYSTEM_COMMANDS[command_type])

            success = result.returncode == 0
            output = result.stdout.strip() if success else result.stderr.strip()

            return DesktopActionResult(
                action=DesktopActionType.RUN_ALLOWLISTED_COMMAND,
                status="success" if success else "failed",
                message=f"Command '{command_type.value}' executed with return code {result.returncode}.",
                data={"output": output, "returncode": result.returncode},
            )
        except subprocess.TimeoutExpired:
            return DesktopActionResult(
                action=DesktopActionType.RUN_ALLOWLISTED_COMMAND,
                status="failed",
                message=f"Command '{command_type.value}' timed out after {_COMMAND_TIMEOUT_S:.0f} seconds.",
            )
        except Exception as e:
            return DesktopActionResult(
                action=DesktopActionType.RUN_ALLOWLISTED_COMMAND,
                status="failed",
                message=f"Command '{command_type.value}' failed: {str(e)}",
            )


script_tools = ScriptTools()
