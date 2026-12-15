"""Happy's own WhatsApp group: what the person writes there from their phone is a request, and the answer goes back there."""

import base64
import json
import logging
import re
import threading
import time

import httpx

from happy import history, jobs, usage
from happy.integrations import whatsapp

log = logging.getLogger("happy.whatsapp")

WORDS = re.compile(r"[^\W_]+", re.UNICODE)
# A GROUP WHATSAPP REFUSED TO MAKE IS NOT ASKED FOR AGAIN EVERY FEW SECONDS.
AGAIN_SECONDS = 600
# HOW OFTEN THE GROUP'S NAME AND PICTURE ARE CHECKED AGAINST THE SETTINGS.
SYNC_SECONDS = 60
# BUMPED WHEN THE DRAWING ITSELF CHANGES, SO EVERY GROUP GETS THE NEW PICTURE.
PICTURE = 1
# EVERYTHING HAPPY WRITES IN THE GROUP CARRIES THIS UNSEEN MARK, SO HE NEVER TAKES HIS OWN WORDS FOR A REQUEST:
# BOTH COME FROM THE SAME ACCOUNT. THE PERSON TELLS THEM APART BY THE BAR DOWN THE SIDE, SO NOTHING VISIBLE IS ADDED.
# A WORD JOINER, WHICH NOBODY TYPES; IT ENDS THE FIRST LINE AFTER A SPACE, CLEAR OF ANY BOLD OR ITALIC MARKS.
SIGN = "\u2060"
# ON A REQUEST WHILE HAPPY WORKS ON IT, AND ON ONE THAT FAILED. AN ANSWERED ONE CARRIES NO MARK: THE ANSWER UNDER IT SAYS
# SO, AND NOTHING COMES BETWEEN THE TWO.
SEEN, FAILED = "👀", "❌"
DONE = ""
# WHATSAPP CAN ACCEPT A MESSAGE THAT THE PHONE THEN NEVER SHOWS. THE PHONE SAYS WHEN IT HAS ONE, WITHIN SECONDS;
# WHAT IT HAS NOT CONFIRMED BY THEN IS SENT AGAIN, A FEW TIMES, BUT ONLY ONCE THE PHONE HAS SHOWN IT IS ONLINE
# SINCE: A PHONE THAT IS SIMPLY OFF GETS EVERYTHING WHEN IT IS BACK, AND SENDING AGAIN WOULD ONLY DOUBLE IT.
BLANK = "\u200b"
CONFIRM_SECONDS = 15
TRIES = 3
# AN ANSWER IS WRITTEN INTO THE PERSON'S OWN MESSAGE, UNDER THEIR QUESTION, SO EACH EXCHANGE IS ONE BUBBLE. WHATSAPP
# ALLOWS AN EDIT FOR 15 MINUTES; PAST THIS, OR FOR A VOICE NOTE OR A PICTURE, THE ANSWER IS A REPLY INSTEAD.
EDIT_SECONDS = 14 * 60
# "MESSAGE YOURSELF" IS LOOKED AT THIS OFTEN FOR A PHONE SENDING ITSELF FROM HAPPY'S PAGE: THE PAGE CAN BE OPENED ANY TIME,
# NOT ONLY WHILE THE SETTINGS SHOW ITS CODE. ONE SENT WHILE HAPPY WAS OFF IS TAKEN TOO, IF IT IS NO OLDER THAN A DAY.
PAIR_SECONDS = 10
PAIR_BACK = 24 * 3600

# WHERE THEY ARE TOLD SOMETHING THEY ARE NOT SITTING WAITING FOR: IN THIS CHAT ON THEIR PHONE, OR OUT LOUD AT THE COMPUTER.
PHONE, COMPUTER = "phone", "computer"

SCHEMA = """
CREATE TABLE IF NOT EXISTS outbox (
    id      INTEGER PRIMARY KEY,
    made    REAL NOT NULL,
    text    TEXT NOT NULL,
    asked   TEXT NOT NULL DEFAULT '',
    until   REAL NOT NULL,
    tries   INTEGER NOT NULL DEFAULT 0,
    next    REAL NOT NULL DEFAULT 0,
    over    INTEGER NOT NULL DEFAULT 0
);
"""
# NEWS OLDER THAN THIS HELPS NOBODY ANY MORE; A QUESTION ABOUT A PROMPT GOES STALE FAR SOONER.
KEPT = 24 * 3600
# HOW LONG TO WAIT BEFORE TRYING WHATSAPP AGAIN AFTER EACH TIME IT WOULD NOT TAKE A NOTE; THE LAST ONE REPEATS.
PAUSES = (5, 15, 60, 300)
# A NOTE THAT GOES OUT LATER THAN THIS SAYS WHEN IT WAS MEANT FOR.
LATE = 120


