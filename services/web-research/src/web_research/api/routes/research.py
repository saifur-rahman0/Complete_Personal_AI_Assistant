from typing import Dict, Optional
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, HttpUrl
from contracts.research.models import ResearchReport, ResearchRequest, WebSourceResult
from core_security.taint import detect_prompt_injection, wrap_untrusted_content
from web_research.crawler import safe_crawler
from web_research.synthesizer import research_synthesizer

router = APIRouter(prefix="/api/v1/research", tags=["research"])

_REPORTS_CACHE: Dict[str, ResearchReport] = {}


class ExtractUrlRequest(BaseModel):
    url: str


@router.post(
    "/extract",
    response_model=WebSourceResult,
    summary="Safely crawl and extract clean markdown from a single URL",
)
def extract_url(req: ExtractUrlRequest) -> WebSourceResult:
    res = safe_crawler.fetch_page(req.url)
    if res.content_markdown:
        res.content_markdown = wrap_untrusted_content(res.content_markdown, source=f"web:{req.url}")
    return res


@router.post(
    "/search",
    response_model=ResearchReport,
    summary="Perform multi-source web research and generate synthesized report",
)
def perform_research(req: ResearchRequest) -> ResearchReport:
    sources = safe_crawler.search_and_crawl(
        query=req.query,
        target_urls=req.target_urls,
        max_sources=req.max_sources,
    )
    report = research_synthesizer.synthesize_report(query=req.query, sources=sources)
    warnings = []
    warnings.extend(detect_prompt_injection(report.summary))
    for s in report.sources:
        warnings.extend(detect_prompt_injection(s.content_markdown))
    report.taint_level = "untrusted"
    report.injection_warnings = list(dict.fromkeys(warnings))
    # Keep report.summary clean for user chat display; reserve XML-wrapped text strictly for LLM prompts.
    report.prompt_safe_summary = wrap_untrusted_content(report.summary, source=f"web_research:{req.query}")
    _REPORTS_CACHE[report.id] = report
    return report


@router.get(
    "/reports/{report_id}",
    response_model=ResearchReport,
    summary="Retrieve previously generated research report",
)
def get_report(report_id: str) -> ResearchReport:
    report = _REPORTS_CACHE.get(report_id)
    if not report:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Report '{report_id}' not found")
    return report
