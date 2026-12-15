"""Searching the web and reading what comes back, without opening anything on screen."""

import re
import socket
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
from pathlib import Path
from typing import Annotated

import httpx

from happy import paths
from happy.tools import Watch, changed, tool
from happy.tools.browser import text_of

# EACH ENGINE MISSES SOME QUERIES AND DDGS'S "AUTO" ASKS A RANDOM FEW, SO THEY ARE ASKED ONE AT A TIME UNTIL ONE ANSWERS.
# BING IS SWITCHED OFF INSIDE DDGS, AND ASKING FOR IT QUIETLY ASKED "AUTO" INSTEAD.
ENGINES = ("yahoo", "duckduckgo", "brave", "mojeek")
CHROMES = {
    "darwin": ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"],
    "win32": [r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"],
}.get(sys.platform, ["/usr/bin/google-chrome", "/usr/bin/chromium"])
AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"
one_chrome = threading.Lock()
LONGEST = 6000
# HOW MUCH OF A WATCHED PAGE IS COMPARED, AS FAR DOWN AS A LONG LISTING GOES.
WATCHED = 40000
# THE MOST THAT IS COPIED OUT OF A PAGE FOR THEM: PLENTY FOR A RECIPE OR A SONG, NOT A BOOK.
COPIED = 12000
# GOOGLE'S OWN LINK TO A RESULT, WHICH SHOWS A CHECK BEFORE THE PAGE.
GOTO = "https://www.google.com/goto"
# GOOGLE WRITES THAT STEP AS /goto, /go/v1/... OR /url?q=..., DEPENDING ON THE SYSTEM AND THE PAGE.
STEPS = re.compile(r"https://(?:www\.)?google\.[a-z.]+/(?:goto\b|go/|url\?)")


def google_step(href):
    return bool(STEPS.match(href or ""))
results = []
searched_at = 0.0
last_read = ""


def drawn(url, budget=5000):
    """A page as a Chrome nobody sees draws it, for one that shows nothing without JavaScript or turns a plain fetch away; "" when it cannot."""
    chrome = next((path for path in CHROMES if Path(path).exists()), None)
    if not chrome:
        return ""
    with one_chrome:
        try:
            return subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                                   f"--user-data-dir={paths.HOME / 'search-chrome'}", f"--user-agent={AGENT}",
                                   f"--virtual-time-budget={budget}", "--dump-dom", url],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25).stdout
        except (OSError, subprocess.TimeoutExpired):
            return ""


def google(query):
    """Google's answer and results, through Chrome, since Google shows nothing to a client without JavaScript."""
    page = drawn(str(httpx.URL("https://www.google.com/search", params={"q": query, "hl": "en"})))
    return google_page(page) if page else ("", [])


def google_page(page):
    """The AI overview and the numbered results on a Google results page."""
    import lxml.html

    doc = lxml.html.fromstring(page)
    for hidden in doc.xpath("//script|//style"):
        hidden.drop_tree()
    overview, found = "", []
    for heading in doc.xpath("//h3"):
        title = " ".join(heading.text_content().split())
        link = heading.xpath("ancestor::a[@href][1]")
        if not link:
            if not overview and "AI" in title:
                overview = " ".join(" ".join(heading.getparent().itertext()).split())[len(title):]
                # WHAT FOLLOWS THE ANSWER IS GOOGLE'S OWN BUTTONS AND SOURCE CARDS, NOT PART OF IT.
                overview = re.split(r"\s(?:Shared\s*\d+\s*files|Show all|AI responses may include mistakes)", overview)[0]
            continue
        href = link[0].get("href")
        # GOOGLE'S OWN ADDRESS, SOMETIMES RELATIVE; THE REAL ONE IS NOWHERE ON THE PAGE, SO address_of FOLLOWS IT.
        href = urllib.parse.urljoin("https://www.google.com/search", href.strip())
        block, body, host = link[0], "", ""
        while block.getparent() is not None and not body:
            block = block.getparent()
            words = " ".join(block.text_content().split()).replace(title, " ", 1)
            for cite in block.xpath(".//cite"):
                said = " ".join(cite.text_content().split())
                host = host or said.split("›")[0].strip().removeprefix("https://").removeprefix("www.")
                words = words.replace(said, " ")
            words = " ".join(words.split()).strip(" ·")
            if len(words) > 60:
                body = words[:300]
        found.append({"title": title, "href": href, "host": host, "body": body})
    return overview[:1500], found


