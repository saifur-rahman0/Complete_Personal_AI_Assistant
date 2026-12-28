import httpx

from contracts.research.models import WebSourceResult
from web_research import crawler as crawler_module
from web_research import news_feeds as news_feeds_module
from web_research.crawler import SafeWebCrawler
from web_research.news_feeds import NewsFeedSearch, is_relevant, parse_feed, search_words

REQUEST = "Find the current Prime Minister of Bangladesh as of December 2026."


def _feed(*items: tuple[str, str, str]) -> str:
    body = "".join(f"<item><title>{t}</title><link>{u}</link><description>{d}</description></item>" for t, u, d in items)
    return f'<?xml version="1.0"?><rss><channel>{body}</channel></rss>'


def test_request_is_reduced_to_search_words():
    assert search_words(REQUEST) == ["current", "Prime", "Minister", "Bangladesh", "December", "2026"]
    assert search_words("বাংলাদেশের প্রধানমন্ত্রী কে?") == ["বাংলাদেশের", "প্রধানমন্ত্রী", "কে"]


def test_results_that_ignore_the_question_are_dropped():
    words = ["Prime", "Minister", "Bangladesh"]
    assert is_relevant(words, "Bangladeshi prime minister visits Japan")
    assert not is_relevant(words, "How to get help in Windows")


def test_bing_redirect_links_are_unwrapped():
    link = "http://www.bing.com/news/apiclick.aspx?ref=x&amp;url=https%3a%2f%2fexample.com%2fa&amp;c=1"
    assert parse_feed(_feed(("T", link, "D")))[0].url == "https://example.com/a"


def test_feeds_with_entity_definitions_are_refused():
    assert parse_feed('<!DOCTYPE r [<!ENTITY a "b">]><rss><channel><item><title>&a;</title></item></channel></rss>') == []


def test_search_combines_headlines_with_article_text(monkeypatch):
    monkeypatch.setattr(news_feeds_module, "is_safe_url", lambda url: (True, ""))
    story = ("Prime Minister of Bangladesh speaks", "https://example.com/pm", "The current prime minister spoke in December.")
    junk = ("How to get help in Windows", "https://example.com/help", "Open the app")

    def download(url: str) -> str:
        return _feed(story) if "news" in url else _feed(junk)

    def read_page(url: str) -> WebSourceResult:
        return WebSourceResult(url=url, status="error", error_message="403")

    found = NewsFeedSearch(download).search("Prime Minister Bangladesh", 3, read_page)
    assert [s.url for s in found][1:] == ["https://example.com/pm"]
    assert "headlines" in found[0].title
    assert "spoke in December" in found[1].content_markdown  # the page was closed, so the feed's own summary is used


def test_unreachable_feeds_give_no_results():
    def download(url: str) -> str:
        raise httpx.ConnectError("offline")

    assert NewsFeedSearch(download).search(REQUEST, 3, lambda url: WebSourceResult(url=url)) == []


def test_feeds_answer_when_the_other_searches_are_limited(monkeypatch):
    crawler = SafeWebCrawler()
    hit = WebSourceResult(url="https://example.com", title="T", content_markdown="text", status="success")
    monkeypatch.setattr(crawler, "_search_gemini_grounded", lambda *a, **k: [])
    monkeypatch.setattr(crawler, "_search_duckduckgo", lambda *a, **k: [])
    monkeypatch.setattr(crawler_module.news_feed_search, "search", lambda *a, **k: [hit])
    assert crawler.search_and_crawl(REQUEST) == [hit]


def test_a_limited_search_is_not_asked_again_right_away(monkeypatch):
    calls = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(202)

    real_client = httpx.Client
    monkeypatch.setattr(
        crawler_module.httpx, "Client", lambda **k: real_client(transport=httpx.MockTransport(answer))
    )
    monkeypatch.setattr(crawler_module, "is_safe_url", lambda url: (True, ""))
    crawler = SafeWebCrawler()
    assert crawler._search_duckduckgo("a") == [] and crawler._search_duckduckgo("b") == []
    assert len(calls) == 1


def test_questions_about_now_ask_only_for_recent_headlines():
    asked = []
    NewsFeedSearch(download=lambda url: asked.append(url) or "<rss/>").search("recent bank job circular", 3, lambda url: None)
    assert any("news.google.com" in url and "when%3A60d" in url for url in asked)
    asked.clear()
    NewsFeedSearch(download=lambda url: asked.append(url) or "<rss/>").search("history of Dhaka", 3, lambda url: None)
    assert not any("when" in url for url in asked)
