"""Local Ollama InferenceEngine adapter with strict small-model token/tool budgets."""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Dict, List, Optional
import httpx
from core_security.http_tls import shared_ssl_context

from contracts.engine import ModelBudget
from decision_router.config import settings
from decision_router.engines.base import (
    EngineResponse,
    EngineTransientError,
    InferenceEngine,
    estimate_tokens,
    gemini_contents_to_messages,
    gemini_tools_to_openai_tools,
)

logger = logging.getLogger("decision_router.engines.ollama")


class OllamaEngine(InferenceEngine):
    """Privacy-first local inference engine targeting Ollama `/api/chat`."""

    name = "ollama"
    kind = "ollama"
    budget = ModelBudget(
        max_input_tokens=8192,
        max_output_tokens=512,
        max_tools_per_turn=4,     # Keep 1.5B–7B models focused on <=4 tools
        allow_parallel_tools=False,
        supports_native_audio=False,
        local_only=True,
        cost_tier=0,
    )

    def __init__(
        self,
        *,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        client_factory: Optional[Callable[..., Any]] = None,
    ) -> None:
        self._base_url = (base_url or settings.OLLAMA_BASE_URL).rstrip("/")
        self._model = model
        self._client_factory = client_factory

    @property
    def active_model(self) -> str:
        return self._model or settings.OLLAMA_MODEL

    def health(self) -> bool:
        factory = self._client_factory or (lambda **kw: httpx.Client(verify=shared_ssl_context(), **kw))
        try:
            with factory(base_url=self._base_url, timeout=1.0) as client:
                resp = client.get("/api/tags")
                return resp.status_code == 200
        except Exception:
            return False

    def generate_step(
        self,
        *,
        system_prompt: str,
        contents: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
        max_output_tokens: Optional[int] = None,
        timeout: float = 6.0,
    ) -> Optional[EngineResponse]:
        messages = gemini_contents_to_messages(system_prompt, contents)
        # Keep local prompt context trimmed to budget
        if len(messages) > 6:
            messages = [messages[0]] + messages[-5:]

        payload: Dict[str, Any] = {
            "model": self.active_model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": min(max_output_tokens or 400, self.budget.max_output_tokens),
            },
        }
        oai_tools = gemini_tools_to_openai_tools(tools)
        if oai_tools:
            payload["tools"] = oai_tools

        factory = self._client_factory or (lambda **kw: httpx.Client(verify=shared_ssl_context(), **kw))
        try:
            with factory(base_url=self._base_url, timeout=timeout) as client:
                resp = client.post("/api/chat", json=payload)
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            logger.debug("Ollama engine unavailable: %s", e)
            raise EngineTransientError(f"ollama: {e}") from e

        msg = data.get("message") or {}
        text = str(msg.get("content") or "").strip()

        normalized_calls: List[Dict[str, Any]] = []
        content_parts: List[Dict[str, Any]] = []
        if text:
            content_parts.append({"text": text})

        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            fn_name = str(fn.get("name") or "").strip()
            raw_args = fn.get("arguments") or {}
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except Exception:
                args = {}
            if fn_name:
                normalized_calls.append({"name": fn_name, "args": args})
                content_parts.append({"functionCall": {"name": fn_name, "args": args}})
                if not self.budget.allow_parallel_tools:
                    break

        if not text and not normalized_calls:
            return None

        p_tok = int(data.get("prompt_eval_count") or estimate_tokens(str(messages)))
        c_tok = int(data.get("eval_count") or estimate_tokens(text))

        return EngineResponse(
            content={"role": "model", "parts": content_parts},
            text=text,
            tool_calls=normalized_calls,
            model=self.active_model,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            engine_name=self.name,
        )
