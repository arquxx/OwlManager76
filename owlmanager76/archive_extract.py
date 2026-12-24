"""Smart Fallout 76 mod archive installer focused on clean extraction, config copying, and backups.

Handles:
- .ba2 archives -> Data/ (atomic replace + pre-overwrite backup)
- .strings / .dlstrings / .ilstrings -> Data/Strings/
- Nested Data/Data/ collapse & wrapper folder peeling
- Companion folder grouping (Strings/, Interface/, configs stay with their parent variant)
- Mod config files (.json/.jsonc/.ini/.toml/.cfg/.xml/.yaml/.yml + config .txt under Data/)
  with safe conflict policies ("keep_existing" saving .new sidecar vs "backup_and_replace")
- .dll plugins -> game root (parent of Data/)
- Collision-safe unique backup snapshots (_OwlManager76_Backups/<stamp>[_N]/ + _backup_manifest.json)
- Zip-slip, symlink, file-count, and decompression-bomb guards (zip + 7z l -slt)
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .game_guard import ensure_game_closed
from .i18n import tr
from .logger import emit, emit_exception
from .paths import safe_temp_dir
from .text_encoding import decode_text

MAX_ARCHIVE_FILES = 5000
MAX_EXTRACTED_BYTES = 4 * 1024 * 1024 * 1024  # 4 GiB
_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")

STRINGS_EXTS = {".strings", ".dlstrings", ".ilstrings"}
DLL_EXTS = {".dll"}
CONFIG_EXTS = {".json", ".jsonc", ".ini", ".toml", ".cfg", ".xml", ".yaml", ".yml"}
DOC_EXTS = {".md", ".pdf", ".url", ".rtf"}
DOC_BASENAME_PREFIXES = (
    "readme", "changelog", "changes", "license", "licence",
    "credits", "install", "instructions", "history", "notes",
)
JUNK_BASENAMES = {".ds_store", "thumbs.db", "desktop.ini"}
WRAPPER_GAME_DIRS = {"fallout76", "fallout 76", "content"}
BACKUP_MANIFEST_NAME = "_backup_manifest.json"
BACKUP_ROOT_NAME = "_OwlManager76_Backups"

PROTECTED_GAME_INIS = {
    "fallout76.ini",
    "fallout76custom.ini",
    "fallout76prefs.ini",
    "project76.ini",
    "project76custom.ini",
    "project76prefs.ini",
    "low.ini",
    "medium.ini",
    "high.ini",
    "ultra.ini",
}
UNPACKED_RESOURCE_FOLDERS = {
    "meshes", "materials", "textures", "effects", "sound", "music",
    "interface", "programs", "vis", "scripts", "misc", "shadersfx",
    "lodsettings", "video",
}
TOP_LEVEL_DATA_SUBFOLDERS = UNPACKED_RESOURCE_FOLDERS | {
    "strings", "hudmodloader", "mcm", "plugins", "f4se",
    "xscal", "addresslibrary",
}
GENERIC_CONFIG_SUBFOLDERS = {"config", "configs", "settings"}
MOD_DATA_SUBFOLDERS = TOP_LEVEL_DATA_SUBFOLDERS | GENERIC_CONFIG_SUBFOLDERS
# X3DAudio HRTF: the game loads this DLL from its own folder, and the DLL reads the hrtf folder beside it.
HRTF_DLL = "x3daudio1_7.dll"
HRTF_FOLDER = "hrtf"
ROOT_PROXY_DLLS = {
    "dxgi.dll", "d3d11.dll", "d3d12.dll", "d3d9.dll", "dinput8.dll",
    "version.dll", "winmm.dll", "bink2w64.dll", "xinput1_3.dll", "xinput1_4.dll",
    "vcruntime140.dll", "msvcp140.dll", HRTF_DLL,
}
ROOT_GAME_CONFIGS = {"xscal.ini", "dxvk.conf", "reshade.ini"}
CONFIG_POLICIES = ("backup_and_replace", "keep_existing")


@dataclass
class ArchiveEntry:
    rel_path: str
    target_kind: str  # "ba2" | "strings" | "dll" | "xscal_plugin" | "config_data" | "config_root" | "data_folder"
    target_rel: str   # relative to game_data_dir (or game_root for "dll" / "config_root")
    variant_group: str
    size_bytes: int = 0
    exists_on_disk: bool = False
    is_config: bool = False


@dataclass
class XScalPluginInfo:
    name: str
    rel_path: str
    path: Path
    enabled: bool
    has_sig: bool
    config_files: list[str] = field(default_factory=list)
    size_bytes: int = 0


@dataclass
class XScalStatus:
    core_installed: bool
    has_dxgi_dll: bool
    has_xscal_ini: bool
    plugins_dir: Path
    address_library_files: list[str] = field(default_factory=list)
    plugins: list[XScalPluginInfo] = field(default_factory=list)
    misplaced_dlls: list[Path] = field(default_factory=list)


@dataclass
class ArchivePlan:
    archive_path: Path
    entries: list[ArchiveEntry] = field(default_factory=list)
    variants: list[str] = field(default_factory=list)
    needs_choice: bool = False
    warnings: list[str] = field(default_factory=list)
    recommended_rel_paths: set[str] = field(default_factory=set)
    existing_config_conflicts: list[str] = field(default_factory=list)
    duplicate_targets: list[str] = field(default_factory=list)


@dataclass
class InstallResult:
    installed_ba2s: list[str] = field(default_factory=list)
    installed_strings: list[str] = field(default_factory=list)
    installed_dlls: list[str] = field(default_factory=list)
    installed_xscal_plugins: list[str] = field(default_factory=list)
    installed_configs: list[str] = field(default_factory=list)
    installed_data_files: list[str] = field(default_factory=list)
    backed_up_files: list[str] = field(default_factory=list)
    kept_existing_configs: list[str] = field(default_factory=list)
    sidecar_configs: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    backup_stamp: str = ""
    backup_dir: str = ""

    @property
    def all_installed(self) -> list[str]:
        return (
            self.installed_ba2s
            + self.installed_strings
            + self.installed_dlls
            + self.installed_xscal_plugins
            + self.installed_configs
            + self.installed_data_files
        )


def _is_doc_txt(filename: str) -> bool:
    stem = Path(filename).stem.lower()
    return any(stem == p or stem.startswith(f"{p}_") or stem.startswith(f"{p}-") or stem.startswith(f"{p} ") for p in DOC_BASENAME_PREFIXES)


def _unique_backup_stamp(game_root: Path) -> str:
    """Return a collision-safe snapshot directory name under _OwlManager76_Backups/."""
    base = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    bak_root = game_root / BACKUP_ROOT_NAME
    if not (bak_root / base).exists():
        return base
    counter = 2
    while (bak_root / f"{base}_{counter}").exists():
        counter += 1
    return f"{base}_{counter}"


def _atomic_copy(src: Path, dst: Path) -> None:
    """Copy src to dst atomically (clearing read-only flag on dst if needed)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_dst = dst.with_name(f".{dst.name}.owl_tmp")
    try:
        shutil.copy2(src, tmp_dst)
        if dst.is_file():
            try:
                mode = dst.stat().st_mode
                if not (mode & stat.S_IWRITE):
                    os.chmod(dst, mode | stat.S_IWRITE)
            except OSError:
                pass
        os.replace(tmp_dst, dst)
    except Exception:
        try:
            if tmp_dst.exists():
                tmp_dst.unlink()
        except OSError:
            pass
        raise


