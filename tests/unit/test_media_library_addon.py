import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pyload.plugins.addons.MediaLibrary import MediaLibrary, guess_season, plan_moves


@pytest.fixture
def folders(tmp_path):
    for name in ("downloads", "shows", "movies"):
        (tmp_path / name).mkdir()
    return tmp_path


def package(folders, name, files):
    for size, file in enumerate(files, start=1):
        path = folders / "downloads" / name / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * (len(files) - size + 1))
    return folders / "downloads" / name


def planned(folders, name, files, season_style="Season 01", **libraries):
    libraries = {"shows": folders / "shows", "movies": folders / "movies"} | libraries
    moves = plan_moves(package(folders, name, files), name, season_style=season_style, **libraries)
    return {
        str(path.relative_to(folders / "downloads" / name)): str(new_path.relative_to(folders))
        for path, new_path in moves
    }


@pytest.mark.parametrize(
    "name, guess",
    [
        ("Some.Show.S02E05.German.1080p.WEB.x264-GRP", ("Some Show", "02")),
        ("my.backup.copy.of.a.series.S2E1", ("my backup copy of a series", "2")),
        ("Some.Show.S02.Complete.1080p", ("Some Show", "02")),
        ("some show - s02e05 - title", ("some show", "02")),
        ("Some Show 2x05", ("Some Show", "2")),
        ("Some.Show.Staffel.3.German", ("Some Show", "3")),
        ("Some Show Season 12", ("Some Show", "12")),
        ("s02e05", ("", "02")),
        ("Some.Movie.2020.German.DL.1080p.BluRay.x264-GRP", None),
        ("Some.Movie.1920x1080.x264", None),
    ],
)
def test_guess_season(name, guess):
    assert guess_season(name) == guess


def test_episode_joins_the_existing_series_and_season_folder(folders):
    (folders / "shows" / "Made Up - Series" / "S05").mkdir(parents=True)
    name = "Made.Up.Series.S05E03.1080p.WEB.h264-GRP"

    assert planned(folders, name, [f"{name}.mkv"]) == {
        f"{name}.mkv": f"shows/Made Up - Series/S05/{name}.mkv"
    }


@pytest.mark.parametrize(
    "name, season",
    [
        ("my.backup.copy.of.a.series.S02E01", "S02"),
        ("my.backup.copy.of.a.series.S2E1", "S2"),
        ("my.backup.copy.of.a.series.2x01", "S2"),
    ],
)
def test_new_season_folder_can_be_named_as_in_the_file_name(folders, name, season):
    assert planned(folders, name, [f"{name}.mkv"], season_style="As in the file name") == {
        f"{name}.mkv": f"shows/my backup copy of a series/{season}/{name}.mkv"
    }


def test_one_season_gets_one_folder_even_if_the_files_write_it_differently(folders):
    files = ["Show.S2E1.mkv", "Show.S02E02.mkv", "Show.S3.E1.mkv"]

    assert planned(folders, "Show.S2", files, season_style="As in the file name") == {
        "Show.S2E1.mkv": "shows/Show/S02/Show.S2E1.mkv",
        "Show.S02E02.mkv": "shows/Show/S02/Show.S02E02.mkv",
        "Show.S3.E1.mkv": "shows/Show/S3/Show.S3.E1.mkv",
    }


@pytest.mark.parametrize(
    "existing, name",
    [
        ("S02", "Show.S2E1"),
        ("S2", "Show.S02E01"),
        ("Season 02", "Show.S2E1"),
        ("Staffel 2", "Show.S02E01"),
    ],
)
def test_existing_season_folder_wins_over_the_setting(folders, existing, name):
    (folders / "shows" / "Show" / existing).mkdir(parents=True)

    assert planned(folders, name, [f"{name}.mkv"], season_style="As in the file name") == {
        f"{name}.mkv": f"shows/Show/{existing}/{name}.mkv"
    }


def test_year_in_the_release_name_still_matches_the_series_folder(folders):
    (folders / "shows" / "Example Series").mkdir()
    name = "Example.Series.2021.S05E01.German.1080p.WEB.x264-GRP"

    assert planned(folders, name, [f"{name}.mkv"], season_style="S01") == {
        f"{name}.mkv": f"shows/Example Series/S05/{name}.mkv"
    }


def test_new_series_gets_a_folder_named_after_the_release(folders):
    name = "Other.Show.2019.S01E02.720p"

    assert planned(folders, name, [f"{name}.mkv"]) == {
        f"{name}.mkv": f"shows/Other Show (2019)/Season 01/{name}.mkv"
    }


