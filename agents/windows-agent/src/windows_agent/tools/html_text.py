"""The words a saved web page shows. Its first pages of source are often only styles and scripts."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
from typing import List

_MAX_SOURCE_CHARS = 4_000_000
_HIDDEN = {"script", "style", "noscript", "template", "svg"}
_NEW_LINE = {"p", "div", "br", "tr", "li", "table", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6"}
_CELL = {"td", "th"}


class _VisibleText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: List[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in _HIDDEN:
            self._hidden += 1
        elif tag in _NEW_LINE:
            self.parts.append("\n")
        elif tag in _CELL:
            self.parts.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _HIDDEN:
            self._hidden = max(0, self._hidden - 1)

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(re.sub(r"\s+", " ", data))


def visible_text(path: Path) -> str:
    parser = _VisibleText()
    with open(path, "r", encoding="utf-8", errors="replace") as page:
        parser.feed(page.read(_MAX_SOURCE_CHARS))
    parser.close()
    lines = (re.sub(r"\s+", " ", line).strip(" |") for line in "".join(parser.parts).split("\n"))
    return "\n".join(line for line in lines if line)
