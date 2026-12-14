from base64 import b64encode

from pyload.plugins.addons.Base64Links import decode_links

LINK = "https://nova.example/file/AbCd123"


def encoded(text):
    return b64encode(text.encode()).decode()


def test_base64_encoded_link_is_decoded():
    assert decode_links(encoded(LINK)) == [LINK]


def test_link_that_was_encoded_twice_is_decoded():
    assert decode_links(encoded(encoded(LINK))) == [LINK]


def test_several_links_encoded_as_one_text_are_all_decoded():
    magnet = "magnet:?xt=urn:btih:0123456789abcdef"

    assert decode_links(encoded(f"{LINK}\r\n\n{magnet} ")) == [LINK, magnet]


def test_url_safe_base64_without_padding_is_decoded():
    link = "https://nova.example/f?id=~~~?~"

    assert decode_links("aHR0cHM6Ly9ub3ZhLmV4YW1wbGUvZj9pZD1-fn4_fg") == [link]


def test_base64_of_a_text_with_more_than_links_is_kept():
    not_only_links = encoded(encoded(f"{LINK} Zorblax Station S01"))

    assert decode_links(not_only_links) == [not_only_links]


def test_word_in_the_base64_alphabet_is_kept():
    assert decode_links("Zorblax") == ["Zorblax"]
