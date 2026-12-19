"""Uniform InferenceEngine ABC & small-model tool budget helpers (OpenJarvis pattern)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from contracts.engine import ModelBudget


class EngineRateLimitError(RuntimeError):
    """Raised when an engine hits HTTP 429 / quota exhaustion."""

    def __init__(self, message: str = "rate_limited", retry_after_s: float = 180.0) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class EngineNotFoundError(RuntimeError):
    """Raised when an engine model returns HTTP 404."""


class EngineTransientError(RuntimeError):
    """Raised on 5xx, timeout, or temporary network errors."""


@dataclass
class EngineResponse:
    """Normalized output returned by every InferenceEngine implementation."""

    content: Dict[str, Any] = field(default_factory=lambda: {"role": "model", "parts": []})
    text: str = ""
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    engine_name: str = ""

    def as_step_dict(self) -> Dict[str, Any]:
        return {
            "content": self.content,
            "text": self.text,
            "tool_calls": self.tool_calls,
            "model": self.model,
            "engine_name": self.engine_name,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
        }


def trim_tools_for_budget(
    tools: Optional[List[Dict[str, Any]]],
    max_tools: int,
) -> List[Dict[str, Any]]:
    """
    Caps Gemini-style `functionDeclarations` lists so smaller local models (1.5B–7B)
    never drown in oversized tool schemas and hallucinate parameters.
    """
    if not tools or max_tools <= 0:
        return []
    remaining = max_tools
    out: List[Dict[str, Any]] = []
    for entry in tools:
        if remaining <= 0:
            break
        decls = entry.get("functionDeclarations")
        if isinstance(decls, list):
            sliced = decls[:remaining]
            if sliced:
                out.append({**entry, "functionDeclarations": sliced})
                remaining -= len(sliced)
        else:
            out.append(entry)
            remaining -= 1
    return out


def gemini_tools_to_openai_tools(tools: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Converts Gemini functionDeclarations into OpenAI/Groq/Ollama `tools` format."""
    if not tools:
        return []

    def _lowercase_types(node: Any) -> Any:
        if isinstance(node, dict):
            res: Dict[str, Any] = {}
            for k, v in node.items():
                if k == "type" and isinstance(v, str):
                    res[k] = v.lower()
                else:
                    res[k] = _lowercase_types(v)
            return res
        if isinstance(node, list):
            return [_lowercase_types(x) for x in node]
        return node

    converted: List[Dict[str, Any]] = []
    for entry in tools:
        decls = entry.get("functionDeclarations")
        if not isinstance(decls, list):
            continue
        for decl in decls:
            name = str(decl.get("name") or "").strip()
            if not name:
                continue
            params = _lowercase_types(decl.get("parameters") or {"type": "object", "properties": {}})
            converted.append({
                "type": "function",
                "function": {
                    "name": name,
                    "description": str(decl.get("description") or ""),
                    "parameters": params,
                },
            })
    return converted


def gemini_contents_to_messages(
    system_prompt: str,
    contents: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Flattens Gemini `contents` turns (including functionCall/Response) into OpenAI/Ollama chat messages."""
    import json

    messages: List[Dict[str, Any]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})

    for turn in contents:
        role = "assistant" if turn.get("role") == "model" else "user"
        parts = turn.get("parts") or []
        text_chunks: List[str] = []
        for p in parts:
            if not isinstance(p, dict):
                continue
            if p.get("text"):
                text_chunks.append(str(p["text"]))
            elif isinstance(p.get("functionCall"), dict):
                fc = p["functionCall"]
                text_chunks.append(
                    f"[Tool Call: {fc.get('name')}({json.dumps(fc.get('args') or {}, ensure_ascii=False)})]"
                )
            elif isinstance(p.get("functionResponse"), dict):
                fr = p["functionResponse"]
                text_chunks.append(
                    f"[Tool Result ({fr.get('name')}): {json.dumps(fr.get('response') or {}, ensure_ascii=False, default=str)[:1200]}]"
                )
        merged = "\n".join(c for c in text_chunks if c.strip()).strip()
        if merged:
            messages.append({"role": role, "content": merged})
    return messages


def estimate_tokens(text: str) -> int:
    """Fast dependency-free token estimate (~4 chars/token) when a backend omits usage metadata."""
    if not text:
        return 0
    return max(1, len(text) // 4)


class InferenceEngine(ABC):
    """Uniform interface across cloud and local inference engines."""

    name: str
    kind: str  # "gemini" | "groq" | "openai" | "ollama"
    budget: ModelBudget

    @property
    @abstractmethod
    def active_model(self) -> str: ...

    @abstractmethod
    def health(self) -> bool: ...

    @abstractmethod
    def generate_step(
        self,
        *,
        system_prompt: str,
        contents: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
        max_output_tokens: Optional[int] = None,
        timeout: float = 10.0,
    ) -> Optional[EngineResponse]: ...
