import sys

from contracts.desktop.models import SystemTelemetry
from windows_agent.tools.telemetry_tools import TelemetryTools

telemetry_module = sys.modules[TelemetryTools.__module__]  # the package exports an object under the name of the module


def test_collect_telemetry_returns_valid_structure():
    tools = TelemetryTools()
    telemetry = tools.collect_telemetry()

    assert isinstance(telemetry, SystemTelemetry)
    assert 0.0 <= telemetry.cpu_percent <= 100.0
    assert 0.0 <= telemetry.memory_used_percent <= 100.0
    assert telemetry.memory_total_gb >= 0.0
    assert isinstance(telemetry.open_windows, list)


def test_memory_info():
    tools = TelemetryTools()
    used_pct, total_gb = tools.get_memory_info()

    assert 0.0 <= used_pct <= 100.0
    assert total_gb > 0.0


def test_battery_info_types():
    tools = TelemetryTools()
    pct, is_charging = tools.get_battery_info()

    if pct is not None:
        assert 0 <= pct <= 100
    if is_charging is not None:
        assert isinstance(is_charging, bool)


def test_cpu_load_is_measured_over_the_time_since_the_last_call(monkeypatch):
    tools = TelemetryTools()
    tools.is_windows = True
    readings = iter([(1000, 1000), (1700, 2000), (1700, 3000)])  # (idle, all) since the start
    clock = iter([100.0, 100.4, 100.5, 105.0, 105.0])
    monkeypatch.setattr(tools, "_read_cpu_times", lambda: next(readings))
    monkeypatch.setattr(telemetry_module.time, "sleep", lambda _s: None)
    monkeypatch.setattr(telemetry_module.time, "monotonic", lambda: next(clock))
    assert tools.get_cpu_utilization() == 30.0  # the first call watches for a moment
    assert tools.get_cpu_utilization() == 30.0  # right after that nothing new is known
    assert tools.get_cpu_utilization() == 100.0
