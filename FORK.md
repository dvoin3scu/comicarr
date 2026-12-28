# dvoin3scu/comicarr

This is a personal fork of [frankieramirez/comicarr](https://github.com/frankieramirez/comicarr). It follows upstream
releases closely and adds a few features on top. For everything else, read upstream's [README](README.md) and
[CHANGELOG](CHANGELOG.md). Those files describe upstream only and are not edited here, so rebases stay clean.

## Versions and images

- Branch `fork-manga` is rebased onto each upstream release. The previous head is kept as `fork-manga-<old version>`.
- Tags are `<upstream version>-manga.<n>`, for example `0.66.1-manga.1`. `<n>` counts fork releases on that upstream
  version and starts again at 1 after each rebase. Nothing is lost on a rebase: every fork commit is carried over.
- Each `*-manga.*` tag builds `ghcr.io/dvoin3scu/comicarr:<tag>` (`.github/workflows/fork-image.yml`).
- The fork adds no database migrations, so its database stays compatible with the upstream image of the same version.
  Upstream migrations are forward-only: back up the data folder before every upgrade.

## What the fork adds

| Feature | What it does |
|---|---|
| Manga naming formats | `MANGA_FOLDER_FORMAT` and `MANGA_FILE_FORMAT` (Settings) name manga folders and files. Empty keeps upstream's behaviour. Inbox imports of a manga series use the file format too. |
| Library roots | "Add to a chosen folder" and "Change folder" list every root (`destination_dir`, `manga_destination_dir`, `magazine_destination_dir`, `additional_library_roots`), so comics, collected editions and manga can live in separate roots. |
| Series group | A per-series group (manual, else the `Collects` target, else the name before ":" for TPB/HC/GN/Omnibus, else the series name) written as `<SeriesGroup>` in ComicInfo.xml, so Kavita groups issues and collected editions of the same story. Stored in `series_groups.json` in the data folder. |
| Files menu | Per series or per selection: "Rename files…" (with a preview) and "Re-tag files", to apply new formats and tags to files already imported. Moving a series also moves and renames its downloaded manga volumes. |
| Weekly pull list | The pull list is read from a configurable provider, `RELEASE_PROVIDER_URL` (requests `<url>/newcomics.php?week=&year=`). |
| GetComics volume lists | Old pages that list one "Main Server" link per volume and no "Download Now" button: each volume of the requested pack is queued. |
| Release calendar | `GET /api/calendar?start=&end=` with `X-Api-Key` (like the *arr apps), and an iCal feed at `GET /feed/calendar/comicarr.ics?apikey=` (all-day events, one stable UID per issue). Same data as Releases on the dashboard, read only. Works with Homepage's `ical` calendar and phone calendars. |
| Group folders | ComicVine lists each trade paperback of a story as its own series. `GROUP_FOLDER_FORMAT` (Settings, default `$Publisher/[$GroupYear] $Group $GroupType/[$Year] $Subtitle`; empty turns it off; `$GroupType` is the group's edition type, the same for every member, and `$Type` means it too outside the last part) puts the members of a series group side by side in one folder, under the root each series is in, e.g. `Dark Horse/[1996] Blade of the Immortal TPB/[1996] Blood of a Thousand`. Nothing moves on its own: the series page's "Group folder" card moves the chosen members (with their files), and the add dialog can put a new edition straight into its group folder. A group taken only from the name before ":" must be confirmed first. The group's own series never moves. `$GroupYear` and `$GroupType` are saved on first use in `series_group_folders.json` in the data folder and can be changed on the card. Each series keeps its own subfolder, so the one-folder-per-series rule holds. The same card has "Add collected editions…": one search of the metadata provider for the group's name lists the series named "<group>: …", ticking those from a publisher the group already has and not in the library yet; the chosen ones go on the add queue under the chosen root, each moving into the group folder once added (and catalogued as comic or manga, by default like the series the dialog was opened from). Group folders follow the metadata source, not the content kind: a ComicVine series catalogued as manga has one; MangaDex and MyAnimeList series do not. |
| ComicVine manga volumes | For a manga whose source is ComicVine and whose rows carry no chapter, the series page shows one Volumes tab, with rows numbered `v001` (or `c001` when Bare numbers is set to Chapters). When the series is monitored by Blended or Chapters, the fork also reads `#001`, `001` and `v001` files as volume 1 and marks the issue row itself (`c012` stays a chapter), and Downloads, Rename, Re-tag and the manga RSS search use those rows. Monitored by Volumes, upstream does this itself since 0.67 (#1687). MangaDex and MyAnimeList series and comics are unaffected. |

## Dropped once upstream fixed them

- MangaDex User-Agent (upstream #1486, in 0.65.0).
- The `annual_check` keyword when searching annuals (upstream #1593, in 0.65.1).
- Searching, importing and rescanning ComicVine manga monitored by Volumes (upstream #1687, in 0.67.0). The fork still does it for the other monitor modes.

## Where the code lives

Fork logic stays in its own modules, and upstream files get at most a one-line call into them:
`comicarr/app/manga/{naming.py, naming_config.py, volume_ledger.py}`,
`comicarr/app/series/{location.py, series_group.py, group_folder.py, group_editions.py, fork_router.py, file_actions.py}`,
`comicarr/app/release_calendar/{router.py, service.py, ics.py}`, plus the matching frontend hooks and components.
Tests for fork code are named `tests/unit/test_fork_*.py` or test the modules above.
