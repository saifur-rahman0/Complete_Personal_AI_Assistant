"""
Turns an SVG picture written by a model into plain shapes: outlines, colours and words.

Only the elements listed here are read. Scripts, links, styles, images and everything else are ignored, so the app
receives numbers to draw and never any markup.
"""

import math
import re
from typing import Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET

from contracts.visuals import DRAWING_HEIGHT, DRAWING_WIDTH, MAX_SHAPES, VisualShape

# a, b, c, d, e, f as in SVG: x' = a*x + c*y + e and y' = b*x + d*y + f
Matrix = Tuple[float, float, float, float, float, float]
Point = Tuple[float, float]
Segment = Tuple[str, List[Point]]

_MAX_SVG_CHARS = 60_000
_MAX_DEPTH = 12
_MAX_PATH_CHARS = 6000
_MAX_COORDINATE = 5000.0
_IDENTITY: Matrix = (1, 0, 0, 1, 0, 0)
_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_PATH_TOKEN = re.compile(rf"([MmLlHhVvCcSsQqTtAaZz])|({_NUMBER})")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
_INHERITED = ("fill", "stroke", "stroke-width", "font-size", "text-anchor", "font-weight")
_COLOURS = {
    "black": "#000000", "white": "#ffffff", "red": "#ff0000", "green": "#008000", "blue": "#0000ff", "yellow": "#ffff00",
    "orange": "#ffa500", "pink": "#ffc0cb", "purple": "#800080", "brown": "#a52a2a", "gray": "#808080", "grey": "#808080",
    "gold": "#ffd700", "silver": "#c0c0c0", "navy": "#000080", "teal": "#008080", "cyan": "#00ffff", "magenta": "#ff00ff",
    "lime": "#00ff00", "maroon": "#800000", "olive": "#808000", "skyblue": "#87ceeb", "beige": "#f5f5dc",
    "chocolate": "#d2691e", "crimson": "#dc143c", "tomato": "#ff6347", "salmon": "#fa8072", "coral": "#ff7f50",
    "ivory": "#fffff0", "khaki": "#f0e68c", "tan": "#d2b48c", "turquoise": "#40e0d0", "violet": "#ee82ee",
}


def _numbers(raw: Optional[str]) -> List[float]:
    return [float(n) for n in re.findall(_NUMBER, raw or "")]


def _number(raw: Optional[str], default: float = 0.0) -> float:
    found = _numbers(raw)
    return found[0] if found else default


def _multiply(m: Matrix, n: Matrix) -> Matrix:
    return (
        m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1],
        m[0] * n[2] + m[2] * n[3], m[1] * n[2] + m[3] * n[3],
        m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5],
    )


def _transform(raw: Optional[str]) -> Matrix:
    result = _IDENTITY
    for name, inside in re.findall(r"(\w+)\s*\(([^)]*)\)", raw or ""):
        v = _numbers(inside)
        step = _IDENTITY
        if name == "matrix" and len(v) == 6:
            step = (v[0], v[1], v[2], v[3], v[4], v[5])
        elif name == "translate" and v:
            step = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale" and v:
            step = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "rotate" and v:
            cos, sin = math.cos(math.radians(v[0])), math.sin(math.radians(v[0]))
            step = (cos, sin, -sin, cos, 0, 0)
            if len(v) >= 3:
                step = _multiply(_multiply((1, 0, 0, 1, v[1], v[2]), step), (1, 0, 0, 1, -v[1], -v[2]))
        elif name == "skewX" and v:
            step = (1, 0, math.tan(math.radians(v[0])), 1, 0, 0)
        elif name == "skewY" and v:
            step = (1, math.tan(math.radians(v[0])), 0, 1, 0, 0)
        result = _multiply(result, step)
    return result


def _apply(m: Matrix, p: Point) -> Point:
    return m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5]


