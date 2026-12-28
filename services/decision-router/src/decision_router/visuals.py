"""Diagrams and pictures the assistant draws: the tool the model calls, the check of what it sent, and delivery to the app."""

import logging
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape as xml_escape, quoteattr as xml_quoteattr

from contracts.gateway.models import GatewayEventType
from contracts.visuals import DRAWING_HEIGHT, DRAWING_WIDTH, Visual, VisualItem, VisualKind, VisualLink
from core_security.http_tls import shared_ssl_context
import httpx
from pydantic import ValidationError

from decision_router.config import settings
from decision_router.sketch import draw_sketch

logger = logging.getLogger("decision_router.visuals")

SHOW_VISUAL = "show_visual"
DELETE_VISUAL = "delete_visual"
CLEAR_VISUALS = "clear_visuals"
SAVE_VISUAL = "save_visual"
_MAX_ITEMS = 12
_MAX_LINKS = 20
_PICTURE_WORDS = {"picture", "illustration", "sketch", "image", "scene", "art"}
_VISUAL_LIST_LIMIT = 50
_DEFAULT_VISUALS_DIRNAME = "JarvisVisuals"
_SAVE_ALLOWED_FORMATS = {"svg", "json", "both"}
_RESERVED_WIN_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_FORBIDDEN_WIN_SUBDIRS = ("$recycle.bin", "system volume information", "windows", "program files", "program files (x86)", "programdata")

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


DELETE_VISUAL_TOOL: Dict[str, Any] = {
    "name": DELETE_VISUAL,
    "description": (
        "Delete one saved visual/diagram from the app's Visual tab via the gateway. "
        "Pass visual_id or title to target a specific visual; omit both to delete the newest visual."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "visual_id": {"type": "STRING", "description": "Optional exact visual ID (e.g. 'vis_abc123def456')."},
            "title": {"type": "STRING", "description": "Optional title (or words from the title) of the visual to delete."},
        },
    },
}

CLEAR_VISUALS_TOOL: Dict[str, Any] = {
    "name": CLEAR_VISUALS,
    "description": (
        "Clear ALL saved visuals from the app's Visual tab. "
        "Requires explicit user confirmation first: call without confirmed (or confirmed=false) to get the count and "
        "confirmation prompt; ONLY call with confirmed=true after the user explicitly says yes."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "confirmed": {
                "type": "BOOLEAN",
                "description": "Must be true ONLY after the user explicitly confirmed deleting all visuals.",
            },
        },
    },
}

SAVE_VISUAL_TOOL: Dict[str, Any] = {
    "name": SAVE_VISUAL,
    "description": (
        "Save a visual/diagram (latest, or matching visual_id/title) as an SVG file (and optionally JSON metadata) "
        "to a user-specified directory or file path. Defaults to Pictures/JarvisVisuals when no path is given. "
        "Returns the exact absolute saved file path."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "visual_id": {"type": "STRING", "description": "Optional exact visual ID to save."},
            "title": {"type": "STRING", "description": "Optional title (or words from the title) of the visual to save."},
            "destination_path": {
                "type": "STRING",
                "description": "Optional target directory or full file path (ending in .svg or .json). Defaults to Pictures/JarvisVisuals.",
            },
            "filename": {"type": "STRING", "description": "Optional filename without directory separators."},
            "format": {
                "type": "STRING",
                "enum": ["svg", "json", "both"],
                "description": "Output format: 'svg' (default), 'json' metadata, or 'both'.",
            },
        },
    },
}


def default_visuals_dir() -> Path:
    """Default safe directory for saved visuals."""
    return Path.home() / "Pictures" / _DEFAULT_VISUALS_DIRNAME


