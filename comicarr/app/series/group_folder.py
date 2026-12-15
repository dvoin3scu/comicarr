#  Copyright (C) 2026 Comicarr contributors
#
#  This file is part of Comicarr.
#
#  Comicarr is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.

"""Group folders: the collected editions of one story under one folder (fork).

ComicVine catalogues each trade paperback of a story as its own Series
("Blade of the Immortal: Blood of a Thousand", "...: Cry of the Worm"), and
Comicarr gives each Series its own folder. ``GROUP_FOLDER_FORMAT`` places the
members of a series group (``series_group``) side by side inside one group
folder, under the library root the Series already lives in::

    $Publisher/[$GroupYear] $Group $Type/[$Year] $Subtitle
    Dark Horse/[1996] Blade of the Immortal TPB/[1996] Blood of a Thousand

Nothing moves on its own: the operator moves members from the series page, or
asks for it when adding a Series. A group worked out from the name alone
("Batman: Year One" would join "Batman") must be confirmed first, which records
it as the operator's choice. The group's own Series (the single issues) never
moves. Each member keeps its own folder, so the "one folder per Series" rule of
``location.validate_series_folder`` still holds.

``$GroupYear`` and the group's edition type are saved the first time a group
folder is used, in ``series_group_folders.json`` next to the database, so a
member added later never opens a second group folder. In every part of the
format but the last, ``$Type`` is the group's type, not the member's: ComicVine
gives single-book editions mixed types (TPB, One-Shot, none), and one group
folder per type would split the group.
"""

import json
import os
import re
import tempfile
import threading
import time
from types import SimpleNamespace

from sqlalchemy import select

from comicarr.app.common import series_kind
from comicarr.app.common.strings import filesafe
from comicarr.app.core import db, logger, runtime
from comicarr.app.core.tables import comics
from comicarr.app.series import location as series_location
from comicarr.app.series import queries as series_queries
from comicarr.app.series import series_group

DEFAULT_FORMAT = "$Publisher/[$GroupYear] $Group $GroupType/[$Year] $Subtitle"
FILE_NAME = "series_group_folders.json"

STATUS_MOVE = "move"
STATUS_IN_PLACE = "in_place"
STATUS_NOT_ELIGIBLE = "not_eligible"

# Sources a group folder may use without asking: the operator's own choice, or
# the Series ComicVine says the edition collects.
CONFIRMED_SOURCES = frozenset({series_group.SOURCE_CHOSEN, series_group.SOURCE_COLLECTS})

# Longest first, so "$GroupYear" is not read as "$Group" + "Year".
TOKENS = ("$GroupYear", "$GroupType", "$Group", "$Publisher", "$Subtitle", "$Series", "$Year", "$Type")

DEFAULT_GROUP_TYPE = "TPB"
GROUP_TYPES = {"tpb": "TPB", "hc": "HC", "gn": "GN", "omnibus": "Omnibus"}

_lock = threading.Lock()
_pending = {}
_PENDING_TTL = 6 * 60 * 60


class GroupFolderError(ValueError):
    def __init__(self, message, *, status=400):
        super().__init__(message)
        self.detail = message
        self.status = status


# ---------------------------------------------------------------------------
# Settings and the saved group years
# ---------------------------------------------------------------------------


def folder_format():
    """The format, or None when group folders are switched off (an empty setting)."""
    config = getattr(runtime.current(), "config", None)
    value = getattr(config, "GROUP_FOLDER_FORMAT", DEFAULT_FORMAT)
    if value is None:
        value = DEFAULT_FORMAT
    value = str(value).strip().replace("\\", "/")
    return value or None


def _store_path():
    base = getattr(runtime.current(), "data_dir", None)
    return os.path.join(base, FILE_NAME) if base else None


def load_years():
    """``{group key: {"group": name, "year": "1996"}}``."""
    path = _store_path()
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as e:
        logger.warn("[GROUP-FOLDER] Ignoring unreadable %s: %s" % (path, e))
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(key): value for key, value in raw.items() if isinstance(value, dict) and _clean_year(value.get("year"))}


def _write_years(years):
    path = _store_path()
    if not path:
        raise RuntimeError("Comicarr has no data folder to save the group year in.")
    handle, temp = tempfile.mkstemp(prefix=".series_group_folders.", suffix=".json", dir=os.path.dirname(path))
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(years, out, indent=2, sort_keys=True, ensure_ascii=False)
        os.replace(temp, path)
    except Exception:
        if os.path.exists(temp):
            os.unlink(temp)
        raise


