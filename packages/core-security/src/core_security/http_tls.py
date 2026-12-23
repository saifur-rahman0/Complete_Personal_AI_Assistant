"""One shared TLS context for every httpx client in the process."""

from __future__ import annotations

from functools import lru_cache
import ssl

import httpx


@lru_cache(maxsize=1)
def shared_ssl_context() -> ssl.SSLContext:
    """
    Returns the default verifying TLS context, built once.

    httpx loads the CA bundle each time a client is created without one. On Windows that blocks the
    caller for about 0.4 s even for plain http:// URLs, which freezes an asyncio event loop.
    Certificate verification stays fully enabled.
    """
    return httpx.create_ssl_context()
