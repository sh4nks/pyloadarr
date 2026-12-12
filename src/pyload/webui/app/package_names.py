import os
from urllib.parse import unquote, urlparse

from pyload.core.utils.old.packagetools import parse_names


def name_for(file: str) -> str:
    """
    Names a package after its first file, given as a file name or as a URL.
    """
    url = urlparse(file) if "://" in file else None
    file_name = unquote(url.path if url else file).rstrip("/").rsplit("/", 1)[-1]
    stem, extension = os.path.splitext(file_name)
    if stem and extension:
        (parsed,) = parse_names([(file_name, file)])
        return stem if parsed == "unknown" else parsed

    if not url:
        return file
    return (url.hostname or file).removeprefix("www.")
