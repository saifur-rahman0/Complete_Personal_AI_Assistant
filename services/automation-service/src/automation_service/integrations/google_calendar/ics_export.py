"""RFC 5545 iCalendar (.ics) feed generator for zero-OAuth calendar subscription."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Iterable

from contracts.timeline.models import CalendarEventItem


def _escape(value: str) -> str:
    return (
        (value or "")
        .replace("\\", "\\\\")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")
    )


def _fold_line(line: str, limit: int = 75) -> str:
    """Fold a content line at <=75 UTF-8 octets per RFC 5545 Section 3.1."""
    raw = line.encode("utf-8")
    if len(raw) <= limit:
        return line
    out: list[str] = []
    start = 0
    first = True
    while start < len(raw):
        chunk_len = limit if first else limit - 1
        end = min(len(raw), start + chunk_len)
        while end < len(raw) and (raw[end] & 0xC0) == 0x80:
            end -= 1
        seg = raw[start:end].decode("utf-8")
        out.append(seg if first else f" {seg}")
        start = end
        first = False
    return "\r\n".join(out)


def _fmt_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _fmt_date(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%d")


def build_ics_feed(events: Iterable[CalendarEventItem], *, calendar_name: str = "AI Workforce") -> str:
    """Builds a standards-compliant RFC 5545 VCALENDAR string from unified calendar events."""
    now_stamp = _fmt_utc(datetime.now(timezone.utc))
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//AI Workforce//Unified Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_escape(calendar_name)}",
        "X-WR-TIMEZONE:UTC",
    ]
    for ev in events:
        uid = f"{ev.source.value}:{ev.source_id}@ai-workforce.local"
        lines.append("BEGIN:VEVENT")
        lines.append(f"UID:{_escape(uid)}")
        lines.append(f"DTSTAMP:{now_stamp}")
        if ev.all_day:
            s_day = ev.start_at.astimezone(timezone.utc).date()
            e_day = ev.end_at.astimezone(timezone.utc).date() if ev.end_at else s_day
            # RFC 5545: VALUE=DATE DTEND is exclusive (+1 day)
            lines.append(f"DTSTART;VALUE=DATE:{s_day.strftime('%Y%m%d')}")
            lines.append(f"DTEND;VALUE=DATE:{(e_day + timedelta(days=1)).strftime('%Y%m%d')}")
        else:
            lines.append(f"DTSTART:{_fmt_utc(ev.start_at)}")
            end_dt = ev.end_at or (ev.start_at + timedelta(hours=1))
            lines.append(f"DTEND:{_fmt_utc(end_dt)}")
        lines.append(f"SUMMARY:{_escape(ev.title)}")
        if ev.subtitle:
            lines.append(f"DESCRIPTION:{_escape(ev.subtitle)}")
        lines.append(f"CATEGORIES:{_escape(ev.source.value)}")
        lines.append("STATUS:CONFIRMED")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold_line(ln) for ln in lines) + "\r\n"
