import logging
from fastapi import APIRouter, HTTPException, Request, status
import httpx
from gateway.config import settings

logger = logging.getLogger("gateway.api.memory")
router = APIRouter(prefix="/api/v1/memory", tags=["memory"])


@router.get("", summary="List contextual memories")
async def list_memories(request: Request):
    try:
        async with httpx.AsyncClient(base_url=settings.AUTOMATION_SERVICE_URL, timeout=5.0) as client:
            resp = await client.get("/api/v1/memory", params=dict(request.query_params))
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.post("", status_code=status.HTTP_201_CREATED, summary="Store contextual memory")
async def store_memory(request: Request):
    body = await request.json()
    try:
        async with httpx.AsyncClient(base_url=settings.AUTOMATION_SERVICE_URL, timeout=5.0) as client:
            resp = await client.post("/api/v1/memory", json=body)
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.post("/search", summary="Semantic search over contextual memories")
async def search_memories(request: Request):
    body = await request.json()
    try:
        async with httpx.AsyncClient(base_url=settings.AUTOMATION_SERVICE_URL, timeout=5.0) as client:
            resp = await client.post("/api/v1/memory/search", json=body)
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))
