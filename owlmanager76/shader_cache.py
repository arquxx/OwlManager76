"""Find and clear the shader caches of Windows, NVIDIA and AMD.

Only the fixed folders below are touched. They hold compiled shaders that the driver and Windows
build again when a game needs them. The folder lists follow these sources:
https://support.gaijin.net/hc/en-us/articles/30268449678994-How-to-clear-NVIDIA-and-DirectX-cache
https://github.com/MoscaDotTo/Winapp2
https://usekudu.com/cleaners/amd
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .game_guard import ensure_game_closed
from .logger import emit

SOURCE_URL = "https://support.gaijin.net/hc/en-us/articles/30268449678994-How-to-clear-NVIDIA-and-DirectX-cache"

# "Local" and "LocalLow" are the two folders inside the user's AppData.
_FOLDERS: dict[str, tuple[str, ...]] = {
    "DirectX": ("Local/D3DSCache",),
    "NVIDIA": (
        "Local/NVIDIA/DXCache",
        "Local/NVIDIA/GLCache",
        "LocalLow/NVIDIA/DXCache",
        "LocalLow/NVIDIA/PerDriverVersion/DXCache",
    ),
    "AMD": (
        "Local/AMD/DxCache",
        "Local/AMD/DxcCache",
        "Local/AMD/Dx9Cache",
        "Local/AMD/GLCache",
        "Local/AMD/OglCache",
        "Local/AMD/VkCache",
        "LocalLow/AMD/DxCache",
    ),
}

_REPARSE_POINT = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT: links and junctions


@dataclass
class CacheInfo:
    name: str
    folders: list[Path] = field(default_factory=list)
    files: int = 0
    size: int = 0


@dataclass
class PurgeResult:
    files: int = 0
    size: int = 0
    in_use: int = 0  # files another program holds open


def _app_data() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    return Path(local).parent if local else Path.home() / "AppData"


def _is_link(path: str | Path) -> bool:
    info = os.lstat(path)
    return os.path.islink(path) or bool(getattr(info, "st_file_attributes", 0) & _REPARSE_POINT)


def _walk(folder: Path):
    """Yield (path, is_folder), deepest first. Links are left alone, so nothing outside is reached."""
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for entry in entries:
        try:
            if _is_link(entry.path):
                continue
            is_dir = entry.is_dir(follow_symlinks=False)
        except OSError:
            continue
        if is_dir:
            yield from _walk(Path(entry.path))
        yield Path(entry.path), is_dir


def find_caches(app_data: Path | None = None) -> list[CacheInfo]:
    """The caches on this computer with their size. Caches without files are left out."""
    if app_data is None:
        if sys.platform != "win32":
            return []
        app_data = _app_data()
    found: list[CacheInfo] = []
    for name, folders in _FOLDERS.items():
        info = CacheInfo(name)
        for rel in folders:
            folder = app_data / rel
            if not folder.is_dir() or _is_link(folder):
                continue
            info.folders.append(folder)
            for path, is_dir in _walk(folder):
                if not is_dir:
                    try:
                        info.size += path.lstat().st_size
                        info.files += 1
                    except OSError:
                        pass
        if info.files:
            found.append(info)
    return found


def clear_caches(caches: list[CacheInfo]) -> PurgeResult:
    """Delete the contents of the given caches and keep the folders themselves."""
    ensure_game_closed()
    result = PurgeResult()
    for cache in caches:
        for folder in cache.folders:
            for path, is_dir in _walk(folder):
                try:
                    if is_dir:
                        path.rmdir()
                        continue
                    size = path.lstat().st_size
                    path.unlink()
                except OSError:
                    result.in_use += not is_dir
                    continue
                result.files += 1
                result.size += size
        emit("INFO", f"Shader cache cleared: {cache.name}")
    emit("OK", f"Shader caches: {result.files} files, {result.size} bytes removed, {result.in_use} in use")
    return result
