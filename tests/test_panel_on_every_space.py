"""On a Mac the panel opens on the Space in front, then joins the others in a later turn of the event loop."""

import sys
from types import SimpleNamespace

from happy.ui import overlay

EVERY_SPACE, THIS_SPACE = 1, 2


def test_panel_comes_to_this_space_before_it_joins_them_all(monkeypatch):
    done, later = [], []
    window = SimpleNamespace(
        orderOut_=lambda _: done.append("out"), orderFrontRegardless=lambda: done.append("front"),
        makeKeyWindow=lambda: None, setLevel_=lambda level: None, setHidesOnDeactivate_=lambda on: None,
        isOnActiveSpace=lambda: True, setCollectionBehavior_=lambda how: done.append(how & (EVERY_SPACE | THIS_SPACE)))
    monkeypatch.setitem(sys.modules, "objc", SimpleNamespace(
        objc_object=lambda c_void_p: SimpleNamespace(window=lambda: window)))
    monkeypatch.setattr(overlay, "native", lambda: True)
    monkeypatch.setattr(overlay, "come_forward", lambda: None)
    monkeypatch.setattr(overlay.QTimer, "singleShot", lambda wait, call: later.append(call))
    panel = SimpleNamespace(place=lambda: None, winId=lambda: 1, show=lambda: done.append("show"), raise_=lambda: None,
                            activateWindow=lambda: None, isVisible=lambda: True)
    overlay.Face.show_panel(SimpleNamespace(panel=panel, send_panel=lambda word: None))
    assert done == ["out", THIS_SPACE, "show", "front"]
    for call in later:
        call()
    assert done[-1] == EVERY_SPACE