def _arc(start: Point, rx: float, ry: float, tilt: float, large: bool, sweep: bool, end: Point) -> List[Segment]:
    """An SVG arc as cubic curves, following the conversion in the SVG specification (appendix B.2.4)."""
    rx, ry = abs(rx), abs(ry)
    if start == end:
        return []
    if not rx or not ry:
        return [("L", [end])]
    cos, sin = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))
    dx, dy = (start[0] - end[0]) / 2, (start[1] - end[1]) / 2
    x1, y1 = cos * dx + sin * dy, -sin * dx + cos * dy
    grow = math.sqrt(max(1.0, (x1 / rx) ** 2 + (y1 / ry) ** 2))
    rx, ry = rx * grow, ry * grow
    below = (rx * y1) ** 2 + (ry * x1) ** 2
    factor = math.sqrt(max(0.0, ((rx * ry) ** 2 - below) / below)) * (-1 if large == sweep else 1)
    cx1, cy1 = factor * rx * y1 / ry, -factor * ry * x1 / rx
    cx = cos * cx1 - sin * cy1 + (start[0] + end[0]) / 2
    cy = sin * cx1 + cos * cy1 + (start[1] + end[1]) / 2
    first = math.atan2((y1 - cy1) / ry, (x1 - cx1) / rx)
    turn = math.atan2((-y1 - cy1) / ry, (-x1 - cx1) / rx) - first
    if sweep and turn < 0:
        turn += 2 * math.pi
    elif not sweep and turn > 0:
        turn -= 2 * math.pi
    parts = max(1, math.ceil(abs(turn) / (math.pi / 2) - 1e-9))
    step = turn / parts
    k = 4 / 3 * math.tan(step / 4)

    def at(x: float, y: float) -> Point:
        return cx + cos * rx * x - sin * ry * y, cy + sin * rx * x + cos * ry * y

    curves: List[Segment] = []
    for i in range(parts):
        a, b = first + i * step, first + (i + 1) * step
        curves.append(("C", [
            at(math.cos(a) - k * math.sin(a), math.sin(a) + k * math.cos(a)),
            at(math.cos(b) + k * math.sin(b), math.sin(b) - k * math.cos(b)),
            at(math.cos(b), math.sin(b)),
        ]))
    return curves


def _quadratic(start: Point, control: Point, end: Point) -> Segment:
    return "C", [
        (start[0] + 2 / 3 * (control[0] - start[0]), start[1] + 2 / 3 * (control[1] - start[1])),
        (end[0] + 2 / 3 * (control[0] - end[0]), end[1] + 2 / 3 * (control[1] - end[1])),
        end,
    ]


def _split_arc_flags(data: str) -> str:
    """Writes 'a5 5 0 01.5 1' as 'a 5 5 0 0 1 .5 1': the two flags of an arc need no gap after them."""

    def fix(match: "re.Match[str]") -> str:
        words, rest, position = [match.group(1)], match.group(2), 0
        while True:
            word = re.compile(r"[\s,]*([01])" if position % 7 in (3, 4) else rf"[\s,]*({_NUMBER})").match(rest)
            if not word:
                return " ".join(words) + " "
            words.append(word.group(1))
            rest, position = rest[word.end() :], position + 1

    return re.sub(r"([Aa])([^MmLlHhVvCcSsQqTtAaZz]*)", fix, data)


def _path_segments(data: str) -> List[Segment]:
    tokens = _PATH_TOKEN.findall(_split_arc_flags(data))
    out: List[Segment] = []
    here = begin = (0.0, 0.0)
    last_control: Optional[Point] = None
    last_kind, letter, i = "", "", 0
    while i < len(tokens):
        if tokens[i][0]:
            letter = tokens[i][0]
            i += 1
        elif letter in ("", "Z", "z"):
            break  # numbers without a command
        kind = letter.upper()
        need = _ARGS[kind]
        values = [t[1] for t in tokens[i : i + need]]
        if len(values) < need or "" in values:
            break  # cut off in the middle: keep what was complete
        i += need
        v = [float(n) for n in values]
        ox, oy = here if letter.islower() else (0.0, 0.0)
        control: Optional[Point] = None
        if kind == "Z":
            out.append(("Z", []))
            here = begin
        elif kind in "MLHV":
            if kind == "H":
                here = (ox + v[0], here[1])
            elif kind == "V":
                here = (here[0], oy + v[0])
            else:
                here = (ox + v[0], oy + v[1])
            out.append(("M" if kind == "M" else "L", [here]))
            if kind == "M":
                begin = here
                letter = "l" if letter == "m" else "L"  # further pairs after a move are lines
        elif kind in "CSQT":
            points = [(ox + v[n], oy + v[n + 1]) for n in range(0, need, 2)]
            mirrored = here
            if last_control and last_kind in ("CS" if kind == "S" else "QT"):
                mirrored = (2 * here[0] - last_control[0], 2 * here[1] - last_control[1])
            if kind in "CS":
                points = points if kind == "C" else [mirrored, *points]
                control = points[1]
                out.append(("C", points))
            else:
                control = points[0] if kind == "Q" else mirrored
                out.append(_quadratic(here, control, points[-1]))
            here = points[-1]
        else:
            end = (ox + v[5], oy + v[6])
            out.extend(_arc(here, v[0], v[1], v[2], v[3] != 0, v[4] != 0, end))
            here = end
        last_control, last_kind = control, kind
    return out if out and out[0][0] == "M" else []


