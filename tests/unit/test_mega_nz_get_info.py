import json

import pytest

from pyload.plugins.downloaders import MegaCoNz as plugin_module
from pyload.plugins.downloaders.MegaCoNz import MegaCrypto, get_info

KEY = (11, 22, 33, 44, 55, 66, 77, 88)
OTHER_KEY = (1, 2, 3, 4, 5, 6, 7, 8)


def link_key(key=KEY):
    return MegaCrypto.a32_to_base64(key)


def encrypted_name(name, key=KEY):
    attributes = b"MEGA" + json.dumps({"n": name}).encode()
    attributes += b"\0" * (-len(attributes) % 16)
    cipher_key = MegaCrypto.get_cipher_key(key)[0]
    return MegaCrypto.base64_encode(MegaCrypto.cbc_encrypt(attributes, cipher_key))


@pytest.fixture
def mega_api(monkeypatch):
    def answer_with(answer):
        asked = []

        def get_url(url, get, post):
            asked.append(json.loads(post))
            return json.dumps(answer)

        monkeypatch.setattr(plugin_module, "get_url", get_url)
        return asked

    return answer_with


def test_public_files_get_their_name_and_size_with_one_request(mega_api):
    first = f"https://mega.nz/file/AbCd1234#{link_key()}"
    second = f"https://mega.co.nz/#!EfGh5678!{link_key()}"
    asked = mega_api(
        [
            {"at": encrypted_name("Zorblax.Station.1080p.mkv"), "s": 700},
            {"at": encrypted_name("Quux Report.pdf"), "s": 9},
        ]
    )

    assert list(get_info([first, second])) == [
        ("Zorblax.Station.1080p.mkv", 700, 2, first),
        ("Quux Report.pdf", 9, 2, second),
    ]
    assert asked == [[{"a": "g", "p": "AbCd1234"}, {"a": "g", "p": "EfGh5678"}]]


def test_only_the_files_that_were_answered_are_given_back(mega_api):
    gone = f"https://mega.nz/file/AbCd1234#{link_key()}"
    wrong_key = f"https://mega.nz/file/EfGh5678#{link_key(OTHER_KEY)}"
    short_key = "https://mega.nz/file/IjKl9012#AAAAAQAAAAI"
    cut_off_key = "https://mega.nz/file/MnOp3456#AAAAA"
    answered = f"https://mega.co.nz/#!QrSt7890!{link_key()}"
    named = {"at": encrypted_name("Zorblax.Station.1080p.mkv"), "s": 700}
    mega_api([-9, named, named, named, named])

    assert list(get_info([gone, wrong_key, short_key, cut_off_key, answered])) == [
        ("Zorblax.Station.1080p.mkv", 700, 2, answered)
    ]


def test_request_that_is_refused_as_a_whole_is_no_answer_for_its_files(mega_api):
    mega_api(-3)

    with pytest.raises(ValueError, match="-3"):
        list(get_info([f"https://mega.nz/file/AbCd1234#{link_key()}"]))


def test_file_of_a_folder_is_not_asked_for(mega_api):
    link = f"https://mega.nz/folder/AbCd1234#{link_key()}/file/EfGh5678"
    asked = mega_api([])

    assert list(get_info([link])) == []
    assert asked == []