def _dangerous_system_roots() -> List[Path]:
    roots: List[Path] = []
    for env_key, fallback in (
        ("SystemRoot", r"C:\Windows"),
        ("ProgramFiles", r"C:\Program Files"),
        ("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ("ProgramData", r"C:\ProgramData"),
    ):
        raw = os.environ.get(env_key) or (fallback if sys.platform == "win32" else "")
        if raw:
            try:
                roots.append(Path(raw).resolve(strict=False))
            except OSError:
                pass
    if sys.platform != "win32":
        for sys_dir in ("/etc", "/bin", "/sbin", "/usr", "/lib", "/proc", "/sys", "/dev", "/boot"):
            roots.append(Path(sys_dir).resolve(strict=False))
    return roots


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _is_allowed_windows_drive_path(resolved: Path) -> bool:
    """Allow non-system folders on local fixed/secondary drives (e.g. D:\\Visuals), never OS root outside home/temp."""
    drive = resolved.drive
    if not drive:
        return False
    sys_drive = Path(os.environ.get("SystemDrive", "C:") + "\\").drive.casefold()
    # On the OS drive (usually C:), restrict strictly to user home or system temp dir.
    if drive.casefold() == sys_drive:
        return False
    # Block system/protected top-level folders on any drive.
    parts_low = [p.casefold() for p in resolved.parts[1:]]
    if parts_low and parts_low[0] in _FORBIDDEN_WIN_SUBDIRS:
        return False
    # Require the drive root to actually exist.
    drive_root = Path(f"{drive}\\")
    return drive_root.exists()


def sanitize_visual_filename(raw_name: str, *, default_stem: str = "visual", ext: str = ".svg") -> str:
    """Produces a safe single filename free of path traversal, reserved names, or invalid characters."""
    clean_ext = ext if ext.startswith(".") else f".{ext}"
    clean_ext = clean_ext.lower()
    if clean_ext not in (".svg", ".json"):
        raise ValueError(f"Unsupported visual file extension '{clean_ext}'. Use '.svg' or '.json'.")
    candidate = str(raw_name or "").strip()
    if not candidate:
        stem = default_stem
    else:
        if "\x00" in candidate or "/" in candidate or "\\" in candidate or ".." in Path(candidate).parts:
            raise ValueError("Invalid filename: path separators and '..' traversal are not allowed.")
        stem = candidate
        lower = stem.lower()
        if lower.endswith((".svg", ".json")):
            stem = stem[: -len(Path(stem).suffix)]
        elif Path(stem).suffix and Path(stem).suffix.lower() not in (".svg", ".json"):
            raise ValueError(f"Unsupported visual file extension '{Path(stem).suffix}'. Use '.svg' or '.json'.")
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", stem)
    stem = re.sub(r"\s+", "-", stem).strip(" .-_")
    stem = stem[:80] or default_stem
    if stem.upper() in _RESERVED_WIN_NAMES:
        stem = f"{stem}_visual"
    return f"{stem}{clean_ext}"


def _title_slug(visual: Visual) -> str:
    slug = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", visual.title or "")
    slug = re.sub(r"\s+", "-", slug).strip(" .-_")
    slug = slug[:48] or "visual"
    if slug.upper() in _RESERVED_WIN_NAMES:
        slug = f"{slug}_visual"
    return f"{slug}-{visual.id}"


def validate_visual_save_path(
    destination_path: Optional[str] = None,
    *,
    filename: Optional[str] = None,
    visual: Optional[Visual] = None,
    ext: str = ".svg",
    allowed_roots: Optional[Sequence[Path]] = None,
) -> Path:
    """
    Validates and resolves the target path for saving a visual.
    - Defaults to `Path.home() / "Pictures" / "JarvisVisuals"` when destination_path is omitted.
    - Rejects URL schemes, UNC paths, null bytes, '..' traversal components, drive roots, system directories,
      and paths outside user home / temp / allowed drives.
    """
    clean_ext = ext.lower() if ext.startswith(".") else f".{ext.lower()}"
    if clean_ext not in (".svg", ".json"):
        raise ValueError(f"Unsupported visual file extension '{clean_ext}'. Use '.svg' or '.json'.")

    default_stem = _title_slug(visual) if visual is not None else "visual"
    raw = str(destination_path or "").strip()

    if not raw:
        base_dir = default_visuals_dir()
        safe_name = sanitize_visual_filename(filename or "", default_stem=default_stem, ext=clean_ext)
        candidate = base_dir / safe_name
    else:
        if "\x00" in raw:
            raise ValueError("Save path contains invalid characters.")
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://", raw):
            raise ValueError("URL paths are not allowed; provide a local filesystem path.")
        if raw.startswith("\\\\") or raw.startswith("//"):
            raise ValueError("Network/UNC paths are not allowed for saving visuals.")
        raw_path = Path(raw)
        if ".." in raw_path.parts:
            raise ValueError("Path traversal ('..') is not allowed in save path.")

        expanded = raw_path.expanduser()
        if not expanded.is_absolute():
            raise ValueError("Provide an absolute path (or omit destination_path to use Pictures/JarvisVisuals).")

        raw_suffix = expanded.suffix.lower()
        looks_like_file = bool(raw_suffix) and not expanded.is_dir() and not raw.endswith(("/", "\\"))
        if looks_like_file:
            if raw_suffix not in (".svg", ".json"):
                raise ValueError(f"Unsupported visual file extension '{raw_suffix}'. Use '.svg' or '.json'.")
            safe_name = sanitize_visual_filename(
                filename if filename else expanded.name,
                default_stem=default_stem,
                ext=raw_suffix if not filename else clean_ext,
            )
            candidate = expanded.parent / safe_name
        else:
            safe_name = sanitize_visual_filename(filename or "", default_stem=default_stem, ext=clean_ext)
            candidate = expanded / safe_name

    resolved = candidate.resolve(strict=False)

    # Reject drive roots or filesystem root.
    if resolved == resolved.parent or resolved.parent == resolved.parent.parent:
        raise ValueError(f"Cannot save directly into root directory '{resolved.parent}'.")

    # Reject dangerous OS/system roots.
    for sys_root in _dangerous_system_roots():
        if resolved == sys_root or _is_relative_to(resolved, sys_root):
            raise ValueError(f"Saving into system directory '{sys_root}' is forbidden.")

    # Enforce allowed roots.
    if allowed_roots is not None:
        norm_roots = [Path(r).resolve(strict=False) for r in allowed_roots]
        if not any(_is_relative_to(resolved, r) for r in norm_roots):
            raise ValueError(f"Save path '{resolved}' is outside allowed directories.")
    else:
        home_root = Path.home().resolve(strict=False)
        temp_root = Path(tempfile.gettempdir()).resolve(strict=False)
        in_home_or_temp = _is_relative_to(resolved, home_root) or _is_relative_to(resolved, temp_root)
        in_allowed_drive = sys.platform == "win32" and _is_allowed_windows_drive_path(resolved)
        if not (in_home_or_temp or in_allowed_drive):
            raise ValueError(
                f"Save path '{resolved}' is outside your home folder and allowed local drives. "
                "Use a folder under your user directory or a local data drive (e.g. D:\\Visuals)."
            )

    return resolved


def render_visual_svg(visual: Visual) -> str:
    """Renders any Visual (drawing or diagram) into a self-contained, XML-escaped SVG document."""
    safe_title = xml_escape(visual.title)
    if visual.kind == VisualKind.DRAWING:
        parts: List[str] = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {DRAWING_WIDTH} {DRAWING_HEIGHT}" '
            f'width="{DRAWING_WIDTH}" height="{DRAWING_HEIGHT}" role="img">',
            f"  <title>{safe_title}</title>",
            f'  <rect x="0" y="0" width="{DRAWING_WIDTH}" height="{DRAWING_HEIGHT}" fill="#0f172a"/>',
        ]
        for sh in visual.shapes:
            if sh.path:
                attrs = [f'd={xml_quoteattr(sh.path)}']
                attrs.append(f'fill={xml_quoteattr(sh.fill or "none")}')
                if sh.fill and sh.fill_opacity < 1:
                    attrs.append(f'fill-opacity="{sh.fill_opacity:g}"')
                if sh.stroke and sh.stroke_width > 0:
                    attrs.append(f'stroke={xml_quoteattr(sh.stroke)}')
                    attrs.append(f'stroke-width="{sh.stroke_width:g}"')
                    if sh.stroke_opacity < 1:
                        attrs.append(f'stroke-opacity="{sh.stroke_opacity:g}"')
                parts.append(f"  <path {' '.join(attrs)}/>")
            elif sh.text:
                weight = ' font-weight="bold"' if sh.bold else ""
                fill_attr = xml_quoteattr(sh.fill or "#f8fafc")
                parts.append(
                    f'  <text x="{sh.x:g}" y="{sh.y:g}" font-family="Segoe UI, Nirmala UI, sans-serif" '
                    f'font-size="{sh.size:g}" text-anchor={xml_quoteattr(sh.anchor)}{weight} fill={fill_attr}>'
                    f"{xml_escape(sh.text)}</text>"
                )
        parts.append("</svg>")
        return "\n".join(parts)

    # Structured diagram layout (flow, cycle, mindmap, timeline, comparison, bars)
    width = 860
    header_h = 84 if visual.summary else 56
    items = visual.items
    safe_summary = xml_escape(visual.summary) if visual.summary else ""

    if visual.kind == VisualKind.BARS:
        row_h = 44
        height = header_h + max(1, len(items)) * row_h + 28
        max_val = max((float(it.value or 0.0) for it in items), default=0.0) or 1.0
        unit_str = f" {visual.unit}" if visual.unit else ""
        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img">',
            f"  <title>{safe_title}</title>",
            f'  <rect x="0" y="0" width="{width}" height="{height}" rx="12" fill="#0f172a"/>',
            f'  <text x="28" y="36" font-family="Segoe UI, Nirmala UI, sans-serif" font-size="20" font-weight="bold" fill="#f8fafc">{safe_title}</text>',
        ]
        if safe_summary:
            parts.append(f'  <text x="28" y="62" font-family="Segoe UI, Nirmala UI, sans-serif" font-size="13" fill="#94a3b8">{safe_summary}</text>')
        bar_x = 240
        bar_max_w = width - bar_x - 130
        for idx, it in enumerate(items):
            y = header_h + idx * row_h + 8
            val = float(it.value or 0.0)
            bw = max(4.0, (val / max_val) * bar_max_w)
            val_label = f"{val:g}{unit_str}"
            parts.append(
                f'  <text x="{bar_x - 12}" y="{y + 20}" text-anchor="end" font-family="Segoe UI, Nirmala UI, sans-serif" '
                f'font-size="13" fill="#e2e8f0">{xml_escape(it.label)}</text>'
            )
            parts.append(f'  <rect x="{bar_x}" y="{y + 4}" width="{bar_max_w}" height="22" rx="6" fill="#1e293b"/>')
            parts.append(f'  <rect x="{bar_x}" y="{y + 4}" width="{bw:.1f}" height="22" rx="6" fill="#14b8a6"/>')
            parts.append(
                f'  <text x="{bar_x + bw + 10:.1f}" y="{y + 20}" font-family="Segoe UI, Nirmala UI, sans-serif" '
                f'font-size="13" font-weight="bold" fill="#5eead4">{xml_escape(val_label)}</text>'
            )
        parts.append("</svg>")
        return "\n".join(parts)

    box_w, box_h, gap_y = width - 56, 54, 18
    height = header_h + max(1, len(items)) * (box_h + gap_y) + 20
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img">',
        f"  <title>{safe_title}</title>",
        '  <defs><marker id="arr" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">'
        '<path d="M0,0 L8,4 L0,8 Z" fill="#14b8a6"/></marker></defs>',
        f'  <rect x="0" y="0" width="{width}" height="{height}" rx="12" fill="#0f172a"/>',
        f'  <text x="28" y="36" font-family="Segoe UI, Nirmala UI, sans-serif" font-size="20" font-weight="bold" fill="#f8fafc">{safe_title}</text>',
    ]
    if safe_summary:
        parts.append(f'  <text x="28" y="62" font-family="Segoe UI, Nirmala UI, sans-serif" font-size="13" fill="#94a3b8">{safe_summary}</text>')
    for idx, it in enumerate(items):
        y = header_h + idx * (box_h + gap_y)
        prefix = f"[{it.group}] " if it.group else ""
        parts.append(f'  <rect x="28" y="{y}" width="{box_w}" height="{box_h}" rx="10" fill="#1e293b" stroke="#334155" stroke-width="1.5"/>')
        parts.append(
            f'  <text x="46" y="{y + (24 if it.detail else 32)}" font-family="Segoe UI, Nirmala UI, sans-serif" '
            f'font-size="14" font-weight="bold" fill="#f1f5f9">{xml_escape(prefix + it.label)}</text>'
        )
        if it.detail:
            parts.append(
                f'  <text x="46" y="{y + 43}" font-family="Segoe UI, Nirmala UI, sans-serif" '
                f'font-size="12" fill="#94a3b8">{xml_escape(it.detail)}</text>'
            )
        if visual.kind in (VisualKind.FLOW, VisualKind.CYCLE, VisualKind.TIMELINE) and idx < len(items) - 1:
            mid_x = 28 + box_w / 2
            parts.append(
                f'  <line x1="{mid_x:.1f}" y1="{y + box_h}" x2="{mid_x:.1f}" y2="{y + box_h + gap_y - 2}" '
                f'stroke="#14b8a6" stroke-width="2" marker-end="url(#arr)"/>'
            )
    parts.append("</svg>")
    return "\n".join(parts)