def search(query):
    """Google's overview and results, or the first other engine that answers, without numbering them for read_result."""
    from ddgs import DDGS
    from ddgs.exceptions import DDGSException

    overview, found = google(query)
    for engine in ENGINES if not found else ():
        try:
            # ONLY FULL ADDRESSES ARE KEPT: A RELATIVE ONE CAN BE FOLLOWED ONLY BY THE ENGINE'S OWN SCRIPT.
            found = [r for r in DDGS(timeout=8).text(query, max_results=8, backend=engine)
                     if (r.get("href") or "").startswith(("https://", "http://"))]
        except DDGSException:
            continue
        if found:
            break
    return overview, found


def shown_address(result):
    """The page's own address when it is known, else its site and a word that the address is still to be had."""
    url = result.get("address") or result["href"]
    if google_step(url):
        return f"{result.get('host') or 'a site'} (read_result gives its link)"
    return url


@tool(say="Searching.", label="Searching for {query}")
def web_search(query: Annotated[str, "what to look up, in a few words"]):
    """Search the web to find out something: prices, news, facts, how-tos, anything not on this computer. Gives numbered results; read one with read_result."""
    global searched_at
    searched_at = time.monotonic()
    overview, found = search(query)
    if not found:
        return f"No search engine found anything for {query}. Try fewer or plainer words."
    tell_apart(found)
    for older in results:
        older.pop("fetched", None)
        older.pop("text", None)
    # NUMBERS CARRY ON FROM THE LAST SEARCH, SO EACH ONE MEANS A SINGLE PAGE FOR GOOD.
    first = len(results) + 1
    results.extend(found)
    lines = [f"{i}. {r.get('title', '')} — {shown_address(r)}\n   {r.get('body', '')}" for i, r in enumerate(found, first)]
    answer = f"Google's AI overview: {overview}\n\n" if overview else ""
    return answer + "\n".join(lines) + "\n\nThe snippets are short; read_result reads a whole page and gives its own link. A link in an answer is one of these, copied whole."


def own_title(page):
    """The title a page gives itself, which a result's listed title can leave out, like which language a video is in."""
    import html

    found = re.search(r"<title[^>]*>(.*?)</title>", page or "", re.S | re.I)
    return " ".join(html.unescape(found.group(1)).split()).removesuffix(" - YouTube") if found else ""


def tell_apart(found):
    """Each result renamed by its page's own title where that says more than Google's, like which language a video is in or a 1TB console."""
    from concurrent.futures import ThreadPoolExecutor

    from curl_cffi import requests
    from curl_cffi.requests.exceptions import RequestException

    def key(result):
        return re.sub(r"\s*(?:\.\.\.|…)\s*$", "", result.get("title", "")).removesuffix(" - YouTube")

    # GOOGLE'S LINKS ARE NOT FETCHED DIRECTLY, AND ONLY A FEW CAN BE FOLLOWED AT ONCE, SO ONLY RESULTS SHARING A TITLE ARE
    # FOLLOWED NOW, TO TELL THEM APART. THE REST ARE FOLLOWED ONE AT A TIME, WHEN OPENED OR READ.
    names = [key(r) for r in found]
    twins = [r["href"] for r, name in zip(found, names) if google_step(r["href"]) and not r.get("address") and names.count(name) > 1]
    leads = followed(twins[:4], wait=4)
    for result in found:
        result["address"] = leads.get(result["href"]) or result.get("address")

    def fetched(result):
        url = result.get("address") or ("" if google_step(result["href"]) else result["href"])
        if not url:
            return None
        try:
            return requests.get(url, impersonate="safari", timeout=4)
        except RequestException:
            return None

    with ThreadPoolExecutor(max(len(found), 1)) as pool:
        pages = list(pool.map(fetched, found))
    for result, name, page in zip(found, names, pages):
        if page is None:
            continue
        # KEPT, SO READING A RESULT RIGHT AFTER THE SEARCH DOES NOT FETCH IT AGAIN.
        result["fetched"] = page
        title, listed = own_title(page.text), words_of(name)
        # A TITLE HOLDING ALL OF GOOGLE'S AND MORE, LIKE "DISC EDITION - 1TB", SAYS MORE, AS DOES ANY REAL ONE WHEN RESULTS SHARE A TITLE; "REDDIT" SAYS LESS.
        if title and (listed < words_of(title) or names.count(name) > 1 and listed & words_of(title)):
            result["title"] = title


