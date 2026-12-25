from collections import OrderedDict, deque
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
    CONTENT_VERSION,
    FileChunkEmbeddingPatch,
    FileChunkRecord,
    FileCommitEmbeddingsRequest,
    FileContentResponse,
    FileFingerprintCheckRequest,
    FileIndexBatchRequest,
    FilePendingChunkItem,
    FilePruneMissingRequest,
    FileUnreadItem,
    FileVisitRequest,
    IndexedFileRecord,
    IndexedFileUpsertItem,
)
from windows_agent.config import settings
from windows_agent.indexer.extractors import (
    CONTENT_EXTRACTABLE_EXTS,
    build_normalized_tokens,
    chunk_header,
    chunk_text_words,
    classify_media_kind,
    compute_fast_fingerprint,
    extract_file_chunks,
    needs_page_reading,
)
from windows_agent.indexer.image_text import (
    BY_MODEL,
    BY_WINDOWS,
    READABLE_PICTURES,
    ImageReading,
    image_reader,
    open_pdf_pages,
    open_picture,
)
from windows_agent.indexer.media_info import describe_info, read_info
from windows_agent.tools.telemetry_tools import microphone_in_use, telemetry_tools

logger = logging.getLogger("windows_agent.indexer")

# Reading in the background leaves the PC free: after each file the thread rests this long.
_REST_BETWEEN_FILES_S = 0.25
_REST_WHEN_ALONE_S = 0.03  # nobody has touched the computer or talked to it for a while
_ALONE_AFTER_S = 90.0
_VISIT_CHECK_S = 6.0
_READINGS_KEPT = 32
# Files that are only in the cloud (OneDrive) would be downloaded by reading them.
_ONLY_ONLINE = 0x0040_0000 | 0x1000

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


