"""A version asked for by name, like the Hindi trailer, opens that version and not its twin listed above it."""

from happy import tools
from happy.tools import apps, web

KANNADA = {"title": "Kantara Chapter 1 Official Trailer (Kannada) | Rishab Shetty", "href": "https://www.youtube.com/watch?v=Gx81NcPq2Lk", "host": "youtube.com"}
HINDI = {"title": "Kantara Chapter 1 Official Trailer (Hindi) | Rishab Shetty", "href": "https://www.youtube.com/watch?v=Hm42TbVw9Zs", "host": "youtube.com"}
APP = {"title": "Open in the YouTube app", "href": "https://www.youtube.com/app", "host": "youtube.com"}


class Page:
    def __init__(self, text, url="https://www.youtube.com/", history=()):
        self.text, self.url, self.history = text, url, list(history)
        self.headers, self.status_code = {}, 200


def opening(monkeypatch, where, said, found):
    opened = []
    monkeypatch.setattr(web, "results", [dict(r) for r in found])
    monkeypatch.setattr(apps.native, "open_path", lambda path, **kwargs: opened.append(path))
    monkeypatch.setattr(apps.webbrowser, "open", opened.append)
    tools.asked.set(said)
    return apps.open_link(where), opened


def test_results_listed_under_one_title_are_named_by_their_pages(monkeypatch):
    from curl_cffi import requests

    pages = {KANNADA["href"]: KANNADA["title"], HINDI["href"]: HINDI["title"]}
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: Page(f"<title>{pages[url]} - YouTube</title>" if url in pages else "<html></html>"))
    found = [dict(r, title="Kantara Chapter 1 | Hombale Films - YouTube") for r in (KANNADA, HINDI)] + [dict(APP)]
    web.tell_apart(found)
    assert [r["title"] for r in found] == [KANNADA["title"], HINDI["title"], APP["title"]]


def test_a_video_google_retitled_is_named_by_its_page(monkeypatch):
    from curl_cffi import requests

    # GOOGLE LISTED THE TELUGU AND TAMIL VIDEOS UNDER ONE CAST LINE; ONLY THEIR PAGES SAID WHICH WAS WHICH.
    telugu, tamil = "https://www.google.com/goto?url=CAESYw", "https://www.google.com/goto?url=CAESYx"
    videos = {telugu: "https://www.youtube.com/watch?v=Vr1Ah8Kx2Qw", tamil: "https://www.youtube.com/watch?v=Tm7Bc3Ly4Rx"}
    titles = {videos[telugu]: "Veera Veera Lyrical (Telugu) | OM | Dhanush | Mammootty | Sai Pallavi", videos[tamil]: "Veera Veera Lyrical (Tamil) | OM | Dhanush | Mammootty | Sai Pallavi"}
    asked = []
    monkeypatch.setattr(web, "followed", lambda hrefs, wait=4: asked.extend(hrefs) or {h: videos[h] for h in hrefs})
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: Page(f"<title>{titles[url]} - YouTube</title>", url))
    found = [{"title": "OM | Dhanush | Mammootty", "href": href, "host": "36L+ views", "body": "YouTube · Divo Music 3:59"} for href in (telugu, tamil)]
    found.append({"title": "OM movie review", "href": "https://www.google.com/goto?url=CAESZz", "host": "imdb.com"})
    web.tell_apart(found)
    assert [r["title"] for r in found[:2]] == [titles[videos[telugu]], titles[videos[tamil]]]
    # A RESULT WITH A TITLE OF ITS OWN IS LEFT FOR WHEN IT IS OPENED: FOLLOWING EVERY ONE MADE EACH SEARCH TEN SECONDS SLOWER.
    assert asked == [telugu, tamil] and "fetched" not in found[2]


