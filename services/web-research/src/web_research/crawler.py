import html as html_lib
import logging
import re
from typing import List, Optional
from urllib.parse import parse_qs, quote_plus, unquote, urlparse
import httpx
from contracts.research.models import WebSourceResult
from web_research.config import settings
from web_research.extractor import extract_clean_markdown
from web_research.security import is_safe_url

logger = logging.getLogger("web_research.crawler")

_DDG_LINK_RE = re.compile(
    r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_DDG_SNIPPET_RE = re.compile(
    r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>|<div[^>]+class="result__snippet"[^>]*>(.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)


def _strip_tags(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", raw or "")
    return " ".join(html_lib.unescape(txt).split()).strip()


def _unwrap_ddg_url(href: str) -> str:
    raw = html_lib.unescape(href or "").strip()
    if raw.startswith("//"):
        raw = "https:" + raw
    parsed = urlparse(raw)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        uddg = parse_qs(parsed.query).get("uddg")
        if uddg:
            return unquote(uddg[0])
    return raw


class SafeWebCrawler:
    def __init__(self, timeout: float = settings.REQUEST_TIMEOUT_SECONDS) -> None:
        self.timeout = timeout

    def _headers(self) -> dict:
        return {
            "User-Agent": settings.USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,bn;q=0.7",
            "Cache-Control": "no-cache",
        }

    def fetch_page(self, url: str) -> WebSourceResult:
        """Safely fetches and extracts content from a single URL with SSRF protection."""
        is_safe, reason = is_safe_url(url)
        if not is_safe:
            logger.warning(f"Blocked SSRF request to '{url}': {reason}")
            return WebSourceResult(
                url=url,
                title="",
                content_markdown="",
                snippet="",
                status="blocked_ssrf",
                error_message=reason,
            )

        try:
            with httpx.Client(
                timeout=self.timeout,
                headers=self._headers(),
                follow_redirects=True,
                max_redirects=3,
            ) as client:
                res = client.get(url)
                res.raise_for_status()

                content_bytes = res.content
                if len(content_bytes) > settings.MAX_CONTENT_LENGTH_BYTES:
                    content_bytes = content_bytes[: settings.MAX_CONTENT_LENGTH_BYTES]

                extracted = extract_clean_markdown(res.text)
                return WebSourceResult(
                    url=str(res.url),
                    title=extracted["title"],
                    content_markdown=extracted["content_markdown"],
                    snippet=extracted["snippet"],
                    status="success",
                )
        except Exception as e:
            logger.error(f"Error fetching '{url}': {e}")
            return WebSourceResult(
                url=url,
                title="",
                content_markdown="",
                snippet="",
                status="error",
                error_message=str(e),
            )

    def _search_duckduckgo(self, query: str, max_results: int = 4) -> List[WebSourceResult]:
        """Zero-API-key real web search via DuckDuckGo HTML endpoint."""
        search_url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
        is_safe, _ = is_safe_url(search_url)
        if not is_safe:
            return []
        out: List[WebSourceResult] = []
        try:
            with httpx.Client(
                timeout=self.timeout,
                headers=self._headers(),
                follow_redirects=True,
                max_redirects=2,
            ) as client:
                r = client.get(search_url)
                if r.status_code != 200:
                    return []
                body = r.text
                links = _DDG_LINK_RE.findall(body)
                snippets = [
                    _strip_tags(g1 or g2) for g1, g2 in _DDG_SNIPPET_RE.findall(body)
                ]
                for idx, (href, raw_title) in enumerate(links[:max_results]):
                    url = _unwrap_ddg_url(href)
                    title = _strip_tags(raw_title)
                    snippet = snippets[idx] if idx < len(snippets) else ""
                    if not url.startswith(("http://", "https://")):
                        continue
                    safe_ok, _ = is_safe_url(url)
                    if not safe_ok:
                        continue
                    page = self.fetch_page(url)
                    if page.status == "success" and page.content_markdown:
                        out.append(page)
                    elif snippet:
                        out.append(
                            WebSourceResult(
                                url=url,
                                title=title or url,
                                content_markdown=f"# {title or url}\n\n{snippet}\n\nSource: {url}",
                                snippet=snippet,
                                status="success",
                            )
                        )
        except Exception as e:
            logger.debug("DuckDuckGo search failed: %s", e)
        return out

    def _search_wikipedia_api(self, query: str, max_results: int = 2) -> List[WebSourceResult]:
        """Clean Wikipedia Opensearch fallback when DDG HTML is rate-limited."""
        api_url = (
            f"https://en.wikipedia.org/w/api.php?action=opensearch"
            f"&search={quote_plus(query)}&limit={max_results}&namespace=0&format=json"
        )
        is_safe, _ = is_safe_url(api_url)
        if not is_safe:
            return []
        out: List[WebSourceResult] = []
        try:
            wiki_headers = {"User-Agent": "AI-Workforce-Assistant/1.0 (local research worker)"}
            with httpx.Client(timeout=self.timeout, headers=wiki_headers) as client:
                r = client.get(api_url)
                if r.status_code != 200:
                    return []
                data = r.json()
                if isinstance(data, list) and len(data) >= 4:
                    titles, descs, urls = data[1], data[2], data[3]
                    for t, d, u in zip(titles, descs, urls):
                        page = self.fetch_page(str(u))
                        if page.status == "success" and page.content_markdown:
                            out.append(page)
                        elif d:
                            out.append(
                                WebSourceResult(
                                    url=str(u),
                                    title=str(t),
                                    content_markdown=f"# {t}\n\n{d}",
                                    snippet=str(d),
                                    status="success",
                                )
                            )
        except Exception as e:
            logger.debug("Wikipedia opensearch failed: %s", e)
        return out

    def _search_gemini_grounded(self, query: str, max_results: int = 3) -> List[WebSourceResult]:
        """
        Generic real web search via official Gemini API Google Search grounding tool
        (no scraping, no anti-bot issues, works for any topic/language/website).
        """
        api_key = (settings.GEMINI_API_KEY or "").strip()
        if not api_key:
            return []
        model_name = settings.GEMINI_MODEL or "gemini-flash-lite-latest"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        try:
            with httpx.Client(
                timeout=max(self.timeout, 14.0),
                headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            ) as client:
                r = client.post(
                    url,
                    json={
                        "contents": [{"role": "user", "parts": [{"text": query}]}],
                        "tools": [{"google_search": {}}],
                        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 900},
                    },
                )
                if r.status_code != 200:
                    logger.warning("Gemini Google Search grounding HTTP %s: %s", r.status_code, r.text[:160])
                    return []
                data = r.json()
                cand = (data.get("candidates") or [{}])[0]
                parts = (cand.get("content") or {}).get("parts") or []
                answer_text = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")).strip()
                gm = cand.get("groundingMetadata") or {}
                chunks = gm.get("groundingChunks") or []

                out: List[WebSourceResult] = []
                if answer_text:
                    src_lines = []
                    for ch in chunks[:max_results]:
                        web = (ch or {}).get("web") or {}
                        u = str(web.get("uri") or "").strip()
                        t = str(web.get("title") or u).strip()
                        if u:
                            src_lines.append(f"- [{t}]({u})")
                    md = answer_text + ("\n\nSources:\n" + "\n".join(src_lines) if src_lines else "")
                    first_web = ((chunks[0] if chunks else {}) or {}).get("web") or {}
                    out.append(
                        WebSourceResult(
                            url=str(first_web.get("uri") or "https://www.google.com/search"),
                            title=str(first_web.get("title") or f"Grounded Search: {query[:60]}"),
                            content_markdown=md,
                            snippet=answer_text[:280],
                            status="success",
                        )
                    )
                return out
        except Exception as e:
            logger.debug("Gemini grounded search failed: %s", e)
            return []

    def search_and_crawl(
        self,
        query: str,
        target_urls: Optional[List[str]] = None,
        max_sources: int = 3,
    ) -> List[WebSourceResult]:
        """Crawls explicit URLs OR runs real generic SSRF-safe search (Gemini Grounding / DDG / Wikipedia API)."""
        q = (query or "").strip()
        if not q and not target_urls:
            return []

        results: List[WebSourceResult] = []

        if target_urls:
            for url in target_urls[:max_sources]:
                results.append(self.fetch_page(url))
            return results

        # 1. Generic URLs directly inside query text
        inline_urls = re.findall(r"https?://[^\s)>\]\"']+", q)
        for u in inline_urls[:max_sources]:
            cleaned_u = u.rstrip(".,;:")
            page = self.fetch_page(cleaned_u)
            if page.status == "success":
                results.append(page)

        # 2. Official Gemini Google Search grounding (generic, works for any topic/website, no bot blocks)
        if not results:
            results.extend(self._search_gemini_grounded(q, max_results=max_sources))

        # 3. Fallback: DuckDuckGo HTML (generic)
        if len(results) < max_sources:
            ddg_hits = self._search_duckduckgo(q, max_results=max_sources)
            seen = {r.url for r in results}
            for hit in ddg_hits:
                if hit.url not in seen:
                    results.append(hit)
                    seen.add(hit.url)
                    if len(results) >= max_sources:
                        break

        # 4. Wikipedia Opensearch fallback (never fabricates fake placeholder sources!)
        if not results:
            results.extend(self._search_wikipedia_api(q, max_results=max_sources))

        if not results:
            results.append(
                WebSourceResult(
                    url="",
                    title="No live web sources retrieved",
                    content_markdown="",
                    snippet="",
                    status="error",
                    error_message=f"No accessible public web sources found for '{q}'.",
                )
            )
        return results[:max_sources]


safe_crawler = SafeWebCrawler()