def list_visuals(limit: int = _VISUAL_LIST_LIMIT) -> List[Visual]:
    """Fetches stored visuals (newest first) from the gateway."""
    gateway_url = (settings.GATEWAY_URL or "").strip().rstrip("/")
    if not gateway_url:
        raise RuntimeError("GATEWAY_URL is not configured.")
    with httpx.Client(verify=shared_ssl_context(), base_url=gateway_url, timeout=4.0) as client:
        resp = client.get("/api/v1/visuals", params={"limit": max(1, min(_VISUAL_LIST_LIMIT, int(limit)))})
        resp.raise_for_status()
        payload = resp.json()
    visuals: List[Visual] = []
    for raw in payload if isinstance(payload, list) else []:
        try:
            visuals.append(Visual.model_validate(raw))
        except ValidationError:
            continue
    return visuals


def _resolve_visual(
    visuals: Sequence[Visual],
    *,
    visual_id: Optional[str] = None,
    title: Optional[str] = None,
) -> Tuple[Optional[Visual], str]:
    """Picks one visual by exact id, case-insensitive title match, or newest when neither is given."""
    if not visuals:
        return None, "There are no saved visuals right now."
    vid = str(visual_id or "").strip()
    if vid:
        for v in visuals:
            if v.id == vid:
                return v, ""
        return None, f"Visual '{vid}' was not found."
    t = str(title or "").strip()
    if t:
        t_low = t.casefold()
        exact = [v for v in visuals if v.title.casefold() == t_low]
        if len(exact) == 1:
            return exact[0], ""
        matches = [v for v in visuals if t_low in v.title.casefold()]
        if len(matches) == 1:
            return matches[0], ""
        if len(matches) > 1:
            names = ", ".join(f"'{m.title}' ({m.id})" for m in matches[:5])
            return None, f"Multiple visuals matched '{t}': {names}. Specify which one."
        return None, f"No visual matching title '{t}' was found."
    return visuals[0], ""


