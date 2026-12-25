from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Callable, Deque, Dict, List, Optional
from uuid import uuid4
import httpx
from core_security.http_tls import shared_ssl_context

from contracts.companion import (
    AgentMessageEntry,
    AgentTraceEntry,
    AgentWorkerStatus,
    CharacterMood,
    CharacterProfile,
)
from contracts.db import connect_sqlite_wal, resolve_unified_db_path
from contracts.gateway.models import GatewayEventType
from contracts.router.models import IntentType, RouteDecision, RouteRequest
from contracts.tasks.models import AgentRole, TaskPriority
from decision_router.classifiers.system_one import system_one_classifier
from decision_router.config import settings
from decision_router.jobs import in_this_job

logger = logging.getLogger("decision_router.agents")


class CharacterProfileStore:
    """Persists the in-PC emotional companion's personality, mood, and awareness toggles."""

    def __init__(self, path: Optional[Path] = None) -> None:
        service_root = Path(__file__).resolve().parent.parent.parent.parent
        env_path = (os.getenv("CHARACTER_PROFILE_PATH") or "").strip()
        self._path = path or (Path(env_path) if env_path else service_root / "data" / "character_profile.json")
        self._lock = threading.RLock()
        self._profile = self._load()

    def _load(self) -> CharacterProfile:
        try:
            if self._path.exists():
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                return CharacterProfile(**raw)
        except Exception as e:
            logger.debug("Could not load character profile (%s); using defaults.", e)
        return CharacterProfile()

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(self._profile.model_dump_json(indent=2), encoding="utf-8")
        except Exception as e:
            logger.debug("Could not persist character profile: %s", e)

    def get(self) -> CharacterProfile:
        with self._lock:
            return self._profile.model_copy()

    def update(self, patch: Dict[str, Any]) -> CharacterProfile:
        with self._lock:
            valid = {k: v for k, v in patch.items() if v is not None and hasattr(self._profile, k)}
            self._profile = self._profile.model_copy(update=valid)
            self._save()
            return self._profile.model_copy()

    def set_mood(self, mood: CharacterMood) -> CharacterProfile:
        return self.update({"mood": mood})

    def record_interaction(self, user_prompt: str, assistant_reply: str = "") -> CharacterProfile:
        """Gradually deepens emotional bond & mirrors the user's real communication style."""
        text = (user_prompt or "").strip()
        if not text:
            return self.get()
        with self._lock:
            cur = self._profile
            count = cur.interaction_count + 1
            growth = 0.025 if cur.bond_level < 0.5 else (0.012 if cur.bond_level < 0.8 else 0.005)
            new_bond = round(min(1.0, cur.bond_level + growth), 3)

            traits = list(cur.adapted_traits)
            low = text.lower()
            has_bn = bool(re.search(r"[\u0980-\u09FF]", text))
            has_en = bool(re.search(r"[a-z]{3,}", low))
            candidates: List[str] = []
            if has_bn and has_en:
                candidates.append("bangla-english-mix")
            elif has_bn:
                candidates.append("bangla-natural")
            elif any(w in low for w in ("kemon", "ki obostha", "korbo", "tumi", "amar", "vai", "bro", "korte", "hoy", "nai", "ase", "parbo", "dekh")):
                candidates.append("casual-banglish")
            if any(w in low for w in ("tumi", "tor", "bro", "vai", "bhai", "boss", "hey")):
                candidates.append("close-friendly")
            if len(text) <= 45:
                candidates.append("direct-concise")
            if "?" in text or any(w in low for w in ("why", "how", "kn", "keno", "kivabe")):
                candidates.append("curious")
            if any(w in low for w in ("!", "awesome", "darun", "valo", "bhalo", "thanks", "dhonnobad")):
                candidates.append("warm-expressive")

            for c in candidates:
                if c not in traits:
                    traits.append(c)
            traits = traits[-8:]

            style_bits: List[str] = []
            if "casual-banglish" in traits:
                style_bits.append("Uses casual Banglish; mirror natural Banglish warmly.")
            if "bangla-natural" in traits or "bangla-english-mix" in traits:
                style_bits.append("Comfortable in natural Bangla + English code-switching.")
            if "close-friendly" in traits:
                style_bits.append("Speaks informally like a close friend—keep tone approachable, warm, never stiff.")
            if "direct-concise" in traits:
                style_bits.append("Prefers crisp, direct answers without filler.")
            if "curious" in traits:
                style_bits.append("Asks why/how—explain reasoning transparently.")
            notes = " ".join(style_bits)[:580] or cur.user_style_notes

            self._profile = cur.model_copy(
                update={
                    "interaction_count": count,
                    "bond_level": new_bond,
                    "adapted_traits": traits,
                    "user_style_notes": notes,
                }
            )
            self._save()
            return self._profile.model_copy()


