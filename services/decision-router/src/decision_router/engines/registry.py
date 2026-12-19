"""Centralized EngineRegistry with health-probe caching (OpenJarvis pattern)."""

from __future__ import annotations

import threading
import time
from typing import Dict, List, Optional

from decision_router.engines.base import InferenceEngine


class EngineRegistry:
    """Tracks available InferenceEngine implementations and caches health probes."""

    def __init__(self, health_ttl_s: float = 15.0) -> None:
        self._lock = threading.RLock()
        self._engines: Dict[str, InferenceEngine] = {}
        self._health_cache: Dict[str, tuple[bool, float]] = {}
        self._health_ttl_s = max(1.0, float(health_ttl_s))

    def register(self, engine: InferenceEngine) -> None:
        with self._lock:
            self._engines[engine.name] = engine
            self._health_cache.pop(engine.name, None)

    def unregister(self, name: str) -> None:
        with self._lock:
            self._engines.pop(name, None)
            self._health_cache.pop(name, None)

    def get(self, name: str) -> Optional[InferenceEngine]:
        with self._lock:
            return self._engines.get(name)

    def list_engines(self) -> List[InferenceEngine]:
        with self._lock:
            return list(self._engines.values())

    def is_healthy(self, name: str, *, force_probe: bool = False) -> bool:
        engine = self.get(name)
        if engine is None:
            return False
        now = time.monotonic()
        with self._lock:
            cached = self._health_cache.get(name)
            if cached and not force_probe and (now - cached[1]) < self._health_ttl_s:
                return cached[0]
        try:
            ok = bool(engine.health())
        except Exception:
            ok = False
        with self._lock:
            self._health_cache[name] = (ok, now)
        return ok
