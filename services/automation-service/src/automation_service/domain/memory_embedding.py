"""Turns memory texts into vectors: Ollama when it runs, then Gemini, then an offline fallback that always works."""

from __future__ import annotations

from collections import OrderedDict
import logging
import time
from typing import Dict, List, Optional, Sequence

import httpx

from automation_service.config import settings
from automation_service.repository.memory_scoring import LOCAL_VECTOR_DIM, local_semantic_embedding
from core_security.http_tls import shared_ssl_context

logger = logging.getLogger("automation_service.memory_embedding")

_CACHE_SIZE = 256
_BATCH_SIZE = 40
_GEMINI_DIM = 256
_MAX_TEXT_CHARS = 1000


class MemoryEmbedder:
    def __init__(self) -> None:
        self._cache: "OrderedDict[str, List[float]]" = OrderedDict()
        self._ollama_down_until = 0.0
        self._gemini_down_until = 0.0

    @staticmethod
    def _key(text: str) -> str:
        return " ".join((text or "").lower().split())[:400]

    def embed(self, text: str) -> List[float]:
        return self.embed_many([text])[0]

    def embed_many(self, texts: Sequence[str]) -> List[List[float]]:
        """One vector per text. Texts that are not cached are sent together, which costs one request instead of many."""
        missing: Dict[str, str] = {self._key(t): t for t in texts if self._key(t) not in self._cache}
        found: Dict[str, List[float]] = {}
        if missing:
            found = self._from_ollama(missing) or self._from_gemini(missing)
            for key, vector in found.items():
                self._cache[key] = vector
            while len(self._cache) > _CACHE_SIZE + len(texts):
                self._cache.popitem(last=False)
        out: List[List[float]] = []
        for text in texts:
            key = self._key(text)
            if key in self._cache:
                self._cache.move_to_end(key)
                out.append(self._cache[key])
            else:
                # Not cached: as soon as the model answers again, the text should get its real vector.
                out.append(local_semantic_embedding(text, dim=LOCAL_VECTOR_DIM))
        return out

    def _from_ollama(self, missing: Dict[str, str]) -> Dict[str, List[float]]:
        if settings.EMBEDDING_PROVIDER not in ("auto", "ollama") or time.monotonic() < self._ollama_down_until:
            return {}
        found: Dict[str, List[float]] = {}
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.OLLAMA_BASE_URL, timeout=1.2) as client:
                for key, text in missing.items():
                    res = client.post("/api/embeddings", json={"model": settings.EMBEDDING_MODEL, "prompt": text})
                    if res.status_code != 200 or not res.json().get("embedding"):
                        break
                    found[key] = res.json()["embedding"]
        except Exception:
            self._ollama_down_until = time.monotonic() + 60.0
        return found if len(found) == len(missing) else {}

    def _from_gemini(self, missing: Dict[str, str]) -> Dict[str, List[float]]:
        if not settings.GEMINI_API_KEY or settings.EMBEDDING_PROVIDER not in ("auto", "gemini"):
            return {}
        found: Dict[str, List[float]] = {}
        items = list(missing.items())
        for start in range(0, len(items), _BATCH_SIZE):
            if time.monotonic() < self._gemini_down_until:
                break
            batch = items[start : start + _BATCH_SIZE]
            vectors = self._gemini_batch([text for _, text in batch])
            found.update({key: vector for (key, _), vector in zip(batch, vectors)})
        return found

    def _gemini_batch(self, texts: List[str]) -> List[List[float]]:
        headers = {"Content-Type": "application/json", "x-goog-api-key": settings.GEMINI_API_KEY or ""}
        models = dict.fromkeys([settings.EMBEDDING_MODEL or "gemini-embedding-2", "gemini-embedding-2", "gemini-embedding-001"])
        for model_name in models:
            requests = [
                {
                    "model": f"models/{model_name}",
                    "content": {"parts": [{"text": text[:_MAX_TEXT_CHARS]}]},
                    "outputDimensionality": _GEMINI_DIM,
                }
                for text in texts
            ]
            # A single question must not hold up the reply; a batch runs in the background.
            timeout = 2.5 if len(texts) == 1 else 15.0
            try:
                with httpx.Client(verify=shared_ssl_context(), timeout=timeout, headers=headers) as client:
                    res = client.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:batchEmbedContents",
                        json={"requests": requests},
                    )
            except Exception as e:
                logger.info("Gemini embedding is not reachable (%s); using local vectors for two minutes.", type(e).__name__)
                self._gemini_down_until = time.monotonic() + 120.0
                return []
            if res.status_code == 200:
                vectors = [[float(x) for x in item.get("values") or []] for item in res.json().get("embeddings") or []]
                return vectors if len(vectors) == len(texts) and all(vectors) else []
            if res.status_code != 404:
                logger.info("Gemini embedding answered %s; using local vectors for a while.", res.status_code)
                self._gemini_down_until = time.monotonic() + (900.0 if res.status_code == 429 else 180.0)
                return []
        return []


def is_local_vector(vector: Optional[Sequence[float]]) -> bool:
    return not vector or len(vector) == LOCAL_VECTOR_DIM
