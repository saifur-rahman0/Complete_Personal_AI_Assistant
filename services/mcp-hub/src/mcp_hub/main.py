"""Unified MCP Hub FastAPI service (Port 8005) — Streamable HTTP JSON-RPC 2.0 + SSE."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import logging
import re
from typing import Any, AsyncGenerator, Dict

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from mcp_core.protocol import NOTIFICATION_PREFIX, JsonRpcRequest
from mcp_hub.config import settings
from mcp_hub.events import mcp_event_hub
from mcp_hub.namespaces import build_namespaces

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("mcp_hub")

NAMESPACES = build_namespaces()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    mcp_event_hub.bind_loop(asyncio.get_running_loop())
    logger.info("MCP Hub ready on port %d with namespaces: %s", settings.PORT, sorted(NAMESPACES.keys()))
    yield


app = FastAPI(
    title="AI Workforce — MCP Hub",
    description="Modular JSON-RPC 2.0 Streamable HTTP + SSE MCP server hosting isolated domain namespaces.",
    version="0.1.0",
    lifespan=lifespan,
)

_LOCAL_ORIGIN = r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$"


@app.middleware("http")
async def only_local_pages(request: Request, call_next: Any) -> Any:
    """Programs send no Origin. A browser does, and a web page the user merely visits must not control this PC."""
    origin = request.headers.get("origin")
    if origin and not re.match(_LOCAL_ORIGIN, origin):
        return JSONResponse({"detail": "This origin may not use the MCP Hub."}, status_code=status.HTTP_403_FORBIDDEN)
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=_LOCAL_ORIGIN,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", tags=["system"])
def health_check() -> Dict[str, Any]:
    return {
        "status": "ok",
        "service": settings.SERVICE_NAME,
        "port": settings.PORT,
        "namespaces": sorted(NAMESPACES.keys()),
    }


@app.get("/mcp/namespaces", tags=["mcp"])
def list_namespaces() -> Dict[str, Any]:
    return {
        "namespaces": [
            {
                "name": ns_name,
                "description": srv.description,
                "tool_count": len(srv.list_tools()),
                "tools": [t.name for t in srv.list_tools()],
            }
            for ns_name, srv in NAMESPACES.items()
        ]
    }


@app.get("/mcp/events", tags=["mcp"])
async def stream_events(request: Request) -> StreamingResponse:
    """SSE stream broadcasting live MCP tool & workflow progress events."""
    q = mcp_event_hub.subscribe()

    async def _gen() -> AsyncGenerator[str, None]:
        try:
            yield f"data: {json.dumps({'event_type': 'connected', 'namespaces': sorted(NAMESPACES.keys())})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"data: {ev.model_dump_json()}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            mcp_event_hub.unsubscribe(q)

    return StreamingResponse(_gen(), media_type="text/event-stream")


@app.get("/mcp/events/recent", tags=["mcp"])
def recent_events(limit: int = 30) -> Dict[str, Any]:
    return {"events": mcp_event_hub.recent(limit=limit)}


@app.post("/mcp/{namespace}", tags=["mcp"])
def handle_namespace_rpc(namespace: str, req: JsonRpcRequest, request: Request) -> Any:
    ns = namespace.strip().lower()
    srv = NAMESPACES.get(ns)
    if srv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown MCP namespace '{namespace}'. Available: {sorted(NAMESPACES.keys())}",
        )
    if req.method.startswith(NOTIFICATION_PREFIX):
        return Response(status_code=status.HTTP_202_ACCEPTED)  # nothing to answer
    corr_id = request.headers.get("X-Correlation-ID")
    rpc_res = srv.handle_jsonrpc(req, correlation_id=corr_id)
    return rpc_res.model_dump(mode="json", exclude_none=True)
