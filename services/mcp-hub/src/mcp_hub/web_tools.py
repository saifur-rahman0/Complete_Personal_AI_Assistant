"""Turns web-research responses into tool results that say plainly whether anything was found."""

from __future__ import annotations

from typing import Any, Dict

from mcp_core.protocol import ToolCallResult

_MAX_TEXT = 8000


def search_result(report: Dict[str, Any]) -> ToolCallResult:
    """Maps a research report; a report without a readable source is a failure, not a finding."""
    ok = report.get("status", "completed") == "completed"
    text = str(report.get("summary") or "The web search returned nothing.")[:_MAX_TEXT]
    readable = [s for s in report.get("sources") or [] if s.get("status") == "success"]
    return ToolCallResult(
        ok=ok,
        status="completed" if ok else "failed",
        namespace="",
        tool="",
        data=report,
        text=text,
        error=None if ok else text[:500],
        final_answer=ok and bool(readable) and all(s.get("is_complete_answer") for s in readable),
    )


def page_result(page: Dict[str, Any]) -> ToolCallResult:
    """Maps one extracted page, including its content instead of only its title."""
    ok = page.get("status") == "success" and bool(page.get("content_markdown"))
    text = str(page["content_markdown"] if ok else page.get("error_message") or "The page could not be read.")
    return ToolCallResult(
        ok=ok,
        status="completed" if ok else "failed",
        namespace="",
        tool="",
        data=page,
        text=text[:_MAX_TEXT],
        error=None if ok else text[:500],
        final_answer=ok and bool(page.get("is_complete_answer")),
    )
