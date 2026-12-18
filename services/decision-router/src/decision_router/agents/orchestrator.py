from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
import threading
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4
import httpx

from contracts.companion import (
    AgentWorkerStatus,
    CharacterMood,
    CharacterProfile,
)
from contracts.gateway.models import GatewayEventType
from contracts.router.models import IntentType, RouteDecision, RouteRequest
from contracts.tasks.models import AgentRole, TaskPriority
from decision_router.classifiers.system_one import system_one_classifier
from decision_router.config import settings

logger = logging.getLogger("decision_router.agents")


class CharacterProfileStore:
    """Persists the in-PC emotional companion's personality, mood, and awareness toggles."""

    def __init__(self, path: Optional[Path] = None) -> None:
        service_root = Path(__file__).resolve().parent.parent.parent.parent
        self._path = path or (service_root / "data" / "character_profile.json")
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


_DEFAULT_WORKER_LABELS: Dict[str, str] = {
    AgentRole.SUPERVISOR.value: "Supervisor (Decision 2)",
    AgentRole.FILE_AGENT.value: "File & Workspace Agent",
    AgentRole.DESKTOP_AGENT.value: "Desktop & Telemetry Agent",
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

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="jarvis-agent")
        self._workers: Dict[str, AgentWorkerStatus] = {
            role: AgentWorkerStatus(role=role, label=label)
            for role, label in _DEFAULT_WORKER_LABELS.items()
        }
        self._external_heartbeats: Dict[str, Dict[str, Any]] = {}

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
                with httpx.Client(base_url=gateway_url, timeout=2.5) as client:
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
                    "completed_count": cur.completed_count + (0 if failed or awaiting_approval else 1),
                    "last_summary": (summary or cur.last_summary or "")[:220],
                    "updated_at": now,
                }
            )
            snapshot = self._workers[role].model_dump(mode="json")
        self.push_gateway_event(GatewayEventType.AGENT_COMPLETED, {"worker": snapshot})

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
        return snapshot

    def list_status(self) -> Dict[str, Any]:
        """Merges live worker states with live pending/running task-service queue."""
        tasks: List[Dict[str, Any]] = []
        queued_by_role: Dict[str, int] = {}
        active_by_role: Dict[str, Dict[str, Any]] = {}
        task_service_reachable = False
        try:
            with httpx.Client(base_url=settings.TASK_SERVICE_URL, timeout=2.5) as client:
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

        futures = [self._pool.submit(_exec_one, role) for role in roles]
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
