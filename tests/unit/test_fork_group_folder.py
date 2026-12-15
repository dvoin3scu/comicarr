#  Copyright (C) 2026 Comicarr contributors
#
#  This file is part of Comicarr.
#
#  Comicarr is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.

"""Fork: collected editions of a series group side by side in one group folder."""

import json
import os
import queue
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from comicarr.app.core import db, runtime
from comicarr.app.core.db import get_engine, shutdown_engine
from comicarr.app.core.tables import metadata
from comicarr.app.series import add_workers, fork_router, group_folder, series_group
from comicarr.app.series import location as series_location

MAIN = "9069"
BLOOD = "40287"
WORM = "40288"
YEAR_ONE = "500"
BATMAN = "501"


@pytest.fixture
def library(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    comics_root = tmp_path / "comics"
    collected_root = tmp_path / "comics-collected"
    manga_root = tmp_path / "manga"
    for root in (comics_root, collected_root, manga_root):
        root.mkdir()
    config = SimpleNamespace(
        DESTINATION_DIR=str(comics_root),
        MANGA_DESTINATION_DIR=str(manga_root),
        MAGAZINE_DESTINATION_DIR=None,
        COMIC_DIR=None,
        MANGA_DIR=None,
        MULTIPLE_DEST_DIRS=None,
        NEWCOM_DIR=None,
        ADDITIONAL_LIBRARY_ROOTS=str(collected_root),
        FOLDER_FORMAT="$Publisher/[$Year] $Series $Type",
        GROUP_FOLDER_FORMAT=group_folder.DEFAULT_FORMAT,
        REPLACE_SPACES=False,
        FORMAT_BOOKTYPE=True,
        ANNUALS_ON=False,
        CREATE_FOLDERS=False,
    )
    monkeypatch.setattr(runtime.current(), "data_dir", str(data_dir))
    monkeypatch.setattr(runtime.current(), "config", config)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    shutdown_engine()
    metadata.create_all(get_engine())
    monkeypatch.setattr("comicarr.app.series.rescan.rescan_series", lambda comic_id, **kwargs: None)
    yield SimpleNamespace(
        ctx=SimpleNamespace(config=config),
        config=config,
        data=data_dir,
        comics=comics_root,
        collected=collected_root,
    )
    shutdown_engine()


@pytest.fixture(autouse=True)
def _no_pending_requests():
    group_folder._pending.clear()
    yield
    group_folder._pending.clear()


def _series(comic_id, name, year, location, *, booktype="TPB", publisher="Dark Horse", collects=None, **extra):
    db.upsert(
        "comics",
        {
            "ComicName": name,
            "ComicYear": year,
            "ComicPublisher": publisher,
            "Type": booktype,
            "Status": "Active",
            "ComicLocation": str(location) if location else None,
            "Collects": json.dumps(collects) if collects is not None else None,
            **extra,
        },
        {"ComicID": comic_id},
    )


def _with_file(comic_id, folder, filename, issue_id):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / filename).write_bytes(b"cbz")
    db.upsert(
        "issues",
        {"ComicID": comic_id, "Issue_Number": "1", "Status": "Downloaded", "Location": filename},
        {"IssueID": issue_id},
    )


def _blade(library, *, collects=True):
    main = library.comics / "Dark Horse" / "[1996] Blade of the Immortal"
    blood = library.collected / "Dark Horse" / "[1996] Blade of the Immortal Blood of a Thousand TPB"
    worm = library.collected / "Dark Horse" / "[1997] Blade of the Immortal Cry of the Worm TPB"
    link = [{"comicid": MAIN, "series": "Blade of the Immortal"}] if collects else None
    _series(MAIN, "Blade of the Immortal", "1996", main, booktype="Print")
    _series(BLOOD, "Blade of the Immortal: Blood of a Thousand", "1996", blood, collects=link)
    _series(WORM, "Blade of the Immortal: Cry of the Worm", "1997", worm, collects=link)
    _with_file(BLOOD, blood, "Blade of the Immortal Blood of a Thousand #001.cbz", "b1")
    _with_file(WORM, worm, "Blade of the Immortal Cry of the Worm #001.cbz", "w1")
    return SimpleNamespace(main=main, blood=blood, worm=worm)


def _container(library):
    return library.collected / "Dark Horse" / "[1996] Blade of the Immortal TPB"


# --- rendering ---------------------------------------------------------------


