"""Phase 2 Gate tests: <5ms instant grammar, repeat memory, verbal stop, streaming planner & decision gate."""

import time

from contracts.desktop.models import (
    ComputerUseAction,
    ComputerUseActionType,
    ComputerUseMode,
    ComputerUseResult,
)
from decision_router.agents.screen_planner import (
    StreamingScreenPlanner,
    parse_atomic_command_line,
    parse_vendor_model,
)
from decision_router.classifiers.instant_grammar import InstantCommandGrammar
from windows_agent.actions.panic_guard import PanicKillSwitch


def test_instant_grammar_speed_and_bilingual_commands():
    g = InstantCommandGrammar()
    samples = [
        ("scroll down", ComputerUseActionType.SCROLL),
        ("নিচে নামো", ComputerUseActionType.SCROLL),
        ("scroll up 5", ComputerUseActionType.SCROLL),
        ("উপরে যাও", ComputerUseActionType.SCROLL),
        ("next tab", ComputerUseActionType.PRESS_KEYS),
        ("previous tab", ComputerUseActionType.PRESS_KEYS),
        ("zoom in", ComputerUseActionType.PRESS_KEYS),
        ("zoom out", ComputerUseActionType.PRESS_KEYS),
        ("go back", ComputerUseActionType.PRESS_KEYS),
        ("click 420 180", ComputerUseActionType.CLICK),
        ("double click 100 200", ComputerUseActionType.DOUBLE_CLICK),
        ("right click 50 60", ComputerUseActionType.RIGHT_CLICK),
        ("type hello world", ComputerUseActionType.TYPE_TEXT),
        ("press ctrl+t", ComputerUseActionType.PRESS_KEYS),
    ]
    t0 = time.perf_counter()
    for text, expected_type in samples:
        cmd = g.parse(text, mode=ComputerUseMode.DRY_RUN)
        assert cmd is not None, f"Failed to parse: {text}"
        assert cmd.kind == "action"
        assert cmd.action is not None and cmd.action.action == expected_type
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    avg_ms = elapsed_ms / len(samples)
    assert avg_ms < 5.0, f"Instant grammar too slow: {avg_ms:.2f}ms/cmd"


def test_instant_grammar_repeat_memory_skips_risky_and_verbal_stop():
    g = InstantCommandGrammar()
    # Safe scroll stored for repeat
    s = g.parse("scroll down 4")
    assert s is not None and s.requires_confirmation is False
    rep = g.parse("আরেকটু")
    assert rep is not None and rep.replayed is True
    assert rep.action.dy == -4

    # Close tab is confirm-gated and MUST NOT overwrite safe repeat memory
    close = g.parse("close tab")
    assert close is not None and close.requires_confirmation is True
    assert close.safety_reason in ("quitting_or_closing_app", "closing_tab_ctrl_w")
    rep2 = g.parse("again")
    assert rep2 is not None and rep2.action.action == ComputerUseActionType.SCROLL

    # Emergency verbal stop (EN + Bangla)
    assert g.parse("stop").kind == "panic_stop"
    assert g.parse("থামো").kind == "panic_stop"
    assert g.parse("cancel").kind == "panic_stop"


def test_streaming_planner_executes_line_by_line_before_stream_ends():
    timeline = []

    def _chunk_stream(_goal, _ui, _model):
        timeline.append("yield_chunk_1")
        yield "click 420 180\n"
        timeline.append("yield_chunk_2")
        yield 'type "hello"\n'
        yield "done\n"

    def _exec(act: ComputerUseAction) -> ComputerUseResult:
        timeline.append(f"exec_{act.action.value}")
        return ComputerUseResult(
            ok=True,
            mode=act.mode,
            action=act.action,
            status="preview",
            message="ok",
        )

    planner = StreamingScreenPlanner(
        action_executor=_exec,
        stream_fn=_chunk_stream,
        panic=PanicKillSwitch(release_fn=lambda: []),
    )
    res = planner.run_goal("Say hello", mode=ComputerUseMode.DRY_RUN)
    assert res.ok is True and res.status == "completed"
    assert len(res.executed_steps) == 2
    # Crucial proof: line 1 executed BEFORE chunk 2 was even yielded!
    assert timeline.index("exec_click") < timeline.index("yield_chunk_2")


def test_streaming_planner_intercepts_risky_steps_and_stale_frames():
    events = []
    # 1. Risky step intercepted in drive mode
    planner_risk = StreamingScreenPlanner(
        action_executor=lambda act: ComputerUseResult(ok=True, mode=act.mode, action=act.action, status="executed", message="ok"),
        stream_fn=lambda *_: iter(["press alt+f4\n", "done\n"]),
        on_step=lambda ev: events.append(ev),
        panic=PanicKillSwitch(release_fn=lambda: []),
    )
    res_risk = planner_risk.run_goal("Close app", mode=ComputerUseMode.DRIVE)
    assert res_risk.ok is False and res_risk.status == "confirmation_required"
    assert res_risk.stopped_reason == "closing_window_alt_f4"
    assert any(e["event"] == "safety_confirm_required" for e in events)

    # 2. Stale plan aborted when screen frame hash changed before step 1
    hashes = iter(["hash_initial", "hash_changed"])
    planner_stale = StreamingScreenPlanner(
        action_executor=lambda act: ComputerUseResult(ok=True, mode=act.mode, action=act.action, status="executed", message="ok"),
        stream_fn=lambda *_: iter(["click 10 20\n", "done\n"]),
        frame_hash_fn=lambda: next(hashes),
        panic=PanicKillSwitch(release_fn=lambda: []),
    )
    res_stale = planner_stale.run_goal("Click old button", mode=ComputerUseMode.DRIVE)
    assert res_stale.ok is False and res_stale.status == "stale_plan"

    # 3. Vendor:model selector parsing
    assert parse_vendor_model("openai:gpt-4o-mini") == ("openai", "gpt-4o-mini")
    kind, guide_act = parse_atomic_command_line('guide 120 80 "Click Settings"')
    assert kind == "action" and guide_act.mode == ComputerUseMode.GUIDE
    assert guide_act.target_label == "Click Settings"
