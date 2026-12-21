import logging
from typing import Any, Dict, Optional
from fastapi import APIRouter, HTTPException, Request, status
import httpx
from gateway.chat_store import chat_store
from gateway.config import settings
from gateway.proxy import proxy_request

logger = logging.getLogger("gateway.api.memory")
router = APIRouter(prefix="/api/v1/memory", tags=["memory"])


async def _proxy_automation(
    method: str,
    path: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    json_body: Optional[Any] = None,
) -> Any:
    try:
        resp = await proxy_request(
            settings.AUTOMATION_SERVICE_URL,
            method,
            path,
            params=params,
            json_body=json_body,
            timeout=6.0,
        )
        if resp.status_code == 404:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=resp.text)
        resp.raise_for_status()
        return resp.json()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.get("/tier-documents", summary="Get one compiled editable text block per memory tier")
async def get_tier_documents():
    return await _proxy_automation("GET", "/api/v1/memory/tier-documents")


@router.put("/tier-document/{tier}", summary="Save one edited text block for a memory tier")
async def replace_tier_document(tier: str, request: Request):
    body = await request.json()
    return await _proxy_automation("PUT", f"/api/v1/memory/tier-document/{tier}", json_body=body)


@router.get("/stats", summary="Get cognitive memory tier statistics")
async def get_memory_stats():
    return await _proxy_automation("GET", "/api/v1/memory/stats")


@router.get("/events", summary="List AI self-learning & memory consolidation events")
async def list_memory_events(request: Request):
    return await _proxy_automation("GET", "/api/v1/memory/events", params=dict(request.query_params))


@router.get("", summary="List contextual memories across tiers")
async def list_memories(request: Request):
    return await _proxy_automation("GET", "/api/v1/memory", params=dict(request.query_params))


@router.get("/{entry_id}", summary="Get a single memory entry")
async def get_memory(entry_id: str):
    return await _proxy_automation("GET", f"/api/v1/memory/{entry_id}")


@router.post("", status_code=status.HTTP_201_CREATED, summary="Store contextual memory")
async def store_memory(request: Request):
    body = await request.json()
    return await _proxy_automation("POST", "/api/v1/memory", json_body=body)


@router.patch("/{entry_id}", summary="Update, promote, archive, or restore memory")
async def update_memory(entry_id: str, request: Request):
    body = await request.json()
    return await _proxy_automation("PATCH", f"/api/v1/memory/{entry_id}", json_body=body)


@router.delete("/{entry_id}", summary="Delete a memory entry")
async def delete_memory(entry_id: str):
    return await _proxy_automation("DELETE", f"/api/v1/memory/{entry_id}")


@router.post("/search", summary="Hybrid semantic search over contextual memories")
async def search_memories(request: Request):
    body = await request.json()
    return await _proxy_automation("POST", "/api/v1/memory/search", json_body=body)


@router.post("/recall", summary="Multi-tier cognitive memory recall")
async def recall_memories(request: Request):
    body = await request.json()
    return await _proxy_automation("POST", "/api/v1/memory/recall", json_body=body)


@router.post("/consolidate", summary="Trigger AI memory consolidation and archival digestion")
async def consolidate_memories(request: Request):
    try:
        body = await request.json()
        if not isinstance(body, dict):
            body = {}
    except Exception:
        body = {}

    summary_notes = list(body.get("summary_notes") or [])
    if not summary_notes:
        # Digest older chat turns beyond the immediate short-term window into archival context
        msgs = chat_store.get_messages(limit=30)
        if len(msgs) > 10:
            older = msgs[:-8]
            user_lines = [
                f"{m.get('text', '').strip()[:90]}"
                for m in older
                if m.get("role") == "user" and m.get("text")
            ]
            if user_lines:
                digest = f"Archived conversation topics ({len(older)} earlier turns): " + "; ".join(user_lines[-5:])
                summary_notes.append(digest[:380])
    body["summary_notes"] = summary_notes
    return await _proxy_automation("POST", "/api/v1/memory/consolidate", json_body=body)
