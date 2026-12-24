"""SQLite storage for the user's notes and their earlier versions."""

from __future__ import annotations

from contextlib import closing
import json
import sqlite3
import threading
from typing import Dict, List, Optional, Tuple

from contracts.db import connect_sqlite_wal, resolve_unified_db_path
from contracts.notes.models import NoteResponse, NoteRevision, NoteState

_KEPT_REVISIONS = 40


class SqliteNoteRepository:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = str(db_path or resolve_unified_db_path())
        self._lock = threading.RLock()
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY, state TEXT NOT NULL, version INTEGER NOT NULL, "
                "doc_json TEXT NOT NULL, vector_json TEXT, vector_version INTEGER NOT NULL DEFAULT 0)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_notes_state ON notes(state)")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS note_revisions (note_id TEXT NOT NULL, version INTEGER NOT NULL, doc_json TEXT NOT NULL, "
                "PRIMARY KEY (note_id, version))"
            )

    def _connect(self) -> sqlite3.Connection:
        return connect_sqlite_wal(self.db_path)

    def save(self, note: NoteResponse, revision: Optional[NoteRevision] = None) -> None:
        """Saves the note together with how it looked before, or neither of them."""
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO notes (id, state, version, doc_json) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET state = excluded.state, version = excluded.version, doc_json = excluded.doc_json",
                (note.id, note.state.value, note.version, note.model_dump_json()),
            )
            if note.private:
                conn.execute("UPDATE notes SET vector_json = NULL, vector_version = 0 WHERE id = ?", (note.id,))
            if revision:
                conn.execute(
                    "INSERT OR REPLACE INTO note_revisions (note_id, version, doc_json) VALUES (?, ?, ?)",
                    (note.id, revision.version, revision.model_dump_json()),
                )
                conn.execute(
                    "DELETE FROM note_revisions WHERE note_id = ? AND version NOT IN "
                    "(SELECT version FROM note_revisions WHERE note_id = ? ORDER BY version DESC LIMIT ?)",
                    (note.id, note.id, _KEPT_REVISIONS),
                )

    def get(self, note_id: str) -> Optional[NoteResponse]:
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute("SELECT doc_json FROM notes WHERE id = ?", (note_id,)).fetchone()
        return NoteResponse.model_validate_json(row[0]) if row else None

    def list(self, state: Optional[NoteState] = None) -> List[NoteResponse]:
        query, params = ("SELECT doc_json FROM notes", ())
        if state:
            query, params = f"{query} WHERE state = ?", (state.value,)
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(query, params).fetchall()
        return [NoteResponse.model_validate_json(r[0]) for r in rows]

    def purge(self, note_id: str) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM note_revisions WHERE note_id = ?", (note_id,))
            conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))

    def revisions(self, note_id: str) -> List[NoteRevision]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT doc_json FROM note_revisions WHERE note_id = ? ORDER BY version DESC", (note_id,)
            ).fetchall()
        return [NoteRevision.model_validate_json(r[0]) for r in rows]

    def vectors(self) -> Dict[str, List[float]]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute("SELECT id, vector_json FROM notes WHERE vector_json IS NOT NULL").fetchall()
        return {r[0]: json.loads(r[1]) for r in rows}

    def without_vector(self, limit: int) -> List[NoteResponse]:
        """Notes that changed since their vector was made. Private notes never get one."""
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT doc_json FROM notes WHERE vector_version != version AND state != 'deleted' "
                "AND NOT json_extract(doc_json, '$.private') LIMIT ?", (limit,)
            ).fetchall()
        return [NoteResponse.model_validate_json(r[0]) for r in rows]

    def save_vectors(self, vectors: List[Tuple[str, int, List[float]]]) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.executemany(
                "UPDATE notes SET vector_json = ?, vector_version = ? WHERE id = ? AND version = ? "
                "AND NOT json_extract(doc_json, '$.private')",
                [(json.dumps(vector), version, note_id, version) for note_id, version, vector in vectors],
            )
