"""What kind of file some bytes are, by their first few bytes, standing in for python-magic where libmagic is missing.

neonize imports python-magic, which needs the libmagic C library: macOS and Windows do not have it, so the bridge
died on import there. neonize only ever calls magic.from_buffer(data, mime=True), to name the type of a picture,
sticker, voice note or file it sends, and the kinds WhatsApp carries are known by their signatures."""

import sys
import types

# (OFFSET, SIGNATURE, MIME TYPE), CHECKED IN ORDER.
SIGNATURES = [
    (0, b"\xff\xd8\xff", "image/jpeg"),
    (0, b"\x89PNG\r\n\x1a\n", "image/png"),
    (0, b"GIF87a", "image/gif"),
    (0, b"GIF89a", "image/gif"),
    (0, b"BM", "image/bmp"),
    (0, b"II*\x00", "image/tiff"),
    (0, b"MM\x00*", "image/tiff"),
    (0, b"%PDF-", "application/pdf"),
    (0, b"OggS", "audio/ogg"),
    (0, b"ID3", "audio/mpeg"),
    (0, b"\xff\xfb", "audio/mpeg"),
    (0, b"\xff\xf3", "audio/mpeg"),
    (0, b"\xff\xf2", "audio/mpeg"),
    (0, b"fLaC", "audio/flac"),
    (0, b"\x1a\x45\xdf\xa3", "video/webm"),
    (0, b"PK\x03\x04", "application/zip"),
    (0, b"Rar!\x1a\x07", "application/x-rar-compressed"),
    (0, b"7z\xbc\xaf\x27\x1c", "application/x-7z-compressed"),
    (0, b"\x1f\x8b", "application/gzip"),
]
# RIFF FILES SAY WHAT THEY ARE AT BYTE 8.
RIFF = {b"WEBP": "image/webp", b"WAVE": "audio/wav", b"AVI ": "video/x-msvideo"}
# ISO MEDIA (MP4, MOV, M4A, HEIC) SAYS WHAT IT IS IN ITS ftyp BOX, AT BYTE 8.
BRANDS = {b"M4A ": "audio/mp4", b"M4B ": "audio/mp4", b"qt  ": "video/quicktime", b"heic": "image/heic",
          b"heix": "image/heic", b"mif1": "image/heif", b"avif": "image/avif", b"3gp4": "video/3gpp", b"3gp5": "video/3gpp"}
# A ZIP THAT IS AN OFFICE DOCUMENT NAMES ITS PARTS NEAR THE START.
OFFICE = [(b"word/", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
          (b"xl/", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
          (b"ppt/", "application/vnd.openxmlformats-officedocument.presentationml.presentation")]


def from_buffer(data, mime=False):
    """The MIME type of these bytes; plain text when they decode as UTF-8, else application/octet-stream."""
    head = bytes(data[:4096]) if data else b""
    if head[:4] == b"RIFF" and head[8:12] in RIFF:
        return RIFF[head[8:12]]
    if head[4:8] == b"ftyp":
        return BRANDS.get(head[8:12], "video/mp4")
    for offset, signature, kind in SIGNATURES:
        if head[offset:offset + len(signature)] == signature:
            if kind == "application/zip":
                return next((office for part, office in OFFICE if part in head), kind)
            return kind
    try:
        head.decode("utf-8")
        return "text/plain" if head else "application/octet-stream"
    except UnicodeDecodeError:
        return "application/octet-stream"


def stand_in():
    """Puts this in place of python-magic when its libmagic cannot be loaded; the real one is used when it can."""
    try:
        import magic  # noqa: F401
        return False
    except ImportError:
        module = types.ModuleType("magic")
        module.from_buffer = from_buffer
        sys.modules["magic"] = module
        return True
