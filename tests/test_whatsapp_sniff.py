"""WhatsApp's bridge names file types from their first bytes where libmagic is missing, as on a stock Mac or Windows."""

from whatsapp_server import sniff


def test_the_kinds_whatsapp_sends_are_named_from_their_first_bytes():
    assert sniff.from_buffer(b"\xff\xd8\xff\xe0" + b"\x00" * 16, mime=True) == "image/jpeg"
    assert sniff.from_buffer(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8, mime=True) == "image/png"
    assert sniff.from_buffer(b"RIFF\x00\x00\x00\x00WEBPVP8 ", mime=True) == "image/webp"
    assert sniff.from_buffer(b"\x00\x00\x00\x18ftypisom", mime=True) == "video/mp4"
    assert sniff.from_buffer(b"\x00\x00\x00\x18ftypM4A ", mime=True) == "audio/mp4"
    assert sniff.from_buffer(b"OggS\x00\x02", mime=True) == "audio/ogg"
    assert sniff.from_buffer(b"%PDF-1.7\n", mime=True) == "application/pdf"
    assert sniff.from_buffer(b"PK\x03\x04....word/document.xml", mime=True).endswith("wordprocessingml.document")
    assert sniff.from_buffer(b"just a note", mime=True) == "text/plain"
    assert sniff.from_buffer(b"\x00\x01\x02\xfe\xff", mime=True) == "application/octet-stream"
