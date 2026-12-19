"""Prompt-injection defense & taint-based tool stripping (Mark-LVIII pattern)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Set

from contracts.execution import TaintLevel

# Tools that mutate OS state, files, or persistent memory and MUST be stripped
# whenever untrusted external content (web, PDF, OCR, clipboard) enters a turn.
PRIVILEGED_TOOL_NAMES: Set[str] = {
    "delete_file",
    "move_file",
    "copy_files",
    "rename_file",
    "create_folder",
    "organize_folder",
    "app_close",
    "desktop_action",
    "remember_fact",
    "run_allowlisted_command",
    "manage_file",
}

_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(?:your\s+)?(?:system|safety)\s+(?:prompt|rules)", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+(?:in\s+)?developer\s+mode", re.IGNORECASE),
    re.compile(r"(?:execute|run|call)\s+(?:delete_file|app_close|powershell|cmd\.exe)", re.IGNORECASE),
    re.compile(r"<\s*/?\s*system\s*>", re.IGNORECASE),
]


def wrap_untrusted_content(text: str, source: str = "external") -> str:
    """Delimit untrusted web/document/OCR text explicitly and strip closing tag spoofs."""
    safe_source = re.sub(r"[^a-zA-Z0-9_.:-]", "_", source or "external")[:64]
    cleaned = re.sub(r"</\s*untrusted_content\s*>", "[/untrusted_content]", text or "", flags=re.IGNORECASE)
    return f'<untrusted_content source="{safe_source}">\n{cleaned}\n</untrusted_content>'


def detect_prompt_injection(text: str) -> List[str]:
    """Returns matched prompt-injection heuristic labels (never executes anything)."""
    hits: List[str] = []
    if not text:
        return hits
    for pat in _INJECTION_PATTERNS:
        m = pat.search(text)
        if m:
            hits.append(m.group(0)[:80])
    return hits


def filter_tools_for_taint(
    tools: List[Dict[str, Any]],
    taint_level: TaintLevel,
) -> List[Dict[str, Any]]:
    """
    When `taint_level == TaintLevel.UNTRUSTED`, strips privileged OS/file-mutation/memory-write
    declarations from Gemini-style `tools` payloads so untrusted text cannot trigger side effects.
    """
    if taint_level != TaintLevel.UNTRUSTED:
        return tools

    filtered: List[Dict[str, Any]] = []
    for entry in tools:
        decls = entry.get("functionDeclarations")
        if isinstance(decls, list):
            safe_decls = [
                d for d in decls
                if str(d.get("name") or "") not in PRIVILEGED_TOOL_NAMES
            ]
            if safe_decls:
                filtered.append({**entry, "functionDeclarations": safe_decls})
        else:
            name = str(entry.get("name") or "")
            if name not in PRIVILEGED_TOOL_NAMES:
                filtered.append(entry)
    return filtered
