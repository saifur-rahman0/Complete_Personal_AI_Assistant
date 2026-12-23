"""Reads public GitHub profiles and repositories through GitHub's REST API, without an LLM or an API key."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import re
from typing import Any, Dict, List, Optional

from contracts.research.models import WebSourceResult
from core_security.http_tls import shared_ssl_context
import httpx

logger = logging.getLogger("web_research.github")

_API_URL = "https://api.github.com"
_MAX_REPOS = 100
_README_CHARS = 1500
_OWNER = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})"
# Also accepts API-style addresses such as api.github.com/users/<name>/repos, which models like to write.
_URL_RE = re.compile(
    rf"(?:https?://)?(?:www\.|api\.)?github\.com/(?:(users|orgs|repos)/)?({_OWNER})(?:/([A-Za-z0-9._-]+))?", re.IGNORECASE
)
_USERNAME_RE = re.compile(
    rf"\bgithub\b[^.\n]{{0,40}}?\b(?:username|user|account|profile)\b\s*(?:is|of|for|named|:|=)?\s*[\"'`@]*({_OWNER})\b",
    re.IGNORECASE,
)
_NOT_OWNERS = {
    # GitHub's own pages
    "about", "apps", "collections", "explore", "features", "issues", "login", "marketplace", "orgs", "pricing", "pulls",
    "search", "settings", "sponsors", "topics", "trending",
    # Ordinary words that can follow "GitHub user" or "GitHub profile"
    "a", "account", "an", "and", "by", "for", "from", "her", "his", "in", "is", "link", "list", "my", "of", "on", "or",
    "our", "page", "profile", "repositories", "repos", "that", "the", "their", "this", "to", "url", "user", "username",
    "with", "your",
}

_REQUEST_WORDS = {
    "all", "available", "browse", "check", "com", "detail", "details", "fetch", "find", "get", "github", "give", "info",
    "information", "latest", "look", "me", "name", "names", "open", "please", "project", "projects", "public", "repo",
    "repository", "show", "tell", "up", "view", "visit", "web", "what", "which",
}


@dataclass(frozen=True)
class GitHubTarget:
    owner: str
    repo: Optional[str] = None


def parse_github_target(text: str) -> Optional[GitHubTarget]:
    """Finds a GitHub profile or repository named by URL, or a username introduced as a GitHub username."""
    match = _URL_RE.search(text or "")
    if match and match.group(2).lower() not in _NOT_OWNERS:
        is_account = (match.group(1) or "").lower() in ("users", "orgs")
        repo = None if is_account else (match.group(3) or "").rstrip(".").removesuffix(".git") or None
        return GitHubTarget(owner=match.group(2), repo=repo)
    match = _USERNAME_RE.search(text or "")
    if match and match.group(1).lower() not in _NOT_OWNERS:
        return GitHubTarget(owner=match.group(1))
    return None


def guess_github_owner(text: str) -> Optional[GitHubTarget]:
    """
    Reads a username out of short wording such as "github repositories for octocat". This is a guess, so callers
    must fall back to a normal search when GitHub has no such user.
    """
    low = (text or "").lower()
    if "github" not in low or not re.search(r"\b(?:repos?|repositor(?:y|ies)|profile|username|user|projects?)\b", low):
        return None
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9-]*", re.sub(r"['’]s\b", "", text))
    names = {w.lower(): w for w in words if w.lower() not in _NOT_OWNERS and w.lower() not in _REQUEST_WORDS}
    if len(names) != 1:
        return None
    name = next(iter(names.values()))
    return GitHubTarget(owner=name) if re.fullmatch(_OWNER, name) else None


class GitHubSource:
    def __init__(self, timeout: float = 8.0, transport: Optional[httpx.BaseTransport] = None) -> None:
        self._timeout = timeout
        self._transport = transport

    def fetch(self, target: GitHubTarget) -> WebSourceResult:
        page_url = f"https://github.com/{target.owner}" + (f"/{target.repo}" if target.repo else "")
        try:
            with httpx.Client(
                verify=shared_ssl_context(),
                base_url=_API_URL,
                timeout=self._timeout,
                transport=self._transport,
                headers={"Accept": "application/vnd.github+json", "User-Agent": "AI-Workforce-Assistant"},
            ) as client:
                if target.repo:
                    return self._fetch_repo(client, target, page_url)
                return self._fetch_profile(client, target, page_url)
        except httpx.HTTPStatusError as e:
            return self._failure(page_url, self._explain(e.response, target))
        except httpx.HTTPError as e:
            logger.warning("GitHub request failed: %s", e)
            return self._failure(page_url, "GitHub could not be reached.")

    def _fetch_profile(self, client: httpx.Client, target: GitHubTarget, page_url: str) -> WebSourceResult:
        profile = client.get(f"/users/{target.owner}")
        profile.raise_for_status()
        user: Dict[str, Any] = profile.json()
        listing = client.get(f"/users/{target.owner}/repos", params={"per_page": _MAX_REPOS, "sort": "updated"})
        listing.raise_for_status()
        repos: List[Dict[str, Any]] = listing.json()
        total = int(user.get("public_repos") or len(repos))

        lines = [f"GitHub user {user.get('login') or target.owner} has {total} public repositories."]
        if user.get("bio"):
            lines.append(f"Bio: {_one_line(user['bio'])}")
        if len(repos) < total:
            lines.append(f"The {len(repos)} most recently updated are listed.")
        lines.extend(_repo_line(repo) for repo in repos)
        return self._success(page_url, f"GitHub: {target.owner}", "\n".join(lines))

    def _fetch_repo(self, client: httpx.Client, target: GitHubTarget, page_url: str) -> WebSourceResult:
        response = client.get(f"/repos/{target.owner}/{target.repo}")
        response.raise_for_status()
        repo: Dict[str, Any] = response.json()
        lines = [_repo_line(repo)]
        readme = client.get(
            f"/repos/{target.owner}/{target.repo}/readme", headers={"Accept": "application/vnd.github.raw+json"}
        )
        if readme.status_code == 200 and readme.text.strip():
            lines.append(f"README:\n{readme.text.strip()[:_README_CHARS]}")
        return self._success(page_url, f"GitHub: {target.owner}/{target.repo}", "\n\n".join(lines))

    @staticmethod
    def _explain(response: httpx.Response, target: GitHubTarget) -> str:
        name = f"{target.owner}/{target.repo}" if target.repo else target.owner
        if response.status_code == 404:
            return f"GitHub has no public page for '{name}'."
        if response.status_code in (403, 429):
            return "GitHub's hourly limit for anonymous requests is used up. Try again later."
        return f"GitHub answered with an error ({response.status_code})."

    @staticmethod
    def _success(url: str, title: str, content: str) -> WebSourceResult:
        return WebSourceResult(
            url=url, title=title, content_markdown=content, snippet=content[:280], status="success", is_complete_answer=True
        )

    @staticmethod
    def _failure(url: str, message: str) -> WebSourceResult:
        return WebSourceResult(url=url, status="error", error_message=message)


def _one_line(text: Any) -> str:
    return " ".join(str(text).split())[:200]


def _repo_line(repo: Dict[str, Any]) -> str:
    details = [str(repo["language"])] if repo.get("language") else []
    if repo.get("stargazers_count"):
        details.append(f"{repo['stargazers_count']} stars")
    if repo.get("fork"):
        details.append("fork")
    suffix = f" ({', '.join(details)})" if details else ""
    description = f": {_one_line(repo['description'])}" if repo.get("description") else ""
    return f"- [{repo.get('name')}]({repo.get('html_url')}){suffix}{description}"


github_source = GitHubSource()
