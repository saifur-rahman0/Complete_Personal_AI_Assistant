"""Diagrams and pictures the assistant draws: the tool the model calls, the check of what it sent, and delivery to the app."""

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from contracts.gateway.models import GatewayEventType
from contracts.visuals import Visual, VisualItem, VisualKind, VisualLink
from core_security.http_tls import shared_ssl_context
import httpx
from pydantic import ValidationError

from decision_router.config import settings
from decision_router.sketch import draw_sketch

logger = logging.getLogger("decision_router.visuals")

SHOW_VISUAL = "show_visual"
_MAX_ITEMS = 12
_MAX_LINKS = 20
_PICTURE_WORDS = {"picture", "illustration", "sketch", "image", "scene", "art"}

SHOW_VISUAL_TOOL: Dict[str, Any] = {
    "name": SHOW_VISUAL,
    "description": (
        "Draw a picture or a diagram on the user's screen, in the app's Visual tab. Use it when the user asks to see, draw, "
        "visualise, map, chart or compare something (Bangla: 'এঁকে দেখাও', 'ডায়াগ্রাম', 'চার্ট'; Banglish: 'eke dekhao'). "
        "A thing, animal, person, place or scene ('draw a birthday cake', 'একটা বিড়াল আঁকো', 'ekta cake banao') is always "
        "kind 'drawing' with `subject`; never turn it into bars or boxes. "
        "Write title, summary, labels and details in the language of the request; for Bangla or Banglish requests use Bangla "
        "script, though technical words may stay in English. Never invent numbers or dates: use ones the user gave, that a tool returned, "
        "or that are well established."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "kind": {
                "type": "STRING",
                "enum": [k.value for k in VisualKind],
                "description": (
                    "flow = steps or decisions joined by arrows; cycle = steps that repeat; mindmap = ideas around one topic; "
                    "timeline = events in order; comparison = options side by side; bars = amounts of the same unit; "
                    "drawing = a real picture of something."
                ),
            },
            "subject": {
                "type": "STRING",
                "description": (
                    "drawing only: in English, what to draw, with every detail the user gave (parts, number, colours, words). "
                    "Example: 'a three-layer chocolate birthday cake with five lit candles and the words Happy Birthday'."
                ),
            },
            "change_last": {
                "type": "BOOLEAN",
                "description": "drawing only: true to correct the last drawing; `subject` then says what must change.",
            },
            "title": {"type": "STRING", "description": "Short title, at most 8 words."},
            "summary": {"type": "STRING", "description": "One or two sentences that explain the drawing, shown under it."},
            "items": {
                "type": "ARRAY",
                "description": f"Every kind except drawing: 2 to {_MAX_ITEMS} boxes, in reading order.",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "label": {"type": "STRING", "description": "1 to 5 words."},
                        "detail": {"type": "STRING", "description": "Optional short explanation, at most 12 words."},
                        "group": {
                            "type": "STRING",
                            "description": "mindmap: the branch it belongs to. comparison: the option (column) it describes. timeline: the date.",
                        },
                        "value": {"type": "NUMBER", "description": "bars only: the amount."},
                    },
                    "required": ["label"],
                },
            },
            "links": {
                "type": "ARRAY",
                "description": "flow only, and only if it branches or merges. Leave out for plain step-by-step order.",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "from": {"type": "STRING", "description": "Exact label of the item where the arrow starts."},
                        "to": {"type": "STRING", "description": "Exact label of the item where the arrow ends."},
                        "label": {"type": "STRING", "description": "Optional, such as Yes or No."},
                    },
                    "required": ["from", "to"],
                },
            },
            "unit": {"type": "STRING", "description": "bars only: unit of the values, such as GB or %."},
        },
        "required": ["kind", "title", "summary"],
    },
}

_DRAWING = (
    r"(?:diagram|flow\s*-?chart|mind\s*-?map|time\s*-?line|bar\s+chart|chart|graph|infographic"
    r"|ডায়াগ্রাম|ডায়াগ্রাম|ফ্লো\s*চার্ট|মাইন্ড\s*ম্যাপ|টাইমলাইন|চার্ট|গ্রাফ)"
)
_VISUAL_REQUEST_RE = re.compile(
    rf"\b(?:draw|sketch|visuali[sz]e)\b|\b(?:make|create|show|give|build|generate|banao|baniye|dekhao|dao)\b.*{_DRAWING}"
    rf"|{_DRAWING}.*(?:\b(?:banao|baniye|dekhao|dekhaw|dao|koro|eke|ako)\b|বানা|দেখা|দাও|আঁক|এঁকে)"
    r"|\b(?:eke|ake|enke)\s+(?:dekhao|dekhaw|dao)\b|\b(?:ako|anko|akao)\b|এঁকে\s*(?:দেখাও|দাও)|(?:আঁক|আক)(?:ো|াও)"
    r"|\b(?:chobi|picture\s+of)\b.*\b(?:banao|baniye|dao)\b|ছবি\s+(?:বানা|বানি|তৈরি)"
    # "Visual hub e ekta cake banao": the place says that it has to be drawn.
    r"|\bvisual\b.*\b(?:banao|baniye|dekhao|dao|make|create|show)\b|ভিজুয়াল.*(?:বানা|দেখা)",
    re.IGNORECASE,
)
# "Open the flowchart.png file" is about an existing file, not a new drawing.
_FILE_REQUEST_RE = re.compile(
    r"\.(?:pdf|png|jpe?g|svg|docx?|xlsx?|pptx?|drawio)\b|\b(?:open|find|search|delete|move|copy|rename)\b|(?:খোলো|খুঁজে|ডিলিট|কপি)",
    re.IGNORECASE,
)


