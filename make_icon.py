"""Generates app.ico (shortcut / exe icon). Run: python make_icon.py"""

from __future__ import annotations

import os
import struct
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication

SIZES = (16, 24, 32, 48, 64, 128, 256)
OUT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.ico")


def render(size: int) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.scale(size / 64.0, size / 64.0)
    painter.setPen(QPen(QColor(255, 255, 255, 80), 2))
    painter.setBrush(QColor(16, 16, 19, 240))
    painter.drawRoundedRect(QRectF(3, 3, 58, 58), 16, 16)
    pen = QPen(QColor(255, 255, 255, 240), 4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    for index, width in enumerate((28, 34, 20)):
        y = 23 + index * 9
        painter.drawLine(QPointF(18, y), QPointF(18 + width, y))
    painter.end()
    return image


def png_bytes(image: QImage) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def main() -> int:
    app = QApplication(sys.argv)  # noqa: F841 - QPainter needs an application
    images = [(size, png_bytes(render(size))) for size in SIZES]
    offset = 6 + 16 * len(images)
    directory = b""
    for size, data in images:
        dimension = size if size < 256 else 0
        directory += struct.pack("<BBBBHHII", dimension, dimension, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    with open(OUT_PATH, "wb") as handle:
        handle.write(struct.pack("<HHH", 0, 1, len(images)))
        handle.write(directory)
        for _, data in images:
            handle.write(data)
    print(f"wrote {OUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
