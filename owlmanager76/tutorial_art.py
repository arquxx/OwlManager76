"""Pictures of the tutorial: a bar with a TV set, and what our owl shows on that TV.

The bar is a nod to how the second season of the Fallout show opens. Everything here is drawn by us:
no footage, names or logos from the show or the games.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QCursor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QSizePolicy, QWidget

from .i18n import tr
from .qt_theme import DISPLAY_FAMILY, mono_font
from .scenery import INKS, View, paint_owl, paint_scene

# A broadcast looks the same in every theme, like the loading screen.
_INK = INKS["dark"]
_NAVY, _WALL, _GOLD, _CREAM, _RUST, _WOOD = "#0a2142", "#0f2d56", "#ebc04b", "#fff0b8", "#b4512c", "#6b3320"

# The same valley through both fields of view. The zoom follows from the angle: tan(100° / 2) / tan(70° / 2).
_AFTER_VIEW = View(focal=1.0, center=0.46, horizon=0.6)
_BEFORE_VIEW = View(focal=1.0 * math.tan(math.radians(50)) / math.tan(math.radians(35)), center=0.46, horizon=0.6)

# Four lines of the Featured preset. A test checks that the preset still has them.
FILE_LINES = (
    ("Display", "fDefaultWorldFOV", "100"),
    ("Display", "bVolumetricLightingEnable", "0"),
    ("Display", "iShadowMapResolution", "1024"),
    ("General", "uMainMenuDelayBeforeAllowSkip", "0"),
)


def _alpha(color: str, amount: float) -> QColor:
    c = QColor(color)
    c.setAlphaF(amount)
    return c


def _display_font(pixels: float, weight: QFont.Weight = QFont.Weight.ExtraBold) -> QFont:
    font = QFont(DISPLAY_FAMILY)
    font.setPixelSize(max(1, round(pixels)))
    font.setWeight(weight)
    return font


def paint_host(qp: QPainter, foot: QPointF, size: float, look: QPointF = QPointF(), lid: float = 0.0) -> None:
    """Our owl as a TV host: a rust suit, a bow tie and a thin moustache."""

    def at(a: float, b: float) -> QPointF:
        return QPointF(foot.x() + a * size, foot.y() - b * size)

    paint_owl(qp, foot, size, _NAVY, _INK["eye"], _NAVY, look, lid)
    suit = QPainterPath(at(-0.07, -0.16))
    suit.cubicTo(at(-0.36, 0.06), at(-0.35, 0.3), at(-0.285, 0.47))
    suit.quadTo(at(0, 0.36), at(0.285, 0.47))
    suit.cubicTo(at(0.35, 0.3), at(0.36, 0.06), at(0.07, -0.16))
    qp.fillPath(suit, QColor(_RUST))
    shirt = QPainterPath(at(-0.12, 0.425))
    shirt.quadTo(at(0, 0.4), at(0.12, 0.425))
    shirt.lineTo(at(0, 0.08))
    qp.fillPath(shirt, QColor(_CREAM))
    for side in (-1, 1):
        lapel = QPainterPath(at(side * 0.12, 0.43))
        for a, b in ((0.21, 0.35), (0.15, 0.31), (0.19, 0.27), (0, 0.08)):
            lapel.lineTo(at(side * a, b))
        qp.fillPath(lapel, QColor(_INK["bridge_dark"]))
        bow = QPainterPath(at(0, 0.405))
        bow.lineTo(at(side * 0.115, 0.455))
        bow.lineTo(at(side * 0.115, 0.345))
        qp.fillPath(bow, QColor(_GOLD))
        moustache = QPainterPath(at(side * 0.012, 0.5))
        moustache.quadTo(at(side * 0.07, 0.52), at(side * 0.13, 0.475))
        qp.strokePath(moustache, QPen(QColor(_GOLD), max(1.0, 0.022 * size), cap=Qt.PenCapStyle.RoundCap))


def _paint_studio(qp: QPainter, rect: QRectF, sun: QPointF) -> None:
    """The backdrop behind the host: rings of light."""
    qp.fillRect(rect, QColor(_INK["ridges"][2]))
    qp.setPen(Qt.PenStyle.NoPen)
    for r, color in ((1.05, _INK["ridges"][1]), (0.8, "#6f9fae"), (0.56, "#ecc873"), (0.36, _CREAM)):
        qp.setBrush(QColor(color))
        qp.drawEllipse(sun, r * rect.height(), r * rect.height())


def _paint_glass(qp: QPainter, rect: QRectF) -> None:
    """Scan lines and a highlight on a TV screen."""
    y = rect.top()
    while y < rect.bottom():
        qp.fillRect(QRectF(rect.left(), y, rect.width(), 1), _alpha(_NAVY, 0.13))
        y += 3
    shine = QPainterPath(rect.topLeft())
    shine.lineTo(QPointF(rect.left() + rect.width() * 0.3, rect.top()))
    shine.lineTo(QPointF(rect.left() + rect.width() * 0.1, rect.bottom()))
    shine.lineTo(rect.bottomLeft())
    qp.fillPath(shine, _alpha("#ffffff", 0.07))


def _paint_static(qp: QPainter, rect: QRectF, seed: int) -> None:
    rng = random.Random(seed)
    qp.fillRect(rect, QColor(_INK["gorge"]))
    y = rect.top()
    while y < rect.bottom():
        x = rect.left() - rng.random() * 30
        while x < rect.right():
            wide = 4 + rng.random() * 34
            qp.fillRect(QRectF(x, y, wide, 4), _alpha(_CREAM, rng.random() * 0.75))
            x += wide
        y += 4


def _paint_bottles(qp: QPainter, x: float, shelf: float, h: float, count: int, seed: int) -> None:
    rng = random.Random(seed)
    qp.setPen(Qt.PenStyle.NoPen)
    for i in range(count):
        tall = h * (0.13 + rng.random() * 0.07)
        wide = h * (0.042 + rng.random() * 0.018)
        color = (_INK["ridges"][1], _RUST, _INK["pine"], _GOLD, _INK["ridges"][0])[rng.randrange(5)]
        qp.setBrush(QColor(color))
        qp.drawRoundedRect(QRectF(x - wide / 2, shelf - tall * 0.66, wide, tall * 0.66), wide * 0.22, wide * 0.22)
        qp.drawRect(QRectF(x - wide * 0.17, shelf - tall, wide * 0.34, tall * 0.4))
        qp.setBrush(_alpha(_CREAM, 0.8))
        qp.drawRect(QRectF(x - wide / 2, shelf - tall * 0.42, wide, tall * 0.17))
        x += h * 0.088


def _paint_guest(qp: QPainter, x: float, h: float, scale: float) -> None:
    """A worker in a hard hat, seen from behind."""
    qp.setPen(Qt.PenStyle.NoPen)
    s = h * scale
    head = h - s * 0.6
    qp.setBrush(QColor(_NAVY))
    body = QPainterPath(QPointF(x - s * 0.46, h + 2))
    body.cubicTo(QPointF(x - s * 0.44, h - s * 0.36), QPointF(x - s * 0.2, h - s * 0.36), QPointF(x - s * 0.1, h - s * 0.42))
    body.lineTo(QPointF(x + s * 0.1, h - s * 0.42))
    body.cubicTo(QPointF(x + s * 0.2, h - s * 0.36), QPointF(x + s * 0.44, h - s * 0.36), QPointF(x + s * 0.46, h + 2))
    qp.fillPath(body, QColor(_NAVY))
    qp.drawEllipse(QPointF(x, head), s * 0.145, s * 0.19)
    hat = QPainterPath(QPointF(x - s * 0.2, head - s * 0.04))
    hat.cubicTo(QPointF(x - s * 0.19, head - s * 0.32), QPointF(x + s * 0.19, head - s * 0.32), QPointF(x + s * 0.2, head - s * 0.04))
    qp.fillPath(hat, QColor("#a87a2a"))
    qp.setBrush(QColor("#a87a2a"))
    qp.drawRoundedRect(QRectF(x - s * 0.235, head - s * 0.07, s * 0.47, s * 0.055), s * 0.03, s * 0.03)
    qp.setBrush(QColor("#d6a044"))
    qp.drawRoundedRect(QRectF(x - s * 0.03, head - s * 0.27, s * 0.06, s * 0.2), s * 0.03, s * 0.03)


def _paint_chip(qp: QPainter, c: QPointF, s: float) -> None:
    """The gadget nobody has to wear, crossed out."""
    qp.setPen(QPen(QColor(_GOLD), max(1.0, s * 0.07)))
    for i in (-1, 0, 1):
        qp.drawLine(c + QPointF(i * s * 0.24, -s * 0.55), c + QPointF(i * s * 0.24, s * 0.55))
        qp.drawLine(c + QPointF(-s * 0.55, i * s * 0.24), c + QPointF(s * 0.55, i * s * 0.24))
    qp.setPen(Qt.PenStyle.NoPen)
    qp.setBrush(QColor(_NAVY))
    qp.drawRoundedRect(QRectF(c.x() - s * 0.4, c.y() - s * 0.4, s * 0.8, s * 0.8), s * 0.1, s * 0.1)
    qp.setBrush(QColor(_INK["ridges"][0]))
    qp.drawEllipse(c, s * 0.13, s * 0.13)
    qp.setBrush(Qt.BrushStyle.NoBrush)
    qp.setPen(QPen(QColor("#e2553a"), max(2.0, s * 0.13)))
    qp.drawEllipse(c, s * 0.86, s * 0.86)
    d = s * 0.86 * math.sqrt(0.5)
    qp.drawLine(c + QPointF(-d, -d), c + QPointF(d, d))


def _paint_sheet(qp: QPainter, rect: QRectF, angle: float, title: str) -> None:
    """A sheet of paper. The caller draws on it in the same coordinates, so it leaves the painter turned."""
    c = rect.center()
    qp.translate(c)
    qp.rotate(angle)
    qp.translate(-c)
    qp.setPen(Qt.PenStyle.NoPen)
    qp.setBrush(_alpha(_NAVY, 0.35))
    qp.drawRect(rect.translated(rect.height() * 0.03, rect.height() * 0.04))
    qp.setBrush(QColor("#fffbe6"))
    qp.drawRect(rect)
    qp.setBrush(QColor(_GOLD))
    tab = QRectF(rect.left(), rect.top(), rect.width(), rect.height() * 0.17)
    qp.drawRect(tab)
    qp.setPen(QColor(_NAVY))
    qp.setFont(_display_font(tab.height() * 0.66))
    qp.drawText(tab.adjusted(tab.height() * 0.4, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, title)


Host = tuple[QPointF, float]


def paint_bar(qp: QPainter, w: float, h: float) -> tuple[QRectF, Host]:
    """Returns the TV's screen, and where the host stands on it."""
    qp.fillRect(QRectF(0, 0, w, h), QColor(_WALL))
    qp.setPen(QPen(_alpha(_NAVY, 0.55), 2))
    x = 0.0
    while x < w:  # wall panels
        qp.drawLine(QPointF(x, 0), QPointF(x, h * 0.74))
        x += h * 0.21
    screen = QRectF(w * 0.5 - h * 0.1, h * 0.17, h * 0.62, h * 0.4)
    box = screen.adjusted(-h * 0.035, -h * 0.035, h * 0.165, h * 0.035)

    glow = QPainterPath()  # light from the TV on the room
    glow.addEllipse(screen.center(), h * 0.98, h * 0.72)
    qp.fillPath(glow, _alpha("#6f9fae", 0.13))
    glow = QPainterPath()
    glow.addEllipse(screen.center(), h * 0.72, h * 0.52)
    qp.fillPath(glow, _alpha("#ecc873", 0.13))

    # Shelves
    for shelf, spans in ((h * 0.3, ((0.035, 0.31), (0.8, 0.97))), (h * 0.55, ((0.035, 0.31), (0.8, 0.97)))):
        for n, (left, right) in enumerate(spans):
            count = int((right - left) * w / (h * 0.088)) - 1
            _paint_bottles(qp, left * w + h * 0.08, shelf, h, count, int(shelf) + n)
            qp.fillRect(QRectF(left * w, shelf, (right - left) * w, h * 0.022), QColor(_WOOD))

    # Lamps
    for lx in (0.17, 0.885):
        cone = QPainterPath(QPointF(lx * w - h * 0.05, h * 0.1))
        for px, py in ((lx * w + h * 0.05, h * 0.1), (lx * w + h * 0.36, h * 0.76), (lx * w - h * 0.36, h * 0.76)):
            cone.lineTo(px, py)
        beam = QLinearGradient(0, h * 0.1, 0, h * 0.76)
        beam.setColorAt(0, _alpha(_CREAM, 0.34))
        beam.setColorAt(1, _alpha(_CREAM, 0.02))
        qp.fillPath(cone, beam)
        shade = QPainterPath(QPointF(lx * w - h * 0.022, h * 0.03))
        for px, py in ((lx * w + h * 0.022, h * 0.03), (lx * w + h * 0.085, h * 0.1), (lx * w - h * 0.085, h * 0.1)):
            shade.lineTo(px, py)
        qp.fillRect(QRectF(lx * w - 1, 0, 2, h * 0.04), QColor(_NAVY))
        qp.fillPath(shade, QColor(_RUST))

    # The TV, on its own shelf
    qp.setPen(QPen(QColor(_INK["ridges"][0]), max(1.5, h * 0.009)))
    top = QPointF(screen.center().x(), box.top())
    qp.drawLine(top, top + QPointF(-h * 0.13, -h * 0.11))
    qp.drawLine(top, top + QPointF(h * 0.13, -h * 0.11))
    qp.setPen(Qt.PenStyle.NoPen)
    qp.setBrush(QColor(_INK["ridges"][0]))
    for dx in (-0.13, 0.13):
        qp.drawEllipse(top + QPointF(dx * h, -h * 0.11), h * 0.012, h * 0.012)
    qp.setBrush(QColor(_WOOD))
    qp.drawRoundedRect(box, h * 0.035, h * 0.035)
    qp.setBrush(QColor(_RUST))
    qp.drawRoundedRect(box.adjusted(h * 0.012, h * 0.012, -h * 0.012, -h * 0.012), h * 0.026, h * 0.026)
    qp.setBrush(QColor(_NAVY))
    qp.drawRoundedRect(screen.adjusted(-h * 0.012, -h * 0.012, h * 0.012, h * 0.012), h * 0.05, h * 0.05)
    knob_x = (screen.right() + box.right()) / 2 + h * 0.004
    for ky, r in ((0.075, 0.036), (0.175, 0.027)):
        c = QPointF(knob_x, screen.top() + ky * h)
        qp.setBrush(QColor(_GOLD))
        qp.drawEllipse(c, r * h, r * h)
        qp.setPen(QPen(QColor(_WOOD), max(1.5, h * 0.01)))
        qp.drawLine(c, c + QPointF(r * h * 0.6, -r * h * 0.6))
        qp.setPen(Qt.PenStyle.NoPen)
    for i in range(5):
        qp.fillRect(QRectF(knob_x - h * 0.035, screen.top() + h * (0.245 + i * 0.027), h * 0.07, h * 0.01), QColor(_WOOD))
    qp.fillRect(QRectF(box.left() - h * 0.06, box.bottom(), box.width() + h * 0.12, h * 0.024), QColor(_WOOD))

    # The counter
    counter = h * 0.76
    qp.fillRect(QRectF(0, counter, w, h - counter), QColor(_WOOD))
    qp.fillRect(QRectF(0, counter, w, h * 0.075), QColor(_INK["field"]))
    qp.fillRect(QRectF(0, counter + h * 0.075, w, h * 0.018), QColor(_INK["grass"][2]))
    _paint_chip(qp, QPointF(w * 0.455, counter - h * 0.035), h * 0.085)
    qp.save()
    sheet = QRectF(w * 0.62, counter - h * 0.125, h * 0.17, h * 0.17)
    _paint_sheet(qp, sheet, -7, "INI")
    for i in range(4):
        qp.fillRect(QRectF(sheet.left() + h * 0.018, sheet.top() + h * (0.05 + i * 0.027), h * (0.1 if i % 2 else 0.13), h * 0.01), QColor(_INK["ridges"][2]))
    qp.restore()

    for x, scale in ((0.105, 0.72), (0.285, 0.64), (0.845, 0.68)):
        _paint_guest(qp, x * w, h, scale)
    return screen, (QPointF(screen.center().x(), screen.bottom() - screen.height() * 0.04), screen.height() * 0.9)