def test_the_subtitle_is_what_follows_the_group():
    assert group_folder.subtitle("Blade of the Immortal: Blood of a Thousand", "Blade of the Immortal") == (
        "Blood of a Thousand"
    )
    assert group_folder.subtitle("Lone Wolf - Book 2", "Lone Wolf") == "Book 2"
    assert group_folder.subtitle("Something Else", "Blade of the Immortal") == "Something Else"


def test_render_drops_empty_tokens_and_brackets():
    values = {"$Publisher": "Dark Horse", "$GroupYear": "", "$Group": "Die", "$Type": "", "$Year": "2020"}
    assert group_folder.render("$Publisher/[$GroupYear] $Group $Type/[$Year] $Subtitle", values) == (
        "Dark Horse/Die/[2020]"
    )


def test_an_empty_format_turns_group_folders_off(library):
    library.config.GROUP_FOLDER_FORMAT = ""
    _blade(library)
    view = group_folder.group_view(BLOOD)
    assert view["enabled"] is False
    assert view["series"]["status"] == group_folder.STATUS_NOT_ELIGIBLE


# --- the plan ----------------------------------------------------------------


def test_members_go_side_by_side_in_one_group_folder(library):
    _blade(library)
    view = group_folder.group_view(BLOOD)

    assert view["group"] == "Blade of the Immortal"
    assert view["group_year"] == "1996"
    assert view["group_year_source"] == "series"
    assert view["container"] == str(_container(library))
    targets = {m["comic_id"]: m["target"] for m in view["members"]}
    assert targets == {
        BLOOD: str(_container(library) / "[1996] Blood of a Thousand"),
        WORM: str(_container(library) / "[1997] Cry of the Worm"),
    }
    assert view["to_move"] == 2
    assert all(not m["needs_confirmation"] for m in view["members"])


def test_the_groups_own_series_keeps_its_folder(library):
    _blade(library)
    view = group_folder.group_view(MAIN)
    assert view["series"]["status"] == group_folder.STATUS_NOT_ELIGIBLE
    assert MAIN not in {m["comic_id"] for m in view["members"]}


def test_without_the_main_series_the_oldest_member_gives_the_year(library):
    _blade(library)
    view = group_folder._Library()
    view.rows = [row for row in view.rows if str(row["ComicID"]) != MAIN]
    assert view.group_year("Blade of the Immortal") == ("1996", "members")


def test_a_group_from_the_name_alone_needs_confirmation(library):
    _series(BATMAN, "Batman", "1940", library.comics / "DC" / "[1940] Batman", booktype="Print", publisher="DC")
    year_one = library.collected / "DC" / "[1988] Batman Year One TPB"
    _series(YEAR_ONE, "Batman: Year One", "1988", year_one, publisher="DC")

    plan = group_folder.group_view(YEAR_ONE)["series"]
    assert plan["source"] == series_group.SOURCE_NAME
    assert plan["needs_confirmation"] is True

    result = group_folder.move_to_group_folder(library.ctx, YEAR_ONE)
    assert result["results"][0]["status"] == "skipped"
    assert series_group.load_choices() == {}


def test_mangadex_series_never_use_a_group_folder(library):
    _series("md-1", "Berserk: Deluxe", "2019", library.comics / "x", ContentType="manga")
    view = group_folder.group_view("md-1")
    assert view["manga"] is True
    assert view["series"]["status"] == group_folder.STATUS_NOT_ELIGIBLE


def test_a_comicvine_series_catalogued_as_manga_uses_its_group_folder(library):
    _blade(library)
    db.upsert("comics", {"ContentType": "manga", "ContentKindSetBy": "operator"}, {"ComicID": BLOOD})
    view = group_folder.group_view(BLOOD)
    assert view["manga"] is False
    assert view["content_type"] == "manga"
    assert view["series"]["status"] == group_folder.STATUS_MOVE
    assert view["series"]["target"] == str(_container(library) / "[1996] Blood of a Thousand")


# --- moving ------------------------------------------------------------------


def test_moving_the_group_moves_files_and_saves_the_year(library):
    paths = _blade(library)
    result = group_folder.move_to_group_folder(library.ctx, BLOOD, [BLOOD, WORM])

    assert result["moved"] == 2
    blood = _container(library) / "[1996] Blood of a Thousand"
    worm = _container(library) / "[1997] Cry of the Worm"
    assert (blood / "Blade of the Immortal Blood of a Thousand #001.cbz").is_file()
    assert (worm / "Blade of the Immortal Cry of the Worm #001.cbz").is_file()
    assert not paths.blood.exists()
    assert not paths.worm.exists()
    row = db.raw_select_one("SELECT ComicLocation, dirlocked FROM comics WHERE ComicID=?", [WORM])
    assert row["ComicLocation"] == str(worm)
    assert int(row["dirlocked"]) == 1
    assert group_folder.load_years() == {
        "blade of the immortal": {"group": "Blade of the Immortal", "year": "1996", "type": "TPB"}
    }
    assert group_folder.group_view(BLOOD)["to_move"] == 0


