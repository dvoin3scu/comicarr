#  Copyright (C) 2026 Comicarr contributors
#
#  This file is part of Comicarr.
#
#  Comicarr is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.

"""Fork: a ComicVine manga's issue rows are its ledger.

ComicVine has no chapters. It lists a licensed manga's books as the series'
issues, so ``Issue_Number`` 7 is volume 7 and ``ChapterNumber`` is never
written. The manga code is built for MangaDex, where issue rows are chapters
and volume files live in ``manga_volumes`` (ADR-0004). On a ComicVine manga
that left every volume file off its own row: ``Series #001.cbz`` read as a
chapter no row has, and ``Series v001.cbz`` was filed in a second volume list
beside the one ComicVine already gives.

For these series only, a volume file belongs to the issue row with its number.
``BareNumberMode`` decides what a number means: ``chapters`` makes the rows
chapters, anything else makes them volumes. Rows already in ``manga_volumes``
are left in place and not shown. MangaDex and MyAnimeList series, and comics,
never get past :func:`shows_rows`.
"""

import os
import re

from comicarr.app.common import series_kind
from comicarr.app.manga.bare_numbers import normalize_mode
from comicarr.app.manga.ledger import normalize_volume_number

VOLUMES = "volumes"
CHAPTERS = "chapters"

_NUMBER_ONLY = re.compile(r"^#?\s*(\d+(?:\.\d+)?)$")
# "Series Vol. 3" and "Series Chapter 3" reach the parser's bare-number pattern
# with the word left on the series name. The word settles what the number is.
_VOLUME_WORD = re.compile(r"(?:^|[\s_\-])vol(?:ume)?\.?$", re.IGNORECASE)
_CHAPTER_WORD = re.compile(r"(?:^|[\s_\-])ch(?:ap(?:ter)?)?\.?$", re.IGNORECASE)


def _is_comicvine_manga(series):
    return bool(
        series
        and series_kind.is_manga(series)
        and series_kind.provider_of(series) is series_kind.SeriesProvider.COMICVINE
    )


def shows_rows(series, issues):
    """Is this a ComicVine manga whose source lists books and no chapters?

    The series page then lists the issue rows as the volumes (one Volumes tab).
    """
    return bool(
        issues and _is_comicvine_manga(series) and all(row.get("ChapterNumber") in (None, "") for row in issues)
    )


def applies(series, issues):
    """Does the fork read, search and mark this series' files itself?

    Upstream handles ComicVine manga monitored by Volumes since 0.67
    (``acquisition.comicvine_volume_series``, #1687): search by volume, and a
    download or rescan marks the issue row. The fork keeps the other monitor
    modes, where upstream still treats the rows as chapters.
    """
    from comicarr.app.manga.acquisition import comicvine_volume_series

    return shows_rows(series, issues) and not comicvine_volume_series(series)


def reading(series):
    """What the rows of such a series are: ``volumes`` or ``chapters``."""
    return CHAPTERS if normalize_mode((series or {}).get("BareNumberMode")) == CHAPTERS else VOLUMES


def rows_are_chapters(series):
    """Did the operator say this ComicVine manga is numbered by chapter?"""
    return _is_comicvine_manga(series) and reading(series) == CHAPTERS


def parse_file(filename, series, series_name=None):
    """Parse one file of such a series; ``v``/``c`` prefixes always win."""
    from comicarr.app.manga.manga_parser import VALID_EXTENSIONS, parse_manga_filename, strip_trailing_tags

    name = series_name or (series or {}).get("ComicName")
    as_chapter = parse_manga_filename(filename, series_name=name, bare_number_mode=CHAPTERS)
    as_volume = parse_manga_filename(filename, series_name=name, bare_number_mode=VOLUMES)
    mode = reading(series)

    stem, ext = os.path.splitext(os.path.basename(filename))
    stem = stem.strip()
    only = _NUMBER_ONLY.match(stem) or _NUMBER_ONLY.match(strip_trailing_tags(stem))
    if only:
        if ext.lower() not in VALID_EXTENSIONS:
            return None
        number = float(only.group(1))
        parsed = {"series_name": name, "group": None, "quality": None}
    elif (
        as_chapter
        and as_volume
        and as_chapter.get("chapter_number") is not None
        and as_volume.get("chapter_number") is None
    ):
        # The two readings differ only for a bare number. The chapter one keeps
        # the fraction, which the volume one truncates (1.5 -> 1).
        number = as_chapter["chapter_number"]
        parsed = as_chapter
        prefix = str(as_chapter.get("series_name") or "").strip()
        if prefix.casefold() != str(name or "").strip().casefold():
            if _VOLUME_WORD.search(prefix):
                mode = VOLUMES
            elif _CHAPTER_WORD.search(prefix):
                mode = CHAPTERS
    else:
        return as_volume

    if mode == CHAPTERS:
        return {**parsed, "chapter_number": number, "volume_number": None}
    volume = int(number) if float(number).is_integer() else number
    return {**parsed, "chapter_number": None, "volume_number": volume}


