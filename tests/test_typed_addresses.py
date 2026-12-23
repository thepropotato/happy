"""A page past a site's front door opens only when somebody gave its address or a tool showed it."""

import pytest
from happy import tools
from happy.tools import apps, web


def check(where, said, shown=(), held=()):
    tools.seen.set(list(shown))
    web.results = [{"href": h} for h in held]
    original = tools.said_lately
    tools.said_lately = lambda: said
    try:
        return apps.typed_address({"where": where})
    finally:
        tools.said_lately = original
        web.results = []


def test_a_video_id_from_memory_is_turned_away():
    refused = check("https://www.youtube.com/watch?v=ZlZtB9u5X5I", "can you open the video song for touch me?")
    assert refused and refused.startswith("Error") and "web_search" in refused and '"youtube"' in refused
    assert check("https://www.imdb.com/title/tt1047316/", "open the imdb page for dhoom 2")
    assert check("instagram.com/p/xxxx", "open the instagram post where virat kohli announced his retirement")


def test_sites_searches_and_their_own_words_open():
    assert check("youtube.com", "open youtube") is None
    assert check("https://www.youtube.com/results?search_query=touch+me+dhoom+2", "open touch me") is None
    assert check("github.com/ollama/ollama/issues", "open the github issues for ollama") is None
    assert check("youtube.com/@lofigirl", "open the lofi girl channel") is None
    assert check("Touch Me Dhoom 2 video song", "open touch me") is None


def test_an_address_they_gave_or_a_tool_showed_opens():
    assert check("https://www.youtube.com/watch?v=jfKfPfyJRdk", "open https://www.youtube.com/watch?v=jfkfpfyjrdk") is None
    assert check("https://en.wikipedia.org/wiki/Dhoom_2_(soundtrack)", "open it",
                 ["Dhoom 2 (soundtrack) — https://en.wikipedia.org/wiki/Dhoom_2_(soundtrack)"]) is None
    assert check("https://www.youtube.com/watch?v=Qm3Lp7Tz0aE", "open it", held=["https://www.youtube.com/watch?v=Qm3Lp7Tz0aE"]) is None


def test_an_unknown_backend_goes_ahead():
    assert check("https://www.youtube.com/watch?v=ZlZtB9u5X5I", None) is None


def test_a_placeholder_for_an_id_is_turned_away():
    assert check("https://www.instagram.com/p/Cy", "open the instagram post where virat kohli announced his retirement")
    assert check("https://github.com/ollama/??", "open the github issue about ollama")
    assert check("https://open.spotify.com/track/...", "open blinding lights on spotify", ["https://open.spotify.com/track/7tR0bQ2p8yLdQvYv3c1KxW"])
    assert check("https://...", "show me elon musk's latest tweet")


def test_the_first_letters_of_a_real_id_are_turned_away():
    page = ["Veera Veera Lyrical (Telugu) — https://www.youtube.com/watch?v=yfHDJWWm0LE"]
    assert check("https://www.youtube.com/watch?v=yfHD...", "open the tamil lyric video on youtube", page)
    assert check("https://www.youtube.com/watch?v=yfHD", "open the tamil lyric video on youtube", page)
    assert check("https://www.youtube.com/watch?v=yfHDJWWm0LE", "open the tamil lyric video on youtube", page) is None
    assert check("https://www.youtube.com/watch?v=YfHDJWWm0LE", "open the tamil lyric video on youtube", page)


def test_where_a_google_result_leads_opens():
    web.results = [{"href": "https://www.google.com/goto?url=CAESZg", "address": "https://www.youtube.com/watch?v=jfKfPfyJRdk"}]
    original = tools.said_lately
    tools.said_lately = lambda: "open that lofi video again"
    tools.seen.set([])
    try:
        assert apps.typed_address({"where": "https://www.youtube.com/watch?v=jfKfPfyJRdk"}) is None
    finally:
        tools.said_lately = original
        web.results = []


def test_a_page_opens_at_the_part_they_want(monkeypatch):
    from happy import tools
    from happy.tools import apps, web

    opened = []
    monkeypatch.setattr(web, "results", [{"title": "The Owl", "href": "https://example.com/owl", "address": "https://example.com/owl"}])
    monkeypatch.setattr(apps.sys, "platform", "win32")
    monkeypatch.setattr(apps.webbrowser, "open", opened.append)
    before = tools.asked.set("show me the lyrics of the owl song")
    try:
        assert apps.open_link("1", "An owl - sat up").startswith("Opened The Owl")
    finally:
        tools.asked.reset(before)
    assert opened == ["https://example.com/owl#:~:text=An%20owl%20%2D%20sat%20up"]


@pytest.fixture
def owl(monkeypatch):
    from happy.tools import apps, web

    opened = []
    monkeypatch.setattr(web, "results", [{"title": "The Owl", "href": "https://example.com/owl", "address": "https://example.com/owl"}])
    monkeypatch.setattr(apps.sys, "platform", "win32")
    monkeypatch.setattr(apps.webbrowser, "open", opened.append)
    return opened


def saying(words, *args, **named):
    from happy import tools
    from happy.tools import apps

    before = tools.asked.set(words)
    try:
        return apps.open_link(*args, **named)
    finally:
        tools.asked.reset(before)


def test_a_link_for_the_phone_opens_nothing_here(owl):
    assert saying("send me the owl song", "1", "An owl", on_screen=False).endswith("https://example.com/owl#:~:text=An%20owl") and owl == []


def test_a_yes_to_an_offer_to_open_a_page_opens_it(owl):
    from happy import history

    assert saying("yes please", "1").startswith("Nothing opened")
    history.finish(history.begin("what does it say", "spoken"), "It needs your sign-in. Want me to open it in your Chrome?", [], 1.0)
    assert saying("what else is there", "1").startswith("Nothing opened")
    assert saying("yes please", "1").startswith("Opened") and len(owl) == 1


@pytest.mark.parametrize("words", ["Can you order a chicken biryani from Paradise right now?", "please sign into Prime",
                                   "book it on Swiggy to my home address", "are these free? if yes, open the first one"])
def test_a_request_to_get_something_done_on_a_site_opens_it(owl, words):
    assert saying(words, "1").startswith("Opened")


@pytest.mark.parametrize("words", ["Where can I watch Inception in Telugu?", "Happy, is the moon a star?",
                                   "how far is the nearest store from here", "Can you tell me? When is it releasing?"])
def test_a_question_opens_nothing(owl, words):
    assert saying(words, "1").startswith("Nothing opened") and owl == []
