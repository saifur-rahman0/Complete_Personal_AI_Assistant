from datetime import datetime, timezone
import hashlib
import logging
from pathlib import Path
import re
from typing import List, Tuple
import xml.etree.ElementTree as ET
import zipfile

logger = logging.getLogger("windows_agent.indexer.extractors")

DOCUMENT_EXTS = {".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".md", ".csv", ".rtf", ".srt", ".vtt"}
CODE_EXTS = {".py", ".dart", ".js", ".ts", ".jsx", ".tsx", ".json", ".yaml", ".yml", ".toml", ".sql", ".html", ".css", ".xml", ".ps1", ".sh"}
VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".flv", ".wmv"}
AUDIO_EXTS = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".heic"}
ARCHIVE_EXTS = {".zip", ".rar", ".7z", ".tar", ".gz"}

OPENXML_EXTS = {".docx", ".xlsx", ".pptx"}
PLAIN_TEXT_EXTS = {".txt", ".md", ".csv", ".srt", ".vtt", ".log"} | CODE_EXTS
CONTENT_EXTRACTABLE_EXTS = {".pdf"} | OPENXML_EXTS | PLAIN_TEXT_EXTS


def classify_media_kind(ext: str) -> str:
    low = (ext or "").lower()
    if low in DOCUMENT_EXTS:
        return "document"
    if low in CODE_EXTS:
        return "code"
    if low in VIDEO_EXTS:
        return "video"
    if low in AUDIO_EXTS:
        return "audio"
    if low in IMAGE_EXTS:
        return "image"
    if low in ARCHIVE_EXTS:
        return "archive"
    return "other"


def build_normalized_tokens(file_path: Path) -> str:
    """
    Expands filename + parent folder breadcrumbs into searchable tokens, including
    normalized episode notation (e.g. 'S01E09' -> 's01e09 s1e9 e09 season 1 episode 9 ep 9').
    """
    parts = [p for p in file_path.parts if p and not p.endswith(":\\")]
    joined = " ".join(parts[-5:])
    clean = re.sub(r"[._\-\[\]()]+", " ", joined.lower())
    extra: List[str] = []

    for m in re.finditer(r"\bs(\d{1,2})e(\d{1,3})\b|\b(\d{1,2})x(\d{1,3})\b", clean):
        s_num = int(m.group(1) or m.group(3))
        e_num = int(m.group(2) or m.group(4))
        extra.extend([
            f"s{s_num:02d}e{e_num:02d}",
            f"s{s_num}e{e_num}",
            f"e{e_num:02d}",
            f"season {s_num} episode {e_num}",
            f"ep {e_num}",
        ])

    tokens = re.findall(r"[a-z0-9\u0980-\u09ff]+", clean)
    deduped = list(dict.fromkeys([*tokens, *extra]))
    return " ".join(deduped)[:600]


def compute_fast_fingerprint(file_path: Path, size_bytes: int, mtime_ns: int, *, hash_content: bool) -> str:
    """Computes SHA-256 only for moderately sized documents; uses zero-I/O stat tag for large media."""
    if not hash_content or size_bytes > 25 * 1024 * 1024:
        return f"stat:{size_bytes}:{mtime_ns}"
    h = hashlib.sha256()
    try:
        with open(file_path, "rb") as f:
            while True:
                buf = f.read(65536)
                if not buf:
                    break
                h.update(buf)
        return h.hexdigest()
    except OSError:
        return f"stat:{size_bytes}:{mtime_ns}"


def chunk_text_words(
    text: str,
    *,
    header_prefix: str,
    target_words: int = 500,
    overlap_words: int = 60,
    max_chunks: int = 30,
) -> List[str]:
    words = (text or "").split()
    if not words:
        return []
    chunks: List[str] = []
    step = max(100, target_words - overlap_words)
    idx = 0
    while idx < len(words) and len(chunks) < max_chunks:
        slice_words = words[idx:idx + target_words]
        if slice_words:
            chunks.append(f"{header_prefix}\n{' '.join(slice_words)}")
        idx += step
    return chunks


def _extract_pdf_text(file_path: Path, max_pages: int = 40) -> str:
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(file_path))
        pages_out: List[str] = []
        for i, page in enumerate(reader.pages[:max_pages]):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages_out.append(f"[Page {i + 1}] {txt}")
        return "\n".join(pages_out)
    except Exception as e:
        logger.debug("PDF extraction skipped on '%s': %s", file_path.name, e)
        return ""


def _extract_openxml_text(file_path: Path) -> str:
    """Pure-stdlib extractor for .docx, .xlsx, and .pptx XML contents."""
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            names = zf.namelist()
            xml_targets = [
                n for n in names
                if n == "word/document.xml"
                or n == "xl/sharedStrings.xml"
                or (n.startswith("ppt/slides/slide") and n.endswith(".xml"))
            ]
            texts: List[str] = []
            for target in sorted(xml_targets)[:35]:
                raw_xml = zf.read(target)
                root = ET.fromstring(raw_xml)
                parts = [elem.text.strip() for elem in root.iter() if elem.text and elem.text.strip()]
                if parts:
                    texts.append(" ".join(parts))
            return "\n".join(texts)
    except Exception as e:
        logger.debug("OpenXML extraction skipped on '%s': %s", file_path.name, e)
        return ""


def extract_file_chunks(
    file_path: Path,
    *,
    size_bytes: int,
    mtime_utc: datetime,
    normalized_tokens: str,
) -> Tuple[List[str], bool]:
    """
    Extracts grounded text chunks from supported documents/code/subtitles, or returns
    (chunks, needs_cloud_embedding). Media/binaries use metadata-only indexing (0 quota).
    """
    ext = file_path.suffix.lower()
    date_label = mtime_utc.astimezone(timezone.utc).strftime("%Y-%m-%d")
    header = f"[File: {file_path.name} | Folder: {file_path.parent} | Date: {date_label}]"

    if ext not in CONTENT_EXTRACTABLE_EXTS or size_bytes == 0 or size_bytes > 25 * 1024 * 1024:
        return [], False

    raw_text = ""
    if ext == ".pdf":
        raw_text = _extract_pdf_text(file_path)
    elif ext in OPENXML_EXTS:
        raw_text = _extract_openxml_text(file_path)
    elif ext in PLAIN_TEXT_EXTS:
        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                raw_text = f.read(220_000)
        except OSError:
            raw_text = ""

    raw_text = raw_text.strip()
    if not raw_text:
        return [], False

    chunks = chunk_text_words(raw_text, header_prefix=header, target_words=520, overlap_words=60)
    return chunks, bool(chunks)
