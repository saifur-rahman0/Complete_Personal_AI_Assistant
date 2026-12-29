"""Tests for decision-router entertainment_tool wiring into MCP Hub."""

from types import SimpleNamespace

from decision_router.entertainment_tool import (
    build_entertainment_call,
    entertainment_title,
    is_entertainment_request,
    is_reading_entertainment,
    run_entertainment,
)


def test_is_entertainment_request_english_and_bangla():
    assert is_entertainment_request("add Inception movie to my watchlist") is True
    assert is_entertainment_request("what should I watch tonight?") is True
    assert is_entertainment_request("আমার মুভি লিস্ট দেখাও") is True
    assert is_entertainment_request("check my CPU temperature") is False


def test_build_and_run_entertainment_call():
    tool, args = build_entertainment_call({"operation": "update", "media_id": "med_1", "title": "Dune", "release_year": 2021})
    assert tool == "update_media"
    assert args == {"media_id": "med_1", "title": "Dune", "release_year": 2021}
    assert is_reading_entertainment({"operation": "search"}) is True
    assert is_reading_entertainment({"operation": "update"}) is False
    assert entertainment_title({"operation": "update", "title": "Dune"}) == "Entertainment: update Dune"

    captured = {}

    def fake_call(ns, tool_name, tool_args, allowed_namespaces=None):
        captured["ns"] = ns
        captured["tool"] = tool_name
        captured["args"] = tool_args
        captured["allowed"] = allowed_namespaces
        return SimpleNamespace(ok=True, text="Updated 'Dune'.", error=None)

    res = run_entertainment({"operation": "update", "media_id": "med_1", "title": "Dune"}, call_tool=fake_call)
    assert res["ok"] is True
    assert captured["ns"] == "entertainment"
    assert captured["allowed"] == {"entertainment"}

    s_tool, s_args = build_entertainment_call({"operation": "update_season", "season_id": "sea_1", "release_date": "2024", "status": "completed"})
    assert s_tool == "update_season"
    assert s_args == {"season_id": "sea_1", "release_date": "2024", "status": "completed"}

    b_tool, b_args = build_entertainment_call({"operation": "bulk_sync_tmdb", "limit": 25})
    assert b_tool == "bulk_sync_tmdb"
    assert b_args == {"limit": 25}

    o_tool, o_args = build_entertainment_call({"operation": "auto_organize_collections"})
    assert o_tool == "auto_organize_collections"
    assert o_args == {}
    assert is_reading_entertainment({"operation": "auto_organize_collections"}) is False
    assert entertainment_title({"operation": "auto_organize_collections"}) == "Entertainment: auto organize collections"

