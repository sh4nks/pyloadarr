import json

import pytest

from pyload.plugins.downloaders import MegaCoNz as plugin_module
from pyload.plugins.downloaders.MegaCoNz import MegaCrypto, get_info

KEY = (11, 22, 33, 44, 55, 66, 77, 88)
OTHER_KEY = (1, 2, 3, 4, 5, 6, 7, 8)
FOLDER_KEY = (9, 8, 7, 6)
OTHER_FOLDER_KEY = (5, 4, 3, 2)
LIST_FOLDER = [{"a": "f", "c": 1, "r": 1, "ca": 1, "ssl": 1}]


def link_key(key=KEY):
    return MegaCrypto.a32_to_base64(key)


def encrypted_name(name, key=KEY):
    attributes = b"MEGA" + json.dumps({"n": name}).encode()
    attributes += b"\0" * (-len(attributes) % 16)
    cipher_key = MegaCrypto.get_cipher_key(key)[0]
    return MegaCrypto.base64_encode(MegaCrypto.cbc_encrypt(attributes, cipher_key))


def file_node(handle, parent, name, size, folder_key=FOLDER_KEY):
    key = MegaCrypto.a32_to_base64(MegaCrypto.encrypt_key(KEY, folder_key))
    return {
        "h": handle,
        "p": parent,
        "t": 0,
        "s": size,
        "k": f"RootNode:{key}",
        "a": encrypted_name(name),
    }


def folder_node(handle, parent):
    return file_node(handle, parent, "Season 1", 0) | {"t": 1}


@pytest.fixture
def mega_api(monkeypatch):
    def answer_with(answer, folders={}):
        asked = []

        def get_url(url, get, post):
            asked.append((get.get("n"), json.loads(post)))
            return json.dumps(folders[get["n"]] if "n" in get else answer)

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
    assert asked == [(None, [{"a": "g", "p": "AbCd1234"}, {"a": "g", "p": "EfGh5678"}])]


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


def test_request_that_is_refused_is_no_answer_for_its_files_and_the_others_are_checked(
    mega_api,
):
    refused_folder = f"https://mega.nz/folder/FolderB2#{link_key(OTHER_FOLDER_KEY)}"
    folder = f"https://mega.nz/folder/FolderA1#{link_key(FOLDER_KEY)}"
    mega_api(
        -3,
        {
            "FolderB2": [],
            "FolderA1": [
                {
                    "f": [
                        folder_node("RootNode", "Outside1"),
                        file_node("FileAaa1", "RootNode", "Zorblax.Station.S01E01.mkv", 700),
                    ]
                }
            ],
        },
    )
    answers = []

    with pytest.raises(ValueError, match="-3"):
        for answer in get_info(
            [
                f"https://mega.nz/file/AbCd1234#{link_key()}",
                f"{refused_folder}/file/FileDdd4",
                f"{folder}/file/FileAaa1",
            ]
        ):
            answers.append(answer)

    assert answers == [
        ("Zorblax.Station.S01E01.mkv", 700, 2, f"{folder}/file/FileAaa1")
    ]


def test_files_of_folders_get_their_name_and_size_with_one_request_for_each_folder(
    mega_api,
):
    first_folder = f"https://mega.nz/folder/FolderA1#{link_key(FOLDER_KEY)}"
    second_folder = f"https://mega.co.nz/folder/FolderB2#{link_key(OTHER_FOLDER_KEY)}"
    public = f"https://mega.nz/file/AbCd1234#{link_key()}"
    asked = mega_api(
        [{"at": encrypted_name("Quux Report.pdf"), "s": 9}],
        {
            "FolderA1": [
                {
                    "f": [
                        folder_node("RootNode", "Outside1"),
                        folder_node("SubNode1", "RootNode"),
                        file_node("FileAaa1", "RootNode", "Zorblax.Station.S01E01.mkv", 700),
                        file_node("FileBbb2", "SubNode1", "Zorblax.Station.S01E02.mkv", 800),
                        file_node("FileCcc3", "RootNode", "Zorblax.Station.S01E03.mkv", 900),
                    ]
                }
            ],
            "FolderB2": [
                {
                    "f": [
                        folder_node("RootNode", "Outside2"),
                        file_node(
                            "FileDdd4", "RootNode", "Paper.Kites.mkv", 50, OTHER_FOLDER_KEY
                        ),
                    ]
                }
            ],
        },
    )

    assert list(
        get_info(
            [
                f"{first_folder}/file/FileBbb2",
                public,
                f"{second_folder}/file/FileDdd4",
                f"{first_folder}/file/FileAaa1",
            ]
        )
    ) == [
        ("Quux Report.pdf", 9, 2, public),
        ("Zorblax.Station.S01E01.mkv", 700, 2, f"{first_folder}/file/FileAaa1"),
        ("Zorblax.Station.S01E02.mkv", 800, 2, f"{first_folder}/file/FileBbb2"),
        ("Paper.Kites.mkv", 50, 2, f"{second_folder}/file/FileDdd4"),
    ]
    assert asked == [
        (None, [{"a": "g", "p": "AbCd1234"}]),
        ("FolderA1", LIST_FOLDER),
        ("FolderB2", LIST_FOLDER),
    ]


def test_only_the_folder_files_that_can_be_named_are_given_back(mega_api):
    listing = [
        {
            "f": [
                folder_node("RootNode", "Outside1"),
                file_node("FileAaa1", "RootNode", "Zorblax.Station.S01E01.mkv", 700),
                folder_node("FileEee5", "RootNode"),
            ]
        }
    ]
    answered = f"https://mega.nz/folder/FolderA1#{link_key(FOLDER_KEY)}/file/FileAaa1"
    asked = mega_api(
        [], {"FolderA1": listing, "FolderB2": listing, "FolderC3": [-9]}
    )

    assert list(
        get_info(
            [
                f"https://mega.nz/folder/FolderC3#{link_key(FOLDER_KEY)}/file/FileAaa1",
                f"https://mega.nz/folder/FolderB2#{link_key(OTHER_FOLDER_KEY)}/file/FileAaa1",
                f"https://mega.nz/folder/FolderD4#{link_key()}/file/FileAaa1",
                "https://mega.nz/folder/FolderE5#AAAAA/file/FileAaa1",
                f"https://mega.nz/folder/FolderA1#{link_key(FOLDER_KEY)}/file/FileGone",
                f"https://mega.nz/folder/FolderA1#{link_key(FOLDER_KEY)}/file/FileEee5",
                answered,
            ]
        )
    ) == [("Zorblax.Station.S01E01.mkv", 700, 2, answered)]
    assert [folder for folder, commands in asked] == ["FolderC3", "FolderB2", "FolderA1"]
