from contextlib import closing
from datetime import datetime, timezone
import difflib
import json
import logging
from pathlib import Path, PureWindowsPath
import re
import sqlite3
import threading
from typing import Any, Dict, List, Optional, Tuple
import uuid

import numpy as np

from contracts.db import resolve_unified_db_path
from contracts.files.index_models import (
    CONTENT_VERSION,
    FileChunkEmbeddingPatch,
    FileContentResponse,
    FileFingerprintEntry,
    FileHybridMatch,
    FileHybridSearchRequest,
    FileHybridSearchResponse,
    FileIndexBatchRequest,
    FileIndexBatchResponse,
    FileIndexConfigPatch,
    FileIndexStatsResponse,
    FilePendingChunkItem,
    FilePendingEmbeddingsResponse,
    FileUnreadItem,
    FileUnreadResponse,
    IndexedFileRecord,
)
from automation_service.config import settings
from automation_service.repository.memory_scoring import (
    cosine_similarity,
    lexical_overlap_score,
    local_semantic_embedding,
    tokenize_text,
)

logger = logging.getLogger("automation_service.file_index")

_BANGLA_NUM_MAP: Dict[str, str] = {
    "ওয়ান": "1", "ওয়ান": "1", "এক": "1", "১": "1",
    "টু": "2", "দুই": "2", "২": "2",
    "থ্রি": "3", "তিন": "3", "৩": "3",
    "ফোর": "4", "চার": "4", "৪": "4",
    "ফাইভ": "5", "পাঁচ": "5", "৫": "5",
    "সিক্স": "6", "ছয়": "6", "ছয়": "6", "৬": "6",
    "সেভেন": "7", "সাত": "7", "৭": "7",
    "এইট": "8", "আট": "8", "৮": "8",
    "নাইন": "9", "নয়": "9", "নয়": "9", "৯": "9",
    "টেন": "10", "দশ": "10", "১০": "10",
    "ইলেভেন": "11", "১১": "11",
    "টুয়েলভ": "12", "১২": "12",
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "eleven": "11", "twelve": "12",
}


def normalize_media_query_tokens(text: str) -> Tuple[str, List[str]]:
    """
    Normalizes Bangla/Banglish/English queries into ASCII-friendly tokens + canonical episode keys (e.g. 's01e09').
    """
    raw = (text or "").lower()
    raw = raw.replace("সিজন", "season").replace("এপিসোড", "episode").replace("পর্ব", "episode")
    raw = raw.replace("ওয়ান পাঞ্চ", "one punch").replace("ওয়ান পাঞ্চ", "one punch").replace("ম্যান", "man")

    for k, v in _BANGLA_NUM_MAP.items():
        raw = re.sub(rf"(?<!\w){re.escape(k)}(?!\w)", v, raw)

    episode_codes: List[str] = []
    # Match "S01E09", "S1E9", "1x09", or "season 1 ... episode 9"
    for m in re.finditer(r"\bs(\d{1,2})e(\d{1,3})\b|\b(\d{1,2})x(\d{1,3})\b", raw):
        s_num = int(m.group(1) or m.group(3))
        e_num = int(m.group(2) or m.group(4))
        episode_codes.append(f"s{s_num:02d}e{e_num:02d}")

    se_m = re.search(r"season\D{0,12}(\d{1,2})\D{0,18}episode\D{0,12}(\d{1,3})", raw)
    if se_m:
        s_num, e_num = int(se_m.group(1)), int(se_m.group(2))
        episode_codes.append(f"s{s_num:02d}e{e_num:02d}")
        episode_codes.append(f"e{e_num:02d}")
    else:
        ep_only = re.search(r"episode\D{0,10}(\d{1,3})", raw)
        if ep_only:
            e_num = int(ep_only.group(1))
            episode_codes.append(f"e{e_num:02d}")

    return raw, list(dict.fromkeys(episode_codes))


# Windows bookkeeping files list other files' names, so they match almost every query.
_SYSTEM_FILES = ("desktop.ini", "thumbs.db", ".ds_store")
_SNIPPET_CHARS = 450

# Files in which there is more to read than their name. The others have nothing for the agent to do.
_READABLE_KINDS = ("document", "image", "video", "audio")
_ADDED_COLUMNS = {
    "metadata_json": "TEXT NOT NULL DEFAULT '{}'",
    "content_version": "INTEGER NOT NULL DEFAULT 0",
    "visited_at": "TEXT",
    "visit_count": "INTEGER NOT NULL DEFAULT 0",
    "visit_pending": "INTEGER NOT NULL DEFAULT 0",  # visited, and not yet read well and embedded for it
}
# Similar meaning alone brings a file into the results from this similarity on.
_CLOSE_IN_MEANING = 0.62
_MOST_BY_MEANING = 20


def _relevance_from_bm25(rank: float, best_rank: float) -> float:
    """Maps an FTS5 bm25 rank (more negative is better) onto 0.25..1.0 relative to the best match."""
    if best_rank >= 0.0:
        return 0.25
    return max(0.25, min(1.0, rank / best_rank))


def _snippet_around_match(text: str, tokens: List[str]) -> str:
    """Returns the part of a chunk that contains the searched words, instead of always its first lines."""
    low = text.lower()
    positions = [pos for pos in (low.find(t) for t in tokens if len(t) >= 2) if pos >= 0]
    header_end = text.find("]\n") + 2 if text.startswith("[File:") else 0
    in_body = [pos for pos in positions if pos >= header_end]
    start = max(0, min(in_body) - 80) if in_body else 0
    return text[start:start + _SNIPPET_CHARS]


