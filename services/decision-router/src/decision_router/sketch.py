"""Draws a picture of a thing or a scene: a text model writes the picture, which is then reduced to plain shapes."""

import logging
import threading
import time
from typing import List, Tuple

from contracts.visuals import DRAWING_HEIGHT, DRAWING_WIDTH, VisualShape

from decision_router.svg_shapes import svg_to_shapes

logger = logging.getLogger("decision_router.sketch")

_MAX_TRIES = 3
_MAX_SECONDS = 60.0
_MIN_SHAPES = 4

_RULES = f"""You are an illustrator. Write ONE picture as SVG.
- viewBox="0 0 {DRAWING_WIDTH} {DRAWING_HEIGHT}". It is shown on a very dark navy panel: do not draw a background, and never use dark navy or black for something that must be seen.
- Use only rect, circle, ellipse, line, polyline, polygon, path, text and g. No style element, class, gradient, filter, mask, clipPath, image or animation. Put colours in fill and stroke attributes.
- It must be recognised at once: the real shape of the thing, its typical parts and its typical colours, not boxes with labels.
- Draw from back to front. Give every part a lit side and a darker side. Keep parts attached to each other: what stands on something touches it. An animal or person has a complete body: first the body, then the whole head as its own large shape, then ears, eyes, nose and mouth on that head.
- Fill the frame: the main subject is 70 to 90 percent of the height and centred.
- 25 to 90 shapes. Words only if the request asks for them or the thing normally has them.
Answer with the SVG only."""

_last_drawing: Tuple[str, str] = ("", "")
_lock = threading.Lock()


def draw_sketch(subject: str, *, change_last: bool = False) -> List[VisualShape]:
    """Returns the shapes of the picture. Raises ValueError when no model gave a usable one. Blocks for some seconds."""
    global _last_drawing
    from decision_router.classifiers.llm_extractor import llm_extractor  # it lists the drawing tool, so it imports this first

    subject = " ".join(subject.split())[:600]
    if not subject:
        raise ValueError("subject must say what to draw.")
    prompt = f"{_RULES}\n\nDraw: {subject}"
    with _lock:
        last_subject, last_svg = _last_drawing
    if change_last and last_svg:
        prompt = (
            f"{_RULES}\n\nThis is your last picture, of: {last_subject}\n{last_svg}\n\n"
            f"The user wants it changed: {subject}\nWrite the whole new picture."
        )
    deadline = time.monotonic() + _MAX_SECONDS
    answers = llm_extractor.generate_texts(prompt, temperature=0.6, max_output_tokens=9000, timeout=40.0)
    for tries, svg in enumerate(answers, start=1):
        try:
            shapes = svg_to_shapes(svg)
            if len(shapes) >= _MIN_SHAPES:
                with _lock:
                    _last_drawing = (f"{last_subject}; {subject}" if change_last else subject)[:900], svg[:20_000]
                return shapes
            logger.info("The picture had only %d shapes.", len(shapes))
        except ValueError as e:
            logger.info("A picture was not usable: %s", e)
        if tries >= _MAX_TRIES or time.monotonic() > deadline:
            break
    raise ValueError("The picture could not be drawn right now.")
