"""Happy's app on the person's phone: the line to it, kept through a relay, since a phone cannot reach a computer directly.

The app is a page of Happy's website, added to the Home Screen. It is paired by a QR code from the settings, which carries
this computer's public key and a one-time secret straight from screen to camera; the two sides work out a key of their own
from it, so the relay in between passes only sealed messages. The app draws the same words the panel does, from the same
history. While it is closed, this computer notifies the phone itself, through the phone's own push service.
"""

import asyncio
import base64
import gzip
import hashlib
import json
import logging
import mimetypes
import os
import queue
import secrets as randomness
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from happy import config, history, usage
from happy.integrations import push
from happy.integrations.push import b64, unb64

log = logging.getLogger("happy.phone")

RELAY = os.environ.get("HAPPY_RELAY") or "wss://happy-relay.happy-relay.workers.dev"
PAGE = os.environ.get("HAPPY_APP_PAGE") or "https://happy.byvenu.com/app/"
# TIME ENOUGH TO ADD THE PAGE TO A HOME SCREEN AND SCAN AGAIN FROM THERE.
PAIRING_SECONDS = 10 * 60
# A REQUEST THIS OLD IS NOT ACTED ON: THE RELAY HOLDS ONE FOR TEN MINUTES, AND THIS COMPUTER CHECKS FOR ITSELF.
FRESH_SECONDS = 10 * 60
CLOCKS_APART = 60
# THE APP SAYS IT IS OPEN EVERY 25 SECONDS; ONE NOT HEARD FROM FOR THIS LONG IS NOTIFIED INSTEAD.
WATCHING_SECONDS = 60
# THE RELAY TAKES A MEGABYTE AT A TIME.
PART = 700_000
BIGGEST_FILE = 20 * 1024 * 1024
BIGGEST_ORDER = 12
# AN ANSWER ARRIVES A WORD AT A TIME; THE WORDS OF THIS LONG TRAVEL TOGETHER.
GATHER = 0.2
PAUSES = (1, 2, 5, 15, 30)
REPLACED = 4000
# WHAT THE APP IS SHOWN OF WHAT THE PANEL IS: THE LOUDNESS OF HIS VOICE, MANY TIMES A SECOND, STAYS HERE.
SHOWN = {"state", "message", "piece", "unsaid", "began", "step", "done", "trouble", "working", "tint", "stats"}
# ORDERS THAT DO SOMETHING, SO EACH IS TAKEN ONCE; THE REST ONLY ASK TO BE SHOWN THINGS.
DOES = {"say", "voice", "stop"}
# THE SCREEN, WATCHED FROM A PHONE: A PICTURE A SECOND AT MOST, AND ONLY WHEN IT CHANGED, SO A STILL SCREEN COSTS NOTHING.
FRAME_EVERY = 1.0
# AN UNCHANGED SCREEN IS SENT AGAIN THIS OFTEN, SO THE PHONE KNOWS THE PICTURE IS STILL TRUE.
FRAME_AGAIN = 10.0
# WIDE ENOUGH TO READ ON A PHONE WHEN ZOOMED, SMALL ENOUGH FOR A PHONE'S DATA.
FRAME_WIDE = 1100
FRAME_QUALITY = 50
# THE VIEWER SAYS IT IS STILL OPEN EVERY TEN SECONDS; ONE NOT HEARD FROM FOR THIS LONG IS NO LONGER SHOWN ANYTHING.
VIEWING_SECONDS = 30
# A SLOW PHONE CONNECTION IS NOT BURIED IN PICTURES: WHILE THIS MUCH IS STILL WAITING TO GO, THE NEXT ONE IS SKIPPED.
BACKED_UP = 1_500_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS taken (id TEXT PRIMARY KEY, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS given (asked TEXT PRIMARY KEY, path TEXT NOT NULL, at REAL NOT NULL);
"""

storing = threading.RLock()
# THE ONE LINE THIS HAPPY KEEPS, ONCE IT IS RUNNING.
line = None


def connect():
    db = history.connect()
    db.executescript(SCHEMA)
    return db


def stored():
    return config.secrets().get("phone") or {}


def phones():
    """The phones with Happy's app, each {id, key, name, added} and, once it allowed notifications, its push address."""
    return list(stored().get("phones") or [])


def paired():
    return bool(phones())


def keep(**changes):
    with storing:
        config.save_secret("phone", {**stored(), **changes})


def room_secret():
    """What lets this computer, and no other, sit in its room at the relay. Made the first time it is needed."""
    with storing:
        held = stored().get("secret")
        if not held:
            held = b64(randomness.token_bytes(32))
            keep(secret=held)
        return held


def room():
    return b64(hashlib.sha256(room_secret().encode()).digest())


def computer_name():
    """What this computer is called, to tell it from the person's others."""
    if sys.platform == "darwin":
        try:
            found = subprocess.run(["scutil", "--get", "ComputerName"], capture_output=True, text=True, timeout=5).stdout.strip()
            if found:
                return found[:60]
        except (OSError, subprocess.SubprocessError):
            pass
    import platform

    return (platform.node().split(".")[0] or "This computer")[:60]


def shared_key(private, public, secret):
    """The key only this computer and one phone hold. The one-time secret goes into it, so only whoever saw the code can make it."""
    theirs = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public)
    return HKDF(hashes.SHA256(), 32, secret, b"happy phone").derive(private.exchange(ec.ECDH(), theirs))


