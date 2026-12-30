#  Copyright (C) 2026 Comicarr contributors
#
#  This file is part of Comicarr.
#
#  Comicarr is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.

"""Fork: a ComicVine manga's volume files belong to its issue rows."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from comicarr.app.core import db
from comicarr.app.core.tables import comics
from comicarr.app.manga import volume_ledger, volumes
from comicarr.app.manga.acquisition import search_plan_for_series
from comicarr.app.manga.parse import parse_in_series_context
from comicarr.app.manga.rescan import rescan_manga_series
from comicarr.app.metadata.tagging import manga_volume_for_issue
from comicarr.app.series import file_actions
from comicarr.app.series import queries as series_queries
from comicarr.app.series import service as series_service
from tests.unit.test_fork_file_actions import library  # noqa: F401

CV = "108130"
MD = "md-0001"
NAME = "Mars Chronicle"


def _series(comic_id=CV, mode="auto", kind="manga", **extra):
    return {
        "ComicID": comic_id,
        "ComicName": NAME,
        "ContentType": kind,
        "ContentKindSetBy": "operator",
        "BareNumberMode": mode,
        **extra,
    }


def _cv_rows(count, status="Skipped"):
    return [{"IssueID": "cv-%d" % n, "Issue_Number": str(n), "Status": status} for n in range(1, count + 1)]


def _stored(library, rows, comic_id=CV, mode="auto", kind="manga"):  # noqa: F811
    folder = library.root / NAME
    folder.mkdir(exist_ok=True)
    row = _series(comic_id, mode, kind, ComicYear="2018", ComicLocation=str(folder), Status="Active", Have=0)
    db.upsert("comics", {k: v for k, v in row.items() if k != "ComicID"}, {"ComicID": comic_id})
    for issue in rows:
        values = {k: v for k, v in issue.items() if k != "IssueID"}
        db.upsert("issues", {"ComicID": comic_id, **values}, {"IssueID": issue["IssueID"]})
    return folder


def _comic(comic_id=CV):
    return db.select_one(comics.select().where(comics.c.ComicID == comic_id))


def _rows(comic_id=CV):
    rows = db.raw_select_all("SELECT * FROM issues WHERE ComicID=?", [comic_id])
    return {row["Issue_Number"]: row for row in rows}


def _parse(filename, series, rows):
    parsed = parse_in_series_context(filename, series=series, filenames=[filename], series_name=NAME, issues=rows)
    return (parsed["volume_number"], parsed["chapter_number"]) if parsed else None


@pytest.mark.parametrize(
    "filename, expected",
    [
        ("Mars Chronicle #001.cbz", (1, None)),
        ("Mars Chronicle 001.cbz", (1, None)),
        ("Mars Chronicle v001.cbz", (1, None)),
        ("Mars Chronicle #001 (2018) (Digital).cbz", (1, None)),
        ("Mars Chronicle Vol. 1.cbz", (1, None)),
        ("001.cbz", (1, None)),
        ("#001.cbz", (1, None)),
        ("Mars Chronicle #001.5.cbz", (1.5, None)),
        ("Mars Chronicle c012.cbz", (None, 12.0)),
        ("Mars Chronicle Chapter 12.cbz", (None, 12.0)),
        ("chapter 12.cbz", (None, 12.0)),
        ("001.txt", None),
        ("cover.jpg", None),
    ],
)
def test_a_bare_number_is_a_volume_when_the_source_lists_no_chapters(filename, expected):
    assert _parse(filename, _series(), _cv_rows(11)) == expected


@pytest.mark.parametrize(
    "filename, expected",
    [
        ("Mars Chronicle #001.cbz", (None, 1.0)),
        ("001.cbz", (None, 1.0)),
        ("Mars Chronicle v001.cbz", (1, None)),
        ("Mars Chronicle Vol. 1.cbz", (1, None)),
    ],
)
def test_bare_numbers_set_to_chapters_wins(filename, expected):
    assert _parse(filename, _series(mode="chapters"), _cv_rows(11)) == expected


def test_only_a_comicvine_manga_without_chapters_is_a_volume_ledger():
    chapters = [{"IssueID": "x", "Issue_Number": "1", "ChapterNumber": "1"}]
    assert volume_ledger.applies(_series(), _cv_rows(2))
    assert not volume_ledger.applies(_series(), [])
    assert not volume_ledger.applies(_series(), chapters)
    assert not volume_ledger.applies(_series(kind="comic"), _cv_rows(2))
    assert not volume_ledger.applies(_series(kind="magazine"), _cv_rows(2))
    assert not volume_ledger.applies(_series(MD), _cv_rows(2))
    assert not volume_ledger.applies(_series("mal-1"), _cv_rows(2))
    assert not volume_ledger.applies(None, _cv_rows(2))


def test_upstream_handles_a_comicvine_manga_monitored_by_volumes():
    # Upstream 0.67 (#1687) searches, imports and rescans these by volume itself.
    volumes = _series(MonitorMode="volumes")
    assert not volume_ledger.applies(volumes, _cv_rows(2))
    assert volume_ledger.shows_rows(volumes, _cv_rows(2))
    assert volume_ledger.applies(_series(MonitorMode="blended"), _cv_rows(2))
    assert volume_ledger.applies(_series(MonitorMode="chapters"), _cv_rows(2))


def test_a_rescan_marks_the_volume_rows_and_keeps_one_list(library):  # noqa: F811
    folder = _stored(library, _cv_rows(11))
    for n in range(1, 10):
        (folder / ("%s #%03d.cbz" % (NAME, n))).write_text("volume %d" % n)

    assert rescan_manga_series(_comic()) == 9

    rows = _rows()
    assert (rows["1"]["Status"], rows["1"]["Location"]) == ("Downloaded", "Mars Chronicle #001.cbz")
    assert rows["1"]["ComicSize"] == "8"
    assert rows["10"]["Status"] == rows["11"]["Status"] == "Skipped"
    assert _comic()["Have"] == 9
    assert volumes.volume_rows(CV) == []
    assert rescan_manga_series(_comic()) == 0


def test_a_chapter_file_is_not_the_volume_with_its_number(library):  # noqa: F811
    folder = _stored(library, _cv_rows(12))
    (folder / "Mars Chronicle c012.cbz").write_text("chapter")

    assert rescan_manga_series(_comic()) == 0
    assert _rows()["12"]["Status"] == "Skipped"


def test_a_renamed_copy_wins_over_the_old_name_and_a_gone_file_is_repointed(library):  # noqa: F811
    folder = _stored(library, _cv_rows(2))
    (folder / "Mars Chronicle #001.cbz").write_text("old")
    (folder / "Mars Chronicle v001.cbz").write_text("new")
    rescan_manga_series(_comic())
    assert _rows()["1"]["Location"] == "Mars Chronicle v001.cbz"

    (folder / "Mars Chronicle v001.cbz").unlink()
    rescan_manga_series(_comic())
    assert _rows()["1"]["Location"] == "Mars Chronicle #001.cbz"


def test_chapter_rows_take_chapter_files(library):  # noqa: F811
    library.config.MANGA_FILE_FORMAT = "$Series v$Volume c$Chapter"
    folder = _stored(library, _cv_rows(3), mode="chapters")
    (folder / "Mars Chronicle #002.cbz").write_text("chapter")

    assert rescan_manga_series(_comic()) == 1
    assert _rows()["2"]["Status"] == "Downloaded"
    assert manga_volume_for_issue("cv-2") is None
    assert [item["proposed"] for item in file_actions.rename_plan(CV)["items"]] == ["Mars Chronicle c002.cbz"]
    assert series_service.get_comic_detail(SimpleNamespace(config=library.config), CV)["manga"]["ledger"] == "chapters"


def test_rename_gives_v_names_and_lists_each_file_once(library):  # noqa: F811
    folder = _stored(library, _cv_rows(2))
    (folder / "Mars Chronicle #001.cbz").write_text("one")
    rescan_manga_series(_comic())
    # What 0.66.0-manga.2 left behind for the same file.
    volumes.record_volume(CV, "1", volumes.DOWNLOADED, location="Mars Chronicle #001.cbz")

    assert [row["table"] for row in series_queries.get_series_holdings(CV)] == ["issues"]
    result = file_actions.rename_files(CV)

    assert [item["to"] for item in result["files"]] == ["Mars Chronicle v001.cbz"]
    assert _rows()["1"]["Location"] == "Mars Chronicle v001.cbz"
    assert manga_volume_for_issue("cv-1") == "1"
    rescan_manga_series(_comic())
    assert _comic()["Have"] == 1


def test_the_series_page_has_one_list_and_keeps_the_old_records(library):  # noqa: F811
    _stored(library, _cv_rows(17, "Downloaded") + _cv_rows(19)[17:])
    for n in range(1, 18):
        volumes.record_volume(CV, str(n), volumes.DOWNLOADED, location="x v%03d.cbz" % n)

    detail = series_service.get_comic_detail(SimpleNamespace(config=library.config), CV)

    assert detail["manga"]["ledger"] == "volumes"
    assert detail["manga"]["volumes"] == []
    assert detail["summary"]["total"] == 19
    assert detail["manga"]["progress"]["volumesTotal"] == 19
    assert volumes.recount_have(CV) == 17
    assert len(volumes.volume_rows(CV)) == 17


def test_only_wanted_volumes_are_searched_under_their_own_row():
    rows = _cv_rows(5)
    for row, status in zip(rows, ["Downloaded", "Snatched", "Skipped", "Wanted", "Archived"], strict=True):
        row["Status"] = status
    # The old list has a gap at 2 and 3, which used to be searched.
    recorded = [{"VolumeNumber": n, "Status": "Downloaded"} for n in ("1", "5")]

    assert search_plan_for_series(_series(), rows, recorded) == [{"kind": "volume", "id": "cv-4", "number": "4"}]
    assert search_plan_for_series(_series(mode="chapters"), rows, recorded) == []


def test_the_manga_search_grabs_for_the_row(library):  # noqa: F811
    from comicarr.app.search import rss_feeds

    rows = _cv_rows(2, "Downloaded")
    rows.append({"IssueID": "cv-3", "Issue_Number": "3", "Status": "Wanted"})
    _stored(library, rows)
    with (
        patch.object(rss_feeds, "series_has_rss_match", return_value=True),
        patch("comicarr.app.search.engine.search_init") as search,
    ):
        rss_feeds.mangaCheck()

    assert search.call_count == 1
    assert search.call_args.args[7] == "cv-3"
    assert search.call_args.kwargs["volume_number"] == "3"
    assert search.call_args.kwargs["chapter_number"] is None


@pytest.mark.parametrize(
    "filename, placed, number",
    [
        ("Mars Chronicle v10 (2025) (Digital).cbz", "Mars Chronicle v010.cbz", "10"),
        ("Mars Chronicle c010.cbz", "Mars Chronicle c010.cbz", None),
    ],
)
def test_a_download_lands_on_its_volume_row(library, tmp_path, filename, placed, number):  # noqa: F811
    from tests.fakes.pipeline import comic_archive
    from tests.unit.test_manga_postprocessor import _make_pp, _process_manga

    config = library.config
    config.FILE_OPTS = "copy"
    config.ENABLE_META = config.CBR2CBZ_ONLY = False
    config.IGNORE_SEARCH_WORDS = []
    config.MANGA_DESTINATION_DIR = str(library.root)
    folder = _stored(library, _cv_rows(11, "Wanted"))
    download = tmp_path / "download"
    download.mkdir()
    (download / filename).write_bytes(comic_archive())
    run, _messages = _make_pp(nzb_name=filename, nzb_folder=str(download), comicid=CV)

    with (
        patch("comicarr.app.downloads.postprocess_match.get_manga_destination", return_value=str(library.root)),
        patch("comicarr.app.downloads.journal.record_transition", return_value=True),
    ):
        _process_manga(run)

    assert [path.name for path in folder.iterdir()] == [placed]
    downloaded = {n: row["Location"] for n, row in _rows().items() if row["Status"] == "Downloaded"}
    assert downloaded == ({number: placed} if number else {})
    assert volumes.volume_rows(CV) == []
    assert _comic()["Have"] == len(downloaded)


def test_a_mangadex_series_is_untouched(library):  # noqa: F811
    """Volumes stay in manga_volumes; bare numbers follow the folder heuristic."""
    rows = [
        {
            "IssueID": "%s-ch%d" % (MD, n),
            "Issue_Number": str(n),
            "ChapterNumber": str(n),
            "VolumeNumber": "1",
            "Status": "Skipped",
        }
        for n in range(1, 5)
    ]
    folder = _stored(library, rows, comic_id=MD)
    (folder / "Mars Chronicle v001.cbz").write_text("volume")
    (folder / "Mars Chronicle #003.cbz").write_text("chapter")

    rescan_manga_series(_comic(MD))

    assert [row["VolumeNumber"] for row in volumes.volume_rows(MD)] == ["1"]
    stored = _rows(MD)
    assert (stored["3"]["Status"], stored["3"]["Location"]) == ("Downloaded", "Mars Chronicle #003.cbz")
    assert stored["1"]["Status"] == "Skipped"
    detail = series_service.get_comic_detail(SimpleNamespace(config=library.config), MD)
    assert "ledger" not in detail["manga"]
    assert [volume["number"] for volume in detail["manga"]["volumes"]] == ["1"]
    assert {row["table"] for row in series_queries.get_series_holdings(MD)} == {"issues", "manga_volumes"}


def test_a_comic_series_has_no_manga_block(library):  # noqa: F811
    _stored(library, _cv_rows(2), kind="comic")
    detail = series_service.get_comic_detail(SimpleNamespace(config=library.config), CV)
    assert detail["manga"] is None
