"""Draw the QR codes of the support links for the app and the website.

    python scripts/make_support_codes.py

Run it after changing a link in owlmanager76/support.py, and change site/index.html too. The app gets one pixel
per module and enlarges it. Needs: pip install segno
"""

from __future__ import annotations

import sys
from pathlib import Path

import segno

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from owlmanager76.support import ALL_LINKS  # noqa: E402


def main() -> None:
    site_dir = ROOT / "site" / "assets" / "support"
    site_dir.mkdir(parents=True, exist_ok=True)
    for link in ALL_LINKS:
        link.code_file.parent.mkdir(parents=True, exist_ok=True)
        code = segno.make_qr(link.url, error="m")
        code.save(str(link.code_file), scale=1)
        svg = code.svg_inline(dark="#0a2142", light="#ffffff", omitsize=True, svgclass=None, lineclass=None)
        svg = svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" shape-rendering="crispEdges" ', 1)  # no hairlines between the rows
        (site_dir / f"{link.key}.svg").write_text(svg, encoding="utf-8")


if __name__ == "__main__":
    main()
