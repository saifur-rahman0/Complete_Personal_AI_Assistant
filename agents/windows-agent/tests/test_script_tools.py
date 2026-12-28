from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest
from contracts.desktop.models import AllowlistedCommandType, DesktopActionType
from windows_agent.tools.script_tools import ScriptTools, describe_batteries


def test_execute_allowlisted_command_ipconfig():
    tools = ScriptTools()
    mock_res = MagicMock()
    mock_res.returncode = 0
    mock_res.stdout = "Windows IP Configuration\nIPv4 Address: 192.168.1.50"
    mock_res.stderr = ""

    with patch("subprocess.run", return_value=mock_res):
        result = tools.execute_command(AllowlistedCommandType.GET_IP_CONFIG)
        assert result.action == DesktopActionType.RUN_ALLOWLISTED_COMMAND
        assert result.status == "success"
        assert "Windows IP Configuration" in result.data["output"]


def test_execute_allowlisted_command_timeout():
    import subprocess
    tools = ScriptTools()

    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd=["ipconfig"], timeout=15.0)):
        result = tools.execute_command(AllowlistedCommandType.GET_IP_CONFIG)
        assert result.status == "failed"
        assert "timed out" in result.message.lower()


BATTERY_XML = """<?xml version="1.0" encoding="utf-8"?>
<BatteryReport xmlns="http://schemas.microsoft.com/battery/2012"><Batteries>
<Battery><DesignCapacity>50000</DesignCapacity><FullChargeCapacity>26000</FullChargeCapacity><CycleCount>1345</CycleCount></Battery>
<Battery><DesignCapacity>0</DesignCapacity><FullChargeCapacity>0</FullChargeCapacity></Battery>
</Batteries></BatteryReport>"""


def test_battery_health_is_worked_out_from_the_report():
    first, second = describe_batteries(BATTERY_XML).splitlines()
    assert "health 52%" in first and "1345 charge cycles" in first
    assert "unknown" in second
    assert describe_batteries("<BatteryReport><Batteries/></BatteryReport>") == "This PC has no battery."


def test_battery_report_is_read_and_a_failure_is_told(tmp_path):
    def write_report(command, **_):
        out = Path(command[-1])
        if "/xml" in command:
            out.write_text(BATTERY_XML, encoding="utf-8")
        else:
            out.write_text("<html><body>Battery Report</body></html>", encoding="utf-8")
        return MagicMock(returncode=0)

    tools = ScriptTools()
    tools.is_windows = True
    expected_html = (tmp_path / "battery-report.html").resolve()
    with patch("windows_agent.tools.script_tools.Path.home", return_value=tmp_path), patch(
        "windows_agent.tools.script_tools._run", side_effect=write_report
    ) as run:
        result = tools.execute_command(AllowlistedCommandType.BATTERY_REPORT)
    assert run.call_count == 2
    assert run.call_args_list[0].args[0][:3] == ["powercfg", "/batteryreport", "/xml"]
    assert run.call_args_list[1].args[0] == ["powercfg", "/batteryreport", "/output", str(expected_html)]
    assert result.status == "success"
    assert "health 52%" in result.data["output"]
    assert str(expected_html) in result.data["output"]
    assert "Report updated:" in result.data["output"]
    assert expected_html.is_file()

    with patch("windows_agent.tools.script_tools._run", return_value=MagicMock(returncode=1, stderr="no battery driver")):
        result = tools.execute_command(AllowlistedCommandType.BATTERY_REPORT)
    assert result.status == "failed" and "no battery driver" in result.message


def test_battery_report_html_failure_still_returns_xml_summary(tmp_path):
    def xml_only(command, **_):
        if "/xml" in command:
            Path(command[-1]).write_text(BATTERY_XML, encoding="utf-8")
            return MagicMock(returncode=0)
        return MagicMock(returncode=1, stderr="access denied")

    tools = ScriptTools()
    tools.is_windows = True
    with patch("windows_agent.tools.script_tools.Path.home", return_value=tmp_path), patch(
        "windows_agent.tools.script_tools._run", side_effect=xml_only
    ):
        result = tools.execute_command(AllowlistedCommandType.BATTERY_REPORT)
    assert result.status == "success"
    assert "health 52%" in result.data["output"]
    assert "Saved HTML report:" not in result.data["output"]


def test_battery_report_non_windows_simulation_fallback():
    tools = ScriptTools()
    tools.is_windows = False
    with patch("windows_agent.tools.script_tools._run") as run:
        result = tools.execute_command(AllowlistedCommandType.BATTERY_REPORT)
    run.assert_not_called()
    assert result.status == "success"
    assert "simulated" in result.message.lower()
