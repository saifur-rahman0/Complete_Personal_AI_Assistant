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


def test_battery_report_is_read_and_a_failure_is_told():
    def write_report(command, **_):
        Path(command[-1]).write_text(BATTERY_XML, encoding="utf-8")
        return MagicMock(returncode=0)

    tools = ScriptTools()
    tools.is_windows = True
    with patch("subprocess.run", side_effect=write_report) as run:
        result = tools.execute_command(AllowlistedCommandType.BATTERY_REPORT)
    assert run.call_args.args[0][:2] == ["powercfg", "/batteryreport"]
    assert result.status == "success" and "health 52%" in result.data["output"]
    with patch("subprocess.run", return_value=MagicMock(returncode=1, stderr="no battery driver")):
        result = tools.execute_command(AllowlistedCommandType.BATTERY_REPORT)
    assert result.status == "failed" and "no battery driver" in result.message
