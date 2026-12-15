#  Copyright (C) 2026 Comicarr contributors
#
#  This file is part of Comicarr.
#
#  Comicarr is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.

"""Fork routes: library-root folder choices, the ComicInfo series group and file renames.

Kept apart from ``series/router.py`` so the fork touches upstream routes as
little as possible.
"""

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from comicarr.app.core.context import AppContext, get_context
from comicarr.app.core.security import require_session
from comicarr.app.series import file_actions, group_editions, group_folder, series_group
from comicarr.app.series import location as series_locations
from comicarr.app.series import queries as series_queries

router = APIRouter(prefix="/api", tags=["series"])


@router.get("/series/{comic_id}/folder-options", dependencies=[Depends(require_session)])
def get_series_folder_options(comic_id: str, ctx: AppContext = Depends(get_context)):
    """The automatic folder and the same folder under each other library root."""
    try:
        return series_locations.folder_options(comic_id, getattr(ctx, "config", None))
    except series_locations.SeriesLocationError as e:
        return JSONResponse(status_code=e.status, content={"detail": e.detail})


@router.get("/library-roots", dependencies=[Depends(require_session)])
def get_library_roots(ctx: AppContext = Depends(get_context)):
    """Roots a new Series can be added under, with the automatic one for each kind."""
    config = getattr(ctx, "config", None)
    roots = series_locations.placement_roots(config)

    def default_for(*keys):
        for key in keys:
            match = series_locations.matching_placement_root(getattr(config, key, None), config)
            if match:
                return match
        return roots[0] if roots else None

    return {
        "roots": roots,
        "comic_default": default_for("DESTINATION_DIR"),
        "manga_default": default_for("MANGA_DESTINATION_DIR", "DESTINATION_DIR"),
    }


@router.get("/series/{comic_id}/series-group", dependencies=[Depends(require_session)])
def get_series_group(comic_id: str):
    """The group this Series' files are tagged with, and where it comes from."""
    if not series_queries.get_series_location(comic_id):
        return JSONResponse(status_code=404, content={"detail": "Series %s is not in the library." % comic_id})
    return series_group.resolve(comic_id)


@router.patch("/series/{comic_id}/series-group", dependencies=[Depends(require_session)])
def update_series_group(comic_id: str, request_body: dict = None):
    """Choose the group: a name, "" for no group, or null to work it out again."""
    if not isinstance(request_body, dict) or "value" not in request_body:
        return JSONResponse(
            status_code=400,
            content={"detail": 'Provide value: a group name, "" for no group, or null for automatic'},
        )
    value = request_body["value"]
    if value is not None and not isinstance(value, str):
        return JSONResponse(status_code=400, content={"detail": "value must be text or null"})
    if isinstance(value, str) and len(value) > 200:
        return JSONResponse(status_code=400, content={"detail": "value is longer than 200 characters"})
    if not series_queries.get_series_location(comic_id):
        return JSONResponse(status_code=404, content={"detail": "Series %s is not in the library." % comic_id})
    series_group.set_choice(comic_id, value)
    return series_group.resolve(comic_id)


def _issue_ids(request_body):
    """None for the whole Series, else the list of IssueIDs; raises ValueError."""
    issue_ids = (request_body or {}).get("issue_ids")
    if issue_ids is None:
        return None
    if not isinstance(issue_ids, list) or not issue_ids or not all(isinstance(i, (str, int)) for i in issue_ids):
        raise ValueError("issue_ids must be a non-empty list of issue IDs.")
    return [str(i) for i in issue_ids]


def _file_action(action, comic_id, request_body):
    try:
        return action(comic_id, _issue_ids(request_body))
    except series_locations.SeriesLocationError as e:
        return JSONResponse(status_code=e.status, content={"detail": e.detail})
    except file_actions.FileActionError as e:
        return JSONResponse(status_code=e.status, content={"detail": str(e)})
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})


@router.post("/series/{comic_id}/rename-preview", dependencies=[Depends(require_session)])
def preview_series_rename(comic_id: str, request_body: dict = None):
    """Each file's current name and the name its naming format gives it."""
    return _file_action(
        lambda cid, ids: file_actions.public_plan(file_actions.rename_plan(cid, ids)), comic_id, request_body
    )


@router.post("/series/{comic_id}/rename", dependencies=[Depends(require_session)])
def rename_series_files(comic_id: str, request_body: dict = None):
    """Rename the Series' files (or the given issues') to the naming format."""
    return _file_action(file_actions.rename_files, comic_id, request_body)


# ---------------------------------------------------------------------------
# Group folders: the collected editions of a group side by side in one folder.
# ---------------------------------------------------------------------------


def _group_folder_call(action):
    try:
        return action()
    except group_folder.GroupFolderError as e:
        return JSONResponse(status_code=e.status, content={"detail": e.detail})
    except series_locations.SeriesLocationError as e:
        return JSONResponse(status_code=e.status, content={"detail": e.detail})