def test_a_saved_year_wins_over_an_older_member_added_later(library):
    _blade(library)
    group_folder.move_to_group_folder(library.ctx, BLOOD, [BLOOD])
    _series("40000", "Blade of the Immortal: Older", "1995", library.collected / "Dark Horse" / "older")

    view = group_folder.group_view("40000")
    assert view["group_year"] == "1996"
    assert view["series"]["target"] == str(_container(library) / "[1995] Older")


def test_confirming_records_the_group_as_chosen(library):
    _series(BATMAN, "Batman", "1940", library.comics / "DC" / "[1940] Batman", booktype="Print", publisher="DC")
    year_one = library.collected / "DC" / "[1988] Batman Year One TPB"
    _series(YEAR_ONE, "Batman: Year One", "1988", year_one, publisher="DC")

    result = group_folder.move_to_group_folder(library.ctx, YEAR_ONE, confirm=True)

    assert result["moved"] == 1
    assert series_group.load_choices() == {YEAR_ONE: "Batman"}
    assert (library.collected / "DC" / "[1940] Batman TPB" / "[1988] Year One").is_dir()


def test_moving_a_series_outside_the_group_is_refused(library):
    _blade(library)
    with pytest.raises(group_folder.GroupFolderError):
        group_folder.move_to_group_folder(library.ctx, BLOOD, [MAIN, "999"])


def test_the_year_can_be_set_by_hand(library):
    _blade(library)
    group_folder.save_year("Blade of the Immortal", "1997")
    assert group_folder.group_view(BLOOD)["group_year"] == "1997"
    with pytest.raises(group_folder.GroupFolderError):
        group_folder.save_year("Blade of the Immortal", "97")
    group_folder.save_year("Blade of the Immortal", None)
    assert group_folder.group_view(BLOOD)["group_year_source"] == "series"


# --- adding ------------------------------------------------------------------


def test_the_add_preview_uses_the_group_year_and_root(library):
    _blade(library)
    preview = group_folder.add_preview(
        name="Blade of the Immortal: Dreamsong",
        publisher="Dark Horse",
        year="1998",
        root=str(library.collected),
    )
    assert preview["group"] == "Blade of the Immortal"
    assert preview["members"] == 2
    assert preview["folder"] == str(_container(library) / "[1998] Dreamsong")


def test_a_name_without_a_colon_has_no_group_on_add(library):
    preview = group_folder.add_preview(name="Hellboy", publisher="Dark Horse", year="1994")
    assert preview["group"] is None
    assert preview["folder"] is None


def test_an_add_asked_for_a_group_folder_lands_there(library):
    _blade(library)
    dreamsong = "40289"
    group_folder.request_on_add("4050-" + dreamsong, "Blade of the Immortal")

    def fake_add(comic_id, **kwargs):
        folder = library.comics / "Dark Horse" / "[1998] Blade of the Immortal Dreamsong TPB"
        folder.mkdir(parents=True)
        _series(dreamsong, "Blade of the Immortal: Dreamsong", "1998", folder)

    series_queue = queue.Queue()
    series_queue.put({"comicid": "4050-" + dreamsong, "comicname": None, "root": str(library.collected)})
    series_queue.put("exit")
    with (
        patch("comicarr.app.series.comic_add.add_comic", side_effect=fake_add),
        patch("comicarr.app.series.add_workers.time.sleep"),
    ):
        add_workers.run_mass_add_queue(series_queue, queue.Queue())

    row = db.raw_select_one("SELECT ComicLocation FROM comics WHERE ComicID=?", [dreamsong])
    assert row["ComicLocation"] == str(_container(library) / "[1998] Dreamsong")
    assert series_group.load_choices() == {dreamsong: "Blade of the Immortal"}
    assert not (library.comics / "Dark Horse").exists()


def test_an_add_without_a_request_is_left_alone(library):
    assert group_folder.place_added_series({"comicid": "123"}) is None
    assert series_location.place_added_series({"comicid": "123"}) is None


