import difflib
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from contracts.files.models import (
    FileActionResult,
    FileActionType,
    FileInfo,
)
from windows_agent.config import settings
from windows_agent.indexer.extractors import OPENXML_EXTS, detect_bijoy_ansi_garbled, extract_document_text
from windows_agent.indexer.image_text import READABLE_PICTURES
from windows_agent.safety import is_home_document, validate_path
from windows_agent.tools import document_search
from windows_agent.tools.html_text import visible_text

EXTENSION_CATEGORIES: Dict[str, str] = {
    ".pdf": "Documents", ".doc": "Documents", ".docx": "Documents", ".txt": "Documents",
    ".xlsx": "Documents/Spreadsheets", ".xls": "Documents/Spreadsheets", ".csv": "Documents/Spreadsheets",
    ".pptx": "Documents/Presentations", ".ppt": "Documents/Presentations",
    ".png": "Images", ".jpg": "Images", ".jpeg": "Images", ".gif": "Images", ".webp": "Images",
    ".mp4": "Videos", ".mkv": "Videos", ".mov": "Videos", ".avi": "Videos",
    ".mp3": "Audio", ".wav": "Audio", ".flac": "Audio",
    ".zip": "Archives", ".rar": "Archives", ".7z": "Archives",
    ".exe": "Installers", ".msi": "Installers",
    ".py": "Code", ".json": "Data",
}

CATEGORY_EXTENSIONS: Dict[str, List[str]] = {
    "image": [".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"],
    "images": [".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"],
    "photo": [".png", ".jpg", ".jpeg", ".webp", ".gif"],
    "photos": [".png", ".jpg", ".jpeg", ".webp", ".gif"],
    "picture": [".png", ".jpg", ".jpeg", ".webp", ".gif"],
    "pictures": [".png", ".jpg", ".jpeg", ".webp", ".gif"],
    "video": [".mp4", ".mkv", ".mov", ".avi", ".webm"],
    "videos": [".mp4", ".mkv", ".mov", ".avi", ".webm"],
    "movie": [".mp4", ".mkv", ".mov", ".avi", ".webm"],
    "audio": [".mp3", ".wav", ".flac", ".m4a", ".aac"],
    "music": [".mp3", ".wav", ".flac", ".m4a", ".aac"],
    "song": [".mp3", ".wav", ".flac", ".m4a", ".aac"],
    "document": [".pdf", ".docx", ".doc", ".txt", ".xlsx", ".pptx"],
    "documents": [".pdf", ".docx", ".doc", ".txt", ".xlsx", ".pptx"],
    "doc": [".docx", ".doc", ".pdf", ".txt"],
    "pdf": [".pdf"],
    "sheet": [".xlsx", ".xls", ".csv"],
    "sheets": [".xlsx", ".xls", ".csv"],
    "presentation": [".pptx", ".ppt"],
}


def _means_folder(raw: str | Path, dest: Path, source: Path) -> bool:
    """Whether a destination that may not exist yet names a folder, and not a new name for the file."""
    if dest.exists():
        return dest.is_dir()
    if str(raw).rstrip().endswith(("/", "\\")):
        return True
    if dest.name.lower() == source.name.lower():
        return False
    # "Archive 2.0" and "Photos.2024" are folder names, not files of the type ".0" or ".2024".
    return not dest.suffix or (dest.suffix[1:].isdigit() and dest.suffix != source.suffix)


_COPY_CHUNK_BYTES = 1024 * 1024  # 1 MB buffer for responsive progress & mid-file cancel


class _CopyStopped(Exception):
    """The task was cancelled between chunks or files."""


