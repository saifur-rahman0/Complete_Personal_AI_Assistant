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
from core_security.http_tls import shared_ssl_context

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

_LOW_PRIORITY_MEDIA_DIR_NAMES = {
    "photos", "pictures", "dcim", "camera roll", "screenshots", "wallpapers",
    "videos", "movies", "music", "anime", "series", "gallery", "thumbnails",
    "captures", "saved pictures",
}


def _is_low_priority_media_dir(name: str) -> bool:
    low = (name or "").strip().lower()
    return low in _LOW_PRIORITY_MEDIA_DIR_NAMES or any(
        tok in low for tok in ("photo", "picture", "dcim", "wallpaper", "screenshot", "camera")
    )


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
        self.last_status: Dict[str, Any] = {
            "state": "idle",
            "reason": "not_run_yet",
            "model": None,
            "http_status": None,
            "embedded_total": 0,
            "last_error": None,
        }

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            now = time.monotonic()
            rem = max(0.0, self._cooldown_until - now)
            return {
                **self.last_status,
                "cooldown_remaining_s": round(rem, 1),
                "daily_calls": self._daily_calls,
                "daily_cap": max(1, int(settings.EMBED_MAX_RPD)),
                "api_key_configured": bool(settings.GEMINI_API_KEY),
                "online_enabled": bool(settings.ONLINE_FILE_EMBEDDING),
            }

    def can_embed_now(self) -> bool:
        if not settings.ONLINE_FILE_EMBEDDING:
            with self._lock:
                self.last_status.update({"state": "disabled", "reason": "online_embedding_disabled"})
            return False
        if (settings.EMBEDDING_PROVIDER or "ollama").strip().lower() == "none":
            with self._lock:
                self.last_status.update({"state": "disabled", "reason": "embedding_provider_none"})
            return False
        if (settings.EMBEDDING_PROVIDER or "ollama").strip().lower() == "gemini" and not settings.GEMINI_API_KEY:
            with self._lock:
                self.last_status.update({"state": "disabled", "reason": "gemini_api_key_missing"})
            return False
        now = time.monotonic()
        with self._lock:
            if now < self._cooldown_until:
                return False
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            if self._day_key != today:
                self._day_key = today
                self._daily_calls = 0
            if self._daily_calls >= max(1, int(settings.EMBED_MAX_RPD)):
                self.last_status.update({"state": "paused", "reason": "daily_rpd_cap_reached"})
                return False
            return True

    def embed_batch(self, items: List[FilePendingChunkItem]) -> List[FileChunkEmbeddingPatch]:
        if not items or not self.can_embed_now():
            return []

        # Local-first Ollama embeddings (nomic-embed-text) when configured; zero cloud quota!
        if (settings.EMBEDDING_PROVIDER or "ollama").strip().lower() == "ollama":
            patches = self._embed_batch_ollama(items)
            return patches

        if not settings.GEMINI_API_KEY:
            with self._lock:
                self.last_status.update({"state": "disabled", "reason": "gemini_api_key_missing"})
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
            settings.GEMINI_EMBED_MODEL or "gemini-embedding-2",
            "gemini-embedding-2",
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
                with httpx.Client(verify=shared_ssl_context(), timeout=15.0, headers=headers) as client:
                    resp = client.post(url, json=payload)
                    if resp.status_code in (429, 503, 500):
                        if resp.status_code == 429:
                            body_low = (resp.text or "").lower()
                            backoff_s = 3600.0 if ("quota" in body_low or "billing" in body_low or "perday" in body_low) else 900.0
                        else:
                            backoff_s = 60.0
                        with self._lock:
                            self._cooldown_until = time.monotonic() + backoff_s
                            self.last_status.update({
                                "state": "backoff",
                                "reason": f"http_{resp.status_code}",
                                "model": model_name,
                                "http_status": resp.status_code,
                                "last_error": resp.text[:220],
                            })
                        logger.warning(
                            "Gemini batchEmbedContents HTTP %s on '%s' -> backing off %.0fs (%s)",
                            resp.status_code, model_name, backoff_s, resp.text[:160],
                        )
                        return []
                    if resp.status_code == 404:
                        logger.info("Embedding model '%s' returned 404; trying next candidate.", model_name)
                        continue
                    if resp.status_code in (400, 401, 403):
                        backoff_s = 300.0
                        with self._lock:
                            self._cooldown_until = time.monotonic() + backoff_s
                            self.last_status.update({
                                "state": "error",
                                "reason": f"http_{resp.status_code}",
                                "model": model_name,
                                "http_status": resp.status_code,
                                "last_error": resp.text[:220],
                            })
                        logger.warning(
                            "Gemini batchEmbedContents rejected HTTP %s on '%s': %s",
                            resp.status_code, model_name, resp.text[:220],
                        )
                        return []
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
                    with self._lock:
                        self.last_status.update({
                            "state": "ok",
                            "reason": "embedded",
                            "model": model_name,
                            "http_status": 200,
                            "embedded_total": int(self.last_status.get("embedded_total", 0)) + len(patches),
                            "last_error": None,
                        })
                    logger.info(
                        "Gemini batchEmbedContents '%s' embedded %d/%d chunk(s) (768d).",
                        model_name, len(patches), len(items),
                    )
                    return patches
            except Exception as e:
                logger.warning("batchEmbedContents failed on '%s': %s", model_name, e)
                with self._lock:
                    self._cooldown_until = time.monotonic() + 30.0
                    self.last_status.update({
                        "state": "error",
                        "reason": "exception",
                        "model": model_name,
                        "http_status": None,
                        "last_error": str(e)[:220],
                    })
                return []
        with self._lock:
            self.last_status.update({
                "state": "error",
                "reason": "no_embedding_model_available",
                "last_error": f"Tried models: {', '.join(models)}",
            })
        return []

    def _embed_batch_ollama(self, items: List[FilePendingChunkItem]) -> List[FileChunkEmbeddingPatch]:
        """Local zero-quota embedding path using Ollama (`nomic-embed-text`), graceful FTS5 fallback."""
        base_url = (settings.OLLAMA_BASE_URL or "http://localhost:11434").rstrip("/")
        model = settings.OLLAMA_EMBED_MODEL or "nomic-embed-text"
        patches: List[FileChunkEmbeddingPatch] = []
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=base_url, timeout=4.0) as client:
                for it in items:
                    resp = client.post(
                        "/api/embeddings",
                        json={"model": model, "prompt": it.chunk_text[:4000]},
                    )
                    if resp.status_code != 200:
                        with self._lock:
                            self._cooldown_until = time.monotonic() + 120.0
                            self.last_status.update({
                                "state": "backoff",
                                "reason": f"ollama_http_{resp.status_code}",
                                "model": model,
                                "http_status": resp.status_code,
                            })
                        return []
                    vals = resp.json().get("embedding") or []
                    if vals:
                        patches.append(
                            FileChunkEmbeddingPatch(
                                chunk_id=it.chunk_id,
                                embedding=vals,
                                embedding_provider="ollama",
                            )
                        )
            with self._lock:
                self.last_status.update({
                    "state": "ok",
                    "reason": "embedded_local_ollama",
                    "model": model,
                    "http_status": 200,
                    "embedded_total": int(self.last_status.get("embedded_total", 0)) + len(patches),
                    "last_error": None,
                })
            return patches
        except Exception as e:
            with self._lock:
                self._cooldown_until = time.monotonic() + 180.0
                self.last_status.update({
                    "state": "backoff",
                    "reason": "ollama_unreachable_fts5_fallback",
                    "model": model,
                    "last_error": str(e)[:180],
                })
            logger.debug("Ollama embedding unavailable (falling back to SQLite FTS5): %s", e)
            return []


