from pyload.core.datatypes.enums import Destination
from pyload.core.threads.decrypter_thread import DecrypterThread
from pyload.plugins.downloaders.MegaCoNz import MegaClient


def test_folder_without_files_fails_as_empty(pyload_core, monkeypatch):
    the_folder_itself = {
        "h": "rootNode",
        "p": "aboveIt",
        "t": 1,
        "a": "",
        "k": "rootNode:",
    }
    monkeypatch.setattr(
        MegaClient, "api_request", lambda self, **request: {"f": [the_folder_itself]}
    )
    package_id = pyload_core.files.add_package(
        "Zorblax Station", "Zorblax Station", Destination.QUEUE
    )
    file_id = pyload_core.db.add_link(
        "https://mega.nz/folder/abc123#AbCdEfGhIjKlMnOpQrStUv",
        "Zorblax Station",
        "MegaCoNzFolder",
        package_id,
    )

    pyfile = pyload_core.files.get_file(file_id)
    pyfile.init_plugin()

    DecrypterThread(pyload_core.thread_manager, pyfile).join(10)

    link = pyload_core.api.get_file_data(file_id)
    pyload_core.files.delete_package(package_id)
    assert (link.statusmsg, link.error) == ("failed", "Folder has no files")
