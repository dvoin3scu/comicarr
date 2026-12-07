#  Copyright (C) 2026 Comicarr contributors
#
#  This file is part of Comicarr.
#
#  Comicarr is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.

"""Fork routes for the release calendar. HTTP and auth only.

- ``GET /api/calendar?start=&end=``: JSON, ``X-Api-Key`` header, like the
  ``/api/v3/calendar`` of the *arr apps.
- ``GET /feed/calendar/comicarr.ics?apikey=``: the same items as iCal, key in
  the query string because calendar clients only take a URL. Uvicorn's access
  log already redacts ``apikey=`` (``core/access_log.py``).
"""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response

from comicarr.app.core.context import AppContext, get_context
from comicarr.app.core.security import api_key_header, require_api_key
from comicarr.app.release_calendar import ics, service

router = APIRouter(tags=["calendar"])


def require_feed_key(
    apikey: str | None = Query(None),
    header_key: str | None = Depends(api_key_header),
    ctx: AppContext = Depends(get_context),
):
    """The full API key, from ``?apikey=`` or ``X-Api-Key``, compared in constant time."""
    given = apikey or header_key
    expected = getattr(ctx.config, "API_KEY", None) if ctx.config else None
    if not given:
        raise HTTPException(status_code=401, detail="API key required")
    if not expected or not hmac.compare_digest(str(given), str(expected)):
        raise HTTPException(status_code=401, detail="Invalid API key")


def _items(start, end, include_downloaded):
    window = service.resolve_window(start, end)
    return service.releases(window, include_downloaded=include_downloaded)


@router.get("/api/calendar", dependencies=[Depends(require_api_key("full"))])
def get_calendar(
    start: str | None = Query(None, description="First day, YYYY-MM-DD (default: yesterday)"),
    end: str | None = Query(None, description="Last day, YYYY-MM-DD (default: start + 29 days)"),
    includeDownloaded: bool = Query(True),
):
    """Releases of library series between ``start`` and ``end``, inclusive."""
    try:
        return _items(start, end, includeDownloaded)
    except service.CalendarError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})


@router.get("/feed/calendar/comicarr.ics", dependencies=[Depends(require_feed_key)])
def get_calendar_feed(
    request: Request,
    start: str | None = Query(None),
    end: str | None = Query(None),
    includeDownloaded: bool = Query(True),
):
    """The same releases as an iCal feed, for calendar apps and dashboards."""
    try:
        items = _items(start, end, includeDownloaded)
    except service.CalendarError as e:
        return Response(status_code=400, content=str(e), media_type="text/plain")
    base = str(request.base_url)

    def link(item):
        return base + "library/" + item["comicId"] if item.get("comicId") else None

    return Response(
        content=ics.render(items, link=link),
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'inline; filename="comicarr.ics"', "Cache-Control": "no-store"},
    )
