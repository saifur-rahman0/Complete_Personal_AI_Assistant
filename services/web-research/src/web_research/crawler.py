import html as html_lib
import logging
import re
import time
from typing import Dict, List, Optional
from urllib.parse import parse_qs, quote_plus, unquote, urlparse
import httpx
from core_security.http_tls import shared_ssl_context
from contracts.research.models import WebSourceResult
from web_research.config import settings
from web_research.extractor import extract_clean_markdown
from web_research.github_source import github_source, guess_github_owner, parse_github_target
from web_research.news_feeds import news_feed_search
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


# After a "too many requests" answer, asking again right away only wastes the user's time.
_LIMITED_PAUSE_SECONDS = 900.0


class UnsafeRedirectError(Exception):
    """A page tried to redirect the crawler to an address that is not allowed."""


def _reject_unsafe_request(request: httpx.Request) -> None:
    """Checks every hop, because a public page can redirect to a private address."""
    is_safe, reason = is_safe_url(str(request.url))
    if not is_safe:
        raise UnsafeRedirectError(reason)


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
        self._paused_until: Dict[str, float] = {}

    def _pause(self, provider: str) -> None:
        self._paused_until[provider] = time.monotonic() + _LIMITED_PAUSE_SECONDS

    def _is_paused(self, provider: str) -> bool:
        return time.monotonic() < self._paused_until.get(provider, 0.0)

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
                verify=shared_ssl_context(),
                timeout=self.timeout,
                headers=self._headers(),
                follow_redirects=True,
                max_redirects=3,
                event_hooks={"request": [_reject_unsafe_request]},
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
        except UnsafeRedirectError as e:
            logger.warning("Blocked unsafe redirect from '%s': %s", url, e)
            return WebSourceResult(url=url, status="blocked_ssrf", error_message=str(e))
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
        if not is_safe or self._is_paused("duckduckgo"):
            return []
        out: List[WebSourceResult] = []
        try:
            with httpx.Client(
                verify=shared_ssl_context(),
                timeout=self.timeout,
                headers=self._headers(),
                follow_redirects=True,
                max_redirects=2,
            ) as client:
                r = client.get(search_url)
                if r.status_code != 200:
                    logger.warning("DuckDuckGo is limiting automated searches (HTTP %s).", r.status_code)
                    self._pause("duckduckgo")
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
        """Full-text Wikipedia search with article introductions, used when the web search engines are rate-limited."""
        contact = settings.WIKIPEDIA_CONTACT.strip()
        if not contact:
            return []
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": query[:280],
            "gsrlimit": max_results,
            "prop": "extracts|info",
            "exintro": 1,
            "explaintext": 1,
            "exlimit": "max",
            "inprop": "url",
        }
        headers = {"User-Agent": f"AI-Workforce-Assistant/1.0 ({contact})"}
        try:
            with httpx.Client(verify=shared_ssl_context(), timeout=self.timeout, headers=headers) as client:
                r = client.get("https://en.wikipedia.org/w/api.php", params=params)
                r.raise_for_status()
                pages = ((r.json().get("query") or {}).get("pages") or {}).values()
        except (httpx.HTTPError, ValueError) as e:
            logger.warning("Wikipedia search failed: %s", e)
            return []
        out: List[WebSourceResult] = []
        for page in sorted(pages, key=lambda item: item.get("index", 0)):
            extract = str(page.get("extract") or "").strip()
            if extract:
                title = f"{page.get('title')} (Wikipedia)"
                out.append(
                    WebSourceResult(
                        url=str(page.get("fullurl") or ""), title=title, content_markdown=extract, snippet=extract[:280]
                    )
                )
        return out

    def _search_gemini_grounded(self, query: str, max_results: int = 3) -> List[WebSourceResult]:
        """
        Generic real web search via official Gemini API Google Search grounding tool
        (no scraping, no anti-bot issues, works for any topic/language/website).
        """
        api_key = (settings.GEMINI_API_KEY or "").strip()
        if not api_key or self._is_paused("gemini"):
            return []
        model_name = settings.GEMINI_MODEL or "gemini-flash-lite-latest"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        try:
            with httpx.Client(
                verify=shared_ssl_context(),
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
                    if r.status_code == 429:
                        self._pause("gemini")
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

    def read_url(self, url: str) -> WebSourceResult:
        """Reads one page, using GitHub's API for GitHub profiles and repositories."""
        github_target = parse_github_target(url)
        return github_source.fetch(github_target) if github_target else self.fetch_page(url)

    def search_and_crawl(
        self,
        query: str,
        target_urls: Optional[List[str]] = None,
        max_sources: int = 3,
    ) -> List[WebSourceResult]:
        """Crawls explicit URLs OR runs real generic SSRF-safe search (Gemini Grounding / DDG / news feeds / Wikipedia API)."""
        q = (query or "").strip()
        if not q and not target_urls:
            return []

        results: List[WebSourceResult] = []

        if target_urls:
            for url in target_urls[:max_sources]:
                results.append(self.read_url(url))
            return results

        # 0. GitHub profiles and repositories have an exact public API, so nothing has to be searched or guessed.
        github_target = parse_github_target(q)
        if github_target:
            return [github_source.fetch(github_target)]
        guessed_target = guess_github_owner(q)
        if guessed_target:
            guessed = github_source.fetch(guessed_target)
            if guessed.status == "success":
                return [guessed]

        # 1. Generic URLs directly inside query text
        inline_urls = re.findall(r"https?://[^\s)>\]\"']+", q)
        for u in inline_urls[:max_sources]:
            results.append(self.fetch_page(u.rstrip(".,;:")))
        if results:
            # The user named the page. If it cannot be read, say so instead of answering from other pages.
            return results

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

        # 4. Public news and search feeds
        if not results:
            results.extend(news_feed_search.search(q, max_sources, self.fetch_page))

        # 5. Wikipedia full-text search fallback (never fabricates fake placeholder sources!)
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
                    error_message="No search source had anything about this. Try other words, or give the address of a page to read.",
                )
            )
        return results[:max_sources]


safe_crawler = SafeWebCrawler()