_VISUAL_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _delete_visual_by_id(visual_id: str) -> bool:
    vid = str(visual_id or "").strip()
    if not _VISUAL_ID_RE.match(vid):
        raise ValueError(f"Invalid visual ID '{vid}'.")
    gateway_url = (settings.GATEWAY_URL or "").strip().rstrip("/")
    if not gateway_url:
        raise RuntimeError("GATEWAY_URL is not configured.")
    with httpx.Client(verify=shared_ssl_context(), base_url=gateway_url, timeout=4.0) as client:
        resp = client.delete(f"/api/v1/visuals/{vid}")
        if resp.status_code == 404:
            return False
        resp.raise_for_status()
        return True


def delete_visual(args: Dict[str, Any]) -> Dict[str, Any]:
    """Deletes a single visual (latest, or by visual_id/title) via the gateway DELETE endpoint."""
    vid = str(args.get("visual_id") or "").strip()
    title = str(args.get("title") or "").strip()
    try:
        if vid and not title:
            deleted = _delete_visual_by_id(vid)
            if not deleted:
                return {"ok": False, "error": f"Visual '{vid}' was not found."}
            return {"ok": True, "deleted_id": vid, "message": f"Deleted visual '{vid}'."}
        visuals = list_visuals()
        target, err = _resolve_visual(visuals, visual_id=vid, title=title)
        if target is None:
            return {"ok": False, "error": err}
        deleted = _delete_visual_by_id(target.id)
        if not deleted:
            return {"ok": False, "error": f"Visual '{target.title}' ({target.id}) was already deleted."}
        return {
            "ok": True,
            "deleted_id": target.id,
            "title": target.title,
            "message": f"Deleted visual '{target.title}'.",
        }
    except Exception as e:
        logger.warning("Could not delete visual: %s", e)
        return {"ok": False, "error": f"Could not delete visual: {str(e)[:240]}"}


