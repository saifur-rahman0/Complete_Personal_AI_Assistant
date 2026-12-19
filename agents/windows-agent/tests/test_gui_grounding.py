from pathlib import Path
from windows_agent.actions.gui_grounding import (
    WindowBox,
    focus_or_click_grounded,
    ground_target,
)


def test_ground_target_matches_best_window():
    windows = [
        WindowBox(hwnd=1, title="Google Chrome - Docs", left=0, top=0, right=1280, bottom=720),
        WindowBox(hwnd=2, title="Visual Studio Code - main.py", left=100, top=50, right=1100, bottom=750, is_foreground=True),
        WindowBox(hwnd=3, title="Notepad", left=200, top=200, right=600, bottom=500),
    ]
    res = ground_target("visual studio code", windows=windows)
    assert res.found is True
    assert res.target is not None
    assert res.target.hwnd == 2
    assert res.target.center == (600, 400)


def test_focus_or_click_grounded_defaults_to_dry_run_and_requires_confirmation():
    windows = [
        WindowBox(hwnd=7, title="Notepad", left=100, top=100, right=500, bottom=400),
    ]
    preview = focus_or_click_grounded("notepad", windows=windows)
    assert preview["executed"] is False
    assert preview["dry_run"] is True
    assert preview["status"] == "grounded_preview"
    assert preview["planned_click"] == {"x": 300, "y": 250}

    blocked = focus_or_click_grounded("notepad", dry_run=False, confirm_granted=False, windows=windows)
    assert blocked["executed"] is False
    assert blocked["status"] == "confirmation_required"