def _ellipse(cx: float, cy: float, rx: float, ry: float) -> List[Segment]:
    left, right = (cx - rx, cy), (cx + rx, cy)
    return [("M", [left]), *_arc(left, rx, ry, 0, False, True, right), *_arc(right, rx, ry, 0, False, True, left), ("Z", [])]


def _element_segments(tag: str, a: Dict[str, str]) -> List[Segment]:
    def n(key: str, default: float = 0.0) -> float:
        return _number(a.get(key), default)

    if tag == "path":
        return _path_segments(a.get("d", ""))
    if tag == "rect":
        x, y, w, h = n("x"), n("y"), n("width"), n("height")
        rx = min(n("rx", n("ry")), w / 2)
        ry = min(n("ry", n("rx")), h / 2)
        if w <= 0 or h <= 0:
            return []
        if rx <= 0 or ry <= 0:
            return [("M", [(x, y)]), ("L", [(x + w, y)]), ("L", [(x + w, y + h)]), ("L", [(x, y + h)]), ("Z", [])]
        return [
            ("M", [(x + rx, y)]), ("L", [(x + w - rx, y)]), *_arc((x + w - rx, y), rx, ry, 0, False, True, (x + w, y + ry)),
            ("L", [(x + w, y + h - ry)]), *_arc((x + w, y + h - ry), rx, ry, 0, False, True, (x + w - rx, y + h)),
            ("L", [(x + rx, y + h)]), *_arc((x + rx, y + h), rx, ry, 0, False, True, (x, y + h - ry)),
            ("L", [(x, y + ry)]), *_arc((x, y + ry), rx, ry, 0, False, True, (x + rx, y)), ("Z", []),
        ]
    if tag in ("circle", "ellipse"):
        # Models mix the two up, as in <circle rx="42">, and a cat without its head is worse than being lenient.
        rx = n("rx") or n("r") or n("ry")
        ry = n("ry") or n("r") or rx
        return _ellipse(n("cx"), n("cy"), rx, ry) if rx > 0 and ry > 0 else []
    if tag == "line":
        return [("M", [(n("x1"), n("y1"))]), ("L", [(n("x2"), n("y2"))])]
    if tag in ("polygon", "polyline"):
        flat = _numbers(a.get("points"))
        points = list(zip(flat[0::2], flat[1::2]))
        if len(points) < 2:
            return []
        end: List[Segment] = [("Z", [])] if tag == "polygon" else []
        return [("M", [points[0]]), *(("L", [p]) for p in points[1:]), *end]
    return []


def _colour(raw: str, gradients: Dict[str, str]) -> Tuple[str, float]:
    """Returns '#rrggbb' (empty for none) and the opacity. Unknown colours become grey, so the shape stays visible."""
    value = raw.strip().lower()
    if value in ("", "none", "transparent"):
        return "", 1.0
    if value.startswith("url("):
        return gradients.get(re.sub(r"^url\(['\"]?#?|['\"]?\).*$", "", raw.strip()), "#808080"), 1.0
    if re.fullmatch(r"#[0-9a-f]{3,4}", value):
        value = "#" + "".join(c * 2 for c in value[1:])
    if re.fullmatch(r"#[0-9a-f]{8}", value):
        return value[:7], int(value[7:], 16) / 255
    if re.fullmatch(r"#[0-9a-f]{6}", value):
        return value, 1.0
    if value.startswith("rgb"):
        v = _numbers(value)
        if len(v) >= 3:
            scale = 2.55 if "%" in value else 1
            return "#" + "".join(f"{max(0, min(255, round(c * scale))):02x}" for c in v[:3]), v[3] if len(v) > 3 else 1.0
    return _COLOURS.get(value, "#808080"), 1.0


def _tag(element: ET.Element) -> str:
    return str(element.tag).rsplit("}", 1)[-1]


def _attributes(element: ET.Element) -> Dict[str, str]:
    found = {key.rsplit("}", 1)[-1]: value for key, value in element.attrib.items()}
    for part in found.pop("style", "").split(";"):
        key, _, value = part.partition(":")
        if value:
            found[key.strip()] = value.strip()
    return found


def _view(root: ET.Element) -> Matrix:
    """Fits the picture into the drawing area, centred."""
    box = _numbers(root.get("viewBox"))
    if len(box) != 4 or box[2] <= 0 or box[3] <= 0:
        box = [0, 0, _number(root.get("width"), DRAWING_WIDTH), _number(root.get("height"), DRAWING_HEIGHT)]
        if box[2] <= 0 or box[3] <= 0:
            raise ValueError("The picture has no size.")
    scale = min(DRAWING_WIDTH / box[2], DRAWING_HEIGHT / box[3])
    return (
        scale, 0, 0, scale,
        (DRAWING_WIDTH - box[2] * scale) / 2 - box[0] * scale, (DRAWING_HEIGHT - box[3] * scale) / 2 - box[1] * scale,
    )