def _clean_year(value):
    value = str(value or "").strip()
    return value if re.fullmatch(r"\d{4}", value) else None


def _key(group):
    return (series_group.clean_group(group) or "").casefold()


def _clean_type(value):
    value = re.sub(r"\s+", " ", str(value or "")).strip()
    if not value or value.lower() in ("none", "print", "one-shot", "one shot"):
        return None
    return GROUP_TYPES.get(value.lower(), value if len(value) <= 20 else None)


def save_year(group, year, group_type=None):
    """Record the year (and optionally the type) of a group folder; a None year forgets both."""
    key = _key(group)
    if not key:
        raise GroupFolderError("Name a group.")
    if year is not None and not _clean_year(year):
        raise GroupFolderError("The year must have four digits, such as 1996.")
    if group_type is not None and group_type != "" and not _clean_type(group_type):
        raise GroupFolderError("The type must be an edition type such as TPB, HC, GN or Omnibus.")
    with _lock:
        years = load_years()
        if year is None:
            years.pop(key, None)
        else:
            entry = {"group": series_group.clean_group(group), "year": _clean_year(year)}
            kept = _clean_type((years.get(key) or {}).get("type"))
            chosen = _clean_type(group_type) if group_type else kept
            if chosen:
                entry["type"] = chosen
            years[key] = entry
        _write_years(years)


def _remember(group, year, group_type):
    """Save the worked-out year and type the first time a group folder is used."""
    key = _key(group)
    if not key or not _clean_year(year):
        return
    with _lock:
        years = load_years()
        entry = years.get(key)
        if entry and _clean_type(entry.get("type")):
            return
        entry = entry or {"group": series_group.clean_group(group), "year": _clean_year(year)}
        if _clean_type(group_type):
            entry["type"] = _clean_type(group_type)
        years[key] = entry
        _write_years(years)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _text(value):
    if value is None:
        return ""
    value = str(value).strip()
    return "" if value.lower() == "none" else value


def _safe(value):
    value = _text(value)
    if not value:
        return ""
    value = filesafe(value)
    return re.sub(r"\s+", " ", value).strip().rstrip(".").strip()


def _book_type(row):
    for key in ("Corrected_Type", "Type"):
        value = _text(row.get(key))
        if value and value.lower() != "print":
            return value
    return ""


def subtitle(name, group):
    """What follows the group in a member's name: "Blood of a Thousand"."""
    name = series_group.clean_group(name) or ""
    group = series_group.clean_group(group) or ""
    if group and name.casefold().startswith(group.casefold()):
        rest = name[len(group) :].lstrip()
        if rest[:1] in (":", "-", "–", "—"):
            rest = rest[1:].strip()
            if rest:
                return rest
    return name


def render(fmt, values):
    """The relative folder for ``values``; each "/" is a subfolder. Empty parts are dropped.

    ``$Type`` is the group's type in the group folder parts (all but the last),
    so every member lands in the same group folder.
    """
    parts = []
    segments = fmt.split("/")
    for index, segment in enumerate(segments):
        out = segment
        if index < len(segments) - 1:
            out = out.replace("$Type", "$GroupType")
        for token in TOKENS:
            out = out.replace(token, values.get(token, ""))
        out = re.sub(r"\[\s*\]|\(\s*\)", "", out)
        out = re.sub(r"\s+", " ", out).strip()
        if out in ("", ".", ".."):
            continue
        parts.append(out)
    return "/".join(parts)


def _values(row, group, group_year, group_type=None):
    publisher = _safe(re.sub("!", "", _text(row.get("ComicPublisher"))))
    return {
        "$Publisher": publisher,
        "$Group": _safe(group),
        "$GroupYear": _clean_year(group_year) or "",
        "$GroupType": _safe(_clean_type(group_type) or ""),
        "$Series": _safe(row.get("ComicName")),
        "$Subtitle": _safe(subtitle(row.get("ComicName"), group)),
        "$Year": _clean_year(row.get("ComicYear")) or "",
        "$Type": _safe(_book_type(row)),
    }


def _root_of(location, config):
    if not location:
        return None
    owners = [
        root for root in series_location.placement_roots(config) if series_location._strictly_under(location, root)
    ]
    if not owners:
        return None
    return max(owners, key=lambda root: len(series_location._real(root)))