# --- routes ------------------------------------------------------------------


def test_routes(library):
    _blade(library)
    view = fork_router.get_group_folder(BLOOD)
    assert view["group"] == "Blade of the Immortal"

    bad = fork_router.move_to_group_folder(BLOOD, {"comic_ids": []}, library.ctx)
    assert bad.status_code == 400

    moved = fork_router.move_to_group_folder(BLOOD, {"comic_ids": [BLOOD, WORM]}, library.ctx)
    assert moved["moved"] == 2

    missing = fork_router.get_group_folder("404")
    assert missing.status_code == 404

    year = fork_router.set_group_year({"group": "Blade of the Immortal", "year": "19x6"})
    assert year.status_code == 400

    preview = fork_router.preview_group_folder({"name": "Blade of the Immortal: Dreamsong", "year": "1998"})
    assert preview["group"] == "Blade of the Immortal"

    on_add = fork_router.group_folder_on_add({"comic_id": "1", "group": "Blade of the Immortal"})
    assert on_add == {"comic_id": "1", "group": "Blade of the Immortal"}


def test_an_add_asked_as_manga_is_catalogued_after_the_move(library):
    _blade(library)
    dreamsong = "40289"
    group_folder.request_on_add(dreamsong, "Blade of the Immortal", content_type="manga")
    folder = library.collected / "Dark Horse" / "[1998] Blade of the Immortal Dreamsong TPB"
    folder.mkdir(parents=True)
    _series(dreamsong, "Blade of the Immortal: Dreamsong", "1998", folder)

    group_folder.place_added_series({"comicid": dreamsong}, wait=0)

    row = db.raw_select_one("SELECT ComicLocation, ContentType, dirlocked FROM comics WHERE ComicID=?", [dreamsong])
    assert row["ContentType"] == "manga"
    assert row["ComicLocation"] == str(_container(library) / "[1998] Dreamsong")
    assert int(row["dirlocked"]) == 1


LINK = [{"comicid": MAIN, "series": "Blade of the Immortal"}]


def test_members_with_mixed_types_share_one_group_folder(library):
    """ComicVine types single-book editions TPB, One-Shot or nothing; the group folder must not split."""
    _blade(library)
    _series(
        "40291", "Blade of the Immortal: Footsteps", "2010", library.collected / "a", booktype="One-Shot", collects=LINK
    )
    _series(
        "40292", "Blade of the Immortal: On Silent Wings", "1999", library.collected / "b", booktype=None, collects=LINK
    )
    _series(
        "40293", "Blade of the Immortal: Massacre", "2011", library.collected / "c", booktype="Print", collects=LINK
    )

    view = group_folder.group_view(BLOOD)
    assert view["group_type"] == "TPB"
    assert view["group_type_source"] == "members"
    containers = {os.path.dirname(m["target"]) for m in view["members"]}
    assert len(view["members"]) == 5
    assert containers == {str(_container(library))}


def test_an_old_format_with_type_in_the_group_folder_uses_the_group_type(library):
    library.config.GROUP_FOLDER_FORMAT = "$Publisher/[$GroupYear] $Group $Type/[$Year] $Subtitle $Type"
    _blade(library)
    _series(
        "40291", "Blade of the Immortal: Footsteps", "2010", library.collected / "a", booktype="One-Shot", collects=LINK
    )
    target = group_folder.group_view("40291")["series"]["target"]
    assert target == str(_container(library) / "[2010] Footsteps One-Shot")


def test_the_type_is_saved_with_the_year_and_can_be_changed(library):
    _blade(library)
    group_folder.move_to_group_folder(library.ctx, BLOOD, [BLOOD])
    _series("40291", "Blade of the Immortal: Footsteps", "2010", library.collected / "a", booktype="HC", collects=LINK)
    _series("40292", "Blade of the Immortal: Massacre", "2011", library.collected / "b", booktype="HC", collects=LINK)
    _series("40293", "Blade of the Immortal: Scarlet", "2011", library.collected / "c", booktype="HC", collects=LINK)
    assert group_folder.group_view(BLOOD)["group_type"] == "TPB"

    group_folder.save_year("Blade of the Immortal", "1996", "omnibus")
    view = group_folder.group_view(BLOOD)
    assert (view["group_type"], view["group_type_source"]) == ("Omnibus", "saved")
    with pytest.raises(group_folder.GroupFolderError):
        group_folder.save_year("Blade of the Immortal", "1996", "x" * 30)
