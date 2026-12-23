"""Search through public RSS feeds, which keep answering when the ordinary free searches are limited."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import html
import logging
import re
from typing import Callable, List
from urllib.parse import parse_qs, quote_plus, urlparse
from xml.etree import ElementTree

import httpx

from contracts.research.models import WebSourceResult
from core_security.http_tls import shared_ssl_context
from web_research.config import settings
from web_research.security import is_safe_url

logger = logging.getLogger("web_research.news_feeds")

_MAX_FEED_CHARS = 1_500_000
_MAX_HEADLINES = 10
_MAX_WORDS = 7
_FEED_AGENT = "AI-Workforce-Assistant/1.0"
_REQUEST_WORDS = {
    # How people phrase a request, not what they want to know.
    "a", "about", "actual", "all", "an", "and", "any", "are", "as", "at", "behind", "by", "can", "check", "could", "currently",
    "details", "determine", "do", "does", "facts", "find", "for", "from", "get", "give", "having", "how", "i", "in",
    "information", "into", "is", "it", "its", "list", "look", "me", "my", "now", "of", "on", "online", "or", "out", "please",
    "research", "search", "show", "story", "summarize", "summary", "tell", "that", "the", "their", "these", "this", "to",
    "today", "up", "was", "we", "web", "were", "what", "when", "where", "which", "who", "whose", "why", "will", "with", "you",
}


_RECENT_WORDS = {
    "recent", "recently", "latest", "current", "currently", "new", "newest", "now", "today", "ongoing", "running", "upcoming",
    "সাম্প্রতিক", "সম্প্রতি", "নতুন", "এখন", "আজ", "আজকের", "চলমান", "বর্তমান", "বর্তমানে",
}
_RECENT_DAYS = 60


@dataclass(frozen=True)
class FeedItem:
    title: str
    url: str
    summary: str
    published: str


def search_words(request: str) -> List[str]:
    """Reduces a whole-sentence request to the words worth searching for."""
    # Bangla vowel signs are combining marks, which \w does not match.
    words = re.findall(r"(?:[\w\u0980-\u09FF]|(?<=\w)[.'’-](?=\w))+", request or "")
    kept = [w for w in words if w.lower() not in _REQUEST_WORDS]
    return list(dict.fromkeys(kept or words))[:_MAX_WORDS]


def wants_recent(request: str) -> bool:
    """True when old results would be a wrong answer, for example for open job circulars."""
    return any(w in _RECENT_WORDS for w in re.findall(r"[\w\u0980-\u09FF]+", (request or "").lower()))


def count_matches(words: List[str], text: str) -> int:
    """How many of the words a text mentions. Endings differ ("Bangladesh", "Bangladeshi"), so long words may be cut."""
    low = text.lower()
    return sum((w.lower() if len(w) <= 5 else w.lower()[: len(w) - 2]) in low for w in words)


def is_relevant(words: List[str], text: str) -> bool:
    """False for results that do not mention the request, which one feed returns for automated clients."""
    return count_matches(words, text) >= max(1, (len(words) + 1) // 2)


def _plain(raw: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(raw or ""))).split())


def _target_url(link: str) -> str:
    """Bing links go through its own redirect page, which carries the real address."""
    parsed = urlparse(link)
    if (parsed.hostname or "").endswith("bing.com") and parsed.path.endswith("/apiclick.aspx"):
        return (parse_qs(parsed.query).get("url") or [link])[0]
    return link


def parse_feed(xml_text: str) -> List[FeedItem]:
    if len(xml_text) > _MAX_FEED_CHARS or "<!DOCTYPE" in xml_text or "<!ENTITY" in xml_text:
        return []  # a feed needs neither, and entity definitions can be used to exhaust memory
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError:
        return []
    return [
        FeedItem(
            title=_plain(item.findtext("title") or ""),
            url=_target_url((item.findtext("link") or "").strip()),
            summary=_plain(item.findtext("description") or ""),
            published=(item.findtext("pubDate") or "").strip(),
        )
        for item in root.iter("item")
    ]


def _download(url: str) -> str:
    with httpx.Client(
        verify=shared_ssl_context(),
        timeout=settings.REQUEST_TIMEOUT_SECONDS,
        headers={"User-Agent": _FEED_AGENT, "Accept": "application/rss+xml,application/xml"},
        follow_redirects=True,
        max_redirects=2,
    ) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.text


class NewsFeedSearch:
    def __init__(self, download: Callable[[str], str] = _download) -> None:
        self._download = download

    def _items(self, url: str) -> List[FeedItem]:
        try:
            return parse_feed(self._download(url))
        except httpx.HTTPError as e:
            logger.warning("Feed %s did not answer: %s", urlparse(url).hostname, e)
            return []

    def _bing(self, path: str, words: List[str]) -> List[FeedItem]:
        # Long queries often match nothing, so try again with only the first words.
        for count in dict.fromkeys((len(words), 4)):
            items = self._items(f"https://www.bing.com/{path}?q={quote_plus(' '.join(words[:count]))}&format=rss")
            matching = [i for i in items if is_relevant(words[:count], f"{i.title} {i.summary}") and is_safe_url(i.url)[0]]
            if matching:
                return matching
        return []

    def _headlines(self, words: List[str], recent: bool = False) -> List[WebSourceResult]:
        """Google News links cannot be opened by a program, so its dated headlines are used as one source."""
        query = quote_plus(" ".join(words) + (f" when:{_RECENT_DAYS}d" if recent else ""))
        language = "hl=bn&gl=BD&ceid=BD:bn" if re.search(r"[\u0980-\u09FF]", " ".join(words)) else "hl=en-US&gl=US&ceid=US:en"
        items = [i for i in self._items(f"https://news.google.com/rss/search?q={query}&{language}") if is_relevant(words, i.title)]
        if not items:
            return []
        lines = [f"- {i.title} ({i.published})" for i in items[:_MAX_HEADLINES]]
        return [
            WebSourceResult(
                url=f"https://news.google.com/search?q={query}&{language}",
                title=f"Google News headlines{f' of the last {_RECENT_DAYS} days' if recent else ''}: {' '.join(words)}",
                content_markdown="\n".join(lines),
                snippet=items[0].title,
                status="success",
            )
        ]

    def search(
        self, request: str, max_sources: int, read_page: Callable[[str], WebSourceResult]
    ) -> List[WebSourceResult]:
        """Returns recent headlines plus the articles behind the best matches."""
        words = search_words(request)
        if not words:
            return []
        with ThreadPoolExecutor(max_workers=4) as pool:
            headlines, news, web = (
                pool.submit(self._headlines, words, wants_recent(request)),
                pool.submit(self._bing, "news/search", words),
                pool.submit(self._bing, "search", words),
            )
            results = headlines.result()
            articles = list({i.url: i for i in news.result() + web.result()}.values())
            articles.sort(key=lambda i: -count_matches(words, f"{i.title} {i.summary}"))
            wanted = articles[: max(1, max_sources - len(results))]
            pages = list(pool.map(read_page, [i.url for i in wanted]))
        for item, page in zip(wanted, pages):
            if page.status == "success" and page.content_markdown:
                results.append(page)
            elif item.summary:
                text = f"{item.title} ({item.published})\n\n{item.summary}"
                results.append(
                    WebSourceResult(url=item.url, title=item.title, content_markdown=text, snippet=item.summary[:280], status="success")
                )
        return results[:max_sources]


news_feed_search = NewsFeedSearch()
