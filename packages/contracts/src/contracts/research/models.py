from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, HttpUrl


class WebSourceResult(BaseModel):
    url: str = Field(..., description="Target webpage URL")
    title: str = Field(default="", description="Extracted page title")
    content_markdown: str = Field(default="", description="Sanitized markdown text content")
    snippet: str = Field(default="", description="Brief preview snippet")
    status: str = Field(default="success", description="Status: 'success', 'blocked_ssrf', 'error'")
    error_message: Optional[str] = None
    is_complete_answer: bool = Field(
        default=False, description="True when the content is structured data that must be shown as is, not re-summarised"
    )


class ResearchRequest(BaseModel):
    query: str = Field(..., description="Research query or topic", min_length=2)
    target_urls: Optional[List[str]] = Field(default=None, description="Explicit URLs to research, if known")
    max_sources: int = Field(default=3, ge=1, le=10, description="Max web pages to retrieve")
    extract_full_text: bool = Field(default=True, description="Whether to extract complete markdown body")


class ResearchReport(BaseModel):
    id: str = Field(..., description="Unique research report ID")
    query: str = Field(..., description="Original research query")
    status: str = Field(default="completed", description="'completed', or 'failed' when no source could be read")
    summary: str = Field(..., description="Clean synthesized summary of findings for user chat display")
    prompt_safe_summary: str = Field(
        default="",
        description="XML-wrapped untrusted summary reserved strictly for LLM prompt injection defense",
    )
    key_findings: List[str] = Field(default_factory=list, description="Bullet points of key takeaways")
    sources: List[WebSourceResult] = Field(default_factory=list, description="Referenced web sources")
    taint_level: str = Field(default="untrusted", description="External web outputs are always tainted untrusted")
    injection_warnings: List[str] = Field(default_factory=list, description="Matched prompt-injection heuristic labels")
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
