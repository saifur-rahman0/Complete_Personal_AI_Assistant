"""A specialist agent plans with the real model router. A wrong call here once went unnoticed, because errors were hidden."""

from typing import List

from decision_router.agents.desktop_agent import DesktopAgent
from decision_router.classifiers.llm_extractor import llm_extractor
from decision_router.engines.base import EngineResponse
from mcp_core import ToolCallResult, ToolDefinition


class _Engine:
    """One engine at the end of the real router."""

    name = kind = active_model = "fake"

    def __init__(self, *answers: str) -> None:
        self.answers, self.asked = list(answers), []
        self.budget = type("Budget", (), {"max_tools_per_turn": 5, "max_output_tokens": 2048, "local_only": False})()

    def generate_step(self, *, system_prompt, contents, tools, temperature, max_output_tokens, timeout):
        self.asked.append(contents)
        return EngineResponse(text=self.answers.pop(0), engine_name=self.name)


class _Hub:
    def __init__(self) -> None:
        self.calls: List[str] = []

    def call_tool(self, _namespace, tool, _arguments, **_kwargs):
        self.calls.append(tool)
        return ToolCallResult(ok=True, namespace="desktop", tool=tool, text="CPU 12%, battery 80%")


def test_the_agent_plans_with_the_model(monkeypatch):
    engine = _Engine(
        '{"action": "call_tool", "namespace": "desktop", "tool": "system_telemetry", "arguments": {}}',
        '{"action": "final", "answer": "The battery is at 80%."}',
    )
    monkeypatch.setattr(llm_extractor._router, "select_ladder", lambda **_kwargs: [engine])
    agent = DesktopAgent(mcp_client=(hub := _Hub()))
    monkeypatch.setattr(
        agent, "discover_tools",
        lambda **_kwargs: [ToolDefinition(name="system_telemetry", namespace="desktop", description="CPU and battery", read_only=True)],
    )
    out = agent.run("How full is the battery, and is the processor busy?")
    assert out["ok"] is True and out["message"] == "The battery is at 80%." and hub.calls == ["system_telemetry"]
    assert "battery" in engine.asked[0][0]["parts"][0]["text"]


def test_the_same_change_is_made_only_once():
    remind = '{"action": "call_tool", "namespace": "desktop", "tool": "create_reminder", "arguments": {"title": "Bank"}}'
    agent = DesktopAgent(mcp_client=(hub := _Hub()), llm_fn=lambda _s, _u: remind)
    agent.discover_tools = lambda **_kwargs: [ToolDefinition(name="create_reminder", namespace="desktop", description="Add one")]
    out = agent.run("Remind me to call the bank")
    assert hub.calls == ["create_reminder"] and out["ok"] is True


def test_a_failing_model_call_is_written_to_the_log(monkeypatch, caplog):
    def broken(**_kwargs):
        raise AttributeError("no such method")

    monkeypatch.setattr(llm_extractor._router, "run_with_fallback", broken)
    assert DesktopAgent()._call_llm("s", "u") is None
    assert "no such method" in caplog.text
