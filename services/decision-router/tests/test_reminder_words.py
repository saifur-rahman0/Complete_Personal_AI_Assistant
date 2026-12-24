"""Setting one simple reminder without the model: the day, the time and a title without them."""

from datetime import datetime, timedelta

import pytest

from decision_router.classifiers.system_one import system_one_classifier


def _read(text: str):
    payload = system_one_classifier._extract_reminder_payload(text)
    return payload["title"], datetime.fromisoformat(payload["trigger_at_local"]), payload["parsed_time_explicit"]


@pytest.mark.parametrize(
    "text",
    ["remind me tomorrow at 6 pm to call Rahim", "remind me to call Rahim tomorrow at 6 pm", "Remind me at 6 pm tomorrow to call Rahim"],
)
def test_tomorrow_is_the_next_day(text):
    title, when, is_sure = _read(text)
    tomorrow = datetime.now().astimezone() + timedelta(days=1)
    assert (title, when.date(), when.hour, is_sure) == ("Call rahim", tomorrow.date(), 18, True)


def test_a_time_without_a_day_is_the_next_one():
    title, when, is_sure = _read("remind me at 11:30 pm to lock the door")
    now = datetime.now().astimezone()
    assert title == "Lock the door" and is_sure and (when.hour, when.minute) == (23, 30)
    assert now - timedelta(minutes=1) < when <= now + timedelta(days=1)


def test_other_days_are_left_to_the_model():
    assert _read("remind me on Friday at 6 pm to call Rahim")[2] is False
    assert _read("remind me on 28 December at 6 pm to pack")[2] is False


def test_words_that_only_look_like_the_beginning():
    assert _read("remind me to today")[0]
    assert _read("remind me in 10 minutes to stretch")[0] == "Stretch"
