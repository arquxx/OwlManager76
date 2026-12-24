"""X3DAudio HRTF (by kosumosu, GPLv3): 3D sound for stereo headphones. Players download it themselves.

The add-on is x3daudio1_7.dll and a folder named hrtf, both next to Fallout76.exe. The app puts them there
and takes them out again. It doesn't ship them.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .archive_extract import (
    HRTF_DLL,
    HRTF_FOLDER,
    InstallResult,
    _backup_existing_file,
    _unique_backup_stamp,
    _write_backup_manifest,
    inspect_mod_archive,
    install_mod_archive_detailed,
    is_64bit_dll,
)
from .game_guard import ensure_game_closed
from .i18n import tr
from .logger import emit

# The build a Fallout 76 player confirmed in May 2026. The copy on Nexus Mods (mod 109) is from 2018.
HRTF_PAGE = "https://github.com/ThreeDeeJay/x3daudio1_7_hrtf/releases"


@dataclass(frozen=True)
class HrtfStatus:
    dll: bool
    data_files: int
    fits: bool  # a 64-bit DLL, the only kind the game can load

    @property
    def working(self) -> bool:
        return self.dll and self.fits and self.data_files > 0


def hrtf_status(game_data_dir: Path) -> HrtfStatus:
    dll = game_data_dir.parent / HRTF_DLL
    folder = game_data_dir.parent / HRTF_FOLDER
    count = sum(1 for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else 0
    return HrtfStatus(dll.is_file(), count, dll.is_file() and is_64bit_dll(dll))


def install_hrtf(archive: Path, game_data_dir: Path) -> InstallResult:
    """Install only the DLL and its hrtf folder from an archive, backing up what they replace."""
    plan = inspect_mod_archive(archive, game_data_dir)
    found = [e for e in plan.entries if e.target_kind == "dll" and e.target_rel.split("/")[0] in (HRTF_DLL, HRTF_FOLDER)]
    dll = next((e for e in found if e.target_rel == HRTF_DLL), None)
    if dll is None:
        reason = next((w for w in plan.warnings if HRTF_DLL in w), "")
        raise RuntimeError(reason or tr("{file} has no {name} inside. Pick the file from the download page.", file=archive.name, name=HRTF_DLL))
    chosen = {e.rel_path for e in found if e.variant_group == dll.variant_group}
    if len(chosen) < 2:
        raise RuntimeError(tr("{file} has no hrtf folder inside, and the sound needs it. Pick the file from the download page.", file=archive.name))
    return install_mod_archive_detailed(archive, game_data_dir, selected_rel_paths=chosen)


def remove_hrtf(game_data_dir: Path) -> InstallResult:
    """Move the DLL and the hrtf folder into a backup."""
    ensure_game_closed(tr("Remove 3D sound"))
    root = game_data_dir.parent
    folder = root / HRTF_FOLDER
    files = [p for p in (root / HRTF_DLL, *(sorted(folder.rglob("*")) if folder.is_dir() else ())) if p.is_file()]
    stamp = _unique_backup_stamp(root)
    result = InstallResult()
    for path in files:
        _backup_existing_file(path, root, stamp, result)
    _write_backup_manifest(root, stamp, "remove_hrtf", "backup_and_replace", result)
    for path in files:
        path.unlink()
    if folder.is_dir():
        for sub in sorted((p for p in folder.rglob("*") if p.is_dir()), reverse=True):
            sub.rmdir()
        folder.rmdir()
    emit("OK", f"Removed X3DAudio HRTF: {len(files)} file(s), backup {stamp}")
    return result
