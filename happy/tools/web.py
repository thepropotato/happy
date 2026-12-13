"""Searching the web and reading what comes back, without opening anything on screen."""

import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Annotated

import httpx

from happy import paths
from happy.tools import tool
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
# GOOGLE'S OWN LINK TO A RESULT, WHICH OPENED AS IS SHOWS "VERIFYING YOUR REQUEST" BEFORE THE PAGE.
GOTO = "https://www.google.com/goto"
# WINDOWS GOT /go/v1/... LINKS INSTEAD OF /goto, AND OLDER PAGES /url?q=...; ALL OF THEM ARE GOOGLE'S STEP BEFORE THE PAGE.
STEPS = re.compile(r"https://(?:www\.)?google\.[a-z.]+/(?:goto\b|go/|url\?)")


def google_step(href):
    return bool(STEPS.match(href or ""))
results = []
searched_at = 0.0
last_read = ""


def google(query):
    """Google's answer and results, from a Chrome nobody sees, since Google shows nothing to a client without JavaScript."""
    chrome = next((path for path in CHROMES if Path(path).exists()), None)
    if not chrome:
        return "", []
    url = str(httpx.URL("https://www.google.com/search", params={"q": query, "hl": "en"}))
    with one_chrome:
        try:
            page = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                                   f"--user-data-dir={paths.HOME / 'search-chrome'}", f"--user-agent={AGENT}",
                                   "--virtual-time-budget=5000", "--dump-dom", url],
                                  capture_output=True, text=True, timeout=25).stdout
        except (OSError, subprocess.TimeoutExpired):
            return "", []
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
                # WHAT FOLLOWS THE ANSWER IS GOOGLE'S OWN BUTTONS AND SOURCE CARDS, READ OUT AS IF THEY WERE THE ANSWER.
                overview = re.split(r"\s(?:Shared\s*\d+\s*files|Show all|AI responses may include mistakes)", overview)[0]
            continue
        href = link[0].get("href")
        # GOOGLE'S OWN /goto ADDRESS; THE REAL ONE IS NOWHERE ON THE PAGE, SO address_of FOLLOWS IT.
        # ON WINDOWS A RELATIVE /go/v1/... LINK STAYED RELATIVE AND OPENED AS A GOOGLE SEARCH FOR ITS OWN PATH.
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
            # BRAVE GAVE /go/v1/... LINKS THAT ONLY ITS OWN SCRIPT CAN FOLLOW; OPENED, EACH BECAME A GOOGLE SEARCH ON SCREEN.
            found = [r for r in DDGS(timeout=8).text(query, max_results=8, backend=engine)
                     if (r.get("href") or "").startswith(("https://", "http://"))]
        except DDGSException:
            continue
        if found:
            break
    return overview, found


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
    # NUMBERS CARRY ON FROM THE LAST SEARCH; "2" HAD MEANT THE FLIPKART PAGE IT READ, AND A LATER SEARCH HANDED "2" TO AN AMAZON ONE.
    first = len(results) + 1
    results.extend(found)
    lines = [f"{i}. {r.get('title', '')} — {r.get('host') or httpx.URL(r['href']).host}\n   {r.get('body', '')}" for i, r in enumerate(found, first)]
    answer = f"Google's AI overview: {overview}\n\n" if overview else ""
    return answer + "\n".join(lines) + "\n\nThe snippets are short; read_result reads a whole page."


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

    # A GOOGLE LINK FETCHED AS IT IS GOT GOOGLE'S CHECK AND STOPPED LEADING ANYWHERE, AND GOOGLE LETS ONLY A FEW BE FOLLOWED AT
    # ONCE, SO ONLY RESULTS SHARING A TITLE, LIKE THE TELUGU AND TAMIL VIDEOS, ARE FOLLOWED NOW TO TELL THEM APART. THE REST
    # ARE FOLLOWED ONE AT A TIME, WHEN OPENED OR READ.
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
                    # WHICH THE PAGE ITSELF MAY NOT SAY, AS IMDB'S DID NOT.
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
        # A PLAIN FETCH OF THE LINK, AT SEARCH TIME, OFTEN GOT GOOGLE'S CHECK INSTEAD OF A REDIRECT; THE IMDB PAGE OPENED BEHIND IT.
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
          # FLIPKART KEEPS ITS PRICE ONLY IN THE PAGE'S DATA, SO A ₹44,990 PS5 WAS QUOTED FROM GOOGLE'S OVERVIEW AND DOUBTED.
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


@tool(say="Reading that page.", label="Reading result {number}")
def read_result(number: Annotated[int, "the result's number from web_search"]):
    """Read one page from the last web_search, by its number, when the snippets do not hold the answer."""
    import trafilatura
    from curl_cffi import requests
    from curl_cffi.requests.exceptions import RequestException

    if not results:
        return "There are no search results yet; call web_search first."
    if not 1 <= number <= len(results):
        return f"There are only {len(results)} results; pick one from 1 to {len(results)}."
    kept = results[number - 1].pop("fetched", None)
    # WHAT THE SEARCH FETCHED IS ONLY THE PAGE WHEN IT GOT THERE; GOOGLE OFTEN ANSWERS ITS OWN LINK WITH "VERIFYING YOUR REQUEST".
    if kept is not None and "google." in (httpx.URL(str(kept.url)).host or ""):
        kept = None
    url = address_of(results[number - 1])
    # SHOPS TURN AWAY A PLAIN CLIENT; AMAZON LETS SAFARI'S LOOK THROUGH AND BLOCKS CHROME'S, SO SAFARI GOES FIRST.
    for browser in ("safari", "chrome"):
        try:
            page, kept = kept or requests.get(url, impersonate=browser, timeout=15), None
        except RequestException as error:
            page, failure = None, error
            continue
        text = trafilatura.extract(page.text, include_tables=True, favor_recall=True) or ""
        if len(text) < 200:
            text = text_of(page.text)
        if page.status_code < 400 and len(text) >= 200 and "captcha" not in page.text[:20000].lower():
            break
    if page is None:
        return f"Could not reach {url}: {failure}. Try another result."
    if page.status_code >= 400 or len(text) < 200:
        return f"Could not read {url}: the site sent no readable text (status {page.status_code}). Try another result."
    global last_read
    url = str(page.url)
    last_read = url
    # GOOGLE LISTED THE TELUGU AND TAMIL VIDEOS UNDER ONE CAST LINE; ONLY THE PAGE'S OWN TITLE SAID WHICH ONE IT WAS.
    title = own_title(page.text) or results[number - 1].get("title", "")
    results[number - 1].update(title=title)
    if "google." not in (httpx.URL(url).host or ""):
        results[number - 1]["address"] = url
    price = stated_price(page.text)
    heading = f"{title} — {url}" + (f"\nThe page's own price: {price}" if price else "")
    return f"{heading}\n\n{text[:LONGEST]}"
