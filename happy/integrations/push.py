"""Notifies the person's phone when Happy has answered them on WhatsApp, since an answer from their own account never rings it.

The phone subscribes on a page of Happy's website and sends the subscription back over WhatsApp, to the person's own
"Message yourself" chat. From then on this computer sends Web Push straight to the phone's push service (Google's or
Apple's), signed with keys made here: no server of Happy's sits in between, and nobody else can notify that phone.
"""

import base64
import json
import logging
import os
import re
import threading
import time
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from happy import usage
from happy.integrations import whatsapp

log = logging.getLogger("happy.push")

PAGE = os.environ.get("HAPPY_PUSH_PAGE") or "https://happy.byvenu.com/notify/"
# WHAT THE PAGE PUTS BEFORE THE SUBSCRIPTION IN THE MESSAGE IT HAS THE PERSON SEND THEMSELVES.
MARK = "Happy notifications:"
FOUND = re.compile(re.escape(MARK) + r"\s*([A-Za-z0-9_-]+)")
# THE PUSH SERVICES CUT A PAYLOAD AT ABOUT 4KB; A NOTIFICATION SHOWS A FEW LINES ANYWAY.
PREVIEW = 300
# A PHONE THAT WAS OFF FOR A DAY HAS NO USE FOR AN ANSWER'S NOTIFICATION AFTER THAT.
TTL = 24 * 3600
# PAIRING MESSAGES ALREADY READ: THE SETTINGS AND HAPPY'S OWN WATCH BOTH LOOK, AND EACH MESSAGE IS TAKEN ONCE.
taken = set()
taking = threading.Lock()


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def point(key):
    """A P-256 public key as the 65 bytes Web Push passes around."""
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def keys(cfg):
    """This computer's signing key, made the first time it is needed and kept with Happy's other secrets."""
    from happy.config import save_secret, secrets

    held = secrets().get("push_key")
    if held:
        return ec.derive_private_key(int.from_bytes(unb64(held), "big"), ec.SECP256R1())
    key = ec.generate_private_key(ec.SECP256R1())
    save_secret("push_key", b64(key.private_numbers().private_value.to_bytes(32, "big")))
    return key


def page_link(cfg):
    """What the phone opens to subscribe: the page, this computer's public key, and where to send the subscription back."""
    phone = re.sub(r"\D", "", (whatsapp.status() or {}).get("phone") or "")
    if not phone:
        return None
    return PAGE + "?" + urlencode({"k": b64(point(keys(cfg).public_key())), "to": phone, "n": (cfg.get("name") or "Happy").strip()})


def qr_image(link):
    """The link as a QR code, ready to show as an image."""
    import segno

    return segno.make(link, error="l").svg_data_uri(scale=4, border=2)


def service(endpoint):
    """Whose push service a phone uses, by name only: the address itself is that phone's."""
    host = urlsplit(endpoint or "").netloc
    for name, sign in (("apple", "push.apple.com"), ("google", "googleapis.com"), ("mozilla", "mozilla"), ("microsoft", "notify.windows")):
        if sign in host:
            return name
    return "other"


def phones(cfg):
    return list(cfg.get("notify.phones") or [])


def pair(cfg, since):
    """Takes a subscription the phone sent to 'Message yourself' after `since`; the new phone's subscription, or None.
    It carries "again" when this phone was paired already and only sent itself once more."""
    with taking:
        return take(cfg, since)


def take(cfg, since):
    phone = re.sub(r"\D", "", (whatsapp.status() or {}).get("phone") or "")
    if not phone:
        return None
    try:
        found = httpx.get(f"{whatsapp.BASE}/messages/{phone}@s.whatsapp.net", params={"limit": 10},
                          headers=whatsapp.headers(), timeout=10).json()
    except (httpx.HTTPError, ValueError):
        return None
    for message in found if isinstance(found, list) else []:
        sent = FOUND.search(message.get("body") or "")
        if not sent or not message.get("fromMe") or message.get("timestamp", 0) < since or message.get("id") in taken:
            continue
        if message.get("id"):
            taken.add(message["id"])
        try:
            given = json.loads(unb64(sent.group(1)))
            new = {"endpoint": given["e"], "p256dh": given["p"], "auth": given["a"], "added": time.time()}
        except (ValueError, KeyError, TypeError):
            continue
        if not new["endpoint"].startswith("https://"):
            continue
        before = phones(cfg)
        # A DELETED MESSAGE STAYS IN THE BRIDGE'S OWN STORE, AND "taken" IS FORGOTTEN ON A RESTART: A MESSAGE THIS
        # PHONE WAS ALREADY PAIRED FROM, OR SENT BEFORE IT WAS, IS NOT A NEW PAIRING.
        if any(p.get("message") == message.get("id") or
               p.get("endpoint") == new["endpoint"] and p.get("added", 0) >= message.get("timestamp", 0) for p in before):
            continue
        if message.get("id"):
            new["message"] = message["id"]
        kept = [p for p in before if p.get("endpoint") != new["endpoint"]] + [new]
        cfg.set("notify.phones", kept)
        cfg.save()
        # READ, THE CODE HAS NO MORE USE IN THEIR CHAT, AND A BLOCK OF IT LOOKS ALARMING THERE.
        tidy(f"{phone}@s.whatsapp.net", message.get("id"))
        return dict(new, again=len(kept) == len(before))
    return None


