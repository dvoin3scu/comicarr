#  Copyright (C) 2026 Comicarr contributors
#
#  This file is part of Comicarr.
#
#  Comicarr is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.

"""Render calendar items as an iCalendar (RFC 5545) document.

Pure and dependency free: all-day events, one per issue, with a stable UID so
subscribed calendars update events in place instead of duplicating them.
"""

from __future__ import annotations

import datetime
from collections.abc import Callable, Iterable

PRODID = "-//Comicarr//Release calendar//EN"
UID_DOMAIN = "comicarr"
_LINE_LIMIT = 75


def render(
    items: Iterable[dict],
    name: str = "Comicarr",
    now: datetime.datetime | None = None,
    link: Callable[[dict], str | None] | None = None,
) -> str:
    """The whole VCALENDAR, CRLF line endings, folded at 75 octets."""
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:" + PRODID,
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:" + escape(name),
    ]
    for item in items:
        lines.extend(event(item, stamp, link(item) if link else None))
    lines.append("END:VCALENDAR")
    return "".join(fold(line) + "\r\n" for line in lines)


def event(item: dict, stamp: str, url: str | None = None) -> list[str]:
    day = datetime.date.fromisoformat(item["releaseDate"])
    lines = [
        "BEGIN:VEVENT",
        "UID:" + uid(item),
        "DTSTAMP:" + stamp,
        "DTSTART;VALUE=DATE:" + day.strftime("%Y%m%d"),
        "DTEND;VALUE=DATE:" + (day + datetime.timedelta(days=1)).strftime("%Y%m%d"),
        "SUMMARY:" + escape(summary(item)),
        "DESCRIPTION:" + escape(description(item)),
        "TRANSP:TRANSPARENT",
        "CATEGORIES:" + escape(item.get("contentType") or "comic"),
    ]
    if url:
        lines.append("URL:" + url)
    lines.append("END:VEVENT")
    return lines


def uid(item: dict) -> str:
    key = item.get("id") or "%s-%s" % (item.get("comicId"), item.get("issueNumber"))
    return "issue-%s@%s" % (_safe_uid(key), UID_DOMAIN)


def summary(item: dict) -> str:
    number = item.get("issueNumber")
    return "%s #%s" % (item["seriesTitle"], number) if number else item["seriesTitle"]


def description(item: dict) -> str:
    parts = [item.get("status") or "", item.get("publisher") or ""]
    return " · ".join(part for part in parts if part)


def escape(text: str) -> str:
    """TEXT value escaping (RFC 5545 §3.3.11)."""
    return (
        str(text)
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def fold(line: str) -> str:
    """Fold a content line at 75 octets without splitting a UTF-8 character."""
    out, current, size = [], "", 0
    for char in line:
        width = len(char.encode("utf-8"))
        limit = _LINE_LIMIT if not out else _LINE_LIMIT - 1
        if size + width > limit:
            out.append(current)
            current, size = "", 0
        current += char
        size += width
    out.append(current)
    return "\r\n ".join(out)


def _safe_uid(value) -> str:
    return "".join(char if char.isalnum() or char in "-_." else "_" for char in str(value))