def followed(hrefs, wait=4):
    """Where Google results' links lead, by address, found by following them at once in the Chrome nobody sees: it passes the
    check a plain fetch gets instead of the page, and a link a plain fetch has asked for no longer leads anywhere."""
    chrome = next((path for path in CHROMES if Path(path).exists()), None)
    if not chrome or not hrefs:
        return {}
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    api, found = f"http://127.0.0.1:{port}/json", {}
    with one_chrome:
        try:
            browser = subprocess.Popen([chrome, "--headless=new", "--disable-gpu", "--mute-audio", "--no-first-run",
                                        "--no-default-browser-check", f"--user-data-dir={paths.HOME / 'search-chrome'}",
                                        f"--user-agent={AGENT}", f"--remote-debugging-port={port}", "about:blank"],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return {}
        try:
            ends, tabs = time.monotonic() + wait, {}
            while time.monotonic() < ends and len(found) < len(hrefs):
                time.sleep(0.25)
                try:
                    # ONE TAB PER LINK, OPENED ONCE CHROME ANSWERS; ITS DEBUGGING PORT SAYS WHICH ADDRESS EACH TAB IS ON,
                    # WHICH THE PAGE ITSELF MAY NOT.
                    for href in hrefs:
                        if href not in tabs:
                            tabs[href] = httpx.put(f"{api}/new?{href}", timeout=2).json()["id"]
                    open_now = {tab["id"]: tab.get("url", "") for tab in httpx.get(api, timeout=2).json()}
                except (httpx.HTTPError, ValueError, KeyError):
                    continue
                for href, tab in tabs.items():
                    url = open_now.get(tab, "")
                    if href not in found and url.startswith(("https://", "http://")) and "google." not in (httpx.URL(url).host or ""):
                        found[href] = url
                        try:
                            httpx.get(f"{api}/close/{tab}", timeout=2)
                        except httpx.HTTPError:
                            pass
            return found
        finally:
            browser.terminate()
            try:
                browser.wait(5)
            except subprocess.TimeoutExpired:
                browser.kill()


def address_of(result):
    """The address a result opens at: the page itself, never Google's /goto step, which shows "Verifying your request" first."""
    if not result.get("address") and google_step(result["href"]):
        # FOLLOWED IN CHROME, SINCE A PLAIN FETCH OF THIS LINK MAY GET GOOGLE'S CHECK INSTEAD OF A REDIRECT.
        result["address"] = followed([result["href"]]).get(result["href"])
    return result.get("address") or result["href"]


def words_of(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def listed(text):
    """The search result whose title and site hold every word of the text, when a result is named instead of numbered."""
    named = words_of(text)
    return next((r for r in reversed(results) if len(named) >= 2 and named <= words_of(f"{r.get('title', '')} {r.get('host', '')}")), None)


def version_asked(url, said):
    """The search result their words name, when the one about to open is another version of it, like the Kannada trailer when they said Hindi."""
    picked = next((r for r in results if url in (r.get("href"), r.get("address"))), None)
    if picked is None or not said:
        return None
    asked, mine = words_of(said), words_of(picked.get("title", ""))
    fit = lambda result: len(asked & words_of(result.get("title", "")))
    # ONLY A NEAR TWIN COUNTS, SO A TITLE THAT MERELY SHARES MORE OF THEIR WORDS, LIKE "OPEN IN THE YOUTUBE APP", NEVER TAKES OVER.
    twins = [r for r in results if r is not picked and len(mine & words_of(r.get("title", ""))) * 2 >= len(mine | words_of(r.get("title", "")))]
    best = max(twins, key=fit, default=None)
    return best if best and fit(best) > fit(picked) else None


PRICES = [r'priceToPay[^>]*class="aok-offscreen">\s*([^<]+?)\s*</span>',
          # SOME SHOPS KEEP THE PRICE ONLY IN THE PAGE'S DATA.
          r'"finalPrice"\s*:\s*([\d.]+)',
          r'"@type"\s*:\s*"Offer".{0,300}?"price"\s*:\s*"?([\d.,]+)',
          r'itemprop="price"[^>]*content="([\d.,]+)"',
          r'property="(?:og|product):price:amount"[^>]*content="([\d.,]+)"']


def stated_price(page):
    """The price a shop's page gives for itself, which text extraction drops along with the buy box."""
    for pattern in PRICES:
        found = re.search(pattern, page, re.S)
        if found:
            return found.group(1)
    return ""


class Unread(Exception):
    """A result whose page could not be read, with why in plain words."""


# THE TITLES OF THE PAGE A SITE PUTS IN FRONT OF ITS OWN WHILE IT CHECKS WHO IS ASKING.
GATE = re.compile(r"just a moment|attention required|security (?:check|verification)|are you (?:a )?(?:human|robot)|access denied", re.I)


def readable(html):
    """A page's words without its menus, or "" when it says next to nothing or is only a site's check on who is asking."""
    import trafilatura

    if not html or GATE.match(own_title(html) or ""):
        return ""
    text = trafilatura.extract(html, include_tables=True, favor_recall=True) or ""
    text = text if len(text) >= 200 else text_of(html)
    return text if len(text) >= 200 else ""


def opened(number):
    """The result with this number, read; Unread when there is none to read."""
    if not results:
        raise Unread("There are no search results yet; call web_search first.")
    if not 1 <= number <= len(results):
        raise Unread(f"There are only {len(results)} results; pick one from 1 to {len(results)}.")
    return read(results[number - 1])


def read(result):
    """A page with its own address, title and words filled in, given where it is as "href"; Unread when it cannot be had."""
    from curl_cffi import requests
    from curl_cffi.requests.exceptions import RequestException

    if result.get("text"):
        return result
    kept = result.pop("fetched", None)
    # WHAT THE SEARCH FETCHED IS THE PAGE ONLY IF IT GOT PAST GOOGLE.
    if kept is not None and "google." in (httpx.URL(str(kept.url)).host or ""):
        kept = None
    url, html, text, failure = address_of(result), "", "", ""
    # SHOPS TURN AWAY A PLAIN CLIENT; AMAZON LETS SAFARI'S LOOK THROUGH AND BLOCKS CHROME'S, SO SAFARI GOES FIRST.
    for browser in ("safari", "chrome"):
        try:
            page, kept = kept or requests.get(url, impersonate=browser, timeout=15), None
        except RequestException as error:
            failure = f"Could not reach {url}: {str(error).split('. See ')[0]}."
            continue
        url, failure = str(page.url), f"Could not read {url}: the site sent no readable text (status {page.status_code})."
        html = page.text if page.status_code < 400 else ""
        text = readable(html)
        # A PAGE THAT MENTIONS A CAPTCHA MAY BE ONLY THAT, SO THE OTHER BROWSER'S LOOK IS TRIED BEFORE SETTLING FOR IT.
        if text and "captcha" not in html[:20000].lower():
            break
    if not text:
        # A SITE WITH A HALF-INSTALLED CERTIFICATE, OR ONE DRAWN BY SCRIPT, STILL OPENS IN A REAL BROWSER, AS IT WILL ON THEIR PHONE.
        html = drawn(url)
        text = readable(html)
    if not text:
        raise Unread(f"{failure} Try another result. If this is the one that matters, offer to open it in their own browser, where they may be signed in.")
    # THE PAGE'S OWN TITLE SAYS MORE THAN THE LISTED ONE, LIKE WHICH LANGUAGE A VIDEO IS IN.
    result.update(title=own_title(html) or result.get("title", ""), text=text, page=url, price=stated_price(html))
    if "google." not in (httpx.URL(url).host or ""):
        result["address"] = url
    return result


def pinned(args):
    """The page a reminder is to watch, by its own address, since a result's number means nothing later."""
    try:
        page = opened(args["number"]) if args.get("number") else read({"href": args.get("address") or ""})
    except Unread as problem:
        raise LookupError(str(problem)) from None
    return page["title"] or page["page"], {"address": page["page"]}


def page_news(event):
    try:
        page = read({"href": event["args"]["address"]})
    except Unread:
        return None
    now = (f"Price: {page['price']}\n" if page["price"] else "") + page["text"][:WATCHED]
    return changed(event["state"], now) if event["state"] else "", now


@tool(say="Reading that page.", label="Reading result {number}", watch=Watch(300, pin=pinned, news=page_news))
def read_result(
    number: Annotated[int, "the result's number from web_search; 0 when giving an address"] = 0,
    address: Annotated[str, "or the page's full address, when they gave it or a tool showed it"] = "",
):
    """Read one page, by its number from web_search or its address, when the snippets do not hold the answer, or to get the page's own link."""
    global last_read
    try:
        page = opened(number) if number or not address else read({"href": address})
    except Unread as problem:
        return str(problem)
    last_read = page["page"]
    heading = f"{page['title']} — {page['page']}" + (f"\nThe page's own price: {page['price']}" if page["price"] else "")
    return f"{heading}\n\n{page['text'][:LONGEST]}"


def passage(text, starts="", ends=""):
    """The part of the text from one quoted phrase to the end of the line holding another, or None when a phrase is not there.
    Only letters and digits are compared, since a quote seldom keeps a page's spacing and punctuation."""
    spots = [i for i, c in enumerate(text) if c.isalnum() or unicodedata.category(c).startswith("M")]
    flat = "".join(text[i].lower()[:1] for i in spots)
    plain = lambda words: "".join(c.lower()[:1] for c in words if c.isalnum() or unicodedata.category(c).startswith("M"))
    first, last = plain(starts), plain(ends)
    if not spots:
        return None
    found = [m.start() for m in re.finditer(f"(?={re.escape(first)})", flat)] if first else [0]
    if not found:
        return None
    # A PART STARTS WITH A LINE, SO A PHRASE THAT OPENS ONE COUNTS BEFORE THE SAME LETTERS INSIDE ANOTHER.
    opens = lambda at: not at or "\n" in text[spots[at - 1]:spots[at]]
    begin = next((at for at in found if opens(at)), found[0])
    # THE LAST TIME IT COMES: A SONG'S CLOSING LINE IS OFTEN ITS CHORUS, WHICH CAME BEFORE.
    close = flat.rfind(last, begin) if last else len(flat) - 1
    if close < 0:
        return None
    stop = spots[close + len(last) - 1] if last else spots[-1]
    line = text.find("\n", stop)
    return text[spots[begin]:line if line >= 0 else len(text)].strip()


@tool(say="Copying it out.", label="Copying from result {number}")
def copy_from_page(
    number: Annotated[int, "the result's number from web_search"],
    starts: Annotated[str, "the first few words of the part wanted, exactly as read_result showed them; empty for the top of the page"] = "",
    ends: Annotated[str, "the last few words of it, exactly as shown; empty for the end of the page"] = "",
):
    """Copy text from a web page to them, as they would in their own browser: a recipe, an address, a poem, a passage of an article. Use it for "copy the recipe", "give me the text". Find the page with web_search, see with read_result where the part starts and ends, then call this. The page's own words appear under your answer by themselves, with their source, so you write none of them."""
    from happy import tools

    try:
        page = opened(number)
    except Unread as problem:
        return str(problem)
    part = passage(page["text"], starts, ends)
    if not part:
        return "Error: those words are not on the page in that order. Read the page again and quote how the part starts and ends exactly."
    held = tools.handed.get()
    if held is None:
        return "Error: there is no answer under way to put it under."
    # ONE PAGE IS GIVEN ONCE A TURN: A SECOND TRY AT THE SAME ONE CORRECTS THE FIRST.
    held[page["page"]] = f"{part[:COPIED]}\n\n{page['page']}"
    return f"Copied {len(part.splitlines())} lines from {page['title']}. They are under your answer already, with the link; don't repeat any of it."
