"""The `desktop_action` tool: what the assistant may do on the PC, shared by typed chat and live voice."""

from __future__ import annotations

from typing import Any, Dict, Optional

from contracts.desktop.models import AllowlistedCommandType, DesktopActionType, MediaCommand, PowerCommand, WindowOperation

# Commands that only read something. Anything that changes the PC is left out here.
READ_ONLY_COMMANDS: Dict[AllowlistedCommandType, str] = {
    AllowlistedCommandType.BATTERY_REPORT: "battery health, capacity and charge cycles (powercfg /batteryreport)",
    AllowlistedCommandType.GET_DISK_SPACE: "free space of every drive",
    AllowlistedCommandType.GET_IP_CONFIG: "ipconfig",
    AllowlistedCommandType.GET_WIFI_STATUS: "Wi-Fi connection and signal",
    AllowlistedCommandType.GET_SYSTEM_INFO: "systeminfo",
}

DESKTOP_ACTION_TOOL: Dict[str, Any] = {
    "name": "desktop_action",
    "description": (
        "Control this Windows PC: open ANY installed application by name, close it, open a web page, play a song or video on YouTube, focus/minimize/"
        "maximize a window, change volume or playback, lock/sleep/restart/shut down, list windows, read CPU/RAM/battery charge, or run a ready-made CMD command and get its output. "
        "Closing an application and sleep/sign out/restart/shutdown wait for the user's approval in the app."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "app_launch | app_close | open_url | play_video | window_control | media_control | power_control | "
                    "list_windows | system_telemetry | run_allowlisted_command"
                ),
            },
            "app_name": {
                "type": "STRING",
                "description": "Application or window name in English letters, e.g. 'WhatsApp'. For app_launch, app_close, window_control.",
            },
            "url": {"type": "STRING", "description": "Full address for open_url, e.g. https://www.youtube.com"},
            "query": {"type": "STRING", "description": "For play_video: the song, video, singer or mood, e.g. 'relaxing bangla songs'. It finds the video, starts it and says whether it really plays."},
            "operation": {"type": "STRING", "description": f"For window_control: {' | '.join(o.value for o in WindowOperation)}"},
            "command": {
                "type": "STRING",
                "description": (
                    f"For media_control: {' | '.join(c.value for c in MediaCommand)}. "
                    f"For power_control: {' | '.join(c.value for c in PowerCommand)}. "
                    f"For run_allowlisted_command: {' | '.join(f'{c.value} ({what})' for c, what in READ_ONLY_COMMANDS.items())}"
                ),
            },
            "level": {"type": "INTEGER", "description": "Volume from 0 to 100, only with volume_set."},
        },
        "required": ["action"],
    },
}


def build_desktop_payload(args: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Turns tool arguments into a Windows task payload. Returns None when something needed is missing or unknown."""
    try:
        action = DesktopActionType(str(args.get("action") or "system_telemetry").strip().lower())
        name = str(args.get("app_name") or "").strip()
        command = str(args.get("command") or "").strip().lower()
        payload: Dict[str, Any] = {"action": action.value}
        if action == DesktopActionType.APP_LAUNCH and name:
            return {**payload, "app_name": name}
        if action == DesktopActionType.APP_CLOSE and name:
            return {**payload, "target": name, "require_approval": True}
        if action == DesktopActionType.OPEN_URL and args.get("url"):
            return {**payload, "url": str(args["url"]).strip()}
        if action == DesktopActionType.PLAY_VIDEO and str(args.get("query") or "").strip():
            return {**payload, "query": str(args["query"]).strip()}
        if action == DesktopActionType.WINDOW_CONTROL:
            operation = WindowOperation(str(args.get("operation") or "focus").strip().lower())
            if name or operation == WindowOperation.SHOW_DESKTOP:
                return {**payload, "operation": operation.value, "target": name}
        if action == DesktopActionType.MEDIA_CONTROL:
            media = MediaCommand(command)
            if media != MediaCommand.VOLUME_SET:
                return {**payload, "command": media.value}
            return {**payload, "command": media.value, "level": max(0, min(100, int(args["level"])))}
        if action == DesktopActionType.POWER_CONTROL:
            return {**payload, "command": PowerCommand(command).value}
        if action == DesktopActionType.RUN_ALLOWLISTED_COMMAND and AllowlistedCommandType(command) in READ_ONLY_COMMANDS:
            return {**payload, "command": command}
        if action in (DesktopActionType.LIST_WINDOWS, DesktopActionType.SYSTEM_TELEMETRY):
            return payload
    except (ValueError, KeyError, TypeError):
        pass
    return None
