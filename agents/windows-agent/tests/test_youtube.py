"""Playing a video: the right one is found, and "is playing" is only said when it is true."""

import json

import httpx
import pytest

from windows_agent.tools import youtube
from windows_agent.tools.system_tools import SystemTools


def _video(video_id, title):
    return {"videoRenderer": {"videoId": video_id, "title": {"runs": [{"text": title}]}}}


def _page(*items):
    return f"<script>var ytInitialData = {json.dumps({'contents': list(items)})};</script>"


def test_the_first_real_video_is_taken():
    page = _page({"adSlotRenderer": _video("adadadadada", "Buy this")}, {"lockupViewModel": {"contentId": "PL1"}},
                 _video("../../evil", "Bad id"), _video("t63E5gBDJXU", "মেঘ  মিলন"), _video("aaaaaaaaaaa", "Second"))
    asked = []
    video = youtube.find_video("bangla & songs", lambda url: asked.append(url) or page)
    assert (video.title, video.url) == ("মেঘ মিলন", "https://www.youtube.com/watch?v=t63E5gBDJXU")
    assert asked == ["https://www.youtube.com/results?search_query=bangla+%26+songs"]


@pytest.mark.parametrize("page", ["", "<html>no data</html>", "var ytInitialData = {broken};</script>", _page()])
def test_a_page_without_videos_gives_nothing(page):
    assert youtube.find_video("x", lambda _url: page) is None


def test_no_connection_gives_nothing():
    def fail(_url):
        raise httpx.ConnectError("offline")

    assert youtube.find_video("x", fail) is None


@pytest.mark.parametrize(("found", "plays", "said"), [(True, True, "is playing"), (True, False, "does NOT play"), (False, True, "NOTHING plays")])
def test_the_result_says_what_is_true(found, plays, said):
    opened = []
    video = youtube.Video("t63E5gBDJXU", "Song") if found else None
    system = SystemTools(open_address=opened.append, find_video=lambda _w: video, wait_until_it_plays=lambda _t: plays)
    assert said in system.play_video("  a   song ").message
    assert opened == ["https://www.youtube.com/watch?v=t63E5gBDJXU" if found else "https://www.youtube.com/results?search_query=a+song"]


def test_play_is_pressed_and_checked_again(monkeypatch):
    monkeypatch.setattr(youtube.time, "sleep", lambda _s: None)
    looks = iter([None, False, True])
    assert youtube.wait_until_it_plays("Song", lambda _t: next(looks)) is True
    assert youtube.wait_until_it_plays("Song", lambda _t: None, budget_s=0.01) is False


@pytest.mark.parametrize(("name", "state"), [("Play (k)", "Play"), ("Pause keyboard shortcut k", "Pause"), ("Autoplay is on", None), ("Play", None)])
def test_only_the_button_of_the_player_counts(name, state):
    match = youtube._PLAYER_BUTTON.match(name)
    assert (match[1] if match else None) == state