def seal(key, word, about):
    """A word as the relay carries it. about is what the box is for, so one cannot be passed off as another."""
    data = json.dumps(word, default=str, ensure_ascii=False).encode()
    data = b"\x01" + gzip.compress(data, 6) if len(data) > 2000 else b"\x00" + data
    nonce = os.urandom(12)
    return b64(nonce + AESGCM(key).encrypt(nonce, data, about.encode()))


def unseal(key, box, about):
    raw = unb64(box)
    data = AESGCM(key).decrypt(raw[:12], raw[12:], about.encode())
    return json.loads(gzip.decompress(data[1:]) if data[:1] == b"\x01" else data[1:])


def take(ident, now=None):
    """True the first time an order is seen. Remembered on disk for a day, so nobody in between can have one done twice."""
    now = now or time.time()
    with history.lock, connect() as db:
        db.execute("DELETE FROM taken WHERE at < ?", (now - 24 * 3600,))
        return db.execute("INSERT OR IGNORE INTO taken (id, at) VALUES (?, ?)", (ident, now)).rowcount == 1


def known(idents):
    """Which of these orders this computer has taken."""
    idents = [str(each) for each in idents][:50]
    with history.lock, connect() as db:
        rows = db.execute(f"SELECT id FROM taken WHERE id IN ({','.join('?' * len(idents))})", idents).fetchall()
    return [row["id"] for row in rows]


def give(asked, path):
    """Lets the app fetch this file. It may fetch no other."""
    with history.lock, connect() as db:
        db.execute("INSERT OR REPLACE INTO given (asked, path, at) VALUES (?, ?, ?)", (asked, str(path), time.time()))


def given(asked):
    with history.lock, connect() as db:
        row = db.execute("SELECT path FROM given WHERE asked = ?", (str(asked),)).fetchone()
    return Path(row["path"]) if row else None


class Pairing:
    """One QR code: good for one phone, for ten minutes."""

    def __init__(self):
        self.private = ec.generate_private_key(ec.SECP256R1())
        self.secret = os.urandom(16)
        self.since = time.time()

    def link(self):
        # AFTER THE #, SO THE WEBSITE IS NEVER SENT ANY OF IT.
        return (f"{PAGE}#r={room()}&k={b64(push.point(self.private.public_key()))}&s={b64(self.secret)}"
                f"&u={quote(RELAY, safe='')}&n={quote(computer_name(), safe='')}")

    def over(self):
        return time.time() - self.since > PAIRING_SECONDS