def _copy_file_with_progress(
    src: Path | str,
    dst: Path | str,
    *,
    is_stopped: Callable[[], bool],
    on_bytes: Optional[Callable[[int], None]] = None,
) -> None:
    """Copies a single file in chunks so large transfers report progress and stop promptly on cancel."""
    src_p = Path(src)
    dst_p = Path(dst)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    completed = False
    try:
        with src_p.open("rb") as fsrc, dst_p.open("wb") as fdst:
            while True:
                if is_stopped():
                    raise _CopyStopped()
                buf = fsrc.read(_COPY_CHUNK_BYTES)
                if not buf:
                    break
                fdst.write(buf)
                if on_bytes is not None:
                    on_bytes(len(buf))
        shutil.copystat(str(src_p), str(dst_p))
        completed = True
    finally:
        if not completed and dst_p.exists():
            try:
                dst_p.unlink()
            except OSError:
                pass


def _collect_copy_totals(sources: List[Path]) -> Tuple[int, int]:
    """Counts total regular files and bytes across files/folders for accurate transfer progress."""
    total_files = 0
    total_bytes = 0
    for src in sources:
        if src.is_file():
            total_files += 1
            try:
                total_bytes += src.stat().st_size
            except OSError:
                pass
        elif src.is_dir():
            for dirpath, _dirnames, filenames in os.walk(str(src)):
                for fn in filenames:
                    total_files += 1
                    try:
                        total_bytes += (Path(dirpath) / fn).stat().st_size
                    except OSError:
                        pass
    return total_files, total_bytes


def _copy_folder(
    source: Path,
    target: Path,
    *,
    overwrite: bool,
    is_stopped: Callable[[], bool],
    on_file_start: Optional[Callable[[str], None]] = None,
    on_bytes: Optional[Callable[[int], None]] = None,
    on_file_done: Optional[Callable[[], None]] = None,
) -> Tuple[int, List[str]]:
    """Copies a folder into `target`, which may exist. Returns the number of copied files and the files left alone."""
    copied = 0
    kept: List[str] = []

    def copy_one(src: str, dst: str) -> str:
        nonlocal copied
        if is_stopped():
            raise _CopyStopped()
        if not overwrite and os.path.lexists(dst):
            kept.append(str(Path(dst).relative_to(target.parent)))
            if on_file_done is not None:
                on_file_done()
            return dst
        if on_file_start is not None:
            on_file_start(Path(src).name)
        _copy_file_with_progress(src, dst, is_stopped=is_stopped, on_bytes=on_bytes)
        copied += 1
        if on_file_done is not None:
            on_file_done()
        return dst

    shutil.copytree(source, target, copy_function=copy_one, dirs_exist_ok=True)
    return copied, kept


def _text_in_pictures(path: Path, use_model: bool) -> str:
    from windows_agent.indexer import cold_indexer  # it uses the telemetry of this package

    return cold_indexer.text_in_pictures(path, use_model=use_model)


