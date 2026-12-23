"""Render the small chevron and tick images that the Qt stylesheet uses (assets/ui)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "assets" / "ui"
INKS = {"light": (254, 254, 202, 255), "dark": (17, 17, 17, 255)}
SHAPES = {
    "chevron": [(0.2, 0.36), (0.5, 0.66), (0.8, 0.36)],
    "chevron-up": [(0.2, 0.64), (0.5, 0.34), (0.8, 0.64)],
    "tick": [(0.16, 0.52), (0.4, 0.76), (0.86, 0.26)],
}
BASE = 12
OVERSAMPLE = 8


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for shape, points in SHAPES.items():
        for ink, rgba in INKS.items():
            for scale, suffix in ((1, ""), (2, "@2x")):
                size = BASE * scale
                big = size * OVERSAMPLE
                img = Image.new("RGBA", (big, big), (*rgba[:3], 0))
                path = [(x * big, y * big) for x, y in points]
                ImageDraw.Draw(img).line(path, fill=rgba, width=int(big * 0.14), joint="curve")
                img.resize((size, size), Image.Resampling.LANCZOS).save(OUT / f"{shape}-{ink}{suffix}.png")


if __name__ == "__main__":
    main()
