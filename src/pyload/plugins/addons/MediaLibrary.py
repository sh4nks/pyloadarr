import os
import re
import shutil
from pathlib import Path

from pyload.core.utils import fs

from ..base.addon import BaseAddon, expose, threaded


def spaced(title):
    return re.sub(r"[._]+", " ", title).strip(" -")


def series_key(title):
    without_year = re.sub(r"\(?(19|20)\d{2}\)?$", "", title)
    return re.sub(r"[\W_]+", "", without_year).casefold()


def is_archive(name):
    return re.search(r"\.(rar|r\d\d|zip|7z|\d{3}|tar|gz|bz2|xz)$", name, re.I)


def is_video(name):
    return re.search(r"\.(mkv|mp4|avi|m4v|mov|ts|m2ts|wmv|webm)$", name, re.I)


def is_partial(name):
    return re.search(r"\.(chunk\d+|chunks|crypted|mega_chunks)$", name)


def is_download_of(name, link):
    #: MegaCoNz names a link `<file>.crypted` until the file is decrypted
    download = link.removesuffix(".crypted")
    return name == download or name.startswith(download + ".")


def guess_season(name):
    """
    Returns the series title and the season number as it is written, e.g. for
    `Some.Show.S02E05.1080p`, `Some.Show.S2.E5`, `Some Show 2x05` or
    `Some.Show.Staffel.2`.
    """
    marker = re.search(
        r"(?:^|[ ._-])(?:S(\d{1,2})(?=E\d|[ ._-]|$)|(\d{1,2})x\d{2,3}(?=[ ._-]|$)"
        r"|(?:Season|Staffel)[ ._-]?(\d{1,2})(?=[ ._-]|$))",
        name,
        re.I,
    )
    if marker:
        return spaced(name[: marker.start()]), next(filter(None, marker.groups()))


def series_folder(library, title):
    series = re.sub(r" \(?((?:19|20)\d{2})\)?$", r" (\1)", title)
    for folder in library.iterdir():
        if folder.is_dir() and series_key(folder.name) == series_key(series):
            return folder
    return library / series


def season_folder(series, season, style):
    if series.is_dir():
        for folder in series.iterdir():
            named = re.fullmatch(
                r"(?:s|season|staffel)[ ._-]?0*(\d+)", folder.name, re.I
            )
            if folder.is_dir() and named and int(named[1]) == int(season):
                return folder
    if style == "As in the file name":
        return series / f"S{season}"
    return series / style.replace("01", f"{int(season):02d}")


def plan_moves(source, name, shows, movies, season_style, downloading=()):
    """
    Returns (file, new path) for the files of a package folder. Archives, partial
    files and the files of the links in `downloading` stay where they are, and so
    does everything if the package has no video or its kind has no library folder.
    """
    files = [
        path
        for path in sorted(source.rglob("*"))
        if path.is_file()
        and not is_archive(path.name)
        and not is_partial(path.name)
        and not any(is_download_of(path.name, link) for link in downloading)
    ]
    videos = sorted(
        (path for path in files if is_video(path.name)),
        key=lambda path: path.stat().st_size,
        reverse=True,
    )
    if not videos:
        return []

    names = [name.replace("/", " ")] + [video.stem for video in videos]
    show = next((guess for guess in map(guess_season, names) if guess and guess[0]), None)
    if show:
        if not shows:
            return []
        series = series_folder(Path(shows), show[0])
        seasons = {}
        moves = []
        for path in files:
            season = (guess_season(path.name) or show)[1]
            folder = seasons.setdefault(
                int(season), season_folder(series, season, season_style)
            )
            moves.append((path, folder / path.name))
        return moves

    if not movies:
        return []
    dated = next(
        filter(
            None,
            (
                re.match(r"(.+)[ ._-]+\(?((?:19|20)\d{2})\)?(?:[ ._-]|$)", name)
                for name in names
            ),
        ),
        None,
    )
    title = f"{spaced(dated[1])} ({dated[2]})" if dated else names[0]
    #: Media servers want the movie file named like its folder
    main = videos[0].stem
    return [
        (
            path,
            Path(movies, title, title + path.name.removeprefix(main))
            if path.name.startswith(main)
            else Path(movies, title, path.name),
        )
        for path in files
    ]


