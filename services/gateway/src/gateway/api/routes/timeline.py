"""Timeline, Job Pipeline & Unified Calendar proxy routes (owned by automation-service)."""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request, status
import httpx

from gateway.config import settings
from gateway.proxy import proxy_request

router = APIRouter(prefix="/api/v1/timeline", tags=["timeline"])

_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _validate_subpath(subpath: str) -> str:
    clean = subpath.strip("/")
    if not clean:
        return "timeline"
    for seg in clean.split("/"):
        if seg in (".", "..") or not _SEGMENT_RE.match(seg):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid timeline resource path.")
    return f"timeline/{clean}"


async def _forward(request: Request, subpath: str) -> Any:
    target_path = _validate_subpath(subpath)
    is_read = request.method == "GET"
    raw = b"" if is_read else await request.body()
    try:
        body: Optional[Any] = json.loads(raw) if raw else None
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The request body is not valid JSON.")

    headers: dict[str, str] = {}
    uid = request.headers.get("X-User-Id")
    if uid:
        headers["X-User-Id"] = uid

    try:
        response = await proxy_request(
            settings.AUTOMATION_SERVICE_URL,
            request.method,
            f"/api/v1/{target_path}",
            params=dict(request.query_params),
            json_body=body,
            headers=headers or None,
            timeout=15.0,
            retries=2 if is_read else 0,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"The timeline service did not answer ({type(exc).__name__})",
        )

    if response.status_code == status.HTTP_204_NO_CONTENT:
        return {"ok": True}
    data = response.json()
    if response.status_code >= 400:
        detail = data.get("detail", data) if isinstance(data, dict) else data
        raise HTTPException(status_code=response.status_code, detail=detail)
    return data


@router.api_route("", methods=["GET", "POST"], summary="Timeline root endpoint")
async def timeline_root(request: Request):
    return await _forward(request, "")


@router.api_route("/{subpath:path}", methods=["GET", "POST", "PATCH", "DELETE"], summary="Proxy timeline resource")
async def timeline_proxy(subpath: str, request: Request):
    return await _forward(request, subpath)
