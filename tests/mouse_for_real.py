"""Works a real window with Happy's mouse, on a real screen: run by the Windows build, and by hand with `python tests/mouse_for_real.py`."""

import subprocess
import sys
import tempfile
import time
from pathlib import Path

COLOUR = (40, 120, 200)
PLACE = (200, 200, 400, 300)


def window(title, log, x, y, wide, tall):
    """A window of one colour that writes down what the mouse does in it."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QWidget

    def note(*said):
        with open(log, "a", encoding="utf-8") as file:
            print(*said, file=file)

    class Pad(QWidget):
        def spot(self, event):
            return round(event.position().x()), round(event.position().y())

        def mousePressEvent(self, event):
            self.pressed = time.monotonic()
            note(event.button().name, "down", *self.spot(event))

        def mouseReleaseEvent(self, event):
            note(event.button().name, "up", *self.spot(event), round(time.monotonic() - self.pressed, 1))

        def mouseDoubleClickEvent(self, event):
            note("double")

        def wheelEvent(self, event):
            note("wheel", "down" if (event.angleDelta().y() or event.pixelDelta().y()) < 0 else "up")

    app = QApplication([])
    pad = Pad(None, Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.FramelessWindowHint)
    pad.setWindowTitle(title)
    pad.setStyleSheet("background: rgb(%d, %d, %d)" % COLOUR)
    pad.setGeometry(*(int(v) for v in (x, y, wide, tall)))
    pad.show()
    app.exec()


def opened(title, log, *place):
    from happy.system import native

    process = subprocess.Popen([sys.executable, __file__, title, log, *map(str, place)])
    for _ in range(60):
        time.sleep(0.5)
        box = next((box for _, box, name in native.stack() if name == title), None)
        if box:
            time.sleep(1)
            return process, box
    process.kill()
    raise SystemExit(f"{title} never opened")


def main():
    from PySide6.QtGui import QImage

    from happy.tools import screen

    log = str(Path(tempfile.mkdtemp()) / "mouse.txt")
    Path(log).touch()
    pad, box = opened("Happy mouse pad", log, *PLACE)
    cover = None

    def at(x, y):
        left, top, wide, tall = screen.view.box
        return round((box[0] + x - left) * screen.view.size[0] / wide), round((box[1] + y - top) * screen.view.size[1] / tall)

    def said():
        time.sleep(0.5)
        lines = Path(log).read_text(encoding="utf-8").split("\n")[:-1]
        Path(log).write_text("", encoding="utf-8")
        return lines

    def near(line, x, y):
        return all(abs(int(a) - b) <= 4 for a, b in zip(line.split()[2:4], (x, y)))

    def do(action, x, y, to=(None, None), **more):
        shown = screen.mouse(action, "the pad", *at(x, y), *(at(*to) if to[0] else to), **more)
        print(f"{action}: {getattr(shown, 'note', shown)[:100]}")
        return getattr(shown, "note", shown), said()

    try:
        picture = screen.look_at_screen()
        assert hasattr(picture, "png"), picture
        seen = QImage.fromData(picture.png).pixelColor(*at(200, 150))
        # A DISPLAY'S OWN COLOURS SHIFT A LITTLE, SO ONLY ITS BEING THIS BLUE IS ASKED.
        assert seen.blue() > seen.green() > seen.red(), f"the picture does not show the window: {seen.getRgb()}"
        _, lines = do("click", 100, 80)
        assert len(lines) == 2 and near(lines[0], 100, 80) and near(lines[1], 100, 80), lines
        _, lines = do("double_click", 120, 90)
        assert "double" in lines, lines
        _, lines = do("right_click", 120, 90)
        assert lines[0].startswith("RightButton down"), lines
        _, lines = do("hold", 120, 90, seconds=1.5)
        assert float(lines[-1].split()[-1]) >= 1.4, lines
        _, lines = do("drag", 60, 60, to=(300, 200))
        assert near(lines[0], 60, 60) and near(lines[-1], 300, 200), lines
        for way in ("down", "up"):
            _, lines = do(f"scroll_{way}", 200, 150)
            assert f"wheel {way}" in lines, lines
        cover, _ = opened("Happy cover", log, PLACE[0] + 50, PLACE[1] + 50, 200, 150)
        note, lines = do("click", 150, 120)
        assert "another window is there" in note and not lines, (note, lines)
        print("the mouse works")
    finally:
        pad.kill()
        if cover:
            cover.kill()


if __name__ == "__main__":
    window(*sys.argv[1:]) if len(sys.argv) > 1 else main()
