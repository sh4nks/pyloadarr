from unittest.mock import Mock

from pyload.core.datatypes.enums import Destination
from pyload.core.managers import thread_manager


def test_folder_link_in_collector_is_decrypted(pyload_core, monkeypatch):
    decrypter_thread = Mock()
    monkeypatch.setattr(thread_manager, "DecrypterThread", decrypter_thread)
    monkeypatch.setattr(pyload_core.thread_manager, "pause", False)
    monkeypatch.setattr(pyload_core.files, "get_job", Mock(return_value=None))
    package_id = pyload_core.files.add_package(
        "Zorblax Station", "Zorblax Station", Destination.COLLECTOR
    )
    file_id = pyload_core.db.add_link(
        "https://mega.nz/folder/abc123#789def_abcdef123",
        "Zorblax Station",
        "MegaCoNzFolder",
        package_id,
    )

    pyload_core.thread_manager.assign_job()

    pyload_core.files.delete_package(package_id)
    assert decrypter_thread.call_args.args[1].id == file_id
