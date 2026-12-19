"""Single-use HMAC-SHA256 confirmation tokens bound to action_type + canonical args hash."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import secrets
import threading
from typing import Any, Dict, Optional, Set, Tuple


def canonical_args_hash(action_type: str, details: Optional[Dict[str, Any]] = None) -> str:
    """Computes a deterministic SHA-256 hex digest over action_type and normalized details."""
    canonical = json.dumps(
        {"action_type": str(action_type).strip().lower(), "details": details or {}},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ConfirmTokenManager:
    """
    Mints and verifies single-use confirmation tokens for irreversible/destructive actions.
    Models cannot self-mint these tokens; only the user-facing approval resolution endpoint
    issues them after explicit UI confirmation.
    """

    def __init__(self, secret: Optional[str] = None, default_ttl_seconds: int = 600) -> None:
        raw_secret = (
            secret
            or os.getenv("CONFIRM_TOKEN_SECRET")
            or os.getenv("GATEWAY_AUTH_SECRET")
            or ""
        ).strip()
        if not raw_secret:
            # Safe per-process random secret if none configured in environment
            raw_secret = secrets.token_hex(32)
        self._secret = raw_secret.encode("utf-8")
        self._default_ttl = max(30, int(default_ttl_seconds))
        self._lock = threading.Lock()
        self._consumed_nonces: Set[str] = set()

    def _sign(self, payload_b64: str) -> str:
        sig = hmac.new(self._secret, payload_b64.encode("ascii"), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")

    def mint(
        self,
        *,
        approval_id: str,
        action_type: str,
        details: Optional[Dict[str, Any]] = None,
        ttl_seconds: Optional[int] = None,
    ) -> Tuple[str, str, datetime]:
        """Returns (token, args_hash, expires_at_utc)."""
        ttl = self._default_ttl if ttl_seconds is None else max(1, int(ttl_seconds))
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl)
        args_hash = canonical_args_hash(action_type, details)
        payload = {
            "aid": str(approval_id),
            "act": str(action_type).strip().lower(),
            "ah": args_hash,
            "exp": int(expires_at.timestamp()),
            "n": secrets.token_urlsafe(12),
        }
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        payload_b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        sig = self._sign(payload_b64)
        return f"{payload_b64}.{sig}", args_hash, expires_at

    def verify_and_consume(
        self,
        token: str,
        *,
        approval_id: str,
        action_type: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, str]:
        """
        Verifies signature, expiry, approval ID, action/args hash binding, and single-use nonce.
        Returns (is_valid, reason).
        """
        if not token or "." not in token:
            return False, "Missing or malformed confirmation token."
        parts = token.split(".", 1)
        if len(parts) != 2:
            return False, "Malformed confirmation token structure."
        payload_b64, given_sig = parts
        expected_sig = self._sign(payload_b64)
        if not hmac.compare_digest(expected_sig, given_sig):
            return False, "Invalid confirmation token signature."

        try:
            padded = payload_b64 + "=" * (-len(payload_b64) % 4)
            payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        except Exception:
            return False, "Corrupted confirmation token payload."

        if payload.get("aid") != str(approval_id):
            return False, "Confirmation token does not match approval ID."
        if payload.get("act") != str(action_type).strip().lower():
            return False, "Confirmation token does not match action type."
        expected_hash = canonical_args_hash(action_type, details)
        if not hmac.compare_digest(str(payload.get("ah", "")), expected_hash):
            return False, "Confirmation token arguments hash mismatch (payload tampered)."

        exp = int(payload.get("exp", 0))
        if datetime.now(timezone.utc).timestamp() > exp:
            return False, "Confirmation token has expired."

        nonce = str(payload.get("n", ""))
        if not nonce:
            return False, "Confirmation token missing nonce."
        with self._lock:
            if nonce in self._consumed_nonces:
                return False, "Confirmation token has already been used (replay blocked)."
            self._consumed_nonces.add(nonce)

        return True, "ok"


confirm_token_manager = ConfirmTokenManager()
