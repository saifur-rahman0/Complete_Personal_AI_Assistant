"""Phase 1 Gate tests: ScreenStream, UIA grounding, 4 Freefall modes, Safety Gate, Double-Esc Panic."""

import base64
from unittest.mock import MagicMock
import pytest

from contracts.desktop.models import (
    ComputerUseAction,
    ComputerUseActionType,
    ComputerUseMode,
)
from contracts.tasks.models import TaskResponse, TaskStatus
from core_security.confirm_tokens import ConfirmTokenManager
from windows_agent.actions.computer_use import ComputerUseDriver, inspect_ui_tree
from windows_agent.actions.gui_grounding import WindowBox
from windows_agent.actions.panic_guard import HardcodedSafetyGate, PanicKillSwitch
from windows_agent.actions.screen_stream import ScreenStreamService
from windows_agent.executor import TaskExecutor


def _solid_rgb(w: int, h: int, color: tuple[int, int, int]) -> bytes:
    return bytes(color) * (w * h)


def test_screen_stream_requires_consent_before_first_frame():
    svc = ScreenStreamService(
        frame_provider=lambda r: (_solid_rgb(100, 60, (255, 0, 0)), 100, 60, "mock"),
        window_provider=lambda: [],
    )
    with pytest.raises(PermissionError, match="consent"):
        svc.capture_frame()

    svc.set_consent(True)
    pkt = svc.capture_frame()
    assert pkt.changed is True
    assert pkt.image_base64 is not None
    assert len(base64.b64decode(pkt.image_base64)) > 54  # valid BMP/image bytes


def test_screen_stream_diff_hashing_and_excluded_app_masking():
    state = {"color": (200, 100, 50)}
    wins = [
        WindowBox(hwnd=1, title="1Password - Vault", left=10, top=10, right=40, bottom=30),
        WindowBox(hwnd=2, title="VS Code", left=50, top=10, right=90, bottom=50),
    ]
    svc = ScreenStreamService(
        max_width=640,
        frame_provider=lambda r: (_solid_rgb(100, 60, state["color"]), 100, 60, "mock"),
        window_provider=lambda: wins,
    )
    svc.set_consent(True)

    f1 = svc.capture_frame()
    assert f1.changed is True
    assert len(f1.masked_rects) == 1
    assert f1.masked_rects[0]["title"] == "1Password - Vault"
    # Verify excluded rect pixels were actually blacked out (JPEG via Pillow OR stdlib PNG fallback)
    raw_img = base64.b64decode(f1.image_base64)
    if f1.format == "jpeg":
        import io
        from PIL import Image

        im = Image.open(io.BytesIO(raw_img)).convert("RGB")
        r_m, g_m, b_m = im.getpixel((20, 15))
        assert max(r_m, g_m, b_m) < 15  # masked black (allowing tiny JPEG compression noise)
        r_ok, g_ok, b_ok = im.getpixel((70, 20))
        assert abs(r_ok - 200) < 25 and abs(g_ok - 100) < 25 and abs(b_ok - 50) < 25
    else:
        import struct
        import zlib

        assert raw_img.startswith(b"\x89PNG\r\n\x1a\n")
        pos = 8
        idat = b""
        while pos < len(raw_img):
            length = struct.unpack(">I", raw_img[pos : pos + 4])[0]
            tag = raw_img[pos + 4 : pos + 8]
            data = raw_img[pos + 8 : pos + 8 + length]
            if tag == b"IDAT":
                idat += data
            pos += 12 + length
        raw_scan = zlib.decompress(idat)
        stride = 1 + 100 * 3
        off_mask = 15 * stride + 1 + 20 * 3
        assert raw_scan[off_mask : off_mask + 3] == b"\x00\x00\x00"
        off_ok = 20 * stride + 1 + 70 * 3
        assert raw_scan[off_ok : off_ok + 3] == bytes([200, 100, 50])

    # Identical frame skipped via diff hash
    f2 = svc.capture_frame()
    assert f2.changed is False
    assert f2.image_base64 is None

    # Changed frame captured again
    state["color"] = (10, 20, 30)
    f3 = svc.capture_frame()
    assert f3.changed is True
    assert f3.image_base64 is not None


def test_screen_stream_single_app_private_scope():
    wins = [WindowBox(hwnd=42, title="Notepad - Notes", left=100, top=50, right=220, bottom=130)]
    seen_rects = []

    def _prov(rect):
        seen_rects.append(rect)
        return _solid_rgb(rect["width"], rect["height"], (1, 2, 3)), rect["width"], rect["height"], "mock"

    svc = ScreenStreamService(frame_provider=_prov, window_provider=lambda: wins)
    svc.set_consent(True)
    svc.set_private_scope(target_hwnd=42)
    pkt = svc.capture_frame()
    assert seen_rects[0] == {"left": 100, "top": 50, "width": 120, "height": 80}
    assert pkt.offset_x == 100 and pkt.offset_y == 50
    assert pkt.scoped_hwnd == 42


