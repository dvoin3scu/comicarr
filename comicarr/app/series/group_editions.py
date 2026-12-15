#  Copyright (C) 2026 Comicarr contributors
#
#  This file is part of Comicarr.
#
#  Comicarr is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.

"""Add a series group's collected editions in one go (fork).

ComicVine lists each trade paperback of a story as its own series and has no
link from a story to its editions, so the editions are found by name: a search
for the group ("Blade of the Immortal") returns "Blade of the Immortal: Blood
of a Thousand", "...: Cry of the Worm" and so on. Each result is checked:

- its name must be "<group>: <subtitle>" (or "<group> - <subtitle>");
- its publisher must be one the group already has, when it has one;
- it must not be in the library yet.

Only results passing all three start ticked; the operator picks the rest. The
chosen ones go on the ordinary add queue, one at a time, each asked to move
into the group folder once added (``group_folder.request_on_add``). Every
ComicVine request goes through the shared rate limiter, so a long list is
slow, never refused.
"""

from comicarr.app.core import logger, runtime
from comicarr.app.series import group_folder, series_group
from comicarr.app.series import location as series_location

PAGE_SIZE = 100
MAX_PAGES = 3
MAX_ADDS = 100

STATUS_SUGGESTED = "suggested"
STATUS_IN_LIBRARY = "in_library"
STATUS_OTHER_PUBLISHER = "other_publisher"
STATUS_OTHER_NAME = "other_name"
STATUS_SAME_NAME = "same_name"


class GroupEditionsError(group_folder.GroupFolderError):
    pass


def _key(value):
    return (series_group.clean_group(value) or "").casefold()


def group_for(comic_id):
    """The group to look for from this Series: its group, else the name before its colon, else its name."""
    view = group_folder.group_view(comic_id)
    if view["manga"]:
        raise GroupEditionsError("MangaDex and MyAnimeList series have no collected editions to add here.")
    if not view["enabled"]:
        raise GroupEditionsError("Group folders are off: set a group folder format in Settings.")
    group = view["search_group"]
    if not group:
        raise GroupEditionsError("This series has no name to search for.")
    return view, group


def _search(group):
    """ComicVine (or Metron, when it is the search provider) volume results for the group's name."""
    from comicarr.app.search import mb

    found, seen = [], set()
    for page in range(MAX_PAGES):
        result = mb.findComic(group, "series", None, limit=PAGE_SIZE, offset=page * PAGE_SIZE)
        if isinstance(result, dict):
            if result.get("error"):
                raise GroupEditionsError("The search failed: %s" % result["error"], status=502)
            rows = result.get("results") or []
            total = (result.get("pagination") or {}).get("total") or 0
        else:
            rows = list(result or [])
            total = len(rows)
        for row in rows:
            comic_id = str(row.get("comicid") or row.get("id") or "")
            if comic_id and comic_id not in seen:
                seen.add(comic_id)
                found.append(row)
        if len(rows) < PAGE_SIZE or (page + 1) * PAGE_SIZE >= int(total or 0):
            break
    return found


def _publishers(view, library):
    rows = [library.by_id.get(m["comic_id"]) for m in view["members"]]
    rows.append(library.by_id.get(view["series"]["comic_id"]))
    return {_key(row.get("ComicPublisher")) for row in rows if row and _key(row.get("ComicPublisher"))}


def _default_root(view, config):
    for plan in [*view["members"], view["series"]]:
        root = group_folder._root_of(plan.get("current"), config)
        if root:
            return root
    roots = series_location.placement_roots(config)
    return roots[0] if roots else None


def _in_library(row, library_ids):
    haveit = row.get("haveit")
    if haveit not in (None, "No", "no"):
        return True
    comic_id = str(row.get("comicid") or "")
    bare = comic_id[5:] if comic_id.startswith("4050-") else comic_id
    return bare in library_ids or comic_id in library_ids


