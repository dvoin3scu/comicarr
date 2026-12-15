#  Copyright (C) 2026 Comicarr contributors
#
#  This file is part of Comicarr.
#
#  Comicarr is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.

"""Fork: find a series group's collected editions on ComicVine and add them in one go."""

from unittest.mock import patch

import pytest

from comicarr.app.series import fork_router, group_editions, group_folder

from comicarr.app.core import db

from .test_fork_group_folder import (
    BLOOD,
    MAIN,
    WORM,
    _blade,
    _container,
    _no_pending_requests,
    _series,
    library,
)


def _result(comic_id, name, year, publisher="Dark Horse", haveit="No"):
    return {
        "comicid": comic_id,
        "name": name,
        "comicyear": year,
        "publisher": publisher,
        "issues": 1,
        "type": "TPB",
        "haveit": haveit,
    }


SEARCH = [
    _result(MAIN, "Blade of the Immortal", "1996", haveit={"comicid": MAIN}),
    _result(BLOOD, "Blade of the Immortal: Blood of a Thousand", "1996"),
    _result("40289", "Blade of the Immortal: Dreamsong", "1998"),
    _result("40290", "Blade of the Immortal: On Silent Wings", "1999"),
    _result("70000", "Blade of the Immortal: Omnibus", "2016", publisher="Kodansha"),
    _result("80000", "Blade of the Immortal Artbook", "2001"),
    _result("90000", "Blade of the Immortal", "2016", publisher="Dark Horse"),
]


def _search(pages):
    calls = []

    def fake(name, mode, issue, limit=None, offset=None, **kwargs):
        calls.append((name, offset))
        index = offset // limit
        return {"results": pages[index] if index < len(pages) else [], "pagination": {"total": 101}}

    return calls, fake


def test_candidates_tick_only_named_editions_of_the_same_publisher(library):
    _blade(library)
    calls, fake = _search([SEARCH])
    with patch("comicarr.app.search.mb.findComic", side_effect=fake):
        found = group_editions.candidates(MAIN)

    assert found["group"] == "Blade of the Immortal"
    assert found["root"] == str(library.collected)
    assert calls == [("Blade of the Immortal", 0)]
    status = {e["comic_id"]: e["status"] for e in found["results"]}
    assert status == {
        "40289": "suggested",
        "40290": "suggested",
        "70000": "other_publisher",
        BLOOD: "in_library",
        "80000": "other_name",
        MAIN: "same_name",
        "90000": "same_name",
    }
    assert found["suggested"] == 2
    dreamsong = next(e for e in found["results"] if e["comic_id"] == "40289")
    assert dreamsong["folder"] == str(_container(library) / "[1998] Dreamsong")
    assert [e["comic_id"] for e in found["results"]][:2] == ["40289", "40290"]


def test_a_tpb_searches_for_its_group_not_its_own_name(library):
    _blade(library)
    calls, fake = _search([[]])
    with patch("comicarr.app.search.mb.findComic", side_effect=fake):
        group_editions.candidates(WORM)
    assert calls == [("Blade of the Immortal", 0)]


def test_a_full_page_reads_the_next_one(library):
    _blade(library)
    page = [_result(str(1000 + i), "Blade of the Immortal: Part %d" % i, "2000") for i in range(100)]
    calls, fake = _search([page, SEARCH])
    with patch("comicarr.app.search.mb.findComic", side_effect=fake):
        found = group_editions.candidates(MAIN)
    assert [offset for _, offset in calls] == [0, 100]
    assert found["suggested"] == 102


def test_a_failed_search_is_an_error(library):
    _blade(library)
    with patch("comicarr.app.search.mb.findComic", return_value={"error": "ComicVine is down"}):
        with pytest.raises(group_editions.GroupEditionsError, match="ComicVine is down"):
            group_editions.candidates(MAIN)


def test_adding_from_a_series_catalogued_as_manga_adds_manga(library):
    _blade(library)
    db.upsert("comics", {"ContentType": "manga", "ContentKindSetBy": "operator"}, {"ComicID": BLOOD})
    with patch("comicarr.app.search.service.add_comic", return_value={"success": True}):
        result = group_editions.add_editions(library.ctx, BLOOD, ["40289"])
        forced = group_editions.add_editions(library.ctx, BLOOD, ["40290"], content_type="comic")
    assert result["content_type"] == "manga"
    assert group_folder._pending["40289"]["content_type"] == "manga"
    assert forced["content_type"] == "comic"
    with pytest.raises(group_editions.GroupEditionsError):
        group_editions.add_editions(library.ctx, BLOOD, ["1"], content_type="magazine")


def test_mangadex_series_have_no_editions_to_add(library):
    _series("md-1", "Berserk", "1990", library.comics / "Berserk", ContentType="manga")
    with pytest.raises(group_editions.GroupEditionsError):
        group_editions.candidates("md-1")


def test_adding_queues_each_edition_for_the_group_folder(library):
    _blade(library)
    queued = []

    def fake_add(ctx, comic_id, folder=None, root=None, **kwargs):
        queued.append((comic_id, root))
        if comic_id == "bad":
            return {"success": False, "error": "Already in the library"}
        return {"success": True}

    with patch("comicarr.app.search.service.add_comic", side_effect=fake_add):
        result = group_editions.add_editions(library.ctx, MAIN, ["40289", "bad"], root=str(library.collected))

    assert queued == [("40289", str(library.collected)), ("bad", str(library.collected))]
    assert result["queued"] == ["40289"]
    assert result["failed"] == [{"comic_id": "bad", "reason": "Already in the library"}]
    assert set(group_folder._pending) == {"40289"}
    assert group_folder._pending["40289"]["group"] == "Blade of the Immortal"
    group_folder._pending.clear()


def test_adding_refuses_a_root_that_is_not_a_library_root(library):
    _blade(library)
    with pytest.raises(group_editions.GroupEditionsError):
        group_editions.add_editions(library.ctx, MAIN, ["40289"], root="/elsewhere")


def test_routes(library):
    _blade(library)
    _, fake = _search([SEARCH])
    with patch("comicarr.app.search.mb.findComic", side_effect=fake):
        found = fork_router.search_group_editions(MAIN, {})
    assert found["suggested"] == 2

    bad = fork_router.add_group_editions(MAIN, {"comic_ids": []}, library.ctx)
    assert bad.status_code == 400

    with patch("comicarr.app.search.service.add_comic", return_value={"success": True}):
        added = fork_router.add_group_editions(MAIN, {"comic_ids": ["40289"]}, library.ctx)
    assert added["queued"] == ["40289"]
    group_folder._pending.clear()