def _find_subdir_ci(parent: Path, target: str) -> Path | None:
    """Case-insensitive direct child directory lookup (safe for Linux/Steam Deck)."""
    if not parent.is_dir():
        return None
    t_low = target.lower()
    try:
        for child in parent.iterdir():
            if child.is_dir() and child.name.lower() == t_low:
                return child
    except OSError:
        return None
    return None


def _find_file_ci(parent: Path, target: str) -> Path | None:
    """Case-insensitive direct child file lookup."""
    if not parent.is_dir():
        return None
    t_low = target.lower()
    try:
        for child in parent.iterdir():
            if child.is_file() and child.name.lower() == t_low:
                return child
    except OSError:
        return None
    return None


def resolve_xscal_dirs(game_data_dir: Path) -> tuple[Path, Path, Path]:
    """Return (xscal_dir, plugins_dir, addr_lib_dir), reusing existing case-matched dirs on disk."""
    xscal_dir = _find_subdir_ci(game_data_dir, "xscal") or (game_data_dir / "XSCAL")
    plugins_dir = _find_subdir_ci(xscal_dir, "plugins") or (xscal_dir / "Plugins")
    addr_lib_dir = _find_subdir_ci(xscal_dir, "addresslibrary") or (xscal_dir / "AddressLibrary")
    return xscal_dir, plugins_dir, addr_lib_dir


def has_xscal_installed(game_data_dir: Path) -> bool:
    """Return True if xScal core (dxgi.dll + xscal.ini or Data/XSCAL/) is present."""
    game_root = game_data_dir.parent
    has_dxgi = _find_file_ci(game_root, "dxgi.dll") is not None
    has_ini = _find_file_ci(game_root, "xscal.ini") is not None
    has_dir = _find_subdir_ci(game_data_dir, "xscal") is not None
    return has_dxgi and (has_ini or has_dir)


def _normalize_xscal_subpath(parts: list[str]) -> list[str]:
    out: list[str] = []
    for idx, seg in enumerate(parts):
        low = seg.lower()
        if idx == 0 and low == "xscal":
            out.append("XSCAL")
        elif idx == 1 and low == "plugins":
            out.append("Plugins")
        elif idx == 1 and low == "addresslibrary":
            out.append("AddressLibrary")
        else:
            out.append(seg)
    return out


def detect_xscal_status(game_data_dir: Path) -> XScalStatus:
    """Inspect game_root and Data/ for xScal core, Address Library, plugins, and misplaced DLLs."""
    game_root = game_data_dir.parent
    has_dxgi = _find_file_ci(game_root, "dxgi.dll") is not None
    has_ini = _find_file_ci(game_root, "xscal.ini") is not None
    xscal_dir, plugins_dir, addr_lib_dir = resolve_xscal_dirs(game_data_dir)
    core_installed = has_dxgi and (has_ini or xscal_dir.is_dir())

    addr_files: list[str] = []
    if addr_lib_dir.is_dir():
        try:
            addr_files = sorted(
                (p.name for p in addr_lib_dir.iterdir() if p.is_file()),
                key=str.lower,
            )
        except OSError:
            addr_files = []

    plugins: list[XScalPluginInfo] = []
    if plugins_dir.is_dir():
        all_files = sorted(
            (p for p in plugins_dir.rglob("*") if p.is_file()),
            key=lambda p: p.as_posix().lower(),
        )
        by_dir_lower: dict[tuple[Path, str], Path] = {(p.parent, p.name.lower()): p for p in all_files}
        for p in all_files:
            low_name = p.name.lower()
            if low_name.endswith(".dll"):
                enabled = True
                canon_name = p.name
            elif low_name.endswith(".dll.disabled"):
                enabled = False
                canon_name = p.name[: -len(".disabled")]
            else:
                continue
            stem_low = canon_name[: -len(".dll")].lower()
            has_sig = (p.parent, f"{canon_name.lower()}.sig") in by_dir_lower or (
                p.parent,
                f"{p.name.lower()}.sig",
            ) in by_dir_lower
            cfgs: list[str] = []
            for sib in all_files:
                if sib.suffix.lower() not in CONFIG_EXTS:
                    continue
                if sib.parent == p.parent and sib.stem.lower() == stem_low:
                    cfgs.append(sib.name)
                elif sib.parent.parent == p.parent and sib.parent.name.lower() == stem_low:
                    cfgs.append(f"{sib.parent.name}/{sib.name}")
            rel_str = p.relative_to(plugins_dir).as_posix()
            try:
                sz = p.stat().st_size
            except OSError:
                sz = 0
            plugins.append(
                XScalPluginInfo(
                    name=canon_name,
                    rel_path=rel_str,
                    path=p,
                    enabled=enabled,
                    has_sig=has_sig,
                    config_files=sorted(cfgs, key=str.lower),
                    size_bytes=sz,
                )
            )

    misplaced: list[Path] = []
    data_plugins_dir = _find_subdir_ci(game_data_dir, "plugins")
    if data_plugins_dir and data_plugins_dir.is_dir():
        try:
            for p in sorted(data_plugins_dir.iterdir(), key=lambda x: x.name.lower()):
                if p.is_file() and p.suffix.lower() == ".dll" and p.name.lower() not in ROOT_PROXY_DLLS:
                    misplaced.append(p)
        except OSError:
            pass
    if game_data_dir.is_dir():
        try:
            for p in sorted(game_data_dir.iterdir(), key=lambda x: x.name.lower()):
                if p.is_file() and p.suffix.lower() == ".dll" and p.name.lower() not in ROOT_PROXY_DLLS:
                    misplaced.append(p)
        except OSError:
            pass

    return XScalStatus(
        core_installed=core_installed,
        has_dxgi_dll=has_dxgi,
        has_xscal_ini=has_ini,
        plugins_dir=plugins_dir,
        address_library_files=addr_files,
        plugins=plugins,
        misplaced_dlls=misplaced,
    )