_DEFAULT_WORKER_LABELS: Dict[str, str] = {
    AgentRole.SUPERVISOR.value: "Main Supervisor",
    AgentRole.FILE_AGENT.value: "File & Workspace Agent",
    AgentRole.DESKTOP_AGENT.value: "Desktop & Telemetry Agent",
    AgentRole.SCREEN_AGENT.value: "Screen Agent",
    AgentRole.RESEARCH_AGENT.value: "Web Research Agent",
    AgentRole.SCHEDULER_AGENT.value: "Reminder & Scheduler Agent",
    AgentRole.MEMORY_AGENT.value: "Cognitive Memory Agent",
    AgentRole.AWARENESS_AGENT.value: "Device Awareness Monitor",
}


class AgentOrchestrator:
    """
    Tracks specialized worker states in real time, runs multi-agent requests concurrently
    via a priority queue, and reports completion events back to Gateway & clients.
    """

    def __init__(self, db_path: Optional[str | Path] = None) -> None:
        self._lock = threading.RLock()
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="jarvis-agent")
        self._workers: Dict[str, AgentWorkerStatus] = {
            role: AgentWorkerStatus(role=role, label=label)
            for role, label in _DEFAULT_WORKER_LABELS.items()
        }
        self._external_heartbeats: Dict[str, Dict[str, Any]] = {}
        self._traces: Deque[AgentTraceEntry] = deque(maxlen=200)
        self._messages: Deque[AgentMessageEntry] = deque(maxlen=120)
        self._db_path = Path(db_path) if db_path else resolve_unified_db_path()
        self._init_log_tables()
        self._load_recent_logs()

    def _connect_db(self) -> sqlite3.Connection:
        return connect_sqlite_wal(self._db_path)

    def _init_log_tables(self) -> None:
        try:
            with self._connect_db() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS agent_traces (
                        id TEXT PRIMARY KEY,
                        ts TEXT NOT NULL,
                        agent_role TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        title TEXT NOT NULL,
                        detail TEXT NOT NULL DEFAULT '',
                        target_role TEXT,
                        correlation_id TEXT
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_traces_ts ON agent_traces (ts DESC)")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS agent_messages (
                        id TEXT PRIMARY KEY,
                        ts TEXT NOT NULL,
                        from_role TEXT NOT NULL,
                        to_role TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        content TEXT NOT NULL,
                        correlation_id TEXT
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_messages_ts ON agent_messages (ts DESC)")
        except Exception as e:
            logger.debug("Could not initialize swarm log tables: %s", e)

    def _load_recent_logs(self) -> None:
        try:
            with self._connect_db() as conn:
                conn.row_factory = sqlite3.Row
                t_rows = conn.execute(
                    "SELECT * FROM agent_traces ORDER BY ts DESC LIMIT 200"
                ).fetchall()
                for r in reversed(t_rows):
                    self._traces.append(
                        AgentTraceEntry(
                            id=r["id"],
                            ts=datetime.fromisoformat(str(r["ts"]).replace("Z", "+00:00")),
                            agent_role=r["agent_role"],
                            kind=r["kind"],
                            title=r["title"],
                            detail=r["detail"] or "",
                            target_role=r["target_role"],
                            correlation_id=r["correlation_id"],
                        )
                    )
                m_rows = conn.execute(
                    "SELECT * FROM agent_messages ORDER BY ts DESC LIMIT 120"
                ).fetchall()
                for r in reversed(m_rows):
                    self._messages.append(
                        AgentMessageEntry(
                            id=r["id"],
                            ts=datetime.fromisoformat(str(r["ts"]).replace("Z", "+00:00")),
                            from_role=r["from_role"],
                            to_role=r["to_role"],
                            kind=r["kind"],
                            content=r["content"] or "",
                            correlation_id=r["correlation_id"],
                        )
                    )
        except Exception as e:
            logger.debug("Could not load historical swarm logs: %s", e)

    def log_trace(
        self,
        agent_role: str,
        kind: str,
        title: str,
        detail: str = "",
        *,
        target_role: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> AgentTraceEntry:
        """Records a live thought/tool/handoff/reply event for UI brain inspection + persists to DB."""
        entry = AgentTraceEntry(
            id=f"tr_{uuid4().hex[:8]}",
            agent_role=agent_role,
            kind=kind,
            title=str(title or "")[:120],
            detail=str(detail or "")[:600],
            target_role=target_role,
            correlation_id=correlation_id,
        )
        with self._lock:
            self._traces.append(entry)
            try:
                with self._connect_db() as conn:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO agent_traces
                        (id, ts, agent_role, kind, title, detail, target_role, correlation_id)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            entry.id,
                            entry.ts.isoformat(),
                            entry.agent_role,
                            entry.kind,
                            entry.title,
                            entry.detail,
                            entry.target_role,
                            entry.correlation_id,
                        ),
                    )
            except Exception as e:
                logger.debug("Could not persist agent trace: %s", e)
        return entry

    def send_agent_message(
        self,
        from_role: str,
        to_role: str,
        content: str,
        *,
        kind: str = "handoff",
        correlation_id: Optional[str] = None,
    ) -> AgentMessageEntry:
        """Structured agent-to-agent message bus (e.g. Supervisor <-> File Agent), persisted to DB."""
        msg = AgentMessageEntry(
            id=f"am_{uuid4().hex[:8]}",
            from_role=from_role,
            to_role=to_role,
            kind=kind,
            content=str(content or "")[:600],
            correlation_id=correlation_id,
        )
        with self._lock:
            self._messages.append(msg)
            try:
                with self._connect_db() as conn:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO agent_messages
                        (id, ts, from_role, to_role, kind, content, correlation_id)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            msg.id,
                            msg.ts.isoformat(),
                            msg.from_role,
                            msg.to_role,
                            msg.kind,
                            msg.content,
                            msg.correlation_id,
                        ),
                    )
            except Exception as e:
                logger.debug("Could not persist agent message: %s", e)
        from_lbl = _DEFAULT_WORKER_LABELS.get(from_role, from_role)
        to_lbl = _DEFAULT_WORKER_LABELS.get(to_role, to_role)
        trace_kind = "handoff" if kind in ("handoff", "question") else "reply"
        self.log_trace(
            from_role,
            trace_kind,
            f"{from_lbl} → {to_lbl} ({kind})",
            msg.content,
            target_role=to_role,
            correlation_id=correlation_id,
        )
        return msg

    def get_traces(self, limit: int = 80, role: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._traces)
        if role:
            items = [t for t in items if t.agent_role == role or t.target_role == role]
        return [t.model_dump(mode="json") for t in items[-limit:]][::-1]

    def get_messages(self, limit: int = 50, role: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._messages)
        if role:
            items = [m for m in items if m.from_role == role or m.to_role == role]
        return [m.model_dump(mode="json") for m in items[-limit:]][::-1]

    def push_gateway_event(
        self,
        event_type: GatewayEventType,
        payload: Dict[str, Any],
        device_id: Optional[str] = "windows",
    ) -> None:
        gateway_url = (settings.GATEWAY_URL or "").strip().rstrip("/")
        if not gateway_url:
            return

        def _post() -> None:
            try:
                with httpx.Client(verify=shared_ssl_context(), base_url=gateway_url, timeout=2.5) as client:
                    client.post(
                        "/api/v1/internal/events",
                        json={
                            "event_type": event_type.value,
                            "device_id": device_id,
                            "payload": payload,
                        },
                    )
            except Exception:
                pass

        threading.Thread(target=_post, daemon=True).start()

    def mark_worker_started(
        self,
        role: str,
        *,
        task_id: Optional[str] = None,
        task_title: Optional[str] = None,
    ) -> None:
        now = datetime.now(timezone.utc)
        with self._lock:
            cur = self._workers.get(role) or AgentWorkerStatus(
                role=role, label=_DEFAULT_WORKER_LABELS.get(role, role)
            )
            self._workers[role] = cur.model_copy(
                update={
                    "state": "working",
                    "current_task_id": task_id,
                    "current_task_title": task_title,
                    "updated_at": now,
                }
            )
            snapshot = self._workers[role].model_dump(mode="json")
        self.push_gateway_event(GatewayEventType.AGENT_PROGRESS, {"worker": snapshot})
        self.log_trace(role, "status", f"Started: {task_title or 'Task'}", f"task_id={task_id or 'inline'}")

    def is_working(self, role: str) -> bool:
        with self._lock:
            worker = self._workers.get(role)
        return bool(worker and worker.state == "working")

    def mark_worker_finished(
        self,
        role: str,
        *,
        summary: Optional[str] = None,
        failed: bool = False,
        awaiting_approval: bool = False,
    ) -> None:
        now = datetime.now(timezone.utc)
        with self._lock:
            cur = self._workers.get(role) or AgentWorkerStatus(
                role=role, label=_DEFAULT_WORKER_LABELS.get(role, role)
            )
            state = "waiting_approval" if awaiting_approval else "idle"
            self._workers[role] = cur.model_copy(
                update={
                    "state": state,
                    "current_task_id": None if not awaiting_approval else cur.current_task_id,
                    "current_task_title": None if not awaiting_approval else cur.current_task_title,
                    "completed_count": cur.completed_count + (0 if failed or awaiting_approval else 1),
                    "last_summary": (summary or cur.last_summary or "")[:220],
                    "updated_at": now,
                }
            )
            snapshot = self._workers[role].model_dump(mode="json")
        self.push_gateway_event(GatewayEventType.AGENT_COMPLETED, {"worker": snapshot})
        self.log_trace(
            role,
            "error" if failed else ("status" if awaiting_approval else "reply"),
            "Failed" if failed else ("Awaiting approval" if awaiting_approval else "Completed"),
            (summary or "")[:300],
        )

    def report_external_activity(
        self,
        role: str,
        *,
        state: str,
        task_id: Optional[str] = "idx_bg",
        task_title: Optional[str] = None,
        summary: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Records live heartbeats from background workers (e.g. Cold File Indexer on windows-agent)."""
        now = datetime.now(timezone.utc)
        norm_state = state if state in ("working", "idle", "waiting_approval") else "idle"
        with self._lock:
            if norm_state == "working":
                self._external_heartbeats[role] = {
                    "task_id": task_id or "idx_bg",
                    "task_title": (task_title or "Background activity")[:140],
                    "summary": (summary or "")[:220],
                    "updated_at": now,
                }
            else:
                self._external_heartbeats.pop(role, None)
                cur = self._workers.get(role) or AgentWorkerStatus(
                    role=role, label=_DEFAULT_WORKER_LABELS.get(role, role)
                )
                if summary:
                    self._workers[role] = cur.model_copy(
                        update={"last_summary": summary[:220], "updated_at": now}
                    )
            cur = self._workers.get(role) or AgentWorkerStatus(
                role=role, label=_DEFAULT_WORKER_LABELS.get(role, role)
            )
            snapshot = cur.model_dump(mode="json")
            if norm_state == "working":
                snapshot["state"] = "working"
                snapshot["current_task_id"] = task_id or "idx_bg"
                snapshot["current_task_title"] = (task_title or "Background activity")[:140]
                if summary:
                    snapshot["last_summary"] = summary[:220]
        if norm_state == "working":
            self.push_gateway_event(GatewayEventType.AGENT_PROGRESS, {"worker": snapshot})
            self.log_trace(
                role,
                "status",
                task_title or "Background activity",
                summary or "",
                correlation_id=task_id or "idx_bg",
            )
        return snapshot

    def list_status(self) -> Dict[str, Any]:
        """Merges live worker states with live pending/running task-service queue."""
        tasks: List[Dict[str, Any]] = []
        queued_by_role: Dict[str, int] = {}
        active_by_role: Dict[str, Dict[str, Any]] = {}
        task_service_reachable = False
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.TASK_SERVICE_URL, timeout=2.5) as client:
                r = client.get("/api/v1/tasks")
                if r.status_code == 200:
                    task_service_reachable = True
                    tasks = r.json().get("items", [])
        except Exception:
            tasks = []

        priority_weight = {"critical": 4, "high": 3, "normal": 2, "low": 1}
        queue_items: List[Dict[str, Any]] = []
        for t in tasks:
            st = str(t.get("status", "")).lower()
            role = str(t.get("agent_role") or "file_agent")
            if st in ("pending", "running", "awaiting_approval"):
                queue_items.append(t)
            if st == "pending":
                queued_by_role[role] = queued_by_role.get(role, 0) + 1
            elif st in ("running", "awaiting_approval") and role not in active_by_role:
                active_by_role[role] = t

        queue_items.sort(
            key=lambda x: (
                0 if x.get("status") == "running" else 1,
                -priority_weight.get(str(x.get("priority", "normal")).lower(), 2),
                str(x.get("created_at", "")),
            )
        )

        now_utc = datetime.now(timezone.utc)
        with self._lock:
            workers_out: List[Dict[str, Any]] = []
            for role, worker in self._workers.items():
                w = worker.model_copy()
                w.queued_count = queued_by_role.get(role, 0)
                ext = self._external_heartbeats.get(role)
                ext_fresh = bool(ext and (now_utc - ext["updated_at"]).total_seconds() < 25.0)
                if ext and not ext_fresh:
                    self._external_heartbeats.pop(role, None)

                cur_tid = str(w.current_task_id or "")
                is_internal_brain = cur_tid.startswith("brain_") and w.state == "working"

                if role in active_by_role:
                    act = active_by_role[role]
                    w.state = "waiting_approval" if act.get("status") == "awaiting_approval" else "working"
                    w.current_task_id = act.get("id")
                    w.current_task_title = act.get("title")
                elif is_internal_brain:
                    # Keep live internal LLM brain loops visible (not wiped by task-service reconciliation)
                    pass
                elif ext_fresh and ext is not None:
                    w.state = "working"
                    w.current_task_id = ext["task_id"]
                    w.current_task_title = ext["task_title"]
                    if ext.get("summary"):
                        w.last_summary = ext["summary"]
                elif task_service_reachable and role in ("file_agent", "desktop_agent") and w.state in ("working", "waiting_approval"):
                    # Reconcile stale worker state once task-service marks task completed/failed
                    w.state = "idle"
                    w.current_task_id = None
                    w.current_task_title = None
                    self._workers[role] = w
                workers_out.append(w.model_dump(mode="json"))

        return {
            "workers": workers_out,
            "queue": queue_items[:25],
            "total_queued": sum(queued_by_role.values()),
            "character": character_store.get().model_dump(mode="json"),
            "traces": self.get_traces(limit=120),
            "messages": self.get_messages(limit=50),
        }

    @staticmethod
    def split_subprompts(prompt: str, roles: List[str]) -> Dict[str, str]:
        """Splits a multi-intent sentence into targeted clauses per specialized worker role."""
        clauses = [
            c.strip()
            for c in re.split(r"(?:\band\b|\bthen\b|\balso\b|[,;])+", prompt, flags=re.IGNORECASE)
            if c.strip()
        ]
        role_to_intent = {
            "file_agent": IntentType.FILE_MANAGEMENT,
            "desktop_agent": IntentType.DESKTOP_AUTOMATION,
            "research_agent": IntentType.WEB_RESEARCH,
            "scheduler_agent": IntentType.REMINDER,
        }
        assigned: Dict[str, str] = {}
        for clause in clauses:
            d = system_one_classifier.classify(RouteRequest(prompt=clause))
            for role in roles:
                if role not in assigned and role_to_intent.get(role) == d.intent:
                    assigned[role] = clause
                    break
        for role in roles:
            if role not in assigned:
                assigned[role] = prompt
        return assigned

    def run_multi_agent(
        self,
        *,
        req: RouteRequest,
        decision: RouteDecision,
        single_dispatch_fn: Callable[[RouteRequest], Any],
    ) -> Dict[str, Any]:
        """Executes multiple worker agents concurrently and aggregates their reports."""
        roles = [r for r in decision.multi_agent_roles if r != "companion_chat"]
        if len(roles) <= 1:
            return {}

        parent_job_id = f"job_{uuid4().hex[:8]}"
        sub_prompts = self.split_subprompts(req.prompt, roles)

        def _exec_one(role: str) -> Dict[str, Any]:
            sub_prompt = sub_prompts.get(role, req.prompt)
            self.mark_worker_started(role, task_id=parent_job_id, task_title=sub_prompt[:70])
            try:
                sub_req = req.model_copy(update={"prompt": sub_prompt})
                res = single_dispatch_fn(sub_req)
                msg = getattr(res, "message", "") or ""
                task_obj = getattr(res, "task", None)
                self.mark_worker_finished(role, summary=msg)
                return {
                    "role": role,
                    "label": _DEFAULT_WORKER_LABELS.get(role, role),
                    "message": msg,
                    "task": task_obj,
                }
            except Exception as e:
                self.mark_worker_finished(role, summary=str(e), failed=True)
                return {
                    "role": role,
                    "label": _DEFAULT_WORKER_LABELS.get(role, role),
                    "message": f"Failed: {e}",
                    "task": None,
                }

        futures = [self._pool.submit(in_this_job(_exec_one), role) for role in roles]
        results = [f.result() for f in futures]
        lines = [f"**{r['label']}**: {r['message']}" for r in results if r.get("message")]
        primary_task = next((r["task"] for r in results if r.get("task") is not None), None)
        return {
            "parent_job_id": parent_job_id,
            "combined_message": "\n\n".join(lines) if lines else "All parallel agent tasks completed.",
            "primary_task": primary_task,
            "results": results,
        }


character_store = CharacterProfileStore()
agent_orchestrator = AgentOrchestrator()
