"""Draw the website's share image and the Web Studio header art with the desktop app's own scene."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QColor, QFont, QImage, QPainter
from PyQt6.QtWidgets import QApplication

from owlmanager76.qt_theme import DISPLAY_FAMILY, load_app_fonts
from owlmanager76.scenery import INKS, View, paint_owl, paint_scene

ASSETS = ROOT / "site" / "assets"
STUDIO_ART = ROOT / "site" / "app" / "assets" / "art"
# Web Studio theme name -> ink set of the desktop theme it matches
STUDIO_THEMES = {"vault": "dark", "light": "light", "mojave": "mojave", "amoled": "amoled"}


def _canvas(w: int, h: int, ratio: int) -> tuple[QImage, QPainter]:
    img = QImage(w * ratio, h * ratio, QImage.Format.Format_RGB32)
    qp = QPainter(img)
    qp.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    qp.scale(ratio, ratio)
    return img, qp


def _scene(qp: QPainter, w: int, h: int, ink: dict, view: View) -> None:
    foot, size = paint_scene(qp, w, h, ink, view).owl_spot()
    paint_owl(qp, foot, size, ink["near"], ink["eye"], ink["shade"], QPointF(-0.5, -0.2))


def _save(img: QImage, path: Path, quality: int = -1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not img.save(str(path), None, quality):
        raise SystemExit(f"Could not write {path}")
    print(f"{path.relative_to(ROOT)}  {path.stat().st_size // 1024} KB")


def _text(qp: QPainter, x: float, y: float, text: str, px: int, weight: QFont.Weight, color: str) -> None:
    font = QFont(DISPLAY_FAMILY)
    font.setPixelSize(px)
    font.setWeight(weight)
    qp.setFont(font)
    qp.setPen(QColor(color))
    qp.drawText(QPointF(x, y), text)


def studio_headers() -> None:
    for theme, ink_name in STUDIO_THEMES.items():
        img, qp = _canvas(1240, 300, 2)
        _scene(qp, 1240, 300, INKS[ink_name], View(focal=1.0, center=0.6, horizon=0.7))
        qp.end()
        _save(img, STUDIO_ART / f"valley-{theme}.webp", 82)


def share_image(name: str, lines: tuple[str, ...], tagline: str) -> None:
    w, h = 1200, 630
    ink = INKS["dark"]
    img, qp = _canvas(w, h, 1)
    _scene(qp, w, h, ink, View(focal=0.8, center=0.66, horizon=0.72))
    _text(qp, 64, 92, "F76.ONLINE", 34, QFont.Weight.ExtraBold, "#ebc04b")
    for row, line in enumerate(lines):
        _text(qp, 60, 188 + 76 * row, line, 76, QFont.Weight.ExtraBold, "#f7f5ea")
    _text(qp, 64, 322, tagline, 30, QFont.Weight.DemiBold, "#fefeca")
    qp.end()
    _save(img, ASSETS / name)


if __name__ == "__main__":
    app = QApplication([])
    load_app_fonts()
    studio_headers()
    share_image("og-image.png", ("More FPS. Fewer stutters.", "Less waiting."), "Free game-settings tuning for Fallout 76")
    share_image("og-image-pl.png", ("Więcej FPS. Mniej przycięć.", "Krótsze czekanie."), "Darmowe ustawienia do Fallout 76")