def toggle_xscal_plugin(plugin_path: Path, enabled: bool) -> Path:
    """Atomically enable (.dll) or disable (.dll.disabled) an xScal plugin file."""
    if not plugin_path.is_file():
        raise FileNotFoundError(tr("xScal plugin not found: {plugin_path}", plugin_path=plugin_path))
    low = plugin_path.name.lower()
    if enabled:
        if low.endswith(".dll"):
            return plugin_path
        if not low.endswith(".dll.disabled"):
            raise ValueError(tr("Not an xScal plugin file: {name}", name=plugin_path.name))
        target = plugin_path.with_name(plugin_path.name[: -len(".disabled")])
    else:
        if low.endswith(".dll.disabled"):
            return plugin_path
        if not low.endswith(".dll"):
            raise ValueError(tr("Not an xScal plugin file: {name}", name=plugin_path.name))
        target = plugin_path.with_name(f"{plugin_path.name}.disabled")
    ensure_game_closed()
    os.replace(plugin_path, target)
    emit("INFO", f"xScal plugin {'enabled' if enabled else 'disabled'}: {plugin_path.name} -> {target.name}")
    return target


def relocate_misplaced_xscal_dlls(game_data_dir: Path) -> list[str]:
    """Move misplaced .dll plugins (plus sibling .dll.sig and matching configs) into Data/XSCAL/Plugins/."""
    status = detect_xscal_status(game_data_dir)
    if not status.misplaced_dlls:
        return []
    ensure_game_closed()
    game_root = game_data_dir.parent
    _, plugins_dir, _ = resolve_xscal_dirs(game_data_dir)
    plugins_dir.mkdir(parents=True, exist_ok=True)
    stamp = _unique_backup_stamp(game_root)
    backup_res = InstallResult()
    moved: list[str] = []

    for dll_path in status.misplaced_dlls:
        if not dll_path.is_file():
            continue
        stem_low = dll_path.stem.lower()
        candidates = [dll_path]
        try:
            for sib in sorted(dll_path.parent.iterdir(), key=lambda x: x.name.lower()):
                if not sib.is_file() or sib == dll_path:
                    continue
                s_low = sib.name.lower()
                if s_low == f"{dll_path.name.lower()}.sig":
                    candidates.append(sib)
                elif sib.suffix.lower() in CONFIG_EXTS and sib.stem.lower() == stem_low:
                    candidates.append(sib)
        except OSError:
            pass
        for src in candidates:
            dst = plugins_dir / src.name
            if dst.is_file():
                _backup_existing_file(dst, game_root, stamp, backup_res)
            _atomic_copy(src, dst)
            try:
                src.unlink()
            except OSError as exc:
                emit("WARN", f"Moved copy to {dst} but could not remove {src}: {exc}")
            moved.append(src.name)
            emit("INFO", f"Relocated misplaced xScal file: {src} -> {dst}")

    _write_backup_manifest(game_root, stamp, "relocate_misplaced_xscal", "backup_and_replace", backup_res)
    return moved


def _resolve_target_path(target_kind: str, target_rel: str, game_data_dir: Path, game_root: Path) -> Path:
    parts = [p for p in target_rel.replace("\\", "/").split("/") if p]
    if target_kind in ("dll", "config_root"):
        return game_root / Path(*parts)
    if parts and parts[0].lower() == "xscal":
        xscal_dir, plugins_dir, addr_lib_dir = resolve_xscal_dirs(game_data_dir)
        if len(parts) >= 2 and parts[1].lower() == "plugins":
            return plugins_dir.joinpath(*parts[2:]) if len(parts) > 2 else plugins_dir
        if len(parts) >= 2 and parts[1].lower() == "addresslibrary":
            return addr_lib_dir.joinpath(*parts[2:]) if len(parts) > 2 else addr_lib_dir
        return xscal_dir.joinpath(*parts[1:]) if len(parts) > 1 else xscal_dir
    return game_data_dir / Path(*parts)


def _display_target_key(target_kind: str, target_rel: str) -> str:
    norm = target_rel.replace("\\", "/")
    if target_kind in ("dll", "config_root"):
        return norm
    return f"Data/{norm}"


def _backup_existing_file(dst: Path, game_root: Path, stamp: str, result: InstallResult) -> None:
    """Copy an existing destination file into _OwlManager76_Backups/<stamp>/ before overwriting."""
    if not dst.is_file():
        return
    try:
        rel = dst.resolve().relative_to(game_root.resolve())
    except ValueError:
        rel = Path(dst.name)
    bak_dst = game_root / BACKUP_ROOT_NAME / stamp / rel
    try:
        bak_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(dst, bak_dst)
        result.backed_up_files.append(str(rel).replace("\\", "/"))
        emit("INFO", f"Backup: {dst} -> {bak_dst}")
    except OSError as exc:
        emit_exception(f"Backup failed for {dst}", exc)
        raise RuntimeError(tr("Failed backing up {rel} before overwrite: {exc}", rel=rel, exc=exc)) from exc


def _write_backup_manifest(
    game_root: Path,
    stamp: str,
    archive_name: str,
    config_policy: str,
    result: InstallResult,
) -> None:
    if not result.backed_up_files:
        return
    bak_dir = game_root / BACKUP_ROOT_NAME / stamp
    bak_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "timestamp": stamp,
        "archive": archive_name,
        "config_policy": config_policy,
        "backed_up": list(result.backed_up_files),
        "installed": list(result.all_installed),
        "kept_existing_configs": list(result.kept_existing_configs),
        "sidecar_configs": list(result.sidecar_configs),
    }
    manifest_path = bak_dir / BACKUP_MANIFEST_NAME
    try:
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        result.backup_stamp = stamp
        result.backup_dir = str(bak_dir)
    except OSError as exc:
        emit("WARN", f"Could not write backup manifest {manifest_path}: {exc}")


def _find_7z() -> str | None:
    found = shutil.which("7z") or shutil.which("7za")
    if found:
        return found
    win_default = Path(r"C:\Program Files\7-Zip\7z.exe")
    return str(win_default) if win_default.is_file() else None


def _detect_archive_ext(archive_path: Path) -> str:
    ext = archive_path.suffix.lower()
    if ext in (".ba2", ".zip", ".7z", ".rar"):
        return ext
    try:
        with archive_path.open("rb") as fh:
            head = fh.read(8)
    except OSError:
        return ext
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        return ".zip"
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return ".7z"
    if head.startswith(b"Rar!\x1a\x07"):
        return ".rar"
    if head.startswith(b"BTDX"):
        return ".ba2"
    return ext


