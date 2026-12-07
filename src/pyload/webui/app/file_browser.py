import os
import shutil
from datetime import UTC, datetime
from typing import NamedTuple

from pyload.core.utils import fs


class OutsideStorageFolder(ValueError):
    pass


class Entry(NamedTuple):
    name: str
    path: str | None
    is_folder: bool
    size: int
    item_count: int | None
    modified: datetime


class Crumb(NamedTuple):
    name: str
    path: str


class Listing(NamedTuple):
    path: str
    crumbs: list[Crumb]
    entries: list[Entry]


def split_path(relative_path):
    parts = [part for part in relative_path.split("/") if part not in ("", ".")]
    if ".." in parts:
        raise OutsideStorageFolder(relative_path)
    return parts


def path_inside(root, parts):
    path = os.path.join(root, *parts)
    if not fs.is_within_directory(root, path):
        raise OutsideStorageFolder(path)
    return path


def fits_in_a_url(name):
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def readable(name):
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def stat_of(entry):
    try:
        return entry.stat()
    except OSError:
        return entry.stat(follow_symlinks=False)


def item_count(folder):
    try:
        return len(os.listdir(folder))
    except OSError:
        return None


def describe(entry, parent_parts):
    info = stat_of(entry)
    is_folder = entry.is_dir()
    return Entry(
        name=readable(entry.name),
        path="/".join([*parent_parts, entry.name]) if fits_in_a_url(entry.name) else None,
        is_folder=is_folder,
        size=info.st_size,
        item_count=item_count(entry.path) if is_folder else None,
        modified=datetime.fromtimestamp(info.st_mtime, UTC),
    )


def folders_first_by_name(entry):
    return (not entry.is_folder, entry.name.casefold(), entry.name)


def list_folder(root, relative_path=""):
    parts = split_path(relative_path)
    entries = []
    with os.scandir(path_inside(root, parts)) as found:
        for entry in found:
            try:
                entries.append(describe(entry, parts))
            except OSError:
                continue

    return Listing(
        path="/".join(parts),
        crumbs=[
            Crumb(readable(part), "/".join(parts[: depth + 1]))
            for depth, part in enumerate(parts)
        ],
        entries=sorted(entries, key=folders_first_by_name),
    )


def parent_of(relative_path):
    return "/".join(split_path(relative_path)[:-1])


def delete(root, relative_path):
    parts = split_path(relative_path)
    if not parts:
        raise OutsideStorageFolder(relative_path)

    path = os.path.join(path_inside(root, parts[:-1]), parts[-1])
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.remove(path)