def formatted(text):
    """Markdown, as the model writes it, in WhatsApp's own marks: *bold*, _italic_, ~struck~, • lists, headings bold."""
    lines, fenced = [], False
    for line in (text or "").strip().splitlines():
        if line.strip().startswith("```"):
            fenced = not fenced
            lines.append(line.strip())
            continue
        if fenced:
            lines.append(line)
            continue
        heading = re.match(r"\s{0,3}#{1,6}\s+(.*)", line)
        if heading:
            line = f"**{heading.group(1).strip()}**"
        # A QUOTE BLOCK SHOWS "- " AS A PLAIN DASH, SO THE BULLET ITSELF IS WRITTEN.
        line = re.sub(r"^(\s*)[-*+]\s+", r"\1• ", line)
        line = re.sub(r"!?\[([^\]]+)\]\((\S+?)\)", lambda m: m.group(1) if m.group(1) == m.group(2) else f"{m.group(1)} ({m.group(2)})", line)
        # CODE IS LEFT AS IT IS; ONLY THE TEXT AROUND IT IS CONVERTED.
        parts = re.split(r"(`[^`]+`)", line)
        for i in range(0, len(parts), 2):
            part = re.sub(r"(?<![*\w])\*(?![*\s])([^*\n]+?)(?<!\s)\*(?![*\w])", r"_\1_", parts[i])
            part = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: f"*{m.group(1) or m.group(2)}*", part)
            parts[i] = re.sub(r"~~(.+?)~~", r"~\1~", part)
        lines.append("".join(parts))
    return "\n".join(lines)


def barred(text):
    """Happy's words signed and set in a quote block, so the whole of them carries a bar down the side.
    A quote block takes less than a message: what it cannot hold is written in a way it can."""
    lines, fenced = [], False
    for line in formatted(text).splitlines():
        if line.strip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            # A CODE BLOCK'S FENCES END THE QUOTE; EACH LINE IS SET AS INLINE CODE INSTEAD.
            line = f"`{line.strip()}`" if line.strip() else ""
        else:
            inner = re.match(r"\s*>\s?(.*)", line)
            if inner:
                # QUOTES DO NOT NEST, SO A QUOTE INSIDE THE ANSWER IS SET IN ITALICS.
                line = f"_{inner.group(1).strip()}_" if inner.group(1).strip() else ""
            indent = len(line) - len(line.lstrip())
            if indent and line.strip():
                # A LINE STARTING WITH SPACES FALLS OUT OF THE QUOTE; AN INVISIBLE CHARACTER IN FRONT KEEPS THE INDENT INSIDE.
                line = BLANK + "\u00a0" * indent + line.lstrip()
        lines.append(line)
    if not lines:
        lines = [""]
    lines[0] = f"{lines[0]} {SIGN}" if lines[0] else SIGN
    # WHATSAPP ENDS THE QUOTE AT A BARE ">", BREAKING THE BAR; AN INVISIBLE CHARACTER KEEPS A BLANK LINE INSIDE IT.
    return "\n".join(f"> {line}" if line.strip(" ") and line != BLANK else f"> {BLANK}" for line in lines)


def asked(text):
    """The person's question in bold italics, so it stands apart from the answer under it.
    Each line is set on its own, since WhatsApp's marks must hug the words; a line with marks of its own is left as written."""
    def set(line):
        words = line.strip()
        return f"*_{words}_*" if words and not re.search(r"[*_~`]", words) else line
    return "\n".join(set(line) for line in text.splitlines())


def quoting(to):
    """What a reply shows of the request it answers: the words, or for a voice note, the voice note."""
    quoted = {"id": to["id"], "sender": to.get("sender") or "", "body": to.get("text") or ""}
    if to.get("voice"):
        quoted["voice"] = to.get("seconds") or 1
    return quoted


def plain(text):
    """The words without WhatsApp's or Markdown's marks, for a notification."""
    return re.sub(r"[*_~`#>]", "", formatted(text))


