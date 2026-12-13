"""A screenshot goes to Claude small enough for its connection, and labelled as what it is."""

import sys

import pytest

from happy.tools import Image


def test_a_picture_is_labelled_by_its_own_bytes():
    assert Image(b"\xff\xd8\xff\xe0rest").mime == "image/jpeg"
    assert Image(b"\x89PNG\r\n\x1a\nrest").mime == "image/png"
    assert Image(b"RIFF\x00\x00\x00\x00WEBPrest").mime == "image/webp"


@pytest.mark.skipif(sys.platform != "darwin", reason="sips is macOS's")
def test_a_screenshot_is_shrunk_to_a_jpeg(tmp_path):
    import subprocess

    from happy.tools.screen import shrink

    big = tmp_path / "big.png"
    subprocess.run(["sips", "-s", "format", "png", "-z", "2000", "3000", "/System/Library/CoreServices/CoreTypes.bundle/Contents/Resources/GenericApplicationIcon.icns", "--out", str(big)],
                   capture_output=True)
    if not big.exists():
        pytest.skip("no picture to shrink")
    small = Image(shrink(big.read_bytes()))
    assert small.mime == "image/jpeg" and len(small.png) < big.stat().st_size
