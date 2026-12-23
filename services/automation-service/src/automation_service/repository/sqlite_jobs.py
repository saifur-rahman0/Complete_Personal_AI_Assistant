from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sqlite3
import threading
from typing import Any, Dict, List, Optional, Tuple
import uuid
import httpx
from core_security.http_tls import shared_ssl_context
from pydantic import BaseModel, Field

from contracts.db import resolve_unified_db_path
from automation_service.config import settings

logger = logging.getLogger("automation_service.jobs")


class CronJobCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    cron_expression: str = Field(..., min_length=9, max_length=64, description="5-field cron: min hour dom month dow (UTC)")
    action_type: str = Field(
        default="proactive_note",
        description="Safe action type: proactive_note | daily_digest | reminder_ping | memory_consolidate",
    )
    payload: Dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class CronJobUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    cron_expression: Optional[str] = Field(default=None, min_length=9, max_length=64)
    action_type: Optional[str] = None
    payload: Optional[Dict[str, Any]] = None
    enabled: Optional[bool] = None


class CronJobRecord(BaseModel):
    id: str
    name: str
    cron_expression: str
    action_type: str
    payload: Dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    last_run_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class JobCheckpointRecord(BaseModel):
    idempotency_key: str
    job_id: str
    window_ts: str
    status: str
    detail: str
    executed_at: datetime


_ALLOWED_ACTION_TYPES = {"proactive_note", "daily_digest", "reminder_ping", "memory_consolidate"}


def _field_matches(field: str, value: int, min_v: int, max_v: int) -> bool:
    field = field.strip()
    if not field:
        return False
    for part in field.split(","):
        part = part.strip()
        if part == "*":
            return True
        step = 1
        if "/" in part:
            base, raw_step = part.split("/", 1)
            step = int(raw_step)
            if step <= 0:
                raise ValueError(f"Invalid cron step: {part}")
        else:
            base = part
        if base == "*":
            if (value - min_v) % step == 0:
                return True
        elif "-" in base:
            lo_s, hi_s = base.split("-", 1)
            lo, hi = int(lo_s), int(hi_s)
            if lo > hi or lo < min_v or hi > max_v:
                raise ValueError(f"Invalid cron range: {part}")
            if lo <= value <= hi and (value - lo) % step == 0:
                return True
        else:
            exact = int(base)
            if exact < min_v or exact > max_v:
                raise ValueError(f"Cron value out of range: {part}")
            if value == exact:
                return True
    return False


def validate_cron_expression(expr: str) -> str:
    cleaned = " ".join((expr or "").split())
    parts = cleaned.split(" ")
    if len(parts) != 5:
        raise ValueError("Cron expression must have exactly 5 fields: 'min hour dom month dow'.")
    bounds = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 6))
    for field, (lo, hi) in zip(parts, bounds):
        # Probe boundary validity
        _field_matches(field, lo, lo, hi)
    return cleaned


def matches_cron(expr: str, dt_utc: datetime) -> bool:
    dt = dt_utc.astimezone(timezone.utc) if dt_utc.tzinfo else dt_utc.replace(tzinfo=timezone.utc)
    parts = validate_cron_expression(expr).split(" ")
    # Convert Python weekday (Mon=0..Sun=6) to standard cron dow (Sun=0..Sat=6)
    cron_dow = (dt.weekday() + 1) % 7
    return (
        _field_matches(parts[0], dt.minute, 0, 59)
        and _field_matches(parts[1], dt.hour, 0, 23)
        and _field_matches(parts[2], dt.day, 1, 31)
        and _field_matches(parts[3], dt.month, 1, 12)
        and _field_matches(parts[4], cron_dow, 0, 6)
    )


