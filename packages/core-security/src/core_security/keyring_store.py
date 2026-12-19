"""
OS-native secret storage (Roamies pattern).
Uses Windows DPAPI (CryptProtectData / CryptUnprotectData via ctypes) with zero extra dependencies,
so API keys and secrets are never stored in plaintext JSON files. Never logs secret values.
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import json
import logging
import os
from pathlib import Path
import sys
from typing import Dict, Optional

logger = logging.getLogger("core_security.keyring")


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    in_buf = ctypes.create_string_buffer(data, len(data))
    in_blob = _DATA_BLOB(len(data), in_buf)
    out_blob = _DATA_BLOB()
    # CRYPTPROTECT_UI_FORBIDDEN = 0x1
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "JarvisSecret",
        None,
        None,
        None,
        0x1,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptProtectData failed.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    in_buf = ctypes.create_string_buffer(data, len(data))
    in_blob = _DATA_BLOB(len(data), in_buf)
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0x1,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptUnprotectData failed.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


class OSKeyringStore:
    """Stores workstation secrets encrypted by Windows DPAPI (or env fallback)."""

    def __init__(self, store_path: Optional[Path] = None, service_name: str = "jarvis-assistant") -> None:
        self.service_name = service_name
        default_dir = Path.home() / ".jarvis"
        self.store_path = store_path or (default_dir / "secrets.dpapi.json")

    @property
    def dpapi_available(self) -> bool:
        return sys.platform == "win32"

    def _read_store(self) -> Dict[str, str]:
        if not self.store_path.exists():
            return {}
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except Exception:
            logger.warning("Could not read secret store at %s.", self.store_path)
            return {}

    def _write_store(self, data: Dict[str, str]) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self.store_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            os.chmod(self.store_path, 0o600)
        except OSError:
            pass

    def set_secret(self, key: str, value: str) -> bool:
        if not key or value is None:
            return False
        raw_bytes = value.encode("utf-8")
        if self.dpapi_available:
            protected = _dpapi_protect(raw_bytes)
            encoded = "dpapi:" + base64.b64encode(protected).decode("ascii")
        else:
            # Non-Windows fallback: optional `keyring` library, otherwise refuse plaintext silently
            try:
                import keyring  # type: ignore[import-not-found]

                keyring.set_password(self.service_name, key, value)
                return True
            except Exception:
                logger.warning("No OS keyring backend available for key '%s'.", key)
                return False

        store = self._read_store()
        store[key] = encoded
        self._write_store(store)
        return True

    def get_secret(self, key: str, *, env_fallback: bool = True) -> Optional[str]:
        if not key:
            return None
        store = self._read_store()
        entry = store.get(key)
        if entry:
            if entry.startswith("dpapi:") and self.dpapi_available:
                try:
                    raw = base64.b64decode(entry[6:].encode("ascii"))
                    return _dpapi_unprotect(raw).decode("utf-8")
                except Exception:
                    logger.warning("Failed to decrypt DPAPI secret '%s'.", key)
                    return None
        if not self.dpapi_available:
            try:
                import keyring  # type: ignore[import-not-found]

                val = keyring.get_password(self.service_name, key)
                if val is not None:
                    return val
            except Exception:
                pass
        if env_fallback:
            return os.getenv(key)
        return None

    def delete_secret(self, key: str) -> bool:
        store = self._read_store()
        if key in store:
            del store[key]
            self._write_store(store)
            return True
        if not self.dpapi_available:
            try:
                import keyring  # type: ignore[import-not-found]

                keyring.delete_password(self.service_name, key)
                return True
            except Exception:
                pass
        return False


keyring_store = OSKeyringStore()
