import logging
import subprocess
import sys
from unittest.mock import patch

import pytest

import windows_agent
from windows_agent import worker as worker_module
from windows_agent.worker import WindowsAgentWorker


def test_lazy_windows_agent_worker_export_avoids_runpy_warning():
    script = (
        "import sys, windows_agent; "
        "assert 'windows_agent.worker' not in sys.modules; "
        "cls = windows_agent.WindowsAgentWorker; "
        "assert 'windows_agent.worker' in sys.modules; "
        "assert cls.__name__ == 'WindowsAgentWorker'"
    )
    proc = subprocess.run(
        [sys.executable, "-W", "error", "-c", script],
        capture_output=True,
        text=True,
        timeout=15.0,
    )
    assert proc.returncode == 0, proc.stderr

    with pytest.raises(AttributeError):
        _ = windows_agent.NonExistentExport


def test_reminder_loop_startup_grace_logs_debug_then_warns_once(caplog, monkeypatch):
    worker = WindowsAgentWorker(max_workers=1)
    worker.running = True

    now = [100.0]
    tick_calls = 0

    def fake_monotonic():
        return now[0]

    def fake_tick():
        nonlocal tick_calls
        tick_calls += 1
        if tick_calls <= 4:
            raise ConnectionRefusedError("automation-service booting")
        if tick_calls == 5:
            return 0  # service recovered
        worker.running = False
        raise ConnectionRefusedError("automation-service stopped")

    def fake_sleep(_seconds):
        nonlocal tick_calls
        # Advance clock past grace after the first 2 failures
        if tick_calls == 1:
            now[0] += 5.0
        elif tick_calls == 2:
            now[0] += 15.0
        elif tick_calls >= 6:
            worker.running = False

    monkeypatch.setattr(worker_module.time, "monotonic", fake_monotonic)
    monkeypatch.setattr(worker_module.time, "sleep", fake_sleep)
    monkeypatch.setattr(worker_module.settings, "REMINDER_CHECK_SECONDS", 1.0)

    with caplog.at_level(logging.DEBUG, logger="windows_agent"), patch.object(
        worker_module.reminder_alerts, "tick", side_effect=fake_tick
    ):
        worker._reminder_loop()

    debug_msgs = [r.message for r in caplog.records if r.levelno == logging.DEBUG]
    warn_msgs = [r.message for r in caplog.records if r.levelno == logging.WARNING]

    # Ticks 1 and 2 are in grace (DEBUG); tick 3 warns once; tick 4 suppressed; tick 5 recovers; tick 6 in grace?
    # Note: tick 6 has elapsed > 15s and failures == 1 (reset after tick 5 recovery), so tick 6 is DEBUG via failures <= 2.
    assert len(debug_msgs) == 3
    assert len(warn_msgs) == 1
    assert "Cannot check for due reminders" in warn_msgs[0]


def test_reminder_loop_respects_15s_time_grace(caplog, monkeypatch):
    worker = WindowsAgentWorker(max_workers=1)
    worker.running = True

    now = [100.0]
    ticks = 0

    def fake_tick():
        nonlocal ticks
        ticks += 1
        raise ConnectionRefusedError("connection refused")

    def fake_sleep(_seconds):
        if ticks == 1:
            now[0] += 2.0  # t=2s, failure 2 -> grace
        elif ticks == 2:
            now[0] += 2.0  # t=4s, failure 3 -> still in 15s grace!
        elif ticks == 3:
            now[0] += 12.0  # t=16s, failure 4 -> grace expired -> WARN
        else:
            worker.running = False

    monkeypatch.setattr(worker_module.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(worker_module.time, "sleep", fake_sleep)

    with caplog.at_level(logging.DEBUG, logger="windows_agent"), patch.object(
        worker_module.reminder_alerts, "tick", side_effect=fake_tick
    ):
        worker._reminder_loop()

    warn_msgs = [r.message for r in caplog.records if r.levelno == logging.WARNING]
    debug_msgs = [r.message for r in caplog.records if r.levelno == logging.DEBUG]
    assert len(debug_msgs) == 3
    assert len(warn_msgs) == 1
