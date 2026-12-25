"""Persistent SQLite WAL Undo Stack for reversible file & setting operations (Mark-LVIII pattern)."""

from __future__ import annotations

from dataclasses import dataclass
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

# Values of the `undone` column.
_ACTIVE = 0
_UNDONE = 1
_SET_ASIDE = 2  # could not be undone; a plain undo no longer stops at it


@dataclass
class _Rollback:
    """What became of one record: the answer for the user, and how the record is kept."""

    result: VerifiedActionResult
    state: int
    gone: bool = False
    payload: Optional[Dict[str, Any]] = None


def _done(message: str, undo_id: Optional[str] = None) -> VerifiedActionResult:
    return VerifiedActionResult(action="undo_last", status=VerificationStatus.DONE, message=message, undo_id=undo_id)


def _failed(message: str, undo_id: Optional[str] = None) -> VerifiedActionResult:
    return VerifiedActionResult(action="undo_last", status=VerificationStatus.FAILED, message=message, undo_id=undo_id)


def _is_occupied(original: Path, current: Path) -> bool:
    """Whether another file took the original place. A rename that only changed upper and lower case is the same file."""
    return original.exists() and not original.samefile(current)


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
        """
        Rolls back the latest active record (or the specified undo_id) and verifies the outcome.

        Records whose files are gone are passed over, so they never block older ones. A record that cannot be undone
        now, because something newer is in the way, is reported and set aside: the next plain undo takes the one before
        it, and its undo_id still works once the way is free.
        """
        gone: List[str] = []
        with self._lock:
            with self._connect() as conn:
                while True:
                    if undo_id:
                        row = conn.execute(
                            "SELECT * FROM undo_records WHERE id = ? AND undone != ?", (undo_id, _UNDONE)
                        ).fetchone()
                    else:
                        row = conn.execute(
                            "SELECT * FROM undo_records WHERE undone = ? ORDER BY created_at DESC LIMIT 1", (_ACTIVE,)
                        ).fetchone()
                    if not row:
                        passed = f" The files of {len(gone)} earlier action(s) are gone." if gone else ""
                        return _failed(f"No reversible action available to undo.{passed}")

                    rec_id = str(row["id"])
                    try:
                        rollback = self._execute_rollback(rec_id, str(row["kind"]), json.loads(row["payload_json"] or "{}"))
                    except Exception as exc:
                        return _failed(f"Undo failed for '{rec_id}': {exc}", rec_id)

                    if rollback.payload is not None:
                        conn.execute(
                            "UPDATE undo_records SET payload_json = ? WHERE id = ?", (json.dumps(rollback.payload), rec_id)
                        )
                    conn.execute("UPDATE undo_records SET undone = ? WHERE id = ?", (rollback.state, rec_id))
                    conn.commit()
                    if rollback.gone and not undo_id:
                        gone.append(rec_id)
                        continue
                    if gone:
                        rollback.result.message += f" Passed over {len(gone)} newer action(s) whose files are gone."
                    return rollback.result

    def _execute_rollback(self, rec_id: str, kind: str, payload: Dict[str, Any]) -> _Rollback:
        if kind in ("file_move", "file_rename"):
            src_orig = Path(payload["src"])
            dst_cur = Path(payload["dst"])
            if not dst_cur.exists():
                return _Rollback(_failed(f"Cannot undo: '{dst_cur}' no longer exists.", rec_id), _SET_ASIDE, gone=True)
            if _is_occupied(src_orig, dst_cur):
                return _Rollback(
                    _failed(f"Cannot undo: there is another file at '{src_orig}' now. Nothing was changed.", rec_id), _SET_ASIDE
                )
            src_orig.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dst_cur), str(src_orig))
            res = self._verifier.verify_move(dst_cur, src_orig, undo_id=rec_id)
            res.action = "undo_last"
            done = res.status == VerificationStatus.DONE
            if done:
                res.message = f"Undid {kind}: restored '{src_orig}'."
            return _Rollback(res, _UNDONE if done else _ACTIVE)

        if kind == "batch_move":
            return self._undo_batch(rec_id, payload.get("pairs") or [])

        if kind == "folder_create":
            fp = Path(payload["path"])
            if not fp.exists():
                return _Rollback(_done(f"Folder '{fp}' was already removed.", rec_id), _UNDONE, gone=True)
            # Safe rollback: only remove if empty so user files are never silently wiped
            if any(fp.iterdir()):
                return _Rollback(_failed(f"Cannot undo folder creation: '{fp}' is not empty.", rec_id), _SET_ASIDE)
            fp.rmdir()
            res = self._verifier.verify_absent("undo_last", fp, message=f"Removed empty folder '{fp}'.")
            res.undo_id = rec_id
            return _Rollback(res, _UNDONE if res.status == VerificationStatus.DONE else _ACTIVE)

        if kind == "file_create":
            fp = Path(payload["path"])
            if not fp.exists():
                return _Rollback(_done(f"File '{fp}' was already removed.", rec_id), _UNDONE, gone=True)
            # Never permanently unlink silently — move to safe local trash staging folder
            trash_dir = self.db_path.parent / "undo_trash"
            trash_dir.mkdir(parents=True, exist_ok=True)
            trash_dst = trash_dir / f"{rec_id}_{fp.name}"
            shutil.move(str(fp), str(trash_dst))
            res = self._verifier.verify_move(fp, trash_dst, undo_id=rec_id)
            res.action = "undo_last"
            done = res.status == VerificationStatus.DONE
            if done:
                res.message = f"Moved created file '{fp.name}' to undo trash."
            return _Rollback(res, _UNDONE if done else _ACTIVE)

        if kind == "setting_change":
            key = payload.get("key")
            if self._setting_applier is None:
                res = _failed(f"Setting '{key}' undo requires an active setting applier.", rec_id)
                res.status = VerificationStatus.UNVERIFIED
                return _Rollback(res, _SET_ASIDE)
            if self._setting_applier(str(payload["key"]), payload.get("prev")):
                return _Rollback(_done(f"Restored setting '{key}' to '{payload.get('prev')}'.", rec_id), _UNDONE)
            return _Rollback(_failed(f"Failed to restore setting '{key}'.", rec_id), _SET_ASIDE)

        return _Rollback(_failed(f"Unsupported undo kind: '{kind}'.", rec_id), _SET_ASIDE)

    def _undo_batch(self, rec_id: str, pairs: List[Dict[str, str]]) -> _Rollback:
        """Restores every file it can. Files it could not restore stay in the record, so they can be tried again."""
        restored = 0
        missing = 0
        occupied: List[Dict[str, str]] = []
        stuck: List[Dict[str, str]] = []
        for pair in reversed(pairs):
            orig, cur = Path(pair["src"]), Path(pair["dst"])
            if not cur.exists():
                missing += 1
                continue
            if _is_occupied(orig, cur):
                occupied.append(pair)
                continue
            try:
                orig.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(cur), str(orig))
                restored += 1
            except OSError as exc:
                logger.warning("Could not restore '%s': %s", orig.name, exc)
                stuck.append(pair)

        remaining = [pair for pair in pairs if pair in occupied or pair in stuck]
        failed = missing + len(remaining)
        message = f"Undid batch move: restored {restored} file(s), {failed} failed."
        if occupied:
            message += f" Another file is now at '{occupied[0]['src']}'" + (
                f" and {len(occupied) - 1} other place(s)." if len(occupied) > 1 else "."
            )
        if restored:
            status = VerificationStatus.UNVERIFIED if failed else VerificationStatus.DONE
        else:
            status = VerificationStatus.FAILED
        result = VerifiedActionResult(
            action="undo_last",
            status=status,
            message=message,
            undo_id=rec_id,
            data={"restored": restored, "failed": failed},
        )
        if not remaining:
            return _Rollback(result, _UNDONE if restored else _SET_ASIDE, gone=not restored)
        # A file that is open in a program can be tried again at once; one that would overwrite another cannot.
        return _Rollback(result, _ACTIVE if stuck and not occupied else _SET_ASIDE, payload={"pairs": remaining})


undo_stack = UndoStack()