def test_a_google_result_opens_the_page_it_leads_to(monkeypatch):
    from curl_cffi import requests

    # OPENED AS IS, GOOGLE'S /goto LINK SHOWED "VERIFYING YOUR REQUEST" BEFORE EVERY PAGE.
    video, goto = "https://www.youtube.com/watch?v=jfKfPfyJRdk", "https://www.google.com/goto?url=CAESZg"
    fetches = []
    monkeypatch.setattr(web, "followed", lambda hrefs, wait=4: {goto: video} if goto in hrefs else {})
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: fetches.append(url) or Page("<title>lofi hip hop radio - YouTube</title>", video))
    found = [{"title": "lofi hip hop radio", "href": goto, "host": "youtube.com"}]
    web.tell_apart(found)
    _, opened = opening(monkeypatch, "1", "open lofi girl", found)
    # GOOGLE'S LINK IS NEVER FETCHED, WHICH LEAVES IT LEADING NOWHERE; IT IS FOLLOWED AS IT OPENS.
    assert opened == [video] and fetches == []


def test_a_google_link_not_followed_is_never_fetched(monkeypatch):
    from curl_cffi import requests

    goto = "https://www.google.com/goto?url=CAESiw"
    monkeypatch.setattr(web, "followed", lambda hrefs, wait=4: {})
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: (_ for _ in ()).throw(AssertionError("fetched " + url)))
    found = [{"title": "Sony India Store", "href": goto, "host": "amazon.in"}]
    web.tell_apart(found)
    assert not found[0].get("address") and "fetched" not in found[0]


def test_other_engines_results_open_their_own_address(monkeypatch):
    from curl_cffi import requests

    # A LOGIN WALL OR CONSENT PAGE A BOT IS SENT TO IS NOT THE PAGE THEY WANT.
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: Page("<title>Log in</title>", "https://www.instagram.com/accounts/login/"))
    found = [{"title": "Virat Kohli", "href": "https://www.instagram.com/virat.kohli/", "host": "instagram.com"}]
    web.tell_apart(found)
    _, opened = opening(monkeypatch, "1", "open virat's instagram", found)
    assert opened == ["https://www.instagram.com/virat.kohli/"]


def test_a_consent_page_does_not_rename_a_result(monkeypatch):
    from curl_cffi import requests

    monkeypatch.setattr(requests, "get", lambda url, **kwargs: Page("<title>Before you continue to YouTube</title>"))
    found = [dict(KANNADA)]
    web.tell_apart(found)
    assert found[0]["title"] == KANNADA["title"]


def test_a_page_title_that_says_less_never_replaces_googles(monkeypatch):
    from curl_cffi import requests

    pages = {"https://www.amazon.in/dp/B0CY5HVDS2": "Sony PlayStation5 Gaming Console (Slim) | Disc Edition - 1TB : Amazon.in: Video Games",
             "https://www.reddit.com/r/PS5/comments/1": "Reddit"}
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: Page(f"<title>{pages[url]}</title>"))
    found = [{"title": "Sony PlayStation5 Gaming Console (Slim) | Disc Edition", "href": "https://www.amazon.in/dp/B0CY5HVDS2"},
             {"title": "I ordered PS5 Slim Disc Edition from Amazon but ...", "href": "https://www.reddit.com/r/PS5/comments/1"}]
    web.tell_apart(found)
    assert [r["title"] for r in found] == [pages["https://www.amazon.in/dp/B0CY5HVDS2"], "I ordered PS5 Slim Disc Edition from Amazon but ..."]


def test_a_result_read_right_after_the_search_is_not_fetched_again(monkeypatch):
    from curl_cffi import requests

    fetches = []
    words = "The PlayStation 5 Slim with a 1TB drive. " * 20

    def get(url, **kwargs):
        fetches.append(url)
        page = Page(f"<html><head><title>PS5 Slim 1TB</title></head><body><p>{words}</p></body></html>")
        page.url, page.status_code = url, 200
        return page

    monkeypatch.setattr(requests, "get", get)
    found = [{"title": "PS5 Slim", "href": "https://www.amazon.in/dp/B0CY5HVDS2"}]
    web.tell_apart(found)
    monkeypatch.setattr(web, "results", found)
    assert web.read_result(1).startswith("PS5 Slim 1TB") and len(fetches) == 1


def test_the_version_they_named_opens_instead_of_its_twin(monkeypatch):
    said, opened = opening(monkeypatch, KANNADA["href"], "open the hindi one for me", [KANNADA, HINDI])
    assert opened == [HINDI["href"]] and "(Hindi)" in said


