from __future__ import annotations

from datetime import datetime, timezone
import threading
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class MonitorObservation(BaseModel):
    timestamp: str
    cpu_pct: Optional[float] = None
    battery_pct: Optional[int] = None
    charging: Optional[bool] = None
    active_focus: Optional[str] = None
    pending_embeddings: Optional[int] = None
    indexed_vectors: Optional[int] = None
    note: Optional[str] = None


class MonitorOperativeStatus(BaseModel):
    active: bool = True
    total_ticks: int = 0
    compressed_count: int = 0
    recent_observations: List[MonitorObservation] = Field(default_factory=list)
    rolling_summary: str = ""
    alerts: List[str] = Field(default_factory=list)
    last_tick_at: Optional[str] = None


class MonitorOperative:
    """
    Continuous lightweight awareness operative with rolling observation compression.
    Tracks CPU, battery, active focus, and pending 768d file-embedding queue without
    growing unbounded prompt context over long sessions.
    """

    def __init__(
        self,
        *,
        max_recent: int = 16,
        compress_batch: int = 8,
        max_summary_chars: int = 900,
    ) -> None:
        self._lock = threading.RLock()
        self._max_recent = max(4, max_recent)
        self._compress_batch = max(2, min(compress_batch, self._max_recent // 2))
        self._max_summary_chars = max(200, max_summary_chars)
        self._observations: List[MonitorObservation] = []
        self._summary_lines: List[str] = []
        self._total_ticks: int = 0
        self._compressed_count: int = 0
        self._last_tick_at: Optional[str] = None
        self._alerts: List[str] = []

    def ingest_observation(
        self,
        *,
        cpu_pct: Optional[float] = None,
        battery_pct: Optional[int] = None,
        charging: Optional[bool] = None,
        active_focus: Optional[str] = None,
        pending_embeddings: Optional[int] = None,
        indexed_vectors: Optional[int] = None,
        note: Optional[str] = None,
        timestamp: Optional[str] = None,
    ) -> MonitorOperativeStatus:
        ts = timestamp or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        obs = MonitorObservation(
            timestamp=ts,
            cpu_pct=round(float(cpu_pct), 1) if cpu_pct is not None else None,
            battery_pct=int(battery_pct) if battery_pct is not None else None,
            charging=charging,
            active_focus=(active_focus or "")[:90] or None,
            pending_embeddings=int(pending_embeddings) if pending_embeddings is not None else None,
            indexed_vectors=int(indexed_vectors) if indexed_vectors is not None else None,
            note=(note or "")[:140] or None,
        )
        with self._lock:
            self._observations.append(obs)
            self._total_ticks += 1
            self._last_tick_at = ts
            self._alerts = self._compute_alerts(obs)
            if len(self._observations) > self._max_recent:
                self._compress_oldest_locked()
            return self._snapshot_locked()

    def _compute_alerts(self, obs: MonitorObservation) -> List[str]:
        alerts: List[str] = []
        if obs.cpu_pct is not None and obs.cpu_pct >= 88.0:
            alerts.append(f"High CPU detected ({obs.cpu_pct:.0f}%).")
        if obs.battery_pct is not None and not obs.charging and obs.battery_pct <= 20:
            alerts.append(f"Low battery ({obs.battery_pct}%, discharging).")
        if obs.pending_embeddings is not None and obs.pending_embeddings > 0 and (obs.indexed_vectors or 0) == 0:
            alerts.append(
                f"{obs.pending_embeddings} file chunks awaiting 768d cloud embeddings (0 ready vectors)."
            )
        return alerts

    def _compress_oldest_locked(self) -> None:
        batch = self._observations[: self._compress_batch]
        self._observations = self._observations[self._compress_batch :]
        if not batch:
            return

        cpus = [o.cpu_pct for o in batch if o.cpu_pct is not None]
        bats = [o.battery_pct for o in batch if o.battery_pct is not None]
        pends = [o.pending_embeddings for o in batch if o.pending_embeddings is not None]
        focuses = list(dict.fromkeys([o.active_focus for o in batch if o.active_focus]))

        t_start = batch[0].timestamp[11:16] if len(batch[0].timestamp) >= 16 else batch[0].timestamp
        t_end = batch[-1].timestamp[11:16] if len(batch[-1].timestamp) >= 16 else batch[-1].timestamp
        parts = [f"[{t_start}-{t_end} UTC] ({len(batch)} ticks)"]
        if cpus:
            parts.append(f"CPU avg {sum(cpus)/len(cpus):.0f}% peak {max(cpus):.0f}%")
        if bats:
            parts.append(f"Bat {bats[-1]}%")
        if focuses:
            parts.append(f"Focus: {', '.join(focuses[:2])}")
        if pends:
            parts.append(f"PendingEmbed {pends[0]}->{pends[-1]}")

        line = " • ".join(parts)
        self._summary_lines.append(line)
        self._compressed_count += len(batch)

        # Enforce hard character bound on rolling summary
        while len("\n".join(self._summary_lines)) > self._max_summary_chars and len(self._summary_lines) > 1:
            self._summary_lines.pop(0)
        joined = "\n".join(self._summary_lines)
        if len(joined) > self._max_summary_chars:
            self._summary_lines = [joined[-self._max_summary_chars :]]

    def _snapshot_locked(self) -> MonitorOperativeStatus:
        return MonitorOperativeStatus(
            active=True,
            total_ticks=self._total_ticks,
            compressed_count=self._compressed_count,
            recent_observations=list(self._observations),
            rolling_summary="\n".join(self._summary_lines),
            alerts=list(self._alerts),
            last_tick_at=self._last_tick_at,
        )

    def tick_from_hub(self, hub: Any) -> MonitorOperativeStatus:
        """Pulls lightweight live awareness state via SystemAccessHub HTTP APIs."""
        activity = hub._safe_get(hub._gateway_url, "/api/v1/activity/latest")
        if not isinstance(activity, dict) or activity.get("error"):
            activity = {}
        idx = hub.get_file_index_stats()
        if not isinstance(idx, dict) or idx.get("error"):
            idx = {}

        cpu_pct = activity.get("cpu_percent") or activity.get("cpu_pct")
        battery_pct = activity.get("battery_percent") or activity.get("battery_pct")
        charging = activity.get("is_charging") if "is_charging" in activity else activity.get("charging")
        focus = activity.get("active_window_title") or activity.get("active_app")

        pending_emb = idx.get("pending_cloud_embeddings")
        if pending_emb is None:
            pending_emb = idx.get("pending_embeddings")
        ready_vecs = idx.get("cloud_vectors")
        if ready_vecs is None:
            ready_vecs = idx.get("vectors_ready") or idx.get("total_vectors")

        return self.ingest_observation(
            cpu_pct=float(cpu_pct) if isinstance(cpu_pct, (int, float)) else None,
            battery_pct=int(battery_pct) if isinstance(battery_pct, (int, float)) else None,
            charging=bool(charging) if isinstance(charging, bool) else None,
            active_focus=str(focus) if focus else None,
            pending_embeddings=int(pending_emb) if isinstance(pending_emb, (int, float)) else None,
            indexed_vectors=int(ready_vecs) if isinstance(ready_vecs, (int, float)) else None,
        )

    def get_status(self) -> MonitorOperativeStatus:
        with self._lock:
            return self._snapshot_locked()


monitor_operative = MonitorOperative()
