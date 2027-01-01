"""Calendar Sync & .ics Feed proxy routes (owned by automation-service)."""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request, Response, status
import httpx

from gateway.config import settings
from gateway.proxy import proxy_request

router = APIRouter(prefix="/api/v1/calendar", tags=["calendar"])

_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def _validate_subpath(subpath: str) -> str:
    clean = subpath.strip("/")
    if not clean:
        return "calendar"
    for seg in clean.split("/"):
        if seg in (".", "..") or not _SEGMENT_RE.match(seg):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid calendar resource path.")
    return f"calendar/{clean}"


@router.api_route("/{subpath:path}", methods=["GET", "POST", "DELETE"], summary="Proxy calendar sync & ICS routes")
async def calendar_proxy(subpath: str, request: Request):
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
        upstream = await proxy_request(
            settings.AUTOMATION_SERVICE_URL,
            request.method,
            f"/api/v1/{target_path}",
            params=dict(request.query_params),
            json_body=body,
            headers=headers or None,
            timeout=25.0 if "sync" in target_path else 12.0,
            retries=1 if is_read else 0,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"The calendar service did not answer ({type(exc).__name__})",
        )

    if target_path.endswith("feed.ics") and upstream.status_code == 200:
        return Response(
            content=upstream.content,
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": 'inline; filename="ai-workforce.ics"', "Cache-Control": "no-store"},
        )

    data = upstream.json()
    if upstream.status_code >= 400:
        detail = data.get("detail", data) if isinstance(data, dict) else data
        raise HTTPException(status_code=upstream.status_code, detail=detail)
    return data