def test_season_pack_is_split_by_the_season_of_each_file(folders):
    files = ["Show.S01E01.mkv", "Show.S02E01.mkv", "Subs/Show.S02E01.de.srt", "show.nfo"]

    assert planned(folders, "Show.S01.Complete", files) == {
        "Show.S01E01.mkv": "shows/Show/Season 01/Show.S01E01.mkv",
        "Show.S02E01.mkv": "shows/Show/Season 02/Show.S02E01.mkv",
        "Subs/Show.S02E01.de.srt": "shows/Show/Season 02/Show.S02E01.de.srt",
        "show.nfo": "shows/Show/Season 01/show.nfo",
    }


def test_series_is_guessed_from_the_video_when_the_package_name_says_nothing(folders):
    assert planned(folders, "download 17", ["Some.Show.S03E01.mkv"]) == {
        "Some.Show.S03E01.mkv": "shows/Some Show/Season 03/Some.Show.S03E01.mkv"
    }


def test_movie_and_its_subtitle_are_named_like_the_movie_folder(folders):
    name = "Some.Movie.2020.German.DL.1080p.BluRay.x264-GRP"
    files = [f"{name}.mkv", f"{name}.de.srt", "Sample/some.movie-sample.mkv"]

    assert planned(folders, name, files) == {
        f"{name}.mkv": "movies/Some Movie (2020)/Some Movie (2020).mkv",
        f"{name}.de.srt": "movies/Some Movie (2020)/Some Movie (2020).de.srt",
        "Sample/some.movie-sample.mkv": "movies/Some Movie (2020)/some.movie-sample.mkv",
    }


def test_movie_without_a_year_keeps_the_package_name(folders):
    assert planned(folders, "my recording", ["clip.mp4"]) == {
        "clip.mp4": "movies/my recording/my recording.mp4"
    }


def test_archives_stay_in_the_download_folder(folders):
    name = "Kept.Movie.2001.1080p"

    assert planned(folders, name, [f"{name}.mkv", f"{name}.rar", f"{name}.r00"]) == {
        f"{name}.mkv": "movies/Kept Movie (2001)/Kept Movie (2001).mkv"
    }


@pytest.mark.parametrize(
    "leftover",
    [
        "Show.S01E02.mkv.chunk0",
        "Show.S01E02.mkv.chunks",
        "Show.S01E02.mkv.crypted",
        "Show.S01E02.mkv.crypted.mega_chunks",
    ],
)
def test_partial_files_stay_in_the_download_folder(folders, leftover):
    assert planned(folders, "Show.S01", ["Show.S01E01.mkv", leftover]) == {
        "Show.S01E01.mkv": "shows/Show/Season 01/Show.S01E01.mkv"
    }


def test_package_without_a_video_is_left_alone(folders):
    assert planned(folders, "Some.Show.S01E01", ["show.part1.rar", "show.nfo"]) == {}


@pytest.mark.parametrize(
    "name, unset",
    [("Some.Show.S01E01", "shows"), ("Some.Movie.2020", "movies")],
)
def test_kind_without_a_library_folder_is_left_alone(folders, name, unset):
    assert planned(folders, name, [f"{name}.mkv"], **{unset: ""}) == {}


@pytest.fixture
def addon(folders):
    addon = MediaLibrary.__new__(MediaLibrary)
    addon.pyload = SimpleNamespace(
        adm=SimpleNamespace(start_thread=lambda func, *args, **kwargs: func(*args, **kwargs)),
        config=SimpleNamespace(
            get=lambda section, option: str(folders / "downloads"),
            get_plugin=lambda plugin, option: False,
        ),
        log=Mock(),
        debug=0,
    )
    addon._ = str
    addon.m = Mock()
    addon.lock = threading.Lock()
    addon.config = {
        "shows": str(folders / "shows"),
        "movies": str(folders / "movies"),
        "season_folder": "Season 01",
        "per_episode": True,
    }
    return addon


def downloading(folders, name, files, links, done=()):
    package(folders, name, files)
    children = {
        fid: {"name": link, "status": 0 if link in done else 12}
        for fid, link in enumerate(links)
    }
    return SimpleNamespace(name=name, folder=name, get_children=lambda: children)


def finished(pypack, file):
    fid = next(fid for fid, link in pypack.get_children().items() if link["name"] == file)
    return SimpleNamespace(id=fid, name=file, package=lambda: pypack)


def tree(folders):
    return sorted(str(path.relative_to(folders)) for path in folders.rglob("*") if path.is_file())


def test_episode_is_moved_while_its_package_is_unfinished(folders, addon):
    files = ["Show.S01E01.mkv", "Show.S01E02.mkv.chunk0", "Show.S01E02.mkv.chunks"]
    pypack = downloading(folders, "Show.S01", files, ["Show.S01E01.mkv", "Show.S01E02.mkv"])

    addon.file_finished(finished(pypack, "Show.S01E01.mkv"))

    assert tree(folders) == [
        "downloads/Show.S01/Show.S01E02.mkv.chunk0",
        "downloads/Show.S01/Show.S01E02.mkv.chunks",
        "shows/Show/Season 01/Show.S01E01.mkv",
    ]


