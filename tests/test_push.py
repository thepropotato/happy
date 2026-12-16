"""Notifying the phone: the sealing matches RFC 8291's own example, and the signature can be checked."""

import json

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from happy.integrations import push


def test_sealing_matches_the_rfc_example():
    # RFC 8291, SECTION 5.
    mine = ec.derive_private_key(int.from_bytes(push.unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
    phone = {"p256dh": "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
             "auth": "BTBZMqHH6r4Tts7J_aSIgg"}
    sealed = push.encrypt(phone, b"When I grow up, I want to be a watermelon", mine, push.unb64("DGv6ra1nlYgDCS1FRnbzlw"))
    assert push.b64(sealed) == ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8w"
                                "EqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_the_signature_checks_out_against_the_public_key():
    key = ec.generate_private_key(ec.SECP256R1())
    header = push.vapid(key, "https://fcm.googleapis.com/fcm/send/abc")
    token = header.split("t=")[1].split(",")[0]
    head, body, signature = token.split(".")
    raw = push.unb64(signature)
    key.public_key().verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                            f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))
    assert json.loads(push.unb64(body))["aud"] == "https://fcm.googleapis.com"
    assert header.endswith(push.b64(push.point(key.public_key())))
