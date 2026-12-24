"""Looks inside documents (text and hyperlinks) for specific information."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Callable, Dict, List

from windows_agent.indexer.extractors import detect_bijoy_ansi_garbled, extract_document_links, extract_document_text
from windows_agent.indexer.image_text import READABLE_PICTURES

_MAX_BYTES = 25 * 1024 * 1024
_MAX_MATCHES_PER_FILE = 4
# Looking at a picture with the model takes some seconds, so only the best matches get that.
_MAX_LOOKED_AT = 4
_CONTEXT_CHARS = 70
_GENERIC_WORDS = {
    "a", "address", "an", "and", "any", "find", "for", "in", "info", "is", "link", "links", "my", "number", "of", "or",
    "profile", "the", "there", "url", "username", "website",
}
_PATTERNS = {
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+\w"),
    "phone": re.compile(r"(?<!\d)\+?\d[\d\s()-]{7,16}\d(?!\d)"),
}
_PATTERN_WORDS = {"email": "email", "mail": "email", "gmail": "email", "phone": "phone", "mobile": "phone"}


def search_terms(looking_for: str) -> List[str]:
    words = re.findall(r"\w+", looking_for.lower())
    specific = [w for w in words if w not in _GENERIC_WORDS]
    return list(dict.fromkeys(specific or words))


def match_document(text: str, links: List[str], looking_for: str) -> List[str]:
    """Returns the links and short excerpts that contain what was asked for, links first."""
    terms = search_terms(looking_for)
    if not terms:
        return []
    found = [link for link in links if any(term in link.lower() for term in terms)]
    for term in terms:
        kind = _PATTERN_WORDS.get(term)
        if kind:
            found.extend(m.group(0).strip() for m in _PATTERNS[kind].finditer(text))
    if not found:
        for term in terms:
            for m in re.finditer(re.escape(term), text, re.IGNORECASE):
                excerpt = text[max(0, m.start() - _CONTEXT_CHARS): m.end() + _CONTEXT_CHARS]
                found.append(" ".join(excerpt.split()))
    return list(dict.fromkeys(found))[:_MAX_MATCHES_PER_FILE]


def is_picture_like(path: Path) -> bool:
    return path.suffix.lower() in READABLE_PICTURES or path.suffix.lower() == ".pdf"


def find_in_documents(
    paths: List[str],
    looking_for: str,
    *,
    resolve: Callable[[str], Path],
    text_in_pictures: Callable[[Path, bool], str] = lambda _path, _use_model: "",
) -> List[Dict[str, Any]]:
    """Checks each document. Files that cannot be read are reported as such, never as 'not found'."""
    results: List[Dict[str, Any]] = []
    looked_at = 0
    for raw_path in paths:
        entry: Dict[str, Any] = {"path": raw_path, "name": Path(raw_path).name, "readable": False, "matches": []}
        results.append(entry)
        try:
            path = resolve(raw_path)
            if not path.is_file() or path.stat().st_size > _MAX_BYTES:
                continue
            text, links = extract_document_text(path), extract_document_links(path)
            if is_picture_like(path) and (not text or detect_bijoy_ansi_garbled(text)):
                text = text_in_pictures(path, looked_at < _MAX_LOOKED_AT)
                looked_at += 1
        except (OSError, ValueError):
            continue
        entry["readable"] = bool(text or links)
        entry["matches"] = match_document(text, links, looking_for)
    return results
