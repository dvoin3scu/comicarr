#  Copyright (C) 2026 Comicarr contributors
#
#  This file is part of Comicarr.
#
#  Comicarr is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.

"""Fork: the release calendar (JSON API and iCal feed)."""

import datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from comicarr.app.core import db, runtime
from comicarr.app.core.context import get_context
from comicarr.app.core.db import get_engine, shutdown_engine
from comicarr.app.core.tables import metadata
from comicarr.app.release_calendar import ics, router, service

KEY = "a" * 32
TODAY = datetime.date(2026, 12, 7)  # a Monday


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime.current(), "data_dir", str(tmp_path))
    monkeypatch.setattr(runtime.current(), "config", SimpleNamespace(ANNUALS_ON=False))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    shutdown_engine()
    metadata.create_all(get_engine())
    yield tmp_path
    shutdown_engine()


def _series(comic_id, name, content_type="comic", publisher="Image"):
    db.upsert(
        "comics",
        {"ComicName": name, "ComicSortName": name, "ComicPublisher": publisher, "ContentType": content_type},
        {"ComicID": comic_id},
    )


def _issue(issue_id, comic_id, number, release, status="Wanted"):
    db.upsert(
        "issues",
        {"ComicID": comic_id, "Issue_Number": number, "ReleaseDate": release, "Status": status},
        {"IssueID": issue_id},
    )


def _pull(comic_id, issue_id, comic, number, shipdate, status="Wanted"):
    week, year = service.get_current_week(today=datetime.date.fromisoformat(shipdate))
    db.upsert(
        "weekly",
        {"COMIC": comic, "ISSUE": number, "SHIPDATE": shipdate, "STATUS": status, "weeknumber": week, "year": year},
        {"ComicID": comic_id, "IssueID": issue_id},
    )


def _window(start, end):
    return service.Window(datetime.date.fromisoformat(start), datetime.date.fromisoformat(end))


# -- window ------------------------------------------------------------------


def test_the_default_window_runs_from_yesterday_for_four_weeks():
    window = service.resolve_window(today=TODAY)
    assert (window.start.isoformat(), window.end.isoformat()) == ("2026-12-06", "2027-01-04")


def test_a_start_alone_gets_the_default_length():
    window = service.resolve_window(start="2027-01-01", today=TODAY)
    assert window.end.isoformat() == "2027-01-30"


@pytest.mark.parametrize(
    "start,end",
    [("2026-12-10", "2026-12-01"), ("nope", None), ("2026-01-01", "2027-12-31")],
)
def test_bad_windows_are_refused(start, end):
    with pytest.raises(service.CalendarError):
        service.resolve_window(start, end, today=TODAY)


def test_every_week_touching_the_window_is_asked_once():
    keys = service.week_keys(_window("2026-12-30", "2027-01-12"))
    assert keys == [("52", "2026"), ("01", "2027"), ("02", "2027")]


# -- releases ----------------------------------------------------------------


def test_library_and_pull_list_releases_are_merged_without_duplicates(library):
    _series("100", "Die")
    _series("200", "Chainsaw Man", content_type="manga", publisher="Viz")
    _issue("1001", "100", "21", "2026-12-09")
    _issue("1002", "100", "22", "2027-01-13")  # outside the window
    _issue("2001", "200", "190", "2026-12-08", status="Downloaded")
    _pull("100", "1001", "DIE", "21", "2026-12-09")

    items = service.releases(_window("2026-12-06", "2026-12-31"))

    assert [(i["seriesTitle"], i["issueNumber"], i["releaseDate"]) for i in items] == [
        ("Chainsaw Man", "190", "2026-12-08"),
        ("Die", "21", "2026-12-09"),
    ]
    die = items[1]
    assert die["source"] == "pull" and die["id"] == "1001" and die["comicId"] == "100"
    assert items[0]["contentType"] == "manga" and items[0]["hasFile"] is True


def test_downloaded_issues_can_be_left_out(library):
    _series("200", "Chainsaw Man", content_type="manga")
    _issue("2001", "200", "190", "2026-12-08", status="Downloaded")
    assert service.releases(_window("2026-12-06", "2026-12-31"), include_downloaded=False) == []


def test_skipped_issues_stay_off_the_calendar(library):
    _series("100", "Die")
    _issue("1001", "100", "21", "2026-12-09", status="Skipped")
    assert service.releases(_window("2026-12-06", "2026-12-31")) == []


# -- ics ---------------------------------------------------------------------

ITEM = {
    "id": "1001",
    "comicId": "100",
    "seriesTitle": "Die, Vol. 2; Split",
    "issueNumber": "21",
    "releaseDate": "2026-12-09",
    "status": "Wanted",
    "publisher": "Image",
    "contentType": "comic",
}
NOW = datetime.datetime(2026, 12, 7, 12, 0, tzinfo=datetime.timezone.utc)


def test_an_issue_becomes_an_all_day_event_with_a_stable_uid():
    text = ics.render([ITEM], now=NOW, link=lambda item: "http://cmcr:8090/library/100")
    assert text.startswith("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n")
    assert text.endswith("END:VCALENDAR\r\n")
    assert "UID:issue-1001@comicarr\r\n" in text
    assert "DTSTART;VALUE=DATE:20261209\r\nDTEND;VALUE=DATE:20261210\r\n" in text
    assert "SUMMARY:Die\\, Vol. 2\\; Split #21\r\n" in text
    assert "DTSTAMP:20261207T120000Z\r\n" in text
    assert "URL:http://cmcr:8090/library/100\r\n" in text


def test_a_pull_list_row_without_an_issue_id_still_gets_a_uid():
    assert ics.uid({"id": "", "comicId": "100", "issueNumber": "21.1"}) == "issue-100-21.1@comicarr"


def test_long_lines_fold_at_75_octets_without_splitting_characters():
    line = "SUMMARY:" + "ã" * 80
    folded = ics.fold(line)
    parts = folded.split("\r\n ")
    assert all(len(part.encode("utf-8")) <= 75 for part in parts)
    assert "".join(parts) == line


def test_text_is_escaped():
    assert ics.escape("a\\b;c,d\ne") == "a\\\\b\\;c\\,d\\ne"


# -- routes ------------------------------------------------------------------


@pytest.fixture
def client(library):
    app = FastAPI()
    app.include_router(router.router)
    app.dependency_overrides[get_context] = lambda: SimpleNamespace(config=SimpleNamespace(API_KEY=KEY), sse_key=None)
    _series("100", "Die")
    _issue("1001", "100", "21", (datetime.date.today() + datetime.timedelta(days=2)).isoformat())
    return TestClient(app)


def test_the_json_calendar_needs_the_api_key_header(client):
    assert client.get("/api/calendar").status_code == 401
    assert client.get("/api/calendar", headers={"X-Api-Key": "wrong"}).status_code == 401
    response = client.get("/api/calendar", headers={"X-Api-Key": KEY})
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == ["1001"]


def test_the_json_calendar_reports_a_bad_window(client):
    response = client.get("/api/calendar?start=2026-12-10&end=2026-12-01", headers={"X-Api-Key": KEY})
    assert response.status_code == 400


def test_the_ics_feed_takes_the_key_in_the_query_string(client):
    assert client.get("/feed/calendar/comicarr.ics").status_code == 401
    assert client.get("/feed/calendar/comicarr.ics?apikey=wrong").status_code == 401
    response = client.get("/feed/calendar/comicarr.ics?apikey=" + KEY)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/calendar")
    assert "SUMMARY:Die #21" in response.text
    assert "URL:http://testserver/library/100" in response.text