def _parse_iso(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class SqliteFileIndexRepository:
    """
    Persistent SQLite (WAL + FTS5) repository for cold-indexed file metadata,
    content chunks, 768d/256d embeddings, and Settings drive preferences.
    """

    backend_name = "sqlite_fts5"

    def __init__(self, db_path: Optional[str] = None) -> None:
        default_path = (
            str(Path(settings.MEMORY_DB_PATH).parent / "file_index.db")
            if settings.MEMORY_DB_PATH
            else str(resolve_unified_db_path())
        )
        self.db_path = db_path or default_path
        self._lock = threading.RLock()
        self._vectors: Optional[Tuple[List[str], np.ndarray]] = None
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=15000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS files (
                        id TEXT PRIMARY KEY,
                        device_id TEXT NOT NULL DEFAULT 'windows',
                        file_name TEXT NOT NULL,
                        file_path TEXT NOT NULL,
                        parent_dir TEXT NOT NULL,
                        drive_letter TEXT NOT NULL DEFAULT '',
                        file_type TEXT NOT NULL DEFAULT '',
                        media_kind TEXT NOT NULL DEFAULT 'other',
                        size_bytes INTEGER NOT NULL DEFAULT 0,
                        ctime_utc TEXT,
                        mtime_utc TEXT,
                        mtime_ns INTEGER NOT NULL DEFAULT 0,
                        file_hash TEXT NOT NULL DEFAULT '',
                        normalized_tokens TEXT NOT NULL DEFAULT '',
                        index_status TEXT NOT NULL DEFAULT 'indexed',
                        last_indexed_at TEXT NOT NULL,
                        UNIQUE (device_id, file_path)
                    )
                    """
                )
                present = {row["name"] for row in conn.execute("PRAGMA table_info(files)")}
                for column, definition in _ADDED_COLUMNS.items():
                    if column not in present:
                        conn.execute(f"ALTER TABLE files ADD COLUMN {column} {definition}")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_files_visit ON files (visit_pending) WHERE visit_pending = 1")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_files_unread ON files (content_version, media_kind)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_files_parent ON files (parent_dir)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_files_mtime ON files (mtime_utc DESC)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_files_kind_type ON files (media_kind, file_type)")

                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS file_chunks (
                        id TEXT PRIMARY KEY,
                        file_id TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
                        chunk_index INTEGER NOT NULL DEFAULT 0,
                        chunk_text TEXT NOT NULL,
                        embedding_json TEXT,
                        embedding_dim INTEGER NOT NULL DEFAULT 0,
                        embedding_provider TEXT NOT NULL DEFAULT 'local',
                        embedding_status TEXT NOT NULL DEFAULT 'pending_cloud',
                        UNIQUE (file_id, chunk_index)
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_pending ON file_chunks (embedding_status)")

                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
                        file_id UNINDEXED,
                        chunk_index UNINDEXED,
                        file_name,
                        parent_dir,
                        normalized_tokens,
                        chunk_text,
                        tokenize='unicode61'
                    )
                    """
                )

                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS indexer_config (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        include_paths_json TEXT NOT NULL DEFAULT '[]',
                        exclude_paths_json TEXT NOT NULL DEFAULT '[]',
                        paused INTEGER NOT NULL DEFAULT 0,
                        online_embedding_enabled INTEGER NOT NULL DEFAULT 0,
                        rescan_requested INTEGER NOT NULL DEFAULT 0,
                        online_allowed_at TEXT
                    )
                    """
                )
                if "online_allowed_at" not in {row["name"] for row in conn.execute("PRAGMA table_info(indexer_config)")}:
                    # It used to be on without asking. From now on it is only on after the user turned it on.
                    conn.execute("ALTER TABLE indexer_config ADD COLUMN online_allowed_at TEXT")
                    conn.execute("UPDATE indexer_config SET online_embedding_enabled = 0")
                conn.execute("INSERT OR IGNORE INTO indexer_config (id, online_embedding_enabled) VALUES (1, 0)")
                conn.commit()

    def get_fingerprints(self, device_id: str, paths: List[str]) -> Dict[str, FileFingerprintEntry]:
        if not paths:
            return {}
        out: Dict[str, FileFingerprintEntry] = {}
        with self._lock:
            with self._connect() as conn:
                for i in range(0, len(paths), 400):
                    batch = paths[i:i + 400]
                    placeholders = ",".join("?" for _ in batch)
                    rows = conn.execute(
                        f"SELECT file_path, size_bytes, mtime_ns, file_hash FROM files "
                        f"WHERE device_id = ? AND file_path IN ({placeholders})",
                        [device_id, *batch],
                    ).fetchall()
                    for r in rows:
                        out[r["file_path"]] = FileFingerprintEntry(
                            size_bytes=int(r["size_bytes"] or 0),
                            mtime_ns=int(r["mtime_ns"] or 0),
                            file_hash=str(r["file_hash"] or ""),
                        )
        return out

    def upsert_batch(self, req: FileIndexBatchRequest) -> FileIndexBatchResponse:
        now_iso = datetime.now(timezone.utc).isoformat()
        upserted_files = 0
        upserted_chunks = 0
        skipped = 0

        with self._lock:
            with self._connect() as conn:
                for item in req.items:
                    f = item.file
                    dev = f.device_id or req.device_id or "windows"
                    existing = conn.execute(
                        "SELECT id, size_bytes, mtime_ns, file_hash, content_version FROM files WHERE device_id = ? AND file_path = ?",
                        (dev, f.file_path),
                    ).fetchone()

                    unchanged = (
                        existing is not None
                        and int(existing["size_bytes"] or 0) == f.size_bytes
                        and int(existing["mtime_ns"] or 0) == f.mtime_ns
                    )
                    # A quick look at the name must not replace what was read out of the file before.
                    if unchanged and (
                        int(existing["content_version"] or 0) > f.content_version
                        or (str(existing["file_hash"] or "") == f.file_hash and not item.chunks)
                    ):
                        skipped += 1
                        continue

                    file_id = existing["id"] if existing is not None else (f.id or f"f_{uuid.uuid4().hex[:12]}")
                    ctime_s = f.ctime_utc.isoformat() if f.ctime_utc else None
                    mtime_s = f.mtime_utc.isoformat() if f.mtime_utc else None
                    metadata_s = json.dumps(f.metadata, ensure_ascii=False)
                    indexed_s = (f.last_indexed_at.isoformat() if f.last_indexed_at else now_iso)

                    if existing is None:
                        conn.execute(
                            """
                            INSERT INTO files (
                                id, device_id, file_name, file_path, parent_dir, drive_letter,
                                file_type, media_kind, size_bytes, ctime_utc, mtime_utc, mtime_ns,
                                file_hash, normalized_tokens, index_status, last_indexed_at, metadata_json, content_version
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                file_id, dev, f.file_name, f.file_path, f.parent_dir, f.drive_letter.upper(),
                                f.file_type.lower(), f.media_kind, f.size_bytes, ctime_s, mtime_s, f.mtime_ns,
                                f.file_hash, f.normalized_tokens, f.index_status, indexed_s, metadata_s, f.content_version,
                            ),
                        )
                    else:
                        conn.execute(
                            """
                            UPDATE files SET
                                file_name = ?, parent_dir = ?, drive_letter = ?, file_type = ?,
                                media_kind = ?, size_bytes = ?, ctime_utc = ?, mtime_utc = ?,
                                mtime_ns = ?, file_hash = ?, normalized_tokens = ?, index_status = ?,
                                last_indexed_at = ?, metadata_json = ?, content_version = ?
                            WHERE id = ?
                            """,
                            (
                                f.file_name, f.parent_dir, f.drive_letter.upper(), f.file_type.lower(),
                                f.media_kind, f.size_bytes, ctime_s, mtime_s, f.mtime_ns,
                                f.file_hash, f.normalized_tokens, f.index_status, indexed_s, metadata_s, f.content_version, file_id,
                            ),
                        )

                    # A text that did not change keeps the vector it already has: each one costs quota.
                    known_vectors = {
                        row["chunk_text"]: row
                        for row in conn.execute(
                            "SELECT chunk_text, embedding_json, embedding_provider FROM file_chunks "
                            "WHERE file_id = ? AND embedding_status = 'ready'",
                            (file_id,),
                        )
                    }
                    # Replace chunks & FTS rows cleanly
                    conn.execute("DELETE FROM file_chunks WHERE file_id = ?", (file_id,))
                    conn.execute("DELETE FROM files_fts WHERE file_id = ?", (file_id,))

                    chunks_to_write = item.chunks
                    if not chunks_to_write:
                        # Ensure metadata-only files (videos/images) remain searchable in FTS + vector index
                        summary_txt = f"[File: {f.file_name} | Path: {f.file_path} | Folder: {f.parent_dir}] {f.normalized_tokens}"
                        vec = local_semantic_embedding(summary_txt, dim=256)
                        conn.execute(
                            """
                            INSERT INTO file_chunks (id, file_id, chunk_index, chunk_text, embedding_json, embedding_dim, embedding_provider, embedding_status)
                            VALUES (?, ?, ?, ?, ?, ?, 'local', 'local_only')
                            """,
                            (f"fc_{uuid.uuid4().hex[:12]}", file_id, 0, summary_txt, json.dumps(vec), len(vec)),
                        )
                        conn.execute(
                            "INSERT INTO files_fts (file_id, chunk_index, file_name, parent_dir, normalized_tokens, chunk_text) VALUES (?, ?, ?, ?, ?, ?)",
                            (file_id, 0, f.file_name, f.parent_dir, f.normalized_tokens, summary_txt),
                        )
                        upserted_chunks += 1
                    else:
                        for ch in chunks_to_write:
                            known = None if ch.embedding else known_vectors.get(ch.chunk_text)
                            if known is not None:
                                ch = ch.model_copy(update={
                                    "embedding": json.loads(known["embedding_json"]),
                                    "embedding_provider": known["embedding_provider"], "embedding_status": "ready",
                                })
                            vec = ch.embedding if ch.embedding else local_semantic_embedding(ch.chunk_text, dim=256)
                            conn.execute(
                                """
                                INSERT INTO file_chunks (id, file_id, chunk_index, chunk_text, embedding_json, embedding_dim, embedding_provider, embedding_status)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    f"fc_{uuid.uuid4().hex[:12]}",
                                    file_id,
                                    ch.chunk_index,
                                    ch.chunk_text,
                                    json.dumps(vec),
                                    len(vec),
                                    ch.embedding_provider,
                                    ch.embedding_status,
                                ),
                            )
                            conn.execute(
                                "INSERT INTO files_fts (file_id, chunk_index, file_name, parent_dir, normalized_tokens, chunk_text) VALUES (?, ?, ?, ?, ?, ?)",
                                (file_id, ch.chunk_index, f.file_name, f.parent_dir, f.normalized_tokens, ch.chunk_text),
                            )
                            upserted_chunks += 1
                    upserted_files += 1
                conn.commit()
            self._vectors = None
        return FileIndexBatchResponse(
            upserted_files=upserted_files,
            upserted_chunks=upserted_chunks,
            skipped_unchanged=skipped,
        )

    def prune_missing(self, device_id: str, missing_paths: List[str]) -> int:
        if not missing_paths:
            return 0
        removed = 0

        def _escape_like(s: str) -> str:
            return s.replace("!", "!!").replace("%", "!%").replace("_", "!_")

        with self._lock:
            with self._connect() as conn:
                for p in missing_paths:
                    norm = str(p).rstrip("\\/")
                    if not norm:
                        continue
                    prefix_bs = _escape_like(norm) + "\\%"
                    prefix_fs = _escape_like(norm) + "/%"
                    rows = conn.execute(
                        """
                        SELECT id FROM files
                        WHERE device_id = ?
                          AND (file_path = ? OR file_path = ? OR file_path LIKE ? ESCAPE '!' OR file_path LIKE ? ESCAPE '!')
                        """,
                        (device_id, p, norm, prefix_bs, prefix_fs),
                    ).fetchall()
                    for row in rows:
                        conn.execute("DELETE FROM file_chunks WHERE file_id = ?", (row["id"],))
                        conn.execute("DELETE FROM files_fts WHERE file_id = ?", (row["id"],))
                        conn.execute("DELETE FROM files WHERE id = ?", (row["id"],))
                        removed += 1
                conn.commit()
            self._vectors = None
        return removed

    def unread(self, device_id: str, limit: int = 20, *, visited_only: bool = False) -> FileUnreadResponse:
        """What the agent should read next: visited files, then documents and screenshots, camera photos last."""
        if visited_only:
            where, params = "device_id = ? AND visit_pending = 1", [device_id]
        else:
            kinds = ",".join("?" for _ in _READABLE_KINDS)
            where = f"device_id = ? AND content_version < ? AND media_kind IN ({kinds})"
            params = [device_id, CONTENT_VERSION, *_READABLE_KINDS]
        with self._lock, closing(self._connect()) as conn:
            config = conn.execute("SELECT exclude_paths_json FROM indexer_config WHERE id = 1").fetchone()
            for folder in json.loads(config["exclude_paths_json"]) if config else []:
                where += " AND substr(lower(file_path), 1, ?) != ?"
                params += [len(folder), folder.lower()]
            total = conn.execute(f"SELECT COUNT(*) FROM files WHERE {where}", params).fetchone()[0]
            rows = conn.execute(
                f"""
                SELECT file_path, media_kind, visit_pending AS visited FROM files WHERE {where}
                ORDER BY (media_kind = 'document') DESC, (file_type IN ('png', 'webp')) DESC, (media_kind = 'image') DESC, mtime_utc DESC
                LIMIT ?
                """,
                (*params, limit),
            ).fetchall()
        return FileUnreadResponse(items=[FileUnreadItem(**dict(r)) for r in rows], total=int(total))

    def mark_visited(self, device_id: str, file_path: str) -> bool:
        """Remembers the use of a file. One that is not indexed yet gets an entry that the agent fills in or removes."""
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, closing(self._connect()) as conn, conn:
            if not device_id:
                row = conn.execute("SELECT device_id FROM files GROUP BY device_id ORDER BY COUNT(*) DESC LIMIT 1").fetchone()
                device_id = row["device_id"] if row else "windows"
            path = PureWindowsPath(file_path)
            conn.execute(
                """
                INSERT INTO files (id, device_id, file_name, file_path, parent_dir, drive_letter, file_type, media_kind,
                                   last_indexed_at, visited_at, visit_count, visit_pending)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'other', ?, ?, 1, 1)
                ON CONFLICT (device_id, file_path) DO UPDATE SET
                    visited_at = excluded.visited_at, visit_count = visit_count + 1, visit_pending = 1
                """,
                (
                    f"f_{uuid.uuid4().hex[:12]}", device_id, path.name, str(path), str(path.parent), path.drive.rstrip(":").upper(),
                    path.suffix.lstrip(".").lower(), now, now,
                ),
            )
        return True

    def visit_done(self, device_id: str, file_path: str) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute("UPDATE files SET visit_pending = 0 WHERE device_id = ? AND file_path = ?", (device_id, file_path))

    def content(self, device_id: str, file_path: str) -> Optional[FileContentResponse]:
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM files WHERE file_path = ? AND device_id = COALESCE(NULLIF(?, ''), device_id)", (file_path, device_id)
            ).fetchone()
            if row is None:
                return None
            chunks = conn.execute(
                "SELECT chunk_text, embedding_status FROM file_chunks WHERE file_id = ? ORDER BY chunk_index", (row["id"],)
            ).fetchall()
        return FileContentResponse(
            file=self._row_to_file(row),
            chunks=[c["chunk_text"] for c in chunks],
            embedded=bool(chunks) and all(c["embedding_status"] == "ready" for c in chunks),
        )

    def _closest_in_meaning(self, query: List[float]) -> Dict[str, float]:
        """The files with the most similar text, whatever words they use. Compares with every stored model vector."""
        with self._lock:
            if self._vectors is None or self._vectors[1].shape[1:] != (len(query),):
                with closing(self._connect()) as conn:
                    rows = conn.execute(
                        "SELECT file_id, embedding_json FROM file_chunks WHERE embedding_status = 'ready' AND embedding_dim = ?",
                        (len(query),),
                    ).fetchall()
                matrix = np.array([json.loads(r["embedding_json"]) for r in rows], dtype=np.float32).reshape(len(rows), len(query))
                lengths = np.linalg.norm(matrix, axis=1, keepdims=True)
                self._vectors = [r["file_id"] for r in rows], matrix / np.where(lengths == 0, 1, lengths)
            file_ids, matrix = self._vectors
        wanted = np.array(query, dtype=np.float32)
        length = float(np.linalg.norm(wanted))
        if not file_ids or not length:
            return {}
        similarity = matrix @ (wanted / length)
        best: Dict[str, float] = {}
        for i in np.argsort(-similarity):
            if similarity[i] < _CLOSE_IN_MEANING or len(best) >= _MOST_BY_MEANING:
                break
            best.setdefault(file_ids[i], float(similarity[i]))
        return best

    def get_pending_cloud_chunks(self, limit: int = 50) -> FilePendingEmbeddingsResponse:
        with self._lock:
            with self._connect() as conn:
                tot = conn.execute(
                    "SELECT COUNT(*) AS c FROM file_chunks WHERE embedding_status = 'pending_cloud'"
                ).fetchone()["c"]
                rows = conn.execute(
                    """
                    SELECT fc.id AS chunk_id, fc.file_id, f.file_path, fc.chunk_index, fc.chunk_text
                    FROM file_chunks fc
                    JOIN files f ON f.id = fc.file_id
                    WHERE fc.embedding_status = 'pending_cloud'
                    ORDER BY (f.visited_at IS NOT NULL) DESC, (f.media_kind = 'document') DESC, f.mtime_utc DESC, fc.chunk_index ASC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
                items = [
                    FilePendingChunkItem(
                        chunk_id=r["chunk_id"],
                        file_id=r["file_id"],
                        file_path=r["file_path"],
                        chunk_index=int(r["chunk_index"]),
                        chunk_text=r["chunk_text"],
                    )
                    for r in rows
                ]
        return FilePendingEmbeddingsResponse(items=items, total_pending=int(tot or 0))

    def commit_cloud_embeddings(self, updates: List[FileChunkEmbeddingPatch]) -> int:
        if not updates:
            return 0
        count = 0
        with self._lock:
            with self._connect() as conn:
                for up in updates:
                    cur = conn.execute(
                        """
                        UPDATE file_chunks
                        SET embedding_json = ?, embedding_dim = ?, embedding_provider = ?, embedding_status = 'ready'
                        WHERE id = ?
                        """,
                        (json.dumps(up.embedding), len(up.embedding), up.embedding_provider, up.chunk_id),
                    )
                    count += cur.rowcount
                conn.commit()
            self._vectors = None
        return count

    @staticmethod
    def _row_to_file(r: sqlite3.Row) -> IndexedFileRecord:
        return IndexedFileRecord(
            id=r["id"],
            device_id=r["device_id"],
            file_name=r["file_name"],
            file_path=r["file_path"],
            parent_dir=r["parent_dir"],
            drive_letter=r["drive_letter"],
            file_type=r["file_type"],
            media_kind=r["media_kind"],
            size_bytes=int(r["size_bytes"] or 0),
            ctime_utc=_parse_iso(r["ctime_utc"]),
            mtime_utc=_parse_iso(r["mtime_utc"]),
            mtime_ns=int(r["mtime_ns"] or 0),
            file_hash=r["file_hash"],
            normalized_tokens=r["normalized_tokens"],
            index_status=r["index_status"],
            last_indexed_at=_parse_iso(r["last_indexed_at"]),
            metadata=json.loads(r["metadata_json"] or "{}"),
            content_version=int(r["content_version"] or 0),
            visited_at=_parse_iso(r["visited_at"]),
            visit_count=int(r["visit_count"] or 0),
        )

    def hybrid_search(self, req: FileHybridSearchRequest) -> FileHybridSearchResponse:
        norm_q, episode_codes = normalize_media_query_tokens(req.query)
        q_tokens = tokenize_text(f"{req.query} {norm_q} {' '.join(episode_codes)}")
        folder_tokens = tokenize_text(req.folder_hint or "")
        by_meaning = self._closest_in_meaning(req.query_embedding) if req.query_embedding else {}
        q_local_vec = local_semantic_embedding(f"{req.query} {norm_q} {' '.join(episode_codes)}", dim=256)

        with self._lock:
            with self._connect() as conn:
                total_files = int(conn.execute("SELECT COUNT(*) AS c FROM files").fetchone()["c"] or 0)
                if total_files == 0:
                    return FileHybridSearchResponse(query=req.query, results=[], total_indexed_files=0)

                # Build optional SQL metadata filter
                clauses: List[str] = [f"lower(f.file_name) NOT IN ({','.join('?' for _ in _SYSTEM_FILES)})"]
                params: List[Any] = list(_SYSTEM_FILES)
                if req.drive_letter and req.drive_letter.strip():
                    clauses.append("f.drive_letter = ?")
                    params.append(req.drive_letter.strip().rstrip(":").upper())
                if req.file_type and req.file_type.strip():
                    clauses.append("f.file_type = ?")
                    params.append(req.file_type.strip().lstrip(".").lower())
                if req.media_kind and req.media_kind.strip():
                    clauses.append("f.media_kind = ?")
                    params.append(req.media_kind.strip().lower())
                if req.date_from is not None:
                    clauses.append("f.mtime_utc >= ?")
                    params.append(req.date_from.astimezone(timezone.utc).isoformat())
                if req.date_to is not None:
                    clauses.append("f.mtime_utc <= ?")
                    params.append(req.date_to.astimezone(timezone.utc).isoformat())

                where_sql = (" AND " + " AND ".join(clauses)) if clauses else ""

                # Stage A: FTS5 fast candidate lookup (OR prefix across tokens)
                fts_ids: Dict[str, float] = {}
                clean_fts_tokens = [t.replace('"', "") for t in q_tokens]
                clean_fts_tokens = [t for t in clean_fts_tokens if len(t) >= 2]
                if clean_fts_tokens:
                    fts_expr = " OR ".join(f'"{t}"*' for t in clean_fts_tokens[:10])
                    try:
                        fts_rows = conn.execute(
                            f"""
                            SELECT f.id, bm25(files_fts) AS rank_score
                            FROM files_fts
                            JOIN files f ON f.id = files_fts.file_id
                            WHERE files_fts MATCH ? {where_sql}
                            ORDER BY rank_score ASC
                            LIMIT 120
                            """,
                            [fts_expr, *params],
                        ).fetchall()
                        best_rank = float(fts_rows[0]["rank_score"] or 0.0) if fts_rows else 0.0
                        for fr in fts_rows:
                            fid = fr["id"]
                            if fid not in fts_ids:
                                fts_ids[fid] = _relevance_from_bm25(float(fr["rank_score"] or 0.0), best_rank)
                    except Exception:
                        pass

                # Stage B: Pull FTS candidates + top recent/filtered files so fuzzy folder matches never miss
                cand_rows: List[sqlite3.Row] = []
                seen_fids: set[str] = set()
                if fts_ids:
                    ph = ",".join("?" for _ in fts_ids)
                    for r in conn.execute(f"SELECT * FROM files f WHERE f.id IN ({ph})", list(fts_ids.keys())).fetchall():
                        cand_rows.append(r)
                        seen_fids.add(r["id"])

                close_ids = [fid for fid in by_meaning if fid not in seen_fids]
                if close_ids:
                    ph = ",".join("?" for _ in close_ids)
                    for r in conn.execute(f"SELECT * FROM files f WHERE f.id IN ({ph}){where_sql}", [*close_ids, *params]).fetchall():
                        cand_rows.append(r)
                        seen_fids.add(r["id"])

                extra_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
                for r in conn.execute(
                    f"SELECT * FROM files f {extra_sql} ORDER BY f.mtime_utc DESC LIMIT 250",
                    params,
                ).fetchall():
                    if r["id"] not in seen_fids:
                        cand_rows.append(r)
                        seen_fids.add(r["id"])

                # Fetch chunks for candidate files
                chunks_by_file: Dict[str, List[sqlite3.Row]] = {}
                if cand_rows:
                    cand_ids = [r["id"] for r in cand_rows]
                    for i in range(0, len(cand_ids), 250):
                        sub = cand_ids[i:i + 250]
                        ph = ",".join("?" for _ in sub)
                        for cr in conn.execute(f"SELECT * FROM file_chunks WHERE file_id IN ({ph})", sub).fetchall():
                            chunks_by_file.setdefault(cr["file_id"], []).append(cr)

        # Rank all candidate files in Python using 4 signals
        scored: List[FileHybridMatch] = []
        hint_low = (req.folder_hint or "").lower().strip()
        combined_q = " ".join(q_tokens) or req.query.lower()

        for row in cand_rows:
            f_rec = self._row_to_file(row)
            meta_hay = f"{f_rec.file_name} {f_rec.parent_dir} {f_rec.normalized_tokens}".lower()
            reasons: List[str] = []

            lex_meta = lexical_overlap_score(combined_q, meta_hay)
            fts_sig = fts_ids.get(f_rec.id, 0.0)

            # Fuzzy folder/name similarity (handles 'One Punch Man' vs 'One Punch Men')
            fuzzy_sig = 0.0
            folder_parts = [p.lower() for p in Path(f_rec.parent_dir).parts if len(p) > 2]
            if hint_low:
                for fp in folder_parts + [f_rec.file_name.lower()]:
                    fuzzy_sig = max(fuzzy_sig, difflib.SequenceMatcher(None, hint_low, fp).ratio())
            elif folder_tokens:
                hint_joined = " ".join(folder_tokens)
                for fp in folder_parts:
                    fuzzy_sig = max(fuzzy_sig, difflib.SequenceMatcher(None, hint_joined, fp).ratio())
            else:
                for fp in folder_parts:
                    if any(len(t) >= 4 and (t in fp or difflib.SequenceMatcher(None, t, fp).ratio() >= 0.78) for t in q_tokens):
                        fuzzy_sig = max(fuzzy_sig, 0.80)

            # Episode exact boost (S01E09 vs season 1 episode 9)
            ep_bonus = 0.0
            if episode_codes:
                for code in episode_codes:
                    if code in meta_hay:
                        ep_bonus = 0.45
                        reasons.append(f"episode:{code}")
                        break
                # Strong penalty if query asked for specific SxxEyy and another episode doesn't contain it
                if ep_bonus == 0.0 and re.search(r"s\d{2}e\d{2}", meta_hay):
                    ep_bonus = -0.25

            # Vector + snippet score across chunks
            best_chunk_text: Optional[str] = None
            best_vec_sim = 0.0
            best_chunk_lex = 0.0
            for ch in chunks_by_file.get(f_rec.id, []):
                ch_txt = str(ch["chunk_text"] or "")
                ch_lex = lexical_overlap_score(combined_q, ch_txt)
                vec_sim = 0.0
                if ch["embedding_json"]:
                    try:
                        c_vec = json.loads(ch["embedding_json"])
                        if req.query_embedding and len(req.query_embedding) == len(c_vec):
                            vec_sim = max(0.0, cosine_similarity(req.query_embedding, c_vec))
                        elif len(c_vec) == len(q_local_vec):
                            vec_sim = max(0.0, cosine_similarity(q_local_vec, c_vec))
                    except Exception:
                        pass
                ch_score = 0.65 * vec_sim + 0.35 * ch_lex
                if best_chunk_text is None or ch_score > (0.65 * best_vec_sim + 0.35 * best_chunk_lex):
                    best_chunk_text = ch_txt
                    best_vec_sim = vec_sim
                    best_chunk_lex = ch_lex

            if fts_sig > 0:
                reasons.append("fts")
            if fuzzy_sig >= 0.72:
                reasons.append("fuzzy_folder")
            if best_vec_sim >= 0.35:
                reasons.append("semantic_vector")

            meaning = by_meaning.get(f_rec.id, 0.0)
            if meaning:
                reasons.append("meaning")

            total_score = (
                0.35 * lex_meta
                + 0.25 * max(fts_sig, best_chunk_lex)
                + 0.22 * best_vec_sim
                + 0.18 * fuzzy_sig
                + ep_bonus
                + (0.2 + (meaning - _CLOSE_IN_MEANING) if meaning else 0.0)
            )
            if total_score >= 0.18 or fts_sig > 0 or fuzzy_sig >= 0.75 or meaning:
                scored.append(
                    FileHybridMatch(
                        file=f_rec,
                        matched_chunk=(_snippet_around_match(best_chunk_text, q_tokens) if best_chunk_text else None),
                        score=round(max(0.0, min(1.5, total_score)), 4),
                        match_reasons=reasons,
                    )
                )

        scored.sort(key=lambda m: m.score, reverse=True)
        return FileHybridSearchResponse(
            query=req.query,
            results=scored[: req.limit],
            total_indexed_files=total_files,
        )

    def get_stats(self) -> FileIndexStatsResponse:
        with self._lock:
            with self._connect() as conn:
                tot_files = int(conn.execute("SELECT COUNT(*) AS c FROM files").fetchone()["c"] or 0)
                tot_chunks = int(conn.execute("SELECT COUNT(*) AS c FROM file_chunks").fetchone()["c"] or 0)
                cloud_done = int(
                    conn.execute("SELECT COUNT(*) AS c FROM file_chunks WHERE embedding_status = 'ready'").fetchone()["c"] or 0
                )
                pending = int(
                    conn.execute("SELECT COUNT(*) AS c FROM file_chunks WHERE embedding_status = 'pending_cloud'").fetchone()["c"] or 0
                )
                drv_rows = conn.execute("SELECT DISTINCT drive_letter FROM files WHERE drive_letter != '' ORDER BY drive_letter").fetchall()
                kind_rows = conn.execute("SELECT media_kind, COUNT(*) AS c FROM files GROUP BY media_kind").fetchall()
                kinds = ",".join("?" for _ in _READABLE_KINDS)
                unread = conn.execute(
                    f"SELECT COUNT(*) FROM files WHERE content_version < ? AND media_kind IN ({kinds})", (CONTENT_VERSION, *_READABLE_KINDS)
                ).fetchone()[0]
                with_text = conn.execute(
                    "SELECT COUNT(*) FROM files WHERE media_kind = 'image' AND json_extract(metadata_json, '$.read_by') IS NOT NULL"
                ).fetchone()[0]
                last_row = conn.execute("SELECT MAX(last_indexed_at) AS ts FROM files").fetchone()
                cfg = conn.execute("SELECT * FROM indexer_config WHERE id = 1").fetchone()

        return FileIndexStatsResponse(
            backend=self.backend_name,
            total_files=tot_files,
            total_chunks=tot_chunks,
            cloud_embedded_chunks=cloud_done,
            pending_cloud_chunks=pending,
            unread_files=int(unread),
            image_text_files=int(with_text),
            drives=[r["drive_letter"] for r in drv_rows],
            media_counts={r["media_kind"]: int(r["c"]) for r in kind_rows},
            last_indexed_at=_parse_iso(last_row["ts"]) if last_row and last_row["ts"] else None,
            paused=bool(cfg["paused"]) if cfg else False,
            online_embedding_enabled=bool(cfg["online_embedding_enabled"]) if cfg else False,
            include_paths=json.loads(cfg["include_paths_json"]) if cfg else [],
            exclude_paths=json.loads(cfg["exclude_paths_json"]) if cfg else [],
            rescan_requested=bool(cfg["rescan_requested"]) if cfg else False,
        )

    def patch_config(self, patch: FileIndexConfigPatch, *, clear_rescan: bool = False) -> FileIndexStatsResponse:
        with self._lock:
            with self._connect() as conn:
                if patch.include_paths is not None:
                    clean = [str(p).strip() for p in patch.include_paths if str(p).strip()]
                    conn.execute("UPDATE indexer_config SET include_paths_json = ? WHERE id = 1", (json.dumps(clean),))
                if patch.exclude_paths is not None:
                    clean = [str(p).strip() for p in patch.exclude_paths if str(p).strip()]
                    conn.execute("UPDATE indexer_config SET exclude_paths_json = ? WHERE id = 1", (json.dumps(clean),))
                if patch.paused is not None:
                    conn.execute("UPDATE indexer_config SET paused = ? WHERE id = 1", (1 if patch.paused else 0,))
                if patch.online_embedding_enabled is not None:
                    conn.execute(
                        "UPDATE indexer_config SET online_embedding_enabled = ?, online_allowed_at = ? WHERE id = 1",
                        (int(patch.online_embedding_enabled), datetime.now(timezone.utc).isoformat() if patch.online_embedding_enabled else None),
                    )
                if patch.trigger_rescan is True:
                    conn.execute("UPDATE indexer_config SET rescan_requested = 1 WHERE id = 1")
                elif clear_rescan:
                    conn.execute("UPDATE indexer_config SET rescan_requested = 0 WHERE id = 1")
                conn.commit()
        return self.get_stats()

    def browse_files(
        self,
        *,
        drive_letter: Optional[str] = None,
        media_kind: Optional[str] = None,
        query: Optional[str] = None,
        limit: int = 80,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Fast paginated browse of indexed files for the Flutter FileIndexExplorer."""
        clauses: List[str] = []
        params: List[Any] = []
        if drive_letter and drive_letter.strip():
            clauses.append("UPPER(drive_letter) = ?")
            params.append(drive_letter.strip().upper()[:1])
        if media_kind and media_kind.strip() and media_kind.strip().lower() != "all":
            clauses.append("LOWER(media_kind) = ?")
            params.append(media_kind.strip().lower())
        if query and query.strip():
            like_q = f"%{query.strip().lower()}%"
            clauses.append(
                "(LOWER(file_name) LIKE ? OR LOWER(parent_dir) LIKE ? OR LOWER(normalized_tokens) LIKE ? "
                "OR id IN (SELECT file_id FROM file_chunks WHERE LOWER(chunk_text) LIKE ?))"
            )
            params.extend([like_q, like_q, like_q, like_q])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        lim = max(1, min(limit, 200))
        off = max(0, offset)

        with self._lock:
            with self._connect() as conn:
                total = int(conn.execute(f"SELECT COUNT(*) AS c FROM files {where_sql}", params).fetchone()["c"] or 0)
                rows = conn.execute(
                    f"""
                    SELECT f.*,
                           (SELECT COUNT(*) FROM file_chunks c WHERE c.file_id = f.id) AS chunk_count,
                           (SELECT COUNT(*) FROM file_chunks c WHERE c.file_id = f.id AND c.embedding_status = 'ready') AS vector_count
                    FROM files f
                    {where_sql}
                    ORDER BY f.mtime_utc DESC
                    LIMIT ? OFFSET ?
                    """,
                    [*params, lim, off],
                ).fetchall()

        items = [
            {
                "id": r["id"],
                "file_name": r["file_name"],
                "file_path": r["file_path"],
                "parent_dir": r["parent_dir"],
                "drive_letter": r["drive_letter"],
                "file_type": r["file_type"],
                "media_kind": r["media_kind"],
                "size_bytes": int(r["size_bytes"] or 0),
                "mtime_utc": r["mtime_utc"],
                "index_status": r["index_status"],
                "metadata": json.loads(r["metadata_json"] or "{}"),
                "content_version": int(r["content_version"] or 0),
                "visited_at": r["visited_at"],
                "visit_count": int(r["visit_count"] or 0),
                "chunk_count": int(r["chunk_count"] or 0),
                "vector_count": int(r["vector_count"] or 0),
            }
            for r in rows
        ]
        return {"total": total, "limit": lim, "offset": off, "items": items}

    def get_file_chunks(self, file_id: str) -> List[Dict[str, Any]]:
        """Returns extracted text chunks & embedding statuses for a single indexed file."""
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT id, file_id, chunk_index, chunk_text, embedding_provider, embedding_status
                    FROM file_chunks
                    WHERE file_id = ?
                    ORDER BY chunk_index ASC
                    LIMIT 60
                    """,
                    (file_id,),
                ).fetchall()
        return [
            {
                "id": r["id"],
                "file_id": r["file_id"],
                "chunk_index": int(r["chunk_index"] or 0),
                "chunk_text": r["chunk_text"] or "",
                "embedding_provider": r["embedding_provider"] or "local",
                "embedding_status": r["embedding_status"] or "local_only",
            }
            for r in rows
        ]


sqlite_file_index = SqliteFileIndexRepository()
