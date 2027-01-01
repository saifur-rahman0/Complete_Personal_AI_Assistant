"""Backend-only OAuth token vault (never returned in API responses or written to logs).

Uses atomic writes to a gitignored file (`data/secrets/calendar_tokens.json`, mode `0600` on POSIX).
Swap in a KMS / Fernet-backed `TokenVault` implementation for multi-tenant cloud deployments.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
from typing import Any, Dict, Optional, Protocol
from uuid import uuid4

from automation_service.config import settings


class TokenVault(Protocol):
    def get(self, user_id: str, provider: str) -> Optional[Dict[str, Any]]: ...
    def save(self, user_id: str, provider: str, token_bundle: Dict[str, Any]) -> None: ...
    def delete(self, user_id: str, provider: str) -> None: ...


class FileTokenVault:
    def __init__(self, path: Optional[Path | str] = None) -> None:
        default_path = Path(__file__).resolve().parents[6] / "data" / "secrets" / "calendar_tokens.json"
        self.path = Path(path or settings.CALENDAR_TOKEN_PATH or default_path)
        self._lock = threading.RLock()

    def _key(self, user_id: str, provider: str) -> str:
        return f"{provider}:{user_id}"

    def _read_all(self) -> Dict[str, Dict[str, Any]]:
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write_all(self, data: Dict[str, Dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.{uuid4().hex}.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    def get(self, user_id: str, provider: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            entry = self._read_all().get(self._key(user_id, provider))
            return dict(entry) if isinstance(entry, dict) else None

    def save(self, user_id: str, provider: str, token_bundle: Dict[str, Any]) -> None:
        with self._lock:
            data = self._read_all()
            data[self._key(user_id, provider)] = dict(token_bundle)
            self._write_all(data)

    def delete(self, user_id: str, provider: str) -> None:
        with self._lock:
            data = self._read_all()
            if data.pop(self._key(user_id, provider), None) is not None:
                self._write_all(data)
