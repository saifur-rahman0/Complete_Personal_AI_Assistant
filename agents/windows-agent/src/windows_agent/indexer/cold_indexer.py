from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import string
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
import httpx

from contracts.files.index_models import (
    FileChunkEmbeddingPatch,
    FileChunkRecord,
    FileCommitEmbeddingsRequest,
    FileFingerprintCheckRequest,
    FileIndexBatchRequest,
    FilePendingChunkItem,
    FilePruneMissingRequest,
    IndexedFileRecord,
    IndexedFileUpsertItem,
)
from windows_agent.config import settings
from windows_agent.indexer.extractors import (
    CONTENT_EXTRACTABLE_EXTS,
    build_normalized_tokens,
    classify_media_kind,
    compute_fast_fingerprint,
    extract_file_chunks,
)
from windows_agent.tools.telemetry_tools import telemetry_tools

logger = logging.getLogger("windows_agent.indexer")

_SKIP_DIR_NAMES = {
    ".git", ".svn", ".hg", "node_modules", ".venv", "venv", "env",
    "__pycache__", "site-packages", "$recycle.bin", "system volume information",
    "recovery", "appdata", ".dart_tool", "build", "dist", "obj", "bin",
    "windows", "program files", "program files (x86)", "programdata",
}


class QuotaSafeCloudEmbedder:
    """
    Batches up to 40 document chunks per Gemini :batchEmbedContents API call (768d)
    with strict RPM/RPD pacing and automatic backoff on 429/503 so free-tier quota
    is never exhausted by background scanning.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_call_mono: float = 0.0
        self._cooldown_until: float = 0.0
        self._day_key: str = ""
        self._daily_calls: int = 0

    def can_embed_now(self) -> bool:
        if not settings.ONLINE_FILE_EMBEDDING or not settings.GEMINI_API_KEY:
            return False
        now = time.monotonic()
        with self._lock:
            if now < self._cooldown_until:
                return False
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            if self._day_key != today:
                self._day_key = today
                self._daily_calls = 0
            return self._daily_calls < max(1, int(settings.EMBED_MAX_RPD))

    def embed_batch(self, items: List[FilePendingChunkItem]) -> List[FileChunkEmbeddingPatch]:
        if not items or not self.can_embed_now():
            return []

        min_interval = 60.0 / max(1, int(settings.EMBED_MAX_RPM))
        with self._lock:
            elapsed = time.monotonic() - self._last_call_mono
            if elapsed < min_interval:
                time.sleep(min_interval - elapsed)
            self._last_call_mono = time.monotonic()
            self._daily_calls += 1

        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": settings.GEMINI_API_KEY or "",
        }
        models = list(dict.fromkeys([
            settings.GEMINI_EMBED_MODEL or "gemini-embedding-001",
            "gemini-embedding-001",
            "text-embedding-004",
        ]))
        for model_name in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:batchEmbedContents"
            payload = {
                "requests": [
                    {
                        "model": f"models/{model_name}",
                        "content": {"parts": [{"text": it.chunk_text[:4500]}]},
                        "taskType": "RETRIEVAL_DOCUMENT",
                        "outputDimensionality": 768,
                    }
                    for it in items
                ]
            }
            try:
                with httpx.Client(timeout=15.0, headers=headers) as client:
                    resp = client.post(url, json=payload)
                    if resp.status_code in (429, 503, 500):
                        with self._lock:
                            self._cooldown_until = time.monotonic() + (180.0 if resp.status_code == 429 else 45.0)
                        logger.info("Gemini batchEmbedContents %s -> backing off safely.", resp.status_code)
                        return []
                    if resp.status_code == 404:
                        continue
                    resp.raise_for_status()
                    embeddings = resp.json().get("embeddings") or []
                    patches: List[FileChunkEmbeddingPatch] = []
                    for item, emb_obj in zip(items, embeddings):
                        vals = emb_obj.get("values") or []
                        if vals:
                            patches.append(
                                FileChunkEmbeddingPatch(
                                    chunk_id=item.chunk_id,
                                    embedding=vals,
                                    embedding_provider="gemini",
                                )
                            )
                    return patches
            except Exception as e:
                logger.debug("batchEmbedContents failed on %s: %s", model_name, e)
                with self._lock:
                    self._cooldown_until = time.monotonic() + 30.0
                return []
        return []


class ColdFileIndexer:
    """
    Low-priority background cold indexer scanning configured user directories and local drives,
    pushing incremental metadata/chunk batches to automation-service while pacing cloud embeddings.
    """

    def __init__(self) -> None:
        self.running = False
        self._thread: Optional[threading.Thread] = None
        self._cloud_embedder = QuotaSafeCloudEmbedder()
        self._last_report_mono: float = 0.0

    def _report_worker_activity(
        self,
        state: str,
        *,
        task_title: Optional[str] = None,
        summary: Optional[str] = None,
        force: bool = False,
    ) -> None:
        now = time.monotonic()
        if not force and state == "working" and (now - self._last_report_mono) < 4.5:
            return
        self._last_report_mono = now
        try:
            with httpx.Client(base_url=settings.ROUTER_SERVICE_URL, timeout=1.5) as client:
                client.post(
                    "/api/v1/router/agents/worker-report",
                    json={
                        "role": "file_agent",
                        "state": state,
                        "task_id": "idx_bg",
                        "task_title": task_title,
                        "summary": summary,
                    },
                )
        except Exception:
            pass

    @staticmethod
    def _lower_thread_priority() -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes
            handle = ctypes.windll.kernel32.GetCurrentThread()
            # THREAD_PRIORITY_BELOW_NORMAL = -1
            ctypes.windll.kernel32.SetThreadPriority(handle, -1)
        except Exception:
            pass

    def _is_resource_constrained(self) -> bool:
        try:
            cpu = telemetry_tools.get_cpu_utilization()
            if cpu >= float(settings.CPU_PAUSE_THRESHOLD):
                return True
            bat, charging = telemetry_tools.get_battery_info()
            if bat is not None and not charging and bat <= 22:
                return True
        except Exception:
            pass
        return False

    def _fetch_remote_config(self) -> Dict[str, Any]:
        try:
            with httpx.Client(base_url=settings.AUTOMATION_SERVICE_URL, timeout=3.0) as client:
                r = client.get("/api/v1/files/index/stats")
                if r.status_code == 200:
                    data = r.json()
                    settings.save_index_preferences({
                        "include_paths": data.get("include_paths", []),
                        "exclude_paths": data.get("exclude_paths", []),
                        "paused": bool(data.get("paused", False)),
                    })
                    return data
        except Exception:
            pass
        return {
            **settings.load_index_preferences(),
            "online_embedding_enabled": settings.ONLINE_FILE_EMBEDDING,
            "rescan_requested": False,
        }

    def get_scan_roots(self, cfg: Dict[str, Any]) -> Tuple[List[Path], List[Path]]:
        roots: List[Path] = []
        seen: set[str] = set()

        def _add(p: Path) -> None:
            try:
                res = p.resolve()
                key = str(res).lower()
                if res.exists() and res.is_dir() and key not in seen:
                    seen.add(key)
                    roots.append(res)
            except OSError:
                pass

        user_home = Path.home()
        for sub in ("Downloads", "Documents", "Desktop", "Videos", "Pictures", "Music"):
            _add(user_home / sub)

        if sys.platform == "win32":
            sys_drive = os.environ.get("SystemDrive", "C:").rstrip("\\/").upper()
            for letter in string.ascii_uppercase:
                if f"{letter}:" == sys_drive or letter == "C":
                    continue
                _add(Path(f"{letter}:\\"))

        for raw_inc in cfg.get("include_paths", []):
            _add(Path(raw_inc))

        excludes: List[Path] = []
        for raw_exc in cfg.get("exclude_paths", []):
            try:
                excludes.append(Path(raw_exc).resolve())
            except OSError:
                continue
        return roots, excludes

    @staticmethod
    def _is_excluded(path_obj: Path, excludes: List[Path]) -> bool:
        for ex in excludes:
            try:
                if path_obj == ex or path_obj.is_relative_to(ex):
                    return True
            except Exception:
                continue
        return False

    def _build_upsert_item(self, file_path: Path, st: os.stat_result) -> IndexedFileUpsertItem:
        ext = file_path.suffix.lower()
        size_bytes = int(st.st_size)
        mtime_ns = int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9)))
        mtime_dt = datetime.fromtimestamp(st.st_mtime, timezone.utc)
        ctime_dt = datetime.fromtimestamp(st.st_ctime, timezone.utc)
        media_kind = classify_media_kind(ext)
        norm_tokens = build_normalized_tokens(file_path)

        is_doc = ext in CONTENT_EXTRACTABLE_EXTS and size_bytes <= 25 * 1024 * 1024
        file_hash = compute_fast_fingerprint(file_path, size_bytes, mtime_ns, hash_content=is_doc)
        chunk_texts, needs_cloud = extract_file_chunks(
            file_path,
            size_bytes=size_bytes,
            mtime_utc=mtime_dt,
            normalized_tokens=norm_tokens,
        )
        chunks = [
            FileChunkRecord(
                chunk_index=i,
                chunk_text=txt,
                embedding=None,
                embedding_provider="local",
                embedding_status="pending_cloud" if needs_cloud else "local_only",
            )
            for i, txt in enumerate(chunk_texts)
        ]

        drive = (file_path.drive or "").rstrip("\\/:").upper()
        rec = IndexedFileRecord(
            device_id=settings.DEVICE_ID,
            file_name=file_path.name,
            file_path=str(file_path),
            parent_dir=str(file_path.parent),
            drive_letter=drive,
            file_type=ext.lstrip("."),
            media_kind=media_kind,
            size_bytes=size_bytes,
            ctime_utc=ctime_dt,
            mtime_utc=mtime_dt,
            mtime_ns=mtime_ns,
            file_hash=file_hash,
            normalized_tokens=norm_tokens,
            index_status="indexed" if chunks else "metadata_only",
        )
        return IndexedFileUpsertItem(file=rec, chunks=chunks)

    def _upload_batch(self, items: List[IndexedFileUpsertItem]) -> None:
        if not items:
            return
        try:
            with httpx.Client(base_url=settings.AUTOMATION_SERVICE_URL, timeout=15.0) as client:
                client.post(
                    "/api/v1/files/index/batch",
                    json=FileIndexBatchRequest(device_id=settings.DEVICE_ID, items=items).model_dump(mode="json"),
                )
        except Exception as e:
            logger.debug("Cold indexer batch upload skipped: %s", e)

    def _check_existing_fingerprints(self, paths: List[str]) -> Dict[str, Tuple[int, int]]:
        try:
            with httpx.Client(base_url=settings.AUTOMATION_SERVICE_URL, timeout=8.0) as client:
                r = client.post(
                    "/api/v1/files/index/fingerprints",
                    json=FileFingerprintCheckRequest(device_id=settings.DEVICE_ID, paths=paths).model_dump(mode="json"),
                )
                if r.status_code == 200:
                    fps = r.json().get("fingerprints") or {}
                    return {k: (int(v["size_bytes"]), int(v["mtime_ns"])) for k, v in fps.items()}
        except Exception:
            pass
        return {}

    def index_directory_now(self, directory_path: str | Path, *, max_files: int = 250) -> int:
        """Fast synchronous/on-demand indexing of a freshly visited folder."""
        target = Path(directory_path).resolve()
        if not target.is_dir():
            return 0
        candidates: List[Tuple[Path, os.stat_result]] = []
        for entry in target.iterdir():
            if len(candidates) >= max_files:
                break
            try:
                if entry.is_file():
                    candidates.append((entry.resolve(), entry.stat()))
            except OSError:
                continue
        if not candidates:
            return 0
        fp_map = self._check_existing_fingerprints([str(p) for p, _ in candidates])
        items: List[IndexedFileUpsertItem] = []
        for p, st in candidates:
            prev = fp_map.get(str(p))
            m_ns = int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9)))
            if prev and prev == (int(st.st_size), m_ns):
                continue
            items.append(self._build_upsert_item(p, st))
        if items:
            self._upload_batch(items)
        return len(items)

    def process_pending_cloud_embeddings(self, *, online_enabled: bool = True, max_batches: int = 3) -> int:
        if not online_enabled or not self._cloud_embedder.can_embed_now():
            return 0
        committed = 0
        for _ in range(max_batches):
            if not self._cloud_embedder.can_embed_now():
                break
            try:
                with httpx.Client(base_url=settings.AUTOMATION_SERVICE_URL, timeout=6.0) as client:
                    r = client.get("/api/v1/files/index/pending-embeddings", params={"limit": 40})
                    if r.status_code != 200:
                        break
                    pending_items = [FilePendingChunkItem(**x) for x in r.json().get("items", [])]
            except Exception:
                break
            if not pending_items:
                break
            patches = self._cloud_embedder.embed_batch(pending_items)
            if not patches:
                break
            try:
                with httpx.Client(base_url=settings.AUTOMATION_SERVICE_URL, timeout=8.0) as client:
                    c_res = client.post(
                        "/api/v1/files/index/commit-embeddings",
                        json=FileCommitEmbeddingsRequest(updates=patches).model_dump(mode="json"),
                    )
                    if c_res.status_code == 200:
                        committed += int(c_res.json().get("updated", 0))
            except Exception:
                break
        return committed

    def run_single_pass(self, *, max_files_per_pass: int = 1200) -> int:
        cfg = self._fetch_remote_config()
        if cfg.get("paused"):
            return 0
        if cfg.get("rescan_requested"):
            try:
                with httpx.Client(base_url=settings.AUTOMATION_SERVICE_URL, timeout=3.0) as client:
                    client.post("/api/v1/files/index/ack-rescan")
            except Exception:
                pass

        roots, excludes = self.get_scan_roots(cfg)
        indexed_total = 0
        pending_check: List[Tuple[Path, os.stat_result]] = []
        upsert_buf: List[IndexedFileUpsertItem] = []

        def _flush_check() -> None:
            nonlocal indexed_total
            if not pending_check:
                return
            fps = self._check_existing_fingerprints([str(p) for p, _ in pending_check])
            for fp, st in pending_check:
                m_ns = int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9)))
                prev = fps.get(str(fp))
                if prev and prev == (int(st.st_size), m_ns):
                    continue
                upsert_buf.append(self._build_upsert_item(fp, st))
                indexed_total += 1
                if len(upsert_buf) >= 20:
                    self._upload_batch(upsert_buf[:20])
                    del upsert_buf[:20]
                    self._report_worker_activity(
                        "working",
                        task_title=f"Indexing files ({indexed_total} updated)",
                        summary=f"Background Cold Indexer scanning {fp.parent}",
                    )
                    time.sleep(0.03)
            pending_check.clear()

        self._report_worker_activity(
            "working",
            task_title="Scanning local drives...",
            summary=f"Cold Indexer checking {len(roots)} root(s)",
            force=True,
        )
        for root in roots:
            if not self.running:
                break
            self._report_worker_activity(
                "working",
                task_title=f"Scanning {root}",
                summary=f"Indexed {indexed_total} new/changed file(s) so far",
            )
            for dirpath, dirnames, filenames in os.walk(str(root)):
                if not self.running or indexed_total >= max_files_per_pass:
                    break
                cur_dir = Path(dirpath)
                if self._is_excluded(cur_dir, excludes):
                    dirnames[:] = []
                    continue
                dirnames[:] = [
                    d for d in dirnames
                    if d.lower() not in _SKIP_DIR_NAMES
                    and not d.startswith("$")
                    and not d.startswith(".")
                    and not self._is_excluded(cur_dir / d, excludes)
                ]
                for fn in filenames:
                    if not self.running or indexed_total >= max_files_per_pass:
                        break
                    fpath = (cur_dir / fn).resolve()
                    try:
                        st = fpath.stat()
                    except OSError:
                        continue
                    pending_check.append((fpath, st))
                    if len(pending_check) >= 120:
                        while self.running and self._is_resource_constrained():
                            time.sleep(3.0)
                        _flush_check()
                        time.sleep(0.02)

        _flush_check()
        if upsert_buf:
            self._upload_batch(upsert_buf)

        # Stage 2: Drain up to 3 rate-limited Gemini batchEmbedContents calls per pass
        if bool(cfg.get("online_embedding_enabled", True)):
            self._report_worker_activity(
                "working",
                task_title="Embedding pending chunks...",
                summary="Quota-safe Gemini 768d vector enrichment",
                force=True,
            )
        committed = self.process_pending_cloud_embeddings(
            online_enabled=bool(cfg.get("online_embedding_enabled", True)),
            max_batches=3,
        )
        self._report_worker_activity(
            "idle",
            summary=f"Cold Indexer idle • +{indexed_total} files, +{committed} vectors",
            force=True,
        )
        return indexed_total

    def _loop(self) -> None:
        self._lower_thread_priority()
        # Let core backend services come up first
        time.sleep(6.0)
        while self.running:
            try:
                if not self._is_resource_constrained():
                    self.run_single_pass(max_files_per_pass=1500)
            except Exception as e:
                logger.debug("Cold indexer cycle skipped: %s", e)

            # Sleep ~90s between incremental sweeps, waking early if UI clicks Rescan
            for _ in range(18):
                if not self.running:
                    break
                time.sleep(5.0)
                cfg = self._fetch_remote_config()
                if cfg.get("rescan_requested") and not cfg.get("paused"):
                    break

    def start_background(self) -> None:
        if not settings.COLD_INDEXER_ENABLED or (self._thread and self._thread.is_alive()):
            return
        self.running = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="cold-file-indexer")
        self._thread.start()
        logger.info("Background Cold File Indexer started (quota-safe online embeddings).")

    def stop(self) -> None:
        self.running = False


cold_indexer = ColdFileIndexer()