def is_visual_request(prompt: str) -> bool:
    """True when the user clearly asks for a new drawing."""
    return bool(_VISUAL_REQUEST_RE.search(prompt)) and not _FILE_REQUEST_RE.search(prompt)


def is_drawing(args: Dict[str, Any]) -> bool:
    """True for a picture, which takes some seconds to make. Diagrams are ready at once."""
    kind = str(args.get("kind") or "").strip().lower()
    return kind == VisualKind.DRAWING.value or kind in _PICTURE_WORDS


def make_visual(args: Dict[str, Any]) -> Visual:
    """Makes the picture or diagram the model asked for. Raises ValueError with the reason when it cannot."""
    if not is_drawing(args):
        return build_visual(args)
    title = _text(args.get("title"), 80)
    subject = str(args.get("subject") or "").strip() or " ".join(
        part for part in (title, str(args.get("summary") or "").strip()) if part
    )
    return Visual(
        kind=VisualKind.DRAWING,
        title=title or _text(subject, 80) or "Drawing",
        summary=_text(args.get("summary"), 400),
        shapes=draw_sketch(subject, change_last=args.get("change_last") is True),
    )


def _text(raw: Any, limit: int) -> str:
    text = " ".join(str(raw if raw is not None else "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def build_visual(args: Dict[str, Any]) -> Visual:
    """
    Turns the model's tool arguments into a checked Visual. Long text is shortened and arrows to unknown boxes are
    dropped, because the drawing is still useful; anything else that is wrong raises ValueError with the reason.
    """
    try:
        kind = VisualKind(str(args.get("kind") or "").strip().lower())
    except ValueError:
        raise ValueError(f"kind must be one of: {', '.join(k.value for k in VisualKind)}.") from None

    raw_items = args.get("items")
    items: List[VisualItem] = []
    index_by_label: Dict[str, int] = {}
    for raw in (raw_items if isinstance(raw_items, list) else [])[:_MAX_ITEMS]:
        raw = raw if isinstance(raw, dict) else {"label": raw}
        full_label = _text(raw.get("label"), 10_000)
        if not full_label:
            continue
        value = raw.get("value")
        try:
            item = VisualItem(
                label=_text(full_label, 60),
                detail=_text(raw.get("detail"), 140),
                group=_text(raw.get("group"), 40),
                value=float(value) if value is not None and kind == VisualKind.BARS else None,
            )
        except (TypeError, ValueError):
            raise ValueError(f"The value of '{_text(full_label, 60)}' is not a number.") from None
        index_by_label.setdefault(full_label.casefold(), len(items))
        items.append(item)
    if len(items) < 2:
        raise ValueError("items needs at least 2 entries, each with a label.")

    links: List[VisualLink] = []
    raw_links = args.get("links") if kind == VisualKind.FLOW else None
    for raw in raw_links if isinstance(raw_links, list) else []:
        if not isinstance(raw, dict):
            continue
        source = index_by_label.get(_text(raw.get("from"), 10_000).casefold())
        target = index_by_label.get(_text(raw.get("to"), 10_000).casefold())
        if source is None or target is None or source == target:
            continue
        if any(link.source == source and link.target == target for link in links):
            continue
        links.append(VisualLink(source=source, target=target, label=_text(raw.get("label"), 30)))

    try:
        return Visual(
            kind=kind,
            title=_text(args.get("title"), 80) or items[0].label,
            summary=_text(args.get("summary"), 400),
            unit=_text(args.get("unit"), 16),
            items=items,
            links=links[:_MAX_LINKS],
        )
    except ValidationError as e:
        raise ValueError(str(e.errors()[0]["msg"]).removeprefix("Value error, ")) from None


def make_and_publish(args: Dict[str, Any]) -> Tuple[Optional[Visual], str]:
    """Makes a visual and shows it. Returns it with an empty text, or None with the reason why nothing is on screen."""
    try:
        visual = make_visual(args)
    except ValueError as e:
        return None, str(e)
    if not publish_visual(visual):
        return None, "The app could not be reached, so nothing is on screen."
    return visual, ""


def publish_visual(visual: Visual) -> bool:
    """Sends the drawing to the gateway, which stores it and shows it in the app. Returns whether that worked."""
    gateway_url = (settings.GATEWAY_URL or "").strip().rstrip("/")
    if not gateway_url:
        return False
    try:
        with httpx.Client(verify=shared_ssl_context(), base_url=gateway_url, timeout=4.0) as client:
            client.post(
                "/api/v1/internal/events",
                json={
                    "event_type": GatewayEventType.VISUAL_CREATED.value,
                    "payload": {"visual": visual.model_dump(mode="json")},
                },
            ).raise_for_status()
        return True
    except httpx.HTTPError as e:
        logger.warning("Could not send the diagram to the gateway: %s", e)
        return False
