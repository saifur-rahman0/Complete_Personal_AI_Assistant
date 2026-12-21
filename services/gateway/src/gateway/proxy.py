"""Shared async HTTP retry helper for transient downstream microservice blips."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Optional
import httpx

logger = logging.getLogger("gateway.proxy")

_TRANSIENT_EXC = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.ReadTimeout,
    httpx.RemoteProtocolError,
    httpx.PoolTimeout,
)


async def proxy_request(
    base_url: str,
    method: str,
    path: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    json_body: Optional[Any] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 8.0,
    retries: int = 2,
    backoff_s: float = 0.12,
) -> httpx.Response:
    """
    Performs an HTTP request to a downstream service with bounded retries on
    transient connection/protocol errors to prevent spurious 502s during polling.
    """
    last_exc: Optional[Exception] = None
    attempts = max(1, retries + 1)
    for attempt in range(attempts):
        try:
            async with httpx.AsyncClient(base_url=base_url, timeout=timeout, trust_env=False) as client:
                resp = await client.request(
                    method.upper(),
                    path,
                    params=params,
                    json=json_body,
                    headers=headers,
                )
                return resp
        except _TRANSIENT_EXC as e:
            last_exc = e
            if attempt < attempts - 1:
                await asyncio.sleep(backoff_s * (attempt + 1))
                continue
            break
    assert last_exc is not None
    logger.debug("Downstream %s %s%s failed after %d attempts: %s", method, base_url, path, attempts, last_exc)
    raise last_exc
