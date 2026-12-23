"""Works out when a repeating reminder or task comes back."""

from __future__ import annotations

from calendar import monthrange
from datetime import datetime, timedelta, timezone, tzinfo
from itertools import count
from typing import Iterator, Optional

from contracts.reminders.models import RepeatFrequency, RepeatRule

_WEEKEND = (4, 5)  # Friday and Saturday
_MAX_STEPS = 20_000


def _add_months(start: datetime, months: int) -> datetime:
    """Keeps the day of the month where possible: 31 January, then 28 February, then 31 March again."""
    year, month = divmod(start.year * 12 + start.month - 1 + months, 12)
    return start.replace(year=year, month=month + 1, day=min(start.day, monthrange(year, month + 1)[1]))


def _local_times(start: datetime, rule: RepeatRule, skip_days: int) -> Iterator[datetime]:
    """Every occurrence from the start on. `skip_days` whole days may be left out because nobody needs them."""
    step = rule.interval
    if rule.frequency == RepeatFrequency.HOURLY:
        first = skip_days * 24 // step
        yield from (start + timedelta(hours=step * n) for n in count(first))
    elif rule.frequency == RepeatFrequency.DAILY:
        yield from (start + timedelta(days=step * n) for n in count(skip_days // step))
    elif rule.frequency == RepeatFrequency.WEEKDAYS:
        days = (start + timedelta(days=n) for n in count(skip_days))
        yield from (day for day in days if day.weekday() not in _WEEKEND)
    elif rule.frequency == RepeatFrequency.WEEKLY:
        monday = start - timedelta(days=start.weekday())
        for week in count(skip_days // 7 // step):
            for weekday in rule.weekdays or [start.weekday()]:
                day = monday + timedelta(days=7 * step * week + weekday)
                if day >= start:
                    yield day
    else:
        months = step * (12 if rule.frequency == RepeatFrequency.YEARLY else 1)
        yield from (_add_months(start, months * n) for n in count(0))


def next_occurrence(
    anchor: datetime, rule: RepeatRule, after: datetime, *, tz: Optional[tzinfo] = None
) -> Optional[datetime]:
    """
    The first occurrence later than `after`, or None when the series is over.
    Uses the clock on the wall, so "every day at 9" stays 9 o'clock. `tz` defaults to the computer's own zone.
    """
    start = anchor.astimezone(tz).replace(tzinfo=None)
    skip_days = max(0, (after - anchor).days - 1)
    for step, local in enumerate(_local_times(start, rule, skip_days)):
        moment = (local.replace(tzinfo=tz) if tz else local.astimezone()).astimezone(timezone.utc)
        if step > _MAX_STEPS or (rule.until and moment > rule.until):
            return None
        if moment > after:
            return moment
    return None
