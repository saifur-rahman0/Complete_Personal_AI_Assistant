"""Instant screen commands: fast, in English and Bangla, repeatable when harmless, and a stop that is only a stop."""

import time

import pytest

from contracts.desktop.models import ComputerUseActionType, ComputerUseMode
from decision_router.classifiers.instant_grammar import InstantCommandGrammar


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


@pytest.mark.parametrize("words", ["stop everything", "Stop, stop!", "থামো, থামো", "সব বন্ধ করো", "জার্ভিস থামো", "shob bondho koro"])
def test_a_stop_can_be_said_in_many_ways(words):
    assert InstantCommandGrammar().parse(words).kind == "panic_stop"


@pytest.mark.parametrize("words", ["stop the music", "don't stop", "cancel my reminder", "ট্যাব বন্ধ করো", "all", "please"])
def test_other_sentences_are_not_a_stop(words):
    command = InstantCommandGrammar().parse(words)
    assert command is None or command.kind != "panic_stop"
