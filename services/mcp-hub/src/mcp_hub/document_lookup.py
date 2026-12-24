"""Finds a piece of information inside the user's documents and reports exactly which files were checked."""

from __future__ import annotations

from pathlib import PurePath
import re
from typing import Any, Callable, Dict, List

from mcp_core.protocol import ToolCallResult

_MAX_FILES = 15
_PICTURE_TYPES = {"png", "jpg", "jpeg", "webp", "gif", "bmp"}
_READABLE_TYPES = {"pdf", "docx", "xlsx", "pptx", "txt", "md", "csv"} | _PICTURE_TYPES
_LISTED_NAMES = 8


def candidate_files(search_response: Dict[str, Any], file_query: str) -> List[Dict[str, Any]]:
    """Keeps readable documents whose name or folder matches the query, one copy of each."""
    words = [w for w in re.findall(r"\w+", file_query.lower()) if len(w) > 1]
    seen: set[str] = set()
    ranked: List[tuple[int, Dict[str, Any]]] = []
    for hit in search_response.get("results") or []:
        file = hit.get("file") or {}
        if str(file.get("file_type") or "").lower().lstrip(".") not in _READABLE_TYPES:
            continue
        name = str(file.get("file_name") or "").lower()
        folder = str(file.get("parent_dir") or "").lower()
        name_hits = sum(w in name for w in words)
        # The name of a picture says little (IMG_2024.jpg), so what was read in it counts too.
        inside = str(hit.get("matched_chunk") or "").lower() if file["file_type"].lower().lstrip(".") in _PICTURE_TYPES else ""
        if not name_hits and not any(w in folder or w in inside for w in words):
            continue
        key = str(file.get("file_hash") or file.get("file_path"))
        if key in seen:
            continue
        seen.add(key)
        ranked.append((name_hits, file))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return [file for _, file in ranked[:_MAX_FILES]]


def find_info_in_files(
    file_query: str,
    looking_for: str,
    *,
    search: Callable[[str], Dict[str, Any]],
    read_documents: Callable[[List[str], str], ToolCallResult],
) -> ToolCallResult:
    files = candidate_files(search(file_query), file_query)
    if not files:
        return _result(False, f"No readable document matching '{file_query}' is in the file index, so nothing was checked.", [])

    task = read_documents([str(f["file_path"]) for f in files], looking_for)
    if not task.ok:
        task.text = f"The {len(files)} matching files were found but could not be opened. {task.text}"
        return task
    checks = ((task.data or {}).get("result_data") or {}).get("files") or []
    return _result(True, describe(checks, looking_for), checks)


def describe(checks: List[Dict[str, Any]], looking_for: str) -> str:
    matches = [c for c in checks if c.get("matches")]
    missing = [c for c in checks if c.get("readable") and not c.get("matches")]
    unreadable = [c for c in checks if not c.get("readable")]
    lines = [f"Checked {len(checks) - len(unreadable)} file(s) for '{looking_for}': found in {len(matches)}."]
    for check in matches:
        url = "file:///" + str(check["path"]).replace("\\", "/").replace(" ", "%20")
        lines.append(f"• [{check['name']}]({url})")
        lines.extend(f"  > {text}" for text in check["matches"])
    if missing:
        lines.append(f"Not found in: {_names(missing)}.")
    if unreadable:
        lines.append(f"Could not be read: {_names(unreadable)}.")
    return "\n".join(lines)


def _names(checks: List[Dict[str, Any]]) -> str:
    names = [str(c.get("name") or PurePath(str(c.get("path"))).name) for c in checks]
    extra = f" and {len(names) - _LISTED_NAMES} more" if len(names) > _LISTED_NAMES else ""
    return ", ".join(names[:_LISTED_NAMES]) + extra


def _result(ok: bool, text: str, checks: List[Dict[str, Any]]) -> ToolCallResult:
    return ToolCallResult(
        ok=ok,
        status="completed" if ok else "failed",
        namespace="",
        tool="",
        data={
            "files_checked": sum(bool(c.get("readable")) for c in checks),
            "files_with_match": sum(bool(c.get("matches")) for c in checks),
            "files": checks,
        },
        text=text[:8000],
        error=None if ok else text,
        final_answer=ok,
    )