class FileTools:
    def __init__(self, allowed_roots: Optional[List[Path]] = None) -> None:
        self._allowed_roots = allowed_roots

    @property
    def allowed_roots(self) -> List[Path]:
        if self._allowed_roots is not None:
            return self._allowed_roots
        return settings.get_allowed_roots()

    @property
    def home(self) -> Optional[Path]:
        return settings.get_home_folder() if self._allowed_roots is None else None

    def _home_documents(self, directory_path: Optional[str | Path]) -> List[Path]:
        """The loose documents of the home folder, when a search covers that folder."""
        home = self.home
        wanted = str(directory_path or "").strip()
        if home is None or (wanted and not home.resolve().is_relative_to(Path(wanted).expanduser().resolve())):
            return []
        try:
            return [p for p in home.iterdir() if is_home_document(p, home) and p.is_file()]
        except OSError:
            return []

    def _allowed_roots_below(self, directory_path: str | Path) -> List[Path]:
        """
        A folder such as 'C:\\' or the user's home is not allowed as a whole, but the allowed folders
        in it are, so a search there covers exactly those.
        """
        wanted = Path(str(directory_path).strip()).expanduser()
        if not wanted.is_absolute():
            return []
        wanted = wanted.resolve()
        return [r for r in self.allowed_roots if r.is_dir() and r != wanted and r.is_relative_to(wanted)]

    def _resolve_fuzzy_directory(self, directory_path: str | Path) -> Path:
        """
        Validates a directory in read mode and, if missing (e.g. 'D:\\Movies\\One Punch Man'
        when the real folder is 'D:\\Media\\Movies\\One Punch Men'), searches shallowly across
        the matching drive/root for the closest fuzzy folder match.
        """
        target_dir = validate_path(directory_path, self.allowed_roots, access_mode="read", home=self.home)
        if target_dir.is_dir():
            return target_dir

        raw_str = str(directory_path).strip()
        raw_path = Path(raw_str)
        query_name = raw_path.name.lower().strip()
        if not query_name:
            raise FileNotFoundError(f"Directory not found: '{target_dir}'")

        # Do NOT silently redirect an explicit missing multi-segment path (e.g. deleted D:\Backup\Movies -> D:\Media\Movies).
        has_explicit_parent = bool(raw_path.drive or len(raw_path.parts) > 1)
        if has_explicit_parent and not target_dir.parent.is_dir():
            raise FileNotFoundError(f"Directory not found: '{target_dir}'")

        # Search matching parent/drive root first, otherwise all allowed roots (depth <= 3)
        req_drive = (target_dir.drive or "").lower()
        if has_explicit_parent and target_dir.parent.is_dir():
            search_bases = [target_dir.parent]
        else:
            search_bases = [
                r for r in self.allowed_roots
                if r.is_dir() and (not req_drive or (r.drive or "").lower() == req_drive)
            ] or [r for r in self.allowed_roots if r.is_dir()]

        skip_names = {
            "$recycle.bin", "system volume information", "recovery",
            ".git", ".pytest_cache", "__pycache__", ".dart_tool",
            "node_modules", ".venv", "venv", "build",
        }
        best_score = 0.0
        best_dir: Optional[Path] = None

        for base in search_bases:
            try:
                for dirpath, dirnames, _ in os.walk(str(base)):
                    rel_depth = Path(dirpath).relative_to(base).parts
                    if len(rel_depth) >= 4:
                        dirnames[:] = []
                        continue
                    dirnames[:] = [
                        d for d in dirnames
                        if d.lower() not in skip_names and not d.startswith(("$", "."))
                    ]
                    for d in dirnames:
                        d_low = d.lower()
                        if d_low == query_name:
                            return (Path(dirpath) / d).resolve()
                        ratio = difflib.SequenceMatcher(None, query_name, d_low).ratio()
                        if query_name in d_low or (len(d_low) >= 3 and d_low in query_name):
                            ratio = max(ratio, 0.88)
                        if ratio > best_score and ratio >= 0.72:
                            best_score = ratio
                            best_dir = (Path(dirpath) / d).resolve()
            except (PermissionError, OSError):
                continue

        if best_dir is not None and best_dir.is_dir():
            return best_dir
        raise FileNotFoundError(f"Directory not found: '{target_dir}'")

    def list_directory(
        self,
        directory_path: str | Path,
        recursive: bool = False,
        max_items: int = 300,
    ) -> List[FileInfo]:
        """Lists files and folders within a validated directory path (read-only access)."""
        target_dir = self._resolve_fuzzy_directory(directory_path)

        items: List[FileInfo] = []
        skip_system = {"$recycle.bin", "system volume information", "recovery", "config.msi"}
        iterator = target_dir.rglob("*") if recursive else target_dir.iterdir()

        for entry in iterator:
            if len(items) >= max_items:
                break
            if entry.name.lower() in skip_system:
                continue
            try:
                stat = entry.stat()
                mod_time = datetime.fromtimestamp(stat.st_mtime, timezone.utc)
                items.append(
                    FileInfo(
                        name=entry.name,
                        path=str(entry.resolve()),
                        is_directory=entry.is_dir(),
                        size_bytes=stat.st_size if entry.is_file() else 0,
                        modified_at=mod_time,
                    )
                )
            except (PermissionError, OSError):
                continue

        return items

    def search_files(
        self,
        directory_path: Optional[str | Path] = None,
        pattern: str = "*",
        recursive: bool = True,
        max_results: int = 150,
    ) -> List[FileInfo]:
        """Searches for files matching keywords or glob pattern within validated path(s)."""
        # 1. Resolve search root directories (fallback to allowed roots if not specified)
        search_dirs: List[Path] = []
        if directory_path and str(directory_path).strip():
            inside = self._allowed_roots_below(directory_path)
            search_dirs = inside or [self._resolve_fuzzy_directory(directory_path)]
        else:
            search_dirs = [r for r in self.allowed_roots if r.is_dir()]

        # 2. Parse search pattern for keywords and required extension
        clean = (pattern or "*").strip().lower()
        required_ext: Optional[str] = None
        category_exts: List[str] = []
        keywords: List[str] = []

        # Check for explicit extension(s) like *.pdf or "*.mp4,*.mkv,*.mov"
        ext_matches = re.findall(r"\*?\.([a-zA-Z0-9]+)\b", clean)
        if len(ext_matches) == 1:
            required_ext = f".{ext_matches[0].lower()}"
        elif len(ext_matches) > 1:
            category_exts.extend([f".{e.lower()}" for e in ext_matches])
        if ext_matches:
            clean = re.sub(r"\*?\.[a-zA-Z0-9]+\b", "", clean).replace(",", " ")

        # Stop words to ignore during file search
        stop_words = {
            "files", "file", "all", "any", "present", "there", "in", "from",
            "on", "is", "do", "we", "have", "check", "find", "search",
            "show", "me", "get", "look", "locate", "where", "what"
        }

        for token in clean.replace("*", " ").split():
            token = token.strip()
            if token in stop_words:
                continue
            if token in CATEGORY_EXTENSIONS:
                category_exts.extend(CATEGORY_EXTENSIONS[token])
            if token in ("pdf", "docx", "doc", "txt", "xlsx", "xls", "png", "jpg", "jpeg", "zip", "exe", "py", "json"):
                required_ext = f".{token}"
            elif len(token) >= 2:
                keywords.append(token)

        category_exts = list(set(category_exts))

        scored_entries: List[Tuple[float, FileInfo]] = []
        seen_paths = set()
        skip_dirs = {
            ".git", "node_modules", ".venv", "venv", "__pycache__",
            "site-packages", "$recycle.bin", "appdata", ".dart_tool", "build",
        }
        has_filter = bool(required_ext or category_exts or keywords)

        def _iter_entries(root_dir: Path):
            if not recursive:
                try:
                    for item in root_dir.iterdir():
                        yield item
                except (PermissionError, OSError):
                    return
                return
            for dirpath, dirnames, filenames in os.walk(str(root_dir)):
                dirnames[:] = [
                    d for d in dirnames
                    if d.lower() not in skip_dirs and not d.startswith(".")
                ]
                if not has_filter:
                    for d in dirnames:
                        yield Path(dirpath) / d
                for fn in filenames:
                    yield Path(dirpath) / fn

        for entries in (self._home_documents(directory_path), *map(_iter_entries, search_dirs)):
            for entry in entries:
                try:
                    entry_name_lower = entry.name.lower()
                    entry_ext = entry.suffix.lower()

                    # Fast pre-filter BEFORE calling resolve() or stat() on thousands of files
                    if required_ext and entry_ext != required_ext:
                        continue
                    if category_exts and not required_ext and not keywords and entry_ext not in category_exts:
                        continue

                    entry_path_str = str(entry.resolve())
                    if entry_path_str in seen_paths:
                        continue
                    if has_filter and entry.is_dir():
                        continue

                    seen_paths.add(entry_path_str)
                    stat = entry.stat()
                    mod_time = datetime.fromtimestamp(stat.st_mtime, timezone.utc)
                    file_info = FileInfo(
                        name=entry.name,
                        path=entry_path_str,
                        is_directory=entry.is_dir(),
                        size_bytes=stat.st_size if entry.is_file() else 0,
                        modified_at=mod_time,
                    )

                    # Calculate fuzzy matching score
                    matches_category = entry_ext in category_exts if category_exts else False

                    if not keywords:
                        if matches_category or required_ext:
                            score = 1.0
                        else:
                            score = 0.5
                    else:
                        file_tokens = [t for t in re.split(r"[\s._\-()]+", entry_name_lower) if len(t) >= 2]
                        matched_kw_count = 0

                        for kw in keywords:
                            # 1. Exact substring match in full filename
                            if kw in entry_name_lower:
                                matched_kw_count += 1
                                continue
                            # 2. Fuzzy similarity match against tokens (handles typos like 'genereted' -> 'generated')
                            token_match = False
                            for ft in file_tokens:
                                if difflib.SequenceMatcher(None, kw, ft).ratio() >= 0.72:
                                    token_match = True
                                    break
                            if token_match:
                                matched_kw_count += 1

                        score = matched_kw_count / len(keywords)
                        if matches_category:
                            score += 0.25

                    # Threshold for inclusion
                    min_thresh = 0.45 if len(keywords) >= 2 else (0.8 if keywords else 0.0)
                    if score >= min_thresh or (matches_category and score > 0.0):
                        scored_entries.append((score, file_info))

                except (PermissionError, OSError):
                    continue

        # Sort by relevance score descending, then by newest modification time
        scored_entries.sort(
            key=lambda x: (x[0], x[1].modified_at or datetime.min.replace(tzinfo=timezone.utc)),
            reverse=True,
        )
        results = [x[1] for x in scored_entries[:max_results]]

        return results

    def find_in_documents(self, file_paths: List[str], looking_for: str) -> List[Dict[str, Any]]:
        """Checks the text and hyperlinks of specific documents for a piece of information."""
        return document_search.find_in_documents(
            file_paths,
            looking_for,
            resolve=lambda p: validate_path(p, self.allowed_roots, access_mode="read", home=self.home),
            text_in_pictures=_text_in_pictures,
        )

    def read_file_content(
        self,
        file_path: str | Path,
        max_bytes: int = 15000,
    ) -> Dict[str, Any]:
        """Safely reads preview content of a text or document file."""
        target_file = validate_path(file_path, self.allowed_roots, access_mode="read", home=self.home)
        if not target_file.is_file():
            raise FileNotFoundError(f"File not found: '{target_file}'")

        try:
            stat = target_file.stat()
            size = stat.st_size
            suffix = target_file.suffix.lower()
            if suffix in READABLE_PICTURES | {".pdf"} | OPENXML_EXTS:
                text = extract_document_text(target_file)
                if document_search.is_picture_like(target_file) and (not text or detect_bijoy_ansi_garbled(text)):
                    text = _text_in_pictures(target_file, True) or text
                if not text:
                    raise OSError("nothing could be read in it")
                content, truncated = text[:max_bytes], len(text) > max_bytes
            elif suffix in (".html", ".htm") and (text := visible_text(target_file)):
                content, truncated = text[:max_bytes], len(text) > max_bytes
            else:
                with open(target_file, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read(max_bytes)
                truncated = size > max_bytes
            return {
                "name": target_file.name,
                "path": str(target_file.resolve()),
                "size_bytes": size,
                "content": content,
                "truncated": truncated,
            }
        except Exception as e:
            raise OSError(f"Could not read file content: {e}")

    def preview_organize(
        self,
        directory_path: str | Path,
        strategy: str = "by_extension",
    ) -> Dict[str, Any]:
        """
        Calculates a dry-run preview of planned file movements without touching files on disk.
        """
        target_dir = validate_path(directory_path, self.allowed_roots)
        if not target_dir.is_dir():
            raise NotADirectoryError(f"Target is not a directory: '{target_dir}'")

        planned_moves: List[Dict[str, str]] = []
        categories_found: Dict[str, int] = {}

        # Only organize top-level files in the target directory (not subfolders)
        for entry in target_dir.iterdir():
            if not entry.is_file():
                continue

            ext = entry.suffix.lower()
            category = EXTENSION_CATEGORIES.get(ext, "Other")
            dest_dir = target_dir / category
            dest_file = dest_dir / entry.name

            planned_moves.append({
                "source": str(entry.resolve()),
                "destination": str(dest_file.resolve()),
                "filename": entry.name,
                "category": category,
            })
            categories_found[category] = categories_found.get(category, 0) + 1

        return {
            "directory": str(target_dir),
            "strategy": strategy,
            "total_files": len(planned_moves),
            "categories": categories_found,
            "planned_moves": planned_moves,
        }

    def move_file(
        self,
        source_path: str | Path,
        destination_path: str | Path,
        overwrite: bool = False,
        into_folder: bool = False,
    ) -> FileActionResult:
        """
        Moves a single file safely after validating both source and destination.
        A destination folder that does not exist yet is created. `into_folder` says that it is one, whatever its name.
        """
        src = validate_path(source_path, self.allowed_roots)
        if not src.exists():
            raise FileNotFoundError(f"Source file does not exist: '{src}'")
        if not src.is_file():
            raise ValueError(f"Source path is not a file: '{src}'")

        dest = validate_path(destination_path, self.allowed_roots)

        if into_folder or _means_folder(destination_path, dest, src):
            dest = dest / src.name

        if dest.exists() and not overwrite:
            raise FileExistsError(f"Destination already exists and overwrite=False: '{dest}'")

        # Create parent directory if needed
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))

        return FileActionResult(
            action=FileActionType.MOVE_FILE,
            success=True,
            message=f"Moved '{src.name}' to '{dest}'",
            affected_count=1,
            details={"source": str(src), "destination": str(dest)},
        )

    def resolve_batch_sources(
        self,
        *,
        source_path: Optional[str | Path] = None,
        source_paths: Optional[List[str | Path]] = None,
        directory_path: Optional[str | Path] = None,
        pattern: Optional[str] = None,
        recursive: bool = True,
    ) -> List[Path]:
        """Resolves explicit files/folders or a directory+pattern search into validated Paths."""
        resolved: List[Path] = []
        seen: set[str] = set()
        candidates: List[str | Path] = []
        if source_paths:
            candidates.extend(source_paths)
        elif source_path:
            candidates.append(source_path)

        for raw in candidates:
            if not raw or not str(raw).strip():
                continue
            p = validate_path(raw, self.allowed_roots, access_mode="read", home=self.home)
            if p.exists() and str(p) not in seen:
                seen.add(str(p))
                resolved.append(p)

        if not resolved and (pattern or directory_path):
            matches = self.search_files(
                directory_path=directory_path,
                pattern=pattern or "*",
                recursive=recursive,
                max_results=200,
            )
            for m in matches:
                p = validate_path(m.path, self.allowed_roots, access_mode="read", home=self.home)
                if p.exists() and not p.is_dir() and str(p) not in seen:
                    seen.add(str(p))
                    resolved.append(p)
        return resolved

    def create_folder(self, directory_path: str | Path) -> FileActionResult:
        """Safely creates a folder (and parent folders) inside allowed roots."""
        target = validate_path(directory_path, self.allowed_roots)
        if target.exists() and not target.is_dir():
            raise FileExistsError(f"A file already exists at '{target}'")
        existed = target.exists()
        target.mkdir(parents=True, exist_ok=True)
        return FileActionResult(
            action=FileActionType.CREATE_FOLDER,
            success=True,
            message=f"{'Folder already ready' if existed else 'Created folder'}: [{target.name}]({target})",
            affected_count=0 if existed else 1,
            details={"path": str(target), "name": target.name, "already_existed": existed},
        )

    def copy_files(
        self,
        *,
        destination_path: str | Path,
        source_path: Optional[str | Path] = None,
        source_paths: Optional[List[str | Path]] = None,
        directory_path: Optional[str | Path] = None,
        pattern: Optional[str] = None,
        recursive: bool = True,
        overwrite: bool = False,
        is_stopped: Callable[[], bool] = lambda: False,
        on_progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> FileActionResult:
        """Safely copies one or more files or folders into destination_path with live progress reporting."""
        sources = self.resolve_batch_sources(
            source_path=source_path,
            source_paths=source_paths,
            directory_path=directory_path,
            pattern=pattern,
            recursive=recursive,
        )
        if not sources:
            raise FileNotFoundError("No matching source files or folders found to copy.")

        dest = validate_path(destination_path, self.allowed_roots)
        treat_as_dir = (len(sources) > 1) or sources[0].is_dir() or _means_folder(destination_path, dest, sources[0])
        if treat_as_dir:
            dest.mkdir(parents=True, exist_ok=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)

        files_total, bytes_total = _collect_copy_totals(sources)
        files_done = 0
        bytes_done = 0
        current_file = ""

        def _emit(*, force: bool = False) -> None:
            if on_progress is None:
                return
            pct = (
                int(min(100, round(bytes_done * 100 / bytes_total)))
                if bytes_total > 0
                else (int(min(100, round(files_done * 100 / files_total))) if files_total > 0 else 100)
            )
            on_progress({
                "type": "copy_progress",
                "progress_pct": pct,
                "bytes_done": bytes_done,
                "bytes_total": bytes_total,
                "files_done": files_done,
                "files_total": files_total,
                "current_file": current_file,
                "destination": str(dest if dest.is_dir() else dest.parent),
                "force": force,
            })

        def _add_bytes(n: int) -> None:
            nonlocal bytes_done
            bytes_done += n
            _emit()

        def _file_start(name: str) -> None:
            nonlocal current_file
            current_file = name
            _emit(force=True)

        def _file_done() -> None:
            nonlocal files_done
            files_done += 1
            _emit(force=True)

        _emit(force=True)

        copied: List[Dict[str, str]] = []
        skipped: List[str] = []
        stopped = False
        for src in sources:
            if is_stopped():
                stopped = True
                break
            target = (dest / src.name) if dest.is_dir() else dest
            if target.resolve() == src.resolve():
                skipped.append(f"{src.name} (same source and destination)")
                continue
            if target.exists() and not overwrite and src.is_file():
                skipped.append(f"{src.name} (already exists)")
                if src.is_file():
                    try:
                        bytes_done += src.stat().st_size
                    except OSError:
                        pass
                    _file_done()
                continue
            if src.is_dir():
                existed = target.exists()
                try:
                    files, kept = _copy_folder(
                        src,
                        target,
                        overwrite=overwrite,
                        is_stopped=is_stopped,
                        on_file_start=_file_start,
                        on_bytes=_add_bytes,
                        on_file_done=_file_done,
                    )
                except _CopyStopped:
                    stopped = True
                    skipped.append(f"{src.name} (stopped, copied in part)")
                    break
                skipped.extend(f"{name} (already exists)" for name in kept)
                if existed and not files:
                    continue
            else:
                _file_start(src.name)
                try:
                    _copy_file_with_progress(src, target, is_stopped=is_stopped, on_bytes=_add_bytes)
                except _CopyStopped:
                    stopped = True
                    skipped.append(f"{src.name} (stopped, cancelled mid-copy)")
                    break
                _file_done()
            copied.append({"name": src.name, "source": str(src), "destination": str(target)})

        dest_folder = dest if dest.is_dir() else dest.parent
        count = len(copied)
        if count == 0 and skipped:
            msg = f"0 items copied to [{dest_folder.name}]({dest_folder}); skipped {len(skipped)} existing item(s)."
        else:
            msg = f"Copied {count} item{'s' if count != 1 else ''} into [{dest_folder.name}]({dest_folder})."
            if skipped:
                msg += f" Skipped {len(skipped)} existing."
        if stopped:
            msg = f"Stopped. {msg}"
        return FileActionResult(
            action=FileActionType.COPY_FILE,
            success=count > 0 or bool(skipped),
            message=msg,
            affected_count=count,
            details={
                "destination": str(dest_folder),
                "copied": copied,
                "skipped": skipped,
                "stopped": stopped,
            },
        )

    def execute_organize(
        self,
        directory_path: str | Path,
        strategy: str = "by_extension",
    ) -> FileActionResult:
        """Executes the folder organization moves."""
        preview = self.preview_organize(directory_path, strategy=strategy)
        planned_moves = preview["planned_moves"]

        moved_count = 0
        errors: List[str] = []

        for move in planned_moves:
            try:
                self.move_file(move["source"], move["destination"], overwrite=False)
                moved_count += 1
            except Exception as e:
                errors.append(f"Failed to move {move['filename']}: {str(e)}")

        return FileActionResult(
            action=FileActionType.ORGANIZE_FOLDER,
            success=len(errors) == 0,
            message=f"Organized {moved_count} of {len(planned_moves)} files.",
            affected_count=moved_count,
            details={"moved_count": moved_count, "errors": errors, "directory": str(directory_path)},
        )

    def open_file(
        self,
        file_path: str | Path,
        reveal: bool = False,
    ) -> FileActionResult:
        """Opens or reveals a file or folder safely."""
        target = validate_path(file_path, self.allowed_roots, access_mode="read", home=self.home)
        if not target.exists():
            raise FileNotFoundError(f"Target path does not exist: '{target}'")

        if sys.platform == "win32":
            if reveal:
                subprocess.Popen(["explorer.exe", f"/select,{str(target)}"])
            else:
                os.startfile(str(target))
        else:
            subprocess.Popen(["xdg-open", str(target)])

        return FileActionResult(
            action=FileActionType.OPEN_FILE,
            success=True,
            message=f"{'Revealed' if reveal else 'Opened'} '{target.name}'",
            affected_count=1,
            details={"path": str(target), "revealed": reveal},
        )

    def rename_file(
        self,
        file_path: str | Path,
        new_name: str,
    ) -> FileActionResult:
        """Renames a file safely within its current parent directory."""
        src = validate_path(file_path, self.allowed_roots)
        if not src.exists():
            raise FileNotFoundError(f"Source file does not exist: '{src}'")

        # Sanitize new_name to prevent directory traversal in name
        clean_name = Path(new_name).name
        if not clean_name or clean_name in (".", ".."):
            raise ValueError(f"Invalid new file name: '{new_name}'")

        dest = src.parent / clean_name
        dest = validate_path(dest, self.allowed_roots)

        if dest.exists() and dest != src:
            raise FileExistsError(f"A file named '{clean_name}' already exists in '{src.parent}'")

        src.rename(dest)
        return FileActionResult(
            action=FileActionType.RENAME_FILE,
            success=True,
            message=f"Renamed '{src.name}' to '{clean_name}'",
            affected_count=1,
            details={"old_path": str(src), "new_path": str(dest), "new_name": clean_name},
        )

    def delete_file(
        self,
        file_path: str | Path,
        permanent: bool = False,
    ) -> FileActionResult:
        """Safely deletes or sends a file to the Recycle Bin."""
        target = validate_path(file_path, self.allowed_roots)
        if not target.exists():
            raise FileNotFoundError(f"Target file does not exist: '{target}'")

        target_name = target.name
        is_dir = target.is_dir()

        if not permanent:
            try:
                import send2trash
                send2trash.send2trash(str(target))
                msg = f"Moved '{target_name}' to Recycle Bin."
            except Exception as e:  # never delete for good what was meant for the Recycle Bin
                raise OSError(f"'{target_name}' could not be moved to the Recycle Bin, so nothing was deleted ({e}).") from e
        else:
            if is_dir:
                shutil.rmtree(str(target))
            else:
                target.unlink()
            msg = f"Permanently deleted '{target_name}'."

        return FileActionResult(
            action=FileActionType.DELETE_FILE,
            success=True,
            message=msg,
            affected_count=1,
            details={"deleted_path": str(target), "permanent": permanent},
        )


file_tools = FileTools()
