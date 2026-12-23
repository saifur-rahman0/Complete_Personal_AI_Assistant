from datetime import datetime, timezone
import hashlib
import importlib.util
import logging
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple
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
_MAX_PLAIN_TEXT_CHARS = 220_000
_MAX_LINKS = 60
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


_BIJOY_MARKERS = (
    "cix¶", "wbqš¿", "†iRv", "u¨vey", "‡evW", "evsjv", "eivei",
    "cÖwZ", "wk¶v", "mvaviY", "MYcÖRvZš¿x", "evsjv‡`k", "Z_¨",
)
_BIJOY_MOJIBAKE_CHARS = set("¶š¿†‡¨©ª«¬ƒ„…Š‹ŒŽ‘’“”•–—˜™›œŸ¡¢£¤¥¦§")


def detect_bijoy_ansi_garbled(text: str) -> bool:
    """
    Detects SutonnyMJ/Bijoy ANSI-encoded Bengali PDFs extracted as Latin-1 mojibake
    (e.g. 'eivei cix¶v wbqš¿K †iRvë'). Prevents garbled strings from wasting cloud
    embedding quota or polluting semantic vector search silently.
    """
    sample = (text or "")[:4000]
    if len(sample) < 30:
        return False
    low = sample.lower()
    marker_hits = sum(1 for m in _BIJOY_MARKERS if m.lower() in low)
    if marker_hits >= 2:
        return True
    non_space = [ch for ch in sample if not ch.isspace()]
    if not non_space:
        return False
    # If real Unicode Bengali characters already dominate, it's properly encoded.
    bangla_unicode = sum(1 for ch in non_space if "\u0980" <= ch <= "\u09ff")
    if bangla_unicode / len(non_space) > 0.15:
        return False
    mojibake_hits = sum(1 for ch in non_space if ch in _BIJOY_MOJIBAKE_CHARS)
    if mojibake_hits >= 6 and (mojibake_hits / len(non_space)) >= 0.015:
        return True
    return False


def _try_ocr_pdf(file_path: Path, max_pages: int = 8) -> Tuple[str, bool]:
    """
    Optional zero-bloat OCR fallback for scanned image-only PDFs.
    Runs only if both `pytesseract` and `pdf2image` are already installed.
    Returns (extracted_text, ocr_available).
    """
    if importlib.util.find_spec("pytesseract") is None or importlib.util.find_spec("pdf2image") is None:
        return "", False
    try:
        import pytesseract
        from pdf2image import convert_from_path

        images = convert_from_path(str(file_path), first_page=1, last_page=max_pages, dpi=150)
        pages_out: List[str] = []
        for idx, img in enumerate(images, start=1):
            try:
                txt = (pytesseract.image_to_string(img, lang="ben+eng") or "").strip()
            except Exception:
                txt = (pytesseract.image_to_string(img) or "").strip()
            if txt:
                pages_out.append(f"[Page {idx} OCR] {txt}")
        return "\n".join(pages_out), True
    except Exception as e:
        logger.debug("Optional PDF OCR skipped on '%s': %s", file_path.name, e)
        return "", True


def _extract_pdf_text_with_meta(file_path: Path, max_pages: int = 40) -> Tuple[str, Dict[str, str]]:
    meta: Dict[str, str] = {}
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(file_path))
        pages_out: List[str] = []
        for i, page in enumerate(reader.pages[:max_pages]):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages_out.append(f"[Page {i + 1}] {txt}")
        combined = "\n".join(pages_out).strip()
        if not combined and len(reader.pages) > 0:
            ocr_text, ocr_available = _try_ocr_pdf(file_path)
            if ocr_text:
                meta["ocr"] = "applied"
                combined = ocr_text
            else:
                meta["pdf_status"] = "scanned_image_no_text" if not ocr_available else "ocr_empty"
        return combined, meta
    except Exception as e:
        logger.debug("PDF extraction skipped on '%s': %s", file_path.name, e)
        meta["pdf_status"] = "extract_error"
        return "", meta


def _extract_pdf_text(file_path: Path, max_pages: int = 40) -> str:
    txt, _ = _extract_pdf_text_with_meta(file_path, max_pages=max_pages)
    return txt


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


def extract_document_text(file_path: Path) -> str:
    """Returns the plain text of a supported document, or an empty string."""
    ext = file_path.suffix.lower()
    if ext == ".pdf":
        return _extract_pdf_text(file_path)
    if ext in OPENXML_EXTS:
        return _extract_openxml_text(file_path)
    if ext in PLAIN_TEXT_EXTS:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            return f.read(_MAX_PLAIN_TEXT_CHARS)
    return ""


def extract_document_links(file_path: Path) -> List[str]:
    """
    Returns hyperlink targets from a PDF or Office file. A CV often shows only the word "GitHub",
    with the address stored in the link and absent from the text.
    """
    ext = file_path.suffix.lower()
    try:
        if ext == ".pdf":
            links = _pdf_links(file_path)
        elif ext in OPENXML_EXTS:
            links = _openxml_links(file_path)
        else:
            return []
    except Exception as e:
        logger.debug("Link extraction skipped on '%s': %s", file_path.name, e)
        return []
    return list(dict.fromkeys(links))[:_MAX_LINKS]


def _pdf_links(file_path: Path) -> List[str]:
    from pypdf import PdfReader

    links: List[str] = []
    for page in PdfReader(str(file_path)).pages[:40]:
        for ref in page.get("/Annots") or []:
            action = ref.get_object().get("/A")
            uri = action.get_object().get("/URI") if action else None
            if uri:
                links.append(str(uri))
    return links


def _openxml_links(file_path: Path) -> List[str]:
    links: List[str] = []
    with zipfile.ZipFile(file_path, "r") as zf:
        for name in [n for n in zf.namelist() if n.endswith(".rels")][:60]:
            for rel in ET.fromstring(zf.read(name)):
                if str(rel.get("Type") or "").endswith("/hyperlink") and rel.get("Target"):
                    links.append(str(rel.get("Target")))
    return links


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
    pdf_meta: Dict[str, str] = {}
    if ext == ".pdf":
        raw_text, pdf_meta = _extract_pdf_text_with_meta(file_path)
    elif ext in OPENXML_EXTS:
        raw_text = _extract_openxml_text(file_path)
    elif ext in PLAIN_TEXT_EXTS:
        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                raw_text = f.read(_MAX_PLAIN_TEXT_CHARS)
        except OSError:
            raw_text = ""

    raw_text = raw_text.strip()
    links = extract_document_links(file_path) if raw_text else []
    if links:
        raw_text = f"Links: {' '.join(links)}\n{raw_text}"
    if not raw_text:
        if pdf_meta.get("pdf_status") == "scanned_image_no_text":
            return [f"{header}\n[PDF: scanned_image_no_text — metadata indexed; OCR not installed]"], False
        return [], False

    if detect_bijoy_ansi_garbled(raw_text):
        snippet = " ".join(raw_text.split())[:220]
        flagged = (
            f"{header}\n"
            f"[ENCODING: suspected_bijoy_ansi — non-Unicode Bengali font detected; skipped cloud embedding]\n"
            f"{snippet}"
        )
        return [flagged], False

    if pdf_meta.get("ocr") == "applied":
        header = f"{header} [OCR]"

    chunks = chunk_text_words(raw_text, header_prefix=header, target_words=520, overlap_words=60)
    return chunks, bool(chunks)
