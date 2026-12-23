import pytest

from decision_router.agents.orchestrator import agent_orchestrator


@pytest.fixture(autouse=True)
def no_events_to_a_running_app(monkeypatch):
    """Tests must not show up in the app of whoever runs them, nor wait for a gateway that is not there."""
    monkeypatch.setattr(agent_orchestrator, "push_gateway_event", lambda *_args, **_kwargs: None)