def _window_key(dt_utc: datetime) -> str:
    dt = dt_utc.astimezone(timezone.utc) if dt_utc.tzinfo else dt_utc.replace(tzinfo=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M")


def _parse_iso(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class SqliteJobsRepository:
    """Persistent SQLite (WAL) store for cron routines and idempotent execution checkpoints."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path or str(resolve_unified_db_path())
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=15.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=15000;")
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cron_jobs (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    cron_expression TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_run_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS job_checkpoints (
                    idempotency_key TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL,
                    window_ts TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    executed_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_job_checkpoints_job ON job_checkpoints(job_id, executed_at DESC)"
            )

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> CronJobRecord:
        return CronJobRecord(
            id=row["id"],
            name=row["name"],
            cron_expression=row["cron_expression"],
            action_type=row["action_type"],
            payload=json.loads(row["payload_json"] or "{}"),
            enabled=bool(row["enabled"]),
            last_run_at=_parse_iso(row["last_run_at"]),
            created_at=_parse_iso(row["created_at"]) or datetime.now(timezone.utc),
            updated_at=_parse_iso(row["updated_at"]) or datetime.now(timezone.utc),
        )

    def create_job(self, req: CronJobCreate) -> CronJobRecord:
        expr = validate_cron_expression(req.cron_expression)
        action = req.action_type.strip().lower()
        if action not in _ALLOWED_ACTION_TYPES:
            raise ValueError(f"Unsupported action_type '{action}'. Allowed: {sorted(_ALLOWED_ACTION_TYPES)}")
        now = datetime.now(timezone.utc)
        job_id = f"job_{uuid.uuid4().hex[:10]}"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cron_jobs (id, name, cron_expression, action_type, payload_json, enabled, last_run_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (job_id, req.name.strip(), expr, action, json.dumps(req.payload), int(req.enabled), now.isoformat(), now.isoformat()),
            )
        return CronJobRecord(
            id=job_id,
            name=req.name.strip(),
            cron_expression=expr,
            action_type=action,
            payload=dict(req.payload),
            enabled=req.enabled,
            last_run_at=None,
            created_at=now,
            updated_at=now,
        )

    def list_jobs(self, *, enabled_only: bool = False) -> List[CronJobRecord]:
        sql = "SELECT * FROM cron_jobs"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY created_at DESC"
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [self._row_to_job(r) for r in rows]

    def get_job(self, job_id: str) -> Optional[CronJobRecord]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM cron_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def update_job(self, job_id: str, patch: CronJobUpdate) -> Optional[CronJobRecord]:
        existing = self.get_job(job_id)
        if not existing:
            return None
        name = patch.name.strip() if patch.name is not None else existing.name
        expr = validate_cron_expression(patch.cron_expression) if patch.cron_expression is not None else existing.cron_expression
        action = patch.action_type.strip().lower() if patch.action_type is not None else existing.action_type
        if action not in _ALLOWED_ACTION_TYPES:
            raise ValueError(f"Unsupported action_type '{action}'.")
        payload = patch.payload if patch.payload is not None else existing.payload
        enabled = patch.enabled if patch.enabled is not None else existing.enabled
        now = datetime.now(timezone.utc)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE cron_jobs
                SET name = ?, cron_expression = ?, action_type = ?, payload_json = ?, enabled = ?, updated_at = ?
                WHERE id = ?
                """,
                (name, expr, action, json.dumps(payload), int(enabled), now.isoformat(), job_id),
            )
        return self.get_job(job_id)

    def delete_job(self, job_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM cron_jobs WHERE id = ?", (job_id,))
        return cur.rowcount > 0

    def claim_checkpoint(self, job_id: str, window_ts: str, *, status: str = "running", detail: str = "") -> Tuple[bool, str]:
        """Atomically claims `job_id:window_ts` so restarts/duplicate polls cannot double-fire."""
        idem_key = f"{job_id}:{window_ts}"
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO job_checkpoints (idempotency_key, job_id, window_ts, status, detail, executed_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (idem_key, job_id, window_ts, status, detail[:400], now),
            )
            claimed = cur.rowcount > 0
        return claimed, idem_key

    def finish_checkpoint(self, idem_key: str, job_id: str, *, status: str, detail: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE job_checkpoints SET status = ?, detail = ?, executed_at = ? WHERE idempotency_key = ?",
                (status, detail[:400], now, idem_key),
            )
            conn.execute(
                "UPDATE cron_jobs SET last_run_at = ?, updated_at = ? WHERE id = ?",
                (now, now, job_id),
            )

    def list_checkpoints(self, *, job_id: Optional[str] = None, limit: int = 50) -> List[JobCheckpointRecord]:
        lim = max(1, min(limit, 200))
        with self._lock, self._connect() as conn:
            if job_id:
                rows = conn.execute(
                    "SELECT * FROM job_checkpoints WHERE job_id = ? ORDER BY executed_at DESC LIMIT ?",
                    (job_id, lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM job_checkpoints ORDER BY executed_at DESC LIMIT ?",
                    (lim,),
                ).fetchall()
        return [
            JobCheckpointRecord(
                idempotency_key=r["idempotency_key"],
                job_id=r["job_id"],
                window_ts=r["window_ts"],
                status=r["status"],
                detail=r["detail"],
                executed_at=_parse_iso(r["executed_at"]) or datetime.now(timezone.utc),
            )
            for r in rows
        ]


class CheckpointedJobRunner:
    """Executes due cron jobs through safe internal HTTP APIs with persistent idempotency checkpoints."""

    def __init__(self, repo: SqliteJobsRepository) -> None:
        self.repo = repo

    def _execute_action(self, job: CronJobRecord) -> Tuple[str, str]:
        if job.action_type == "memory_consolidate":
            from automation_service.domain.memory_store import contextual_memory_store
            from contracts.memory.models import MemoryConsolidateRequest

            res = contextual_memory_store.consolidate(MemoryConsolidateRequest())
            return "completed", f"consolidated +{res.promoted_to_long_term} LTM, {res.archived_count} archived"

        router_url = (settings.ROUTER_SERVICE_URL or "").strip().rstrip("/")
        if not router_url:
            return "skipped", "ROUTER_SERVICE_URL not configured"

        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=router_url, timeout=8.0) as client:
                if job.action_type in ("reminder_ping", "proactive_note"):
                    msg = str(job.payload.get("message") or job.name)
                    r = client.post(
                        "/api/v1/router/proactive/reminder-due",
                        json={
                            "reminder_id": job.id,
                            "title": msg,
                            "description": str(job.payload.get("description") or f"Scheduled routine: {job.name}"),
                            "trigger_at": datetime.now(timezone.utc).isoformat(),
                            "device_id": str(job.payload.get("device_id") or "windows"),
                        },
                    )
                    return ("completed", f"HTTP {r.status_code}") if r.status_code < 400 else ("failed", f"HTTP {r.status_code}")
                if job.action_type == "daily_digest":
                    prompt = str(job.payload.get("prompt") or f"Give a brief daily digest for routine '{job.name}'.")
                    r = client.post(
                        "/api/v1/router/agents/dispatch-async",
                        json={"prompt": prompt, "device_context": str(job.payload.get("device_id") or "windows")},
                    )
                    return ("completed", f"queued HTTP {r.status_code}") if r.status_code < 400 else ("failed", f"HTTP {r.status_code}")
        except Exception as e:
            return "failed", str(e)[:200]
        return "skipped", f"Unhandled action_type={job.action_type}"

    def run_job(self, job: CronJobRecord, *, window_ts: str) -> Optional[JobCheckpointRecord]:
        claimed, idem_key = self.repo.claim_checkpoint(job.id, window_ts)
        if not claimed:
            return None
        status, detail = self._execute_action(job)
        self.repo.finish_checkpoint(idem_key, job.id, status=status, detail=detail)
        logger.info("Cron job '%s' [%s] -> %s (%s)", job.name, window_ts, status, detail)
        cps = self.repo.list_checkpoints(job_id=job.id, limit=1)
        return cps[0] if cps else None

    def tick(self, now: Optional[datetime] = None) -> List[JobCheckpointRecord]:
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        win = _window_key(current)
        executed: List[JobCheckpointRecord] = []
        for job in self.repo.list_jobs(enabled_only=True):
            try:
                if matches_cron(job.cron_expression, current):
                    cp = self.run_job(job, window_ts=win)
                    if cp is not None:
                        executed.append(cp)
            except Exception as e:
                logger.warning("Cron evaluation error for job '%s': %s", job.id, e)
        return executed


jobs_repo = SqliteJobsRepository()
job_runner = CheckpointedJobRunner(jobs_repo)
