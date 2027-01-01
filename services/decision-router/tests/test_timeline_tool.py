"""Tests for decision-router timeline_tool wiring into MCP Hub."""

from types import SimpleNamespace

from decision_router.timeline_tool import (
    build_timeline_call,
    is_reading_timeline,
    is_timeline_request,
    run_timeline,
    timeline_title,
)


def test_is_timeline_request_english_and_bangla():
    assert is_timeline_request("move Pathao job application to Tech Interview phase") is True
    assert is_timeline_request("check my google calendar free slot tomorrow") is True
    assert is_timeline_request("আগামী সপ্তাহের ইন্টারভিউ আর ডেডলাইন দেখাও") is True
    assert is_timeline_request("what is the weather in Tokyo") is False


def test_build_and_run_timeline_call():
    tool, args = build_timeline_call({
        "operation": "advance_phase",
        "item_id": "ti_1",
        "phase_type": "tech_interview",
        "prep_reminder_hours": 24,
    })
    assert tool == "advance_phase"
    assert args == {
        "item_id": "ti_1",
        "to_phase_type": "tech_interview",
        "create_prep_reminder_hours_before": 24,
    }
    assert is_reading_timeline({"operation": "deadlines"}) is True
    assert is_reading_timeline({"operation": "advance_phase"}) is False
    assert timeline_title({"operation": "advance_phase", "title": "ML Engineer"}) == "Calendar: advance phase ML Engineer"

    captured = {}

    def fake_call(ns, tool_name, tool_args, allowed_namespaces=None):
        captured["ns"] = ns
        captured["tool"] = tool_name
        captured["allowed"] = allowed_namespaces
        return SimpleNamespace(ok=True, text="Moved 'ML Engineer' to 'Tech Interview'.", error=None)

    res = run_timeline({"operation": "advance_phase", "item_id": "ti_1", "phase_type": "tech_interview"}, call_tool=fake_call)
    assert res["ok"] is True
    assert captured["ns"] == "timeline"
    assert captured["tool"] == "advance_phase"
    assert captured["allowed"] == {"timeline"}

    fb_tool, fb_args = build_timeline_call({"operation": "free_busy", "start": "2027-01-05T08:00Z", "end": "2027-01-05T18:00Z"})
    assert fb_tool == "check_free_busy"
    assert fb_args == {"start": "2027-01-05T08:00Z", "end": "2027-01-05T18:00Z"}
