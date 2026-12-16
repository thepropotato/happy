"""Draws website/favicon.svg's mouth into website/app/launch, the pictures an iPhone shows while Happy's app starts, and
writes the links to them into the app's first page; run it after changing the mouth, or adding a screen."""

import re
import sys
from pathlib import Path

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

SITE = Path(__file__).resolve().parent.parent / "website"
GROUND = "#131413"  # THE APP'S OWN, SO ITS FIRST SCREEN TAKES OVER WITHOUT A FLASH.
MOUTH = 0.42  # OF THE SCREEN'S WIDTH.

# AN iPHONE TAKES ONLY A PICTURE OF EXACTLY ITS OWN SIZE: WIDTH, HEIGHT AND PIXELS TO A POINT.
SCREENS = [(375, 667, 2), (414, 736, 3), (375, 812, 3), (414, 896, 2), (414, 896, 3), (390, 844, 3), (428, 926, 3),
           (393, 852, 3), (430, 932, 3), (402, 874, 3), (420, 912, 3), (440, 956, 3)]


def main():
    QGuiApplication(sys.argv)
    drawing = re.sub(r"\s*<rect [^>]*/>", "", (SITE / "favicon.svg").read_text())
    mouth = QSvgRenderer(drawing.encode())
    folder = SITE / "app" / "launch"
    folder.mkdir(exist_ok=True)

    links = []
    for width, height, scale in SCREENS:
        image = QImage(width * scale, height * scale, QImage.Format_RGB32)
        image.fill(QColor(GROUND))
        side = image.width() * MOUTH
        paint = QPainter(image)
        paint.setRenderHint(QPainter.Antialiasing)
        mouth.render(paint, QRectF((image.width() - side) / 2, (image.height() - side) / 2, side, side))
        paint.end()
        name = f"{image.width()}x{image.height()}.png"
        image.save(str(folder / name))
        links.append(f'    <link rel="apple-touch-startup-image" href="launch/{name}" media="(device-width: {width}px) and '
                     f'(device-height: {height}px) and (-webkit-device-pixel-ratio: {scale}) and (orientation: portrait)" />\n')

    page = SITE / "app" / "index.html"
    words = re.sub(r' *<link rel="apple-touch-startup-image".*\n', "", page.read_text())
    icon = re.search(r' *<link rel="apple-touch-icon".*\n', words)
    page.write_text(words[:icon.end()] + "".join(links) + words[icon.end():])


if __name__ == "__main__":
    main()