def test_the_version_picked_opens_when_it_is_the_one_named(monkeypatch):
    _, opened = opening(monkeypatch, "1", "open the kannada trailer", [KANNADA, HINDI])
    assert opened == [KANNADA["href"]]
    _, opened = opening(monkeypatch, "1", "open the first one", [KANNADA, HINDI])
    assert opened == [KANNADA["href"]]


def test_a_result_that_only_shares_their_words_never_takes_over(monkeypatch):
    _, opened = opening(monkeypatch, "1", "open the kantara trailer in the youtube app", [KANNADA, APP])
    assert opened == [KANNADA["href"]]


def test_a_result_named_by_its_title_opens_the_result(monkeypatch):
    _, opened = opening(monkeypatch, "Kantara Chapter 1 Official Trailer (Hindi)", "open the hindi trailer", [KANNADA, HINDI])
    assert opened == [HINDI["href"]]


def test_a_site_or_other_words_still_open_as_before(monkeypatch):
    _, opened = opening(monkeypatch, "youtube.com", "open youtube", [KANNADA, HINDI])
    assert opened == ["https://youtube.com"]
    _, opened = opening(monkeypatch, "lofi music", "open lofi music", [KANNADA, HINDI])
    assert opened == ["https://www.google.com/search?q=lofi+music"]


def test_a_google_link_the_search_could_not_follow_is_followed_when_opened(monkeypatch):
    # GOOGLE ANSWERED THE SEARCH'S FETCH WITH ITS CHECK, SO THE IMDB PAGE OPENED BEHIND "VERIFYING YOUR REQUEST".
    followed = []
    imdb, goto = "https://www.imdb.com/title/tt39309264/", "https://www.google.com/goto?url=CAESYQ"
    monkeypatch.setattr(web, "followed", lambda hrefs, wait=4: followed.extend(hrefs) or {goto: imdb})
    found = [{"title": "Crazy Kalyanam (2026)", "href": goto, "host": "imdb.com"}]
    _, opened = opening(monkeypatch, "1", "open the imdb page for crazy kalyanam", found)
    assert opened == [imdb] and followed == [goto]


def test_a_google_link_that_cannot_be_followed_still_opens(monkeypatch):
    goto = "https://www.google.com/goto?url=CAESYQ"
    monkeypatch.setattr(web, "followed", lambda hrefs, wait=4: {})
    _, opened = opening(monkeypatch, "1", "open the first one", [{"title": "Crazy Kalyanam", "href": goto, "host": "imdb.com"}])
    assert opened == [goto]


def test_other_engines_links_are_never_followed(monkeypatch):
    monkeypatch.setattr(web, "followed", lambda hrefs, wait=4: (_ for _ in ()).throw(AssertionError("followed")))
    _, opened = opening(monkeypatch, "1", "open the kantara trailer", [KANNADA])
    assert opened == [KANNADA["href"]]


def test_a_windows_google_link_opens_the_page_it_leads_to(monkeypatch):
    # ON WINDOWS GOOGLE GAVE /go/v1/... LINKS, AND EACH OPENED AS A GOOGLE SEARCH FOR ITS OWN PATH.
    page = '<div><a href="\n/go/v1/ASx7vl484x"><h3>lofi hip hop radio</h3></a><cite>https://www.youtube.com</cite></div>'
    _, found = web.google_page(page)
    step = found[0]["href"]
    assert step == "https://www.google.com/go/v1/ASx7vl484x" and web.google_step(step)
    video = "https://www.youtube.com/watch?v=jfKfPfyJRdk"
    monkeypatch.setattr(web, "followed", lambda hrefs, wait=4: {step: video} if step in hrefs else {})
    _, opened = opening(monkeypatch, "1", "open the lofi stream", found)
    assert opened == [video]


def test_only_googles_own_steps_are_followed():
    assert web.google_step("https://www.google.com/goto?url=CAES")
    assert web.google_step("https://www.google.co.in/url?q=https://imdb.com")
    assert not web.google_step("https://www.youtube.com/watch?v=go")
    assert not web.google_step("https://www.google.com/maps/place/x")
