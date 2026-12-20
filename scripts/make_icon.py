"""Generate multi-size OwlManager76 .ico (Fallout-inspired gold/slate owl emblem)."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT_PATH = Path(__file__).resolve().parent.parent / "assets" / "owlmanager76.ico"


def render_icon(size: int = 256) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Rounded dark slate background badge
    pad = int(size * 0.04)
    radius = int(size * 0.22)
    d.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(18, 24, 33, 255),
        outline=(240, 185, 58, 255),
        width=max(2, size // 28),
    )

    # Inner subtle vault-blue ring
    ring_pad = int(size * 0.13)
    d.ellipse(
        [ring_pad, ring_pad, size - ring_pad, size - ring_pad],
        fill=(25, 48, 79, 255),
        outline=(92, 165, 224, 255),
        width=max(1, size // 48),
    )

    # Stylized owl ear tufts + head silhouette
    cx = size // 2
    head_y = int(size * 0.38)
    head_r = int(size * 0.22)
    # Left & right ear tufts
    d.polygon(
        [
            (cx - int(head_r * 0.95), head_y - int(head_r * 0.25)),
            (cx - int(head_r * 1.05), head_y - int(head_r * 1.08)),
            (cx - int(head_r * 0.32), head_y - int(head_r * 0.65)),
        ],
        fill=(240, 185, 58, 255),
    )
    d.polygon(
        [
            (cx + int(head_r * 0.95), head_y - int(head_r * 0.25)),
            (cx + int(head_r * 1.05), head_y - int(head_r * 1.08)),
            (cx + int(head_r * 0.32), head_y - int(head_r * 0.65)),
        ],
        fill=(240, 185, 58, 255),
    )
    # Owl head circle
    d.ellipse(
        [cx - head_r, head_y - head_r, cx + head_r, head_y + head_r],
        fill=(240, 185, 58, 255),
    )

    # Eyes (goggle rings)
    eye_dx = int(head_r * 0.42)
    eye_y = head_y - int(head_r * 0.05)
    eye_r = max(3, int(head_r * 0.34))
    pupil_r = max(1, int(eye_r * 0.48))
    for sign in (-1, 1):
        ex = cx + sign * eye_dx
        d.ellipse([ex - eye_r, eye_y - eye_r, ex + eye_r, eye_y + eye_r], fill=(18, 24, 33, 255))
        d.ellipse([ex - pupil_r, eye_y - pupil_r, ex + pupil_r, eye_y + pupil_r], fill=(116, 212, 255, 255))

    # Beak
    d.polygon(
        [
            (cx - int(head_r * 0.16), head_y + int(head_r * 0.26)),
            (cx + int(head_r * 0.16), head_y + int(head_r * 0.26)),
            (cx, head_y + int(head_r * 0.62)),
        ],
        fill=(18, 24, 33, 255),
    )

    # Bold "76" badge across lower third
    font_size = int(size * 0.28)
    font = None
    for candidate in ("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            font = ImageFont.truetype(candidate, font_size)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()

    text = "76"
    bbox = d.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = cx - tw // 2 - bbox[0]
    ty = int(size * 0.64) - bbox[1]
    # Subtle drop shadow
    d.text((tx + 2, ty + 2), text, font=font, fill=(10, 14, 20, 220))
    d.text((tx, ty), text, font=font, fill=(247, 210, 92, 255))
    return img


def main() -> None:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    base = render_icon(256)
    base.save(OUT_PATH, format="ICO", sizes=[(s, s) for s in sizes])
    print(f"Wrote {OUT_PATH} ({OUT_PATH.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
