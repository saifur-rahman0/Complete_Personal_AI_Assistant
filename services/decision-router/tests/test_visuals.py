"""Diagrams: checking what the model sends, and drawing from typed chat and from a voice conversation."""

import httpx
import pytest
from contracts.router.models import IntentType, RouteRequest
from decision_router import visuals
from decision_router.api.routes import route
from decision_router.voice import live_relay
from test_live_relay_session import _run, _until, registry  # noqa: F401 - registry is a fixture

FLOW = {
    "kind": "flow",
    "title": "Making tea",
    "summary": "পানি গরম করে চা বানানো।",
    "items": [{"label": "Boil water"}, {"label": "Hot enough?"}, {"label": "Add tea"}],
    "links": [
        {"from": "boil water", "to": "Hot enough?"},
        {"from": "Hot enough?", "to": "Add tea", "label": "Yes"},
        {"from": "Hot enough?", "to": "Boil water", "label": "No"},
        {"from": "Hot enough?", "to": "Nowhere"},
        {"from": "Add tea", "to": "Add tea"},
    ],
}


def test_links_are_matched_by_label_and_bad_ones_are_dropped():
    visual = visuals.build_visual(FLOW)
    assert [(link.source, link.target, link.label) for link in visual.links] == [(0, 1, ""), (1, 2, "Yes"), (1, 0, "No")]


def test_long_text_is_shortened_and_extra_items_are_left_out():
    visual = visuals.build_visual({
        "kind": "MindMap",
        "title": "t" * 200,
        "items": [{"label": f"{n} " + "word " * 40, "detail": "d" * 500} for n in range(30)],
    })
    assert len(visual.title) == 80 and visual.title.endswith("…")
    assert len(visual.items) == 12
    assert all(len(i.label) <= 60 and len(i.detail) <= 140 for i in visual.items)


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        ({"kind": "poster", "title": "x", "items": [{"label": "a"}, {"label": "b"}]}, "kind must be one of"),
        ({"kind": "flow", "title": "x", "items": [{"label": "only one"}, {"label": " "}]}, "at least 2"),
        ({"kind": "flow", "title": "x", "items": "not a list"}, "at least 2"),
        ({"kind": "bars", "title": "x", "items": [{"label": "a", "value": 1}, {"label": "b"}]}, "needs a value"),
        ({"kind": "bars", "title": "x", "items": [{"label": "a", "value": "lots"}, {"label": "b", "value": 1}]}, "not a number"),
        ({"kind": "bars", "title": "x", "items": [{"label": "a", "value": "nan"}, {"label": "b", "value": 1}]}, "not a number"),
    ],
)
def test_unusable_drawings_say_why(args, reason):
    with pytest.raises(ValueError, match=reason):
        visuals.build_visual(args)


@pytest.mark.parametrize(
    "prompt",
    [
        "Draw how the water cycle works",
        "make a flowchart of making tea",
        "show me a timeline of Bangladesh history",
        "amar project er ekta diagram banao",
        "water cycle ta eke dekhao",
        "পানি চক্র এঁকে দেখাও",
        "আমার পড়ার রুটিনের একটা চার্ট বানাও",
        "Create a mind map of my folders",
    ],
)
def test_drawing_requests_go_to_the_model(prompt):
    decision = route.classify_prompt(RouteRequest(prompt=prompt))
    assert (decision.intent, decision.structured_action) == (IntentType.GENERAL_QUERY, "chat_completion")


@pytest.mark.parametrize(
    "prompt",
    ["open the flowchart.png file", "find my diagram pdf", "Find all PDF files in Downloads", "remind me to call", "ডায়াগ্রাম ফাইলটা খুঁজে দাও"],
)
def test_other_requests_are_not_taken_for_drawings(prompt):
    assert not visuals.is_visual_request(prompt)


def _dispatch_drawing(monkeypatch, args, delivered=True):
    sent = []
    monkeypatch.setattr(route.settings, "GEMINI_API_KEY", "test")
    monkeypatch.setattr(route.memory_coordinator, "recall_for_prompt", lambda *a, **k: "")
    monkeypatch.setattr(
        route.llm_extractor,
        "chat_with_tools",
        lambda *a, **k: {"text": None, "tool_calls": [{"name": "show_visual", "args": args}]},
    )
    monkeypatch.setattr(route, "publish_visual", lambda v: sent.append(v) or delivered)
    return route._dispatch_prompt_inner(RouteRequest(prompt="Draw how tea is made")), sent


def test_typed_request_draws_and_replies_with_the_summary(monkeypatch):
    result, sent = _dispatch_drawing(monkeypatch, FLOW)
    assert [v.title for v in sent] == ["Making tea"]
    assert result.message == FLOW["summary"]


def test_typed_request_admits_when_nothing_was_shown(monkeypatch):
    result, _ = _dispatch_drawing(monkeypatch, FLOW, delivered=False)
    assert "could not send it" in result.message
    result, sent = _dispatch_drawing(monkeypatch, {"kind": "flow", "items": []})
    assert sent == [] and "incomplete" in result.message


def test_publish_reports_whether_the_gateway_took_it(monkeypatch):
    visual = visuals.build_visual(FLOW)
    assert visuals.publish_visual(visual) is False  # tests point at an address nobody listens on

    posted = []

    def post(self, url, json):
        posted.append((url, json))
        return httpx.Response(200, request=httpx.Request("POST", "http://gateway" + url))

    monkeypatch.setattr(httpx.Client, "post", post)
    assert visuals.publish_visual(visual) is True
    url, body = posted[0]
    assert url == "/api/v1/internal/events"
    assert body["event_type"] == "visual.created" and body["payload"]["visual"]["id"] == visual.id


def _answers(upstream):
    return [r["response"] for m in upstream.sent if "toolResponse" in m for r in m["toolResponse"]["functionResponses"]]


def test_voice_draws_and_can_correct_a_bad_drawing(monkeypatch, registry):  # noqa: F811
    sent = []
    monkeypatch.setattr(live_relay, "publish_visual", lambda v: sent.append(v) or True)

    async def scenario(client, upstreams, calls):
        up = upstreams[0]
        up.push({"toolCall": {"functionCalls": [{"id": "1", "name": "show_visual", "args": {"kind": "flow", "items": []}}]}})
        await _until(lambda: len(_answers(up)) == 1)
        assert _answers(up)[0]["shown"] is False and "at least 2" in _answers(up)[0]["error"]

        up.push({"toolCall": {"functionCalls": [{"id": "2", "name": "show_visual", "args": FLOW}]}})
        await _until(lambda: len(_answers(up)) == 2)
        assert _answers(up)[1] == {"shown": True, "title": "Making tea"}
        assert [v.title for v in sent] == ["Making tea"]

    _run(monkeypatch, scenario)
