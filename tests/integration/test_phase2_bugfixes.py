"""Gate 2 unit tests covering all 5 Phase 2 runtime bug fixes."""

import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
import httpx

from contracts.research.models import WebSourceResult
from contracts.router.models import IntentType, RouteDecision, RouteRequest
from contracts.tasks.models import TaskPriority, TaskResponse, TaskStatus, TaskTargetDevice
from decision_router.agents.file_agent import AutonomousFileAgent
from decision_router.api.routes.route import _execute_single_decision
from decision_router.classifiers.system_one import system_one_classifier
from gateway.proxy import proxy_request
from web_research.api.routes.research import perform_research
from web_research.crawler import SafeWebCrawler
from windows_agent.tools.app_tools import APPROVED_APPLICATIONS, AppTools


def test_desktop_chrome_allowlisted_and_quick_classifier():
    assert "chrome" in APPROVED_APPLICATIONS
    tools = AppTools()
    resolved = tools.resolve_application_binary("chrome")
    assert "chrome" in resolved.lower()

    dec = system_one_classifier.classify(RouteRequest(prompt="Open Chrome"))
    assert dec.intent == IntentType.DESKTOP_AUTOMATION
    assert dec.structured_action == "app_launch"
    assert dec.structured_payload["app_name"] == "chrome"


def test_route_blocks_chat_completion_as_desktop_action():
    bad_dec = RouteDecision(
        intent=IntentType.DESKTOP_AUTOMATION,
        confidence=0.9,
        target_service="windows-agent",
        structured_action="chat_completion",
        structured_payload={"prompt": "how are you"},
    )
    with (
        patch("decision_router.api.routes.route.memory_coordinator.recall_for_prompt", return_value=""),
        patch("decision_router.api.routes.route.llm_extractor.chat_with_tools", return_value={"text": "I am great!", "tool_calls": []}),
        patch("decision_router.api.routes.route.llm_extractor.generate_chat_response", return_value="I am great!"),
        patch("decision_router.api.routes.route.httpx.Client") as mock_client,
    ):
        res = _execute_single_decision(RouteRequest(prompt="how are you"), bad_dec)
    # Never enqueued to task-service!
    assert res.task is None
    assert res.decision.intent == IntentType.GENERAL_QUERY
    mock_client.assert_not_called()


def test_file_agent_live_fallback_with_recency_sort():
    agent = AutonomousFileAgent()
    now = datetime.now(timezone.utc)
    older = {"name": "old.mp4", "path": "C:\\Users\\Test\\Downloads\\old.mp4", "modified_at": "2026-12-01T10:00:00Z", "is_dir": False}
    newer = {"name": "new.mp4", "path": "C:\\Users\\Test\\Downloads\\new.mp4", "modified_at": "2026-12-20T18:00:00Z", "is_dir": False}
    fake_task = TaskResponse(
        id="t-live-1",
        title="File Action: Search Files",
        description="Search",
        target_device=TaskTargetDevice.WINDOWS,
        priority=TaskPriority.NORMAL,
        status=TaskStatus.COMPLETED,
        payload={"action": "search_files"},
        result_data={"files": [older, newer], "folder": "C:\\Users\\Test\\Downloads"},
        created_at=now,
        updated_at=now,
    )
    with (
        patch.object(agent, "embed_query_768d", return_value=None),
        patch.object(agent, "search_indexed_files", return_value=MagicMock(results=[], total_indexed_files=100)),
        patch.object(agent, "_run_windows_file_task", return_value=fake_task),
    ):
        res = agent._deterministic_resolve_file_query(prompt="Find yesterday's video file", query="video", media_kind="video")
    assert res["source"] == "live_disk_fallback"
    assert res["message"].index("new.mp4") < res["message"].index("old.mp4")


def test_web_research_clean_summary_and_crawler_headers():
    from contracts.research.models import ResearchRequest

    fake_src = WebSourceResult(
        url="https://example.com",
        title="Example",
        content_markdown="Python FastAPI overview.",
        snippet="Python FastAPI overview.",
        status="success",
    )
    with patch("web_research.api.routes.research.safe_crawler.search_and_crawl", return_value=[fake_src]):
        report = perform_research(ResearchRequest(query="FastAPI overview"))
    assert "<untrusted_content" not in report.summary
    assert "<untrusted_content" in report.prompt_safe_summary

    captured_headers = {}

    class _FakeResp:
        url = "https://example.com"
        content = b"<html><title>Hi</title><body><p>Hello</p></body></html>"
        text = "<html><title>Hi</title><body><p>Hello</p></body></html>"

        def raise_for_status(self):
            return None

    class _FakeClient:
        def __init__(self, headers=None, **kw):
            captured_headers.update(headers or {})

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return None

        def get(self, url):
            return _FakeResp()

    with (
        patch("web_research.crawler.is_safe_url", return_value=(True, "ok")),
        patch("web_research.crawler.httpx.Client", _FakeClient),
    ):
        crawler = SafeWebCrawler()
        crawler.fetch_page("https://example.com")
    assert "Mozilla" in captured_headers.get("User-Agent", "")
    assert "Accept-Language" in captured_headers
    assert "Accept" in captured_headers


def test_gateway_proxy_retries_transient_connect_error():
    calls = 0
    ok_resp = httpx.Response(200, json={"ok": True})

    class _FlakyAsyncClient:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return None

        async def request(self, method, path, **kw):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise httpx.ConnectError("transient blip")
            return ok_resp

    with patch("gateway.proxy.httpx.AsyncClient", _FlakyAsyncClient):
        resp = asyncio.run(proxy_request("http://127.0.0.1:8001", "GET", "/api/v1/tasks", retries=2, backoff_s=0.01))
    assert resp.status_code == 200
    assert calls == 2