# ---------------------------------------------------------------------------
# The library view of groups
# ---------------------------------------------------------------------------


def _library_rows():
    return [
        dict(row)
        for row in db.select_all(
            select(
                comics.c.ComicID,
                comics.c.ComicName,
                comics.c.ComicYear,
                comics.c.ComicPublisher,
                comics.c.Type,
                comics.c.Corrected_Type,
                comics.c.Collects,
                comics.c.ComicLocation,
                comics.c.ContentType,
                comics.c.ContentKindSetBy,
            )
        )
    ]


class _Library:
    """One read of the library: rows, their groups and the saved years."""

    def __init__(self):
        self.rows = _library_rows()
        self.by_id = {str(row["ComicID"]): row for row in self.rows}
        self.groups = series_group.resolve_all(rows=self.rows)
        self.years = load_years()

    def group_of(self, comic_id):
        return self.groups.get(str(comic_id), (None, None))

    def members(self, group):
        key = _key(group)
        found = []
        for row in self.rows:
            value, _source = self.group_of(row["ComicID"])
            if value and _key(value) == key and _key(row.get("ComicName")) != key:
                found.append(row)
        return found

    def group_year(self, group):
        """``(year, source)``: saved, else the group's own Series, else its oldest member."""
        key = _key(group)
        saved = self.years.get(key)
        if saved:
            return saved["year"], "saved"
        own = [
            _clean_year(row.get("ComicYear"))
            for row in self.rows
            if _key(row.get("ComicName")) == key and _clean_year(row.get("ComicYear"))
        ]
        if own:
            return min(own), "series"
        members = [_clean_year(row.get("ComicYear")) for row in self.members(group)]
        members = [year for year in members if year]
        if members:
            return min(members), "members"
        return None, None

    def group_type(self, group):
        """``(type, source)``: saved, else the members' most common edition type, else TPB."""
        saved = _clean_type((self.years.get(_key(group)) or {}).get("type"))
        if saved:
            return saved, "saved"
        counts = {}
        for row in self.members(group):
            value = _clean_type(_book_type(row))
            if value:
                counts[value] = counts.get(value, 0) + 1
        if counts:
            return max(sorted(counts), key=lambda value: counts[value]), "members"
        return DEFAULT_GROUP_TYPE, "default"


def provider_manga(row):
    """A Series from MangaDex or MyAnimeList: chapters, not collected editions, so no group folder.

    A ComicVine series catalogued as manga (a licensed manga's volumes) does
    get one: what counts is where its metadata comes from, not its content kind.
    """
    return series_kind.provider_of(row) in series_kind.MANGA_PROVIDERS


def content_kind(row):
    return "manga" if series_kind.is_manga(row) else "comic"


def _plan_row(library, row, config, fmt):
    comic_id = str(row["ComicID"])
    group, source = library.group_of(comic_id)
    current = row.get("ComicLocation")
    plan = {
        "comic_id": comic_id,
        "name": row.get("ComicName"),
        "year": row.get("ComicYear"),
        "type": _book_type(row) or None,
        "group": group,
        "source": source,
        "needs_confirmation": False,
        "current": current,
        "target": None,
        "status": STATUS_NOT_ELIGIBLE,
        "reason": None,
    }
    if not fmt:
        plan["reason"] = "Group folders are off: the group folder format is empty."
    elif provider_manga(row):
        plan["reason"] = "MangaDex and MyAnimeList series use the manga folder format."
    elif not group:
        plan["reason"] = "This series has no group."
    elif _key(group) == _key(row.get("ComicName")):
        plan["reason"] = "This is the group's own series; it keeps its folder."
    else:
        root = _root_of(current, config)
        if not root:
            plan["reason"] = "Its folder is not inside a library root."
        else:
            group_year, _ = library.group_year(group)
            group_type, _ = library.group_type(group)
            relative = render(fmt, _values(row, group, group_year, group_type))
            if not relative:
                plan["reason"] = "The group folder format gives an empty folder."
            else:
                target = os.path.normpath(os.path.join(root, *relative.split("/")))
                plan["target"] = target
                plan["needs_confirmation"] = source not in CONFIRMED_SOURCES
                same = current and series_location._real(current) == series_location._real(target)
                plan["status"] = STATUS_IN_PLACE if same else STATUS_MOVE
    return plan


