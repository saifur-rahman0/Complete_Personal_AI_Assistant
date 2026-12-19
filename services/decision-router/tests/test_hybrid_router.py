from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock
from fastapi.testclient import TestClient

from contracts.engine import ModelBudget
from decision_router.config import settings
from decision_router.engines import (
    EngineRateLimitError,
    EngineRegistry,
    EngineResponse,
    EngineTelemetryStore,
    EngineTransientError,
    HybridModelRouter,
    InferenceEngine,
    OllamaEngine,
    OpenAICompatibleEngine,
    engine_telemetry,
    trim_tools_for_budget,
)
from decision_router.main import create_app


class _FakeEngine(InferenceEngine):
    def __init__(
        self,
        name: str,
        kind: str,
        budget: ModelBudget,
        *,
        healthy: bool = True,
        behavior: str = "ok",
    ) -> None:
        self.name = name
        self.kind = kind
        self.budget = budget
        self._healthy = healthy
        self._behavior = behavior
        self.calls: List[Dict[str, Any]] = []

    @property
    def active_model(self) -> str:
        return f"{self.name}-model"

    def health(self) -> bool:
        return self._healthy

    def generate_step(
        self,
        *,
        system_prompt: str,
        contents: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
        max_output_tokens: Optional[int] = None,
        timeout: float = 10.0,
    ) -> Optional[EngineResponse]:
        self.calls.append({"tools": tools, "max_output_tokens": max_output_tokens})
        if self._behavior == "429":
            raise EngineRateLimitError("rate limited", retry_after_s=120.0)
        if self._behavior == "transient":
            raise EngineTransientError("timeout")
        return EngineResponse(
            content={"role": "model", "parts": [{"text": f"reply from {self.name}"}]},
            text=f"reply from {self.name}",
            tool_calls=[],
            model=self.active_model,
            prompt_tokens=42,
            completion_tokens=18,
            engine_name=self.name,
        )


def test_trim_tools_for_budget_caps_small_models():
    tools = [
        {
            "functionDeclarations": [
                {"name": f"tool_{i}", "description": "d", "parameters": {"type": "OBJECT"}}
                for i in range(8)
            ]
        }
    ]
    trimmed = trim_tools_for_budget(tools, 3)
    decls = trimmed[0]["functionDeclarations"]
    assert [d["name"] for d in decls] == ["tool_0", "tool_1", "tool_2"]
    assert trim_tools_for_budget(tools, 0) == []


def test_hybrid_router_fallback_cooldown_privacy_and_telemetry(monkeypatch):
    monkeypatch.setattr(settings, "ONLINE_LLM_PROVIDER", "auto")
    reg = EngineRegistry(health_ttl_s=60.0)
    tel = EngineTelemetryStore()

    gem = _FakeEngine(
        "gemini",
        "gemini",
        ModelBudget(max_input_tokens=131072, max_output_tokens=2048, max_tools_per_turn=20, local_only=False, cost_tier=1),
        behavior="429",
    )
    groq = _FakeEngine(
        "groq",
        "groq",
        ModelBudget(max_input_tokens=32768, max_output_tokens=1024, max_tools_per_turn=12, local_only=False, cost_tier=1),
        behavior="ok",
    )
    ollama = _FakeEngine(
        "ollama",
        "ollama",
        ModelBudget(max_input_tokens=8192, max_output_tokens=512, max_tools_per_turn=2, allow_parallel_tools=False, local_only=True, cost_tier=0),
        behavior="ok",
    )
    reg.register(gem)
    reg.register(groq)
    reg.register(ollama)

    router = HybridModelRouter(reg, tel)
    tools = [{"functionDeclarations": [{"name": f"t{i}"} for i in range(6)]}]

    # 1. Normal mode: Gemini 429 -> cools down -> falls back to Groq seamlessly
    r1 = router.run_with_fallback(
        system_prompt="sys",
        contents=[{"role": "user", "parts": [{"text": "hello"}]}],
        tools=tools,
        complexity="normal",
    )
    assert r1 is not None and r1.engine_name == "groq"
    assert len(gem.calls) == 1
    assert len(groq.calls[0]["tools"][0]["functionDeclarations"]) == 6

    # 2. Next normal call skips cooled-down Gemini completely
    r2 = router.run_with_fallback(
        system_prompt="sys",
        contents=[{"role": "user", "parts": [{"text": "again"}]}],
        complexity="normal",
    )
    assert r2 is not None and r2.engine_name == "groq"
    assert len(gem.calls) == 1  # Still 1: skipped due to cooldown

    # 3. privacy_sensitive=True routes strictly to local Ollama and enforces max_tools_per_turn=2
    r3 = router.run_with_fallback(
        system_prompt="sys",
        contents=[{"role": "user", "parts": [{"text": "private note"}]}],
        tools=tools,
        privacy_sensitive=True,
    )
    assert r3 is not None and r3.engine_name == "ollama"
    assert len(ollama.calls[0]["tools"][0]["functionDeclarations"]) == 2

    # 4. complexity="simple" prefers zero-cost local engine first when healthy
    r4 = router.run_with_fallback(
        system_prompt="sys",
        contents=[{"role": "user", "parts": [{"text": "ping"}]}],
        complexity="simple",
    )
    assert r4 is not None and r4.engine_name == "ollama"

    # 5. Telemetry rollup reflects all attempts, tokens, errors, and cooldowns
    summary = router.get_status_summary()
    assert summary.total_calls == 5  # gem(429), groq(ok), groq(ok), ollama(ok), ollama(ok)
    assert summary.success_count == 4
    assert summary.error_count == 1
    assert summary.total_prompt_tokens == 4 * 42
    assert summary.total_completion_tokens == 4 * 18
    gem_snap = next(e for e in summary.engines if e.name == "gemini")
    assert gem_snap.in_cooldown is True
    assert gem_snap.cooldown_remaining_s > 0
    assert "local:stt+ollama+tts" in summary.voice_live_ladder


