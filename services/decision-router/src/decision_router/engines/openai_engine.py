"""OpenAI-compatible InferenceEngine adapter (covers Groq Llama 3.3 & OpenAI)."""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Dict, List, Optional
import httpx
from core_security.http_tls import shared_ssl_context

from contracts.engine import ModelBudget
from decision_router.engines.base import (
    EngineRateLimitError,
    EngineResponse,
    EngineTransientError,
    InferenceEngine,
    estimate_tokens,
    gemini_contents_to_messages,
    gemini_tools_to_openai_tools,
)

logger = logging.getLogger("decision_router.engines.openai")


class OpenAICompatibleEngine(InferenceEngine):
    """Unified adapter for Groq, OpenAI, vLLM, or any OpenAI-compatible `/chat/completions` API."""

    def __init__(
        self,
        *,
        name: str,
        kind: str,
        base_url_fn: Callable[[], str],
        api_key_fn: Callable[[], Optional[str]],
        model_fn: Callable[[], str],
        budget: Optional[ModelBudget] = None,
        client_factory: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.name = name
        self.kind = kind
        self._base_url_fn = base_url_fn
        self._api_key_fn = api_key_fn
        self._model_fn = model_fn
        self._client_factory = client_factory
        self.budget = budget or ModelBudget(
            max_input_tokens=32768,
            max_output_tokens=1024,
            max_tools_per_turn=12,
            allow_parallel_tools=True,
            local_only=False,
            cost_tier=1 if kind == "groq" else 2,
        )

    @property
    def active_model(self) -> str:
        return self._model_fn()

    def health(self) -> bool:
        return bool(self._api_key_fn())

    def generate_step(
        self,
        *,
        system_prompt: str,
        contents: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
        max_output_tokens: Optional[int] = None,
        timeout: float = 8.0,
    ) -> Optional[EngineResponse]:
        api_key = self._api_key_fn()
        if not api_key:
            return None

        base_url = self._base_url_fn().rstrip("/")
        model = self._model_fn()
        headers = {"Authorization": f"Bearer {api_key}"}
        messages = gemini_contents_to_messages(system_prompt, contents)

        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_output_tokens or 512,
        }
        oai_tools = gemini_tools_to_openai_tools(tools)
        if oai_tools:
            payload["tools"] = oai_tools
            payload["tool_choice"] = "auto"

        factory = self._client_factory or (lambda **kw: httpx.Client(verify=shared_ssl_context(), **kw))
        try:
            with factory(base_url=base_url, timeout=timeout, headers=headers) as client:
                resp = client.post("/chat/completions", json=payload)
                if resp.status_code == 429:
                    raise EngineRateLimitError(f"{self.name} HTTP 429")
                if resp.status_code in (500, 502, 503, 504):
                    raise EngineTransientError(f"{self.name} HTTP {resp.status_code}")
                resp.raise_for_status()
                data = resp.json()
        except (EngineRateLimitError, EngineTransientError):
            raise
        except Exception as e:
            logger.warning("OpenAI-compatible engine '%s' failed: %s", self.name, e)
            raise EngineTransientError(f"{self.name}: {e}") from e

        choices = data.get("choices") or []
        if not choices:
            return None
        msg = choices[0].get("message") or {}
        text = str(msg.get("content") or "").strip()

        normalized_calls: List[Dict[str, Any]] = []
        content_parts: List[Dict[str, Any]] = []
        if text:
            content_parts.append({"text": text})

        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            fn_name = str(fn.get("name") or "").strip()
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except Exception:
                args = {}
            if fn_name:
                normalized_calls.append({"name": fn_name, "args": args})
                content_parts.append({"functionCall": {"name": fn_name, "args": args}})

        usage = data.get("usage") or {}
        p_tok = int(usage.get("prompt_tokens") or estimate_tokens(str(messages)))
        c_tok = int(usage.get("completion_tokens") or estimate_tokens(text))
        if not text and not normalized_calls:
            return None

        return EngineResponse(
            content={"role": "model", "parts": content_parts},
            text=text,
            tool_calls=normalized_calls,
            model=model,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            engine_name=self.name,
        )
