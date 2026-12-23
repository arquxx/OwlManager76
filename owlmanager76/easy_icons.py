"""Supersampled anti-aliased graphical icon generator for OwlManager76 Easy Mode (pure Pillow)."""

from __future__ import annotations

import math
from functools import lru_cache
from PIL import Image, ImageDraw

from .theme import resolve_theme


def _hex(rgb_hex: str) -> tuple[int, int, int]:
    h = rgb_hex.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


# (badge_bg_hex, foreground_hex)
ICON_PALETTES: dict[str, tuple[str, str]] = {
    "home": ("#10B981", "#042F2E"),
    "mods": ("#3B82F6", "#EFF6FF"),
    "look": ("#F59E0B", "#1C1917"),
    "setup": ("#8B5CF6", "#F5F3FF"),
    "play": ("#10B981", "#042F2E"),
    "search": ("#06B6D4", "#083344"),
    "update": ("#14B8A6", "#042F2E"),
    "folder": ("#F59E0B", "#1C1917"),
    "palette": ("#EC4899", "#FDF2F8"),
    "user": ("#6366F1", "#EEF2FF"),
    "check": ("#10B981", "#042F2E"),
    "rocket": ("#F97316", "#FFF7ED"),
    "eye": ("#38BDF8", "#082F49"),
    "gamepad": ("#A855F7", "#FAF5FF"),
    "shield": ("#22C55E", "#052E16"),
    "film": ("#EF4444", "#FEF2F2"),
    "leaf": ("#10B981", "#052E16"),
    "spark": ("#EAB308", "#1C1917"),
    "sun": ("#FBBF24", "#1C1917"),
    "droplet": ("#F43F5E", "#FFF1F2"),
    "mouse": ("#64748B", "#F8FAFC"),
    "pipboy": ("#4ADE80", "#052E16"),
    "camera": ("#0EA5E9", "#F0F9FF"),
    "gear": ("#94A3B8", "#0F172A"),
    "star": ("#FBBF24", "#1C1917"),
    "monitor": ("#06B6D4", "#083344"),
    "order": ("#06B6D4", "#083344"),
}


