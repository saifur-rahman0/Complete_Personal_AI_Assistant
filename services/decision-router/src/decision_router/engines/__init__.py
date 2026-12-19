from decision_router.config import settings
from decision_router.engines.base import (
    EngineNotFoundError,
    EngineRateLimitError,
    EngineResponse,
    EngineTransientError,
    InferenceEngine,
    trim_tools_for_budget,
)
from decision_router.engines.gemini_engine import GeminiEngine
from decision_router.engines.ollama_engine import OllamaEngine
from decision_router.engines.openai_engine import OpenAICompatibleEngine
from decision_router.engines.registry import EngineRegistry
from decision_router.engines.router import HybridModelRouter
from decision_router.engines.telemetry import EngineTelemetryStore

engine_telemetry = EngineTelemetryStore()
engine_registry = EngineRegistry()

engine_registry.register(GeminiEngine())
engine_registry.register(
    OpenAICompatibleEngine(
        name="groq",
        kind="groq",
        base_url_fn=lambda: "https://api.groq.com/openai/v1",
        api_key_fn=lambda: settings.GROQ_API_KEY,
        model_fn=lambda: settings.GROQ_MODEL,
    )
)
engine_registry.register(
    OpenAICompatibleEngine(
        name="openai",
        kind="openai",
        base_url_fn=lambda: settings.OPENAI_BASE_URL,
        api_key_fn=lambda: settings.OPENAI_API_KEY,
        model_fn=lambda: settings.OPENAI_MODEL,
    )
)
engine_registry.register(OllamaEngine())

hybrid_model_router = HybridModelRouter(engine_registry, engine_telemetry)

__all__ = [
    "EngineNotFoundError",
    "EngineRateLimitError",
    "EngineResponse",
    "EngineTransientError",
    "InferenceEngine",
    "EngineRegistry",
    "EngineTelemetryStore",
    "HybridModelRouter",
    "GeminiEngine",
    "OpenAICompatibleEngine",
    "OllamaEngine",
    "trim_tools_for_budget",
    "engine_telemetry",
    "engine_registry",
    "hybrid_model_router",
]