class ColdFileIndexer:
    """
    Low-priority background cold indexer scanning configured user directories and local drives,
    pushing incremental metadata/chunk batches to automation-service while pacing cloud embeddings.
    """

    def __init__(self) -> None:
        self.running = False
        self._thread: Optional[threading.Thread] = None
        self._embed_thread: Optional[threading.Thread] = None
        self._cloud_embedder = QuotaSafeCloudEmbedder()
        self._last_report_mono: float = 0.0

    def get_embedder_status(self) -> Dict[str, Any]:
        return self._cloud_embedder.get_status()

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
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.ROUTER_SERVICE_URL, timeout=1.5) as client:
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
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=3.0) as client:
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
        drive_counts = {
            str(k).rstrip("\\/:").upper(): int(v)
            for k, v in (cfg.get("drives") or {}).items()
            if isinstance(v, (int, float))
        }

        def _add(p: Path) -> None:
            try:
                res = p.resolve()
                key = str(res).lower()
                if res.exists() and res.is_dir() and key not in seen:
                    seen.add(key)
                    roots.append(res)
            except OSError:
                pass

        # 1. Explicit include_paths first (user-configured drives/folders like E:\)
        for raw_inc in cfg.get("include_paths", []):
            _add(Path(raw_inc))

        # 2. User document/code dirs ahead of photo/video/music folders
        user_home = Path.home()
        for sub in ("Documents", "Desktop", "Downloads", "Videos", "Pictures", "Music"):
            _add(user_home / sub)

        # 3. Remaining non-system local drives
        if sys.platform == "win32":
            sys_drive = os.environ.get("SystemDrive", "C:").rstrip("\\/").upper()
            for letter in string.ascii_uppercase:
                if f"{letter}:" == sys_drive or letter == "C":
                    continue
                _add(Path(f"{letter}:\\"))

        # Sort so under-indexed drives (e.g. E:\ with 0 files) and non-media dirs run first
        def _root_priority(p: Path) -> Tuple[int, int, str]:
            name_low = p.name.lower()
            is_media = 1 if _is_low_priority_media_dir(name_low) else 0
            drive = (p.drive or "").rstrip("\\/:").upper()
            count_bucket = 0 if drive_counts.get(drive, 0) == 0 else (1 if drive_counts.get(drive, 0) < 500 else 2)
            return (is_media, count_bucket, str(p).lower())

        roots.sort(key=_root_priority)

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
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=15.0) as client:
                client.post(
                    "/api/v1/files/index/batch",
                    json=FileIndexBatchRequest(device_id=settings.DEVICE_ID, items=items).model_dump(mode="json"),
                )
        except Exception as e:
            logger.debug("Cold indexer batch upload skipped: %s", e)

    def _check_existing_fingerprints(self, paths: List[str]) -> Dict[str, Tuple[int, int]]:
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=8.0) as client:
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
                with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=6.0) as client:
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
                with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=8.0) as client:
                    c_res = client.post(
                        "/api/v1/files/index/commit-embeddings",
                        json=FileCommitEmbeddingsRequest(updates=patches).model_dump(mode="json"),
                    )
                    if c_res.status_code == 200:
                        committed += int(c_res.json().get("updated", 0))
            except Exception:
                break
        return committed

    def _iter_root_files_prioritized(
        self,
        roots: List[Path],
        excludes: List[Path],
        *,
        max_files_per_pass: int,
    ) -> List[Tuple[Path, os.stat_result]]:
        """
        Two-phase prioritized walk:
          - Phase A: Under-indexed drives & non-media dirs, prioritizing extractable docs/code first.
          - Phase B: Large photo/media directories only after Phase A finishes if budget remains.
        Ensures huge folders like D:\\Photos never starve E:\\ or documents.
        """
        phase_a_docs: List[Tuple[Path, os.stat_result]] = []
        phase_a_other: List[Tuple[Path, os.stat_result]] = []
        deferred_dirs: List[Path] = []

        per_root_doc_cap = max(200, max_files_per_pass // max(1, len(roots)))
        seen_paths: set[str] = set()

        def _walk_dir(start: Path, *, allow_media_dirs: bool, doc_budget: int, total_budget: int) -> None:
            taken_here = 0
            for dirpath, dirnames, filenames in os.walk(str(start)):
                if not self.running or (len(phase_a_docs) + len(phase_a_other)) >= total_budget:
                    break
                cur_dir = Path(dirpath)
                if self._is_excluded(cur_dir, excludes):
                    dirnames[:] = []
                    continue

                filtered: List[str] = []
                for d in dirnames:
                    dl = d.lower()
                    if dl in _SKIP_DIR_NAMES or d.startswith("$") or d.startswith("."):
                        continue
                    sub = cur_dir / d
                    if self._is_excluded(sub, excludes):
                        continue
                    if not allow_media_dirs and _is_low_priority_media_dir(dl):
                        deferred_dirs.append(sub)
                        continue
                    filtered.append(d)
                # Walk non-media subdirectories first, alphabetically for determinism
                filtered.sort(key=lambda dn: (1 if _is_low_priority_media_dir(dn) else 0, dn.lower()))
                dirnames[:] = filtered

                # Put extractable documents/code ahead of media files in the same folder
                ordered_files = sorted(
                    filenames,
                    key=lambda fn: (0 if Path(fn).suffix.lower() in CONTENT_EXTRACTABLE_EXTS else 1, fn.lower()),
                )
                for fn in ordered_files:
                    if not self.running or (len(phase_a_docs) + len(phase_a_other)) >= total_budget:
                        break
                    if not allow_media_dirs and taken_here >= doc_budget:
                        break
                    fpath = (cur_dir / fn).resolve()
                    key = str(fpath).lower()
                    if key in seen_paths:
                        continue
                    try:
                        st = fpath.stat()
                    except OSError:
                        continue
                    seen_paths.add(key)
                    taken_here += 1
                    if fpath.suffix.lower() in CONTENT_EXTRACTABLE_EXTS:
                        phase_a_docs.append((fpath, st))
                    else:
                        phase_a_other.append((fpath, st))

        # Phase A: Every root gets a guaranteed slice before media folders take over
        for root in roots:
            if not self.running:
                break
            is_root_media = _is_low_priority_media_dir(root.name)
            if is_root_media:
                deferred_dirs.append(root)
                continue
            _walk_dir(
                root,
                allow_media_dirs=False,
                doc_budget=per_root_doc_cap,
                total_budget=max_files_per_pass,
            )

        # Phase B: Fill any remaining budget from deferred photo/media directories
        for mdir in deferred_dirs:
            if not self.running or (len(phase_a_docs) + len(phase_a_other)) >= max_files_per_pass:
                break
            _walk_dir(
                mdir,
                allow_media_dirs=True,
                doc_budget=max_files_per_pass,
                total_budget=max_files_per_pass,
            )

        return (phase_a_docs + phase_a_other)[:max_files_per_pass]

    def run_single_pass(self, *, max_files_per_pass: int = 1200) -> int:
        cfg = self._fetch_remote_config()
        if cfg.get("paused"):
            return 0
        if cfg.get("rescan_requested"):
            try:
                with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=3.0) as client:
                    client.post("/api/v1/files/index/ack-rescan")
            except Exception:
                pass

        # Drain pending 768d cloud embeddings FIRST so large photo walks never starve them
        committed_early = self.process_pending_cloud_embeddings(
            online_enabled=bool(cfg.get("online_embedding_enabled", True)),
            max_batches=3,
        )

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
            task_title="Scanning prioritized drives...",
            summary=f"Cold Indexer checking {len(roots)} root(s) (docs & new drives first)",
            force=True,
        )
        candidates = self._iter_root_files_prioritized(
            roots,
            excludes,
            max_files_per_pass=max_files_per_pass,
        )
        for fpath, st in candidates:
            if not self.running or indexed_total >= max_files_per_pass:
                break
            pending_check.append((fpath, st))
            if len(pending_check) >= 120:
                while self.running and self._is_resource_constrained():
                    time.sleep(3.0)
                _flush_check()
                time.sleep(0.02)

        _flush_check()
        if upsert_buf:
            self._upload_batch(upsert_buf)

        # Follow-up drain for newly extracted document chunks
        committed_late = self.process_pending_cloud_embeddings(
            online_enabled=bool(cfg.get("online_embedding_enabled", True)),
            max_batches=2,
        )
        committed_total = committed_early + committed_late
        emb_status = self._cloud_embedder.get_status()
        status_note = f" • embed={emb_status.get('state')}"
        if emb_status.get("reason") not in (None, "embedded", "not_run_yet"):
            status_note += f"({emb_status.get('reason')})"
        self._report_worker_activity(
            "idle",
            summary=f"Cold Indexer idle • +{indexed_total} files, +{committed_total} vectors{status_note}",
            force=True,
        )
        return indexed_total

    def _embed_drain_loop(self) -> None:
        """
        Dedicated lightweight I/O loop draining `pending_cloud` 768d embeddings
        independently of disk walks (so large photo folders or moderate CPU never stall it).
        """
        self._lower_thread_priority()
        time.sleep(8.0)
        # Stop polling /pending-embeddings aggressively while in 429/error backoff or disabled
        if not self._cloud_embedder.can_embed_now():
            return
        while self.running:
            try:
                if not self._cloud_embedder.can_embed_now():
                    time.sleep(15.0)
                    continue
                cfg = self._fetch_remote_config()
                if not cfg.get("paused") and bool(cfg.get("online_embedding_enabled", False)):
                    committed = self.process_pending_cloud_embeddings(
                        online_enabled=True,
                        max_batches=2,
                    )
                    if committed > 0:
                        logger.info("Independent embedding drain committed %d vector(s).", committed)
            except Exception as e:
                logger.debug("Embedding drain tick skipped: %s", e)
            for _ in range(5):
                if not self.running:
                    break
                time.sleep(5.0)

    def _loop(self) -> None:
        self._lower_thread_priority()
        # Let core backend services come up first
        time.sleep(6.0)
        while self.running:
            try:
                if not self._is_resource_constrained():
                    # Fast incremental mtime sweep on Downloads and D:\Media so new files are searchable immediately
                    for hot_dir in (Path.home() / "Downloads", Path(r"D:\Media")):
                        if self.running and hot_dir.is_dir():
                            self.index_directory_now(hot_dir, max_files=120)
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
        self._embed_thread = threading.Thread(
            target=self._embed_drain_loop, daemon=True, name="cold-file-embedder"
        )
        self._embed_thread.start()
        logger.info("Background Cold File Indexer + independent 768d embedder started.")

    def stop(self) -> None:
        self.running = False


cold_indexer = ColdFileIndexer()