@router.get("/series/{comic_id}/group-folder", dependencies=[Depends(require_session)])
def get_group_folder(comic_id: str):
    """This series' group folder, and where each member of its group is and would go."""
    return _group_folder_call(lambda: group_folder.group_view(comic_id))


@router.post("/series/{comic_id}/group-folder", dependencies=[Depends(require_session)])
def move_to_group_folder(comic_id: str, request_body: dict = None, ctx: AppContext = Depends(get_context)):
    """Move members of this series' group into the group folder.

    Body: ``comic_ids`` (default: this series) and ``confirm`` (record a group
    worked out from the name as chosen, so those members can move).
    """
    body = request_body if isinstance(request_body, dict) else {}
    comic_ids = body.get("comic_ids")
    if comic_ids is not None and (
        not isinstance(comic_ids, list) or not comic_ids or not all(isinstance(i, (str, int)) for i in comic_ids)
    ):
        return JSONResponse(status_code=400, content={"detail": "comic_ids must be a non-empty list of series IDs."})
    confirm = body.get("confirm") is True
    return _group_folder_call(lambda: group_folder.move_to_group_folder(ctx, comic_id, comic_ids, confirm=confirm))


@router.put("/series-groups/year", dependencies=[Depends(require_session)])
def set_group_year(request_body: dict = None):
    """Set a group folder's year (``year``: four digits) and type (``type``, optional), or year null to work both out again."""
    body = request_body if isinstance(request_body, dict) else {}
    group = body.get("group")
    year = body.get("year")
    group_type = body.get("type")
    if group_type is not None and not isinstance(group_type, str):
        return JSONResponse(status_code=400, content={"detail": "type must be text."})
    if not isinstance(group, str) or not group.strip():
        return JSONResponse(status_code=400, content={"detail": "Name the group."})
    if year is not None and not isinstance(year, (str, int)):
        return JSONResponse(status_code=400, content={"detail": "year must be four digits or null."})

    def save():
        group_folder.save_year(group, None if year is None else str(year), group_type)
        return {"group": group.strip(), "year": None if year is None else str(year), "type": group_type}

    return _group_folder_call(save)


@router.post("/group-folder/preview", dependencies=[Depends(require_session)])
def preview_group_folder(request_body: dict = None):
    """Where a series not added yet would go in its group folder (``name``, ``publisher``, ``year``, ``root``)."""
    body = request_body if isinstance(request_body, dict) else {}
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        return JSONResponse(status_code=400, content={"detail": "Give the series name."})

    def text(key):
        value = body.get(key)
        return str(value) if isinstance(value, (str, int)) and str(value).strip() else None

    return _group_folder_call(
        lambda: group_folder.add_preview(
            name=name, publisher=text("publisher"), year=text("year"), root=text("root"), group=text("group")
        )
    )


@router.post("/group-folder/on-add", dependencies=[Depends(require_session)])
def group_folder_on_add(request_body: dict = None):
    """Ask for a series being added (``comic_id``) to go into ``group``'s folder once it is added."""
    body = request_body if isinstance(request_body, dict) else {}
    comic_id, group = body.get("comic_id"), body.get("group")
    if not isinstance(comic_id, (str, int)) or not isinstance(group, str):
        return JSONResponse(status_code=400, content={"detail": "Give comic_id and group."})
    return _group_folder_call(lambda: group_folder.request_on_add(str(comic_id), group))


@router.post("/series/{comic_id}/group-editions/search", dependencies=[Depends(require_session)])
def search_group_editions(comic_id: str, request_body: dict = None):
    """ComicVine series that look like collected editions of this series' group (``root`` optional)."""
    body = request_body if isinstance(request_body, dict) else {}
    root = body.get("root") if isinstance(body.get("root"), str) else None
    return _group_folder_call(lambda: group_editions.candidates(comic_id, root=root))


@router.post("/series/{comic_id}/group-editions/add", dependencies=[Depends(require_session)])
def add_group_editions(comic_id: str, request_body: dict = None, ctx: AppContext = Depends(get_context)):
    """Queue the chosen editions (``comic_ids``) under ``root``, each going into the group folder once added.

    ``content_type`` ("comic" or "manga") catalogues them once added; omitted, it follows this series.
    """
    body = request_body if isinstance(request_body, dict) else {}
    comic_ids = body.get("comic_ids")
    if not isinstance(comic_ids, list) or not comic_ids or not all(isinstance(i, (str, int)) for i in comic_ids):
        return JSONResponse(status_code=400, content={"detail": "comic_ids must be a non-empty list of series IDs."})
    root = body.get("root") if isinstance(body.get("root"), str) else None
    content_type = body.get("content_type")
    if content_type is not None and content_type not in ("comic", "manga"):
        return JSONResponse(status_code=400, content={"detail": "content_type must be comic or manga."})
    return _group_folder_call(
        lambda: group_editions.add_editions(ctx, comic_id, comic_ids, root=root, content_type=content_type)
    )
