#  Copyright (C) 2026 Comicarr contributors
#
#  This file is part of Comicarr.
#
#  Comicarr is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.

"""Upcoming and recent releases of library series, for a date window.

Reuses the queries behind Releases on the dashboard: the weekly pull list
first, then each monitored series' own store dates for whatever the pull list
does not carry (weeks it has not published yet, manga). Read only.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass

from comicarr.app.storyarcs import queries as arc_queries
from comicarr.app.storyarcs.service import get_current_week

DEFAULT_DAYS_BEFORE = 1
DEFAULT_DAYS_AFTER = 28
MAX_SPAN_DAYS = 400


class CalendarError(ValueError):
    """A window the calendar cannot serve; the message is safe to show."""


@dataclass(frozen=True)
class Window:
    start: datetime.date
    end: datetime.date


def resolve_window(start=None, end=None, today=None) -> Window:
    """Parse ``YYYY-MM-DD`` bounds, filling missing ones with the default window."""
    today = today or datetime.date.today()
    start_date = _parse_date(start, "start") if start else today - datetime.timedelta(days=DEFAULT_DAYS_BEFORE)
    end_date = (
        _parse_date(end, "end")
        if end
        else start_date + datetime.timedelta(days=DEFAULT_DAYS_BEFORE + DEFAULT_DAYS_AFTER)
    )
    if end_date < start_date:
        raise CalendarError("end must not be before start")
    if (end_date - start_date).days > MAX_SPAN_DAYS:
        raise CalendarError("the window may span at most %d days" % MAX_SPAN_DAYS)
    return Window(start_date, end_date)


def releases(window: Window, include_downloaded: bool = True) -> list[dict]:
    """Releases in ``window``, sorted by date then series, one per issue."""
    pull_rows = [
        row for week, year in week_keys(window) for row in arc_queries.get_upcoming(week, year, include_downloaded)
    ]
    library_rows = arc_queries.get_library_releases(
        window.start.isoformat(), window.end.isoformat(), include_downloaded
    )
    items = [shape(row, "pull") for row in pull_rows] + [shape(row, "library") for row in library_rows]
    items = [item for item in dedupe(items) if item["releaseDate"] and _within(item["releaseDate"], window)]
    return sorted(items, key=lambda item: (item["releaseDate"], item["seriesTitle"].lower(), item["issueNumber"]))


def week_keys(window: Window) -> list[tuple[str, str]]:
    """The pull list's ``(week, year)`` keys for every week touching ``window``."""
    sunday = window.start - datetime.timedelta(days=(window.start.weekday() + 1) % 7)
    keys = []
    while sunday <= window.end:
        key = get_current_week(today=sunday)
        if key not in keys:
            keys.append(key)
        sunday += datetime.timedelta(days=7)
    return keys


def shape(row, source: str) -> dict:
    """One calendar item from a pull-list or library row."""
    row = dict(row)
    status = str(row.get("Status") or "")
    return {
        "id": _text(row.get("IssueID")),
        "comicId": _text(row.get("ComicID")),
        "seriesTitle": _text(row.get("DisplayComicName") or row.get("ComicName")),
        "issueNumber": _text(row.get("IssueNumber")),
        "releaseDate": _iso_date(row.get("IssueDate")),
        "status": status,
        "hasFile": status.lower() in ("downloaded", "archived"),
        "publisher": _text(row.get("Publisher")) or None,
        "contentType": _text(row.get("ContentType")) or "comic",
        "source": source,
    }


def dedupe(items: list[dict]) -> list[dict]:
    """First item wins per issue id and per (series, number), as on the dashboard."""
    seen_ids, seen_numbers, kept = set(), set(), []
    for item in items:
        number = (item["comicId"], item["issueNumber"])
        if (item["id"] and item["id"] in seen_ids) or number in seen_numbers:
            continue
        if item["id"]:
            seen_ids.add(item["id"])
        seen_numbers.add(number)
        kept.append(item)
    return kept


def _within(iso: str, window: Window) -> bool:
    return window.start.isoformat() <= iso <= window.end.isoformat()


def _parse_date(value, name):
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except ValueError as e:
        raise CalendarError("%s must be a date as YYYY-MM-DD" % name) from e


def _iso_date(value):
    try:
        return datetime.date.fromisoformat(str(value or "")[:10]).isoformat()
    except ValueError:
        return None


def _text(value):
    return "" if value is None else str(value).strip()
