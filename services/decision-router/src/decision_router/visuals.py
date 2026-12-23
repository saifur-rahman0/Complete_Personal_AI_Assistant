"""Diagrams the assistant draws: the tool the model calls, the check of what it sent, and delivery to the app."""

import logging
import re
from typing import Any, Dict, List

from contracts.gateway.models import GatewayEventType
from contracts.visuals import Visual, VisualItem, VisualKind, VisualLink
from core_security.http_tls import shared_ssl_context
import httpx
from pydantic import ValidationError

from decision_router.config import settings

logger = logging.getLogger("decision_router.visuals")

SHOW_VISUAL = "show_visual"
_MAX_ITEMS = 12
_MAX_LINKS = 20

SHOW_VISUAL_TOOL: Dict[str, Any] = {
    "name": SHOW_VISUAL,
    "description": (
        "Draw a diagram on the user's screen, in the app's Visual tab. Use it when the user asks to see, draw, visualise, map, "
        "chart or compare something (Bangla: 'এঁকে দেখাও', 'ডায়াগ্রাম', 'চার্ট'; Banglish: 'eke dekhao'). "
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
                    "timeline = events in order; comparison = options side by side; bars = amounts of the same unit."
                ),
            },
            "title": {"type": "STRING", "description": "Short title, at most 8 words."},
            "summary": {"type": "STRING", "description": "One or two sentences that explain the drawing, shown under it."},
            "items": {
                "type": "ARRAY",
                "description": f"2 to {_MAX_ITEMS} boxes, in reading order.",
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
        "required": ["kind", "title", "summary", "items"],
    },
}

_DRAWING = (
    r"(?:diagram|flow\s*-?chart|mind\s*-?map|time\s*-?line|bar\s+chart|chart|graph|infographic"
    r"|ডায়াগ্রাম|ডায়াগ্রাম|ফ্লো\s*চার্ট|মাইন্ড\s*ম্যাপ|টাইমলাইন|চার্ট|গ্রাফ)"
)
_VISUAL_REQUEST_RE = re.compile(
    rf"\b(?:draw|sketch|visuali[sz]e)\b|\b(?:make|create|show|give|build|generate|banao|baniye|dekhao|dao)\b.*{_DRAWING}"
    rf"|{_DRAWING}.*(?:\b(?:banao|baniye|dekhao|dekhaw|dao|koro|eke|ako)\b|বানা|দেখা|দাও|আঁক|এঁকে)"
    r"|\beke\s+(?:dekhao|dekhaw|dao)\b|এঁকে\s*(?:দেখাও|দাও)|আঁকো",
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