def _validate_7z_listing(stdout: str, archive_name: str = "archive") -> None:
    """Validate `7z l -slt` output before extraction: block traversal, symlinks, and bombs."""
    blocks = stdout.split("\n\n")
    in_entries = False
    entry_count = 0
    total_bytes = 0
    for block in blocks:
        if "----------" in block:
            in_entries = True
            parts = block.split("----------", 1)
            block = parts[1] if len(parts) > 1 else ""
        if not in_entries:
            continue
        kv: dict[str, str] = {}
        for line in block.splitlines():
            if " = " in line:
                k, v = line.split(" = ", 1)
                kv[k.strip()] = v.strip()
        path_val = kv.get("Path", "")
        if not path_val:
            continue
        entry_count += 1
        if entry_count > MAX_ARCHIVE_FILES:
            raise RuntimeError(
                tr("Blocked archive {archive_name}: exceeds max file limit ({MAX_ARCHIVE_FILES}).", archive_name=archive_name, MAX_ARCHIVE_FILES=MAX_ARCHIVE_FILES)
            )
        norm = path_val.replace("\\", "/")
        if norm.startswith("/") or _WIN_DRIVE_RE.match(norm) or ".." in [p for p in norm.split("/") if p]:
            raise RuntimeError(tr("Blocked unsafe path in {archive_name}: {path_val}", archive_name=archive_name, path_val=path_val))
        mode_val = kv.get("Mode", "")
        attrs_val = kv.get("Attributes", "")
        if mode_val.startswith("l") or "Symbolic Link" in attrs_val:
            raise RuntimeError(tr("Blocked symlink in {archive_name}: {path_val}", archive_name=archive_name, path_val=path_val))
        size_raw = kv.get("Size", "0")
        if size_raw.isdigit():
            total_bytes += int(size_raw)
            if total_bytes > MAX_EXTRACTED_BYTES:
                raise RuntimeError(
                    tr("Blocked archive {archive_name}: uncompressed size exceeds limit ({MAX_EXTRACTED_BYTES} B).", archive_name=archive_name, MAX_EXTRACTED_BYTES=MAX_EXTRACTED_BYTES)
                )


