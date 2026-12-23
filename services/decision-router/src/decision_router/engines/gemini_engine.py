"""Google Gemini InferenceEngine adapter with multi-model fallback & token telemetry."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, List, Optional
import httpx
from core_security.http_tls import shared_ssl_context

from contracts.engine import ModelBudget
from decision_router.config import settings
from decision_router.engines.base import (
    EngineNotFoundError,
    EngineRateLimitError,
    EngineResponse,
    EngineTransientError,
    InferenceEngine,
    estimate_tokens,
)

logger = logging.getLogger("decision_router.engines.gemini")


def _extract_gemini_text(data: Dict[str, Any]) -> str:
    candidates = data.get("candidates", [])
    if not candidates:
        return ""
    parts = candidates[0].get("content", {}).get("parts", [])
    non_thought = [
        p.get("text", "")
        for p in parts
        if isinstance(p, dict) and p.get("text") and not p.get("thought")
    ]
    if non_thought:
        return "\n".join(non_thought).strip()
    all_text = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
    return "\n".join(all_text).strip()


def _extract_gemini_tool_calls(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    calls: List[Dict[str, Any]] = []
    candidates = data.get("candidates", [])
    if not candidates:
        return calls
    parts = candidates[0].get("content", {}).get("parts", [])
    for part in parts:
        if isinstance(part, dict) and isinstance(part.get("functionCall"), dict):
            fc = part["functionCall"]
            name = str(fc.get("name") or "").strip()
            if name:
                calls.append({"name": name, "args": fc.get("args") or {}})
    return calls


class GeminiEngine(InferenceEngine):
    """Wraps Google Gemini REST `generateContent` with model-level cooldown & usage tracking."""

    name = "gemini"
    kind = "gemini"
    budget = ModelBudget(
        max_input_tokens=131072,
        max_output_tokens=2048,
        max_tools_per_turn=20,
        allow_parallel_tools=True,
        supports_native_audio=True,
        local_only=False,
        cost_tier=1,
    )

    def __init__(
        self,
        *,
        client_factory: Optional[Callable[..., Any]] = None,
        models_provider: Optional[Callable[[], List[str]]] = None,
        cooldowns: Optional[Dict[str, float]] = None,
    ) -> None:
        self._client_factory = client_factory
        self._models_provider = models_provider
        self._model_cooldowns: Dict[str, float] = cooldowns if cooldowns is not None else {}
        self._promoted_model: Optional[str] = None
        self._promoted_until: float = 0.0
        self._last_model: str = settings.GEMINI_MODEL or "gemini-flash-lite-latest"

    @property
    def active_model(self) -> str:
        return self._last_model or (settings.GEMINI_MODEL or "gemini-flash-lite-latest")

    def health(self) -> bool:
        return bool(settings.GEMINI_API_KEY) and settings.ONLINE_LLM_PROVIDER != "none"

    def _candidate_models(self) -> List[str]:
        if self._models_provider is not None:
            return self._models_provider()
        configured = settings.GEMINI_MODEL or "gemini-flash-lite-latest"
        now = time.monotonic()
        defaults: List[str] = []
        if self._promoted_model and self._promoted_until > now:
            defaults.append(self._promoted_model)
        defaults.extend([
            configured,
            "gemini-flash-lite-latest",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-3-flash-preview",
            "gemini-4-hydrogen",
        ])
        seen = set()
        unique = [x for x in defaults if not (x in seen or seen.add(x))]
        active = [m for m in unique if self._model_cooldowns.get(m, 0.0) <= now]
        return active or [configured]

    def _mark_cooldown(self, model_name: str, status_code: Optional[int] = None) -> None:
        ttl = 3600.0 if status_code == 404 else 180.0
        self._model_cooldowns[model_name] = time.monotonic() + ttl
        if self._promoted_model == model_name:
            self._promoted_model = None
            self._promoted_until = 0.0

    def _promote(self, model_name: str) -> None:
        if model_name != (settings.GEMINI_MODEL or "gemini-flash-lite-latest"):
            self._promoted_model = model_name
            self._promoted_until = time.monotonic() + 300.0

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
        if not self.health():
            return None

        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": settings.GEMINI_API_KEY or "",
        }
        factory = self._client_factory or (lambda **kw: httpx.Client(verify=shared_ssl_context(), **kw))
        last_err: Optional[Exception] = None
        saw_429 = False

        for model_name in self._candidate_models():
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
            gen_cfg: Dict[str, Any] = {
                "temperature": temperature,
                "maxOutputTokens": max_output_tokens or 700,
            }
            if model_name.startswith("gemini-4"):
                gen_cfg["thinkingConfig"] = {"thinkingLevel": "LOW"}

            payload: Dict[str, Any] = {
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": contents,
                "generationConfig": gen_cfg,
            }
            if tools:
                payload["tools"] = tools

            try:
                with factory(timeout=timeout, headers=headers) as client:
                    resp = client.post(url, json=payload)
                    if resp.status_code == 400 and "systemInstruction" in payload and not tools:
                        fallback_payload = {
                            "contents": [
                                {"parts": [{"text": f"{system_prompt}\n\n{contents}"}]}
                            ],
                            "generationConfig": gen_cfg,
                        }
                        resp = client.post(url, json=fallback_payload)

                    if resp.status_code == 429:
                        saw_429 = True
                        self._mark_cooldown(model_name, 429)
                        last_err = EngineRateLimitError(f"Gemini {model_name} HTTP 429")
                        continue
                    if resp.status_code == 404:
                        self._mark_cooldown(model_name, 404)
                        last_err = EngineNotFoundError(f"Gemini {model_name} HTTP 404")
                        continue
                    if resp.status_code in (500, 502, 503, 504):
                        self._mark_cooldown(model_name, resp.status_code)
                        last_err = EngineTransientError(f"Gemini {model_name} HTTP {resp.status_code}")
                        continue
                    resp.raise_for_status()
                    data = resp.json()
                    cands = data.get("candidates") or []
                    model_content = (cands[0].get("content") if cands else None) or {"role": "model", "parts": []}
                    tool_calls = _extract_gemini_tool_calls(data)
                    text = _extract_gemini_text(data)
                    usage = data.get("usageMetadata") or {}
                    p_tok = int(usage.get("promptTokenCount") or estimate_tokens(system_prompt + str(contents)))
                    c_tok = int(usage.get("candidatesTokenCount") or estimate_tokens(text))
                    if tool_calls or text:
                        self._last_model = model_name
                        self._promote(model_name)
                        return EngineResponse(
                            content=model_content,
                            text=text,
                            tool_calls=tool_calls,
                            model=model_name,
                            prompt_tokens=p_tok,
                            completion_tokens=c_tok,
                            engine_name=self.name,
                        )
            except (EngineRateLimitError, EngineNotFoundError, EngineTransientError) as e:
                last_err = e
                continue
            except Exception as e:
                self._mark_cooldown(model_name)
                last_err = EngineTransientError(f"Gemini {model_name}: {e}")
                logger.warning("Gemini engine call failed on %s: %s", model_name, e)

        if saw_429:
            raise EngineRateLimitError(str(last_err or "All Gemini models rate-limited"))
        if last_err is not None:
            raise last_err
        return None