def _write(segments: List[Segment], m: Matrix) -> str:
    def number(value: float) -> str:
        return f"{max(-_MAX_COORDINATE, min(_MAX_COORDINATE, value)):.1f}".removesuffix(".0")

    return "".join(
        letter + " ".join(f"{number(x)} {number(y)}" for x, y in (_apply(m, p) for p in points)) for letter, points in segments
    )


def svg_to_shapes(svg: str) -> List[VisualShape]:
    """Reads the picture from back to front. Raises ValueError when there is nothing usable in it."""
    match = re.search(r"<svg\b.*</svg>", svg, re.DOTALL)
    if not match or len(match.group()) > _MAX_SVG_CHARS or re.search(r"<!(?:DOCTYPE|ENTITY)", match.group(), re.IGNORECASE):
        raise ValueError("The picture is incomplete.")
    text = re.sub(r"&(?!amp;|lt;|gt;|quot;|apos;|#)", "&amp;", match.group())
    text = re.sub(r"\b(?:xlink|xml|inkscape|sodipodi):([\w-]+)=", r"\1=", text)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise ValueError(f"The picture could not be read: {e}") from None

    gradients: Dict[str, str] = {}
    by_id: Dict[str, ET.Element] = {}
    for element in root.iter():
        name = element.get("id")
        if name:
            by_id[name] = element
        if name and _tag(element) in ("linearGradient", "radialGradient"):
            stops = [_attributes(s).get("stop-color", "") for s in element.iter() if _tag(s) == "stop"]
            if stops:
                gradients[name] = _colour(stops[len(stops) // 2], {})[0] or "#808080"
    shapes: List[VisualShape] = []

    def add(element: ET.Element, matrix: Matrix, inherited: Dict[str, str], opacity: float, depth: int) -> None:
        if depth > _MAX_DEPTH or len(shapes) >= MAX_SHAPES:
            return
        tag, a = _tag(element), _attributes(element)
        if a.get("display") == "none" or a.get("visibility") == "hidden":
            return
        look = {**inherited, **{k: a[k] for k in _INHERITED if k in a}}
        matrix = _multiply(matrix, _transform(a.get("transform")))
        opacity *= max(0.0, min(1.0, _number(a.get("opacity"), 1.0)))
        if tag in ("svg", "g", "a"):
            for child in element:
                add(child, matrix, look, opacity, depth + 1)
            return
        if tag == "use":
            target = by_id.get(a.get("href", "").lstrip("#"))
            if target is not None:
                moved = _multiply(matrix, (1, 0, 0, 1, _number(a.get("x")), _number(a.get("y"))))
                add(target, moved, look, opacity, depth + 1)
            return
        fill, fill_alpha = _colour(look.get("fill", "#000000"), gradients)
        stroke, stroke_alpha = _colour(look.get("stroke", ""), gradients)
        fill_alpha *= max(0.0, min(1.0, _number(a.get("fill-opacity"), 1.0)))
        stroke_alpha *= max(0.0, min(1.0, _number(a.get("stroke-opacity"), 1.0)))
        zoom = math.sqrt(abs(matrix[0] * matrix[3] - matrix[1] * matrix[2]))
        if tag == "text":
            words = " ".join("".join(element.itertext()).split())[:60]
            x, y = _apply(matrix, (_number(a.get("x")), _number(a.get("y"))))
            size = _number(look.get("font-size"), 12) * zoom
            if words and fill and size >= 1 and abs(x) < _MAX_COORDINATE and abs(y) < _MAX_COORDINATE:
                anchor = look.get("text-anchor", "start")
                shapes.append(VisualShape(
                    text=words, x=round(x, 1), y=round(y, 1), size=round(min(size, 120), 1), fill=fill,
                    anchor=anchor if anchor in ("middle", "end") else "start",
                    bold=look.get("font-weight", "") in ("bold", "bolder", "600", "700", "800", "900"),
                    fill_opacity=round(opacity * fill_alpha, 3),
                ))
            return
        if tag == "line":
            fill = ""
        path = _write(_element_segments(tag, a), matrix)
        if not path or len(path) > _MAX_PATH_CHARS or not (fill or stroke):
            return
        shapes.append(VisualShape(
            path=path, fill=fill, stroke=stroke,
            stroke_width=round(min(60.0, _number(look.get("stroke-width"), 1) * zoom), 2) if stroke else 0,
            fill_opacity=round(opacity * fill_alpha, 3), stroke_opacity=round(opacity * stroke_alpha, 3),
        ))

    add(root, _view(root), {}, 1.0, 0)
    if not shapes:
        raise ValueError("The picture is empty.")
    return shapes
