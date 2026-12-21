"""Persistent SQLite WAL Undo Stack for reversible file & setting operations (Mark-LVIII pattern)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import shutil
import sqlite3
import threading
from typing import Any, Callable, Dict, List, Optional
import uuid

from contracts.db import resolve_unified_db_path
from contracts.execution import UndoRecord, VerificationStatus, VerifiedActionResult
from windows_agent.verification.verifier import ActionVerifier, action_verifier

logger = logging.getLogger("windows_agent.undo")


class UndoStack:
    """
    Stores reversible operations (move, rename, batch organize, folder create, file create,
    setting changes) in SQLite WAL so users can reliably roll back assistant actions even
    across process restarts.
    """

    def __init__(
        self,
        db_path: Optional[Path] = None,
        verifier: ActionVerifier = action_verifier,
        setting_applier: Optional[Callable[[str, Any], bool]] = None,
    ) -> None:
        self.db_path = Path(db_path) if db_path else resolve_unified_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._verifier = verifier
        self._setting_applier = setting_applier
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=15000")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS undo_records (
                        id TEXT PRIMARY KEY,
                        kind TEXT NOT NULL,
                        description TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        undone INTEGER NOT NULL DEFAULT 0
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_undo_active ON undo_records (undone, created_at DESC)")
                conn.commit()

    def _push(self, kind: str, description: str, payload: Dict[str, Any]) -> str:
        rec_id = f"undo_{uuid.uuid4().hex[:10]}"
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO undo_records (id, kind, description, payload_json, created_at, undone)
                    VALUES (?, ?, ?, ?, ?, 0)
                    """,
                    (rec_id, kind, description, json.dumps(payload), now_iso),
                )
                conn.commit()
        return rec_id

    def record_file_move(self, src: str | Path, dst: str | Path) -> str:
        src_s, dst_s = str(src), str(dst)
        return self._push("file_move", f"Move '{Path(src_s).name}' -> '{dst_s}'", {"src": src_s, "dst": dst_s})

    def record_batch_move(self, pairs: List[Dict[str, str]], description: str = "") -> str:
        desc = description or f"Move {len(pairs)} file(s)"
        return self._push("batch_move", desc, {"pairs": pairs})

    def record_file_rename(self, old_path: str | Path, new_path: str | Path) -> str:
        old_s, new_s = str(old_path), str(new_path)
        return self._push("file_rename", f"Rename '{Path(old_s).name}' -> '{Path(new_s).name}'", {"src": old_s, "dst": new_s})

    def record_folder_create(self, folder_path: str | Path) -> str:
        fp = str(folder_path)
        return self._push("folder_create", f"Create folder '{fp}'", {"path": fp})

    def record_file_create(self, file_path: str | Path) -> str:
        fp = str(file_path)
        return self._push("file_create", f"Create file '{fp}'", {"path": fp})

    def record_setting_change(self, setting_key: str, prev_value: Any, new_value: Any) -> str:
        return self._push(
            "setting_change",
            f"Change setting '{setting_key}'",
            {"key": setting_key, "prev": prev_value, "new": new_value},
        )

    def list_records(self, *, include_undone: bool = False, limit: int = 30) -> List[UndoRecord]:
        with self._lock:
            with self._connect() as conn:
                if include_undone:
                    rows = conn.execute(
                        "SELECT * FROM undo_records ORDER BY created_at DESC LIMIT ?",
                        (max(1, min(limit, 100)),),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM undo_records WHERE undone = 0 ORDER BY created_at DESC LIMIT ?",
                        (max(1, min(limit, 100)),),
                    ).fetchall()
        out: List[UndoRecord] = []
        for r in rows:
            out.append(
                UndoRecord(
                    id=r["id"],
                    kind=r["kind"],
                    description=r["description"],
                    payload=json.loads(r["payload_json"] or "{}"),
                    created_at=datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")),
                    undone=bool(r["undone"]),
                )
            )
        return out

    def undo_last(self, undo_id: Optional[str] = None) -> VerifiedActionResult:
        """Rolls back the latest active record (or the specified undo_id) and verifies the outcome."""
        with self._lock:
            with self._connect() as conn:
                if undo_id:
                    row = conn.execute(
                        "SELECT * FROM undo_records WHERE id = ? AND undone = 0",
                        (undo_id,),
                    ).fetchone()
                else:
                    row = conn.execute(
                        "SELECT * FROM undo_records WHERE undone = 0 ORDER BY created_at DESC LIMIT 1"
                    ).fetchone()

                if not row:
                    return VerifiedActionResult(
                        action="undo_last",
                        status=VerificationStatus.FAILED,
                        message="No reversible action available to undo.",
                    )

                rec_id = str(row["id"])
                kind = str(row["kind"])
                payload = json.loads(row["payload_json"] or "{}")

                try:
                    result = self._execute_rollback(rec_id, kind, payload)
                except Exception as exc:
                    return VerifiedActionResult(
                        action="undo_last",
                        status=VerificationStatus.FAILED,
                        message=f"Undo failed for '{rec_id}': {exc}",
                        undo_id=rec_id,
                    )

                if result.status == VerificationStatus.DONE:
                    conn.execute("UPDATE undo_records SET undone = 1 WHERE id = ?", (rec_id,))
                    conn.commit()
                return result

    def _execute_rollback(self, rec_id: str, kind: str, payload: Dict[str, Any]) -> VerifiedActionResult:
        if kind in ("file_move", "file_rename"):
            src_orig = Path(payload["src"])
            dst_cur = Path(payload["dst"])
            if not dst_cur.exists():
                return VerifiedActionResult(
                    action="undo_last",
                    status=VerificationStatus.FAILED,
                    message=f"Cannot undo: '{dst_cur}' no longer exists.",
                    undo_id=rec_id,
                )
            src_orig.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dst_cur), str(src_orig))
            res = self._verifier.verify_move(dst_cur, src_orig, undo_id=rec_id)
            res.action = "undo_last"
            res.message = (
                f"Undid {kind}: restored '{src_orig}'."
                if res.status == VerificationStatus.DONE
                else res.message
            )
            return res

        if kind == "batch_move":
            pairs = payload.get("pairs") or []
            restored = 0
            failed = 0
            for pair in reversed(pairs):
                orig = Path(pair["src"])
                cur = Path(pair["dst"])
                if not cur.exists():
                    failed += 1
                    continue
                try:
                    orig.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(cur), str(orig))
                    if orig.exists() and not cur.exists():
                        restored += 1
                    else:
                        failed += 1
                except Exception:
                    failed += 1
            status = (
                VerificationStatus.DONE
                if failed == 0 and restored > 0
                else (VerificationStatus.UNVERIFIED if restored > 0 else VerificationStatus.FAILED)
            )
            return VerifiedActionResult(
                action="undo_last",
                status=status,
                message=f"Undid batch move: restored {restored} file(s), {failed} failed.",
                undo_id=rec_id,
                data={"restored": restored, "failed": failed},
            )

        if kind == "folder_create":
            fp = Path(payload["path"])
            if not fp.exists():
                return VerifiedActionResult(
                    action="undo_last",
                    status=VerificationStatus.DONE,
                    message=f"Folder '{fp}' was already removed.",
                    undo_id=rec_id,
                )
            # Safe rollback: only remove if empty so user files are never silently wiped
            if any(fp.iterdir()):
                return VerifiedActionResult(
                    action="undo_last",
                    status=VerificationStatus.FAILED,
                    message=f"Cannot undo folder creation: '{fp}' is not empty.",
                    undo_id=rec_id,
                )
            fp.rmdir()
            res = self._verifier.verify_absent("undo_last", fp, message=f"Removed empty folder '{fp}'.")
            res.undo_id = rec_id
            return res

        if kind == "file_create":
            fp = Path(payload["path"])
            if not fp.exists():
                return VerifiedActionResult(
                    action="undo_last",
                    status=VerificationStatus.DONE,
                    message=f"File '{fp}' was already removed.",
                    undo_id=rec_id,
                )
            # Never permanently unlink silently — move to safe local trash staging folder
            trash_dir = self.db_path.parent / "undo_trash"
            trash_dir.mkdir(parents=True, exist_ok=True)
            trash_dst = trash_dir / f"{rec_id}_{fp.name}"
            shutil.move(str(fp), str(trash_dst))
            res = self._verifier.verify_move(fp, trash_dst, undo_id=rec_id)
            res.action = "undo_last"
            res.message = f"Moved created file '{fp.name}' to undo trash." if res.status == VerificationStatus.DONE else res.message
            return res

        if kind == "setting_change":
            if self._setting_applier is None:
                return VerifiedActionResult(
                    action="undo_last",
                    status=VerificationStatus.UNVERIFIED,
                    message=f"Setting '{payload.get('key')}' undo requires an active setting applier.",
                    undo_id=rec_id,
                )
            ok = bool(self._setting_applier(str(payload["key"]), payload.get("prev")))
            return VerifiedActionResult(
                action="undo_last",
                status=VerificationStatus.DONE if ok else VerificationStatus.FAILED,
                message=(
                    f"Restored setting '{payload.get('key')}' to '{payload.get('prev')}'."
                    if ok
                    else f"Failed to restore setting '{payload.get('key')}'."
                ),
                undo_id=rec_id,
            )

        return VerifiedActionResult(
            action="undo_last",
            status=VerificationStatus.FAILED,
            message=f"Unsupported undo kind: '{kind}'.",
            undo_id=rec_id,
        )


undo_stack = UndoStack()