class Line:
    """The line to the phones. Nothing is connected until there is a phone, or one is being paired."""

    def __init__(self, on_order, changed=lambda phone=None: None, viewed=lambda on: None):
        self.on_order = on_order
        self.changed = changed
        # TOLD True WHILE A PHONE IS WATCHING THE SCREEN, SO THE COMPUTER CAN SHOW IT.
        self.viewed = viewed
        self.viewers = {}
        self.viewing = threading.Lock()
        self.sharing = None
        self.shown_viewed = False
        self.loop = None
        self.socket = None
        self.thread = None
        self.stopping = False
        self.pairing = None
        self.listed = phones()
        self.watching = {}
        self.parts = {}
        self.gathered = []
        self.flushing = None
        self.mood = "loading"
        # THE TURN UNDER WAY, WORD FOR WORD, SO AN APP OPENED HALFWAY THROUGH SEES ALL OF IT.
        self.live = []
        self.live_at = 0.0
        # REQUESTS WAIT THEIR TURN, AND FOR HAPPY TO BE READY; SHOWING THE APP SOMETHING WAITS FOR NEITHER.
        self.requests, self.looks = queue.Queue(), queue.Queue()

    # ── keeping it up ──

    def start(self):
        if not RELAY or self.thread or not (self.listed or self.pairing):
            return
        self.thread = threading.Thread(target=lambda: asyncio.run(self.run()), name="phone line", daemon=True)
        self.thread.start()
        for waiting in (self.requests, self.looks):
            threading.Thread(target=self.follow, args=(waiting,), name="phone orders", daemon=True).start()

    def stop(self):
        self.stopping = True
        self.soon(self.hang_up)

    def hang_up(self):
        if self.socket:
            asyncio.ensure_future(self.socket.close())

    def soon(self, what, *args):
        """Runs something on the line's own thread, from any other."""
        if self.loop:
            try:
                self.loop.call_soon_threadsafe(what, *args)
            except RuntimeError:
                pass

    async def run(self):
        import websockets

        self.loop = asyncio.get_running_loop()
        tries = 0
        while not self.stopping:
            if not (self.listed or self.pairing):
                await asyncio.sleep(1)
                continue
            wait = PAUSES[min(tries, len(PAUSES) - 1)]
            try:
                async with websockets.connect(f"{RELAY}/{room()}/computer", max_size=2 * 1024 * 1024, open_timeout=15,
                                              additional_headers={"Authorization": f"Bearer {room_secret()}"},
                                              ping_interval=20, ping_timeout=20) as socket:
                    self.socket = socket
                    tries = 0
                    log.info("the line to the phone is up")
                    async for text in socket:
                        try:
                            self.came(json.loads(text))
                        except Exception:
                            log.exception("could not read what came from the phone")
                if socket.close_code == REPLACED:
                    # ANOTHER HAPPY WITH THIS ONE'S KEYS TOOK THE ROOM; THE TWO MUST NOT KEEP TAKING IT FROM EACH OTHER.
                    wait = 60
            except Exception as error:
                log.debug("the line to the phone: %s", error)
            self.socket = None
            self.watching.clear()
            self.unview()
            tries += 1
            if not self.stopping:
                await asyncio.sleep(wait)

    def put(self, text):
        if self.socket:
            asyncio.ensure_future(self.pass_on(self.socket, text))

    @staticmethod
    async def pass_on(socket, text):
        try:
            await socket.send(text)
        except Exception as error:
            log.debug("could not write to the phone: %s", error)

    # ── what the phone says ──

    def came(self, word):
        phone, ident = word.get("from"), word.get("id")
        if word.get("left"):
            self.watching.pop(word["left"], None)
            self.view(word["left"], False)
            return
        if not phone or not ident:
            return
        if word.get("pair"):
            self.put(json.dumps({"to": phone, "got": ident}))
            self.pair(phone, ident, word)
            return
        box = self.whole(phone, ident, word)
        if box is None:
            return
        # SAID AS SOON AS ALL OF IT IS HERE, SO THE RELAY LETS GO OF IT, WHATEVER BECOMES OF IT NOW.
        self.put(json.dumps({"to": phone, "got": ident}))
        each = next((p for p in self.listed if p["id"] == phone), None)
        if each is None:
            self.put(json.dumps({"to": phone, "unknown": True}))
            return
        try:
            order = unseal(unb64(each["key"]), box, f"up:{room()}:{phone}:{ident}")
        except (InvalidTag, ValueError, OSError):
            log.warning("a message from a phone did not open")
            return
        kind = order.get("do")
        if kind == "away":
            self.watching.pop(phone, None)
            self.view(phone, False)
            return
        if kind in ("watch", "unwatch"):
            self.view(phone, kind == "watch")
            return
        if kind == "here":
            self.watching[phone] = time.monotonic()
            # ANSWERED, SO THE APP CAN TELL A COMPUTER THAT IS THERE FROM ONE THAT FELL ASLEEP.
            self.send(phone, {"is": "here", "state": self.mood})
            return
        if kind == "hello":
            self.watching[phone] = time.monotonic()
            self.addressed(phone, order.get("push"))
        if kind in DOES:
            if abs(time.time() - float(order.get("at") or 0) / 1000) > FRESH_SECONDS + CLOCKS_APART:
                self.send(phone, {"is": "late", "id": ident})
                return
            if not take(ident):
                return
            self.send(phone, {"is": "took", "ids": [ident]})
        (self.requests if kind in ("say", "voice") else self.looks).put((phone, {**order, "id": ident}))

    def whole(self, phone, ident, word):
        """The sealed box once all its parts are here, else None."""
        of = int(word.get("of") or 1)
        if of <= 1:
            return word.get("box") or ""
        if of > BIGGEST_ORDER:
            return None
        key = (phone, ident)
        # ONLY THE LAST FEW HALF-ARRIVED ONES ARE KEPT.
        while len(self.parts) > 8:
            self.parts.pop(next(iter(self.parts)))
        held = self.parts.setdefault(key, {})
        held[int(word.get("part") or 0)] = word.get("box") or ""
        if len(held) < of:
            return None
        self.parts.pop(key)
        return "".join(held[n] for n in sorted(held))

    def follow(self, waiting):
        """Does what the phones ask, one after another, away from the line so it is never held up."""
        while True:
            phone, order = waiting.get()
            try:
                if order.get("do") == "file":
                    self.hand(phone, order.get("path"))
                else:
                    self.on_order(phone, order)
            except Exception:
                log.exception("could not follow an order from the phone")

    # ── pairing ──

    def open_pairing(self):
        self.pairing = Pairing()
        self.start()
        return self.pairing

    def close_pairing(self):
        self.pairing = None
        self.rest()

    def rest(self):
        """Lets go of the relay when there is no phone to talk to."""
        if self.loop and not self.listed and not self.pairing:
            self.soon(self.loop.call_later, 2, lambda: None if self.listed or self.pairing else self.hang_up())

    def pair(self, phone, ident, word):
        pairing = self.pairing
        if not pairing or pairing.over():
            self.put(json.dumps({"to": phone, "unknown": True}))
            return
        try:
            key = shared_key(pairing.private, unb64(word["pair"]), pairing.secret)
            told = unseal(key, word["box"], f"pair:{room()}:{phone}:{ident}")
        except (InvalidTag, ValueError, KeyError, OSError):
            self.put(json.dumps({"to": phone, "unknown": True}))
            return
        self.pairing = None
        new = {"id": phone, "key": b64(key), "name": str(told.get("name") or "Phone")[:40], "added": time.time()}
        with storing:
            again = any(p["id"] == phone for p in self.listed)
            self.listed = [p for p in self.listed if p["id"] != phone] + [new]
            keep(phones=self.listed)
        self.watching[phone] = time.monotonic()
        self.addressed(phone, told.get("push"))
        self.send(phone, {"is": "paired", **self.card()})
        log.info("a phone was paired")
        usage.event(config.Config(), "phone_paired", first_time=not again, via="app", notifications=bool(told.get("push")))
        self.changed(new)

    def addressed(self, phone, given):
        """Keeps where a phone takes notifications, which it says each time it opens, since that can change."""
        if not isinstance(given, dict) or not str(given.get("endpoint", "")).startswith("https://"):
            return
        sub = {name: str(given.get(name) or "") for name in ("endpoint", "p256dh", "auth", "signer")}
        with storing:
            if any(p["id"] == phone and p.get("push") != sub for p in self.listed):
                self.listed = [{**p, "push": sub} if p["id"] == phone else p for p in self.listed]
                keep(phones=self.listed)

    def forget(self, phone):
        """Takes a phone off: it can read nothing more and ask for nothing more."""
        self.send(phone, {"is": "forgotten"})
        with storing:
            self.listed = [p for p in self.listed if p["id"] != phone]
            keep(phones=self.listed)
        self.watching.pop(phone, None)
        self.view(phone, False)
        self.rest()
        self.changed()

    # ── the screen, watched from a phone ──

    def view(self, phone, on):
        """Starts or stops showing a phone the screen. Pictures go only while some phone is watching."""
        with self.viewing:
            if on:
                self.viewers[phone] = time.monotonic()
            else:
                self.viewers.pop(phone, None)
            starting = on and self.sharing is None
            if starting:
                self.sharing = threading.Thread(target=self.share, name="screen to phone", daemon=True)
        self.show_viewed()
        if starting:
            self.sharing.start()

    def unview(self):
        with self.viewing:
            self.viewers.clear()
        self.show_viewed()

    def viewing_now(self):
        """The phones watching the screen now; one that stopped saying so is let go."""
        now = time.monotonic()
        with self.viewing:
            for phone in [p for p, at in self.viewers.items() if now - at >= VIEWING_SECONDS]:
                self.viewers.pop(phone)
            return list(self.viewers)

    def show_viewed(self):
        on = bool(self.viewing_now())
        if on != self.shown_viewed:
            self.shown_viewed = on
            try:
                self.viewed(on)
            except Exception:
                log.exception("could not show that the screen is watched")

    def backed_up(self):
        transport = getattr(self.socket, "transport", None)
        sizer = getattr(transport, "get_write_buffer_size", None)
        try:
            return bool(sizer) and sizer() > BACKED_UP
        except Exception:
            return False

    def share(self):
        """Sends the screen to the phones watching it, while any is."""
        last, sent_at = None, 0.0
        try:
            while True:
                began = time.monotonic()
                with self.viewing:
                    if not self.socket or not self.viewers:
                        self.sharing = None
                        break
                self.show_viewed()
                viewers = self.viewing_now()
                if not viewers:
                    continue
                if self.backed_up():
                    time.sleep(FRAME_EVERY)
                    continue
                try:
                    shot = screen_shot()
                except Exception as error:
                    log.warning("could not picture the screen for the phone: %s", error)
                    for phone in viewers:
                        self.send(phone, {"is": "screen", "error": str(error) or "The screen could not be pictured."})
                        self.view(phone, False)
                    continue
                fresh = hashlib.sha256(shot).digest()
                if fresh != last or began - sent_at >= FRAME_AGAIN:
                    picture, wide, tall = frame(shot)
                    for phone in viewers:
                        self.send(phone, {"is": "screen", "data": base64.b64encode(picture).decode(), "w": wide, "h": tall,
                                          "at": int(time.time() * 1000)})
                    last, sent_at = fresh, began
                time.sleep(max(0.2, FRAME_EVERY - (time.monotonic() - began)))
        except Exception:
            log.exception("showing the screen to the phone stopped")
            with self.viewing:
                self.sharing = None
                self.viewers.clear()
        self.show_viewed()

    # ── what the phone is shown ──

    def card(self):
        cfg = config.Config()
        return {"name": (cfg.get("name") or "Happy").strip(), "computer": computer_name(), "colour": cfg.get("colour") or "#658761",
                "state": self.mood, "now": int(time.time() * 1000)}

    def send(self, phone, word):
        """Says something to one phone, from any thread."""
        each = next((p for p in self.listed if p["id"] == phone), None)
        if not each or not self.socket:
            return
        box = seal(unb64(each["key"]), word, f"down:{room()}:{phone}")
        of = max(1, -(-len(box) // PART))
        ident = b64(os.urandom(9))
        for n in range(of):
            self.soon(self.put, json.dumps({"to": phone, "id": ident, "part": n, "of": of, "box": box[n * PART:(n + 1) * PART]}))

    def watched(self):
        """The phones with the app open in front of the person now."""
        now = time.monotonic()
        return [phone for phone, at in list(self.watching.items()) if now - at < WATCHING_SECONDS]

    def word(self, word):
        """Everything the panel is told, from any thread."""
        if word.get("is") not in SHOWN or word.get("to") == "panel":
            return
        if self.loop:
            self.soon(self.heard, word, time.time())
        elif word["is"] == "state":
            self.mood = word["state"]

    def heard(self, word, at):
        kind = word["is"]
        if kind == "state":
            self.mood = word["state"]
        elif kind == "message" and word.get("who") in ("you", "notice"):
            self.live, self.live_at = [word], at
        elif kind == "done":
            self.live = []
        elif self.live:
            join(self.live, word)
        join(self.gathered, word)
        if kind != "piece":
            self.flush()
        elif not self.flushing:
            self.flushing = self.loop.call_later(GATHER, self.flush)

    def flush(self):
        if self.flushing:
            self.flushing.cancel()
            self.flushing = None
        words, self.gathered = self.gathered, []
        for phone in self.watched() if words else ():
            self.send(phone, {"is": "words", "words": words})

    def opened(self, phone, past, ready, pending):
        """Everything an app needs when it opens: who this is, what was said, and the turn under way."""
        live = list(self.live)
        rows = [{name: value for name, value in row.items() if name != "at"} for row in past if not live or row["at"] < self.live_at]
        self.send(phone, {"is": "opened", **self.card(), "took": known(pending) if pending else [],
                          "words": [{"is": "tint", "colour": config.Config().get("colour") or "#658761"}, ready,
                                    {"is": "history", "messages": rows}, *live, {"is": "state", "state": self.mood}]})

    def hand(self, phone, asked):
        """Sends a file Happy gave them; the app may ask for no other."""
        path = given(asked)
        if not path or not path.is_file():
            self.send(phone, {"is": "file", "path": asked, "error": "That file is no longer on the computer."})
            return
        if path.stat().st_size > BIGGEST_FILE:
            self.send(phone, {"is": "file", "path": asked, "error": "That file is too big to send to your phone."})
            return
        self.send(phone, {"is": "file", "path": asked, "name": path.name, "type": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                          "data": base64.b64encode(path.read_bytes()).decode()})

    # ── when the app is closed ──

    def answer(self, text, asked=None, failed=False):
        """Notifies every phone that is not looking at the app now; False when it should be tried again later."""
        cfg = config.Config()
        looking, trying, gone = set(self.watched()), False, []
        payload = {"title": f"{(cfg.get('name') or 'Happy').strip()} · {computer_name()}", "body": push.preview(text), "room": room()}
        for each in self.listed:
            sub = each.get("push")
            if each["id"] in looking or not sub or not payload["body"]:
                continue
            try:
                status = push.post(sub, push.signer(sub["signer"]), payload)
            except Exception as error:
                log.warning("could not notify a phone: %s", error)
                usage.event(cfg, "push_failed", service=push.service(sub.get("endpoint")), status=0, error=type(error).__name__)
                trying = True
                continue
            if status in (404, 410):
                gone.append(each["id"])
            elif status >= 500 or status == 429:
                trying = True
            if status >= 300:
                usage.event(cfg, "push_failed", service=push.service(sub["endpoint"]), status=status, gone=status in (404, 410))
        if gone:
            # ITS ADDRESS IS OLD; THE APP SAYS ITS NEW ONE THE NEXT TIME IT OPENS.
            with storing:
                self.listed = [{k: v for k, v in p.items() if k != "push"} if p["id"] in gone else p for p in self.listed]
                keep(phones=self.listed)
        return not trying

    def speak(self, samples, rate, asked=None):
        """Sends an answer as sound to the phone that asked in a voice note."""
        import io

        import numpy as np
        import soundfile as sf

        if not asked or samples is None or not len(samples):
            return False
        out = io.BytesIO()
        sf.write(out, np.clip(samples, -1, 1).astype(np.float32), rate, format="MP3")
        self.send(asked["phone"], {"is": "voice", "data": base64.b64encode(out.getvalue()).decode(), "seconds": round(len(samples) / rate)})
        return True


def screen_shot():
    """The screen as Happy pictures it for itself, with the pointer in it."""
    from happy.system import native

    if native is None:
        raise RuntimeError("This computer's screen can't be pictured.")
    return native.screenshot()


def frame(shot):
    """A picture of the screen made small enough to send a phone every second: a JPEG, and its size."""
    from PySide6.QtCore import QBuffer, QLoggingCategory, Qt
    from PySide6.QtGui import QImage

    # macOS'S SCREENSHOTS CARRY A COLOUR PROFILE libpng GRUMBLES ABOUT, ONCE A PICTURE, EVERY SECOND.
    QLoggingCategory.setFilterRules("qt.gui.imageio*=false")
    image = QImage.fromData(shot)
    if image.isNull():
        raise ValueError("the screen's picture could not be read")
    if image.width() > FRAME_WIDE:
        image = image.scaledToWidth(FRAME_WIDE, Qt.TransformationMode.SmoothTransformation)
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "JPEG", FRAME_QUALITY)
    return bytes(buffer.data()), image.width(), image.height()


def join(words, word):
    """Adds a word to a list, pieces of one answer growing into each other."""
    if word["is"] == "piece" and words and words[-1]["is"] == "piece":
        words[-1] = {"is": "piece", "text": words[-1]["text"] + word["text"]}
    else:
        words.append(word)