def test_computer_use_all_four_modes_and_drive_user_pause():
    bg_calls = []
    drive_calls = []
    cursor = {"pos": (100, 100)}
    wins = [WindowBox(hwnd=99, title="Target App", left=0, top=0, right=800, bottom=600)]
    panic = PanicKillSwitch(release_fn=lambda: ["ctrl", "alt", "shift", "lwin", "rwin"])
    driver = ComputerUseDriver(
        panic=panic,
        bg_executor=lambda act, hwnd: (bg_calls.append((act.action.value, hwnd)) or True, "bg ok"),
        drive_executor=lambda act: (drive_calls.append(act.action.value) or True, "drive ok"),
        cursor_pos_fn=lambda: cursor["pos"],
        last_input_fn=lambda: 1000,
        window_provider=lambda: wins,
    )

    # 1. dry_run: preview only, zero OS injection
    r_dry = driver.execute(ComputerUseAction(action=ComputerUseActionType.CLICK, mode=ComputerUseMode.DRY_RUN, x=120, y=80))
    assert r_dry.ok and r_dry.status == "preview"
    assert bg_calls == [] and drive_calls == []

    # 2. guide: visual annotation only, zero OS injection
    r_guide = driver.execute(ComputerUseAction(action=ComputerUseActionType.CLICK, mode=ComputerUseMode.GUIDE, x=120, y=80, target_label="Settings"))
    assert r_guide.ok and r_guide.status == "guided"
    assert r_guide.annotation is not None and r_guide.annotation.label == "Settings"
    assert bg_calls == [] and drive_calls == []

    # 3. background: routes to HWND without moving cursor
    r_bg = driver.execute(ComputerUseAction(action=ComputerUseActionType.CLICK, mode=ComputerUseMode.BACKGROUND, x=50, y=50, target_query="Target App"))
    assert r_bg.ok and r_bg.status == "executed"
    assert bg_calls == [("click", 99)]
    assert drive_calls == []

    # 4. drive: runs when baseline intact, auto-pauses when user moves mouse!
    driver.reset_drive_baseline()
    r_drv1 = driver.execute(ComputerUseAction(action=ComputerUseActionType.CLICK, mode=ComputerUseMode.DRIVE, x=200, y=200))
    assert r_drv1.ok and r_drv1.status == "executed"
    assert drive_calls == ["click"]

    cursor["pos"] = (650, 400)  # physical user yanks mouse!
    r_drv2 = driver.execute(ComputerUseAction(action=ComputerUseActionType.CLICK, mode=ComputerUseMode.DRIVE, x=210, y=210))
    assert r_drv2.ok is False and r_drv2.status == "paused_user_input"
    assert drive_calls == ["click"]  # did NOT inject!


def test_hardcoded_safety_gate_requires_confirm_token_for_risky_actions():
    tokens = ConfirmTokenManager(secret="unit-test-secret")
    driver = ComputerUseDriver(
        panic=PanicKillSwitch(release_fn=lambda: []),
        tokens=tokens,
        drive_executor=lambda act: (True, "executed"),
        cursor_pos_fn=lambda: (0, 0),
        last_input_fn=lambda: 1,
    )

    risky_actions = [
        ComputerUseAction(action=ComputerUseActionType.CLICK, mode=ComputerUseMode.DRIVE, x=10, y=10, target_label="Send Email"),
        ComputerUseAction(action=ComputerUseActionType.CLICK, mode=ComputerUseMode.DRIVE, x=10, y=10, target_label="Delete permanently"),
        ComputerUseAction(action=ComputerUseActionType.CLICK, mode=ComputerUseMode.DRIVE, x=10, y=10, target_label="Pay Now"),
        ComputerUseAction(action=ComputerUseActionType.TYPE_TEXT, mode=ComputerUseMode.DRIVE, text="hunter2", is_password_field=True),
        ComputerUseAction(action=ComputerUseActionType.PRESS_KEYS, mode=ComputerUseMode.DRIVE, keys=["alt", "f4"]),
    ]
    for act in risky_actions:
        is_risky, reason = HardcodedSafetyGate.evaluate(act)
        assert is_risky is True and reason is not None
        res = driver.execute(act)
        assert res.ok is False
        assert res.status == "confirmation_required"
        assert res.requires_confirmation is True

    # Valid single-use HMAC confirm token unlocks that exact action once
    details = {"action": "click", "target_label": "Send Email", "target_query": None, "keys": []}
    tok, _, _ = tokens.mint(approval_id="appr-cu-1", action_type="computer_use", details=details)
    approved = ComputerUseAction(
        action=ComputerUseActionType.CLICK,
        mode=ComputerUseMode.DRIVE,
        x=10,
        y=10,
        target_label="Send Email",
        approval_id="appr-cu-1",
        confirm_token=tok,
    )
    res_ok = driver.execute(approved)
    assert res_ok.ok is True and res_ok.status == "executed"
    # Replay blocked!
    res_replay = driver.execute(approved)
    assert res_replay.ok is False and res_replay.status == "confirmation_required"


