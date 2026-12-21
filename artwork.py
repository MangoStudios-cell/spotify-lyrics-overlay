"""Album-art helpers: dominant accent colour extraction.

Kept Qt-only and side-effect free so it is easy to test and reuse for both
SMTC thumbnails and covers downloaded by the built-in music search.
"""

from __future__ import annotations

import colorsys

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage


def _clamp_byte(value: float) -> int:
    return max(0, min(255, int(round(value))))


def dominant_color(image: QImage | None, fallback: tuple[int, int, int] = (80, 180, 255)) -> tuple[int, int, int]:
    """Pick a vivid, readable accent colour from an image.

    Pixels are bucketed by hue; each bucket is scored by saturation and how
    far its brightness sits from pure black/white (so greys, white margins
    and black letterboxing lose). The winning bucket's weighted average is
    then lifted into a range that reads well as a UI accent on dark cards.
    """
    if image is None or image.isNull():
        return fallback
    sample = image.convertToFormat(QImage.Format.Format_ARGB32)
    sample = sample.scaled(48, 48, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    buckets: list[list[float]] = [[0.0, 0.0, 0.0, 0.0] for _ in range(24)]
    total_weight = 0.0
    for y in range(sample.height()):
        for x in range(sample.width()):
            pixel = sample.pixel(x, y)
            alpha = (pixel >> 24) & 0xFF
            if alpha < 128:
                continue
            r = (pixel >> 16) & 0xFF
            g = (pixel >> 8) & 0xFF
            b = pixel & 0xFF
            hue, light, sat = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
            if sat < 0.12 or light < 0.08 or light > 0.94:
                continue
            # Mid-bright, saturated pixels are the most "brand-like".
            mid = 1.0 - abs(light - 0.52) * 1.6
            weight = (sat ** 1.35) * max(0.08, mid)
            index = int(hue * 24.0) % 24
            bucket = buckets[index]
            bucket[0] += weight
            bucket[1] += r * weight
            bucket[2] += g * weight
            bucket[3] += b * weight
            total_weight += weight
    if total_weight <= 0.0:
        return fallback
    # Merge each hue bucket with its neighbours so a hue sitting on a bucket
    # boundary does not lose to a smaller, tighter cluster.
    best_index = 0
    best_score = -1.0
    for index in range(24):
        score = 0.0
        for offset, factor in ((-1, 0.35), (0, 1.0), (1, 0.35)):
            score += buckets[(index + offset) % 24][0] * factor
        if score > best_score:
            best_score = score
            best_index = index
    wr = wg = wb = weight_sum = 0.0
    for offset, factor in ((-1, 0.35), (0, 1.0), (1, 0.35)):
        bucket = buckets[(best_index + offset) % 24]
        wr += bucket[1] * factor
        wg += bucket[2] * factor
        wb += bucket[3] * factor
        weight_sum += bucket[0] * factor
    if weight_sum <= 0.0:
        return fallback
    r, g, b = wr / weight_sum / 255.0, wg / weight_sum / 255.0, wb / weight_sum / 255.0
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    # Keep the accent colourful and readable on the dark card backgrounds.
    light = max(0.52, min(0.72, light + 0.08 if light < 0.55 else light))
    sat = max(0.58, min(0.95, sat))
    nr, ng, nb = colorsys.hls_to_rgb(hue, light, sat)
    return (_clamp_byte(nr * 255), _clamp_byte(ng * 255), _clamp_byte(nb * 255))


def rgb_hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)
