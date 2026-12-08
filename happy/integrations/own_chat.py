"""Happy's own WhatsApp group: what the person writes there from their phone is a request, and the answer goes back there."""

import base64
import logging
import re
import time

import httpx

from happy.integrations import whatsapp

log = logging.getLogger("happy.whatsapp")

WORDS = re.compile(r"[^\W_]+", re.UNICODE)
# A GROUP WHATSAPP REFUSED TO MAKE IS NOT ASKED FOR AGAIN EVERY FEW SECONDS.
AGAIN_SECONDS = 600
# HOW OFTEN THE GROUP'S NAME AND PICTURE ARE CHECKED AGAINST THE SETTINGS.
SYNC_SECONDS = 60
# BUMPED WHEN THE DRAWING ITSELF CHANGES, SO EVERY GROUP GETS THE NEW PICTURE.
PICTURE = 1
# EVERYTHING HAPPY WRITES IN THE GROUP STARTS WITH THIS, SO HIS MESSAGES AND THE PERSON'S TELL APART AT A GLANCE:
# BOTH COME FROM THE SAME ACCOUNT, SO WHATSAPP DRAWS THEM ALIKE. IT IS HIS MOUTH IN TEXT: A CURVE WITH A BALL AT
# EACH CORNER, AS CLOSE TO HIS LOGO AS A MESSAGE CAN GET; THE 🙂 EMOJI WAS TAKEN FOR DISAPPOINTMENT.
SIGN = "•‿•"
# ON A REQUEST: SEEN AS SOON AS HAPPY READS IT, THEN ANSWERED, OR NOT.
SEEN, DONE, FAILED = "👀", "✅", "❌"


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
        elif time.monotonic() - self.tried > AGAIN_SECONDS:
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
            if (not ident or ident in self.seen or ident in mine or not message.get("fromMe") or not body
                    or message.get("type") == "reaction" or body.startswith(SIGN) or message.get("timestamp", 0) < self.since):
                continue
            self.seen.add(ident)
            request = {"id": ident, "sender": message.get("fromJid") or "", "text": body}
            self.mark(request, SEEN)
            new.append(request)
        return new

    def mark(self, request, emoji):
        """Puts an emoji on the person's message, replacing the one before."""
        try:
            done = httpx.post(f"{whatsapp.BASE}/react", json={"chat": self.id, "messageId": request["id"], "emoji": emoji},
                              headers=whatsapp.headers(), timeout=15).json()
        except (httpx.HTTPError, ValueError) as error:
            log.warning("could not mark a WhatsApp request: %s", error)
            return False
        if done.get("messageId"):
            self.seen.add(done["messageId"])
        return bool(done.get("success"))

    def send(self, text, to=None):
        """Writes in the group, signed as Happy's; given the request it answers, as a reply quoting it."""
        if not self.id or not text.strip():
            return False
        order = {"groupId": self.id, "message": f"{SIGN} {text.strip()}"}
        if to:
            order["replyTo"] = {"id": to["id"], "sender": to.get("sender") or "", "body": to.get("text") or ""}
        try:
            reply = httpx.post(f"{whatsapp.BASE}/send-group", json=order, headers=whatsapp.headers(), timeout=20).json()
        except (httpx.HTTPError, ValueError) as error:
            log.warning("could not answer on WhatsApp: %s", error)
            return False
        if reply.get("messageId"):
            self.seen.add(reply["messageId"])
        return bool(reply.get("success"))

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

    def answer(self, text, to=None, failed=False):
        """Replies to the request in the group, marks it done, then notifies the person's phone, since nothing from
        their own account rings it."""
        from happy.integrations import push

        if not self.send(text, to):
            return False
        if to:
            self.mark(to, FAILED if failed else DONE)
        # NAME READS THE SETTINGS FRESH, SO A PHONE PAIRED SINCE HAPPY STARTED IS NOTIFIED TOO.
        name = self.name
        before = len(push.phones(self.cfg))
        if before:
            push.tell(self.cfg, name, text, self.link())
            # A PHONE THAT TOOK HAPPY OFF ITS HOME SCREEN, OR CLEARED ITS BROWSER, IS FORGOTTEN; SAY SO WHERE IT WILL BE SEEN.
            if len(push.phones(self.cfg)) < before:
                self.send("Your phone stopped getting my notifications. Set it up again in my settings, under WhatsApp.")
        return True