def test_double_esc_panic_kill_switch_aborts_and_releases_modifiers():
    released = []
    fired = []
    panic = PanicKillSwitch(double_esc_window_s=1.0, release_fn=lambda: released.extend(["ctrl", "alt"]) or ["ctrl", "alt"])
    panic.register_callback(lambda r: fired.append(r))

    # Single Esc or two slow Esc presses (>1.0s) do NOT abort
    assert panic.record_esc_press(now=10.0) is False
    assert panic.record_esc_press(now=11.5) is False
    assert panic.is_aborted is False

    # Two Esc presses within 1.0s DO abort and release modifiers
    assert panic.record_esc_press(now=12.0) is True
    assert panic.is_aborted is True
    assert panic.abort_reason == "double_esc_panic"
    assert released == ["ctrl", "alt"]
    assert fired == ["double_esc_panic"]

    # Driver refuses further actions until reset
    driver = ComputerUseDriver(panic=panic)
    res = driver.execute(ComputerUseAction(action=ComputerUseActionType.CLICK, mode=ComputerUseMode.DRY_RUN, x=1, y=1))
    assert res.ok is False and res.status == "aborted"


def test_inspect_ui_tree_fallback_and_executor_wiring():
    wins = [WindowBox(hwnd=7, title="Calculator", left=10, top=20, right=310, bottom=420)]
    elems = inspect_ui_tree(windows=wins)
    assert len(elems) == 1
    assert elems[0].label == "Calculator"
    assert elems[0].center_x == 160

    mock_client = MagicMock()
    ex = TaskExecutor(client=mock_client)
    from datetime import datetime, timezone
    from contracts.tasks.models import TaskPriority, TaskTargetDevice

    now = datetime.now(timezone.utc)
    task = TaskResponse(
        id="t-cu-1",
        title="Dry run click",
        status=TaskStatus.PENDING,
        priority=TaskPriority.NORMAL,
        target_device=TaskTargetDevice.WINDOWS,
        created_at=now,
        updated_at=now,
        payload={
            "action": "computer_use",
            "computer_use": {"action": "click", "mode": "dry_run", "x": 100, "y": 200},
        },
    )
    ex.execute(task)
    # Last update_task call should mark COMPLETED with computer_use_result
    final_call = mock_client.update_task.call_args_list[-1]
    assert final_call.kwargs["status"] == TaskStatus.COMPLETED
    assert final_call.kwargs["result_data"]["type"] == "computer_use_result"


def test_drive_mode_resumes_once_the_user_stops_touching_the_pc():
    cursor = {"pos": (100, 100)}
    clock = {"now": 10_000, "last": 9_900}
    driver = ComputerUseDriver(
        panic=PanicKillSwitch(release_fn=lambda: []),
        drive_executor=lambda act: (True, "ok"),
        cursor_pos_fn=lambda: cursor["pos"],
        last_input_fn=lambda: clock["last"],
        now_tick_fn=lambda: clock["now"],
    )
    click = ComputerUseAction(action=ComputerUseActionType.CLICK, mode=ComputerUseMode.DRIVE, x=200, y=200)
    driver.reset_drive_baseline()

    cursor["pos"] = (600, 400)
    assert driver.execute(click).status == "paused_user_input"
    assert driver.execute(click).status == "executed"  # one mouse move must not pause drive mode for good

    cursor["pos"] = (900, 100)
    clock["now"] = clock["last"] + 5_000
    assert driver.execute(click).status == "executed"  # the user has been idle for a while


def test_resolve_screen_point():
    from windows_agent.actions.computer_use import resolve_screen_point

    second_monitor = (1920, 0, 1920, 1080)
    assert resolve_screen_point(500, 500, normalized=None, geometry=(0, 0, 1920, 1080)) == (960, 540)
    assert resolve_screen_point(500, 500, normalized=True, geometry=second_monitor) == (2880, 540)
    assert resolve_screen_point(1559, 499, normalized=True, geometry=(0, 0, 1920, 1080)) == (1559, 499)
    with pytest.raises(ValueError):
        resolve_screen_point(5000, 20, normalized=True, geometry=(0, 0, 1920, 1080))
