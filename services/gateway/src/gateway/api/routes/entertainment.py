"""Personal Entertainment Library & Watchlist proxy routes (owned by automation-service)."""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request, Response, status
import httpx

from gateway.config import settings
from gateway.proxy import proxy_request

router = APIRouter(prefix="/api/v1/entertainment", tags=["entertainment"])

_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_COVER_FILE_RE = re.compile(r"^[a-z0-9_-]{3,80}\.(jpg|jpeg|png|webp|gif)$")
_READ_TIMEOUT_S = 10.0
_TMDB_TIMEOUT_S = 25.0
_WRITE_TIMEOUT_S = 30.0
_BULK_TIMEOUT_S = 120.0
_TMDB_PATHS = {
    "entertainment/tmdb/search",
    "entertainment/tmdb/find",
}
_BULK_PATHS = {
    "entertainment/import/confirm",
    "entertainment/import/preview",
    "entertainment/covers/backfill",
    "entertainment/tmdb/bulk-sync",
    "entertainment/collections/auto-organize",
}


def _validate_subpath(subpath: str) -> str:
    clean = subpath.strip("/")
    if not clean:
        return "entertainment"
    segments = clean.split("/")
    for seg in segments:
        if seg in (".", "..") or not _SEGMENT_RE.match(seg):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid entertainment resource path.")
    return f"entertainment/{clean}"


async def _forward_ent(request: Request, subpath: str) -> Any:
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

    timeout = (
        _BULK_TIMEOUT_S
        if target_path in _BULK_PATHS
        else (_TMDB_TIMEOUT_S if target_path in _TMDB_PATHS else (_READ_TIMEOUT_S if is_read else _WRITE_TIMEOUT_S))
    )
    retries = 0 if target_path in _TMDB_PATHS else (2 if is_read else 0)
    try:
        response = await proxy_request(
            settings.AUTOMATION_SERVICE_URL,
            request.method,
            f"/api/v1/{target_path}",
            params=dict(request.query_params),
            json_body=body,
            headers=headers or None,
            timeout=timeout,
            retries=retries,
        )
    except httpx.HTTPError as exc:
        detail_msg = f"{type(exc).__name__}: {exc}".rstrip(": ")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"The entertainment service did not answer ({detail_msg})")

    if response.status_code == status.HTTP_204_NO_CONTENT:
        return {"ok": True}
    data = response.json()
    if response.status_code >= 400:
        detail = data.get("detail", data) if isinstance(data, dict) else data
        raise HTTPException(status_code=response.status_code, detail=detail)
    return data


@router.get("/covers/{filename}", summary="Serve locally saved movie/series cover image")
async def entertainment_cover(filename: str):
    clean = filename.strip().lower()
    if not _COVER_FILE_RE.match(clean) or ".." in clean:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid cover filename.")
    try:
        upstream = await proxy_request(
            settings.AUTOMATION_SERVICE_URL,
            "GET",
            f"/api/v1/entertainment/covers/{clean}",
            timeout=_READ_TIMEOUT_S,
            retries=1,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"The entertainment service did not answer: {exc}")
    if upstream.status_code >= 400:
        raise HTTPException(status_code=upstream.status_code, detail="Cover image not found.")
    return Response(
        content=upstream.content,
        media_type=upstream.headers.get("content-type", "application/octet-stream"),
        headers={"Cache-Control": upstream.headers.get("cache-control", "public, max-age=86400")},
    )


@router.api_route("", methods=["GET", "POST"], summary="Entertainment root endpoint")
async def entertainment_root(request: Request):
    return await _forward_ent(request, "")


@router.api_route("/{subpath:path}", methods=["GET", "POST", "PATCH", "DELETE"], summary="Proxy entertainment resource")
async def entertainment_proxy(subpath: str, request: Request):
    return await _forward_ent(request, subpath)
