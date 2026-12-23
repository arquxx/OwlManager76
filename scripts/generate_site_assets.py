"""Generate crisp Vault-industrial brand icons, favicon suite, webmanifest, and OG card for f76.online."""

from __future__ import annotations

import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
ASSETS = SITE / "assets"

BG_CANVAS = (14, 17, 20, 255)      # #0e1114
BG_RAIL = (7, 8, 10, 255)          # #07080a
BG_SURFACE = (22, 26, 31, 255)     # #161a1f
BG_SURFACE_ALT = (31, 36, 43, 255) # #1f242b
BORDER_SUBTLE = (42, 49, 59, 255)  # #2a313b
BORDER_STRONG = (61, 70, 84, 255)  # #3d4654
GOLD = (235, 192, 75, 255)         # #ebc04b
GOLD_GLOW = (254, 250, 139, 255)   # #fefa8b
TEXT_PRIMARY = (244, 243, 238, 255)# #f4f3ee
TEXT_CREAM = (254, 254, 202, 255)  # #fefeca
TEXT_SECONDARY = (182, 190, 201, 255) # #b6bec9
TEXT_MUTED = (146, 156, 169, 255)  # #929ca9
OK_GREEN = (74, 222, 128, 255)     # #4ade80

FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64" role="img" aria-label="F76.ONLINE">
  <rect x="2" y="2" width="60" height="60" rx="10" fill="#161a1f" stroke="#ebc04b" stroke-width="3.5"/>
  <path d="M16 20 L13 11 L24 16 L32 14 L40 16 L51 11 L48 20 A18 18 0 0 1 50 28 L49 34 L32 41 L15 34 L14 28 A18 18 0 0 1 16 20 Z" fill="#ebc04b"/>
  <circle cx="24.5" cy="25.5" r="4.6" fill="#0e1114"/>
  <circle cx="39.5" cy="25.5" r="4.6" fill="#0e1114"/>
  <circle cx="24.5" cy="25.5" r="1.9" fill="#fefa8b"/>
  <circle cx="39.5" cy="25.5" r="1.9" fill="#fefa8b"/>
  <polygon points="29,31 35,31 32,37" fill="#0e1114"/>
  <text x="32" y="55" text-anchor="middle" font-family="Bahnschrift, Segoe UI, Arial, sans-serif" font-size="14" font-weight="800" letter-spacing="0.5" fill="#fefeca">76</text>
</svg>
"""


def load_font(size: int, bold: bool = True, mono: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if mono:
        candidates = ["cascadiacode.ttf", "consolab.ttf" if bold else "consola.ttf", "DejaVuSansMono.ttf"]
    elif bold:
        candidates = ["bahnschrift.ttf", "segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"]
    else:
        candidates = ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"]
    for name in candidates:
        try:
            font = ImageFont.truetype(name, size)
            return font
        except OSError:
            continue
    return ImageFont.load_default()


def draw_emblem(size: int, square: bool = False) -> Image.Image:
    """Render high-resolution owl-76 Vault-industrial emblem and downsample cleanly."""
    scale = 4
    s = size * scale
    img = Image.new("RGBA", (s, s), BG_CANVAS if square else (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    pad = int(s * (0.04 if not square else 0.06))
    radius = int(s * 0.16)
    border_w = max(4, int(s * 0.055))
    d.rounded_rectangle(
        [pad, pad, s - pad, s - pad],
        radius=radius,
        fill=BG_SURFACE,
        outline=GOLD,
        width=border_w,
    )

    cx = s // 2
    # Stylized geometric owl silhouette in Vault gold
    head_y = int(s * 0.40)
    head_rx = int(s * 0.28)
    head_ry = int(s * 0.20)
    # Ear tufts
    d.polygon(
        [
            (cx - int(s * 0.25), int(s * 0.30)),
            (cx - int(s * 0.30), int(s * 0.17)),
            (cx - int(s * 0.12), int(s * 0.25)),
        ],
        fill=GOLD,
    )
    d.polygon(
        [
            (cx + int(s * 0.25), int(s * 0.30)),
            (cx + int(s * 0.30), int(s * 0.17)),
            (cx + int(s * 0.12), int(s * 0.25)),
        ],
        fill=GOLD,
    )
    # Head plate
    d.ellipse(
        [cx - head_rx, head_y - head_ry, cx + head_rx, head_y + head_ry],
        fill=GOLD,
    )
    # Lower angular jaw chevron
    d.polygon(
        [
            (cx - int(s * 0.24), int(s * 0.46)),
            (cx + int(s * 0.24), int(s * 0.46)),
            (cx, int(s * 0.63)),
        ],
        fill=GOLD,
    )
    # Goggle eyes
    eye_dx = int(s * 0.115)
    eye_y = int(s * 0.39)
    eye_r = int(s * 0.072)
    pupil_r = int(s * 0.030)
    for sign in (-1, 1):
        ex = cx + sign * eye_dx
        d.ellipse([ex - eye_r, eye_y - eye_r, ex + eye_r, eye_y + eye_r], fill=BG_CANVAS)
        d.ellipse([ex - pupil_r, eye_y - pupil_r, ex + pupil_r, eye_y + pupil_r], fill=GOLD_GLOW)
    # Beak
    d.polygon(
        [
            (cx - int(s * 0.048), int(s * 0.46)),
            (cx + int(s * 0.048), int(s * 0.46)),
            (cx, int(s * 0.56)),
        ],
        fill=BG_CANVAS,
    )

    # Bold "76" label at bottom inside badge
    font = load_font(int(s * 0.24), bold=True)
    text = "76"
    bbox = d.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = cx - tw // 2 - bbox[0]
    ty = int(s * 0.66) - bbox[1]
    if ty + th > s - pad - border_w - 6:
        ty = s - pad - border_w - 6 - th
    d.text((tx, ty), text, font=font, fill=TEXT_CREAM)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    SITE.mkdir(parents=True, exist_ok=True)
    ASSETS.mkdir(parents=True, exist_ok=True)

    (SITE / "favicon.svg").write_text(FAVICON_SVG.strip() + "\n", encoding="utf-8", newline="\n")
    draw_emblem(32, square=False).save(SITE / "favicon-32x32.png", format="PNG", optimize=True)
    draw_emblem(180, square=True).save(SITE / "apple-touch-icon.png", format="PNG", optimize=True)

    manifest = {
        "name": "F76.ONLINE — OwlManager76",
        "short_name": "F76.ONLINE",
        "description": "Safe Fallout 76 modding, BA2 load order, and 109-rule INI tuning for Windows, Linux, and Steam Deck.",
        "start_url": "/",
        "display": "browser",
        "background_color": "#0e1114",
        "theme_color": "#0e1114",
        "icons": [
            {"src": "/favicon-32x32.png", "sizes": "32x32", "type": "image/png"},
            {"src": "/apple-touch-icon.png", "sizes": "180x180", "type": "image/png"},
        ],
    }
    (SITE / "site.webmanifest").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")

    for p in [
        SITE / "favicon.svg",
        SITE / "favicon-32x32.png",
        SITE / "apple-touch-icon.png",
        SITE / "site.webmanifest",
    ]:
        print(f"Generated {p} ({p.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