def test_openai_and_ollama_tool_call_normalization():
    # OpenAI-compatible tool_call normalization
    oai_resp = MagicMock()
    oai_resp.status_code = 200
    oai_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": "Checking index.",
                    "tool_calls": [
                        {"function": {"name": "search_file_index", "arguments": '{"query": "budget"}'}}
                    ],
                }
            }
        ],
        "usage": {"prompt_tokens": 55, "completion_tokens": 12},
    }
    oai_cli = MagicMock()
    oai_cli.post.return_value = oai_resp
    oai_cli.__enter__.return_value = oai_cli
    oai_cli.__exit__.return_value = None

    oai_eng = OpenAICompatibleEngine(
        name="groq",
        kind="groq",
        base_url_fn=lambda: "https://api.groq.com/openai/v1",
        api_key_fn=lambda: "test-key",
        model_fn=lambda: "llama-3.3-70b-versatile",
        client_factory=lambda **kw: oai_cli,
    )
    res_oai = oai_eng.generate_step(
        system_prompt="sys",
        contents=[{"role": "user", "parts": [{"text": "find budget"}]}],
        tools=[{"functionDeclarations": [{"name": "search_file_index", "parameters": {"type": "OBJECT", "properties": {"query": {"type": "STRING"}}}}]}],
    )
    assert res_oai is not None
    assert res_oai.tool_calls == [{"name": "search_file_index", "args": {"query": "budget"}}]
    assert res_oai.prompt_tokens == 55 and res_oai.completion_tokens == 12

    # Ollama tool_call normalization (caps to 1 call when allow_parallel_tools=False)
    oll_resp = MagicMock()
    oll_resp.status_code = 200
    oll_resp.json.return_value = {
        "message": {
            "content": "",
            "tool_calls": [
                {"function": {"name": "t1", "arguments": {"a": 1}}},
                {"function": {"name": "t2", "arguments": {"b": 2}}},
            ],
        },
        "prompt_eval_count": 30,
        "eval_count": 9,
    }
    oll_cli = MagicMock()
    oll_cli.post.return_value = oll_resp
    oll_cli.__enter__.return_value = oll_cli
    oll_cli.__exit__.return_value = None

    oll_eng = OllamaEngine(client_factory=lambda **kw: oll_cli)
    res_oll = oll_eng.generate_step(
        system_prompt="sys",
        contents=[{"role": "user", "parts": [{"text": "run"}]}],
    )
    assert res_oll is not None
    assert len(res_oll.tool_calls) == 1
    assert res_oll.tool_calls[0] == {"name": "t1", "args": {"a": 1}}
    assert res_oll.prompt_tokens == 30 and res_oll.completion_tokens == 9


def test_engines_status_and_telemetry_api_endpoints():
    engine_telemetry.clear()
    engine_telemetry.record(
        engine_name="gemini",
        model="gemini-flash-lite-latest",
        latency_ms=145.5,
        prompt_tokens=100,
        completion_tokens=25,
        success=True,
    )
    client = TestClient(create_app())

    r_status = client.get("/api/v1/router/engines/status")
    assert r_status.status_code == 200
    data = r_status.json()
    assert data["total_calls"] >= 1
    assert data["total_prompt_tokens"] >= 100
    assert any(e["name"] == "gemini" for e in data["engines"])
    assert any(e["name"] == "ollama" and e["local_only"] is True for e in data["engines"])
    assert len(data["voice_live_ladder"]) >= 2

    r_tel = client.get("/api/v1/router/engines/telemetry?limit=10&engine_name=gemini")
    assert r_tel.status_code == 200
    records = r_tel.json()
    assert len(records) == 1
    assert records[0]["latency_ms"] == 145.5
