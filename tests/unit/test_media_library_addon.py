import pytest

from pyload.plugins.addons.MediaLibrary import guess_season, plan_moves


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
        ("my.backup.copy.of.a.series.S02.E01", ("my backup copy of a series", "02")),
        ("my.backup.copy.of.a.series.S02E01", ("my backup copy of a series", "02")),
        ("my.backup.copy.of.a.series.S2.E1", ("my backup copy of a series", "2")),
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
        ("my.backup.copy.of.a.series.S02.E01", "S02"),
        ("my.backup.copy.of.a.series.S02E01", "S02"),
        ("my.backup.copy.of.a.series.S2.E1", "S2"),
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
        ("S02", "Show.S2.E1"),
        ("S2", "Show.S02E01"),
        ("s02", "Show.S02.E01"),
        ("Season 02", "Show.S2E1"),
        ("Staffel 2", "Show.S02E01"),
    ],
)
@pytest.mark.parametrize("season_style", ["Season 01", "S01", "As in the file name"])
def test_existing_season_folder_wins_over_the_setting(folders, existing, name, season_style):
    (folders / "shows" / "Show" / existing).mkdir(parents=True)

    assert planned(folders, name, [f"{name}.mkv"], season_style=season_style) == {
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


def test_package_without_a_video_is_left_alone(folders):
    assert planned(folders, "Some.Show.S01E01", ["show.part1.rar", "show.nfo"]) == {}


@pytest.mark.parametrize(
    "name, unset",
    [("Some.Show.S01E01", "shows"), ("Some.Movie.2020", "movies")],
)
def test_kind_without_a_library_folder_is_left_alone(folders, name, unset):
    assert planned(folders, name, [f"{name}.mkv"], **{unset: ""}) == {}