def group_view(comic_id):
    """This Series' group folder plan and every member of its group."""
    config = runtime.current().config
    library = _Library()
    row = library.by_id.get(str(comic_id))
    if row is None:
        raise GroupFolderError("Series %s is not in the library." % comic_id, status=404)
    fmt = folder_format()
    group, source = library.group_of(comic_id)
    year, year_source = library.group_year(group) if group else (None, None)
    group_type, type_source = library.group_type(group) if group else (None, None)
    members = [_plan_row(library, member, config, fmt) for member in library.members(group)] if group else []
    members.sort(key=lambda plan: (plan["year"] or "", plan["name"] or ""))
    plan = _plan_row(library, row, config, fmt)
    container = None
    for candidate in [plan, *members]:
        if candidate["target"]:
            container = os.path.dirname(candidate["target"])
            break
    return {
        "enabled": bool(fmt),
        # True only for MangaDex/MyAnimeList series, which have no group folder.
        "manga": provider_manga(row),
        "content_type": content_kind(row),
        # The group the "Add collected editions" search looks for.
        "search_group": group
        or group_from_name(row.get("ComicName"))
        or series_group.clean_group(row.get("ComicName")),
        "format": fmt,
        "group": group,
        "source": source,
        "group_year": year,
        "group_year_source": year_source,
        "group_type": group_type,
        "group_type_source": type_source,
        "container": container,
        "series": plan,
        "members": members,
        "to_move": sum(1 for member in members if member["status"] == STATUS_MOVE),
    }


# ---------------------------------------------------------------------------
# Moving members into the group folder
# ---------------------------------------------------------------------------


def _move_one(ctx, plan):
    previous = plan["current"]
    result = series_location.change_series_location(ctx, plan["comic_id"], plan["target"], move_files=True)
    if result.get("success") and previous and series_location._real(previous) != series_location._real(plan["target"]):
        parent = os.path.dirname(previous)
        series_location._remove_if_empty(previous)
        if not series_location._overlaps(parent, plan["target"]):
            series_location._remove_if_empty(parent)
    return result


def move_to_group_folder(ctx, comic_id, comic_ids=None, *, confirm=False):
    """Move the given members of this Series' group (default: this Series) into the group folder.

    ``confirm`` records a group worked out from the name as the operator's
    choice; without it those members are skipped. Returns one result per Series.
    """
    view = group_view(comic_id)
    if not view["enabled"]:
        raise GroupFolderError("Group folders are off: set a group folder format in Settings.")
    if not view["group"]:
        raise GroupFolderError("This series has no group.")
    plans = {plan["comic_id"]: plan for plan in [view["series"], *view["members"]]}
    wanted = [str(comic_id)] if comic_ids is None else [str(i) for i in comic_ids]
    unknown = [i for i in wanted if i not in plans]
    if unknown:
        raise GroupFolderError("Not in the group %s: %s." % (view["group"], ", ".join(unknown)))

    if view["group_year"]:
        _remember(view["group"], view["group_year"], view["group_type"])

    results = []
    for member_id in wanted:
        plan = plans[member_id]
        entry = {"comic_id": member_id, "name": plan["name"], "target": plan["target"]}
        if plan["status"] == STATUS_NOT_ELIGIBLE:
            results.append({**entry, "status": "skipped", "reason": plan["reason"]})
            continue
        if plan["status"] == STATUS_IN_PLACE:
            results.append({**entry, "status": "in_place"})
            continue
        if plan["needs_confirmation"]:
            if not confirm:
                results.append({**entry, "status": "skipped", "reason": "Confirm the group first."})
                continue
            series_group.set_choice(member_id, view["group"])
        try:
            moved = _move_one(ctx, plan)
        except series_location.SeriesLocationError as e:
            results.append({**entry, "status": "error", "reason": e.detail})
            continue
        if moved.get("success"):
            results.append({**entry, "status": "moved", "files_moved": moved.get("files_moved", 0)})
        else:
            results.append({**entry, "status": "error", "reason": moved.get("error") or "The move stopped part way."})
    return {
        "group": view["group"],
        "moved": sum(1 for r in results if r["status"] == "moved"),
        "errors": sum(1 for r in results if r["status"] == "error"),
        "results": results,
    }


# ---------------------------------------------------------------------------
# Adding a Series straight into its group folder
# ---------------------------------------------------------------------------


