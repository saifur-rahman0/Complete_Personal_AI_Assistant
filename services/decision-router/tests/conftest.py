import pytest

from decision_router.agents.orchestrator import agent_orchestrator


@pytest.fixture(autouse=True)
def no_events_to_a_running_app(monkeypatch):
    """Tests must not show up in the app of whoever runs them, nor wait for a gateway that is not there."""
    monkeypatch.setattr(agent_orchestrator, "push_gateway_event", lambda *_args, **_kwargs: None)


@pytest.fixture(autouse=True)
def screen_is_not_read(monkeypatch):
    """What a click changes is looked up on the real screen, which belongs to whoever runs the tests."""
    from decision_router.voice import live_relay

    monkeypatch.setattr(live_relay, "_view_signature", lambda: 0)
