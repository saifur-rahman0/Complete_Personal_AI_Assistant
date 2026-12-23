import httpx
import pytest

from web_research.crawler import SafeWebCrawler, UnsafeRedirectError, _reject_unsafe_request
from web_research.github_source import GitHubSource, GitHubTarget, guess_github_owner, parse_github_target
from web_research.synthesizer import ResearchSynthesizer


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Browse https://github.com/octocat/ and list repositories", GitHubTarget("octocat")),
        ("see github.com/octocat/Hello-World.git", GitHubTarget("octocat", "Hello-World")),
        ("https://api.github.com/users/octocat/repos", GitHubTarget("octocat")),
        ("https://api.github.com/repos/octocat/Hello-World", GitHubTarget("octocat", "Hello-World")),
        ("https://github.com/octocat?tab=repositories", GitHubTarget("octocat")),
        ("list repos of GitHub user octocat", GitHubTarget("octocat")),
        ("GitHub username: octo-cat", GitHubTarget("octo-cat")),
        ("how does github work", None),
        ("create a github account for my team", None),
        ("https://github.com/features", None),
    ],
)
def test_parse_github_target(text, expected):
    assert parse_github_target(text) == expected


def _source(handler) -> GitHubSource:
    return GitHubSource(transport=httpx.MockTransport(handler))


def test_profile_lists_every_repository_without_rewriting():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/users/octocat":
            return httpx.Response(200, json={"login": "octocat", "public_repos": 40})
        repos = [{"name": f"repo-{i}", "html_url": f"https://github.com/octocat/repo-{i}"} for i in range(40)]
        return httpx.Response(200, json=repos)

    source = _source(handler).fetch(GitHubTarget("octocat"))
    report = ResearchSynthesizer().synthesize_report("q", [source])
    assert report.status == "completed"
    assert "40 public repositories" in report.summary
    assert all(f"repo-{i}]" in report.summary for i in range(40))


@pytest.mark.parametrize(("code", "reason"), [(404, "no public page"), (403, "hourly limit")])
def test_github_errors_are_failures_with_a_reason(code, reason):
    source = _source(lambda request: httpx.Response(code)).fetch(GitHubTarget("octocat"))
    report = ResearchSynthesizer().synthesize_report("q", [source])
    assert report.status == "failed"
    assert reason in report.summary


def test_search_without_any_source_is_a_failure(monkeypatch):
    crawler = SafeWebCrawler()
    for name in ("_search_gemini_grounded", "_search_duckduckgo", "_search_wikipedia_api"):
        monkeypatch.setattr(crawler, name, lambda *a, **k: [])
    monkeypatch.setattr("web_research.crawler.news_feed_search.search", lambda *a, **k: [])
    report = ResearchSynthesizer().synthesize_report("anything", crawler.search_and_crawl("anything"))
    assert report.status == "failed"
    assert "No search source" in report.summary


def test_redirect_to_a_private_address_is_blocked():
    with pytest.raises(UnsafeRedirectError):
        _reject_unsafe_request(httpx.Request("GET", "http://127.0.0.1:8001/api/v1/tasks"))


@pytest.mark.parametrize(
    ("text", "owner"),
    [
        ("github repositories for octocat", "octocat"),
        ("octo-cat's public GitHub repos", "octo-cat"),
        ("best flutter state management repositories on github", None),
        ("octocat repositories", None),
        ("list my github repositories", None),
    ],
)
def test_guess_github_owner(text, owner):
    target = guess_github_owner(text)
    assert (target.owner if target else None) == owner