@lru_cache(maxsize=128)
def render_easy_icon(name: str, size: int = 40, bare: bool = False) -> Image.Image:
    """Render a crisp 2x-supersampled icon badge (or bare glyph) as an RGBA Pillow Image."""
    key = (name or "mods").lower()
    bg_hex, fg_hex = ICON_PALETTES.get(key, ICON_PALETTES["mods"])
    bg = _hex(bg_hex)
    fg = _hex(fg_hex)

    s = max(64, size * 2)
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = cy = s // 2
    lw = max(4, s // 14)

    if not bare:
        pad = max(2, s // 20)
        d.rounded_rectangle([pad, pad, s - pad, s - pad], radius=int(s * 0.28), fill=(*bg, 255))
        # Subtle glossy top highlight
        d.rounded_rectangle(
            [pad + 2, pad + 2, s - pad - 2, int(s * 0.48)],
            radius=int(s * 0.24),
            fill=(255, 255, 255, 34),
        )
    else:
        fg = (*bg,)

    col = (*fg, 255)
    u = s * 0.28  # standard half-extent

    if key == "home":
        d.polygon([(cx, cy - u), (cx + u * 1.15, cy - u * 0.05), (cx - u * 1.15, cy - u * 0.05)], fill=col)
        d.rounded_rectangle([cx - u * 0.78, cy - u * 0.1, cx + u * 0.78, cy + u * 0.92], radius=int(s * 0.06), fill=col)
        d.rounded_rectangle([cx - u * 0.24, cy + u * 0.30, cx + u * 0.24, cy + u * 0.94], radius=int(s * 0.04), fill=(*bg, 255))
    elif key == "mods":
        # Stacked puzzle / package box
        d.polygon([(cx, cy - u), (cx + u, cy - u * 0.45), (cx, cy + u * 0.1), (cx - u, cy - u * 0.45)], fill=col)
        d.polygon([(cx - u, cy - u * 0.25), (cx - u * 0.08, cy + u * 0.25), (cx - u * 0.08, cy + u), (cx - u, cy + u * 0.45)], fill=col)
        d.polygon([(cx + u, cy - u * 0.25), (cx + u * 0.08, cy + u * 0.25), (cx + u * 0.08, cy + u), (cx + u, cy + u * 0.45)], fill=col)
    elif key == "look":
        # Sliders icon
        for row_i, knob_x in ((-0.55, -0.35), (0.0, 0.35), (0.55, -0.1)):
            ry = cy + u * row_i
            d.rounded_rectangle([cx - u * 0.95, ry - lw * 0.45, cx + u * 0.95, ry + lw * 0.45], radius=lw, fill=col)
            kx = cx + u * knob_x
            kr = lw * 1.15
            d.ellipse([kx - kr, ry - kr, kx + kr, ry + kr], fill=(*bg, 255), outline=col, width=max(3, lw // 2))
    elif key == "setup" or key == "gear":
        r_out = u * 0.95
        r_in = u * 0.68
        pts = []
        teeth = 8
        for i in range(teeth * 2):
            ang = math.radians(i * (360 / (teeth * 2)))
            r = r_out if i % 2 == 0 else r_in
            pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        d.polygon(pts, fill=col)
        hr = u * 0.34
        d.ellipse([cx - hr, cy - hr, cx + hr, cy + hr], fill=(*bg, 255))
    elif key == "play":
        d.polygon([(cx - u * 0.55, cy - u * 0.85), (cx + u * 0.92, cy), (cx - u * 0.55, cy + u * 0.85)], fill=col)
    elif key == "search":
        r = u * 0.62
        ox, oy = cx - u * 0.16, cy - u * 0.16
        d.ellipse([ox - r, oy - r, ox + r, oy + r], outline=col, width=int(lw * 1.2))
        d.line([(ox + r * 0.72, oy + r * 0.72), (cx + u * 0.92, cy + u * 0.92)], fill=col, width=int(lw * 1.3))
    elif key == "update":
        r = u * 0.82
        d.arc([cx - r, cy - r, cx + r, cy + r], start=35, end=310, fill=col, width=int(lw * 1.15))
        d.polygon([(cx + r * 0.48, cy - r * 1.05), (cx + r * 1.05, cy - r * 0.28), (cx + r * 0.18, cy - r * 0.25)], fill=col)
    elif key == "folder":
        d.rounded_rectangle([cx - u, cy - u * 0.72, cx - u * 0.12, cy - u * 0.2], radius=int(s * 0.05), fill=col)
        d.rounded_rectangle([cx - u, cy - u * 0.42, cx + u, cy + u * 0.82], radius=int(s * 0.09), fill=col)
    elif key == "palette":
        d.ellipse([cx - u * 0.95, cy - u * 0.88, cx + u * 0.95, cy + u * 0.88], fill=col)
        for dx, dy, dc in ((-0.4, -0.25, "#EF4444"), (0.0, -0.45, "#F59E0B"), (0.42, -0.18, "#3B82F6"), (0.28, 0.32, "#10B981")):
            dr = u * 0.19
            d.ellipse([cx + u * dx - dr, cy + u * dy - dr, cx + u * dx + dr, cy + u * dy + dr], fill=(*_hex(dc), 255))
        d.ellipse([cx - u * 0.48, cy + u * 0.18, cx - u * 0.12, cy + u * 0.54], fill=(*bg, 255))
    elif key == "check":
        d.line([(cx - u * 0.78, cy + u * 0.05), (cx - u * 0.2, cy + u * 0.65), (cx + u * 0.85, cy - u * 0.58)], fill=col, width=int(lw * 1.4), joint="curve")
    elif key == "rocket":
        d.polygon([(cx, cy - u * 1.05), (cx + u * 0.52, cy - u * 0.15), (cx + u * 0.42, cy + u * 0.65), (cx - u * 0.42, cy + u * 0.65), (cx - u * 0.52, cy - u * 0.15)], fill=col)
        d.polygon([(cx - u * 0.45, cy + u * 0.2), (cx - u * 0.92, cy + u * 0.82), (cx - u * 0.35, cy + u * 0.65)], fill=col)
        d.polygon([(cx + u * 0.45, cy + u * 0.2), (cx + u * 0.92, cy + u * 0.82), (cx + u * 0.35, cy + u * 0.65)], fill=col)
        d.ellipse([cx - u * 0.2, cy - u * 0.25, cx + u * 0.2, cy + u * 0.15], fill=(*bg, 255))
    elif key == "eye":
        d.arc([cx - u * 1.05, cy - u * 0.72, cx + u * 1.05, cy + u * 0.72], 195, 345, fill=col, width=int(lw * 1.15))
        d.arc([cx - u * 1.05, cy - u * 0.72, cx + u * 1.05, cy + u * 0.72], 15, 165, fill=col, width=int(lw * 1.15))
        d.ellipse([cx - u * 0.36, cy - u * 0.36, cx + u * 0.36, cy + u * 0.36], fill=col)
        d.ellipse([cx - u * 0.14, cy - u * 0.14, cx + u * 0.14, cy + u * 0.14], fill=(*bg, 255))
    elif key == "gamepad":
        d.rounded_rectangle([cx - u * 1.02, cy - u * 0.55, cx + u * 1.02, cy + u * 0.58], radius=int(u * 0.48), fill=col)
        d.line([(cx - u * 0.55, cy), (cx - u * 0.2, cy)], fill=(*bg, 255), width=int(lw * 0.9))
        d.line([(cx - u * 0.38, cy - u * 0.18), (cx - u * 0.38, cy + u * 0.18)], fill=(*bg, 255), width=int(lw * 0.9))
        d.ellipse([cx + u * 0.26, cy - u * 0.2, cx + u * 0.48, cy + u * 0.02], fill=(*bg, 255))
        d.ellipse([cx + u * 0.48, cy + u * 0.04, cx + u * 0.7, cy + u * 0.26], fill=(*bg, 255))
    elif key == "shield":
        d.polygon([
            (cx, cy - u * 0.98),
            (cx + u * 0.85, cy - u * 0.62),
            (cx + u * 0.72, cy + u * 0.22),
            (cx, cy + u * 1.02),
            (cx - u * 0.72, cy + u * 0.22),
            (cx - u * 0.85, cy - u * 0.62),
        ], fill=col)
        d.line([(cx - u * 0.3, cy + u * 0.02), (cx - u * 0.06, cy + u * 0.28), (cx + u * 0.35, cy - u * 0.22)], fill=(*bg, 255), width=int(lw * 1.1))
    elif key == "film":
        d.rounded_rectangle([cx - u * 0.95, cy - u * 0.68, cx + u * 0.95, cy + u * 0.68], radius=int(s * 0.06), outline=col, width=int(lw * 1.1))
        d.polygon([(cx - u * 0.2, cy - u * 0.32), (cx + u * 0.36, cy), (cx - u * 0.2, cy + u * 0.32)], fill=col)
    elif key == "leaf":
        d.polygon([(cx, cy - u * 0.95), (cx + u * 0.82, cy - u * 0.1), (cx + u * 0.22, cy + u * 0.78), (cx - u * 0.62, cy + u * 0.65), (cx - u * 0.78, cy - u * 0.22)], fill=col)
        d.line([(cx - u * 0.52, cy + u * 0.68), (cx + u * 0.25, cy - u * 0.22)], fill=(*bg, 255), width=int(lw * 0.8))
    elif key == "spark" or key == "star":
        r_out = u * 0.98
        r_in = u * 0.42
        pts = []
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            r = r_out if i % 2 == 0 else r_in
            pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        d.polygon(pts, fill=col)
    elif key == "sun":
        sr = u * 0.46
        d.ellipse([cx - sr, cy - sr, cx + sr, cy + sr], fill=col)
        for i in range(8):
            ang = math.radians(i * 45)
            d.line([
                (cx + u * 0.66 * math.cos(ang), cy + u * 0.66 * math.sin(ang)),
                (cx + u * 0.96 * math.cos(ang), cy + u * 0.96 * math.sin(ang)),
            ], fill=col, width=int(lw * 0.95))
    elif key == "droplet":
        d.polygon([(cx, cy - u * 0.96), (cx + u * 0.68, cy + u * 0.08), (cx - u * 0.68, cy + u * 0.08)], fill=col)
        d.ellipse([cx - u * 0.68, cy - u * 0.28, cx + u * 0.68, cy + u * 0.96], fill=col)
    elif key == "mouse":
        d.rounded_rectangle([cx - u * 0.58, cy - u * 0.92, cx + u * 0.58, cy + u * 0.92], radius=int(u * 0.56), outline=col, width=int(lw * 1.1))
        d.line([(cx, cy - u * 0.55), (cx, cy - u * 0.1)], fill=col, width=int(lw * 1.1))
    elif key == "pipboy":
        d.rounded_rectangle([cx - u * 0.92, cy - u * 0.68, cx + u * 0.92, cy + u * 0.68], radius=int(s * 0.09), outline=col, width=int(lw * 1.1))
        d.line([(cx - u * 0.55, cy - u * 0.2), (cx + u * 0.55, cy - u * 0.2)], fill=col, width=int(lw * 0.8))
        d.line([(cx - u * 0.55, cy + u * 0.18), (cx + u * 0.25, cy + u * 0.18)], fill=col, width=int(lw * 0.8))
    elif key == "camera":
        d.rounded_rectangle([cx - u * 0.95, cy - u * 0.52, cx + u * 0.95, cy + u * 0.72], radius=int(s * 0.08), fill=col)
        d.rounded_rectangle([cx - u * 0.36, cy - u * 0.82, cx + u * 0.36, cy - u * 0.4], radius=int(s * 0.05), fill=col)
        d.ellipse([cx - u * 0.38, cy - u * 0.26, cx + u * 0.38, cy + u * 0.5], fill=(*bg, 255))
    elif key == "monitor":
        d.rounded_rectangle([cx - u * 0.94, cy - u * 0.78, cx + u * 0.94, cy + u * 0.48], radius=int(s * 0.09), outline=col, width=int(lw * 1.15))
        d.line([(cx, cy + u * 0.48), (cx, cy + u * 0.84)], fill=col, width=int(lw * 1.15))
        d.line([(cx - u * 0.46, cy + u * 0.86), (cx + u * 0.46, cy + u * 0.86)], fill=col, width=int(lw * 1.15))
    elif key == "order":
        for row_i, checked in ((-0.58, True), (0.0, True), (0.58, False)):
            ry = cy + u * row_i
            bx0, by0, bx1, by1 = cx - u * 0.92, ry - u * 0.18, cx - u * 0.54, ry + u * 0.18
            if checked:
                d.rounded_rectangle([bx0, by0, bx1, by1], radius=int(s * 0.04), fill=col)
            else:
                d.rounded_rectangle([bx0, by0, bx1, by1], radius=int(s * 0.04), outline=col, width=max(3, lw // 2))
            d.rounded_rectangle([cx - u * 0.34, ry - lw * 0.45, cx + u * 0.92, ry + lw * 0.45], radius=lw, fill=col)
    else:  # user
        d.ellipse([cx - u * 0.42, cy - u * 0.85, cx + u * 0.42, cy - u * 0.02], fill=col)
        d.pieslice([cx - u * 0.88, cy + u * 0.08, cx + u * 0.88, cy + u * 1.4], 180, 360, fill=col)

    return img.resize((size, size), resample=Image.Resampling.LANCZOS)


def category_icon_key(category: str) -> str:
    low = (category or "").lower()
    if any(k in low for k in ("visual", "texture", "graphic", "lighting", "enb", "reshade")):
        return "eye"
    if any(k in low for k in ("interface", "hud", "ui", "pip", "map", "menu")):
        return "pipboy"
    if any(k in low for k in ("audio", "sound", "music", "radio", "voice")):
        return "spark"
    if any(k in low for k in ("gameplay", "overhaul", "quest", "camp", "building")):
        return "gamepad"
    if any(k in low for k in ("weapon", "armor", "clothing", "outfit", "power")):
        return "shield"
    if any(k in low for k in ("util", "tool", "modder", "patch", "fix")):
        return "gear"
    if any(k in low for k in ("perf", "fps", "optim")):
        return "rocket"
    return "mods"


@lru_cache(maxsize=32)
def render_theme_swatch(mode: str, size: int = 36) -> Image.Image:
    """Render a mini rounded swatch showing a theme's real background, card, and accent colors."""
    pal = resolve_theme(mode)
    s = max(64, size * 2)
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = 4
    d.rounded_rectangle([pad, pad, s - pad, s - pad], radius=int(s * 0.24), fill=(*_hex(pal.bg), 255), outline=(*_hex(pal.accent), 255), width=max(4, s // 16))
    d.rounded_rectangle([int(s * 0.16), int(s * 0.22), int(s * 0.84), int(s * 0.56)], radius=int(s * 0.1), fill=(*_hex(pal.card_bg), 255))
    d.rounded_rectangle([int(s * 0.16), int(s * 0.64), int(s * 0.62), int(s * 0.80)], radius=int(s * 0.08), fill=(*_hex(pal.accent), 255))
    return img.resize((size, size), resample=Image.Resampling.LANCZOS)