def test_files_of_a_running_download_stay_in_the_download_folder(folders, addon):
    files = [
        "Show.S01E01.mkv",
        "Show.S01E02.mkv",
        "Show.S01E02.mkv.crypted",
        "Show.S01E02.mkv.crypted.mega_chunks",
        "Show.S01E03.mkv",
        "Show.S01E03.mkv.chunk0",
    ]
    links = ["Show.S01E01.mkv", "Show.S01E02.mkv.crypted", "Show.S01E03.mkv"]
    pypack = downloading(folders, "Show.S01", files, links)

    addon.file_finished(finished(pypack, "Show.S01E01.mkv"))

    assert tree(folders) == [
        "downloads/Show.S01/Show.S01E02.mkv",
        "downloads/Show.S01/Show.S01E02.mkv.crypted",
        "downloads/Show.S01/Show.S01E02.mkv.crypted.mega_chunks",
        "downloads/Show.S01/Show.S01E03.mkv",
        "downloads/Show.S01/Show.S01E03.mkv.chunk0",
        "shows/Show/Season 01/Show.S01E01.mkv",
    ]


def test_file_of_a_running_download_is_found_by_its_name_on_disk(folders, addon):
    files = ["Show.S01E01.mkv", "Show Part Two S01E02.mkv"]
    links = ["Show.S01E01.mkv", "Show: Part Two? S01E02.mkv"]
    pypack = downloading(folders, "Show.S01", files, links)

    addon.file_finished(finished(pypack, "Show.S01E01.mkv"))

    assert tree(folders) == [
        "downloads/Show.S01/Show Part Two S01E02.mkv",
        "shows/Show/Season 01/Show.S01E01.mkv",
    ]


def test_episode_takes_the_files_of_finished_links_along(folders, addon):
    files = ["Show.S01E01.mkv", "Show.S01E02.mkv", "Show.S01E02.de.srt"]
    pypack = downloading(folders, "Show.S01", files, files, done=["Show.S01E01.mkv"])

    addon.file_finished(finished(pypack, "Show.S01E02.mkv"))

    assert tree(folders) == [
        "downloads/Show.S01/Show.S01E02.de.srt",
        "shows/Show/Season 01/Show.S01E01.mkv",
        "shows/Show/Season 01/Show.S01E02.mkv",
    ]


def test_emptied_package_folder_stays_until_the_package_is_complete(folders, addon):
    pypack = downloading(folders, "Show.S01", ["Show.S01E01.mkv"], ["Show.S01E01.mkv"])

    addon.file_finished(finished(pypack, "Show.S01E01.mkv"))
    assert (folders / "downloads" / "Show.S01").is_dir()

    addon.package_finished(pypack)
    assert not (folders / "downloads" / "Show.S01").exists()


def test_episode_waits_for_its_package_if_a_link_is_an_archive(folders, addon):
    links = ["Show.S01E01.mkv", "Show.S01E02.part1.rar"]
    pypack = downloading(folders, "Show.S01", ["Show.S01E01.mkv"], links)

    addon.file_finished(finished(pypack, "Show.S01E01.mkv"))

    assert tree(folders) == ["downloads/Show.S01/Show.S01E01.mkv"]


def test_episode_waits_for_its_package_if_the_setting_is_off(folders, addon):
    addon.config["per_episode"] = False
    pypack = downloading(folders, "Show.S01", ["Show.S01E01.mkv"], ["Show.S01E01.mkv"])

    addon.file_finished(finished(pypack, "Show.S01E01.mkv"))

    assert tree(folders) == ["downloads/Show.S01/Show.S01E01.mkv"]


def test_movie_waits_for_its_package(folders, addon):
    name = "Some.Movie.2020.1080p"
    links = [f"{name}.mkv", "some.movie-sample.mkv"]
    pypack = downloading(folders, name, ["some.movie-sample.mkv"], links)

    addon.file_finished(finished(pypack, "some.movie-sample.mkv"))

    assert tree(folders) == [f"downloads/{name}/some.movie-sample.mkv"]


def test_service_moves_a_package_whose_move_failed(folders, addon):
    files = ["Show.S01E01.mkv"]
    pypack = downloading(folders, "Show.S01", files, files, done=files)
    addon.pyload.files = SimpleNamespace(get_package={7: pypack}.get)
    (folders / "shows").chmod(0o500)

    addon.package_finished(pypack)
    assert tree(folders) == ["downloads/Show.S01/Show.S01E01.mkv"]
    assert [event for event, *_ in reported(addon)] == ["media_library_not_moved"]

    (folders / "shows").chmod(0o700)
    addon.move_package("7", 8)
    assert tree(folders) == ["shows/Show/Season 01/Show.S01E01.mkv"]
    assert not (folders / "downloads" / "Show.S01").exists()