def _online_allowed(cfg: Dict[str, Any]) -> bool:
    """Whether the user turned on that Gemini gets the text and pictures of files."""
    return cfg.get("online_embedding_enabled") is True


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
        # The user's switch in the app, as last read from the automation service.
        self.online_allowed = False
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
                "online_enabled": self.online_allowed,
            }

    def can_embed_now(self) -> bool:
        # A model on this PC needs no permission; every other one gets the text of the files.
        if (settings.EMBEDDING_PROVIDER or "ollama").strip().lower() == "gemini" and not self.online_allowed:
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
        self._visits: deque[Path] = deque(maxlen=300)
        self._wake_reader = threading.Event()
        self._readings: "OrderedDict[tuple, ImageReading]" = OrderedDict()
        self._not_readable: set[str] = set()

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
                    self._cloud_embedder.online_allowed = _online_allowed(data)
                    return data
        except Exception:
            pass
        # Without an answer nobody knows what the user chose, so nothing leaves the PC.
        self._cloud_embedder.online_allowed = False
        return {
            **settings.load_index_preferences(),
            "online_embedding_enabled": False,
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

    def _read_pictures(self, path: Path, st: os.stat_result, *, use_model: bool) -> ImageReading:
        """Reads a picture or the pages of a PDF. Kept for a while, since a file is often asked for and then indexed."""
        key = (str(path), st.st_size, st.st_mtime_ns, use_model)
        if key in self._readings:
            return self._readings[key]
        try:
            images = open_pdf_pages(path) if path.suffix.lower() == ".pdf" else [open_picture(path)]
        except Exception as e:  # damaged files fail in many ways
            logger.debug("Cannot open '%s' as a picture: %s", path.name, e)
            images = []
        found = image_reader.read(images, use_model=use_model)
        self._readings[key] = found
        while len(self._readings) > _READINGS_KEPT:
            self._readings.popitem(last=False)
        return found

    @staticmethod
    def _picture_body(info: Dict[str, Any], text: str) -> str:
        parts = [describe_info(info), str(info.get("description") or ""), f"Text in it:\n{text}" if text else ""]
        return "\n".join(part for part in parts if part)

    def _picture_content(self, path: Path, st: os.stat_result, media_kind: str, *, use_model: bool) -> Tuple[Dict[str, Any], str]:
        """Metadata and all words of a picture, scan, video or song."""
        info = read_info(path, media_kind)
        text = ""
        if path.suffix.lower() in READABLE_PICTURES or path.suffix.lower() == ".pdf":
            reading = self._read_pictures(path, st, use_model=use_model)
            text = reading.text
            found = {"read_by": reading.read_by, "description": reading.description, "kind": reading.kind, "tags": reading.tags}
            info.update({name: value for name, value in found.items() if value})
        return info, self._picture_body(info, text)

    def _build_upsert_item(
        self, file_path: Path, st: os.stat_result, *, read_inside: bool = False, use_model: bool = False, visited: bool = False
    ) -> IndexedFileUpsertItem:
        """
        The quick walk over the drives only takes names and the text of documents. With `read_inside` pictures, scans
        and media are opened too; `use_model` lets Gemini look at them, which is only done for visited files.
        """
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
        as_pages = needs_page_reading(chunk_texts)
        open_it = read_inside and not (getattr(st, "st_file_attributes", 0) & _ONLY_ONLINE)
        info: Dict[str, Any] = {}
        if open_it and (as_pages or media_kind in ("image", "video", "audio")):
            info, body = self._picture_content(file_path, st, media_kind, use_model=use_model)
            if not as_pages or info.get("read_by"):
                chunk_texts = chunk_text_words(body, header_prefix=chunk_header(file_path, mtime_dt), target_words=520)
            # What Windows read in the background stays on this PC. Only visited files get a vector from the model.
            needs_cloud = visited
        elif open_it or (media_kind == "document" and not as_pages):
            info = read_info(file_path, media_kind)
        if visited and not chunk_texts:
            chunk_texts, needs_cloud = [f"{chunk_header(file_path, mtime_dt)}\n{describe_info(info) or norm_tokens}"], True
        known = read_inside or not (as_pages or media_kind in ("image", "video", "audio"))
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
            metadata=info,
            content_version=CONTENT_VERSION if known else 0,
        )
        return IndexedFileUpsertItem(file=rec, chunks=chunks)

    def _upload_batch(self, items: List[IndexedFileUpsertItem]) -> bool:
        if not items:
            return True
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=15.0) as client:
                answer = client.post(
                    "/api/v1/files/index/batch",
                    json=FileIndexBatchRequest(device_id=settings.DEVICE_ID, items=items).model_dump(mode="json"),
                )
                return answer.status_code == 200
        except Exception as e:
            logger.debug("Cold indexer batch upload skipped: %s", e)
            return False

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

    def _ask_index(self, method: str, path: str, **request: Any) -> Any:
        """One call to the index. None when it does not know the file or cannot be reached."""
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=8.0) as client:
                answer = client.request(method, f"/api/v1/files/index/{path}", **request)
                return answer.json() if answer.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    def _stored(self, path: Path, st: os.stat_result) -> Optional[FileContentResponse]:
        """What the index holds of a file, if the file did not change since."""
        data = self._ask_index("GET", "content", params={"device_id": settings.DEVICE_ID, "file_path": str(path)})
        if not data:
            return None
        found = FileContentResponse(**data)
        same = (found.file.size_bytes, found.file.mtime_ns) == (st.st_size, st.st_mtime_ns)
        return found if same and found.file.content_version >= CONTENT_VERSION else None

    def text_in_pictures(self, path: Path, *, use_model: bool = True) -> str:
        """For a picture or scan the user asks about: what it shows and says. From the index when it was read well before."""
        st = path.stat()
        stored = self._stored(path, st)
        if stored and (stored.file.metadata.get("read_by") == BY_MODEL or not use_model):
            return "\n".join(chunk.split("\n", 1)[-1] for chunk in stored.chunks)
        online = use_model and _online_allowed(self._fetch_remote_config())
        info, body = self._picture_content(path, st, classify_media_kind(path.suffix), use_model=online)
        return body if info.get("read_by") else ""

    def note_visit(self, *paths: str | Path) -> None:
        """Files or folders an agent just used for the user. They are read and embedded by the reader thread."""
        if self.running:
            self._visits.extend(Path(p) for p in paths)
            self._wake_reader.set()

    def _hand_in_visits(self) -> None:
        while self._visits:
            path = self._visits.popleft()
            if path.is_dir():
                self.index_directory_now(path)
            else:
                self._ask_index("POST", "visited", json=FileVisitRequest(device_id=settings.DEVICE_ID, file_path=str(path)).model_dump())

    def _forget(self, path: Path) -> None:
        body = FilePruneMissingRequest(device_id=settings.DEVICE_ID, missing_paths=[str(path)]).model_dump(mode="json")
        self._ask_index("POST", "prune-missing", json=body)

    def _embed_at_once(self, item: IndexedFileUpsertItem) -> None:
        """Without quota the chunks stay marked as pending, and the other thread embeds them later."""
        waiting = [
            FilePendingChunkItem(chunk_id=str(i), file_id="", file_path=item.file.file_path, chunk_index=i, chunk_text=chunk.chunk_text)
            for i, chunk in enumerate(item.chunks) if chunk.embedding_status == "pending_cloud"
        ]
        for patch in self._cloud_embedder.embed_batch(waiting[:40]):
            chunk = item.chunks[int(patch.chunk_id)]
            chunk.embedding, chunk.embedding_provider, chunk.embedding_status = patch.embedding, patch.embedding_provider, "ready"

    def read_visited(self, path: Path, *, online: bool) -> bool:
        """Reads one visited file as well as possible and embeds it, unless that was done before."""
        try:
            st = path.stat()
        except OSError:
            self._forget(path)
            return True
        stored = self._stored(path, st)
        read_by = stored.file.metadata.get("read_by") if stored else None
        by_eye = read_by == BY_WINDOWS or (path.suffix.lower() in READABLE_PICTURES and read_by != BY_MODEL)
        if not stored or (online and (by_eye or not stored.embedded)):
            item = self._build_upsert_item(path, st, read_inside=True, use_model=online, visited=True)
            if online:
                self._embed_at_once(item)
            if not self._upload_batch([item]):
                return False
        self._ask_index("POST", "visit-done", json=FileVisitRequest(device_id=settings.DEVICE_ID, file_path=str(path)).model_dump())
        return True

    def _unread(self, *, visited_only: bool, limit: int) -> List[FileUnreadItem]:
        params = {"device_id": settings.DEVICE_ID, "visited_only": visited_only, "limit": limit}
        data = self._ask_index("GET", "unread", params=params) or {}
        return [item for item in map(lambda raw: FileUnreadItem(**raw), data.get("items", [])) if item.file_path not in self._not_readable]

    def _read_loop(self) -> None:
        """Visited files at once; in between, slowly, every picture, scan and video whose content is not known yet."""
        self._lower_thread_priority()
        time.sleep(10.0)
        read = 0
        while self.running:
            self._wake_reader.clear()
            try:
                self._hand_in_visits()
                cfg = self._fetch_remote_config()
                online = _online_allowed(cfg)
                visited = [] if cfg.get("paused") else self._unread(visited_only=True, limit=10)
                for item in visited:
                    if not self.read_visited(Path(item.file_path), online=online):
                        self._not_readable.add(item.file_path)
                batch = [] if cfg.get("paused") or self._is_resource_constrained() else self._unread(visited_only=False, limit=12)
                for item in batch:
                    if not self.running or self._wake_reader.is_set():
                        break
                    if self._is_resource_constrained():
                        self._wake_reader.wait(_VISIT_CHECK_S)
                        break
                    began = time.monotonic()
                    self._read_quietly(Path(item.file_path))
                    read += 1
                    if read % 500 == 0:
                        logger.info("Read %d pictures and media files in the background.", read)
                    # A large picture keeps all processors busy, so the rest after it is at least as long as the work.
                    time.sleep(_REST_WHEN_ALONE_S if self._nobody_is_here() else max(_REST_BETWEEN_FILES_S, min(3.0, time.monotonic() - began)))
                busy = bool(batch)
            except Exception as e:
                logger.warning("Reading files paused after an error: %s", e)
                busy = False
            if not busy:
                self._wake_reader.wait(_VISIT_CHECK_S)

    def _nobody_is_here(self) -> bool:
        """Somebody who talks to Jarvis or is in a call does not touch the mouse, but is there."""
        return self._idle_seconds() > _ALONE_AFTER_S and not microphone_in_use()

    @staticmethod
    def _idle_seconds() -> float:
        from windows_agent.activity_monitor import activity_monitor  # it is started together with the indexer

        return activity_monitor.get_idle_seconds()

    def _read_quietly(self, path: Path) -> None:
        try:
            item = self._build_upsert_item(path, path.stat(), read_inside=True)
        except FileNotFoundError:
            self._forget(path)
            return
        except Exception as e:
            logger.info("'%s' cannot be read: %s", path.name, e)
            self._not_readable.add(str(path))
            return
        if not self._upload_batch([item]):
            self._not_readable.add(str(path))  # not again before a restart, or it would block the ones after it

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

    def process_pending_cloud_embeddings(self, *, max_batches: int = 3) -> int:
        if not self._cloud_embedder.can_embed_now():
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
        committed_early = self.process_pending_cloud_embeddings(max_batches=3)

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
        committed_late = self.process_pending_cloud_embeddings(max_batches=2)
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
        while self.running:
            try:
                # Asked first, so turning the switch in the app on or off works without a restart.
                cfg = self._fetch_remote_config()
                if not cfg.get("paused"):
                    committed = self.process_pending_cloud_embeddings(max_batches=2)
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
        threading.Thread(target=self._read_loop, daemon=True, name="cold-file-reader").start()
        logger.info("Background Cold File Indexer + independent 768d embedder started.")

    def stop(self) -> None:
        self.running = False


cold_indexer = ColdFileIndexer()
