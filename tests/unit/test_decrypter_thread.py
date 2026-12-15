from pyload.core.threads.decrypter_thread import DecrypterThread


def test_decrypter_thread_that_is_finishing_has_no_active_file():
    thread = DecrypterThread.__new__(DecrypterThread)
    thread.active = False

    assert thread.get_active_files() == []
