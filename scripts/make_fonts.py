"""Add the Latin Extended-A letters (Polish and other Central European languages) to the bundled fonts.

    python scripts/make_fonts.py <NationalPark[wght].ttf> <OverpassMono[wght].ttf>

The two sources are the variable fonts from https://github.com/google/fonts (ofl/nationalpark and
ofl/overpassmono). The app gets the letters inside its four static fonts. The site gets them as separate
files that a browser loads only when a page uses those letters. Needs: pip install fonttools brotli
"""

from __future__ import annotations

import sys
from pathlib import Path

from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parent.parent
LATIN_EXTENDED_A = set(range(0x0100, 0x0180))
APP_WEIGHTS = {"Regular": 400, "SemiBold": 600, "Bold": 700, "ExtraBold": 800}


def _subset(font: TTFont, codepoints: set[int]) -> None:
    options = Options()
    options.layout_features = ["*"]
    options.name_IDs = ["*"]
    options.notdef_outline = True
    subsetter = Subsetter(options)
    subsetter.populate(unicodes=codepoints)
    subsetter.subset(font)


def build_app_fonts(source: Path) -> None:
    for style, weight in APP_WEIGHTS.items():
        target = ROOT / "assets" / "fonts" / f"NationalPark-{style}.ttf"
        current = TTFont(target)
        font = instantiateVariableFont(TTFont(source), {"wght": weight})
        _subset(font, set(current.getBestCmap()) | LATIN_EXTENDED_A)
        # Keep the names and style flags the app already selects these fonts by.
        font["name"] = current["name"]
        font["head"].macStyle = current["head"].macStyle
        font["OS/2"].usWeightClass = current["OS/2"].usWeightClass
        font["OS/2"].fsSelection = current["OS/2"].fsSelection
        font.save(target)
        print(target.relative_to(ROOT), target.stat().st_size)


def build_site_font(source: Path, name: str) -> None:
    font = TTFont(source)
    _subset(font, LATIN_EXTENDED_A)
    font.flavor = "woff2"
    target = ROOT / "site" / "assets" / "fonts" / f"{name}-latin-ext.woff2"
    font.save(target)
    print(target.relative_to(ROOT), target.stat().st_size)


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    national_park, overpass_mono = Path(sys.argv[1]), Path(sys.argv[2])
    build_app_fonts(national_park)
    build_site_font(national_park, "national-park")
    build_site_font(overpass_mono, "overpass-mono")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
