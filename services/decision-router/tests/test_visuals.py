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


def _sample_visual(title: str = "Tea Flow", visual_id: str = "vis_111111111111"):
    from contracts.visuals import Visual, VisualItem, VisualKind

    return Visual(
        id=visual_id,
        kind=VisualKind.FLOW,
        title=title,
        summary="Step by step",
        items=[VisualItem(label="Boil"), VisualItem(label="Pour")],
    )


def test_delete_visual_by_id_title_and_latest(monkeypatch):
    v1 = _sample_visual("Tea Flow", "vis_111111111111")
    v2 = _sample_visual("Coffee Flow", "vis_222222222222")
    deleted = []
    monkeypatch.setattr(visuals, "list_visuals", lambda limit=50: [v2, v1])
    monkeypatch.setattr(visuals, "_delete_visual_by_id", lambda vid: deleted.append(vid) or True)

    res_id = visuals.delete_visual({"visual_id": "vis_111111111111"})
    assert res_id["ok"] is True and res_id["deleted_id"] == "vis_111111111111"

    res_title = visuals.delete_visual({"title": "coffee"})
    assert res_title["ok"] is True and res_title["deleted_id"] == "vis_222222222222"

    res_latest = visuals.delete_visual({})
    assert res_latest["ok"] is True and res_latest["deleted_id"] == "vis_222222222222"
    assert deleted == ["vis_111111111111", "vis_222222222222", "vis_222222222222"]


def test_delete_visual_rejects_traversal_id(monkeypatch):
    monkeypatch.setattr(visuals.settings, "GATEWAY_URL", "http://gateway")
    res = visuals.delete_visual({"visual_id": "../../etc/passwd"})
    assert res["ok"] is False and "Invalid visual ID" in res["error"]


def test_clear_visuals_confirmation_gate(monkeypatch):
    v1 = _sample_visual("One", "vis_1")
    v2 = _sample_visual("Two", "vis_2")
    deleted = []
    monkeypatch.setattr(visuals, "list_visuals", lambda limit=50: [v2, v1])
    monkeypatch.setattr(visuals, "_delete_visual_by_id", lambda vid: deleted.append(vid) or True)

    # Without confirmed=true, nothing is deleted and confirmation is requested.
    gate = visuals.clear_visuals({})
    assert gate["ok"] is False
    assert gate["status"] == "confirmation_required"
    assert gate["requires_confirmation"] is True
    assert gate["count"] == 2
    assert deleted == []

    # With confirmed=true, all visuals are cleared.
    done = visuals.clear_visuals({"confirmed": True})
    assert done["ok"] is True and done["cleared"] == 2
    assert deleted == ["vis_2", "vis_1"]

    # Empty store returns ok without asking confirmation.
    monkeypatch.setattr(visuals, "list_visuals", lambda limit=50: [])
    empty = visuals.clear_visuals({})
    assert empty["ok"] is True and empty["cleared"] == 0


