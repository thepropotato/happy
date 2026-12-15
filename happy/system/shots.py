"""Screenshots saved as files: the screen, one app's window, or a whole web page rendered out of sight."""

import base64
import json
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

from happy import paths
from happy.system import Failed, native

# A PAGE AS WIDE AS A SMALL LAPTOP'S, DRAWN AT TWICE THE SIZE, SO IT CAN BE ZOOMED INTO ON A PHONE.
WIDE, SHARP = 1100, 2
# CHROME GIVES UP ON A PICTURE TALLER THAN ABOUT 16,000 PIXELS.
TALLEST = 16000 // SHARP


def place(name):
    """A free path in Downloads for a picture with this name."""
    stem = " ".join(re.sub(r"[^\w .()-]+", " ", name).split())[:60] or "Screenshot"
    folder = Path.home() / "Downloads"
    folder.mkdir(exist_ok=True)
    base = folder / f"{stem} {time.strftime('%Y-%m-%d at %H.%M.%S')}.png"
    number, path = 2, base
    while path.exists():
        path, number = base.with_stem(f"{base.stem} {number}"), number + 1
    return path


def take(what, of=""):
    if what == "page":
        return page(of)
    if what == "window":
        return window(of)
    path = place("Screenshot")
    path.write_bytes(native.screenshot())
    return path


def window(app=""):
    if sys.platform != "darwin":
        raise Failed("a single window can only be pictured on a Mac; take the whole screen instead")
    from Quartz import CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListOptionOnScreenOnly

    wanted = (app or native.frontmost()).lower()
    for each in CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID) or []:
        owner, box = str(each.get("kCGWindowOwnerName") or ""), each.get("kCGWindowBounds") or {}
        if each.get("kCGWindowLayer") == 0 and wanted in owner.lower() and box.get("Width", 0) > 80 and box.get("Height", 0) > 80:
            path = place(owner)
            subprocess.run(["screencapture", "-x", "-o", "-l", str(each["kCGWindowNumber"]), str(path)], capture_output=True, timeout=15)
            if path.exists() and path.stat().st_size:
                return path
            raise Failed("macOS gave no picture; Happy needs Screen Recording permission")
    raise Failed(f"{app or 'the front app'} has no window showing")


def address(of):
    """What to open for a page: a link as it is, a file as file://, or the tab in front."""
    if not of:
        from happy.tools import browser

        app = browser.front_browser()
        tab = browser.current(browser.list_tabs(app)) if app else None
        if not tab:
            raise Failed("no browser tab is in front; give the page's link or the file's path")
        of = tab["url"]
    file = Path(of.removeprefix("file://")).expanduser()
    if not re.match(r"https?://", of):
        if file.is_file():
            return file.resolve().as_uri()
        if "." in of and " " not in of and not of.startswith(("/", "~", "file:")):
            return f"https://{of}"
        raise Failed(f"there is no page or file at {of}")
    return of


def page(of=""):
    """A whole page, top to bottom, from a Chrome nobody sees, which signs in nowhere and asks macOS for nothing on screen."""
    import httpx
    from curl_cffi import requests

    from happy.tools.web import CHROMES, one_chrome

    url = address(of)
    chrome = next((path for path in CHROMES if Path(path).exists()), None)
    if not chrome:
        raise Failed("picturing a whole page needs Google Chrome")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    with one_chrome:
        browser = subprocess.Popen([chrome, "--headless=new", "--disable-gpu", "--mute-audio", "--no-first-run", "--hide-scrollbars",
                                    "--no-default-browser-check", f"--user-data-dir={paths.HOME / 'search-chrome'}",
                                    f"--remote-debugging-port={port}", "about:blank"],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            ends = time.monotonic() + 15
            while True:
                try:
                    tab = next(t for t in httpx.get(f"http://127.0.0.1:{port}/json", timeout=2).json() if t["type"] == "page")
                    break
                except (httpx.HTTPError, ValueError, StopIteration):
                    if time.monotonic() > ends:
                        raise Failed("Chrome did not start") from None
                    time.sleep(0.2)
            with requests.Session() as session:
                line = Line(session.ws_connect(tab["webSocketDebuggerUrl"]))
                title, data = shoot(line, url)
        finally:
            browser.terminate()
            try:
                browser.wait(5)
            except subprocess.TimeoutExpired:
                browser.kill()
    path = place(title or "Page")
    path.write_bytes(data)
    return path


class Line:
    """Chrome's own debugging line: an order sent, and its answer picked out of whatever else comes back."""

    def __init__(self, socket_):
        self.socket, self.number = socket_, 0

    def ask(self, method, **params):
        self.number += 1
        self.socket.send_str(json.dumps({"id": self.number, "method": method, "params": params}))
        ends = time.monotonic() + 40
        while time.monotonic() < ends:
            came = json.loads(self.socket.recv_str())
            if came.get("id") == self.number:
                if "error" in came:
                    raise Failed(came["error"].get("message", "Chrome refused"))
                return came.get("result") or {}
        raise Failed("Chrome did not answer")

    def value(self, script):
        return (self.ask("Runtime.evaluate", expression=script, awaitPromise=True, returnByValue=True).get("result") or {}).get("value")


# SCROLLED THROUGH ONCE, SO PICTURES THAT LOAD ONLY WHEN REACHED ARE THERE, THEN EVERY PICTURE AND FONT IS WAITED FOR.
READY = """(async () => {
  for (let y = 0; y < Math.min(document.documentElement.scrollHeight, 20000); y += 700) { scrollTo(0, y); await new Promise(r => setTimeout(r, 60)); }
  scrollTo(0, 0);
  const all = Promise.all([document.fonts.ready, ...[...document.images].map(i => i.complete ? 0 : new Promise(r => { i.onload = i.onerror = r; }))]);
  await Promise.race([all, new Promise(r => setTimeout(r, 6000))]);
  return document.title;
})()"""


def shoot(line, url):
    line.ask("Emulation.setDeviceMetricsOverride", width=WIDE, height=900, deviceScaleFactor=SHARP, mobile=False)
    went = line.ask("Page.navigate", url=url)
    if went.get("errorText"):
        raise Failed(f"the page did not open ({went['errorText']})")
    ends = time.monotonic() + 20
    while time.monotonic() < ends and line.value("document.readyState + location.href") in (None, "loadingabout:blank", "completeabout:blank") \
            or time.monotonic() < ends and line.value("document.readyState") != "complete":
        time.sleep(0.2)
    title = line.value(READY)
    size = line.ask("Page.getLayoutMetrics")["cssContentSize"]
    shot = line.ask("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                    clip={"x": 0, "y": 0, "width": max(WIDE, size["width"]), "height": min(size["height"], TALLEST), "scale": 1})
    return title, base64.b64decode(shot["data"])
