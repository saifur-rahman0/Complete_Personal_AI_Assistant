from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4
import httpx

from contracts.tasks.models import AgentRole
from decision_router.agents.orchestrator import agent_orchestrator, character_store
from decision_router.classifiers.llm_extractor import format_local_datetime_context, llm_extractor
from decision_router.config import settings

logger = logging.getLogger("decision_router.supervisor")

_SUPERVISOR_TOOLS: List[Dict[str, Any]] = [
    {
        "functionDeclarations": [
            {
                "name": "get_system_overview",
                "description": (
                    "Get a unified snapshot across ALL system services & databases: "
                    "multi-agent swarm worker status, Cold File Indexer stats (files/chunks/vectors/pending/drives), "
                    "active tasks & pending approvals, reminders, memory counts, paired devices, and latest PC activity."
                ),
                "parameters": {"type": "OBJECT", "properties": {}},
            },
            {
                "name": "query_file_index_stats",
                "description": "Read live Cold File Indexer DB stats (total files, chunks, vectors, pending queue, drives, paused flag, include/exclude paths).",
                "parameters": {"type": "OBJECT", "properties": {}},
            },
            {
                "name": "search_file_index",
                "description": "Query the indexed files & document chunks database directly for verification or oversight.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "query": {"type": "STRING"},
                        "drive_letter": {"type": "STRING"},
                        "folder_hint": {"type": "STRING"},
                        "limit": {"type": "INTEGER"},
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "query_memories",
                "description": "Read or semantically recall items from the Cognitive Memory DB (working, short_term, long_term, archival).",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "query": {"type": "STRING", "description": "Optional search query; omit to list recent memories."},
                        "limit": {"type": "INTEGER"},
                    },
                },
            },
            {
                "name": "query_reminders",
                "description": "Read all scheduled, due, and dismissed reminders from the Reminders DB.",
                "parameters": {"type": "OBJECT", "properties": {}},
            },
            {
                "name": "query_tasks_and_approvals",
                "description": "Inspect live tasks and pending user approvals from task-service DB.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "status": {"type": "STRING", "description": "Optional filter: pending, running, completed, failed, awaiting_approval."},
                    },
                },
            },
            {
                "name": "query_recent_chats",
                "description": "Read recent persisted conversation messages from the Gateway chat history DB.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {"limit": {"type": "INTEGER"}},
                },
            },
            {
                "name": "delegate_to_file_agent",
                "description": "Delegate a file/folder/media/content investigation to the autonomous File Agent brain and inspect its verified result.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "prompt": {"type": "STRING", "description": "Exact question or goal for the File Agent brain."},
                        "drive_letter": {"type": "STRING"},
                        "folder_hint": {"type": "STRING"},
                    },
                    "required": ["prompt"],
                },
            },
        ]
    }
]

_SUPERVISOR_SYSTEM_PROMPT = """You are the Main Agent (Supervisor) living inside the user's PC.
You have unified oversight access across ALL system databases & services (strictly through their documented APIs):
- File Index DB (indexed files, chunks, vectors, pending queue, drives)
- Cognitive Memory DB (working, short-term, long-term, archival)
- Reminders DB
- Task & Approval Queue DB
- Chat History DB
- Live Workstation Telemetry, Paired Devices & Multi-Agent Swarm Status

Your responsibilities:
1. Check REAL live data using tools before answering status, database, or agent-health questions. Never guess counts or claim something failed/succeeded without inspecting.
2. When monitoring specialist agents (like File Agent), verify their results against the database/task state.
3. If the user writes in Bangla or Banglish, reply warmly and clearly in natural Bangla/Banglish; if English, reply in warm natural English.
4. Keep answers clear, concise, and grounded strictly in observed tool results.
5. Never suggest running raw shell commands or bypassing user approvals for destructive actions."""


