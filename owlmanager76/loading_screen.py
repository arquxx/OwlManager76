"""The loading screen shown while the app starts: the valley, the current step and a progress bar."""

from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QWidget

from . import VERSION_NAME
from .i18n import tr
from .qt_theme import DISPLAY_FAMILY
from .scenery import View, paint_owl, paint_scene, scene_inks
from .theme import ThemePalette

_WIDTH, _HEIGHT, _FOOT = 600, 344, 78
_MARGIN = 28


def _font(points: float, weight: QFont.Weight) -> QFont:
    font = QFont(DISPLAY_FAMILY)
    font.setPointSizeF(points)
    font.setWeight(weight)
    return font


class LoadingScreen(QWidget):
    """Call step() before each part of the start-up, and close() once the main window is there."""

    def __init__(self, pal: ThemePalette) -> None:
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self._pal = pal
        self._ink = scene_inks(pal)
        self._cache = QPixmap()
        self._owl: tuple[QPointF, float] = (QPointF(), 0.0)
        self.message = tr("Starting...")
        self.percent = 0
        self.setWindowTitle("OwlManager76")
        self.setAccessibleName(tr("OwlManager76 is starting"))
        self.setFixedSize(_WIDTH, _HEIGHT)
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            self.move(screen.availableGeometry().center() - self.rect().center())

    def step(self, message: str, percent: int) -> None:
        """Show what happens next. Paints at once, because the start-up keeps the event loop waiting."""
        self.message = message
        self.percent = max(self.percent, min(100, percent))
        # No processEvents() here: it could run timers of a main window that is only half built.
        self.repaint()

    def _render(self) -> None:
        ratio = self.devicePixelRatioF()
        self._cache = QPixmap(round(_WIDTH * ratio), round(_HEIGHT * ratio))
        self._cache.setDevicePixelRatio(ratio)
        self._cache.fill(QColor(self._ink["near"]))
        qp = QPainter(self._cache)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        qp.setClipRect(QRectF(0, 0, _WIDTH, _HEIGHT - _FOOT))
        view = View(focal=1.5, center=0.44, horizon=0.66)
        self._owl = paint_scene(qp, _WIDTH, _HEIGHT - _FOOT, self._ink, view).owl_spot()
        qp.setPen(QColor(self._pal.fg))
        qp.setFont(_font(25, QFont.Weight.ExtraBold))
        qp.drawText(QPointF(_MARGIN, 52), "OWLMANAGER76")
        qp.setFont(_font(11, QFont.Weight.DemiBold))
        qp.drawText(QPointF(_MARGIN + 1, 74), tr("Version {app_version}", app_version=VERSION_NAME))
        qp.end()

    def paintEvent(self, _event) -> None:
        if self._cache.isNull():
            self._render()
        ink = self._ink
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        qp.drawPixmap(0, 0, self._cache)

        track = QRectF(_MARGIN, _HEIGHT - 28, _WIDTH - 2 * _MARGIN, 8)
        fill = QRectF(track)
        fill.setWidth(max(track.height(), track.width() * self.percent / 100))
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(ink["ridges"][3]))
        qp.drawRoundedRect(track, 4, 4)
        qp.setBrush(QColor(ink["eye"]))
        qp.drawRoundedRect(fill, 4, 4)

        # The owl watches the end of the bar.
        foot, size = self._owl
        aim = QPointF(fill.right(), fill.center().y()) - (foot - QPointF(0, size * 0.66))
        look = aim / max(1.0, math.hypot(aim.x(), aim.y()))
        paint_owl(qp, foot, size, ink["near"], ink["eye"], ink["shade"], look)

        qp.setPen(QColor(ink["sun"]))
        qp.setFont(_font(10.5, QFont.Weight.Normal))
        text = QRectF(_MARGIN, _HEIGHT - _FOOT + 12, track.width(), 30)
        qp.drawText(text, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.message)
        qp.setPen(QPen(QColor(self._pal.border), 1))
        qp.setBrush(Qt.BrushStyle.NoBrush)
        qp.drawRect(self.rect().adjusted(0, 0, -1, -1))
