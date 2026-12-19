"""HybridModelRouter with measured fallback ladder, privacy routing, budgets & telemetry."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, List, Optional

from contracts.engine import EngineStatusSnapshot, EngineTelemetrySummary
from decision_router.config import settings
from decision_router.engines.base import (
    EngineNotFoundError,
    EngineRateLimitError,
    EngineResponse,
    EngineTransientError,
    InferenceEngine,
    trim_tools_for_budget,
)
from decision_router.engines.registry import EngineRegistry
from decision_router.engines.telemetry import EngineTelemetryStore

logger = logging.getLogger("decision_router.engines.router")


class HybridModelRouter:
    """
    Routes inference requests across registered cloud & local InferenceEngines:
      - `privacy_sensitive=True`: strictly local engines (`local_only=True`) only.
      - `complexity="simple"`: prefers zero-cost / local engine first if healthy, else cheapest cloud.
      - `complexity="normal"|"complex"`: quality/speed ladder (Gemini -> Groq -> OpenAI -> Ollama).
      - Automatically trims tool declarations to each engine's `ModelBudget.max_tools_per_turn`.
      - Enforces per-engine cooldowns on 429 / 404 / 5xx and records every attempt to telemetry.
    """

    def __init__(
        self,
        registry: EngineRegistry,
        telemetry: EngineTelemetryStore,
    ) -> None:
        self.registry = registry
        self.telemetry = telemetry
        self._lock = threading.RLock()
        self._cooldowns: Dict[str, float] = {}

    def _in_cooldown(self, engine_name: str, now: float) -> bool:
        with self._lock:
            return self._cooldowns.get(engine_name, 0.0) > now

    def _set_cooldown(self, engine_name: str, seconds: float) -> None:
        with self._lock:
            self._cooldowns[engine_name] = time.monotonic() + max(1.0, seconds)

    def _clear_cooldown(self, engine_name: str) -> None:
        with self._lock:
            self._cooldowns.pop(engine_name, None)

    def reset_cooldowns(self) -> None:
        with self._lock:
            self._cooldowns.clear()

    def get_voice_live_ladder(self) -> List[str]:
        """Measured fallback ladder for real-time audio / Voice Live sessions."""
        configured = settings.GEMINI_LIVE_MODEL or "gemini-4-live"
        candidates = [
            configured,
            "gemini-live-1",
            "gemini-4-live",
            "gemini-3.8-live",
            "gemini-3.1-flash-live-preview",
            "gemini-2.5-flash-native-audio-latest",
            "local:stt+ollama+tts",
        ]
        seen = set()
        return [m for m in candidates if not (m in seen or seen.add(m))]

    def select_ladder(
        self,
        *,
        privacy_sensitive: bool = False,
        complexity: str = "normal",
        preferred_engine: Optional[str] = None,
    ) -> List[InferenceEngine]:
        now = time.monotonic()
        engines = self.registry.list_engines()

        # Respect explicit provider restriction if not privacy-forced
        pref = (preferred_engine or settings.ONLINE_LLM_PROVIDER or "auto").strip().lower()
        if privacy_sensitive:
            local_engines = [
                e for e in engines
                if e.budget.local_only and not self._in_cooldown(e.name, now) and self.registry.is_healthy(e.name)
            ]
            return local_engines

        if pref == "none":
            return []

        healthy = [
            e for e in engines
            if not self._in_cooldown(e.name, now)
            and self.registry.is_healthy(e.name, force_probe=not e.budget.local_only)
        ]

        if pref in ("gemini", "groq", "openai", "ollama"):
            exact = [e for e in healthy if e.name == pref or e.kind == pref]
            rest = [e for e in healthy if e not in exact]
            return exact + rest

        if complexity == "simple":
            return sorted(
                healthy,
                key=lambda e: (not e.budget.local_only, e.budget.cost_tier, e.budget.max_input_tokens),
            )

        # Default normal/complex: Gemini -> Groq -> OpenAI -> Ollama
        priority_order = {"gemini": 0, "groq": 1, "openai": 2, "ollama": 3}
        return sorted(
            healthy,
            key=lambda e: (priority_order.get(e.kind, 4), e.budget.cost_tier),
        )

    def run_with_fallback(
        self,
        *,
        system_prompt: str,
        contents: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
        max_output_tokens: Optional[int] = None,
        timeout: float = 10.0,
        privacy_sensitive: bool = False,
        complexity: str = "normal",
        preferred_engine: Optional[str] = None,
    ) -> Optional[EngineResponse]:
        ladder = self.select_ladder(
            privacy_sensitive=privacy_sensitive,
            complexity=complexity,
            preferred_engine=preferred_engine,
        )
        for engine in ladder:
            scoped_tools = trim_tools_for_budget(tools, engine.budget.max_tools_per_turn) if tools else None
            t0 = time.perf_counter()
            try:
                res = engine.generate_step(
                    system_prompt=system_prompt,
                    contents=contents,
                    tools=scoped_tools,
                    temperature=temperature,
                    max_output_tokens=min(
                        max_output_tokens or engine.budget.max_output_tokens,
                        engine.budget.max_output_tokens,
                    ),
                    timeout=timeout,
                )
                latency_ms = (time.perf_counter() - t0) * 1000.0
                if res is not None:
                    self._clear_cooldown(engine.name)
                    self.telemetry.record(
                        engine_name=engine.name,
                        model=res.model or engine.active_model,
                        latency_ms=latency_ms,
                        prompt_tokens=res.prompt_tokens,
                        completion_tokens=res.completion_tokens,
                        success=True,
                        complexity=complexity,
                        privacy_sensitive=privacy_sensitive,
                    )
                    return res
                self.telemetry.record(
                    engine_name=engine.name,
                    model=engine.active_model,
                    latency_ms=latency_ms,
                    success=False,
                    error_code="empty_response",
                    complexity=complexity,
                    privacy_sensitive=privacy_sensitive,
                )
            except EngineRateLimitError as exc:
                latency_ms = (time.perf_counter() - t0) * 1000.0
                self._set_cooldown(engine.name, exc.retry_after_s)
                self.telemetry.record(
                    engine_name=engine.name,
                    model=engine.active_model,
                    latency_ms=latency_ms,
                    success=False,
                    error_code="429",
                    complexity=complexity,
                    privacy_sensitive=privacy_sensitive,
                )
                logger.info("Engine '%s' rate-limited (429); cooling down %.0fs.", engine.name, exc.retry_after_s)
            except EngineNotFoundError as exc:
                latency_ms = (time.perf_counter() - t0) * 1000.0
                self._set_cooldown(engine.name, 3600.0)
                self.telemetry.record(
                    engine_name=engine.name,
                    model=engine.active_model,
                    latency_ms=latency_ms,
                    success=False,
                    error_code="404",
                    complexity=complexity,
                    privacy_sensitive=privacy_sensitive,
                )
                logger.info("Engine '%s' model missing (404): %s", engine.name, exc)
            except EngineTransientError as exc:
                latency_ms = (time.perf_counter() - t0) * 1000.0
                self._set_cooldown(engine.name, 30.0)
                self.telemetry.record(
                    engine_name=engine.name,
                    model=engine.active_model,
                    latency_ms=latency_ms,
                    success=False,
                    error_code=str(exc)[:40],
                    complexity=complexity,
                    privacy_sensitive=privacy_sensitive,
                )
                logger.warning("Engine '%s' transient error: %s", engine.name, exc)
            except Exception as exc:
                latency_ms = (time.perf_counter() - t0) * 1000.0
                self._set_cooldown(engine.name, 30.0)
                self.telemetry.record(
                    engine_name=engine.name,
                    model=engine.active_model,
                    latency_ms=latency_ms,
                    success=False,
                    error_code=str(exc)[:40],
                    complexity=complexity,
                    privacy_sensitive=privacy_sensitive,
                )
                logger.warning("Engine '%s' unexpected error: %s", engine.name, exc)
        return None

    def get_status_summary(self, *, recent_limit: int = 30) -> EngineTelemetrySummary:
        now = time.monotonic()
        agg = self.telemetry.aggregate_by_engine()
        totals = self.telemetry.totals()
        snapshots: List[EngineStatusSnapshot] = []
        for eng in self.registry.list_engines():
            b = agg.get(eng.name) or {}
            t_calls = int(b.get("total_calls", 0.0))
            succ = b.get("success_count", 0.0)
            with self._lock:
                cd_until = self._cooldowns.get(eng.name, 0.0)
            rem = max(0.0, cd_until - now)
            snapshots.append(
                EngineStatusSnapshot(
                    name=eng.name,
                    kind=eng.kind,
                    model=eng.active_model,
                    healthy=self.registry.is_healthy(eng.name),
                    in_cooldown=rem > 0.0,
                    cooldown_remaining_s=round(rem, 1),
                    local_only=eng.budget.local_only,
                    cost_tier=eng.budget.cost_tier,
                    max_tools_per_turn=eng.budget.max_tools_per_turn,
                    total_calls=t_calls,
                    success_rate=round((succ / t_calls), 3) if t_calls > 0 else 0.0,
                    avg_latency_ms=round(b.get("latency_sum", 0.0) / t_calls, 2) if t_calls > 0 else 0.0,
                    total_prompt_tokens=int(b.get("prompt_tokens", 0.0)),
                    total_completion_tokens=int(b.get("completion_tokens", 0.0)),
                )
            )
        return EngineTelemetrySummary(
            total_calls=int(totals["total_calls"]),
            success_count=int(totals["success_count"]),
            error_count=int(totals["error_count"]),
            avg_latency_ms=float(totals["avg_latency_ms"]),
            total_prompt_tokens=int(totals["total_prompt_tokens"]),
            total_completion_tokens=int(totals["total_completion_tokens"]),
            engines=snapshots,
            voice_live_ladder=self.get_voice_live_ladder(),
            recent_records=self.telemetry.recent(limit=recent_limit),
        )
