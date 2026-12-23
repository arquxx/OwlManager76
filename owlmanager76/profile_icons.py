"""Built-in Fallout-inspired profile icon templates + custom graphic importer (Pillow)."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps

from .i18n import tr
from .paths import get_icons_dir

CUSTOM_ICONS_DIR = get_icons_dir()

TEMPLATE_SPECS: list[tuple[str, str]] = [
    ("owl", "Vault Owl"),
    ("vault", "Vault Gear 76"),
    ("mojave", "Mojave Amber"),
    ("bos", "Steel Shield"),
    ("enclave", "Enclave Crest"),
    ("vulkan", "Vulkan / Linux"),
]


def _get_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in ("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render_template_icon(template_id: str, size: int = 96) -> Image.Image:
    """Render one of the 6 built-in square profile emblem templates as RGBA PIL Image."""
    key = (template_id or "owl").lower()
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = max(2, size // 24)
    rad = size // 5
    cx = cy = size // 2

    palettes: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = {
        "owl": ((18, 24, 33), (235, 192, 75), (96, 165, 250)),
        "vault": ((20, 52, 96), (254, 214, 100), (255, 255, 255)),
        "mojave": ((23, 17, 10), (255, 182, 66), (255, 140, 66)),
        "bos": ((38, 42, 48), (209, 213, 219), (220, 38, 38)),
        "enclave": ((12, 12, 14), (245, 197, 66), (239, 68, 68)),
        "vulkan": ((10, 14, 20), (56, 189, 248), (52, 211, 153)),
    }
    bg, accent, accent2 = palettes.get(key, palettes["owl"])

    d.rounded_rectangle([pad, pad, size - pad, size - pad], radius=rad, fill=(*bg, 255), outline=(*accent, 255), width=max(2, size // 24))

    if key == "owl":
        hr = int(size * 0.24)
        hy = int(size * 0.43)
        d.polygon([(cx - hr, hy - hr // 3), (cx - hr, hy - int(hr * 1.1)), (cx - hr // 3, hy - int(hr * 0.6))], fill=(*accent, 255))
        d.polygon([(cx + hr, hy - hr // 3), (cx + hr, hy - int(hr * 1.1)), (cx + hr // 3, hy - int(hr * 0.6))], fill=(*accent, 255))
        d.ellipse([cx - hr, hy - hr, cx + hr, hy + hr], fill=(*accent, 255))
        er = max(3, int(hr * 0.34))
        for s in (-1, 1):
            ex = cx + s * int(hr * 0.42)
            d.ellipse([ex - er, hy - er, ex + er, hy + er], fill=(*bg, 255))
            pr = max(1, er // 2)
            d.ellipse([ex - pr, hy - pr, ex + pr, hy + pr], fill=(*accent2, 255))
        d.polygon([(cx - hr // 5, hy + hr // 3), (cx + hr // 5, hy + hr // 3), (cx, hy + int(hr * 0.72))], fill=(*bg, 255))
    elif key == "vault":
        r = int(size * 0.30)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(*accent, 255), width=max(3, size // 12))
        font = _get_font(int(size * 0.28))
        bb = d.textbbox((0, 0), "76", font=font)
        d.text((cx - (bb[2] - bb[0]) // 2 - bb[0], cy - (bb[3] - bb[1]) // 2 - bb[1]), "76", font=font, fill=(*accent2, 255))
    elif key == "mojave":
        # Stylized ranger star
        r_out = int(size * 0.33)
        r_in = int(size * 0.14)
        import math

        pts: list[tuple[float, float]] = []
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            rad_i = r_out if i % 2 == 0 else r_in
            pts.append((cx + rad_i * math.cos(ang), cy + rad_i * math.sin(ang)))
        d.polygon(pts, fill=(*accent, 255), outline=(*accent2, 255))
    elif key == "bos":
        # Shield emblem
        pts = [
            (cx - int(size * 0.25), cy - int(size * 0.28)),
            (cx + int(size * 0.25), cy - int(size * 0.28)),
            (cx + int(size * 0.22), cy + int(size * 0.06)),
            (cx, cy + int(size * 0.31)),
            (cx - int(size * 0.22), cy + int(size * 0.06)),
        ]
        d.polygon(pts, fill=(*accent, 255), outline=(*accent2, 255))
        d.line([(cx, cy - int(size * 0.20)), (cx, cy + int(size * 0.22))], fill=(*accent2, 255), width=max(2, size // 16))
        d.line([(cx - int(size * 0.14), cy - int(size * 0.02)), (cx + int(size * 0.14), cy - int(size * 0.02))], fill=(*accent2, 255), width=max(2, size // 16))
    elif key == "enclave":
        r = int(size * 0.30)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(*accent, 255), width=max(2, size // 18))
        font = _get_font(int(size * 0.38))
        bb = d.textbbox((0, 0), "E", font=font)
        d.text((cx - (bb[2] - bb[0]) // 2 - bb[0], cy - (bb[3] - bb[1]) // 2 - bb[1]), "E", font=font, fill=(*accent, 255))
    else:  # vulkan
        pts = [
            (cx, cy - int(size * 0.31)),
            (cx + int(size * 0.28), cy),
            (cx, cy + int(size * 0.31)),
            (cx - int(size * 0.28), cy),
        ]
        d.polygon(pts, fill=(*accent, 255), outline=(*accent2, 255))
        inner = [
            (cx, cy - int(size * 0.14)),
            (cx + int(size * 0.13), cy),
            (cx, cy + int(size * 0.14)),
            (cx - int(size * 0.13), cy),
        ]
        d.polygon(inner, fill=(*bg, 255))

    return img


def load_profile_icon(icon_spec: str, size: int = 48) -> Image.Image:
    """Resolve 'template:<name>' or a custom image file path into a rounded square RGBA icon."""
    spec = (icon_spec or "template:owl").strip()
    if spec.startswith("template:"):
        return render_template_icon(spec.split(":", 1)[1], size=size)
    p = Path(spec)
    if p.is_file():
        try:
            with Image.open(p) as im:
                cropped = ImageOps.fit(im.convert("RGBA"), (size, size), method=Image.Resampling.LANCZOS)
                mask = Image.new("L", (size, size), 0)
                md = ImageDraw.Draw(mask)
                md.rounded_rectangle([0, 0, size - 1, size - 1], radius=max(4, size // 5), fill=255)
                out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
                out.paste(cropped, (0, 0), mask)
                return out
        except Exception:
            pass
    return render_template_icon("owl", size=size)


def import_custom_icon(src_path: Path, profile_id: str) -> str:
    """Copy and normalize an imported graphic into ~/.owlmanager76/icons/<profile_id>.png."""
    if not src_path.is_file():
        raise FileNotFoundError(tr("Image not found: {src_path}", src_path=src_path))
    CUSTOM_ICONS_DIR.mkdir(parents=True, exist_ok=True)
    dst = CUSTOM_ICONS_DIR / f"{profile_id}.png"
    with Image.open(src_path) as im:
        fitted = ImageOps.fit(im.convert("RGBA"), (128, 128), method=Image.Resampling.LANCZOS)
        fitted.save(dst, format="PNG")
    return str(dst)
