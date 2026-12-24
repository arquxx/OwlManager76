"""The loading screen shown while the app starts: one of the splash pictures, the current step and a progress bar."""

from __future__ import annotations

import random
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QWidget

from . import VERSION_NAME
from .i18n import current_language, tr
from .qt_theme import DISPLAY_FAMILY, asset_dir

# Pictures in assets/splash. One with words on it has a file per language: valley-en.jpg, valley-pl.jpg.
DESIGNS = ("valley", "vault", "gear")

# The pictures are 1344 x 656, so they are sharp up to a display scale of 200%.
_WIDTH, _ART, _FOOT = 672, 328, 62
_MARGIN = 42
# The pictures keep their own colours in every theme, so the bar below them does too.
_NAVY, _LINE, _GOLD, _TEXT = (QColor(c) for c in ("#0a2142", "#2f62a3", "#ebc04b", "#c9d7e8"))


def splash_file(design: str) -> Path:
    folder = asset_dir() / "splash"
    translated = folder / f"{design}-{current_language()}.jpg"
    return translated if translated.is_file() else folder / f"{design}.jpg"


def _font(points: float, weight: QFont.Weight) -> QFont:
    font = QFont(DISPLAY_FAMILY)
    font.setPointSizeF(points)
    font.setWeight(weight)
    return font


class LoadingScreen(QWidget):
    """Call step() before each part of the start-up, and close() once the main window is there."""

    def __init__(self, design: str | None = None) -> None:
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self._art = QPixmap(str(splash_file(design or random.choice(DESIGNS))))
        self.message = tr("Starting...")
        self.percent = 0
        self.setWindowTitle("OwlManager76")
        self.setAccessibleName(tr("OwlManager76 is starting"))
        self.setFixedSize(_WIDTH, _ART + _FOOT)
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            self.move(screen.availableGeometry().center() - self.rect().center())

    def step(self, message: str, percent: int) -> None:
        """Show what happens next. Paints at once, because the start-up keeps the event loop waiting."""
        self.message = message
        self.percent = max(self.percent, min(100, percent))
        # No processEvents() here: it could run timers of a main window that is only half built.
        self.repaint()

    def paintEvent(self, _event) -> None:
        qp = QPainter(self)
        qp.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        qp.fillRect(self.rect(), _NAVY)
        if self._art.isNull():
            qp.setPen(_GOLD)
            qp.setFont(_font(25, QFont.Weight.ExtraBold))
            qp.drawText(QPointF(_MARGIN, _ART / 2), "OWLMANAGER76")
        else:
            qp.drawPixmap(QRectF(0, 0, _WIDTH, _ART), self._art, QRectF(self._art.rect()))
        qp.fillRect(QRectF(0, _ART, _WIDTH, 1.5), _LINE)

        words = QRectF(_MARGIN, _ART + 9, _WIDTH - 2 * _MARGIN, 24)
        qp.setPen(_TEXT)
        qp.setFont(_font(10, QFont.Weight.Normal))
        qp.drawText(words, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.message)
        version = tr("Version {app_version}", app_version=VERSION_NAME)
        qp.drawText(words, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, version)

        track = QRectF(_MARGIN, _ART + 39, _WIDTH - 2 * _MARGIN, 9)
        qp.setPen(QPen(_LINE, 1.2))
        qp.setBrush(Qt.BrushStyle.NoBrush)
        qp.drawRoundedRect(track, 4.5, 4.5)
        fill = track.adjusted(2, 2, -2, -2)
        fill.setWidth(max(fill.height(), fill.width() * self.percent / 100))
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(_GOLD)
        qp.drawRoundedRect(fill, 2.5, 2.5)
