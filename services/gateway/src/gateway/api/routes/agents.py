import logging
from typing import Any, Dict, Optional
from fastapi import APIRouter, HTTPException, Request, status
import httpx
from core_security.http_tls import shared_ssl_context
from pydantic import BaseModel, Field, ValidationError

from contracts.companion import DeviceActivitySnapshot
from contracts.gateway.models import GatewayEventType
from contracts.visuals import Visual
from gateway.api.routes.reminders import _forward, _safe_id
from gateway.chat_store import chat_store
from gateway.config import settings
from gateway.proxy import proxy_request
from gateway.sync import sync_engine
from gateway.visual_store import visual_store

logger = logging.getLogger("gateway.api.agents")
router = APIRouter(prefix="/api/v1", tags=["agents"])

_LATEST_ACTIVITY: Optional[Dict[str, Any]] = None


class InternalEventRequest(BaseModel):
    event_type: GatewayEventType
    device_id: Optional[str] = "windows"
    payload: Dict[str, Any] = Field(default_factory=dict)


def _is_raw_json_blob(text: str) -> bool:
    s = (text or "").strip()
    return (s.startswith("{") and s.endswith("}")) or (s.startswith("[") and s.endswith("]"))


@router.post("/internal/events", summary="Internal microservice event ingestion pushing to WebSocket/SSE")
async def ingest_internal_event(req: InternalEventRequest):
    # Persist proactive check-ins and background multi-agent completion reports to chat history
    if req.event_type == GatewayEventType.PROACTIVE_CHECKIN:
        msg = str(req.payload.get("message") or "").strip()
        if msg and not req.payload.get("in_live_session"):
            chat_store.add_message(role="assistant", text=msg, device="assistant")
    elif req.event_type == GatewayEventType.AGENT_COMPLETED:
        msg = str(req.payload.get("message") or "").strip()
        if msg and req.payload.get("job_id") and not _is_raw_json_blob(msg):
            chat_store.add_message(role="assistant", text=msg, device="assistant")
        task_obj = req.payload.get("task")
        if isinstance(task_obj, dict):
            chat_store.apply_task_outcomes([task_obj])
    elif req.event_type == GatewayEventType.VISUAL_CREATED:
        try:
            visual = Visual.model_validate(req.payload.get("visual"))
        except ValidationError as e:
            # Pydantic's own text would repeat the drawing's content, so only the number of problems is returned.
            raise HTTPException(status_code=422, detail=f"Invalid visual: {e.error_count()} problem(s)")
        visual_store.add(visual)

    ev = sync_engine.record_event(
        event_type=req.event_type,
        payload=req.payload,
        device_id=req.device_id,
    )
    return {"recorded": ev.event_id, "event_type": ev.event_type.value}


@router.get("/agents/status", summary="Get live multi-agent worker states and priority queue")
async def get_agents_status():
    try:
        resp = await proxy_request(settings.ROUTER_SERVICE_URL, "GET", "/api/v1/router/agents/status", timeout=6.0)
        resp.raise_for_status()
        data = resp.json()
        data["activity"] = _LATEST_ACTIVITY
        return data
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.post("/agents/dispatch-async", summary="Dispatch multi-agent work into background priority queue")
async def dispatch_agents_async(request: Request):
    body = await request.json()
    prompt = str(body.get("prompt") or "").strip()
    device_id = request.headers.get("X-Device-Id") or body.get("device_context") or "windows"
    if prompt:
        chat_store.add_message(role="user", text=prompt, device=device_id)
    try:
        async with httpx.AsyncClient(verify=shared_ssl_context(), base_url=settings.ROUTER_SERVICE_URL, timeout=8.0) as client:
            resp = await client.post("/api/v1/router/agents/dispatch-async", json=body)
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.get("/character", summary="Get persistent living character profile")
async def get_character():
    try:
        async with httpx.AsyncClient(verify=shared_ssl_context(), base_url=settings.ROUTER_SERVICE_URL, timeout=5.0) as client:
            resp = await client.get("/api/v1/router/character")
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.patch("/character", summary="Update living character mood, personality, or awareness switches")
async def patch_character(request: Request):
    body = await request.json()
    try:
        async with httpx.AsyncClient(verify=shared_ssl_context(), base_url=settings.ROUTER_SERVICE_URL, timeout=5.0) as client:
            resp = await client.patch("/api/v1/router/character", json=body)
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.post("/proactive/evaluate", summary="Evaluate a proactive companion check-in on device condition")
async def proactive_evaluate(request: Request):
    body = await request.json()
    try:
        async with httpx.AsyncClient(verify=shared_ssl_context(), base_url=settings.ROUTER_SERVICE_URL, timeout=10.0) as client:
            resp = await client.post("/api/v1/router/proactive/evaluate", json=body)
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.post("/activity/snapshot", summary="Record latest local device activity snapshot from workstation agent")
async def record_activity_snapshot(snap: DeviceActivitySnapshot):
    global _LATEST_ACTIVITY
    _LATEST_ACTIVITY = snap.model_dump(mode="json")
    sync_engine.record_event(
        event_type=GatewayEventType.TELEMETRY_UPDATED,
        payload={"activity": _LATEST_ACTIVITY},
        device_id=snap.device_id,
    )
    return {"status": "ok"}


