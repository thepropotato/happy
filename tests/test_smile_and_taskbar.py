"""On Windows the smile stays out from under the taskbar, on whichever edge it sits, and goes back when it moves."""

from types import SimpleNamespace

from PySide6.QtCore import QPoint, QRect

from happy.ui import overlay

WHOLE = QRect(0, 0, 1536, 864)


class Smile:
    def __init__(self, x, y):
        self.at = QPoint(x, y)

    def geometry(self):
        return QRect(self.at.x(), self.at.y(), *overlay.SMILE_SIZE)

    def width(self):
        return overlay.SMILE_SIZE[0]

    def height(self):
        return overlay.SMILE_SIZE[1]

    def move(self, x, y=None):
        self.at = QPoint(x, y) if y is not None else x


def windows_with(monkeypatch, clear):
    screen = SimpleNamespace(geometry=lambda: WHOLE, availableGeometry=lambda: clear)
    monkeypatch.setattr(overlay.sys, "platform", "win32")
    monkeypatch.setattr(overlay, "clear_area", lambda s: clear)
    monkeypatch.setattr(overlay, "QGuiApplication", SimpleNamespace(screenAt=lambda p: screen, primaryScreen=lambda: screen,
                                                                    screens=lambda: [screen]))


def face(x=None, y=None):
    smile = Smile(0, 0)
    cfg = {"face.x": x, "face.y": y}
    return SimpleNamespace(mascot=smile, cfg=SimpleNamespace(get=cfg.get)), smile


def place(f, cfg=None):
    overlay.Face.place_mascot(f, cfg)


def test_the_corner_is_above_a_taskbar_along_the_bottom(monkeypatch):
    windows_with(monkeypatch, QRect(0, 0, 1536, 816))
    f, smile = face()
    f.keep_clear = lambda: overlay.Face.keep_clear(f)
    place(f)
    seen_bottom = smile.geometry().bottom() - overlay.SMILE_INSET[1]
    assert seen_bottom < 816 and 816 - seen_bottom <= overlay.CORNER + 1


def test_the_corner_moves_left_of_a_taskbar_on_the_right(monkeypatch):
    windows_with(monkeypatch, QRect(0, 0, 1476, 864))
    f, smile = face()
    f.keep_clear = lambda: overlay.Face.keep_clear(f)
    place(f)
    assert smile.geometry().right() - overlay.SMILE_INSET[0] < 1476


def test_a_smile_put_under_the_taskbar_is_nudged_out_and_where_it_was_put_is_kept(monkeypatch):
    windows_with(monkeypatch, QRect(0, 0, 1536, 816))
    f, smile = face(700, 790)
    f.keep_clear = lambda: overlay.Face.keep_clear(f)
    place(f)
    assert smile.at.x() == 700 and smile.geometry().bottom() - overlay.SMILE_INSET[1] <= 815
    assert f.cfg.get("face.y") == 790


def test_a_smile_clear_of_the_taskbar_stays_where_it_was_put(monkeypatch):
    windows_with(monkeypatch, QRect(0, 0, 1536, 816))
    f, smile = face(1422, 736)
    f.keep_clear = lambda: overlay.Face.keep_clear(f)
    place(f)
    assert (smile.at.x(), smile.at.y()) == (1422, 736)


def test_on_the_mac_the_smile_is_never_moved_for_the_dock(monkeypatch):
    windows_with(monkeypatch, QRect(0, 25, 1536, 760))
    monkeypatch.setattr(overlay.sys, "platform", "darwin")
    f, smile = face(700, 820)
    overlay.Face.keep_clear(f)
    smile.move(700, 820)
    overlay.Face.keep_clear(f)
    assert (smile.at.x(), smile.at.y()) == (700, 820)
