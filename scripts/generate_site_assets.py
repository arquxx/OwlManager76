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


def generate_og_image(out_path: Path) -> None:
    """Create 1200x630 industrial Vault workbench social preview card."""
    w, h = 1200, 630
    img = Image.new("RGBA", (w, h), BG_CANVAS)

    # Subtle architectural grid lines via alpha-composited overlay (Pillow Draw ignores alpha on base RGBA)
    grid_overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid_overlay)
    step = 48
    grid_color = (254, 254, 202, 10)
    for x in range(0, w, step):
        gd.line([(x, 0), (x, h)], fill=grid_color, width=1)
    for y in range(0, h, step):
        gd.line([(0, y), (w, y)], fill=grid_color, width=1)
    img = Image.alpha_composite(img, grid_overlay)
    d = ImageDraw.Draw(img, "RGBA")

    # Top Vault-gold industrial bar
    d.rectangle([0, 0, w, 6], fill=GOLD)

    # Outer frame inset
    d.rectangle([48, 46, w - 48, h - 46], outline=BORDER_SUBTLE, width=2)

    # Brand row (left)
    emblem = draw_emblem(68, square=False)
    img.alpha_composite(emblem, (88, 88))
    f_brand = load_font(30, bold=True)
    f_meta = load_font(20, bold=False, mono=True)
    d.text((174, 96), "F76.ONLINE", font=f_brand, fill=TEXT_CREAM)
    d.text((174, 132), "OWLMANAGER76 v3.1.0", font=f_meta, fill=GOLD)

    # Right-side mini workbench status card
    cx1, cy1, cx2, cy2 = 776, 152, 1112, 468
    d.rounded_rectangle([cx1, cy1, cx2, cy2], radius=6, fill=BG_SURFACE, outline=BORDER_STRONG, width=2)
    d.rectangle([cx1 + 1, cy1 + 1, cx2 - 1, cy1 + 42], fill=BG_RAIL)
    d.line([(cx1, cy1 + 42), (cx2, cy1 + 42)], fill=BORDER_SUBTLE, width=1)
    f_tab = load_font(15, bold=True, mono=True)
    d.text((cx1 + 18, cy1 + 13), "INI HEALTH AUDIT", font=f_tab, fill=GOLD)
    d.text((cx2 - 74, cy1 + 13), "0 RISK", font=f_tab, fill=OK_GREEN)

    rows = [
        ("bInvalidateOlderFiles", "1", "OK"),
        ("sResourceDataDirsFinal", '""', "OK"),
        ("DefaultWorldFOV", "100", "OK"),
        ("bMouseAcceleration", "0", "OK"),
        ("iPresentInterval", "0", "OK"),
        ("iShadowMapResolution", "1024", "OK"),
        ("bUseCombinedObjects", "1", "OK"),
    ]
    f_row = load_font(15, bold=False, mono=True)
    f_ok = load_font(14, bold=True, mono=True)
    ry = cy1 + 60
    for key, val, status in rows:
        d.text((cx1 + 18, ry), key, font=f_row, fill=TEXT_SECONDARY)
        d.text((cx2 - 102, ry), val, font=f_row, fill=TEXT_PRIMARY)
        d.rounded_rectangle([cx2 - 58, ry - 2, cx2 - 16, ry + 20], radius=3, fill=(22, 48, 34, 255), outline=(74, 222, 128, 255), width=1)
        d.text((cx2 - 46, ry + 1), status, font=f_ok, fill=OK_GREEN)
        ry += 35

    # Primary headline (left column)
    f_h1 = load_font(56, bold=True)
    d.text((88, 212), "Safe Fallout 76", font=f_h1, fill=TEXT_PRIMARY)
    d.text((88, 276), "Modding & INI Tuning", font=f_h1, fill=TEXT_PRIMARY)

    # Subhead
    f_sub = load_font(23, bold=False)
    d.text((88, 360), "BA2 load order manager, 109-rule INI studio,", font=f_sub, fill=TEXT_SECONDARY)
    d.text((88, 392), "atomic backups, and verified SHA-256 releases.", font=f_sub, fill=TEXT_SECONDARY)

    # Divider + bottom spec strip
    d.line([(88, 492), (w - 88, 492)], fill=BORDER_SUBTLE, width=1)
    f_spec = load_font(19, bold=True)
    specs = ["Windows 10/11", "Linux & Steam Deck", "Game Pass (Project76)", "Zero-Install Web App"]
    sx = 88
    for i, item in enumerate(specs):
        d.text((sx, 518), item, font=f_spec, fill=TEXT_CREAM if i == 0 else TEXT_MUTED)
        bbox = d.textbbox((0, 0), item, font=f_spec)
        sx += (bbox[2] - bbox[0]) + 44
        if i < len(specs) - 1:
            d.rectangle([sx - 24, 526, sx - 20, 530], fill=GOLD)

    img.convert("RGB").save(out_path, format="PNG", optimize=True)


def main() -> None:
    SITE.mkdir(parents=True, exist_ok=True)
    ASSETS.mkdir(parents=True, exist_ok=True)

    (SITE / "favicon.svg").write_text(FAVICON_SVG.strip() + "\n", encoding="utf-8", newline="\n")
    draw_emblem(32, square=False).save(SITE / "favicon-32x32.png", format="PNG", optimize=True)
    draw_emblem(180, square=True).save(SITE / "apple-touch-icon.png", format="PNG", optimize=True)
    generate_og_image(ASSETS / "og-image.png")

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
        ASSETS / "og-image.png",
    ]:
        print(f"Generated {p} ({p.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
