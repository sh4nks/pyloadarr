import os
import re
from urllib.parse import unquote, urlparse

from pyload.core.utils.old.packagetools import parse_names

#: parse_names takes a number before any other extension for the part of a split file
ARCHIVE_OR_PART = re.compile(r"\.(rar|r\d+|zip|z\d+|7z|isz|i\d\d|\d{3})$", re.I)


def name_for(file: str) -> str | None:
    """
    Names a package after its first file, given as a file name or as a URL. A URL
    that does not end in a file name gives no name.
    """
    is_url = "://" in file
    try:
        path = urlparse(file).path if is_url else file
    except ValueError:
        path = file
    file_name = unquote(path).rstrip("/").rsplit("/", 1)[-1]
    stem, extension = os.path.splitext(file_name)
    if not stem or not extension:
        return None if is_url else file
    if not ARCHIVE_OR_PART.search(file_name):
        return stem

    (parsed,) = parse_names([(file_name, file)])
    return stem if parsed == "unknown" else parsed
