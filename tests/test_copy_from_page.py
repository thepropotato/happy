"""Part of a page is copied to the person word for word, and a page a plain fetch cannot open is read in Chrome."""

import pytest

from happy import tools
from happy.tools import web

POEM = "Menu\n\nThe Owl, a rhyme\n\nAn owl sat up in the old oak tree,\nhe looked at the moon — and he hooted at me.\n\nHoot, hoot!\nसुनो उल्लू\nHoot, hoot!\n\nMore rhymes like this"


@pytest.fixture
def page(monkeypatch):
    monkeypatch.setattr(web, "results", [{"title": "The Owl", "href": "https://example.com/owl", "text": POEM,
                                          "page": "https://example.com/owl", "price": ""}])
    monkeypatch.setattr(tools.handed, "value", {})


def test_the_part_they_want_is_copied_with_its_lines_and_source(page):
    said = web.copy_from_page(1, "an owl sat up in the", "hoot hoot")
    assert "Copied" in said and "don't repeat" in said and "moon" not in said
    copied = tools.handed.get()["https://example.com/owl"]
    assert copied.startswith("An owl sat up") and "सुनो उल्लू\nHoot, hoot!" in copied
    assert "Menu" not in copied and "More rhymes" not in copied and copied.endswith("https://example.com/owl")


def test_a_second_try_replaces_the_first(page):
    web.copy_from_page(1)
    web.copy_from_page(1, "Hoot", "सुनो उल्लू")
    assert list(tools.handed.get().values()) == ["Hoot, hoot!\nसुनो उल्लू\n\nhttps://example.com/owl"]


def test_words_that_are_not_there_copy_nothing(page):
    assert web.copy_from_page(1, "a line I made up").startswith("Error") and tools.handed.get() == {}


def test_a_page_a_plain_fetch_cannot_open_is_read_in_chrome(monkeypatch):
    from curl_cffi import requests
    from curl_cffi.requests.exceptions import RequestException

    def refuse(url, **kwargs):
        raise RequestException("SSL certificate problem. See the docs")

    monkeypatch.setattr(requests, "get", refuse)
    monkeypatch.setattr(web, "results", [{"title": "x", "href": "https://example.com/owl"}])
    words = "The owl sat up in the old oak tree. " * 12
    monkeypatch.setattr(web, "drawn", lambda url, budget=5000: f"<html><head><title>The Owl</title></head><body><p>{words}</p></body></html>")
    assert web.read_result(1).startswith("The Owl — https://example.com/owl")
    monkeypatch.setattr(web, "results", [{"title": "x", "href": "https://example.com/owl"}])
    monkeypatch.setattr(web, "drawn", lambda url, budget=5000: "")
    assert "SSL certificate problem" in web.read_result(1)


def test_a_sites_check_on_who_is_asking_is_not_its_page():
    words = "<p>This website uses a security service to protect itself, and shows this page while it checks. </p>" * 5
    assert web.readable(f"<html><head><title>Just a moment...</title></head><body>{words}</body></html>") == ""
    assert web.readable(f"<html><head><title>The Owl</title></head><body>{words}</body></html>")
