"""Pictures: reading what a model draws without trusting it, and showing it from chat and voice."""

import pytest
from contracts.router.models import RouteRequest
from decision_router import sketch, visuals
from decision_router.api.routes import route
from decision_router.classifiers.llm_extractor import llm_extractor
from decision_router.svg_shapes import svg_to_shapes
from test_live_relay_session import _run, _until, registry  # noqa: F401 - registry is a fixture

CAKE = """Here it is:
```xml
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 400">
  <defs><linearGradient id="g"><stop stop-color="#111111"/><stop stop-color="#ff8800"/></linearGradient></defs>
  <g transform="translate(20,0)" fill="#FFF" opacity="0.5">
    <rect x="0" y="0" width="100" height="40"/>
    <circle cx="50" cy="50" r="10" fill="url(#g)"/>
  </g>
  <path d="M10,10 l10 0 a5 5 0 01 10 0 z" style="fill:none;stroke:red;stroke-width:4"/>
  <text x="320" y="200" font-size="40" text-anchor="middle" fill="pink">Tom &amp; Jerry & Co</text>
</svg>
```"""


def test_a_picture_becomes_plain_shapes_scaled_to_the_drawing_area():
    rect, circle, path, text = svg_to_shapes(CAKE)
    assert rect.path == "M10 0L60 0L60 20L10 20Z"
    assert (rect.fill, rect.fill_opacity) == ("#ffffff", 0.5)
    assert circle.fill == "#ff8800" and circle.path.count("C") == 4
    assert (path.fill, path.stroke, path.stroke_width) == ("", "#ff0000", 2)
    assert path.path.startswith("M5 5L10 5C") and path.path.endswith("15 5Z")
    assert (text.text, text.x, text.y, text.size, text.anchor) == ("Tom & Jerry & Co", 160, 100, 20, "middle")


def test_nothing_but_shapes_gets_through():
    shapes = svg_to_shapes(
        '<svg viewBox="0 0 320 200" onload="alert(1)"><script>alert(2)</script><image href="file:///C:/x.png"/>'
        '<foreignObject><p>hi</p></foreignObject><a href="http://evil"><rect width="5" height="5" fill="javascript:x"/></a></svg>'
    )
    assert [(s.path, s.fill) for s in shapes] == [("M0 0L5 0L5 5L0 5Z", "#808080")]


@pytest.mark.parametrize(
    "svg",
    [
        "I cannot draw",
        '<svg viewBox="0 0 10 10"></svg>',
        '<svg viewBox="0 0 10 10"><rect width="5"',
        '<!DOCTYPE x [<!ENTITY a "b">]><svg viewBox="0 0 10 10"><rect width="5"></svg>',
        '<svg viewBox="0 0 10 10"><!ENTITY a "b"><rect width="5" height="5"/></svg>',
        '<svg width="0" height="0"><rect width="5" height="5"/></svg>',
        "too long",
    ],
)
def test_unusable_pictures_are_refused(svg):
    if svg == "too long":
        svg = "<svg viewBox='0 0 10 10'>" + "<rect width='5' height='5'/>" * 4000 + "</svg>"
    with pytest.raises(ValueError):
        svg_to_shapes(svg)


def test_circles_and_ellipses_with_each_others_sizes_are_kept():
    svg = (
        '<svg viewBox="0 0 320 200"><circle cx="160" cy="75" rx="42" fill="#d97706"/><circle cx="9" cy="9" rx="4" ry="3" fill="#ffffff"/>'
        '<ellipse cx="160" cy="75" r="20" fill="#ffffff"/><circle cx="1" cy="1" fill="#ffffff"/></svg>'
    )
    assert len(svg_to_shapes(svg)) == 3


def test_a_picture_that_refers_to_itself_ends():
    shapes = svg_to_shapes('<svg viewBox="0 0 9 9"><g id="a"><rect width="5" height="5"/><use href="#a"/><use href="#a"/></g></svg>')
    assert 1 <= len(shapes) <= 300


@pytest.fixture
def model(monkeypatch):
    """A text model with prepared answers. `prompts` holds what it was asked."""
    prompts, answers = [], []

    def generate_texts(prompt, **_kwargs):
        prompts.append(prompt)
        yield from answers

    monkeypatch.setattr(llm_extractor, "generate_texts", generate_texts)
    monkeypatch.setattr(sketch, "_last_drawing", ("", ""))
    return prompts, answers


def test_the_next_model_is_asked_when_a_picture_is_unusable(model):
    prompts, answers = model
    answers += ["sorry", CAKE]
    assert len(sketch.draw_sketch("a cake")) == 4
    assert "Draw: a cake" in prompts[0]

    sketch.draw_sketch("add candles", change_last=True)
    assert "<svg" in prompts[1] and "add candles" in prompts[1] and "of: a cake" in prompts[1]

    answers[:] = ["sorry"] * 9
    with pytest.raises(ValueError, match="could not be drawn"):
        sketch.draw_sketch("a cake")


def test_typed_request_draws_a_picture_or_admits_it_failed(monkeypatch, model):
    sent = []
    monkeypatch.setattr(route, "publish_visual", lambda v: sent.append(v) or True)
    args = {"kind": "drawing", "subject": "a cake", "title": "Birthday cake", "summary": "তিন তলা কেক।"}
    assert "could not draw" in route._draw_visual(args) and sent == []
    model[1].append(CAKE)
    assert route._draw_visual(args) == "তিন তলা কেক।"
    assert (sent[0].kind.value, sent[0].title, len(sent[0].shapes)) == ("drawing", "Birthday cake", 4)


@pytest.mark.parametrize("prompt", ["visual hub e ekta cake banao", "একটা বিড়াল আঁকো", "ekta gari ako", "একটা ফুলের ছবি বানাও", "draw a cat"])
def test_requests_for_pictures_reach_the_model(prompt):
    assert visuals.is_visual_request(prompt)
    assert route.classify_prompt(RouteRequest(prompt=prompt)).structured_action == "chat_completion"


def test_voice_goes_on_while_the_picture_is_drawn(monkeypatch, registry, model):  # noqa: F811
    sent = []
    monkeypatch.setattr(visuals, "publish_visual", lambda v: sent.append(v) or True)
    model[1].append(CAKE)
    call = {"id": "1", "name": "show_visual", "args": {"kind": "drawing", "subject": "a cake", "title": "Cake", "summary": "x"}}

    def updates(upstream):
        texts = [m["clientContent"]["turns"][0]["parts"][0]["text"] for m in upstream.sent if "clientContent" in m]
        return [t for t in texts if "picture]" in t]

    async def scenario(client, upstreams, calls):
        up = upstreams[0]
        up.push({"toolCall": {"functionCalls": [call]}})
        await _until(lambda: updates(up))
        answer = next(m for m in up.sent if "toolResponse" in m)["toolResponse"]["functionResponses"][0]["response"]
        assert answer["started"] is True and answer["shown"] is False
        assert "'Cake' is now in the Visual tab" in updates(up)[0] and len(sent) == 1

        model[1].clear()
        up.push({"toolCall": {"functionCalls": [call]}})
        await _until(lambda: len(updates(up)) == 2)
        assert "NOT drawn" in updates(up)[1] and len(sent) == 1

    _run(monkeypatch, scenario)