def ring(cfg, text, link=""):
    """Notifies their phone of something written in the group, since nothing from their own account rings it.
    False when a phone has stopped taking notifications and was forgotten."""
    from happy.integrations import push

    before = len(push.phones(cfg))
    if before:
        kept = (cfg.get("whatsapp.own_chat_link") or "").partition("|")[2]
        push.tell(cfg, (cfg.get("name") or "Happy").strip(), plain(text), link or kept)
    return len(push.phones(cfg)) >= before


def asked_from():
    """Where the request under way was made: on their phone, or at the computer."""
    return PHONE if (jobs.origin() or {}).get("how") == "whatsapp" else COMPUTER


def phone_ready():
    """Whether there is a chat on their phone to write in; read fresh, since the chat can be made while Happy runs."""
    from happy.config import Config

    cfg = Config()
    return cfg.get("whatsapp.own_chat", True) is not False and bool(cfg.get("whatsapp.own_chat_id"))


def chosen(where):
    """(where to tell them, what is in the way): the place they named, else where they are asking from."""
    place = where or asked_from()
    if place == PHONE and not phone_ready():
        return COMPUTER, "their chat with you on WhatsApp is not set up, so it cannot go to their phone"
    return place, ""


def said(place):
    """Where a note will reach them, for a tool to state, so it is never left to be guessed."""
    return "on their phone, in their WhatsApp chat with you" if place == PHONE else "out loud at this computer"


def connect():
    db = history.connect()
    db.executescript(SCHEMA)
    return db


def leave(text, asked=None, keep=KEPT, now=None):
    """Puts a note in the outbox for their phone, as a reply to the message it is about when there is one."""
    now = now or time.time()
    with history.lock, connect() as db:
        return db.execute("INSERT INTO outbox (made, text, asked, until) VALUES (?, ?, ?, ?)",
                          (now, text, json.dumps(asked) if asked else "", now + keep)).lastrowid


def waiting(now=None):
    """The notes to try now, oldest first; the ones nobody needs any more are dropped."""
    now = now or time.time()
    with history.lock, connect() as db:
        db.execute("UPDATE outbox SET over = 1 WHERE over = 0 AND until < ?", (now,))
        rows = db.execute("SELECT * FROM outbox WHERE over = 0 AND next <= ? ORDER BY id", (now,)).fetchall()
    return [{**dict(row), "asked": json.loads(row["asked"]) if row["asked"] else None} for row in rows]


def deliver(send, now=None):
    """Gives each waiting note to send(text, asked); one it does not take stays for later."""
    for note in waiting(now):
        at = now or time.time()
        text = note["text"]
        if at - note["made"] > LATE:
            from datetime import datetime

            from happy import timing

            text += f"\n\n(From {timing.spoken(datetime.fromtimestamp(note['made']))}; I couldn't reach WhatsApp until now.)"
        if send(text, note["asked"]):
            with history.lock, connect() as db:
                db.execute("UPDATE outbox SET over = 1 WHERE id = ?", (note["id"],))
            continue
        pause = PAUSES[min(note["tries"], len(PAUSES) - 1)]
        with history.lock, connect() as db:
            db.execute("UPDATE outbox SET tries = tries + 1, next = ? WHERE id = ?", (at + pause, note["id"]))