def candidates(comic_id, root=None):
    """ComicVine series that look like editions of this Series' group, each with its status and folder."""
    view, group = group_for(comic_id)
    config = runtime.current().config
    library = group_folder._Library()
    publishers = _publishers(view, library)
    root = series_location.matching_placement_root(root, config) if root else None
    root = root or _default_root(view, config)

    results = []
    for row in _search(group):
        name = series_group.clean_group(row.get("name") or row.get("comicname")) or ""
        publisher = row.get("publisher")
        year = row.get("comicyear")
        entry = {
            "comic_id": str(row.get("comicid") or row.get("id")),
            "name": name,
            "year": year,
            "publisher": publisher,
            "issues": row.get("issues"),
            "type": row.get("type"),
            "status": STATUS_SUGGESTED,
            "folder": None,
        }
        if _key(name) == _key(group):
            entry["status"] = STATUS_SAME_NAME
        elif group_folder.subtitle(name, group) == name:
            entry["status"] = STATUS_OTHER_NAME
        elif _in_library(row, library.by_id):
            entry["status"] = STATUS_IN_LIBRARY
        elif publishers and _key(publisher) not in publishers:
            entry["status"] = STATUS_OTHER_PUBLISHER
        if entry["status"] in (STATUS_SUGGESTED, STATUS_OTHER_PUBLISHER):
            preview = group_folder.add_preview(
                name=name, publisher=publisher, year=year, root=root, group=group, library=library
            )
            entry["folder"] = preview["folder"]
        results.append(entry)

    order = {STATUS_SUGGESTED: 0, STATUS_OTHER_PUBLISHER: 1, STATUS_IN_LIBRARY: 2, STATUS_OTHER_NAME: 3}
    results.sort(key=lambda e: (order.get(e["status"], 4), str(e["year"] or ""), e["name"].casefold()))
    return {
        "group": group,
        "root": root,
        "roots": series_location.placement_roots(config),
        "publishers": sorted(publishers),
        "content_type": view["content_type"],
        "suggested": sum(1 for e in results if e["status"] == STATUS_SUGGESTED),
        "results": results,
    }


def add_editions(ctx, comic_id, comic_ids, root=None, content_type=None):
    """Queue the chosen editions, each asked to move into the group folder once added.

    ``content_type`` "manga" catalogues them as manga once added; None follows
    the Series the dialog was opened from.
    """
    from comicarr.app.search import service as search_service

    if not isinstance(comic_ids, list) or not comic_ids:
        raise GroupEditionsError("Choose at least one series.")
    if len(comic_ids) > MAX_ADDS:
        raise GroupEditionsError("Add at most %d series at a time." % MAX_ADDS)
    view, group = group_for(comic_id)
    if content_type is None:
        content_type = view["content_type"]
    if content_type not in ("comic", "manga"):
        raise GroupEditionsError("content_type must be comic or manga.")
    config = getattr(ctx, "config", None) or runtime.current().config
    chosen_root = series_location.matching_placement_root(root, config) if root else None
    if root and not chosen_root:
        raise GroupEditionsError("Choose one of the library roots.")

    queued, failed = [], []
    for edition_id in [str(i) for i in comic_ids]:
        try:
            group_folder.request_on_add(edition_id, group, content_type=content_type)
            result = search_service.add_comic(ctx, edition_id, root=chosen_root)
        except Exception as e:
            logger.warn("[GROUP-EDITIONS] Could not queue %s: %s" % (edition_id, e))
            result = {"success": False, "error": str(e)}
        if result.get("success"):
            queued.append(edition_id)
        else:
            group_folder.cancel_on_add(edition_id)
            failed.append({"comic_id": edition_id, "reason": result.get("error") or "Could not queue it."})
    logger.info("[GROUP-EDITIONS] Queued %d edition(s) of %s" % (len(queued), group))
    return {"group": group, "root": chosen_root, "content_type": content_type, "queued": queued, "failed": failed}