def clear_visuals(args: Dict[str, Any]) -> Dict[str, Any]:
    """Clears all saved visuals, requiring explicit confirmed=true before deleting anything."""
    confirmed = args.get("confirmed") is True
    try:
        visuals = list_visuals()
    except Exception as e:
        logger.warning("Could not list visuals before clearing: %s", e)
        return {"ok": False, "error": f"Could not reach the app to list visuals: {str(e)[:240]}"}

    if not visuals:
        return {"ok": True, "cleared": 0, "message": "There are no saved visuals to clear."}

    if not confirmed:
        return {
            "ok": False,
            "status": "confirmation_required",
            "requires_confirmation": True,
            "count": len(visuals),
            "message": (
                f"This will permanently delete all {len(visuals)} saved visual(s). "
                "Ask the user to confirm first, and only call clear_visuals with confirmed=true after they say yes."
            ),
        }

    deleted_ids: List[str] = []
    failed_ids: List[str] = []
    for v in visuals:
        try:
            if _delete_visual_by_id(v.id):
                deleted_ids.append(v.id)
        except Exception as e:
            logger.warning("Failed deleting visual %s during clear: %s", v.id, e)
            failed_ids.append(v.id)

    if failed_ids:
        return {
            "ok": False,
            "cleared": len(deleted_ids),
            "failed": len(failed_ids),
            "error": f"Deleted {len(deleted_ids)} visual(s), but failed to delete {len(failed_ids)}.",
        }
    return {
        "ok": True,
        "cleared": len(deleted_ids),
        "message": f"Cleared all {len(deleted_ids)} saved visual(s).",
    }


