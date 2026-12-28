"""Small on-disk cache of Nexus Mods thumbnails for the mod browser (zero Qt)."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from urllib.parse import urlparse

from . import net
from .logger import emit
from .paths import get_cache_dir

MAX_THUMB_BYTES = 1_500_000  # Nexus thumbnails are ~20-150 KB; anything far larger is not a thumbnail
MAX_CACHED_THUMBS = 800
_SAFE_GAME = re.compile(r"[^a-z0-9]+")
_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
)


def thumb_cache_dir() -> Path:
    return get_cache_dir() / "thumbnails"


def _game_key(game: str) -> str:
    return _SAFE_GAME.sub("", (game or "fallout76").lower()) or "fallout76"


def is_allowed_thumb_url(url: str) -> bool:
    """Only https images from Nexus Mods hosts are fetched."""
    parts = urlparse(url or "")
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and (host == "nexusmods.com" or host.endswith(".nexusmods.com"))


def sniff_image_ext(data: bytes) -> str:
    """Return the image type of these bytes ("png", "jpg", "gif", "webp"), or "" when it is not an image."""
    for magic, ext in _MAGIC:
        if data.startswith(magic):
            return ext
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return ""


def _url_tag(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]


def cached_thumb(mod_id: int, game: str = "fallout76", url: str = "", cache_dir: Path | None = None) -> Path | None:
    """Return the cached thumbnail of a mod. With a url, only the image of that exact url counts."""
    base = cache_dir or thumb_cache_dir()
    if not base.is_dir():
        return None
    prefix = f"{_game_key(game)}_{int(mod_id)}_"
    if url:
        stem = f"{prefix}{_url_tag(url)}"
        for ext in ("jpg", "png", "webp", "gif"):
            cand = base / f"{stem}.{ext}"
            try:
                if cand.is_file():
                    return cand
            except OSError:
                continue
        return None
    try:
        hits = [p for p in base.glob(f"{prefix}*") if p.is_file() and not p.name.startswith(".")]
    except OSError:
        return None
    if not hits:
        return None
    return max(hits, key=lambda p: p.stat().st_mtime)


def fetch_thumb(mod_id: int, url: str, game: str = "fallout76", cache_dir: Path | None = None) -> Path | None:
    """Download a thumbnail into the cache (once per url) and return its path. Never raises for bad images."""
    if not url or not is_allowed_thumb_url(url):
        return None
    base = cache_dir or thumb_cache_dir()
    hit = cached_thumb(mod_id, game, url, base)
    if hit is not None:
        return hit
    resp = net.request(url, timeout=12.0, attempts=2, max_bytes=MAX_THUMB_BYTES)
    ext = sniff_image_ext(resp.body)
    if not ext:
        emit("DEBUG", f"Thumbnail for mod #{mod_id} is not an image; skipped.")
        return None
    base.mkdir(parents=True, exist_ok=True)
    prefix = f"{_game_key(game)}_{int(mod_id)}_"
    dst = base / f"{prefix}{_url_tag(url)}.{ext}"
    tmp = base / f".{dst.name}.{os.getpid()}.tmp"
    tmp.write_bytes(resp.body)
    os.replace(tmp, dst)
    # A newer image replaces the older one of the same mod
    for old in base.glob(f"{prefix}*"):
        if old != dst and old.is_file() and not old.name.startswith("."):
            try:
                old.unlink()
            except OSError:
                pass
    return dst


def prune_thumb_cache(max_files: int = MAX_CACHED_THUMBS, cache_dir: Path | None = None) -> int:
    """Delete the oldest thumbnails beyond max_files. Returns how many were removed."""
    base = cache_dir or thumb_cache_dir()
    if not base.is_dir():
        return 0
    try:
        files = sorted(
            (p for p in base.iterdir() if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return 0
    removed = 0
    for p in files[max_files:]:
        try:
            p.unlink()
            removed += 1
        except OSError:
            pass
    return removed
