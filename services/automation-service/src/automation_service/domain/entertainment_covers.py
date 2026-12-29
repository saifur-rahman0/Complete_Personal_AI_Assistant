"""Local cover image storage for the Entertainment module.

Downloads and caches posters/backdrops (from TMDb or user-supplied URLs/uploads)
inside `<repo_root>/data/entertainment_covers/` so covers stay available offline
and are served via `/api/v1/entertainment/covers/{filename}`.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
from pathlib import Path
import re
from typing import Callable, Optional
from urllib.parse import urlparse
from uuid import uuid4

import httpx
from core_security.http_tls import shared_ssl_context

from contracts.db import resolve_unified_db_path

logger = logging.getLogger("automation_service.entertainment_covers")

COVER_API_PREFIX = "/api/v1/entertainment/covers/"
MAX_COVER_BYTES = 8 * 1024 * 1024  # 8 MB cap per cover image

_SAFE_FILENAME_RE = re.compile(r"^[a-z0-9_-]{3,80}\.(jpg|jpeg|png|webp|gif)$")
_SAFE_PREFIX_RE = re.compile(r"[^a-z0-9_-]+")

_EXT_BY_CONTENT_TYPE = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}

_MEDIA_TYPE_BY_EXT = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "gif": "image/gif",
}


def resolve_covers_dir(override: Optional[Path | str] = None) -> Path:
    if override is not None and str(override).strip():
        target = Path(override).expanduser()
    else:
        env_val = (os.getenv("ENTERTAINMENT_COVERS_DIR") or "").strip()
        if env_val:
            target = Path(env_val).expanduser()
        else:
            target = resolve_unified_db_path().parent / "entertainment_covers"
    target.mkdir(parents=True, exist_ok=True)
    return target


def is_local_cover_url(url: Optional[str]) -> bool:
    if not url:
        return False
    return url.startswith(COVER_API_PREFIX)


def _detect_ext(data: bytes, content_type: str = "", url: str = "") -> Optional[str]:
    ct = content_type.split(";")[0].strip().lower()
    if ct in _EXT_BY_CONTENT_TYPE:
        return _EXT_BY_CONTENT_TYPE[ct]
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    parsed_ext = Path(urlparse(url).path).suffix.lstrip(".").lower() if url else ""
    if parsed_ext in _MEDIA_TYPE_BY_EXT:
        return "jpg" if parsed_ext == "jpeg" else parsed_ext
    return None


def _is_safe_remote_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    host = (parsed.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1"):
        return False
    return True


def _clean_prefix(prefix: str) -> str:
    cleaned = _SAFE_PREFIX_RE.sub("_", (prefix or "cover").lower()).strip("_")
    return cleaned[:20] or "cover"


class CoverStorage:
    def __init__(
        self,
        covers_dir: Optional[Path | str] = None,
        *,
        client_factory: Optional[Callable[[], httpx.Client]] = None,
    ) -> None:
        self._covers_dir = resolve_covers_dir(covers_dir)
        self._client_factory = client_factory or (
            lambda: httpx.Client(verify=shared_ssl_context(), timeout=12.0, follow_redirects=True)
        )

    @property
    def covers_dir(self) -> Path:
        self._covers_dir.mkdir(parents=True, exist_ok=True)
        return self._covers_dir

    def save_bytes(self, data: bytes, *, content_type: str = "", prefix: str = "poster", source_url: str = "") -> str:
        if not data:
            raise ValueError("Cover image data is empty.")
        if len(data) > MAX_COVER_BYTES:
            raise ValueError(f"Cover image exceeds {MAX_COVER_BYTES // (1024 * 1024)} MB limit.")
        ext = _detect_ext(data, content_type=content_type, url=source_url)
        if not ext:
            raise ValueError("Unsupported cover image format. Use JPEG, PNG, WebP, or GIF.")
        digest = hashlib.sha256(data).hexdigest()[:16]
        filename = f"{_clean_prefix(prefix)}_{digest}.{ext}"
        dest = self.covers_dir / filename
        if not dest.exists():
            tmp = self.covers_dir / f".{filename}.{uuid4().hex[:8]}.tmp"
            try:
                tmp.write_bytes(data)
                if not dest.exists():
                    tmp.replace(dest)
            except (PermissionError, FileExistsError):
                if not dest.exists():
                    raise
            finally:
                if tmp.exists():
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
        return f"{COVER_API_PREFIX}{filename}"

    def save_base64(self, image_base64: str, *, content_type: str = "", prefix: str = "poster") -> str:
        raw = (image_base64 or "").strip()
        if raw.startswith("data:") and "," in raw:
            header, raw = raw.split(",", 1)
            if not content_type and ";" in header:
                content_type = header[5:].split(";", 1)[0]
        try:
            data = base64.b64decode(raw, validate=True)
        except Exception as exc:
            raise ValueError("Invalid base64 image payload.") from exc
        return self.save_bytes(data, content_type=content_type, prefix=prefix)

    def download_url(self, url: Optional[str], *, prefix: str = "poster") -> Optional[str]:
        if not url:
            return None
        cleaned = url.strip()
        if not cleaned or is_local_cover_url(cleaned):
            return cleaned or None
        if not _is_safe_remote_url(cleaned):
            return cleaned
        try:
            with self._client_factory() as client:
                resp = client.get(cleaned, headers={"Accept": "image/*"})
            if resp.status_code != 200:
                logger.warning("Cover download returned HTTP %s for %s", resp.status_code, cleaned)
                return cleaned
            ctype = resp.headers.get("content-type", "")
            return self.save_bytes(resp.content, content_type=ctype, prefix=prefix, source_url=cleaned)
        except Exception as exc:
            logger.warning("Failed to cache cover image %s: %s", cleaned, exc)
            return cleaned

    def get_file(self, filename: str) -> Optional[tuple[Path, str]]:
        name = (filename or "").strip().lower()
        if not _SAFE_FILENAME_RE.match(name) or ".." in name or "/" in name or "\\" in name:
            return None
        root = self.covers_dir.resolve()
        candidate = (root / name).resolve()
        if candidate.parent != root or not candidate.is_file():
            return None
        ext = candidate.suffix.lstrip(".").lower()
        return candidate, _MEDIA_TYPE_BY_EXT.get(ext, "application/octet-stream")


cover_storage = CoverStorage()