def paint_file(qp: QPainter, screen: QRectF) -> Host:
    """The host next to the settings file."""
    h = screen.height()
    host = QPointF(screen.right() - h * 0.52, screen.bottom() - h * 0.02)
    _paint_studio(qp, screen, host - QPointF(0, h * 0.5))
    sheet = QRectF(screen.left() + h * 0.17, screen.top() + h * 0.12, min(h * 1.62, screen.width() - h * 1.15), h * 0.76)
    qp.save()
    _paint_sheet(qp, sheet, -1.6, "Fallout 76 · INI")
    font = mono_font(9)
    longest = max(len(f"{key}={value}") for _section, key, value in FILE_LINES)
    font.setPixelSize(max(9, min(round(h * 0.066), int((sheet.width() - h * 0.16) / longest / 0.605))))
    y = sheet.top() + h * 0.175
    section_now = ""
    for section, key, value in FILE_LINES:
        qp.setFont(font)
        if section != section_now:
            qp.setPen(QColor(_INK["ridges"][2]))
            qp.drawText(QRectF(sheet.left() + h * 0.07, y, sheet.width(), h * 0.08), Qt.AlignmentFlag.AlignVCenter, f"[{section}]")
            y += h * 0.09
            section_now = section
        qp.setPen(QColor(_NAVY))
        line = QRectF(sheet.left() + h * 0.07, y, sheet.width(), h * 0.08)
        qp.drawText(line, Qt.AlignmentFlag.AlignVCenter, f"{key}=")
        qp.setPen(QColor(_RUST))
        bold = QFont(font)
        bold.setBold(True)
        qp.setFont(bold)
        qp.drawText(line.adjusted(qp.fontMetrics().horizontalAdvance(f"{key}="), 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, value)
        y += h * 0.09
    qp.restore()
    # The pointer in the host's wing
    tip = QPointF(sheet.right() - h * 0.1, sheet.top() + h * 0.42)
    qp.setPen(QPen(QColor(_WOOD), max(2.0, h * 0.018), cap=Qt.PenCapStyle.RoundCap))
    qp.drawLine(host + QPointF(-h * 0.24, -h * 0.27), tip)
    return host, h * 0.86


def _paint_glare(qp: QPainter, screen: QRectF, view: View) -> None:
    """Light shafts and fog, as the site's preview draws them."""
    f = screen.height() * view.focal
    horizon = screen.top() + screen.height() * view.horizon
    sun = QPointF(screen.left() + screen.width() * view.center + f * 0.34, horizon - f * 0.1)
    qp.save()
    qp.setClipRect(QRectF(screen.left(), sun.y(), screen.width(), screen.height()), Qt.ClipOperation.IntersectClip)
    for i, a in enumerate((0.35, 0.72, 1.12, 1.55, 2.0, 2.42, 2.78)):
        half, r = (0.075 if i % 2 else 0.12), f * 1.9
        ray = QPainterPath(sun)
        ray.lineTo(sun + QPointF(math.cos(a - half), math.sin(a - half)) * r)
        ray.lineTo(sun + QPointF(math.cos(a + half), math.sin(a + half)) * r)
        qp.fillPath(ray, _alpha(_CREAM, 0.22))
    qp.restore()
    fog = QLinearGradient(0, horizon - f * 0.13, 0, horizon + f * 0.2)
    for stop, amount in ((0, 0.0), (0.6, 0.66), (1, 0.0)):
        fog.setColorAt(stop, _alpha("#d9dcc4", amount))
    qp.fillRect(QRectF(screen.left(), horizon - f * 0.13, screen.width(), f * 0.33), fog)


def paint_valley(qp: QPainter, screen: QRectF, after: bool) -> Host:
    """The same valley with the game's defaults, or with the preset."""
    view = _AFTER_VIEW if after else _BEFORE_VIEW
    qp.save()
    qp.translate(screen.topLeft())
    foot, size = paint_scene(qp, screen.width(), screen.height(), _INK, view).owl_spot()
    qp.restore()
    foot += screen.topLeft()
    if not after:
        _paint_glare(qp, screen, view)
    return foot, size


def paint_way_out(qp: QPainter, screen: QRectF) -> Host:
    """The valley through a round vault doorway."""
    w, h = screen.width(), screen.height()
    qp.save()
    qp.translate(screen.topLeft())
    foot, size = paint_scene(qp, w, h, _INK, View(focal=0.92, center=0.47, horizon=0.6)).owl_spot()
    c, r = QPointF(w * 0.5, h * 0.52), h * 0.62
    wall = QPainterPath()
    wall.addRect(QRectF(0, 0, w, h))
    hole = QPainterPath()
    hole.addEllipse(c, r, r)
    qp.fillPath(wall.subtracted(hole), QColor(_INK["ridges"][3]))
    qp.setBrush(Qt.BrushStyle.NoBrush)
    qp.setPen(QPen(QColor(_NAVY), h * 0.09))
    qp.drawEllipse(c, r + h * 0.03, r + h * 0.03)
    qp.setPen(QPen(QColor(_GOLD), h * 0.022))
    qp.drawEllipse(c, r + h * 0.085, r + h * 0.085)
    qp.setPen(Qt.PenStyle.NoPen)
    for i in range(16):  # notches the door's teeth lock into
        qp.save()
        qp.translate(c)
        qp.rotate(i * 22.5 + 11.25)
        qp.setBrush(QColor(_NAVY))
        qp.drawRect(QRectF(-h * 0.05, -r - h * 0.2, h * 0.1, h * 0.13))
        qp.restore()
    for side in (-1, 1):  # wall lamps
        spot = QPointF(w * 0.5 + side * h * 1.12, h * 0.3)
        for grow, amount in ((0.3, 0.1), (0.19, 0.16), (0.1, 0.28)):
            qp.setBrush(_alpha(_CREAM, amount))
            qp.drawEllipse(spot, grow * h, grow * h)
        qp.setBrush(QColor(_GOLD))
        qp.drawRoundedRect(QRectF(spot.x() - h * 0.055, spot.y() - h * 0.03, h * 0.11, h * 0.06), h * 0.02, h * 0.02)
    qp.restore()
    return foot + screen.topLeft(), size


def door_pixmap(kind: str, size: int, ratio: float) -> QPixmap:
    """A round portrait for one of the two doors: a rookie in a blue suit, or an old hand in a hat."""
    pix = QPixmap(round(size * ratio), round(size * ratio))
    pix.setDevicePixelRatio(ratio)
    pix.fill(Qt.GlobalColor.transparent)
    qp = QPainter(pix)
    qp.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addEllipse(QRectF(1, 1, size - 2, size - 2))
    qp.setClipPath(clip)
    rookie = kind == "rookie"
    qp.fillRect(QRectF(0, 0, size, size), QColor("#6f9fae" if rookie else _INK["field"]))
    foot, s = QPointF(size / 2, size * 1.0), size * 0.92
    paint_owl(qp, foot, s, _NAVY, _INK["eye"], _INK["shade"], QPointF(0, -0.4) if rookie else QPointF(0.5, 0), 0 if rookie else 0.9)
    qp.setPen(Qt.PenStyle.NoPen)
    top = foot.y() - s * 0.86
    if rookie:  # blue suit with a gold stripe
        suit = QPainterPath(QPointF(foot.x() - s * 0.3, foot.y() - s * 0.4))
        suit.quadTo(QPointF(foot.x(), foot.y() - s * 0.3), QPointF(foot.x() + s * 0.3, foot.y() - s * 0.4))
        suit.lineTo(QPointF(foot.x() + s * 0.3, foot.y()))
        suit.lineTo(QPointF(foot.x() - s * 0.3, foot.y()))
        qp.fillPath(suit, QColor("#2f62a3"))
        qp.fillRect(QRectF(foot.x() - s * 0.035, foot.y() - s * 0.35, s * 0.07, s * 0.36), QColor(_GOLD))
    else:  # wide-brimmed hat
        qp.setBrush(QColor(_WOOD))
        qp.drawEllipse(QPointF(foot.x(), top + s * 0.075), s * 0.45, s * 0.065)
        crown = QPainterPath(QPointF(foot.x() - s * 0.24, top + s * 0.07))
        crown.cubicTo(QPointF(foot.x() - s * 0.22, top - s * 0.2), QPointF(foot.x() + s * 0.22, top - s * 0.2), QPointF(foot.x() + s * 0.24, top + s * 0.07))
        qp.fillPath(crown, QColor(_WOOD))
        qp.fillRect(QRectF(foot.x() - s * 0.24, top, s * 0.48, s * 0.05), QColor(_RUST))
    qp.setClipping(False)
    qp.setBrush(Qt.BrushStyle.NoBrush)
    qp.setPen(QPen(QColor(_GOLD), 2))
    qp.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    qp.end()
    return pix


class Broadcast(QWidget):
    """The picture at the top of the tutorial. Its owl follows the pointer and blinks."""

    STATIC_TICKS = 4  # how long the noise lasts when the channel changes

    def __init__(self, height: int) -> None:
        super().__init__()
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._part = 0
        self._after = False
        self._static = 0
        self._tick = 0
        self._look, self._lid = QPointF(), 0.0
        self._pictures: dict[tuple[int, bool], tuple[QPixmap, QRectF, Host]] = {}
        self._timer = QTimer(self, interval=70, timeout=self._step)

    def show_part(self, part: int, after: bool = False) -> None:
        """Part 0 is the bar, 1 the file, 2 the valley before or after, 3 the way out."""
        if (part, after) == (self._part, self._after):
            return
        self._part, self._after = part, after
        self._static = self.STATIC_TICKS
        self.setAccessibleName(self._description())
        self.update()

    def _description(self) -> str:
        if self._part == 2:
            return tr("The valley with the preset: wide and clear") if self._after else tr("The valley with the game's defaults: narrow and hazy")
        return tr("Drawing: our owl hosts the tutorial on an old TV")

    def _screen(self) -> QRectF:
        return QRectF(self.rect()).adjusted(16, 14, -16, -14)

    def _picture(self) -> tuple[QPixmap, QRectF, Host]:
        key = (self._part, self._after)
        if key not in self._pictures:
            ratio = self.devicePixelRatioF()
            pix = QPixmap(QSize(round(self.width() * ratio), round(self.height() * ratio)))
            pix.setDevicePixelRatio(ratio)
            pix.fill(QColor(_WOOD))
            qp = QPainter(pix)
            qp.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self._part == 0:
                screen, host = paint_bar(qp, self.width(), self.height())
                shape = QPainterPath()
                shape.addRoundedRect(screen, self.height() * 0.04, self.height() * 0.04)
                qp.setClipPath(shape)
                _paint_studio(qp, screen, screen.center() + QPointF(0, screen.height() * 0.1))
            else:
                screen = self._screen()
                frame = QRectF(self.rect())
                qp.fillRect(frame.adjusted(4, 4, -4, -4), QColor(_RUST))
                qp.setPen(Qt.PenStyle.NoPen)
                qp.setBrush(QColor(_NAVY))
                qp.drawRoundedRect(screen.adjusted(-4, -4, 4, 4), 20, 20)
                shape = QPainterPath()
                shape.addRoundedRect(screen, 16, 16)
                qp.setClipPath(shape)
                painters: dict[int, Callable[[], Host]] = {
                    1: lambda: paint_file(qp, screen),
                    2: lambda: paint_valley(qp, screen, self._after),
                    3: lambda: paint_way_out(qp, screen),
                }
                host = painters[self._part]()
            qp.end()
            self._pictures[key] = (pix, screen, host)
        return self._pictures[key]

    def resizeEvent(self, event) -> None:
        self._pictures.clear()
        super().resizeEvent(event)

    def showEvent(self, event) -> None:
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _step(self) -> None:
        self._tick += 1
        screen, (foot, size) = self._picture()[1:]
        if self._static:
            self._static -= 1
            self.update(screen.toAlignedRect())
            return
        d = QPointF(self.mapFromGlobal(QCursor.pos())) - (foot - QPointF(0, size * 0.66))
        dist = math.hypot(d.x(), d.y())
        look = d * (min(1.0, dist / 160) / dist) if dist else QPointF()
        lid = 1.0 if self._tick % 62 < 2 else 0.0
        if lid != self._lid or (look - self._look).manhattanLength() > 0.05:
            self._look, self._lid = look, lid
            self.update(QRectF(foot.x() - size * 0.5, foot.y() - size * 1.1, size, size * 1.4).toAlignedRect())

    def paintEvent(self, _event) -> None:
        pix, screen, (foot, size) = self._picture()
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        qp.drawPixmap(0, 0, pix)
        shape = QPainterPath()
        radius = self.height() * 0.04 if self._part == 0 else 16
        shape.addRoundedRect(screen, radius, radius)
        qp.setClipPath(shape, Qt.ClipOperation.IntersectClip)
        if self._static:
            _paint_static(qp, screen, self._tick)
            return
        if self._part in (0, 1):
            paint_host(qp, foot, size, self._look, self._lid)
        else:
            paint_owl(qp, foot, size, _INK["near"], _INK["eye"], _INK["shade"], self._look, self._lid)
        _paint_glass(qp, screen)
        if self._part == 2:
            qp.setFont(_display_font(26))
            label = (tr("After") if self._after else tr("Before")).upper()
            box = QRectF(screen.left() + 22, screen.top() + 14, screen.width() - 44, 34)
            qp.setPen(_alpha(_NAVY, 0.8))
            qp.drawText(box.translated(2, 2), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
            qp.setPen(QColor(_GOLD))
            qp.drawText(box, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