class Chat:
    def __init__(self, cfg, load=None):
        from happy.config import Config

        self.cfg = cfg
        self.load = load or Config
        self.id = cfg.get("whatsapp.own_chat_id") or None
        self.tried = 0.0
        self.synced = 0.0
        self.since = time.time()
        self.seen = set()
        # SENT BUT NOT YET CONFIRMED BY THE PHONE: WHAT TO SEND AGAIN IF IT NEVER IS.
        self.unconfirmed = []
        # WHEN THE PHONE WAS LAST SEEN ONLINE: IT WROTE A REQUEST, OR CONFIRMED SOMETHING SENT AT THAT MOMENT.
        self.phone_at = 0.0
        # ANSWERS ARE SENT FROM ANOTHER THREAD THAN THE ONE THAT CONFIRMS THEM.
        self.held = threading.Lock()
        self.paired_at = 0.0
        # THE LATEST MARK OR EDIT ON EACH MESSAGE: ONLY THAT ONE IS EVER SENT AGAIN, SO AN OLDER ONE NEVER LANDS ON TOP OF
        # IT.
        self.latest = {}

    @property
    def name(self):
        # READ FRESH, SO A NAME OR COLOUR CHANGED IN THE SETTINGS REACHES THE GROUP WITHOUT A RESTART.
        self.cfg = self.load()
        return (self.cfg.get("name") or "Happy").strip()

    def keep(self, key, value):
        self.cfg.set(f"whatsapp.{key}", value)
        self.cfg.save()

    def plain(self, text):
        return " ".join(WORDS.findall((text or "").lower()))

    def find(self):
        """Happy's group: the one made before, else one with his name, else a new one with nobody else in it."""
        if self.id and time.monotonic() - self.synced < SYNC_SECONDS:
            return self.id
        groups = httpx.get(f"{whatsapp.BASE}/groups", headers=whatsapp.headers(), timeout=10).json()
        known = {g["id"]: g for g in groups}
        if self.id not in known:
            found = [g for g in groups if self.plain(g.get("name")) == self.plain(self.name)]
            self.id = found[0]["id"] if found else None
            if self.id:
                self.keep("own_chat_id", self.id)
        if self.id:
            self.sync(known.get(self.id, {}).get("name", ""))
        elif time.monotonic() - self.tried > AGAIN_SECONDS and (whatsapp.status() or {}).get("connected"):
            # THE BRIDGE RUNS BEFORE ANY PHONE IS LINKED, AND UNTIL ONE IS THERE IS NO ACCOUNT TO MAKE A GROUP ON.
            self.tried = time.monotonic()
            made = httpx.post(f"{whatsapp.BASE}/create-group", json={"name": self.name}, headers=whatsapp.headers(), timeout=20).json()
            if made.get("id"):
                self.id = made["id"]
                self.keep("own_chat_id", self.id)
                log.info("made the %s group on WhatsApp", self.name)
                self.sync(self.name)
                self.send("This is my chat. Write here from your phone and I'll do it on your computer and answer here.")
            else:
                log.warning("could not make the %s group: %s", self.name, made.get("error"))
        return self.id

    def sync(self, shown):
        """Puts the group's name and picture back in line with Happy's name and colour."""
        self.synced = time.monotonic()
        name = self.name
        if shown and shown != name:
            done = httpx.post(f"{whatsapp.BASE}/set-group-name", json={"group": self.id, "name": name}, headers=whatsapp.headers(), timeout=20).json()
            log.info("renamed the WhatsApp group to %s%s", name, f" ({done['error']})" if done.get("error") else "")
        colour = self.cfg.get("colour") or "#658761"
        wanted = f"{colour}/{PICTURE}"
        if self.cfg.get("whatsapp.own_chat_picture") != wanted:
            from happy.ui.picture import smile_jpeg

            photo = base64.b64encode(smile_jpeg(colour)).decode()
            done = httpx.post(f"{whatsapp.BASE}/set-group-photo", json={"group": self.id, "photo": photo}, headers=whatsapp.headers(), timeout=30).json()
            if done.get("error"):
                log.warning("could not set the WhatsApp group's picture: %s", done["error"])
            else:
                self.keep("own_chat_picture", wanted)

    def requests(self):
        """New messages the person wrote into the group since Happy started, never Happy's own; each is marked seen.
        Each comes as {id, sender, text}."""
        if not whatsapp.listening() or not self.find():
            return []
        found = httpx.get(f"{whatsapp.BASE}/messages/{self.id}", params={"limit": 10}, headers=whatsapp.headers(), timeout=10).json()
        mine = {p["id"] for p in httpx.get(f"{whatsapp.BASE}/pushed", params={"since": self.since - 60}, headers=whatsapp.headers(), timeout=10).json()}
        new = []
        for message in reversed(found if isinstance(found, list) else []):
            ident = message.get("id")
            body = (message.get("body") or "").strip()
            # ONLY THE OWNER'S OWN WORDS: NOT WHAT THIS COMPUTER SENT, NOT HAPPY'S SIGNED ANSWERS, NOT HIS MARKS ON THEM.
            # A MESSAGE THAT CARRIES HAPPY'S MARK ANYWHERE HAS HIS ANSWER IN IT ALREADY.
            if (not ident or ident in self.seen or ident in mine or not message.get("fromMe") or not body
                    or message.get("type") == "reaction" or SIGN in body or message.get("timestamp", 0) < self.since):
                continue
            self.seen.add(ident)
            self.phone_at = max(self.phone_at, time.time())
            # A VOICE NOTE'S BODY IS ONLY "[voice message]"; ITS WORDS ARE HEARD FROM THE SOUND BEFORE IT IS ACTED ON.
            voice = message.get("type") == "audio"
            request = {"id": ident, "sender": message.get("fromJid") or "", "text": "" if voice else body,
                       "type": message.get("type") or "chat", "at": message.get("timestamp") or time.time(), "voice": voice}
            self.mark(request, SEEN)
            new.append(request)
        return new

    def sound(self, request):
        """The voice note's own file on this computer, fetched from WhatsApp if need be; None when it cannot be had."""
        try:
            got = httpx.post(f"{whatsapp.BASE}/download-media", json={"messageId": request["id"], "chatId": self.id},
                             headers=whatsapp.headers(), timeout=60).json()
        except (httpx.HTTPError, ValueError) as error:
            log.warning("could not fetch a voice note: %s", error)
            return None
        if not got.get("local_path"):
            log.warning("could not fetch a voice note: %s", got.get("error"))
        return got.get("local_path")

    def mark(self, request, emoji):
        """Puts an emoji on the person's message, replacing the one before."""
        return self.post("react", {"chat": self.id, "messageId": request["id"], "emoji": emoji})

    def send(self, text, to=None):
        """Writes in the group, signed as Happy's; given the request it answers, as a reply quoting it."""
        if not self.id or not text.strip():
            return False
        order = {"groupId": self.id, "message": barred(text)}
        if to:
            order["replyTo"] = quoting(to)
        return self.post("send-group", order)

    def speak(self, samples, rate, to=None):
        """Sends a voice note in the group, answering the request it is given."""
        from happy.speech import voice_note

        if not self.id or samples is None or not len(samples):
            return False
        order = {"groupId": self.id, "audio": base64.b64encode(voice_note.ogg(samples, rate)).decode(),
                 "seconds": max(1, round(len(samples) / rate)), "waveform": base64.b64encode(voice_note.waveform(samples)).decode()}
        if to:
            order["replyTo"] = quoting(to)
        return self.post("send-voice", order)

    def post(self, route, order, tries=0):
        """Sends through the bridge and keeps it until the phone confirms it has it."""
        try:
            reply = httpx.post(f"{whatsapp.BASE}/{route}", json=order, headers=whatsapp.headers(), timeout=20).json()
        except (httpx.HTTPError, ValueError) as error:
            log.warning("could not write on WhatsApp: %s", error)
            return False
        if not reply.get("success"):
            log.warning("WhatsApp would not take a message: %s", reply.get("error"))
            return False
        self.seen.add(reply["messageId"])
        if route in ("react", "edit-message"):
            self.latest[(route, order.get("messageId"))] = reply["messageId"]
        with self.held:
            self.unconfirmed.append({"route": route, "order": order, "id": reply["messageId"], "at": time.time(), "tries": tries})
        return True

    def confirm(self):
        """Sends again what the phone has not confirmed in time; a copy that may still turn up is deleted first."""
        with self.held:
            if not self.unconfirmed:
                return
            earliest = min(u["at"] for u in self.unconfirmed)
        try:
            pushed = httpx.get(f"{whatsapp.BASE}/pushed", params={"since": earliest - 5}, headers=whatsapp.headers(), timeout=10).json()
        except (httpx.HTTPError, ValueError):
            return
        known = {p["id"]: p.get("receipts") or [] for p in pushed}
        confirmed = [p.get("at", 0) for p in pushed if p.get("receipts")]
        if confirmed:
            self.phone_at = max(self.phone_at, max(confirmed))
        with self.held:
            sent_before, self.unconfirmed = self.unconfirmed, []
        renewed = False
        for sent in sent_before:
            # A BRIDGE STARTED SINCE HAS NO RECORD OF IT, SO WHETHER IT ARRIVED CANNOT BE KNOWN; IT IS LEFT BE.
            if sent["id"] not in known or known[sent["id"]]:
                continue
            if time.time() - sent["at"] < CONFIRM_SECONDS or self.phone_at <= sent["at"]:
                with self.held:
                    self.unconfirmed.append(sent)
                continue
            if self.latest.get((sent["route"], sent["order"].get("messageId")), sent["id"]) != sent["id"]:
                continue
            what = {"react": "mark", "edit-message": "answer", "send-voice": "voice note"}.get(sent["route"], "message")
            if sent["tries"] + 1 >= TRIES:
                log.warning("the phone never confirmed a WhatsApp %s after %d tries", what, TRIES)
                usage.event(self.cfg, "whatsapp_redelivered", what=what, tries=sent["tries"] + 1, gave_up=True)
                continue
            log.info("the phone did not confirm a WhatsApp %s; sending it again", what)
            usage.event(self.cfg, "whatsapp_redelivered", what=what, tries=sent["tries"] + 1, gave_up=False)
            # THE PHONE IS ONLINE YET DROPPED IT: IT HAS MOST LIKELY LOST STEP WITH THE GROUP'S KEY. A FRESH KEY GOES OUT WITH THE NEXT SEND.
            if not renewed:
                renewed = True
                try:
                    httpx.post(f"{whatsapp.BASE}/reset-group-key", json={"group": self.id}, headers=whatsapp.headers(), timeout=15)
                except httpx.HTTPError:
                    pass
            # A MARK OR AN EDIT REPLACES WHAT WAS THERE, SO IT IS SIMPLY SENT AGAIN; A MESSAGE WOULD SHOW TWICE.
            if sent["route"] in ("send-group", "send-voice"):
                try:
                    httpx.post(f"{whatsapp.BASE}/delete-message", json={"chat": self.id, "messageId": sent["id"]},
                               headers=whatsapp.headers(), timeout=15)
                except httpx.HTTPError:
                    pass
            self.post(sent["route"], sent["order"], sent["tries"] + 1)

    def pairs(self):
        """Takes a phone that sent itself to Happy, tests it, and says so in the group the first time that phone is seen."""
        from happy.integrations import push

        if time.monotonic() - self.paired_at < PAIR_SECONDS or not whatsapp.listening():
            return
        self.paired_at = time.monotonic()
        cfg = self.load()
        new = push.pair(cfg, self.since - PAIR_BACK)
        if not new:
            return
        log.info("a phone sent itself for notifications%s", " again" if new["again"] else "")
        told = push.tell(cfg, self.name, "This phone will now hear from me when I answer you on WhatsApp.")
        usage.event(cfg, "phone_paired", first_time=not new["again"], via="page", test_arrived=bool(told), service=push.service(new["endpoint"]))
        if told and not new["again"] and self.find():
            self.send("Your phone is set up. I'll notify you there whenever I answer you here.")

    def link(self):
        """The group's invite link, kept once known; opening it on the phone opens the group. '' when WhatsApp won't say."""
        known = self.cfg.get("whatsapp.own_chat_link") or ""
        if known.startswith(f"{self.id}|"):
            return known.split("|", 1)[1]
        try:
            link = httpx.get(f"{whatsapp.BASE}/group-invite", params={"group": self.id}, headers=whatsapp.headers(), timeout=10).json().get("link") or ""
        except (httpx.HTTPError, ValueError, AttributeError):
            return ""
        if link:
            self.keep("own_chat_link", f"{self.id}|{link}")
        return link

    def write_under(self, to, text):
        """Adds the answer to the person's own message, under their question; False when that cannot be done."""
        if not to or to.get("later") or to.get("type", "chat") != "chat" or time.time() - to.get("at", 0) > EDIT_SECONDS:
            return False
        return self.post("edit-message", {"chat": self.id, "messageId": to["id"], "message": f"{asked(to['text'])}\n\n{barred(text)}"})

    def answer(self, text, to=None, failed=False):
        """Puts the answer under the question, in the same bubble, or replies to it when it cannot; clears the mark;
        then notifies the person's phone."""
        if to and to.get("voice") and to.get("text") and not to.get("later"):
            # WHAT WAS HEARD COMES FIRST, SO A MISHEARD WORD IS PLAIN TO SEE.
            text = f"_Heard: \u201c{to['text']}\u201d_\n\n{text}"
        if not text.strip() or not (self.write_under(to, text) or self.send(text, to)):
            return False
        if to:
            self.mark(to, FAILED if failed else DONE)
        # THE SETTINGS ARE READ FRESH, SO A PHONE PAIRED SINCE HAPPY STARTED IS NOTIFIED TOO.
        self.cfg = self.load()
        if self.cfg.get("notify.phones") and not ring(self.cfg, text, self.link()):
            # A PHONE THAT TOOK HAPPY OFF ITS HOME SCREEN, OR CLEARED ITS BROWSER, IS FORGOTTEN; SAY SO WHERE IT WILL BE SEEN.
            self.send("Your phone stopped getting my notifications. Set it up again in my settings, under WhatsApp.")
        return True
