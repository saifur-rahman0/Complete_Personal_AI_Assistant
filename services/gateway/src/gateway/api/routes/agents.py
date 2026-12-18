import logging
from typing import Any, Dict, Optional
from fastapi import APIRouter, HTTPException, Request, status
import httpx
from pydantic import BaseModel, Field

from contracts.companion import DeviceActivitySnapshot
from contracts.gateway.models import GatewayEventType
from gateway.chat_store import chat_store
from gateway.config import settings
from gateway.sync import sync_engine

logger = logging.getLogger("gateway.api.agents")
router = APIRouter(prefix="/api/v1", tags=["agents"])

_LATEST_ACTIVITY: Optional[Dict[str, Any]] = None


class InternalEventRequest(BaseModel):
    event_type: GatewayEventType
    device_id: Optional[str] = "windows"
    payload: Dict[str, Any] = Field(default_factory=dict)


@router.post("/internal/events", summary="Internal microservice event ingestion pushing to WebSocket/SSE")
async def ingest_internal_event(req: InternalEventRequest):
    # Persist proactive check-ins and background multi-agent completion reports to chat history
    if req.event_type == GatewayEventType.PROACTIVE_CHECKIN:
        msg = str(req.payload.get("message") or "").strip()
        if msg:
            chat_store.add_message(role="assistant", text=msg, device="assistant")
    elif req.event_type == GatewayEventType.AGENT_COMPLETED:
        msg = str(req.payload.get("message") or "").strip()
        if msg and req.payload.get("job_id"):
            chat_store.add_message(role="assistant", text=msg, device="assistant")
        task_obj = req.payload.get("task")
        if isinstance(task_obj, dict):
            tid = str(task_obj.get("id") or "").strip()
            tsum = str(task_obj.get("result_summary") or "").strip()
            if tid and tsum and str(task_obj.get("status", "")).lower() == "completed":
                chat_store.update_task_message(tid, tsum)

    ev = sync_engine.record_event(
        event_type=req.event_type,
        payload=req.payload,
        device_id=req.device_id,
    )
    return {"recorded": ev.event_id, "event_type": ev.event_type.value}


@router.get("/agents/status", summary="Get live multi-agent worker states and priority queue")
async def get_agents_status():
    try:
        async with httpx.AsyncClient(base_url=settings.ROUTER_SERVICE_URL, timeout=6.0) as client:
            resp = await client.get("/api/v1/router/agents/status")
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
        async with httpx.AsyncClient(base_url=settings.ROUTER_SERVICE_URL, timeout=8.0) as client:
            resp = await client.post("/api/v1/router/agents/dispatch-async", json=body)
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.get("/character", summary="Get persistent living character profile")
async def get_character():
    try:
        async with httpx.AsyncClient(base_url=settings.ROUTER_SERVICE_URL, timeout=5.0) as client:
            resp = await client.get("/api/v1/router/character")
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.patch("/character", summary="Update living character mood, personality, or awareness switches")
async def patch_character(request: Request):
    body = await request.json()
    try:
        async with httpx.AsyncClient(base_url=settings.ROUTER_SERVICE_URL, timeout=5.0) as client:
            resp = await client.patch("/api/v1/router/character", json=body)
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.post("/proactive/evaluate", summary="Evaluate a proactive companion check-in on device condition")
async def proactive_evaluate(request: Request):
    body = await request.json()
    try:
        async with httpx.AsyncClient(base_url=settings.ROUTER_SERVICE_URL, timeout=10.0) as client:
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
        async with httpx.AsyncClient(base_url=settings.AUTOMATION_SERVICE_URL, timeout=10.0) as client:
            if method == "GET":
                resp = await client.get(path)
            elif method == "PATCH":
                resp = await client.patch(path, json=json_body)
            else:
                resp = await client.post(path, json=json_body)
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