def _bare_id(comic_id):
    comic_id = str(comic_id or "").strip()
    return comic_id[5:] if comic_id.startswith("4050-") else comic_id


def group_from_name(name):
    """The group a collected edition's name gives: the part before its colon."""
    name = series_group.clean_group(name) or ""
    if ":" not in name:
        return None
    prefix = series_group.clean_group(name.split(":", 1)[0])
    if prefix and len(prefix) >= 2 and prefix.casefold() != name.casefold():
        return prefix
    return None


def add_preview(*, name, publisher=None, year=None, root=None, group=None, library=None):
    """Where a Series not added yet would go: its group, the group year and the folder.

    The group folder uses the group's saved or most common type, so the folder
    shown is the one the Series gets once added.
    """
    fmt = folder_format()
    group = series_group.clean_group(group) or group_from_name(name)
    if not fmt or not group:
        return {"enabled": bool(fmt), "group": group, "group_year": None, "folder": None, "members": 0}
    library = library or _Library()
    members = library.members(group)
    group_year, year_source = library.group_year(group)
    if not group_year:
        group_year, year_source = _clean_year(year), "this series"
    group_type, _ = library.group_type(group)
    row = {"ComicName": name, "ComicPublisher": publisher, "ComicYear": year, "Type": group_type}
    config = runtime.current().config
    root = series_location.matching_placement_root(root, config) if root else None
    root = root or series_location.matching_placement_root(getattr(config, "DESTINATION_DIR", None), config)
    relative = render(fmt, _values(row, group, group_year, group_type))
    folder = os.path.normpath(os.path.join(root, *relative.split("/"))) if root and relative else None
    return {
        "enabled": True,
        "group": group,
        "group_year": group_year,
        "group_year_source": year_source,
        "folder": folder,
        "members": len(members),
    }


def request_on_add(comic_id, group, content_type=None):
    """Remember that the Series being added goes into ``group``'s folder once it is added.

    ``content_type="manga"`` also catalogues it as manga, after the move, so the
    chosen group folder stays its folder.
    """
    group = series_group.clean_group(group)
    comic_id = _bare_id(comic_id)
    if not comic_id or not group:
        raise GroupFolderError("Give the series and its group.")
    if not folder_format():
        raise GroupFolderError("Group folders are off: set a group folder format in Settings.")
    now = time.time()
    with _lock:
        for key in [key for key, value in _pending.items() if now - value["at"] > _PENDING_TTL]:
            _pending.pop(key, None)
        _pending[comic_id] = {"group": group, "content_type": content_type, "at": now}
    return {"comic_id": comic_id, "group": group}


def cancel_on_add(comic_id):
    """Forget a group folder request (the add was refused)."""
    with _lock:
        _pending.pop(_bare_id(comic_id), None)


def place_added_series(item, *, attempts=6, wait=5.0):
    """Called by the add queue after each add: moves a Series asked for on add into its group folder."""
    comic_id = _bare_id((item or {}).get("comicid"))
    with _lock:
        request = _pending.pop(comic_id, None)
    if not request:
        return None
    try:
        series = series_queries.get_series_location(comic_id)
        if not series:
            logger.warn("[GROUP-FOLDER] %s was not added, so it cannot go into a group folder" % comic_id)
            return None
        series_group.set_choice(comic_id, request["group"])
        ctx = SimpleNamespace(config=runtime.current().config)
        view = group_view(comic_id)
        plan = view["series"]
        result = None
        if plan["status"] != STATUS_MOVE:
            logger.info("[GROUP-FOLDER] %s stays where it is: %s" % (comic_id, plan["reason"] or "already in place"))
        else:
            if view["group_year"]:
                _remember(view["group"], view["group_year"], view["group_type"])
            for attempt in range(1, attempts + 1):
                try:
                    result = _move_one(ctx, plan)
                    break
                except series_location.SeriesLocationError as e:
                    if e.status == 409 and attempt < attempts:
                        time.sleep(wait)
                        continue
                    raise
        if request.get("content_type") == "manga" and view["content_type"] != "manga":
            from comicarr.app.series import service as series_service

            series_service.update_content_kind(ctx, comic_id, "manga")
        return result
    except Exception as e:
        logger.warn("[GROUP-FOLDER] Added %s, but could not move it into its group folder: %s" % (comic_id, e))
    return None
