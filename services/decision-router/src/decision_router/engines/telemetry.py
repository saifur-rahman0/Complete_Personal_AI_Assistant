"""Thread-safe latency, token, and success-rate telemetry sink for HybridModelRouter."""

from __future__ import annotations

from collections import deque
import threading
from typing import Deque, Dict, List, Optional
from uuid import uuid4

from contracts.engine import EngineTelemetryRecord


class EngineTelemetryStore:
    """Stores recent inference telemetry records and aggregates per-engine metrics."""

    def __init__(self, maxlen: int = 300) -> None:
        self._lock = threading.RLock()
        self._records: Deque[EngineTelemetryRecord] = deque(maxlen=maxlen)

    def record(
        self,
        *,
        engine_name: str,
        model: str,
        latency_ms: float,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        success: bool = True,
        error_code: Optional[str] = None,
        complexity: str = "normal",
        privacy_sensitive: bool = False,
    ) -> EngineTelemetryRecord:
        rec = EngineTelemetryRecord(
            id=f"eng_{uuid4().hex[:8]}",
            engine_name=engine_name,
            model=model,
            latency_ms=round(max(0.0, float(latency_ms)), 2),
            prompt_tokens=max(0, int(prompt_tokens)),
            completion_tokens=max(0, int(completion_tokens)),
            success=bool(success),
            error_code=error_code,
            complexity=complexity,
            privacy_sensitive=privacy_sensitive,
        )
        with self._lock:
            self._records.append(rec)
        return rec

    def recent(self, limit: int = 50, engine_name: Optional[str] = None) -> List[EngineTelemetryRecord]:
        with self._lock:
            items = list(self._records)
        if engine_name:
            items = [r for r in items if r.engine_name == engine_name]
        return items[-max(1, min(limit, 300)):][::-1]

    def aggregate_by_engine(self) -> Dict[str, Dict[str, float]]:
        with self._lock:
            items = list(self._records)
        agg: Dict[str, Dict[str, float]] = {}
        for r in items:
            bucket = agg.setdefault(
                r.engine_name,
                {
                    "total_calls": 0.0,
                    "success_count": 0.0,
                    "latency_sum": 0.0,
                    "prompt_tokens": 0.0,
                    "completion_tokens": 0.0,
                },
            )
            bucket["total_calls"] += 1.0
            if r.success:
                bucket["success_count"] += 1.0
            bucket["latency_sum"] += r.latency_ms
            bucket["prompt_tokens"] += float(r.prompt_tokens)
            bucket["completion_tokens"] += float(r.completion_tokens)
        return agg

    def totals(self) -> Dict[str, float]:
        with self._lock:
            items = list(self._records)
        total = len(items)
        if total == 0:
            return {
                "total_calls": 0,
                "success_count": 0,
                "error_count": 0,
                "avg_latency_ms": 0.0,
                "total_prompt_tokens": 0,
                "total_completion_tokens": 0,
            }
        succ = sum(1 for r in items if r.success)
        avg_lat = sum(r.latency_ms for r in items) / total
        return {
            "total_calls": total,
            "success_count": succ,
            "error_count": total - succ,
            "avg_latency_ms": round(avg_lat, 2),
            "total_prompt_tokens": sum(r.prompt_tokens for r in items),
            "total_completion_tokens": sum(r.completion_tokens for r in items),
        }

    def clear(self) -> None:
        with self._lock:
            self._records.clear()
