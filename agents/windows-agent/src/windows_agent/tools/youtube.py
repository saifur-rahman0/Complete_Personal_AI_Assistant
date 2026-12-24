"""Finds a video on YouTube, plays it in the browser, and looks whether it really plays."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import re
import time
from typing import Any, Callable, Iterator, List, Optional
from urllib.parse import urlencode

import httpx

from windows_agent.actions import ui_elements

logger = logging.getLogger("windows_agent.youtube")

_SEARCH_TIMEOUT_S = 4.0
_START_BUDGET_S = 9.0
_LOOK_EVERY_S = 0.6
_AFTER_PLAY_S = 1.2  # the button is the same for play and pause, so it is not pressed again too soon
_MAX_PAGE_CHARS = 6_000_000
_VIDEO_ID = re.compile(r"[\w-]{11}")
_PAGE_DATA = re.compile(r"var ytInitialData = (\{.*?\});</script>", re.DOTALL)
# The button of the player is called "Pause (k)" while it plays and "Play (k)" while it does not.
_PLAYER_BUTTON = re.compile(r"(play|pause)\b.*(?:\(k\)|shortcut k)", re.IGNORECASE)


@dataclass(frozen=True)
class Video:
    video_id: str
    title: str

    @property
    def url(self) -> str:
        return f"https://www.youtube.com/watch?v={self.video_id}"


def results_url(words: str) -> str:
    return f"https://www.youtube.com/results?{urlencode({'search_query': words})}"


def _read_page(url: str) -> str:
    response = httpx.get(
        url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept-Language": "en"},
        timeout=_SEARCH_TIMEOUT_S, follow_redirects=True,
    )
    response.raise_for_status()
    return response.text[:_MAX_PAGE_CHARS]


def _videos_in(data: Any) -> Iterator[Video]:
    """The videos of a results page in their order. Advertisements, playlists and shorts have other names."""
    if isinstance(data, list):
        for item in data:
            yield from _videos_in(item)
    elif isinstance(data, dict):
        for key, value in data.items():
            if key == "videoRenderer" and isinstance(value, dict):
                runs = (value.get("title") or {}).get("runs") or [{}]
                video = Video(str(value.get("videoId") or ""), " ".join(str(runs[0].get("text") or "").split())[:150])
                if _VIDEO_ID.fullmatch(video.video_id) and video.title:
                    yield video
            elif key not in ("adSlotRenderer", "reelShelfRenderer"):
                yield from _videos_in(value)


def find_video(words: str, read_page: Callable[[str], str] = _read_page) -> Optional[Video]:
    """The first real video for these words, or None when YouTube could not be read."""
    try:
        data = _PAGE_DATA.search(read_page(results_url(words)))
        return next(_videos_in(json.loads(data[1])), None) if data else None
    except (httpx.HTTPError, ValueError, AttributeError, TypeError) as e:
        logger.info("YouTube could not be searched: %s", type(e).__name__)
        return None


def _press_play_or_see(title: str) -> Optional[bool]:
    """True when the video plays. When it stands still its play button is pressed. None when there is no player yet."""

    def work(auto: Any) -> Optional[bool]:
        start = title[:30].lower()
        window = next(
            (w for w in ui_elements.user_windows() if start in " ".join(w.title.split()).lower() and ui_elements.is_browser(w.hwnd)), None
        )
        if window is None:
            return None
        nodes: List[Any] = ui_elements.read_nodes(auto, window.hwnd)
        for node in nodes:
            if node.kind == "button" and (button := _PLAYER_BUTTON.match(node.name)):
                if button[1].lower() == "pause":
                    return True
                ui_elements.press(auto, node.element)
                return False
        return None

    return ui_elements.with_automation(work, None)


def wait_until_it_plays(title: str, look: Callable[[str], Optional[bool]] = _press_play_or_see, budget_s: float = _START_BUDGET_S) -> bool:
    deadline = time.monotonic() + budget_s
    while time.monotonic() < deadline:
        plays = look(title)
        if plays:
            return True
        time.sleep(_LOOK_EVERY_S if plays is None else _AFTER_PLAY_S)
    return False
