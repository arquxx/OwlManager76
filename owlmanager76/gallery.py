"""Fallout 76 in-game Photo Mode gallery discovery, scanning, and thumbnail caching."""

from __future__ import annotations

import hashlib
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from .config import detect_my_games_dir
from .linux_vulkan import STEAM_APP_ID, STEAM_PTS_APP_ID

IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp"})


@dataclass(frozen=True)
class PhotoEntry:
    path: Path
    name: str
    folder: str
    size_bytes: int
    mtime: float
    width: int = 0
    height: int = 0


def discover_photo_dirs(game_data_dir: Path | None = None) -> list[Path]:
    """Discover Fallout 76 Photo Mode folders across Windows, OneDrive, and Linux Proton."""
    candidates: list[Path] = []
    mg = detect_my_games_dir()
    candidates.append(mg / "Photos")

    if sys.platform == "win32":
        for env_name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            od = os.getenv(env_name, "").strip()
            if od:
                candidates.append(Path(od) / "Documents" / "My Games" / "Fallout 76" / "Photos")
        candidates.append(Path.home() / "Documents" / "My Games" / "Fallout 76" / "Photos")

    if game_data_dir is not None:
        try:
            # .../steamapps/common/Fallout76/Data -> parents[2] == .../steamapps
            steamapps = game_data_dir.parents[2]
            for app_id in (STEAM_APP_ID, STEAM_PTS_APP_ID):
                candidates.append(
                    steamapps
                    / "compatdata"
                    / app_id
                    / "pfx"
                    / "drive_c"
                    / "users"
                    / "steamuser"
                    / "Documents"
                    / "My Games"
                    / "Fallout 76"
                    / "Photos"
                )
        except IndexError:
            pass

    found: list[Path] = []
    seen: set[str] = set()
    for base in candidates:
        if not base.is_dir():
            continue
        key = os.path.normcase(os.path.normpath(str(base)))
        if key not in seen:
            seen.add(key)
            found.append(base)
        try:
            for sub in sorted(base.iterdir(), key=lambda p: p.name.lower()):
                if sub.is_dir():
                    skey = os.path.normcase(os.path.normpath(str(sub)))
                    if skey not in seen:
                        seen.add(skey)
                        found.append(sub)
        except OSError:
            pass
    return found


def scan_gallery_photos(dirs: list[Path]) -> list[PhotoEntry]:
    """Scan photo directories, skipping *-thumbnail.png duplicates when the full image exists."""
    entries: list[PhotoEntry] = []
    seen: set[str] = set()
    for d in dirs:
        if not d.is_dir():
            continue
        try:
            files = sorted(d.rglob("*"))
        except OSError:
            continue
        file_names = {f.name.lower() for f in files if f.is_file()}
        for f in files:
            if not f.is_file() or f.suffix.lower() not in IMAGE_EXTENSIONS:
                continue
            low = f.name.lower()
            if "-thumbnail." in low:
                full_name = low.replace("-thumbnail.", ".")
                if full_name in file_names:
                    continue
            key = os.path.normcase(os.path.normpath(str(f)))
            if key in seen:
                continue
            seen.add(key)
            try:
                st = f.stat()
            except OSError:
                continue
            entries.append(
                PhotoEntry(
                    path=f,
                    name=f.name,
                    folder=f.parent.name,
                    size_bytes=st.st_size,
                    mtime=st.st_mtime,
                )
            )
    entries.sort(key=lambda e: e.mtime, reverse=True)
    return entries


def get_or_create_thumbnail(
    photo: PhotoEntry,
    cache_dir: Path,
    max_size: tuple[int, int] = (320, 180),
) -> Path:
    """Create or reuse a cached JPEG thumbnail using Pillow (safe to call off-thread)."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(
        f"{photo.path}|{photo.mtime}|{photo.size_bytes}|{max_size[0]}x{max_size[1]}".encode("utf-8")
    ).hexdigest()[:24]
    thumb_path = cache_dir / f"{digest}.jpg"
    if thumb_path.is_file():
        return thumb_path

    from PIL import Image, ImageOps

    with Image.open(photo.path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail(max_size, Image.Resampling.LANCZOS)
        tmp = thumb_path.with_suffix(".jpg.tmp")
        img.save(tmp, format="JPEG", quality=84, optimize=True)
        os.replace(tmp, thumb_path)
    return thumb_path
