"""Illustrated Appalachian valley for the desktop app, drawn with QPainter.

A port of the landing page's scene (site/assets/scene.js), so the app and f76.online
share one look. Everything is vector drawing: there are no image files to ship.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QCursor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from .theme import ThemePalette

_DAY = {
    "sky": "#0f2d56",
    "rings": ("#17406f", "#2b6190", "#6f9fae", "#ecc873"),
    "sun": "#fff0b8",
    "ridges": ("#86a9b8", "#5585a3", "#336690", "#1f4c79"),
    "gorge": "#173f69",
    "bridge": "#b4512c",
    "bridge_dark": "#8c3b20",
    "field": "#d6a044",
    "field_far": "#e3b75c",
    "shade": "#2a4666",
    "grass": ("#c08a34", "#a9742b", "#87602e"),
    "pine": "#1a4a5c",
    "pine_near": "#123a50",
    "leaf": ("#c4582d", "#d9792f", "#a8432a"),
    "trunk": "#33344a",
    "near": "#0a2142",
    "eye": "#ffd45e",
}

INKS: dict[str, dict] = {
    "dark": _DAY,
    "light": _DAY
    | {
        "sky": "#cfe1f0",
        "rings": ("#dbe8ef", "#eaeed9", "#f5e3a8", "#f3cd68"),
        "sun": "#fffbe6",
        "ridges": ("#a9c5d6", "#83aac4", "#5c8cb0", "#3f7199"),
        "gorge": "#34638b",
    },
    "mojave": _DAY
    | {
        "sky": "#1f1409",
        "rings": ("#382110", "#5b3415", "#97591d", "#f0a83c"),
        "sun": "#fff0b8",
        "ridges": ("#9a6a35", "#77502a", "#583a20", "#402a18"),
        "gorge": "#362313",
        "field": "#c98a35",
        "field_far": "#dfa448",
        "shade": "#5b3c1c",
        "grass": ("#a96f29", "#8c5a22", "#6f471d"),
        "pine": "#3c3a1f",
        "pine_near": "#2c2b17",
        "leaf": ("#b9481f", "#d86f25", "#8f3a1c"),
        "trunk": "#2a1a0d",
        "near": "#0d0804",
    },
    "amoled": _DAY
    | {
        "sky": "#000000",
        "rings": ("#04121f", "#08233a", "#0f3d5f", "#2380b0"),
        "sun": "#e6f7ff",
        "ridges": ("#17405c", "#103148", "#0b2538", "#081b2a"),
        "gorge": "#06151f",
        "bridge": "#38bdf8",
        "bridge_dark": "#17628a",
        "field": "#0f2e42",
        "field_far": "#173d56",
        "shade": "#051018",
        "grass": ("#164059", "#1d4f6c", "#0b2434"),
        "pine": "#0a2230",
        "pine_near": "#071822",
        "leaf": ("#2a4a63", "#345b78", "#1e394f"),
        "trunk": "#040c12",
        "near": "#000000",
        "eye": "#7dd9ff",
        "gear": "#2380b0",
    },
}


def scene_inks(pal: ThemePalette) -> dict:
    return INKS.get(pal.name, INKS["dark"] if pal.is_dark else INKS["light"])


@dataclass(frozen=True)
class View:
    """Camera framing. `focal` and `horizon` are fractions of the height, `center` of the width."""

    focal: float = 1.0
    center: float = 0.5
    horizon: float = 0.66
    bridge: bool = True


# World space: metres, camera at the origin looking down +z.
_EYE = 2.3
_SLOPE = 0.085
_FIELD_END = 66
_SUN = 0.34

_TREES = sorted(
    (
        (-31, 62, "leaf", 9, 0), (-24, 60, "pine", 13, 0), (-37, 57, "pine", 14, 0), (-43, 60, "leaf", 10, 1),
        (-27, 46, "leaf", 8, 2), (-33, 42, "pine", 12, 0), (-19, 64, "leaf", 7, 1), (-49, 55, "pine", 15, 0),
        (34, 63, "pine", 14, 0), (41, 60, "leaf", 10, 0), (47, 58, "pine", 15, 0), (30, 50, "leaf", 8, 1),
        (37, 45, "pine", 13, 0), (44, 48, "leaf", 10, 2), (27, 64, "leaf", 7, 2), (53, 56, "pine", 14, 0),
        (-60, 62, "pine", 15, 0), (-55, 50, "leaf", 10, 0), (61, 62, "leaf", 11, 1), (58, 47, "pine", 14, 0),
        (72, 60, "pine", 15, 0), (80, 58, "leaf", 10, 2), (-74, 60, "leaf", 10, 1), (-84, 58, "pine", 14, 0),
    ),
    key=lambda t: -t[1],
)
_POSTS = ((3.4, 6.4), (1.1, 8.8), (-1.8, 12), (-5.4, 16), (-9.8, 21.5), (-15.2, 28), (-22, 36))


def _seeded(seed: int):
    while True:
        seed = seed * 16807 % 2147483647
        yield (seed - 1) / 2147483646


@lru_cache(maxsize=1)
def _tufts() -> list[tuple[float, float, float, float, int]]:
    r = _seeded(7676)
    out = []
    for i in range(1500):
        z = 2.4 + next(r) ** 1.6 * 48
        out.append(((next(r) - 0.5) * z * 4.6, z, 0.3 + next(r) * 0.4, next(r) - 0.5, i % 3))
    return out


@lru_cache(maxsize=1)
def _blades() -> list[tuple[float, float, float]]:
    r = _seeded(4183)
    return [(next(r), 0.35 + next(r) * 0.65, next(r) - 0.5) for _ in range(420)]


def _ground(z: float) -> float:
    return -_EYE - _SLOPE * z


def _ridge(layer: int, x: float) -> float:
    p = layer * 2.3 + 0.7
    return math.sin(x * 2.1 + p) * 0.5 + math.sin(x * 4.7 + p * 2.1) * 0.24 + math.sin(x * 11 + p * 3.7) * 0.07


class _Scene:
    def __init__(self, qp: QPainter, w: float, h: float, ink: dict, view: View) -> None:
        self.qp, self.w, self.h, self.ink = qp, w, h, ink
        self.f = h * view.focal
        self.cx = w * view.center
        self.hy = h * view.horizon
        self.view = view

    def px(self, x: float, z: float) -> float:
        return self.cx + self.f * x / z

    def py(self, y: float, z: float) -> float:
        return self.hy - self.f * y / z

    def poly(self, points, fill: str) -> None:
        path = QPainterPath(QPointF(*points[0]))
        for p in points[1:]:
            path.lineTo(*p)
        self.qp.fillPath(path, QColor(fill))

    def draw(self) -> None:
        self._sky()
        self._ridges()
        if self.view.bridge:
            self._bridge()
        self._field()
        for x, z, _k, h, _i in _TREES:
            self._shadow(x, z, h, h * 0.34)
        for tree in _TREES:
            self._tree(*tree)
        self._grass()
        self._fence()
        self._bank()

    def _sky(self) -> None:
        qp, ink, f = self.qp, self.ink, self.f
        qp.fillRect(QRectF(0, 0, self.w, self.h), QColor(ink["sky"]))
        c = QPointF(self.cx + f * _SUN, self.hy - f * 0.1)
        qp.setPen(Qt.PenStyle.NoPen)
        for r, color in zip((0.43, 0.315, 0.21, 0.125, 0.062), (*ink["rings"], ink["sun"])):
            qp.setBrush(QColor(color))
            qp.drawEllipse(c, f * r, f * r)

    def _ridges(self) -> None:
        for i, (base, amp) in enumerate(((0.075, 0.05), (0.05, 0.045), (0.022, 0.036), (-0.012, 0.03))):
            pts = [(0, self.h)]
            x = 0
            while x <= self.w + 6:
                pts.append((x, self.hy - self.f * (base + amp * _ridge(i, (x - self.cx) / self.f))))
                x += 6
            pts.append((self.w + 6, self.h))
            self.poly(pts, self.ink["ridges"][i])

    def _bridge(self) -> None:
        qp, px, py = self.qp, self.px, self.py
        z, deck, left, right = 300, -13, -150, 66
        mid, half, crown, foot = (left + right) / 2, (right - left) / 2, deck - 4, -62

        def arch(x: float) -> float:
            return crown - (crown - foot) * ((x - mid) / half) ** 2

        thick = max(1.0, self.f * 1.3 / z)
        qp.setPen(QPen(QColor(self.ink["bridge_dark"]), thick))
        for i in range(17):
            x = left + (right - left) * i / 16
            qp.drawLine(QPointF(px(x, z), py(deck, z)), QPointF(px(x, z), py(arch(x), z)))
        path = QPainterPath(QPointF(px(left, z), py(arch(left), z)))
        for i in range(1, 41):
            x = left + (right - left) * i / 40
            path.lineTo(px(x, z), py(arch(x), z))
        qp.strokePath(path, QPen(QColor(self.ink["bridge"]), thick * 2.6))
        qp.fillRect(
            QRectF(px(-230, z), py(deck + 2, z), px(150, z) - px(-230, z), max(2.0, self.f * 3.4 / z)),
            QColor(self.ink["bridge"]),
        )
        h = self.h
        for pts in (
            ((-2600, None), (-2600, 16), (-330, 4), (-226, -10), (-168, -20), (-128, None)),
            ((2600, None), (2600, 18), (300, 6), (140, -9), (84, -20), (46, None)),
        ):
            self.poly([(px(x, z), h if y is None else py(y, z)) for x, y in pts], self.ink["gorge"])

    def _field(self) -> None:
        edge = self.py(_ground(_FIELD_END), _FIELD_END)
        pts = [(0, self.h)]
        x = 0
        while x <= self.w + 8:
            u = (x - self.cx) / self.f
            pts.append((x, edge - self.f * (min(0.03, 0.012 * u * u) + 0.004 * math.sin(u * 9))))
            x += 8
        pts.append((self.w + 8, self.h))
        path = QPainterPath(QPointF(*pts[0]))
        for p in pts[1:]:
            path.lineTo(*p)
        qp = self.qp
        qp.fillPath(path, QColor(self.ink["field"]))
        qp.save()
        qp.setClipPath(path, Qt.ClipOperation.IntersectClip)
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(self.ink["field_far"]))
        qp.drawEllipse(QPointF(self.cx + self.f * 0.3, edge), self.f * 0.95, self.f * 0.032)
        qp.restore()

    def _shadow(self, x: float, z: float, height: float, width: float) -> None:
        # Shadows fall toward the viewer because the sun sits behind the ridge.
        fade = min(1.0, max(0.0, (49 - z) / 5))
        if fade <= 0:
            return
        z2 = max(3.2, z - height * 1.25)
        x2 = x - (z - z2) * _SUN
        px, py = self.px, self.py
        self.qp.setOpacity(0.62 * fade)
        self.poly(
            [
                (px(x - width * 0.25, z), py(_ground(z), z)),
                (px(x + width * 0.25, z), py(_ground(z), z)),
                (px(x2 + width * 0.5, z2), py(_ground(z2), z2)),
                (px(x2 - width * 0.5, z2), py(_ground(z2), z2)),
            ],
            self.ink["shade"],
        )
        self.qp.setOpacity(1)

    def _tree(self, x: float, z: float, kind: str, h: float, leaf: int) -> None:
        s = self.f / z
        bx, by = self.px(x, z), self.py(_ground(z), z)
        qp = self.qp
        qp.fillRect(QRectF(bx - 0.2 * s, by - h * 0.4 * s, 0.4 * s, h * 0.4 * s), QColor(self.ink["trunk"]))
        if kind == "pine":
            color = self.ink["pine_near" if z < 50 else "pine"]
            for i in range(4):
                top, w = h * (1 - i * 0.2), h * (0.1 + i * 0.055)
                base = by - (top - h * 0.36) * s
                self.poly([(bx, by - top * s), (bx + w * s, base), (bx - w * s, base)], color)
            return
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(self.ink["leaf"][leaf]))
        for ox, oy, r in ((0, 0.66, 0.27), (-0.2, 0.5, 0.2), (0.21, 0.52, 0.2), (0.05, 0.84, 0.17)):
            qp.drawEllipse(QPointF(bx + ox * h * s, by - oy * h * s), r * h * s, r * h * s)

    def _grass(self) -> None:
        paths = [QPainterPath() for _ in range(3)]
        for p in paths:
            p.setFillRule(Qt.FillRule.WindingFill)
        for tx, z, th, lean, n in _tufts():
            x = self.px(tx, z)
            if not -20 < x < self.w + 20:
                continue
            y = self.py(_ground(z), z)
            if y > self.h + 20:
                continue
            h = th * self.f / z
            if h < 1.5:
                continue
            path = paths[n]
            for b in (-1, 0, 1):
                path.moveTo(x + (b * 0.1 - 0.05) * h, y)
                path.lineTo(x + (b * 0.35 + lean * 0.4) * h, y - h * (0.8 if b else 1))
                path.lineTo(x + (b * 0.1 + 0.05) * h, y)
        for path, color in zip(paths, self.ink["grass"]):
            self.qp.fillPath(path, QColor(color))

    def _fence(self) -> None:
        px, py = self.px, self.py
        near = QColor(self.ink["near"])
        for x, z in _POSTS:
            self._shadow(x, z, 1.5, 0.3)
        pen = QPen(near, max(1.0, self.f / 420))
        for level in (0.95, 0.5):
            path = QPainterPath(QPointF(px(7.2, 1.9), py(_ground(1.9) + level, 1.9)))
            for x, z in _POSTS:
                path.lineTo(px(x, z), py(_ground(z) + level, z))
            self.qp.strokePath(path, pen)
        for x, z in _POSTS:
            s = self.f / z
            self.qp.fillRect(QRectF(px(x, z) - 0.09 * s, py(_ground(z), z) - 1.45 * s, 0.18 * s, 1.49 * s), near)

    def _bank(self) -> None:
        h = min(40.0, self.h * 0.085)

        def top(u: float) -> float:
            return self.h * 0.965 - self.h * 0.018 * math.sin(u * 5 + 0.6)

        pts = [(0, self.h + 2)] + [(self.w * i / 40, top(i / 40)) for i in range(41)] + [(self.w, self.h + 2)]
        self.poly(pts, self.ink["near"])
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)
        for u, bh, lean in _blades():
            x, y = u * self.w, top(u) + 4
            path.moveTo(x - 2.4, y)
            path.lineTo(x + lean * h * 0.8, y - bh * h)
            path.lineTo(x + 2.4, y)
        self.qp.fillPath(path, QColor(self.ink["near"]))

    def owl_spot(self) -> tuple[QPointF, float]:
        """Return where the owl stands on the nearest fence post, and its size."""
        x, z = _POSTS[0]
        return QPointF(self.px(x, z), self.py(_ground(z) + 1.45, z)), self.f / z * 0.94


def paint_scene(qp: QPainter, w: float, h: float, ink: dict, view: View = View()) -> _Scene:
    scene = _Scene(qp, w, h, ink, view)
    scene.draw()
    return scene


def paint_owl(
    qp: QPainter, foot: QPointF, size: float, body: str, eye: str, feather: str, look: QPointF = QPointF(), lid: float = 0.0
) -> None:
    """Draw the owl standing on `foot`. `look` moves the pupils (-1..1), `lid` lowers the eyelids (0..1)."""

    def at(a: float, b: float) -> QPointF:
        return QPointF(foot.x() + a * size, foot.y() - b * size)

    path = QPainterPath(at(-0.07, -0.16))
    path.cubicTo(at(-0.36, 0.1), at(-0.34, 0.5), at(-0.27, 0.68))
    path.lineTo(at(-0.31, 0.98))
    path.quadTo(at(-0.16, 0.86), at(0, 0.86))
    path.quadTo(at(0.16, 0.86), at(0.31, 0.98))
    path.lineTo(at(0.27, 0.68))
    path.cubicTo(at(0.34, 0.5), at(0.36, 0.1), at(0.07, -0.16))
    qp.fillPath(path, QColor(body))
    qp.setPen(Qt.PenStyle.NoPen)
    for e in (-0.125, 0.125):
        c = at(e, 0.66)
        qp.setBrush(QColor(eye))
        qp.drawEllipse(c, 0.1 * size, 0.1 * size)
        qp.setBrush(QColor(body))
        qp.drawEllipse(c + look * (0.045 * size), 0.044 * size, 0.044 * size)
        if lid > 0:
            qp.fillRect(QRectF(c.x() - 0.115 * size, c.y() - 0.115 * size, 0.23 * size, 0.115 * size * lid), QColor(body))
    beak = QPainterPath(at(-0.035, 0.6))
    beak.lineTo(at(0.035, 0.6))
    beak.lineTo(at(0, 0.5))
    qp.fillPath(beak, QColor(eye))
    marks = QPainterPath()
    for r, row in enumerate((0.36, 0.26, 0.16)):
        for i in (-1, 0, 1):
            o = i * 0.12 + (0.06 if r % 2 else 0)
            marks.moveTo(at(o - 0.045, row))
            marks.lineTo(at(o, row - 0.045))
            marks.lineTo(at(o + 0.045, row))
    qp.strokePath(marks, QPen(QColor(feather), max(1.0, 0.018 * size)))


def owl_pixmap(pal: ThemePalette, size: int, ratio: float = 1.0) -> QPixmap:
    """A standalone owl for empty states."""
    pix = QPixmap(round(size * ratio), round(size * ratio))
    pix.setDevicePixelRatio(ratio)
    pix.fill(Qt.GlobalColor.transparent)
    qp = QPainter(pix)
    qp.setRenderHint(QPainter.RenderHint.Antialiasing)
    paint_owl(qp, QPointF(size / 2, size * 0.86), size * 0.84, pal.button_active, scene_inks(pal)["eye"], pal.fg_muted)
    qp.end()
    return pix


class SceneBanner(QWidget):
    """The valley as a widget background. Its owl keeps an eye on the pointer."""

    def __init__(self, pal: ThemePalette, view: View, height: int, fade: float = 0.0) -> None:
        super().__init__()
        self._pal, self._view, self._fade = pal, view, fade
        self._cache = QPixmap()
        self._spot: tuple[QPointF, float] = (QPointF(), 0.0)
        self._look = QPointF()
        self._lid = 0.0
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._redraw = QTimer(self, singleShot=True, interval=70, timeout=self._drop_cache)
        self._watch = QTimer(self, interval=70, timeout=self._follow_pointer)

    def set_palette(self, pal: ThemePalette) -> None:
        self._pal = pal
        self._drop_cache()

    def set_worried(self, worried: bool) -> None:
        self._lid = 0.85 if worried else 0.0
        self.update()

    def _drop_cache(self) -> None:
        self._cache = QPixmap()
        self.update()

    def resizeEvent(self, event) -> None:
        # Stretch the old drawing while the window is being dragged, then redraw it once.
        if not self._cache.isNull():
            self._redraw.start()
        super().resizeEvent(event)

    def showEvent(self, event) -> None:
        self._watch.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._watch.stop()
        super().hideEvent(event)

    def _follow_pointer(self) -> None:
        foot, size = self._spot
        if size < 12 or not self.window().isActiveWindow():
            return
        d = QPointF(self.mapFromGlobal(QCursor.pos())) - (foot - QPointF(0, size * 0.66))
        dist = math.hypot(d.x(), d.y())
        reach = min(1.0, dist / 160)
        look = d * (reach / dist) if dist else QPointF()
        if (look - self._look).manhattanLength() > 0.05:
            self._look = look
            self.update(self._owl_rect())

    def _owl_rect(self) -> QRect:
        foot, size = self._spot
        return QRectF(foot.x() - size * 0.4, foot.y() - size, size * 0.8, size * 1.2).toAlignedRect()

    def _render(self) -> None:
        ratio = self.devicePixelRatioF()
        pix = QPixmap(QSize(round(self.width() * ratio), round(self.height() * ratio)))
        pix.setDevicePixelRatio(ratio)
        qp = QPainter(pix)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = scene_inks(self._pal)
        self._spot = paint_scene(qp, self.width(), self.height(), ink, self._view).owl_spot()
        if self._fade:
            sky = QColor(ink["sky"])
            clear = QColor(sky)
            clear.setAlpha(0)
            g = QLinearGradient(0, 0, self.width() * self._fade, 0)
            g.setColorAt(0, sky)
            g.setColorAt(0.55, sky)
            g.setColorAt(1, clear)
            qp.fillRect(self.rect(), g)
        qp.end()
        self._cache = pix

    def paintEvent(self, _event) -> None:
        if self._cache.isNull():
            self._render()
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        qp.drawPixmap(self.rect(), self._cache)
        ink = scene_inks(self._pal)
        foot, size = self._spot
        if not self._redraw.isActive():
            paint_owl(qp, foot, size, ink["near"], ink["eye"], ink["shade"], self._look, self._lid)


def _draw_mods(qp: QPainter, w: float, h: float, ink: dict) -> None:
    """Supply crates in the field."""
    paint_scene(qp, w, h, ink, View(focal=1.25, center=0.3, horizon=0.56, bridge=False))
    side = h * 0.36
    base = h * 0.95
    x0 = w * 0.5 - side * 1.05
    for x, y, color in (
        (x0, base - side, ink["leaf"][0]),
        (x0 + side * 1.06, base - side, ink["rings"][3]),
        (x0 + side * 0.5, base - side * 2.04, ink["ridges"][1]),
    ):
        box = QRectF(x, y, side, side)
        qp.fillRect(box, QColor(color))
        qp.setPen(QPen(QColor(ink["near"]), max(1.5, side * 0.07)))
        qp.setBrush(Qt.BrushStyle.NoBrush)
        qp.drawRect(box)
        qp.drawLine(box.topLeft(), box.bottomRight())
        qp.drawLine(box.topRight(), box.bottomLeft())


def _draw_order(qp: QPainter, w: float, h: float, ink: dict) -> None:
    """Three mods in a row, two switched on."""
    qp.fillRect(QRectF(0, 0, w, h), QColor(ink["rings"][1]))
    qp.setPen(Qt.PenStyle.NoPen)
    row_h, gap, left, width = h * 0.21, h * 0.075, w * 0.14, w * 0.72
    y = (h - row_h * 3 - gap * 2) / 2
    for i, (on, bar) in enumerate(((True, 0.46), (False, 0.34), (True, 0.4))):
        x = left + (w * 0.05 if i == 1 else 0)
        qp.setBrush(QColor(ink["sun"]))
        qp.setOpacity(1 if on else 0.6)
        qp.drawRoundedRect(QRectF(x, y, width, row_h), 4, 4)
        qp.setBrush(QColor(ink["near"]))
        qp.drawRoundedRect(QRectF(x + row_h * 0.4, y + row_h * 0.36, width * bar, row_h * 0.28), 2, 2)
        pill = QRectF(x + width - row_h * 1.75, y + row_h * 0.22, row_h * 1.2, row_h * 0.56)
        qp.setBrush(QColor(ink["leaf"][1] if on else ink["ridges"][1]))
        qp.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
        qp.setBrush(QColor(ink["sun"]))
        r = pill.height() * 0.36
        qp.drawEllipse(QPointF(pill.right() - pill.height() / 2 if on else pill.left() + pill.height() / 2, pill.center().y()), r, r)
        y += row_h + gap
    qp.setOpacity(1)


def _draw_look(qp: QPainter, w: float, h: float, ink: dict) -> None:
    """The same valley, hazy on the left and clear on the right."""
    view = View(focal=1.5, center=0.3, horizon=0.6)
    scene = paint_scene(qp, w, h, ink, view)
    foot, size = scene.owl_spot()
    paint_owl(qp, foot, size, ink["near"], ink["eye"], ink["shade"])
    haze = QColor(ink["ridges"][0])
    haze.setAlphaF(0.66)
    qp.fillRect(QRectF(0, 0, w * 0.5, h), haze)
    qp.fillRect(QRectF(w * 0.5 - 1.5, 0, 3, h), QColor(ink["sun"]))
    qp.setPen(Qt.PenStyle.NoPen)
    qp.setBrush(QColor(ink["sun"]))
    qp.drawEllipse(QPointF(w * 0.5, h * 0.5), 9, 9)


def _draw_setup(qp: QPainter, w: float, h: float, ink: dict) -> None:
    """An open vault with folders inside."""
    qp.fillRect(QRectF(0, 0, w, h), QColor(ink["ridges"][3]))
    qp.setPen(Qt.PenStyle.NoPen)
    c = QPointF(w * 0.4, h * 0.52)
    qp.setBrush(QColor(ink["ridges"][1]))
    qp.drawEllipse(c, h * 0.43, h * 0.43)
    qp.setBrush(QColor(ink["sun"]))
    qp.drawEllipse(c, h * 0.35, h * 0.35)
    for x, y in ((-0.24, -0.16), (0.03, -0.16), (-0.1, 0.09)):
        qp.setBrush(QColor(ink["rings"][3]))
        fx, fy = c.x() + x * h, c.y() + y * h
        qp.drawRoundedRect(QRectF(fx, fy - h * 0.035, h * 0.1, h * 0.06), 2, 2)
        qp.drawRoundedRect(QRectF(fx, fy, h * 0.22, h * 0.15), 2, 2)
    g = QPointF(w * 0.4 + h * 0.66, h * 0.52)
    qp.save()
    qp.translate(g)
    qp.setBrush(QColor(ink.get("gear", ink["field"])))
    for i in range(12):
        qp.save()
        qp.rotate(i * 30)
        qp.drawRoundedRect(QRectF(-h * 0.055, -h * 0.43, h * 0.11, h * 0.12), 2, 2)
        qp.restore()
    qp.drawEllipse(QPointF(), h * 0.35, h * 0.35)
    qp.setPen(QPen(QColor(ink["trunk"]), max(1.5, h * 0.025)))
    qp.setBrush(Qt.BrushStyle.NoBrush)
    qp.drawEllipse(QPointF(), h * 0.24, h * 0.24)
    for i in range(3):
        a = math.radians(60 * i)
        d = QPointF(math.cos(a), math.sin(a)) * (h * 0.24)
        qp.drawLine(-d, d)
    qp.setPen(Qt.PenStyle.NoPen)
    qp.setBrush(QColor(ink["trunk"]))
    qp.drawEllipse(QPointF(), h * 0.08, h * 0.08)
    qp.restore()


_TILE_ART = {"browse": _draw_mods, "ini": _draw_order, "tweaks": _draw_look, "settings": _draw_setup}


class SceneTile(QAbstractButton):
    """A large picture button: an illustration with a title and one line of text below."""

    ART_H = 112

    def __init__(self, pal: ThemePalette, art: str, title: str, text: str, family: str) -> None:
        super().__init__()
        self._pal, self._art, self._text, self._family = pal, art, text, family
        self._cache = QPixmap()
        self.setText(title)
        self.setAccessibleName(title)
        self.setAccessibleDescription(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(self.ART_H + 82)
        self.setMinimumWidth(190)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_palette(self, pal: ThemePalette) -> None:
        self._pal = pal
        self._cache = QPixmap()
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(240, self.height())

    def resizeEvent(self, event) -> None:
        self._cache = QPixmap()
        super().resizeEvent(event)

    def event(self, event) -> bool:
        if event.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave, QEvent.Type.Enter, QEvent.Type.Leave):
            self.update()
        return super().event(event)

    def _render_art(self) -> None:
        ratio = self.devicePixelRatioF()
        self._cache = QPixmap(QSize(round(self.width() * ratio), round(self.ART_H * ratio)))
        self._cache.setDevicePixelRatio(ratio)
        qp = QPainter(self._cache)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        _TILE_ART[self._art](qp, self.width(), self.ART_H, scene_inks(self._pal))
        qp.end()

    def paintEvent(self, _event) -> None:
        if self._cache.isNull():
            self._render_art()
        pal = self._pal
        hot = self.underMouse() or self.isDown()
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        shape = QPainterPath()
        shape.addRoundedRect(frame, 8, 8)
        qp.fillPath(shape, QColor(pal.button_active if hot else pal.card_bg))
        qp.save()
        qp.setClipPath(shape)
        qp.drawPixmap(QPoint(0, 0), self._cache)
        qp.restore()
        qp.setPen(QPen(QColor(pal.accent if hot or self.hasFocus() else pal.border), 2 if hot or self.hasFocus() else 1))
        qp.setBrush(Qt.BrushStyle.NoBrush)
        qp.drawPath(shape)

        font = QFont(self._family)
        font.setPointSizeF(13.5)
        font.setWeight(QFont.Weight.ExtraBold)
        qp.setFont(font)
        qp.setPen(QColor(pal.fg))
        qp.drawText(QRectF(16, self.ART_H + 8, self.width() - 32, 26), Qt.AlignmentFlag.AlignVCenter, self.text())
        font.setPointSizeF(9.5)
        font.setWeight(QFont.Weight.Normal)
        qp.setFont(font)
        qp.setPen(QColor(pal.fg_muted))
        qp.drawText(
            QRectF(16, self.ART_H + 34, self.width() - 32, 42),
            Qt.TextFlag.TextWordWrap.value | Qt.AlignmentFlag.AlignTop.value,
            self._text,
        )
