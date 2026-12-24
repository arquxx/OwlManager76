"""Draw the QR codes of the support links for the app and the website.

    python scripts/make_support_codes.py

Run it after changing a link in owlmanager76/support.py, and change site/index.html too. The app gets one pixel
per module and enlarges it. Needs: pip install segno
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import segno

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from owlmanager76.support import ALL_LINKS, mark_box  # noqa: E402


def _with_mark(svg: str, size: int, path: str, color: str) -> str:
    """Put the brand logo on a white square in the middle of the code."""
    box = mark_box(size)
    at = (size - box) / 2
    pad = box * 0.16
    scale = (box - 2 * pad) / 24  # Simple Icons draw on 24 x 24
    logo = (
        f'<rect x="{at:g}" y="{at:g}" width="{box}" height="{box}" rx="{box * 0.18:g}" fill="#ffffff"/>'
        f'<path transform="translate({at + pad:g} {at + pad:g}) scale({scale:g})" fill="{color}" d="{path}"/>'
    )
    return svg.replace("</svg>", logo + "</svg>")


def main() -> None:
    site_dir = ROOT / "site" / "assets" / "support"
    site_dir.mkdir(parents=True, exist_ok=True)
    for link in ALL_LINKS:
        link.code_file.parent.mkdir(parents=True, exist_ok=True)
        # A code with a logo over its middle needs the highest error correction.
        code = segno.make_qr(link.url, error="h" if link.mark else "m", boost_error=False)
        code.save(str(link.code_file), scale=1)  # the app draws the logo itself, sharp at any scale
        svg = code.svg_inline(dark="#0a2142", light="#ffffff", omitsize=True, svgclass=None, lineclass=None)
        svg = svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" shape-rendering="crispEdges" ', 1)  # no hairlines between the rows
        if link.mark:
            path = re.search(r' d="([^"]+)"', link.mark_file.read_text(encoding="utf-8")).group(1)
            svg = _with_mark(svg, code.symbol_size()[0], path, link.color)
        (site_dir / f"{link.key}.svg").write_text(svg, encoding="utf-8")

if __name__ == "__main__":
    main()