@router.get("/activity/latest", summary="Get latest workstation activity snapshot")
async def get_latest_activity():
    return _LATEST_ACTIVITY or {}


async def _proxy_automation(method: str, path: str, json_body: Any = None) -> Any:
    try:
        resp = await proxy_request(
            settings.AUTOMATION_SERVICE_URL,
            method,
            path,
            json_body=json_body,
            timeout=10.0,
        )
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.get("/files/index/stats", summary="Get background cold file indexer stats and drive preferences")
async def get_file_index_stats():
    return await _proxy_automation("GET", "/api/v1/files/index/stats")


@router.patch("/files/index/config", summary="Pause, resume, trigger rescan, or update included/excluded drives")
async def patch_file_index_config(req: Request):
    body = await req.json()
    return await _proxy_automation("PATCH", "/api/v1/files/index/config", json_body=body)


@router.post("/files/search", summary="Hybrid search across indexed files and extracted document chunks")
async def search_file_index(req: Request):
    body = await req.json()
    return await _proxy_automation("POST", "/api/v1/files/search", json_body=body)


@router.get("/files/index/browse", summary="Browse indexed files by drive, media kind, or search query")
async def browse_file_index(
    drive_letter: str = "",
    media_kind: str = "all",
    query: str = "",
    limit: int = 80,
    offset: int = 0,
):
    from urllib.parse import urlencode

    qs = urlencode({
        "drive_letter": drive_letter,
        "media_kind": media_kind,
        "query": query,
        "limit": limit,
        "offset": offset,
    })
    return await _proxy_automation("GET", f"/api/v1/files/index/browse?{qs}")


@router.get("/files/index/chunks/{file_id}", summary="Fetch extracted text chunks for an indexed file")
async def get_file_index_chunks(file_id: str):
    return await _proxy_automation("GET", f"/api/v1/files/index/chunks/{file_id}")


async def _proxy_router_get(path: str) -> Any:
    try:
        resp = await proxy_request(settings.ROUTER_SERVICE_URL, "GET", path, timeout=6.0)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.get("/skills", summary="List discovered agentskills.io skills via decision-router")
async def list_skills_proxy():
    return await _proxy_router_get("/api/v1/router/skills")


@router.post("/skills", summary="Add a skill", status_code=status.HTTP_201_CREATED)
async def create_skill_proxy(request: Request):
    return await _forward(request, "router/skills", settings.ROUTER_SERVICE_URL)


@router.api_route("/skills/{skill_name}", methods=["GET", "PATCH", "DELETE"], summary="Read, change or remove one skill")
async def one_skill_proxy(skill_name: str, request: Request):
    return await _forward(request, f"router/skills/{_safe_id(skill_name)}", settings.ROUTER_SERVICE_URL)


@router.post("/skills/{skill_name}/undo", summary="Take the last change or removal of a skill back")
async def undo_skill_proxy(skill_name: str, request: Request):
    return await _forward(request, f"router/skills/{_safe_id(skill_name)}/undo", settings.ROUTER_SERVICE_URL)


@router.get("/engines/status", summary="HybridModelRouter health & telemetry summary")
async def get_engines_status_proxy():
    return await _proxy_router_get("/api/v1/router/engines/status")