def test_save_visual_writes_escaped_svg_and_json_and_default_dir(monkeypatch, tmp_path):
    from pathlib import Path
    from contracts.visuals import Visual, VisualKind, VisualShape

    v = _sample_visual("A <script> & \"Tea\" Flow", "vis_save1")
    default_dir = tmp_path / "Pictures" / "JarvisVisuals"
    monkeypatch.setattr(visuals, "list_visuals", lambda limit=50: [v])
    monkeypatch.setattr(visuals, "default_visuals_dir", lambda: default_dir)

    # Default location + SVG escaping
    saved_default = visuals.save_visual({}, allowed_roots=[tmp_path])
    assert saved_default["ok"] is True
    p = Path(saved_default["saved_path"])
    assert p.exists() and p.parent == default_dir.resolve() and p.suffix == ".svg"
    svg_text = p.read_text(encoding="utf-8")
    assert "<svg " in svg_text and "<script>" not in svg_text and "&lt;script&gt;" in svg_text

    # Explicit destination directory + format=both
    out_dir = tmp_path / "exports"
    saved_both = visuals.save_visual(
        {"visual_id": "vis_save1", "destination_path": str(out_dir), "filename": "my chart", "format": "both"},
        allowed_roots=[tmp_path],
    )
    assert saved_both["ok"] is True
    svg_path = Path(saved_both["saved_path"])
    json_path = Path(saved_both["metadata_path"])
    assert svg_path.exists() and json_path.exists()
    assert svg_path.name == "my-chart.svg" and json_path.name == "my-chart.json"
    assert '"vis_save1"' in json_path.read_text(encoding="utf-8")

    # Drawing visual renders shapes cleanly
    drawing = Visual(
        id="vis_draw1",
        kind=VisualKind.DRAWING,
        title="Circle",
        shapes=[VisualShape(path="M 10 10 L 50 50", stroke="#14b8a6", stroke_width=2)],
    )
    monkeypatch.setattr(visuals, "list_visuals", lambda limit=50: [drawing])
    saved_draw = visuals.save_visual(
        {"destination_path": str(tmp_path / "circle.svg")},
        allowed_roots=[tmp_path],
    )
    assert saved_draw["ok"] is True
    assert 'viewBox="0 0 320 200"' in Path(saved_draw["saved_path"]).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "bad_dest",
    [
        r"C:\Windows\System32\evil.svg",
        r"C:\Program Files\evil.svg",
        r"C:\evil.svg",
        r"..\..\Windows\System32\evil.svg",
        r"file:///C:/Users/test/a.svg",
        r"\\server\share\a.svg",
        r"relative\folder",
    ],
)
def test_save_visual_rejects_unsafe_paths(bad_dest):
    with pytest.raises(ValueError):
        visuals.validate_visual_save_path(bad_dest)


def test_save_visual_sanitizes_filenames_and_rejects_bad_extensions(tmp_path):
    assert visuals.sanitize_visual_filename("CON") == "CON_visual.svg"
    assert visuals.sanitize_visual_filename("My:Bad*File?.svg") == "My_Bad_File.svg"
    with pytest.raises(ValueError):
        visuals.sanitize_visual_filename("../escape.svg")
    with pytest.raises(ValueError):
        visuals.sanitize_visual_filename("evil.exe")
    with pytest.raises(ValueError):
        visuals.validate_visual_save_path(str(tmp_path / "evil.ps1"), allowed_roots=[tmp_path])
    # Outside allowed_roots rejected
    with pytest.raises(ValueError):
        visuals.validate_visual_save_path(str(tmp_path.parent / "outside.svg"), allowed_roots=[tmp_path])


def test_voice_relay_handles_delete_clear_and_save_visual(monkeypatch, registry, tmp_path):  # noqa: F811
    monkeypatch.setattr(live_relay, "delete_visual", lambda args: {"ok": True, "deleted_id": "vis_1", "message": "Deleted."})
    monkeypatch.setattr(
        live_relay,
        "clear_visuals",
        lambda args: (
            {"ok": True, "cleared": 2, "message": "Cleared."}
            if args.get("confirmed") is True
            else {"ok": False, "status": "confirmation_required", "requires_confirmation": True, "count": 2}
        ),
    )
    saved_file = str(tmp_path / "out.svg")
    monkeypatch.setattr(
        live_relay,
        "save_visual",
        lambda args: {"ok": True, "saved_path": saved_file, "message": f"Saved to {saved_file}"},
    )

    async def scenario(client, upstreams, calls):
        up = upstreams[0]
        up.push({"toolCall": {"functionCalls": [{"id": "d1", "name": "delete_visual", "args": {"visual_id": "vis_1"}}]}})
        await _until(lambda: len(_answers(up)) == 1)
        assert _answers(up)[0]["ok"] is True

        up.push({"toolCall": {"functionCalls": [{"id": "c1", "name": "clear_visuals", "args": {}}]}})
        await _until(lambda: len(_answers(up)) == 2)
        assert _answers(up)[1]["status"] == "confirmation_required"

        up.push({"toolCall": {"functionCalls": [{"id": "c2", "name": "clear_visuals", "args": {"confirmed": True}}]}})
        await _until(lambda: len(_answers(up)) == 3)
        assert _answers(up)[2]["cleared"] == 2

        up.push({"toolCall": {"functionCalls": [{"id": "s1", "name": "save_visual", "args": {"destination_path": saved_file}}]}})
        await _until(lambda: len(_answers(up)) == 4)
        assert _answers(up)[3]["saved_path"] == saved_file
        assert any(e.get("type") == "action_result" and e.get("command") == "save_visual" for e in client.events)

    _run(monkeypatch, scenario)