def save_visual(
    args: Dict[str, Any],
    *,
    allowed_roots: Optional[Sequence[Path]] = None,
) -> Dict[str, Any]:
    """Saves a visual (latest, or by visual_id/title) as .svg (and/or .json metadata) to a validated local path."""
    fmt = str(args.get("format") or "").strip().lower()
    raw_dest = str(args.get("destination_path") or "").strip()
    if not fmt:
        if raw_dest.lower().endswith(".json"):
            fmt = "json"
        else:
            fmt = "svg"
    if fmt not in _SAVE_ALLOWED_FORMATS:
        return {"ok": False, "error": f"format must be one of: {', '.join(sorted(_SAVE_ALLOWED_FORMATS))}."}

    try:
        visuals = list_visuals()
    except Exception as e:
        logger.warning("Could not list visuals for saving: %s", e)
        return {"ok": False, "error": f"Could not reach the app to fetch visuals: {str(e)[:240]}"}

    target, err = _resolve_visual(
        visuals,
        visual_id=args.get("visual_id"),
        title=args.get("title"),
    )
    if target is None:
        return {"ok": False, "error": err}

    primary_ext = ".json" if fmt == "json" else ".svg"
    try:
        primary_path = validate_visual_save_path(
            raw_dest or None,
            filename=args.get("filename"),
            visual=target,
            ext=primary_ext,
            allowed_roots=allowed_roots,
        )
        if primary_path.suffix.lower() != primary_ext:
            primary_path = primary_path.with_suffix(primary_ext)
        primary_path.parent.mkdir(parents=True, exist_ok=True)
        if primary_ext == ".svg":
            primary_path.write_text(render_visual_svg(target), encoding="utf-8")
        else:
            primary_path.write_text(target.model_dump_json(indent=2), encoding="utf-8")

        result: Dict[str, Any] = {
            "ok": True,
            "visual_id": target.id,
            "title": target.title,
            "format": fmt,
            "saved_path": str(primary_path.resolve()),
            "message": f"Saved '{target.title}' to {primary_path.resolve()}",
        }
        if fmt == "both":
            meta_path = primary_path.with_suffix(".json")
            meta_path.write_text(target.model_dump_json(indent=2), encoding="utf-8")
            result["metadata_path"] = str(meta_path.resolve())
        return result
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    except OSError as e:
        logger.warning("Could not save visual '%s': %s", target.id, e)
        return {"ok": False, "error": f"Could not write file: {str(e)[:240]}"}