def _extract_to_temp(archive_path: Path, tmp: Path) -> None:
    ext = _detect_archive_ext(archive_path)
    emit("DEBUG", f"Extracting {archive_path.name} (detected={ext}, size={archive_path.stat().st_size} B) -> {tmp}")
    if ext == ".zip":
        tmp_root = tmp.resolve()
        try:
            with zipfile.ZipFile(archive_path, "r") as zf:
                infos = zf.infolist()
                emit("DEBUG", f"ZIP {archive_path.name}: {len(infos)} member(s)")
                if len(infos) > MAX_ARCHIVE_FILES:
                    raise RuntimeError(
                        tr("Blocked archive {name}: exceeds max file limit ({MAX_ARCHIVE_FILES}).", name=archive_path.name, MAX_ARCHIVE_FILES=MAX_ARCHIVE_FILES)
                    )
                total_size = 0
                for member in infos:
                    if stat.S_ISLNK(member.external_attr >> 16):
                        raise RuntimeError(tr("Blocked symlink in zip: {filename}", filename=member.filename))
                    dest = (tmp / member.filename).resolve()
                    if not dest.is_relative_to(tmp_root):
                        raise RuntimeError(tr("Blocked unsafe zip path: {filename}", filename=member.filename))
                    total_size += max(0, member.file_size)
                    if total_size > MAX_EXTRACTED_BYTES:
                        raise RuntimeError(
                            tr("Blocked archive {name}: uncompressed size exceeds limit ({MAX_EXTRACTED_BYTES} B).", name=archive_path.name, MAX_EXTRACTED_BYTES=MAX_EXTRACTED_BYTES)
                        )
                zf.extractall(tmp)
                emit("DEBUG", f"ZIP extracted OK ({total_size:,} B uncompressed): {archive_path.name}")
        except zipfile.BadZipFile as exc:
            raise RuntimeError(tr("Corrupt or incomplete ZIP archive ({name}): {exc}", name=archive_path.name, exc=exc)) from exc
        except PermissionError as exc:
            raise RuntimeError(tr("Permission denied extracting {name}: {exc}", name=archive_path.name, exc=exc)) from exc
        except OSError as exc:
            raise RuntimeError(tr("Disk error extracting {name}: {exc}", name=archive_path.name, exc=exc)) from exc
    elif ext in (".7z", ".rar"):
        seven_z = _find_7z()
        if not seven_z:
            raise RuntimeError(
                tr("Cannot extract {ext} without 7-Zip installed (not found on PATH or C:\\Program Files\\7-Zip\\7z.exe).", ext=ext)
            )
        emit("DEBUG", f"Using 7-Zip binary {seven_z} for {archive_path.name}")
        try:
            list_proc = subprocess.run(
                [seven_z, "l", "-slt", str(archive_path)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(tr("7-Zip listing timed out (>60s) for {name}.", name=archive_path.name)) from exc
        except OSError as exc:
            raise RuntimeError(tr("Failed to run 7-Zip for {name}: {exc}", name=archive_path.name, exc=exc)) from exc
        if list_proc.returncode != 0:
            raise RuntimeError(
                tr("7-Zip listing failed for {name}: {value}", name=archive_path.name, value=list_proc.stderr.strip() or list_proc.stdout.strip())
            )
        _validate_7z_listing(list_proc.stdout, archive_path.name)
        try:
            proc = subprocess.run(
                [seven_z, "x", "-y", f"-o{tmp}", str(archive_path)],
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(tr("7-Zip extraction timed out (>180s) for {name}.", name=archive_path.name)) from exc
        except OSError as exc:
            raise RuntimeError(tr("Failed to run 7-Zip for {name}: {exc}", name=archive_path.name, exc=exc)) from exc
        if proc.returncode != 0:
            raise RuntimeError(tr("7-Zip extraction failed: {value}", value=proc.stderr.strip() or proc.stdout.strip()))
    else:
        raise RuntimeError(
            tr("Unsupported archive format: {value} in {name} (expected .ba2, .zip, .7z, or .rar)", value=ext or '(none)', name=archive_path.name)
        )


def _is_junk_path(parts: tuple[str, ...]) -> bool:
    if any(p.lower() == "__macosx" for p in parts):
        return True
    return parts[-1].lower() in JUNK_BASENAMES


def is_64bit_dll(path: Path) -> bool:
    """Read the processor type from the DLL's header. Fallout 76 can't start with a 32-bit DLL."""
    try:
        with path.open("rb") as fh:
            head = fh.read(4096)
    except OSError:
        return False
    if len(head) < 64 or head[:2] != b"MZ":
        return False
    pe = int.from_bytes(head[60:64], "little")
    return head[pe : pe + 6] == b"PE\0\0\x64\x86"


def _compute_common_wrappers(all_file_parts: list[tuple[str, ...]]) -> int:
    """Count leading shared wrapper directories that aren't Data/ or game resource folders."""
    if not all_file_parts:
        return 0
    strip_count = 0
    while True:
        if any(len(p) <= strip_count + 1 for p in all_file_parts):
            break
        first = all_file_parts[0][strip_count].lower()
        if first == "data" or first in MOD_DATA_SUBFOLDERS:
            break
        if not all(p[strip_count].lower() == first for p in all_file_parts):
            break
        has_payload_indicator = any(
            any(seg.lower() == "data" or seg.lower() in WRAPPER_GAME_DIRS for seg in p[strip_count + 1:-1])
            or (len(p) > strip_count + 2 and p[strip_count + 1].lower() in TOP_LEVEL_DATA_SUBFOLDERS)
            or Path(p[-1]).suffix.lower() in ({".ba2", ".dll", ".sig"} | STRINGS_EXTS)
            or (len(p) == strip_count + 2 and p[-1].lower() in ROOT_GAME_CONFIGS)
            for p in all_file_parts
        )
        if not has_payload_indicator:
            break
        strip_count += 1
    return strip_count


def _normalize_archive_parts(
    raw_parts: tuple[str, ...],
    wrapper_strip: int,
    warning_flags: set[str],
) -> tuple[str, ...]:
    """Peel common wrapper dirs, game-folder wrappers, and collapse repeated Data/Data/ segments."""
    parts = list(raw_parts[wrapper_strip:])

    while len(parts) >= 3 and parts[0].lower() in WRAPPER_GAME_DIRS:
        if parts[1].lower() == "data" or parts[1].lower() in WRAPPER_GAME_DIRS:
            parts.pop(0)
            warning_flags.add("peeled_game_wrapper")
        else:
            break

    collapsed: list[str] = []
    for i, seg in enumerate(parts):
        is_dir = i < len(parts) - 1
        if is_dir and seg.lower() == "data" and collapsed and collapsed[-1].lower() == "data":
            warning_flags.add("collapsed_data_data")
            continue
        collapsed.append(seg)

    return tuple(collapsed)


def _compute_variant_group(dir_parts: tuple[str, ...]) -> str:
    """Group companion Strings/, Interface/, Data/, and configs with their parent mod variant."""
    if not dir_parts:
        return "(root)"
    for idx, seg in enumerate(dir_parts):
        low = seg.lower()
        if low == "data" or low in TOP_LEVEL_DATA_SUBFOLDERS:
            return "/".join(dir_parts[:idx]) or "(root)"
    return "/".join(dir_parts)


def _match_anchor_prefix(
    dir_parts: tuple[str, ...],
    anchor_prefixes: set[tuple[str, ...]],
) -> tuple[str, ...] | None:
    """Return the longest case-insensitive prefix of dir_parts that matches a payload anchor."""
    low_dirs = tuple(p.lower() for p in dir_parts)
    for length in range(len(low_dirs), -1, -1):
        if low_dirs[:length] in anchor_prefixes:
            return dir_parts[:length]
    return None


def _classify_extracted_tree(
    archive_path: Path,
    tmp: Path,
    game_data_dir: Path | None = None,
) -> ArchivePlan:
    """Inspect extracted archive files and map each to its normalized Data/ or game-root target."""
    plan = ArchivePlan(archive_path=archive_path)

    raw_files: list[tuple[Path, tuple[str, ...], str, int]] = []
    for entry in sorted(tmp.rglob("*"), key=lambda p: p.as_posix().lower()):
        if entry.is_dir():
            continue
        rel = entry.relative_to(tmp)
        if _is_junk_path(rel.parts):
            continue
        raw_files.append((entry, rel.parts, rel.as_posix(), entry.stat().st_size))

    if not raw_files:
        return plan

    wrapper_strip = _compute_common_wrappers([r[1] for r in raw_files])
    warning_flags: set[str] = set()
    if wrapper_strip > 0:
        warning_flags.add("peeled_root_wrapper")

    has_xscal_dir = any(
        p.lower() in ("xscal", "addresslibrary")
        for r in raw_files
        for p in r[1][:-1]
    )
    has_plugins_dir_with_dll = any(
        any(p.lower() == "plugins" for p in r[1][:-1])
        and not any(p.lower() == "f4se" for p in r[1][:-1])
        and r[0].suffix.lower() in (DLL_EXTS | {".sig"})
        for r in raw_files
    )
    has_sig_file = any(r[0].suffix.lower() == ".sig" for r in raw_files)
    archive_mentions_xscal = "xscal" in archive_path.name.lower()
    xscal_on_disk = bool(game_data_dir is not None and has_xscal_installed(game_data_dir))
    has_root_proxy_dll = any(
        r[0].suffix.lower() in DLL_EXTS and r[0].name.lower() in ROOT_PROXY_DLLS
        for r in raw_files
    )
    loose_xscal_plugin_archive = any(
        r[0].suffix.lower() in DLL_EXTS
        and r[0].name.lower() not in ROOT_PROXY_DLLS
        and (has_sig_file or archive_mentions_xscal or has_xscal_dir or xscal_on_disk)
        for r in raw_files
    )
    has_dll = any(r[0].suffix.lower() in DLL_EXTS for r in raw_files)
    has_data_content = any(
        r[0].suffix.lower() in (STRINGS_EXTS | {".ba2", ".sig"})
        or any(p.lower() == "data" or p.lower() in MOD_DATA_SUBFOLDERS for p in r[1][:-1])
        for r in raw_files
    )

    unpacked_dirs: set[str] = set()
    has_strings = False
    routed_xscal_plugin = False

    # Pass 1: normalize archive paths and record payload anchor directories so sibling
    # custom config folders (e.g. BetterFishing/config.json next to BetterFishing.ba2)
    # stay nested under their parent mod rather than becoming flattened or split variants.
    normalized_items: list[tuple[Path, str, int, tuple[str, ...]]] = []
    anchor_prefixes: set[tuple[str, ...]] = set()
    for entry, raw_parts, rel_posix, size in raw_files:
        ext = entry.suffix.lower()
        name_low = entry.name.lower()
        norm_parts = _normalize_archive_parts(raw_parts, wrapper_strip, warning_flags)
        if ext in DOC_EXTS:
            continue
        if ext in CONFIG_EXTS and name_low in PROTECTED_GAME_INIS:
            plan.warnings.append(tr("Skipped core game INI inside archive: {rel_posix}", rel_posix=rel_posix))
            continue
        normalized_items.append((entry, rel_posix, size, norm_parts))
        low_dirs = [p.lower() for p in norm_parts[:-1]]
        data_idx = next((i for i, p in enumerate(low_dirs) if p == "data"), -1)
        top_idx = next((i for i, p in enumerate(low_dirs) if p in TOP_LEVEL_DATA_SUBFOLDERS), -1)
        if data_idx >= 0:
            anchor_prefixes.add(tuple(low_dirs[:data_idx]))
        elif top_idx >= 0:
            anchor_prefixes.add(tuple(low_dirs[:top_idx]))
        elif ext in ({".ba2", ".sig"} | DLL_EXTS | STRINGS_EXTS):
            anchor_prefixes.add(tuple(low_dirs))

    hrtf_dlls = {
        tuple(p.lower() for p in parts[:-1]): is_64bit_dll(entry)
        for entry, _rel, _size, parts in normalized_items
        if entry.name.lower() == HRTF_DLL
    }
    if not all(hrtf_dlls.values()):
        plan.warnings.append(tr("Skipped a 32-bit {name}. Fallout 76 needs the 64-bit (x64) version.", name=HRTF_DLL))

    # Pass 2: classify each file with preserved nested config subdirectories.
    for entry, rel_posix, size, norm_parts in normalized_items:
        ext = entry.suffix.lower()
        name = entry.name
        name_low = name.lower()
        dir_parts = norm_parts[:-1]
        low_dirs = [p.lower() for p in dir_parts]

        data_idx = next((i for i, p in enumerate(low_dirs) if p == "data"), -1)
        top_idx = next((i for i, p in enumerate(low_dirs) if p in TOP_LEVEL_DATA_SUBFOLDERS), -1)
        res_idx = next((i for i, p in enumerate(low_dirs) if p in MOD_DATA_SUBFOLDERS), -1)
        str_idx = next((i for i, p in enumerate(low_dirs) if p == "strings"), -1)
        xscal_idx = next((i for i, p in enumerate(low_dirs) if p == "xscal"), -1)
        addr_idx = next((i for i, p in enumerate(low_dirs) if p == "addresslibrary"), -1)
        plugins_idx = next((i for i, p in enumerate(low_dirs) if p == "plugins"), -1)
        in_f4se = "f4se" in low_dirs

        if ext == ".txt":
            if _is_doc_txt(name) or (data_idx < 0 and res_idx < 0):
                continue

        is_config = ext in CONFIG_EXTS or (ext == ".txt" and (data_idx >= 0 or res_idx >= 0))
        if is_config and data_idx < 0 and top_idx < 0:
            anc = _match_anchor_prefix(dir_parts, anchor_prefixes)
            if anc is not None:
                variant = "/".join(anc) or "(root)"
                rel_sub_dirs: tuple[str, ...] = dir_parts[len(anc):]
            else:
                variant = "(root)"
                rel_sub_dirs = dir_parts
        else:
            variant = _compute_variant_group(dir_parts)
            rel_sub_dirs = ()

        for seg in low_dirs:
            if seg in UNPACKED_RESOURCE_FOLDERS:
                unpacked_dirs.add(seg)

        target_kind = ""
        target_rel = ""

        # The HRTF DLL and its hrtf folder belong together, next to Fallout76.exe.
        hrtf_idx = low_dirs.index(HRTF_FOLDER) if HRTF_FOLDER in low_dirs else len(low_dirs)
        hrtf_home = tuple(low_dirs[:hrtf_idx])
        if hrtf_home in hrtf_dlls and (hrtf_idx < len(low_dirs) or name_low == HRTF_DLL):
            if hrtf_dlls[hrtf_home]:
                plan.entries.append(
                    ArchiveEntry(
                        rel_path=rel_posix,
                        target_kind="dll",
                        target_rel="/".join([HRTF_FOLDER, *dir_parts[hrtf_idx + 1:], name]) if name_low != HRTF_DLL else HRTF_DLL,
                        variant_group="/".join(dir_parts[:hrtf_idx]) or "(root)",
                        size_bytes=size,
                    )
                )
            continue

        if ext == ".ba2":
            target_kind, target_rel = "ba2", name
        elif ext in STRINGS_EXTS:
            has_strings = True
            target_kind = "strings"
            if str_idx >= 0:
                target_rel = "/".join(["Strings", *dir_parts[str_idx + 1:], name])
            else:
                target_rel = f"Strings/{name}"
        elif xscal_idx >= 0:
            sub = _normalize_xscal_subpath([*dir_parts[xscal_idx:], name])
            target_rel = "/".join(sub)
            if ext in DLL_EXTS:
                target_kind = "xscal_plugin"
                routed_xscal_plugin = True
            elif is_config:
                target_kind = "config_data"
            else:
                target_kind = "data_folder"
        elif addr_idx >= 0:
            sub = ["XSCAL", "AddressLibrary", *dir_parts[addr_idx + 1:], name]
            target_kind, target_rel = "data_folder", "/".join(sub)
        elif plugins_idx >= 0 and not in_f4se and (
            has_plugins_dir_with_dll or ext in DLL_EXTS or ext == ".sig" or archive_mentions_xscal or xscal_on_disk
        ):
            sub = ["XSCAL", "Plugins", *dir_parts[plugins_idx + 1:], name]
            target_rel = "/".join(sub)
            if ext in DLL_EXTS:
                target_kind = "xscal_plugin"
                routed_xscal_plugin = True
            elif is_config:
                target_kind = "config_data"
            else:
                target_kind = "data_folder"
        elif ext in DLL_EXTS:
            if name_low in ROOT_PROXY_DLLS:
                target_kind, target_rel = "dll", name
            elif has_sig_file or archive_mentions_xscal or has_xscal_dir or xscal_on_disk:
                target_kind, target_rel = "xscal_plugin", f"XSCAL/Plugins/{name}"
                routed_xscal_plugin = True
            else:
                target_kind, target_rel = "dll", name
        elif ext == ".sig":
            target_kind, target_rel = "data_folder", f"XSCAL/Plugins/{name}"
            routed_xscal_plugin = True
        elif ext == ".bin" and (name_low.startswith("version-") or archive_mentions_xscal):
            target_kind, target_rel = "data_folder", f"XSCAL/AddressLibrary/{name}"
        elif is_config:
            if name_low in ROOT_GAME_CONFIGS and data_idx < 0 and top_idx < 0 and not rel_sub_dirs:
                target_kind, target_rel = "config_root", name
            elif data_idx >= 0:
                sub = [*dir_parts[data_idx + 1:], name]
                target_kind, target_rel = "config_data", "/".join(sub)
            elif top_idx >= 0:
                sub = [*dir_parts[top_idx:], name]
                target_kind, target_rel = "config_data", "/".join(sub)
            elif loose_xscal_plugin_archive and not has_root_proxy_dll:
                sub = ["XSCAL", "Plugins", *rel_sub_dirs, name]
                target_kind, target_rel = "config_data", "/".join(sub)
            elif has_dll and not has_data_content:
                sub = [*rel_sub_dirs, name]
                target_kind, target_rel = "config_root", "/".join(sub)
            else:
                sub = [*rel_sub_dirs, name]
                target_kind, target_rel = "config_data", "/".join(sub)
        elif data_idx >= 0:
            sub = [*dir_parts[data_idx + 1:], name]
            target_kind, target_rel = "data_folder", "/".join(sub)
        elif res_idx >= 0:
            sub = [*dir_parts[res_idx:], name]
            target_kind, target_rel = "data_folder", "/".join(sub)
        else:
            continue

        plan.entries.append(
            ArchiveEntry(
                rel_path=rel_posix,
                target_kind=target_kind,
                target_rel=target_rel,
                variant_group=variant,
                size_bytes=size,
                is_config=is_config,
            )
        )

    seen_variants: list[str] = []
    for e in plan.entries:
        if e.variant_group not in seen_variants:
            seen_variants.append(e.variant_group)
    plan.variants = seen_variants

    game_root = game_data_dir.parent if game_data_dir is not None else None
    for e in plan.entries:
        tkey = _display_target_key(e.target_kind, e.target_rel)
        if game_data_dir is not None and game_root is not None:
            dst = _resolve_target_path(e.target_kind, e.target_rel, game_data_dir, game_root)
            if dst.is_file():
                e.exists_on_disk = True
                if e.is_config and tkey not in plan.existing_config_conflicts:
                    plan.existing_config_conflicts.append(tkey)

    per_variant_targets: dict[tuple[str, str], int] = {}
    for e in plan.entries:
        pk = (e.variant_group.lower(), _display_target_key(e.target_kind, e.target_rel).lower())
        per_variant_targets[pk] = per_variant_targets.get(pk, 0) + 1
    plan.duplicate_targets = sorted({k[1] for k, c in per_variant_targets.items() if c > 1})

    selected_variants: set[str] = set()
    if plan.variants:
        first_non_root = next((vg for vg in plan.variants if vg != "(root)"), None)
        if first_non_root is not None:
            selected_variants.add(first_non_root)
            if "(root)" in plan.variants:
                selected_variants.add("(root)")
        else:
            selected_variants.add(plan.variants[0])
    for e in plan.entries:
        if e.variant_group in selected_variants:
            plan.recommended_rel_paths.add(e.rel_path)

    if "peeled_root_wrapper" in warning_flags:
        plan.warnings.append(tr("Normalized outer wrapper folder inside archive."))
    if "peeled_game_wrapper" in warning_flags:
        plan.warnings.append(tr("Normalized game folder wrapper (Fallout 76/Content/Data)."))
    if "collapsed_data_data" in warning_flags:
        plan.warnings.append(tr("Collapsed nested Data/Data/ path(s) to Data/."))
    if len(plan.variants) > 1:
        plan.warnings.append(
            tr("Multiple variants/folders ({count}) detected — choose which to install.", count=len(plan.variants))
        )
    if routed_xscal_plugin:
        plan.warnings.append(
            tr("Detected xScal plugin — routing to Data/XSCAL/Plugins/.")
        )
    if has_strings:
        plan.warnings.append(
            tr("Contains loose Strings files — mismatched game patches can cause LOOKUP FAILED! Existing Strings will be backed up.")
        )
    if unpacked_dirs and not any(e.target_kind == "ba2" for e in plan.entries):
        plan.warnings.append(
            tr("Unpacked resource folders detected ({unpacked_dirs}) — preserved under Data/.", unpacked_dirs=', '.join(sorted(unpacked_dirs)))
        )
    if plan.existing_config_conflicts:
        plan.warnings.append(
            tr("Existing mod config(s) detected ({plan}) — existing files will be backed up.", plan=', '.join(plan.existing_config_conflicts[:4]))
        )
    if plan.duplicate_targets:
        plan.warnings.append(
            tr("Multiple files map to the same destination ({plan}) — review selection.", plan=', '.join(plan.duplicate_targets[:3]))
        )

    plan.needs_choice = (
        len(plan.variants) > 1
        or bool(plan.duplicate_targets)
        or bool(plan.existing_config_conflicts)
    )
    emit(
        "DEBUG",
        f"Archive plan {archive_path.name}: {len(plan.entries)} file(s), "
        f"variants={plan.variants}, conflicts={len(plan.existing_config_conflicts)}, needs_choice={plan.needs_choice}",
    )
    return plan


def inspect_mod_archive(
    archive_path: Path,
    game_data_dir: Path | None = None,
) -> ArchivePlan:
    """Inspect a mod archive without copying files so the UI can prompt for variant/config choice."""
    if not archive_path.is_file():
        raise FileNotFoundError(tr("Archive not found: {archive_path}", archive_path=archive_path))
    if _detect_archive_ext(archive_path) == ".ba2":
        name = archive_path.name if archive_path.suffix.lower() == ".ba2" else (archive_path.name + ".ba2")
        exists = (game_data_dir / name).is_file() if game_data_dir is not None else False
        return ArchivePlan(
            archive_path=archive_path,
            entries=[
                ArchiveEntry(
                    archive_path.name, "ba2", name, "(root)",
                    archive_path.stat().st_size, exists_on_disk=exists,
                )
            ],
            variants=["(root)"],
            needs_choice=False,
            recommended_rel_paths={archive_path.name},
        )
    with safe_temp_dir(prefix="owlmanager76_scan_", fallback_parent=archive_path.parent) as tmp:
        emit("DEBUG", f"Scanning archive {archive_path.name} in temp dir {tmp}")
        _extract_to_temp(archive_path, tmp)
        plan = _classify_extracted_tree(archive_path, tmp, game_data_dir=game_data_dir)
        emit(
            "INFO",
            f"Inspected {archive_path.name}: {len(plan.entries)} entry(s), {len(plan.variants)} variant(s), "
            f"needs_choice={plan.needs_choice}, config_conflicts={len(plan.existing_config_conflicts)}",
        )
        return plan


def _sidecar_path(dst: Path, suffix_tag: str = "new") -> Path:
    return dst.with_name(f"{dst.stem}.{suffix_tag}{dst.suffix}")


def _write_config_with_policy(
    src_file: Path,
    dst: Path,
    game_root: Path,
    stamp: str,
    policy: str,
    display_label: str,
    result: InstallResult,
) -> None:
    if policy == "keep_existing" and dst.is_file():
        _backup_existing_file(dst, game_root, stamp, result)
        side = _sidecar_path(dst, "new")
        _atomic_copy(src_file, side)
        side_label = _sidecar_path(Path(display_label), "new").as_posix()
        result.kept_existing_configs.append(display_label)
        result.sidecar_configs.append(side_label)
        emit("INFO", f"Kept existing config {dst}; saved incoming copy to {side}")
        return

    _backup_existing_file(dst, game_root, stamp, result)
    _atomic_copy(src_file, dst)
    result.installed_configs.append(display_label)


def install_mod_archive_detailed(
    archive_path: Path,
    game_data_dir: Path,
    selected_rel_paths: set[str] | None = None,
    *,
    config_policy: str = "backup_and_replace",
) -> InstallResult:
    """Install a mod archive routing .ba2, Strings/, Data/, configs, and .dll with atomic copies and backups."""
    if not archive_path.is_file():
        raise FileNotFoundError(tr("Archive not found: {archive_path}", archive_path=archive_path))
    ensure_game_closed()
    game_data_dir.mkdir(parents=True, exist_ok=True)
    game_root = game_data_dir.parent
    result = InstallResult()
    stamp = _unique_backup_stamp(game_root)
    eff_policy = config_policy if config_policy in CONFIG_POLICIES else "backup_and_replace"

    if _detect_archive_ext(archive_path) == ".ba2":
        name = archive_path.name if archive_path.suffix.lower() == ".ba2" else (archive_path.name + ".ba2")
        target = game_data_dir / name
        _backup_existing_file(target, game_root, stamp, result)
        _atomic_copy(archive_path, target)
        result.installed_ba2s.append(target.name)
        _write_backup_manifest(game_root, stamp, archive_path.name, eff_policy, result)
        return result

    with safe_temp_dir(prefix="owlmanager76_", fallback_parent=archive_path.parent) as tmp:
        emit("DEBUG", f"Installing archive {archive_path.name} via temp dir {tmp} (policy={eff_policy})")
        _extract_to_temp(archive_path, tmp)
        plan = _classify_extracted_tree(archive_path, tmp, game_data_dir=game_data_dir)
        result.warnings.extend(plan.warnings)

        if selected_rel_paths is not None:
            chosen = [e for e in plan.entries if e.rel_path in selected_rel_paths]
        elif plan.recommended_rel_paths and len(plan.variants) > 1:
            chosen = [e for e in plan.entries if e.rel_path in plan.recommended_rel_paths]
        else:
            chosen = plan.entries

        for entry in chosen:
            src = tmp / Path(*entry.rel_path.split("/"))
            if not src.is_file():
                continue
            dst = _resolve_target_path(entry.target_kind, entry.target_rel, game_data_dir, game_root)
            disp_key = _display_target_key(entry.target_kind, entry.target_rel)
            try:
                if entry.target_kind == "ba2":
                    _backup_existing_file(dst, game_root, stamp, result)
                    _atomic_copy(src, dst)
                    result.installed_ba2s.append(dst.name)
                elif entry.target_kind == "strings":
                    _backup_existing_file(dst, game_root, stamp, result)
                    _atomic_copy(src, dst)
                    result.installed_strings.append(entry.target_rel)
                elif entry.target_kind == "dll":
                    _backup_existing_file(dst, game_root, stamp, result)
                    _atomic_copy(src, dst)
                    result.installed_dlls.append(entry.target_rel)
                elif entry.target_kind == "xscal_plugin":
                    _backup_existing_file(dst, game_root, stamp, result)
                    _atomic_copy(src, dst)
                    result.installed_xscal_plugins.append(entry.target_rel)
                elif entry.target_kind in ("config_root", "config_data"):
                    _write_config_with_policy(src, dst, game_root, stamp, eff_policy, disp_key, result)
                else:  # "data_folder"
                    _backup_existing_file(dst, game_root, stamp, result)
                    _atomic_copy(src, dst)
                    result.installed_data_files.append(entry.target_rel)
                emit("INFO", f"Install [{entry.target_kind}]: {archive_path.name}:{entry.rel_path} -> {dst}")
            except PermissionError as exc:
                emit_exception(f"Permission denied copying {entry.target_rel}", exc)
                raise RuntimeError(
                    tr("Cannot write {target_rel} (is Fallout 76 running or folder read-only?): {exc}", target_rel=entry.target_rel, exc=exc)
                ) from exc
            except OSError as exc:
                emit_exception(f"Copy failed for {entry.target_rel}", exc)
                raise RuntimeError(tr("Failed copying {target_rel}: {exc}", target_rel=entry.target_rel, exc=exc)) from exc

        _write_backup_manifest(game_root, stamp, archive_path.name, eff_policy, result)

        if not result.all_installed and not result.kept_existing_configs:
            detail = "; ".join(result.warnings) if result.warnings else tr("no .ba2, .strings, Data/ folder, config, or .dll files found")
            raise RuntimeError(tr("Nothing installable in {name}: {detail}", name=archive_path.name, detail=detail))

    return result


def install_mod_archive(archive_path: Path, game_data_dir: Path) -> list[str]:
    """Backward-compatible wrapper returning installed .ba2 filenames (to register in Custom.ini)."""
    return install_mod_archive_detailed(archive_path, game_data_dir).installed_ba2s


def extract_archive_member_bytes(archive_path: Path, rel_path: str) -> bytes:
    """Safely extract and return raw bytes for one member inside a mod archive."""
    if not archive_path.is_file():
        raise FileNotFoundError(tr("Archive not found: {archive_path}", archive_path=archive_path))
    clean_parts = [p for p in rel_path.replace("\\", "/").split("/") if p and p not in (".", "..")]
    if not clean_parts:
        raise FileNotFoundError(tr("Invalid archive member path: {rel_path}", rel_path=repr(rel_path)))
    if _detect_archive_ext(archive_path) == ".ba2":
        if archive_path.name.lower() == clean_parts[-1].lower():
            return archive_path.read_bytes()
        raise FileNotFoundError(tr("Member {rel_path} not found in {name}", rel_path=rel_path, name=archive_path.name))
    with safe_temp_dir(prefix="owlmanager76_diff_", fallback_parent=archive_path.parent) as tmp:
        emit("DEBUG", f"Extracting member {rel_path!r} from {archive_path.name} via {tmp}")
        _extract_to_temp(archive_path, tmp)
        member = (tmp / Path(*clean_parts)).resolve()
        if not member.is_relative_to(tmp.resolve()) or not member.is_file():
            raise FileNotFoundError(tr("Member '{rel_path}' not found inside {name}", rel_path=rel_path, name=archive_path.name))
        return member.read_bytes()


def decode_text_preview(raw: bytes) -> str:
    """Decode a text file for side-by-side text diff; reject binary NUL files."""
    if b"\x00" in raw[:8192]:
        raise ValueError(tr("Selected file appears to be binary and cannot be edited in text diff mode."))
    return decode_text(raw)[0]