class MediaLibrary(BaseAddon):
    __name__ = "MediaLibrary"
    __type__ = "addon"
    __version__ = "0.02"
    __status__ = "testing"

    __config__ = [
        ("enabled", "bool", "Activated", False),
        ("shows", "folder", "Folder for series (empty: do not move them)", ""),
        ("movies", "folder", "Folder for movies (empty: do not move them)", ""),
        (
            "per_episode",
            "bool",
            "Move each episode once it is downloaded (off: once its package is complete)",
            True,
        ),
        (
            "season_folder",
            "Season 01;S01;As in the file name",
            "Name of new season folders",
            "Season 01",
        ),
    ]

    __description__ = """Move finished downloads into the folders of a media server like Jellyfin"""
    __license__ = "GPLv3"
    __authors__ = [("Peter Justin", "")]

    def init(self):
        #: The `download_finished` event comes after every addon has seen the file
        self.event_map = {
            "archive_processed": "archive_processed",
            "download_finished": "file_finished",
            "package_extract_failed": "package_extract_failed",
        }
        self.extract_failed = set()

    def activate(self):
        for option in ("shows", "movies"):
            self.check_folder(self.config.get(option))

    def config_changed(self, category, option, value, section):
        if category == self.classname and option in ("shows", "movies"):
            self.check_folder(value)

    def check_folder(self, folder):
        if folder and not os.access(folder, os.W_OK | os.X_OK):
            self.log_error(self._("Folder is missing or not writable: {}").format(folder))

    def file_finished(self, pyfile):
        if self.config.get("per_episode") and is_video(pyfile.name):
            self.move(pyfile.package(), episode=pyfile.id)

    def package_finished(self, pypack):
        #: ExtractArchive reports every package with `archive_processed` once it is done
        if not self.pyload.config.get_plugin("ExtractArchive", "enabled"):
            self.move(pypack, complete=True)

    def package_extract_failed(self, pypack):
        self.extract_failed.add(pypack.id)

    def archive_processed(self, pypack):
        if pypack.id in self.extract_failed:
            self.extract_failed.remove(pypack.id)
            self.log_warning(
                self._("Extraction failed, nothing moved: {}").format(pypack.name)
            )
        else:
            self.move(pypack, complete=True)

    @expose
    def move_package(self, *ids):
        """
        Move the files of the packages with the given ids into the library.
        """
        for pid in ids:
            pypack = self.pyload.files.get_package(int(pid))
            if pypack:
                self.move(pypack)

    @threaded
    def move(self, pypack, complete=False, episode=None):
        shows = self.config.get("shows")
        movies = self.config.get("movies")
        for library in (shows, movies):
            if library and not os.path.isdir(library):
                reason = self._("Folder not found: {}").format(library)
                self.log_error(reason)
                self.m.dispatch_event("media_library_not_moved", pypack, reason)
                return

        if not pypack.folder:
            self.log_warning(
                self._("Package has no folder of its own, nothing moved: {}").format(
                    pypack.name
                )
            )
            self.m.dispatch_event(
                "media_library_not_moved",
                pypack,
                self._("Package has no folder of its own"),
            )
            return

        #: A finished package is not asked for its links: the last one of them is
        #: marked as finished after the event, as the link of a finished episode is
        downloading = []
        if not complete:
            links = pypack.get_children()
            downloading = [
                fs.safename(link["name"])
                for fid, link in links.items()
                if fid != episode and link["status"] not in (0, 4)
            ]
            if episode is None and not downloading:
                complete = True
            elif any(is_archive(link["name"]) for link in links.values()):
                if episode is None:
                    self.log_info(
                        self._(
                            "Nothing moved, the package has archives "
                            "and is not finished: {}"
                        ).format(pypack.name)
                    )
                return
            else:
                #: Which video of a movie is the main one shows once all of them are there
                movies = ""

        storage_folder = self.pyload.config.get("general", "storage_folder")
        source = Path(storage_folder, pypack.folder)
        with self.lock:
            moves = plan_moves(
                source,
                pypack.name,
                shows,
                movies,
                self.config.get("season_folder"),
                downloading,
            )
            moved = []
            try:
                for path, new_path in moves:
                    if new_path.exists():
                        self.log_warning(
                            self._("Skipped {}, it already exists: {}").format(
                                path.name, new_path
                            )
                        )
                        self.m.dispatch_event(
                            "media_library_not_moved",
                            pypack,
                            self._("Already exists: {}").format(new_path),
                        )
                        continue
                    new_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(path, new_path)
                    moved.append(new_path)
                    self.log_info(self._("Moved {} to {}").format(path.name, new_path))

                if moves:
                    for root, _, _ in os.walk(source, topdown=False):
                        if Path(root) != source and not os.listdir(root):
                            os.rmdir(root)
                #: The next download of an unfinished package still needs its folder
                if complete and source.is_dir() and not os.listdir(source):
                    os.rmdir(source)

            except OSError as exc:
                self.log_error(self._("Could not move {}").format(pypack.name), exc)
                self.m.dispatch_event("media_library_not_moved", pypack, str(exc))

        if moved:
            self.m.dispatch_event("media_library_moved", pypack, moved)

        if episode is None and not moves and source.is_dir():
            self.log_info(self._("Nothing to move: {}").format(pypack.name))
