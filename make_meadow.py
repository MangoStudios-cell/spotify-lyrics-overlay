"""Generate assets/meadow.png: a soft procedural grass/meadow picture theme."""

from __future__ import annotations

import math
import random
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient

SIZE = 1200
OUT = Path(__file__).resolve().parent / "assets" / "meadow.png"


def build(seed: int = 7) -> QImage:
    rng = random.Random(seed)
    image = QImage(SIZE, SIZE, QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0))
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    # Deep meadow sky-to-grass backdrop.
    bg = QLinearGradient(0, 0, 0, SIZE)
    bg.setColorAt(0.0, QColor(12, 38, 22))
    bg.setColorAt(0.45, QColor(22, 66, 32))
    bg.setColorAt(1.0, QColor(8, 24, 14))
    p.fillRect(0, 0, SIZE, SIZE, bg)

    # Warm sun glow in the upper right.
    glow = QRadialGradient(QPointF(SIZE * 0.78, SIZE * 0.16), SIZE * 0.62)
    glow.setColorAt(0.0, QColor(255, 232, 150, 150))
    glow.setColorAt(0.35, QColor(255, 214, 110, 60))
    glow.setColorAt(1.0, QColor(255, 200, 90, 0))
    p.fillRect(0, 0, SIZE, SIZE, glow)

    # Soft bokeh circles.
    for _ in range(34):
        x = rng.uniform(0, SIZE)
        y = rng.uniform(0, SIZE * 0.75)
        r = rng.uniform(8, 40)
        a = rng.randint(12, 34)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(230, 255, 180, a))
        p.drawEllipse(QPointF(x, y), r, r)

    # Back-to-front grass layers.
    for layer, (base_y, count, hmin, hmax, width, color) in enumerate(
        (
            (SIZE * 0.52, 520, 40, 120, 2.0, (36, 96, 48, 170)),
            (SIZE * 0.64, 460, 60, 170, 2.8, (46, 122, 58, 210)),
            (SIZE * 0.78, 400, 80, 230, 3.6, (62, 150, 72, 240)),
            (SIZE * 0.92, 320, 90, 260, 4.6, (84, 178, 92, 255)),
        )
    ):
        for _ in range(count):
            x0 = rng.uniform(-20, SIZE + 20)
            y0 = base_y + rng.uniform(-18, 18)
            h = rng.uniform(hmin, hmax)
            lean = rng.uniform(-0.45, 0.45)
            path = QPainterPath()
            path.moveTo(x0, y0)
            path.quadTo(x0 + lean * h * 0.5, y0 - h * 0.55, x0 + lean * h, y0 - h)
            pen = QPen(QColor(*color), width * rng.uniform(0.75, 1.2))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPath(path)

    # Tiny wildflowers in the foreground.
    palette = [(255, 226, 140), (255, 190, 214), (240, 248, 255), (255, 168, 120)]
    for _ in range(70):
        x = rng.uniform(0, SIZE)
        y = rng.uniform(SIZE * 0.58, SIZE * 0.98)
        r = rng.uniform(2.2, 5.2)
        c = rng.choice(palette)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c[0], c[1], c[2], 235))
        for k in range(5):
            ang = k * (2 * math.pi / 5)
            p.drawEllipse(QPointF(x + math.cos(ang) * r * 1.2, y + math.sin(ang) * r * 1.2), r * 0.85, r * 0.85)
        p.setBrush(QColor(255, 214, 92, 255))
        p.drawEllipse(QPointF(x, y), r * 0.65, r * 0.65)

    # Subtle vignette so white lyrics stay readable.
    vignette = QRadialGradient(QPointF(SIZE / 2, SIZE / 2), SIZE * 0.78)
    vignette.setColorAt(0.55, QColor(0, 0, 0, 0))
    vignette.setColorAt(1.0, QColor(0, 0, 0, 130))
    p.fillRect(0, 0, SIZE, SIZE, vignette)

    p.end()
    return image


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    image = build()
    if not image.save(str(OUT), "PNG"):
        raise SystemExit(f"could not write {OUT}")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
