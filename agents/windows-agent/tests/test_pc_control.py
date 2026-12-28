"""Opening any installed application, and window, web, sound and power control."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from contracts.approvals.models import ApprovalResponse, ApprovalStatus
from contracts.desktop.models import MediaCommand, PowerCommand, WindowOperation
from contracts.tasks.models import TaskPriority, TaskResponse, TaskStatus, TaskTargetDevice
from windows_agent.actions.gui_grounding import WindowBox
from windows_agent.executor import TaskExecutor
from windows_agent.tools.app_tools import AppTools
from windows_agent.tools.installed_apps import InstalledApp, InstalledAppCatalog
from windows_agent.tools.system_tools import SystemTools, normalize_web_url
from windows_agent.tools.window_tools import WindowTools

APPS = [
    InstalledApp("WhatsApp", "5319275A.WhatsAppDesktop!App"),
    InstalledApp("Uninstall PotPlayer", "pot-uninstall"),
    InstalledApp("PotPlayer 64 bit", "pot"),
    InstalledApp("Android Studio", "studio"),
]


def _window(hwnd: int, title: str) -> WindowBox:
    return WindowBox(hwnd, title, 0, 0, 800, 600)


def _windows(before: list, after: list, **extra) -> WindowTools:
    states = iter([before])
    return WindowTools(
        window_provider=lambda: after,
        visible_provider=lambda: next(states, after),
        sleep=lambda s: None,
        **{"raise_window": lambda h: True, "show_window": lambda h, c: None, "close_window": lambda h: None, **extra},
    )


def _apps(windows: WindowTools) -> AppTools:
    return AppTools(catalog=InstalledAppCatalog(lambda: APPS), windows=windows)


def _run(payload: dict, *, approved: bool = True, **parts) -> tuple[MagicMock, dict]:
    client, now = MagicMock(), datetime.now(timezone.utc)
    client.request_approval.return_value = MagicMock(id="a1")
    client.poll_approval.return_value = ApprovalResponse(
        id="a1", task_id="t", action_type="x", description="x", details={}, created_at=now,
        status=ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED,
    )
    task = TaskResponse(
        id="t", title="t", description="t", target_device=TaskTargetDevice.WINDOWS, priority=TaskPriority.NORMAL,
        status=TaskStatus.PENDING, payload=payload, created_at=now, updated_at=now,
    )
    TaskExecutor(client=client, **parts).execute(task)
    return client, client.update_task.call_args.kwargs


def test_opens_any_installed_app_and_reports_its_window():
    raised = []
    tools = _apps(_windows([], [_window(5, "WhatsApp")], raise_window=lambda h: raised.append(h) or True))
    with patch("subprocess.Popen", return_value=MagicMock(pid=1)) as popen:
        result = tools.launch_app("whatsapp")
    assert popen.call_args.args[0] == ["explorer.exe", r"shell:AppsFolder\5319275A.WhatsAppDesktop!App"]
    assert result.status == "success" and result.message == "Opened WhatsApp. Its window is on the screen."
    assert raised == [5]


def test_app_that_hands_over_to_a_running_copy_still_counts_as_opened():
    window = _window(9, "New Tab - Google Chrome")
    with patch("subprocess.Popen", return_value=MagicMock(pid=7956)):
        result = _apps(_windows([window], [window])).launch_app("chrome")
    assert result.status == "success" and result.message.startswith("Opened chrome")
    assert "unverified" not in result.message


def test_uninstallers_and_unknown_names_are_not_opened():
    catalog = InstalledAppCatalog(lambda: APPS)
    assert catalog.find("potplayer").app_id == "pot"
    with pytest.raises(ValueError, match="No installed application"):
        catalog.find("uninstall")
    with pytest.raises(ValueError, match="Similar names: Android Studio"):
        catalog.find("studio premium suite")


def test_cmd_is_the_command_prompt_and_not_a_web_page_about_it():
    apps = [InstalledApp("Git CMD", "git"), InstalledApp("Command Prompt", "prompt")]
    windows = _windows([], [_window(5, "Command Prompt")])
    with patch("subprocess.Popen", return_value=MagicMock(pid=1)) as popen:
        result = AppTools(windows=windows, catalog=InstalledAppCatalog(lambda: apps)).launch_app("cmd")
    assert popen.call_args.args[0][1].endswith("prompt") and result.message.startswith("Opened Command Prompt")

    page = _window(1, "cmd battery report - Google Search - Google Chrome")
    song = _window(2, "A song - YouTube - Google Chrome")
    prompt = _window(3, r"C:\WINDOWS\system32\cmd.exe")

    def closed_by(name, *state):
        state, closed = list(state), []

        def close(hwnd):
            closed.append(hwnd)
            state[:] = [w for w in state if w.hwnd != hwnd]

        found = WindowTools(window_provider=lambda: state, visible_provider=lambda: list(state), close_window=close, sleep=lambda s: None)
        _apps(found).close_app(name)
        return closed

    assert closed_by("cmd", page, song, prompt) == [3]
    assert closed_by("cmd", page) == []
    assert closed_by("YouTube", page, song) == [2]


def test_closing_uses_the_window_and_protects_the_assistant():
    closed, state = [], [_window(3, "WhatsApp"), _window(4, "Jarvis AI")]

    def close(hwnd):
        closed.append(hwnd)
        state[:] = [w for w in state if w.hwnd != hwnd]

    windows = WindowTools(window_provider=lambda: state, visible_provider=lambda: list(state), close_window=close, sleep=lambda s: None)
    tools = _apps(windows)
    assert tools.close_app("WhatsApp").status == "success" and closed == [3]
    with pytest.raises(ValueError, match="Refused"):
        tools.close_app("Jarvis AI")
    assert tools.close_app("WhatsApp").status == "failed"


def test_window_control():
    shown = []
    windows = _windows([], [_window(3, "Notes")], show_window=lambda h, c: shown.append((h, c)))
    windows.open_handles()
    assert windows.control(WindowOperation.MINIMIZE, "notes").status == "success" and shown == [(3, 6)]
    assert windows.control(WindowOperation.FOCUS, "missing").status == "failed"


@pytest.mark.parametrize("url", ["file:///C:/Windows", "javascript:alert(1)", "ms-settings:x", "youtube", "https://a:b@x.com", ""])
def test_only_web_addresses_open(url):
    with pytest.raises(ValueError):
        normalize_web_url(url)


def test_web_and_volume():
    opened, pressed = [], []
    system = SystemTools(open_address=opened.append, press_key=lambda k, n: pressed.append((k, n)), run=lambda c: None)
    system.open_url("youtube.com")
    assert opened == ["https://youtube.com"]
    assert "30%" in system.media(MediaCommand.VOLUME_SET, 30).message
    assert pressed == [(0xAE, 50), (0xAF, 15)]


@pytest.mark.parametrize("approved", [True, False])
def test_shutdown_waits_for_the_user(approved):
    ran = []
    client, last = _run(
        {"action": "power_control", "command": "shutdown"}, approved=approved, system=SystemTools(run=ran.append)
    )
    client.request_approval.assert_called_once()
    assert bool(ran) is approved
    assert last["status"] == (TaskStatus.COMPLETED if approved else TaskStatus.FAILED)


def test_cancelling_a_shutdown_needs_no_approval():
    ran = []
    client, _ = _run({"action": "power_control", "command": PowerCommand.CANCEL_SHUTDOWN.value}, system=SystemTools(run=ran.append))
    client.request_approval.assert_not_called()
    assert ran == [["shutdown.exe", "/a"]]


@pytest.mark.parametrize("name", ["setup.exe", "run.PS1", "tool.bat. "])
def test_opening_a_program_file_waits_for_the_user(name):
    files = MagicMock()
    client, last = _run({"action": "open_file", "path": rf"C:\Users\x\Downloads\{name}"}, approved=False, tools=files)
    client.request_approval.assert_called_once()
    files.open_file.assert_not_called()
    assert last["status"] == TaskStatus.FAILED


def test_a_site_that_is_open_already_gets_no_second_tab():
    opened = []
    system = SystemTools(open_address=opened.append, find_open_tab=lambda url: "(2) WhatsApp" if "whatsapp" in url else None)
    assert "open already" in system.open_url("web.whatsapp.com").message and opened == []
    system.open_url("https://example.com")
    assert opened == ["https://example.com"]


def test_which_tab_belongs_to_a_site(monkeypatch):
    from windows_agent.tools import system_tools as module

    tabs = ["How to use WhatsApp - Google Search", "(3) WhatsApp - Memory usage - 310 MB", "Inbox (4) - me@example.com - Gmail"]
    monkeypatch.setattr(module.ui_elements, "show_tab", lambda matches: next((t for t in tabs if matches(t)), None))
    assert module._open_tab_of("https://web.whatsapp.com/") == tabs[1]
    assert module._open_tab_of("https://mail.google.com") == tabs[2]
    assert module._open_tab_of("https://facebook.com") is None
    assert module._open_tab_of("https://web.whatsapp.com/send?phone=1") is None  # a certain page is wanted, not the start page
    assert module._open_tab_of("https://www.youtube.com") is None


def test_installed_apps_failure_sets_retry_backoff(monkeypatch):
    import subprocess
    from windows_agent.tools import installed_apps as module

    now = [100.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])

    calls = 0

    def flaky_reader():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise subprocess.TimeoutExpired(cmd=["powershell.exe"], timeout=20.0)
        return APPS

    catalog = InstalledAppCatalog(flaky_reader)
    with pytest.raises(ValueError, match="No installed application"):
        catalog.find("WhatsApp")
    assert calls == 1

    # Repeated calls inside backoff window must not invoke the reader again (even with refresh=True)
    now[0] += 10.0
    assert catalog._load(refresh=True) == []
    assert calls == 1

    # After backoff expires, reader is retried and succeeds
    now[0] += module._RETRY_SECONDS
    assert catalog.find("WhatsApp").name == "WhatsApp"
    assert calls == 2


def test_installed_apps_preserves_cache_on_refresh_failure(monkeypatch):
    from windows_agent.tools import installed_apps as module

    now = [200.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])

    calls = 0

    def reader():
        nonlocal calls
        calls += 1
        if calls == 1:
            return APPS
        raise OSError("powershell unavailable")

    catalog = InstalledAppCatalog(reader)
    assert catalog.find("WhatsApp").name == "WhatsApp"
    assert calls == 1

    # Trigger refresh via unknown app lookup; reader fails, existing cache stays intact
    with pytest.raises(ValueError, match="No installed application"):
        catalog.find("NonExistentApp")
    assert calls == 2

    # Still within backoff: does not retry reader, cached entry still returned
    now[0] += 5.0
    assert catalog.find("WhatsApp").name == "WhatsApp"
    assert calls == 2
