import os
import shutil
from collections.abc import Sequence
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


def split_path(relative_path: str) -> list[str]:
    parts = [part for part in relative_path.split("/") if part not in ("", ".")]
    if ".." in parts:
        raise OutsideStorageFolder(relative_path)
    return parts


def path_inside(root: str, parts: Sequence[str]) -> str:
    path = os.path.join(root, *parts)
    if not fs.is_within_directory(root, path):
        raise OutsideStorageFolder(path)
    return path


def fits_in_a_url(name: str) -> bool:
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def readable(name: str) -> str:
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def stat_of(entry: os.DirEntry[str]) -> os.stat_result:
    try:
        return entry.stat()
    except OSError:
        return entry.stat(follow_symlinks=False)


def item_count(folder: str) -> int | None:
    try:
        return len(os.listdir(folder))
    except OSError:
        return None


def describe(entry: os.DirEntry[str], parent_parts: Sequence[str], root: str) -> Entry:
    info = stat_of(entry)
    is_folder = entry.is_dir()
    can_be_opened = is_folder and fs.is_within_directory(root, entry.path)
    return Entry(
        name=readable(entry.name),
        path="/".join([*parent_parts, entry.name]) if fits_in_a_url(entry.name) else None,
        is_folder=is_folder,
        size=info.st_size,
        item_count=item_count(entry.path) if can_be_opened else None,
        modified=datetime.fromtimestamp(info.st_mtime, UTC),
    )


def folders_first_by_name(entry: Entry) -> tuple[bool, str, str]:
    return (not entry.is_folder, entry.name.casefold(), entry.name)


def list_folder(root: str, relative_path: str = "") -> Listing:
    parts = split_path(relative_path)
    entries = []
    with os.scandir(path_inside(root, parts)) as found:
        for entry in found:
            try:
                entries.append(describe(entry, parts, root))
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


def parent_of(relative_path: str) -> str:
    return "/".join(split_path(relative_path)[:-1])


def delete(root: str, relative_path: str) -> None:
    parts = split_path(relative_path)
    if not parts:
        raise OutsideStorageFolder(relative_path)

    path = os.path.join(path_inside(root, parts[:-1]), parts[-1])
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.remove(path)