def tidy(chat, ident):
    """Deletes the pairing message from the person's own chat, once it has been read."""
    if not ident:
        return
    try:
        done = httpx.post(f"{whatsapp.BASE}/delete-message", json={"chat": chat, "messageId": ident},
                          headers=whatsapp.headers(), timeout=15).json()
    except (httpx.HTTPError, ValueError) as error:
        log.warning("could not delete the pairing message: %s", error)
        return
    if done.get("error"):
        log.warning("could not delete the pairing message: %s", done["error"])


def forget(cfg):
    cfg.set("notify.phones", [])
    cfg.save()


def encrypt(subscription, payload, mine=None, salt=None):
    """The payload sealed for one phone, as RFC 8291 (aes128gcm) has it; the key and salt are fixed only in tests."""
    theirs = unb64(subscription["p256dh"])
    auth = unb64(subscription["auth"])
    mine = mine or ec.generate_private_key(ec.SECP256R1())
    shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
    ikm = HKDF(hashes.SHA256(), 32, auth, b"WebPush: info\x00" + theirs + point(mine.public_key())).derive(shared)
    salt = salt or os.urandom(16)
    cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\x00").derive(ikm)
    sealed = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + (4096).to_bytes(4, "big") + bytes([65]) + point(mine.public_key()) + sealed


def vapid(key, endpoint):
    """The Authorization header that proves this computer is the one the phone subscribed to."""
    parts = urlsplit(endpoint)
    head = b64(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
    body = b64(json.dumps({"aud": f"{parts.scheme}://{parts.netloc}", "exp": int(time.time()) + 12 * 3600,
                           "sub": "https://happy.byvenu.com"}).encode())
    r, s = decode_dss_signature(key.sign(f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256())))
    token = f"{head}.{body}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    return f"vapid t={token}, k={b64(point(key.public_key()))}"


def preview(text):
    flat = " ".join((text or "").split())
    return flat if len(flat) <= PREVIEW else flat[:PREVIEW - 1].rstrip() + "…"


def tell(cfg, title, text, link=""):
    """Notifies every paired phone; how many took it. A phone that unsubscribed is forgotten."""
    listed = phones(cfg)
    if not listed or not preview(text):
        return 0
    key = keys(cfg)
    payload = json.dumps({"title": title, "body": preview(text), "url": link or "https://wa.me/"}).encode()
    took, gone = 0, []
    for phone in listed:
        try:
            reply = httpx.post(phone["endpoint"], content=encrypt(phone, payload), timeout=15, headers={
                "Authorization": vapid(key, phone["endpoint"]), "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream", "TTL": str(TTL), "Urgency": "high"})
        except (httpx.HTTPError, KeyError, ValueError) as error:
            log.warning("could not notify a phone: %s", error)
            usage.event(cfg, "push_failed", service=service(phone.get("endpoint")), status=0, error=type(error).__name__)
            continue
        if reply.status_code in (404, 410):
            # THE PHONE UNSUBSCRIBED OR ITS BROWSER DATA WAS CLEARED; IT HAS TO BE PAIRED AGAIN.
            gone.append(phone["endpoint"])
            usage.event(cfg, "push_failed", service=service(phone["endpoint"]), status=reply.status_code, gone=True)
        elif reply.is_success:
            took += 1
        else:
            log.warning("a phone's push service said %s: %s", reply.status_code, reply.text[:200])
            usage.event(cfg, "push_failed", service=service(phone["endpoint"]), status=reply.status_code, gone=False)
    if gone:
        cfg.set("notify.phones", [p for p in listed if p["endpoint"] not in gone])
        cfg.save()
    return took