class SystemAccessHub:
    """
    Unified, API-backed read/inspection hub giving the Main Agent (Supervisor)
    visibility across every owning microservice's database without violating
    AGENTS.md data-ownership boundaries.
    """

    def __init__(
        self,
        *,
        automation_url: Optional[str] = None,
        task_url: Optional[str] = None,
        gateway_url: Optional[str] = None,
    ) -> None:
        self._automation_url = (automation_url or settings.AUTOMATION_SERVICE_URL).rstrip("/")
        self._task_url = (task_url or settings.TASK_SERVICE_URL).rstrip("/")
        self._gateway_url = (gateway_url or settings.GATEWAY_URL).rstrip("/")

    def _safe_get(self, base_url: str, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        try:
            with httpx.Client(base_url=base_url, timeout=3.0) as client:
                r = client.get(path, params=params)
                if r.status_code == 200:
                    return r.json()
                return {"error": f"HTTP {r.status_code}"}
        except Exception as e:
            return {"error": str(e)}

    def _safe_post(self, base_url: str, path: str, body: Dict[str, Any]) -> Any:
        try:
            with httpx.Client(base_url=base_url, timeout=4.0) as client:
                r = client.post(path, json=body)
                if r.status_code == 200:
                    return r.json()
                return {"error": f"HTTP {r.status_code}"}
        except Exception as e:
            return {"error": str(e)}

    def get_file_index_stats(self) -> Dict[str, Any]:
        res = self._safe_get(self._automation_url, "/api/v1/files/index/stats")
        return res if isinstance(res, dict) else {"raw": res}

    def search_file_index(
        self,
        query: str,
        *,
        drive_letter: Optional[str] = None,
        folder_hint: Optional[str] = None,
        limit: int = 8,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"query": query, "limit": max(1, min(limit, 20))}
        if drive_letter:
            payload["drive_letter"] = drive_letter.upper()[:1]
        if folder_hint:
            payload["folder_hint"] = folder_hint
        res = self._safe_post(self._automation_url, "/api/v1/files/search", payload)
        return res if isinstance(res, dict) else {"results": []}

    def query_memories(self, query: Optional[str] = None, limit: int = 12) -> Dict[str, Any]:
        if query and query.strip():
            res = self._safe_post(
                self._automation_url,
                "/api/v1/memory/recall",
                {"query": query.strip(), "top_k": max(1, min(limit, 25))},
            )
            return res if isinstance(res, dict) else {"raw": res}
        res = self._safe_get(self._automation_url, "/api/v1/memory", params={"include_archived": "true"})
        if isinstance(res, list):
            return {"total": len(res), "items": res[:limit]}
        if isinstance(res, dict) and isinstance(res.get("items"), list):
            return {"total": len(res["items"]), "items": res["items"][:limit]}
        return res if isinstance(res, dict) else {"raw": res}

    def query_reminders(self) -> Dict[str, Any]:
        res = self._safe_get(self._automation_url, "/api/v1/reminders")
        if isinstance(res, list):
            return {"total": len(res), "items": res[:20]}
        if isinstance(res, dict) and isinstance(res.get("items"), list):
            return {"total": len(res["items"]), "items": res["items"][:20]}
        return res if isinstance(res, dict) else {"raw": res}

    def query_tasks_and_approvals(self, status: Optional[str] = None) -> Dict[str, Any]:
        t_params = {"status": status} if status else None
        tasks_raw = self._safe_get(self._task_url, "/api/v1/tasks", params=t_params)
        approvals_raw = self._safe_get(self._task_url, "/api/v1/approvals", params={"status": "pending"})
        tasks = tasks_raw.get("items", []) if isinstance(tasks_raw, dict) else (tasks_raw if isinstance(tasks_raw, list) else [])
        approvals = approvals_raw.get("items", []) if isinstance(approvals_raw, dict) else (approvals_raw if isinstance(approvals_raw, list) else [])
        return {
            "tasks_total": len(tasks),
            "tasks_recent": [
                {
                    "id": t.get("id"),
                    "title": t.get("title"),
                    "status": t.get("status"),
                    "priority": t.get("priority"),
                    "agent_role": t.get("agent_role"),
                    "result_summary": t.get("result_summary"),
                    "error_message": t.get("error_message"),
                }
                for t in tasks[:12]
                if isinstance(t, dict)
            ],
            "pending_approvals_count": len(approvals),
            "pending_approvals": approvals[:8],
        }

    def query_recent_chats(self, limit: int = 12) -> Dict[str, Any]:
        res = self._safe_get(self._gateway_url, "/api/v1/chats", params={"limit": max(1, min(limit, 30))})
        if isinstance(res, list):
            return {
                "total_returned": len(res),
                "messages": [
                    {"role": m.get("role"), "text": str(m.get("text") or "")[:200], "created_at": m.get("created_at")}
                    for m in res[-limit:]
                    if isinstance(m, dict)
                ],
            }
        return res if isinstance(res, dict) else {"raw": res}

    def get_system_overview(self) -> Dict[str, Any]:
        swarm = agent_orchestrator.list_status()
        idx = self.get_file_index_stats()
        mem = self.query_memories(limit=5)
        rem = self.query_reminders()
        tq = self.query_tasks_and_approvals()
        activity = self._safe_get(self._gateway_url, "/api/v1/activity/latest")
        devices = self._safe_get(self._gateway_url, "/api/v1/devices/paired")
        return {
            "local_time": format_local_datetime_context(),
            "swarm_workers": [
                {
                    "role": w.get("role"),
                    "label": w.get("label"),
                    "state": w.get("state"),
                    "current_task_title": w.get("current_task_title"),
                    "queued_count": w.get("queued_count"),
                    "completed_count": w.get("completed_count"),
                    "last_summary": w.get("last_summary"),
                }
                for w in swarm.get("workers", [])
            ],
            "total_queued_tasks": swarm.get("total_queued", 0),
            "file_index": idx,
            "memories_count": mem.get("total", len(mem.get("items", [])) if isinstance(mem.get("items"), list) else 0),
            "reminders_count": rem.get("total", len(rem.get("items", [])) if isinstance(rem.get("items"), list) else 0),
            "tasks_and_approvals": tq,
            "latest_activity": activity,
            "paired_devices": devices if isinstance(devices, list) else (devices.get("items", []) if isinstance(devices, dict) else []),
        }


class SupervisorBrain:
    """
    Main Agent / Supervisor reasoning brain:
    - Holds unified read/inspection access to every service database via SystemAccessHub.
    - Answers live oversight, system health, and cross-database questions via a bounded Gemini ReAct loop.
    - Supervises & verifies specialist worker results before they are reported back to the user.
    """

    MAX_STEPS = 4

    def __init__(
        self,
        hub: Optional[SystemAccessHub] = None,
        tool_step_fn: Optional[Callable[..., Optional[Dict[str, Any]]]] = None,
        file_delegate_fn: Optional[Callable[..., Dict[str, Any]]] = None,
    ) -> None:
        self.hub = hub or SystemAccessHub()
        self._tool_step_fn = tool_step_fn
        self._file_delegate_fn = file_delegate_fn

    def _run_step(self, system_prompt: str, contents: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if self._tool_step_fn is not None:
            return self._tool_step_fn(system_prompt=system_prompt, contents=contents, tools=_SUPERVISOR_TOOLS)
        return llm_extractor.run_tool_step(
            system_prompt=system_prompt,
            contents=contents,
            tools=_SUPERVISOR_TOOLS,
            temperature=0.2,
            max_output_tokens=700,
            timeout=10.0,
        )

    def _execute_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if name == "get_system_overview":
            return self.hub.get_system_overview()
        if name == "query_file_index_stats":
            return self.hub.get_file_index_stats()
        if name == "search_file_index":
            return self.hub.search_file_index(
                str(args.get("query") or ""),
                drive_letter=args.get("drive_letter"),
                folder_hint=args.get("folder_hint"),
                limit=int(args.get("limit") or 8),
            )
        if name == "query_memories":
            return self.hub.query_memories(
                query=args.get("query"),
                limit=int(args.get("limit") or 12),
            )
        if name == "query_reminders":
            return self.hub.query_reminders()
        if name == "query_tasks_and_approvals":
            return self.hub.query_tasks_and_approvals(status=args.get("status"))
        if name == "query_recent_chats":
            return self.hub.query_recent_chats(limit=int(args.get("limit") or 12))
        if name == "delegate_to_file_agent":
            if self._file_delegate_fn is not None:
                return self._file_delegate_fn(
                    prompt=str(args.get("prompt") or ""),
                    drive_letter=args.get("drive_letter"),
                    folder_hint=args.get("folder_hint"),
                )
            from decision_router.agents.file_agent import autonomous_file_agent

            return autonomous_file_agent.resolve_file_query(
                prompt=str(args.get("prompt") or ""),
                query=str(args.get("prompt") or ""),
                drive_letter=args.get("drive_letter"),
                folder_hint=args.get("folder_hint"),
            )
        return {"error": f"Unknown supervisor tool: {name}"}

    def answer_oversight_query(
        self,
        prompt: str,
        *,
        history: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Runs a bounded Supervisor ReAct loop over all system DBs & agent statuses."""
        job_id = f"brain_sup_{uuid4().hex[:8]}"
        agent_orchestrator.mark_worker_started(
            AgentRole.SUPERVISOR.value,
            task_id=job_id,
            task_title=f"Supervising: {prompt[:48]}",
        )
        try:
            profile = character_store.get()
            sys_prompt = (
                f"{_SUPERVISOR_SYSTEM_PROMPT}\n"
                f"Companion identity: {profile.name} (mood: {profile.mood.value}).\n"
                f"Current Local Date & Time: {format_local_datetime_context()}."
            )
            contents: List[Dict[str, Any]] = []
            if history:
                for h in history[-4:]:
                    if h.get("text"):
                        contents.append({
                            "role": "user" if h.get("role") == "user" else "model",
                            "parts": [{"text": str(h["text"])[:280]}],
                        })
            contents.append({"role": "user", "parts": [{"text": prompt}]})

            steps = 0
            final_text = ""
            while steps < self.MAX_STEPS:
                steps += 1
                step_res = self._run_step(sys_prompt, contents)
                if not step_res:
                    break
                calls = step_res.get("tool_calls") or []
                if step_res.get("content"):
                    contents.append(step_res["content"])
                if not calls:
                    final_text = str(step_res.get("text") or "").strip()
                    break

                fn_parts: List[Dict[str, Any]] = []
                for call in calls[:5]:
                    cname = str(call.get("name") or "")
                    cargs = call.get("args") or {}
                    out = self._execute_tool(cname, cargs)
                    fn_parts.append({
                        "functionResponse": {
                            "name": cname,
                            "response": {"result": json.loads(json.dumps(out, default=str))},
                        }
                    })
                contents.append({"role": "user", "parts": fn_parts})

            if not final_text:
                # Deterministic offline overview fallback
                ov = self.hub.get_system_overview()
                workers = ov.get("swarm_workers", [])
                active = [f"{w['label']} ({w.get('current_task_title') or 'active'})" for w in workers if w.get("state") == "working"]
                idx = ov.get("file_index") or {}
                tq = ov.get("tasks_and_approvals") or {}
                final_text = (
                    f"**Active Agents:** {', '.join(active) if active else 'None right now (all idle)'}\n"
                    f"• **Cold File Index:** {idx.get('total_files', 0)} files, {idx.get('total_chunks', 0)} chunks, "
                    f"{idx.get('cloud_embedded_chunks', 0)} vectors, {idx.get('pending_cloud_chunks', 0)} pending "
                    f"(Drives: {', '.join(idx.get('drives', [])) or 'none'})\n"
                    f"• **Tasks & Approvals:** {tq.get('tasks_total', 0)} recent tasks, "
                    f"{tq.get('pending_approvals_count', 0)} pending approvals\n"
                    f"• **Memories:** {ov.get('memories_count', 0)} | **Reminders:** {ov.get('reminders_count', 0)}"
                )

            agent_orchestrator.mark_worker_finished(
                AgentRole.SUPERVISOR.value,
                summary=final_text[:160],
            )
            return {"message": final_text, "steps_used": steps, "source": "supervisor_brain"}
        except Exception as e:
            agent_orchestrator.mark_worker_finished(
                AgentRole.SUPERVISOR.value,
                summary=str(e),
                failed=True,
            )
            return {"message": f"Supervisor oversight check hit an error: {e}", "steps_used": 0, "source": "error"}

    def verify_worker_outcome(
        self,
        *,
        prompt: str,
        worker_role: str,
        worker_message: str,
        task_status: Optional[str] = None,
    ) -> str:
        """
        Lightweight Main Agent supervision check: when a specialist agent fails or misses,
        cross-checks live DB state (file index stats, pending approvals, tasks) and appends
        factual oversight notes without slowing down healthy responses.
        """
        low_msg = (worker_message or "").lower()
        needs_check = (
            task_status == "failed"
            or any(k in low_msg for k in ("action failed:", "could not find", "didn't find", "no matching files", "unreachable", "error"))
        )
        if not needs_check:
            return worker_message

        notes: List[str] = []
        if worker_role == AgentRole.FILE_AGENT.value:
            idx = self.hub.get_file_index_stats()
            if isinstance(idx, dict) and "error" not in idx:
                drives = ", ".join(idx.get("drives") or []) or "none yet"
                paused = " (currently paused)" if idx.get("paused") else ""
                notes.append(
                    f"Supervisor check: File Index has **{idx.get('total_files', 0)}** files across drives `{drives}`{paused}, "
                    f"with **{idx.get('pending_cloud_chunks', 0)}** chunks awaiting cloud vectors."
                )
        else:
            tq = self.hub.query_tasks_and_approvals()
            if isinstance(tq, dict) and tq.get("pending_approvals_count", 0) > 0:
                notes.append(
                    f"Supervisor check: There are **{tq['pending_approvals_count']}** pending approval(s) in Workspaces & Tasks."
                )

        if not notes:
            return worker_message
        return f"{worker_message}\n\n" + "\n".join(notes)


supervisor_brain = SupervisorBrain()
