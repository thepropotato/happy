"""Notifies the person's phone through Web Push: straight from this computer to the phone's push service (Google's or
Apple's), sealed so only that phone can read it, and signed so nobody else can notify it.
"""

import base64
import json
import logging
import os
import time
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from happy import usage

log = logging.getLogger("happy.push")

# THE PUSH SERVICES CUT A PAYLOAD AT ABOUT 4KB; A NOTIFICATION SHOWS A FEW LINES ANYWAY.
PREVIEW = 300
# A PHONE THAT WAS OFF FOR A DAY HAS NO USE FOR AN ANSWER'S NOTIFICATION AFTER THAT.
TTL = 24 * 3600


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def point(key):
    """A P-256 public key as the 65 bytes Web Push passes around."""
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def signer(held):
    """A signing key from the form it is kept in."""
    return ec.derive_private_key(int.from_bytes(unb64(held), "big"), ec.SECP256R1())


def keys(cfg):
    """This computer's signing key, made the first time it is needed and kept with Happy's other secrets."""
    from happy.config import save_secret, secrets

    held = secrets().get("push_key")
    if held:
        return signer(held)
    key = ec.generate_private_key(ec.SECP256R1())
    save_secret("push_key", b64(key.private_numbers().private_value.to_bytes(32, "big")))
    return key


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


def post(phone, key, payload):
    """Gives one phone's push service a notification; the status it answered with."""
    reply = httpx.post(phone["endpoint"], content=encrypt(phone, json.dumps(payload).encode()), timeout=15, headers={
        "Authorization": vapid(key, phone["endpoint"]), "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream", "TTL": str(TTL), "Urgency": "high"})
    if reply.status_code >= 300:
        log.warning("a phone's push service said %s: %s", reply.status_code, reply.text[:200])
    return reply.status_code


def tell(cfg, title, text, link=""):
    """Notifies every paired phone; how many took it. A phone that unsubscribed is forgotten."""
    listed = phones(cfg)
    if not listed or not preview(text):
        return 0
    key = keys(cfg)
    payload = {"title": title, "body": preview(text), "url": link or "https://wa.me/"}
    took, gone = 0, []
    for phone in listed:
        try:
            status = post(phone, key, payload)
        except (httpx.HTTPError, KeyError, ValueError) as error:
            log.warning("could not notify a phone: %s", error)
            usage.event(cfg, "push_failed", service=service(phone.get("endpoint")), status=0, error=type(error).__name__)
            continue
        if status in (404, 410):
            # THE PHONE UNSUBSCRIBED OR ITS BROWSER DATA WAS CLEARED; IT HAS TO BE PAIRED AGAIN.
            gone.append(phone["endpoint"])
            usage.event(cfg, "push_failed", service=service(phone["endpoint"]), status=status, gone=True)
        elif status < 300:
            took += 1
        else:
            usage.event(cfg, "push_failed", service=service(phone["endpoint"]), status=status, gone=False)
    if gone:
        cfg.set("notify.phones", [p for p in listed if p["endpoint"] not in gone])
        cfg.save()
    return took