def row_number(row):
    """The volume or chapter number a ledger row stands for."""
    number = normalize_volume_number(row.get("VolumeNumber"))
    return number if number is not None else normalize_volume_number(row.get("Issue_Number"))


def row_for(series, issues, parsed):
    """The issue row a parsed file belongs to, or None."""
    if not parsed:
        return None
    chapter, volume = parsed.get("chapter_number"), parsed.get("volume_number")
    if reading(series) == CHAPTERS:
        number = normalize_volume_number(chapter)
    else:
        # A chapter file is not volume N, whatever its number.
        number = normalize_volume_number(volume) if chapter in (None, "") else None
    if number is None:
        return None
    return next((row for row in issues or () if row_number(row) == number), None)


def mark_files(series, issues, files, *, directory=None):
    """Mark the row of each parsed file Downloaded. Returns how many changed."""
    from comicarr.app.core import db, logger
    from comicarr.app.manga import volumes as manga_volumes
    from comicarr.app.manga.rescan import _can_repoint_downloaded_location

    count = 0
    # A name in the old "#001" form comes last, so a renamed copy wins the row.
    for filepath, parsed in sorted(files, key=lambda item: "#" in os.path.basename(item[0])):
        row = row_for(series, issues, parsed)
        filename = os.path.basename(filepath)
        if row is None:
            logger.fdebug("[MANGA-RESCAN] No ComicVine row for %s" % filename)
            continue
        values = {"Location": filename}
        if row.get("Status") == "Downloaded":
            if os.path.basename(row.get("Location") or "") == filename or not _can_repoint_downloaded_location(
                directory, row.get("Location"), filepath
            ):
                continue
        else:
            values["Status"] = "Downloaded"
            count += 1
        try:
            values["ComicSize"] = str(os.path.getsize(filepath))
        except OSError as e:
            logger.fdebug("[MANGA-RESCAN] Could not read the size of %s: %s" % (filename, e))
        db.upsert("issues", values, {"IssueID": row["IssueID"]})
        row.update(values)
        logger.fdebug("[MANGA-RESCAN] %s is %s %s" % (filename, reading(series)[:-1], row_number(row)))
    manga_volumes.recount_have((series or {}).get("ComicID"))
    return count


def mark_series_files(comic_id, issues, files, *, directory=None):
    """:func:`mark_files` for a ComicID, or None when the series is not one of these."""
    from sqlalchemy import select

    from comicarr.app.core import db
    from comicarr.app.core.tables import comics

    if series_kind.provider_of(comic_id) is not series_kind.SeriesProvider.COMICVINE:
        return None
    series = db.select_one(select(comics).where(comics.c.ComicID == comic_id))
    if not applies(series, issues):
        return None
    return mark_files(series, issues, files, directory=directory)


def search_targets(series, issues):
    """The Wanted volumes, each carrying its own row id.

    The grab is then recorded on that row, so a volume that is Snatched,
    Downloaded or Skipped is never a target. Chapter rows are left to the
    ordinary Wanted search, as they always were.
    """
    if reading(series) == CHAPTERS:
        return []
    return [
        {"kind": "volume", "id": row["IssueID"], "number": row_number(row)}
        for row in issues
        if row.get("Status") == "Wanted" and row_number(row) is not None
    ]


def series_view(series, projected_issues):
    """The series page's ``manga`` block: the rows are the list, so no second one."""
    kind = reading(series)
    owned = sum(1 for row in projected_issues if row.get("owned"))
    progress = {
        "volumesTotal": len(projected_issues) if kind == VOLUMES else 0,
        "volumesOwned": owned if kind == VOLUMES else 0,
        "volumesEstimated": 0,
        "chaptersOwned": owned if kind == CHAPTERS else 0,
        "chaptersGap": 0,
        "segments": [],
    }
    return {"ledger": kind, "volumes": [], "progress": progress}