def test_service_leaves_the_running_downloads_of_a_package(folders, addon):
    files = ["Show.S01E01.mkv", "Show.S01E02.mkv"]
    pypack = downloading(folders, "Show.S01", files, files, done=["Show.S01E01.mkv"])
    addon.pyload.files = SimpleNamespace(get_package={7: pypack}.get)

    addon.move_package(7)

    assert tree(folders) == [
        "downloads/Show.S01/Show.S01E02.mkv",
        "shows/Show/Season 01/Show.S01E01.mkv",
    ]


def test_service_says_why_it_leaves_an_unfinished_package_with_archives(folders, addon):
    links = ["Show.S01E01.mkv", "Show.S01E02.part1.rar"]
    pypack = downloading(folders, "Show.S01", ["Show.S01E01.mkv"], links, done=links[:1])
    addon.pyload.files = SimpleNamespace(get_package={7: pypack}.get)

    addon.file_finished(finished(pypack, "Show.S01E01.mkv"))
    assert addon.pyload.log.info.call_args_list == []

    addon.move_package(7)
    assert tree(folders) == ["downloads/Show.S01/Show.S01E01.mkv"]
    assert [call.args[1] for call in addon.pyload.log.info.call_args_list] == [
        "Nothing moved, the package has archives and is not finished: Show.S01"
    ]


def reported(addon):
    return [call.args for call in addon.m.dispatch_event.call_args_list]


def test_each_file_is_logged_and_reported_as_moved_or_as_skipped(folders, addon):
    files = ["Show.S01E01.mkv", "Show.S01E02.mkv"]
    pypack = downloading(folders, "Show.S01", files, files, done=files)
    season = folders / "shows" / "Show" / "Season 01"
    season.mkdir(parents=True)
    (season / "Show.S01E01.mkv").write_bytes(b"in the library")

    addon.package_finished(pypack)

    assert [call.args[1] for call in addon.pyload.log.warning.call_args_list] == [
        f"Skipped Show.S01E01.mkv, it already exists: {season / 'Show.S01E01.mkv'}"
    ]
    assert [call.args[1] for call in addon.pyload.log.info.call_args_list] == [
        f"Moved Show.S01E02.mkv to {season / 'Show.S01E02.mkv'}"
    ]
    assert reported(addon) == [
        (
            "media_library_not_moved",
            pypack,
            f"Already exists: {season / 'Show.S01E01.mkv'}",
        ),
        ("media_library_moved", pypack, [season / "Show.S01E02.mkv"]),
    ]


@pytest.mark.parametrize(
    "package_folder, shows, reason",
    [
        ("Show.S01", "missing", "Folder not found: {shows}"),
        ("", "shows", "Package has no folder of its own"),
    ],
)
def test_package_that_cannot_be_moved_is_reported_with_the_reason(
    folders, addon, package_folder, shows, reason
):
    files = ["Show.S01E01.mkv"]
    pypack = downloading(folders, "Show.S01", files, files, done=files)
    pypack.folder = package_folder
    addon.config["shows"] = str(folders / shows)

    addon.package_finished(pypack)

    assert reported(addon) == [
        ("media_library_not_moved", pypack, reason.format(shows=folders / shows))
    ]
    assert tree(folders) == ["downloads/Show.S01/Show.S01E01.mkv"]


def reported_errors(addon):
    return [call.args[1] for call in addon.pyload.log.error.call_args_list]


def test_library_folders_are_checked_when_the_addon_is_activated(folders, addon):
    addon.activate()
    assert reported_errors(addon) == []

    addon.config["shows"] = str(folders / "missing")
    (folders / "movies").chmod(0o500)
    addon.activate()
    (folders / "movies").chmod(0o700)

    assert reported_errors(addon) == [
        f"Folder is missing or not writable: {folders / 'missing'}",
        f"Folder is missing or not writable: {folders / 'movies'}",
    ]


def test_library_folder_is_checked_when_it_is_changed(folders, addon):
    addon.config_changed("MediaLibrary", "season_folder", "S01", "plugin")
    addon.config_changed("OtherAddon", "shows", "/nowhere", "plugin")
    addon.config_changed("MediaLibrary", "movies", "", "plugin")
    addon.config_changed("MediaLibrary", "shows", "/nowhere", "plugin")

    assert reported_errors(addon) == ["Folder is missing or not writable: /nowhere"]