@router.get("/monitor/status", summary="Continuous monitor operative status and rolling summary")
async def get_monitor_status_proxy():
    return await _proxy_router_get("/api/v1/router/monitor/status")


@router.get("/jobs", summary="List persistent cron jobs from automation-service")
async def list_cron_jobs_proxy():
    return await _proxy_automation("GET", "/api/v1/jobs")


@router.post("/jobs", summary="Create a persistent cron job in automation-service")
async def create_cron_job_proxy(req: Request):
    body = await req.json()
    return await _proxy_automation("POST", "/api/v1/jobs", json_body=body)


@router.delete("/jobs/{job_id}", summary="Delete a cron job in automation-service")
async def delete_cron_job_proxy(job_id: str):
    try:
        async with httpx.AsyncClient(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=8.0) as client:
            resp = await client.delete(f"/api/v1/jobs/{job_id}")
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.get("/plugins", summary="Discover installed sandboxed plugin manifests (metadata only)")
async def list_plugin_manifests():
    """
    Reads safe metadata manifests from `agents/windows-agent/plugins/` (if present)
    without importing arbitrary plugin code inside the Gateway process.
    """
    from pathlib import Path
    import json

    repo_root = Path(__file__).resolve().parents[6]
    plugins_dir = repo_root / "agents" / "windows-agent" / "plugins"
    items: list[dict[str, Any]] = []
    if plugins_dir.is_dir():
        for entry in sorted(plugins_dir.iterdir()):
            if entry.is_dir():
                manifest = entry / "plugin.json"
                if manifest.is_file():
                    try:
                        data = json.loads(manifest.read_text(encoding="utf-8"))
                        if isinstance(data, dict):
                            items.append({
                                "name": str(data.get("name") or entry.name),
                                "version": str(data.get("version") or "0.1.0"),
                                "description": str(data.get("description") or ""),
                                "permissions": data.get("permissions") or [],
                                "timeout_s": data.get("timeout_s", 5.0),
                                "source": entry.name,
                            })
                    except Exception:
                        items.append({
                            "name": entry.name,
                            "version": "unknown",
                            "description": "Invalid plugin.json manifest",
                            "permissions": [],
                            "source": entry.name,
                        })
            elif entry.suffix == ".py" and not entry.name.startswith("_"):
                items.append({
                    "name": entry.stem,
                    "version": "script",
                    "description": "Single-file sandboxed plugin",
                    "permissions": [],
                    "source": entry.name,
                })
    return {"items": items, "total": len(items)}


@router.get("/undo/history", summary="List recent reversible file actions from task-service")
async def get_undo_history():
    """API-only view over task-service reversible file tasks (never reads agent SQLite directly)."""
    reversible = {"move_file", "rename_file", "organize_folder", "create_folder", "undo_last"}
    try:
        async with httpx.AsyncClient(verify=shared_ssl_context(), base_url=settings.TASK_SERVICE_URL, timeout=6.0) as client:
            resp = await client.get("/api/v1/tasks")
            resp.raise_for_status()
            data = resp.json()
            tasks = data.get("items", data) if isinstance(data, dict) else data
            items = [
                {
                    "id": t.get("id"),
                    "title": t.get("title"),
                    "action": (t.get("payload") or {}).get("action"),
                    "status": t.get("status"),
                    "result_summary": t.get("result_summary"),
                    "created_at": t.get("created_at"),
                }
                for t in (tasks if isinstance(tasks, list) else [])
                if (t.get("payload") or {}).get("action") in reversible
            ]
            return {"items": items[:25], "total": len(items)}
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.post("/undo/last", summary="Dispatch an undo_last task to the Windows Agent via task-service")
async def trigger_undo_last():
    try:
        async with httpx.AsyncClient(verify=shared_ssl_context(), base_url=settings.TASK_SERVICE_URL, timeout=6.0) as client:
            resp = await client.post(
                "/api/v1/tasks",
                json={
                    "title": "Undo last reversible action",
                    "description": "Triggered from Undo UI",
                    "target_device": "windows",
                    "priority": "high",
                    "payload": {"action": "undo_last"},
                },
            )
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))

