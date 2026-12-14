from unittest.mock import MagicMock

import pytest

from pyload.core.datatypes.pyfile import PyFile
from pyload.core.network.exceptions import Abort
from pyload.plugins.base.downloader import BaseDownloader


def make_downloader(tmp_path, http_download):
    manager = MagicMock()
    manager.get_package.return_value.folder = "Zorblax Station"

    downloader = object.__new__(BaseDownloader)
    downloader.pyfile = PyFile(
        manager,
        1,
        "https://localhost/zorblax-download",
        "zorblax-download",
        0,
        3,
        "",
        "BaseDownloader",
        1,
        0,
    )
    downloader.pyload = MagicMock()
    downloader.pyload.debug = 0
    downloader.pyload.config.get.side_effect = lambda section, option: {
        "storage_folder": str(tmp_path),
        "chunks": 3,
    }[option]
    downloader.req = MagicMock()
    downloader.req.http_download.side_effect = http_download
    downloader.req.size = 0
    downloader.req.code = 200
    downloader.captcha = MagicMock()
    downloader.chunk_limit = 1
    downloader.resume_download = False
    downloader._ = lambda text: text
    downloader.log_info = MagicMock()
    downloader.check_duplicates = MagicMock()
    downloader.set_permissions = MagicMock()
    return downloader


def test_aborted_download_keeps_name_of_partial_data(tmp_path):
    def http_download(url, filename, status_notify, **kwargs):
        status_notify({"disposition": "zorblax.station.s01e01.mkv"})
        raise Abort

    downloader = make_downloader(tmp_path, http_download)

    with pytest.raises(Abort):
        downloader.download("https://localhost/zorblax-download")

    assert downloader.pyfile.name == "zorblax-download"


def test_finished_download_takes_name_from_server(tmp_path):
    def http_download(url, filename, status_notify, **kwargs):
        status_notify({"disposition": "zorblax.station.s01e01.mkv"})
        return "zorblax.station.s01e01.mkv"

    downloader = make_downloader(tmp_path, http_download)

    downloader.download("https://localhost/zorblax-download")

    assert downloader.pyfile.name == "zorblax.station.s01e01.mkv"
