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

from .logger import emit, emit_exception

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
MOD_DATA_SUBFOLDERS = UNPACKED_RESOURCE_FOLDERS | {
    "strings", "hudmodloader", "config", "configs", "settings", "mcm", "plugins", "f4se",
}
CONFIG_POLICIES = ("backup_and_replace", "keep_existing")


@dataclass
class ArchiveEntry:
    rel_path: str
    target_kind: str  # "ba2" | "strings" | "dll" | "config_data" | "config_root" | "data_folder"
    target_rel: str   # relative to game_data_dir (or game_root for "dll" / "config_root")
    variant_group: str
    size_bytes: int = 0
    exists_on_disk: bool = False
    is_config: bool = False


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


def _resolve_target_path(target_kind: str, target_rel: str, game_data_dir: Path, game_root: Path) -> Path:
    parts = [p for p in target_rel.replace("\\", "/").split("/") if p]
    if target_kind in ("dll", "config_root"):
        return game_root / Path(*parts)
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
        raise RuntimeError(f"Failed backing up {rel} before overwrite: {exc}") from exc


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
                f"Blocked archive {archive_name}: exceeds max file limit ({MAX_ARCHIVE_FILES})."
            )
        norm = path_val.replace("\\", "/")
        if norm.startswith("/") or _WIN_DRIVE_RE.match(norm) or ".." in [p for p in norm.split("/") if p]:
            raise RuntimeError(f"Blocked unsafe path in {archive_name}: {path_val}")
        mode_val = kv.get("Mode", "")
        attrs_val = kv.get("Attributes", "")
        if mode_val.startswith("l") or "Symbolic Link" in attrs_val:
            raise RuntimeError(f"Blocked symlink in {archive_name}: {path_val}")
        size_raw = kv.get("Size", "0")
        if size_raw.isdigit():
            total_bytes += int(size_raw)
            if total_bytes > MAX_EXTRACTED_BYTES:
                raise RuntimeError(
                    f"Blocked archive {archive_name}: uncompressed size exceeds limit ({MAX_EXTRACTED_BYTES} B)."
                )


def _extract_to_temp(archive_path: Path, tmp: Path) -> None:
    ext = _detect_archive_ext(archive_path)
    if ext == ".zip":
        tmp_root = tmp.resolve()
        try:
            with zipfile.ZipFile(archive_path, "r") as zf:
                infos = zf.infolist()
                if len(infos) > MAX_ARCHIVE_FILES:
                    raise RuntimeError(
                        f"Blocked archive {archive_path.name}: exceeds max file limit ({MAX_ARCHIVE_FILES})."
                    )
                total_size = 0
                for member in infos:
                    if stat.S_ISLNK(member.external_attr >> 16):
                        raise RuntimeError(f"Blocked symlink in zip: {member.filename}")
                    dest = (tmp / member.filename).resolve()
                    if not dest.is_relative_to(tmp_root):
                        raise RuntimeError(f"Blocked unsafe zip path: {member.filename}")
                    total_size += max(0, member.file_size)
                    if total_size > MAX_EXTRACTED_BYTES:
                        raise RuntimeError(
                            f"Blocked archive {archive_path.name}: uncompressed size exceeds limit ({MAX_EXTRACTED_BYTES} B)."
                        )
                zf.extractall(tmp)
        except zipfile.BadZipFile as exc:
            raise RuntimeError(f"Corrupt or incomplete ZIP archive ({archive_path.name}): {exc}") from exc
        except PermissionError as exc:
            raise RuntimeError(f"Permission denied extracting {archive_path.name}: {exc}") from exc
        except OSError as exc:
            raise RuntimeError(f"Disk error extracting {archive_path.name}: {exc}") from exc
    elif ext in (".7z", ".rar"):
        seven_z = _find_7z()
        if not seven_z:
            raise RuntimeError(
                f"Cannot extract {ext} without 7-Zip installed (not found on PATH or C:\\Program Files\\7-Zip\\7z.exe)."
            )
        try:
            list_proc = subprocess.run(
                [seven_z, "l", "-slt", str(archive_path)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"7-Zip listing timed out (>60s) for {archive_path.name}.") from exc
        except OSError as exc:
            raise RuntimeError(f"Failed to run 7-Zip for {archive_path.name}: {exc}") from exc
        if list_proc.returncode != 0:
            raise RuntimeError(
                f"7-Zip listing failed for {archive_path.name}: {list_proc.stderr.strip() or list_proc.stdout.strip()}"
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
            raise RuntimeError(f"7-Zip extraction timed out (>180s) for {archive_path.name}.") from exc
        except OSError as exc:
            raise RuntimeError(f"Failed to run 7-Zip for {archive_path.name}: {exc}") from exc
        if proc.returncode != 0:
            raise RuntimeError(f"7-Zip extraction failed: {proc.stderr.strip() or proc.stdout.strip()}")
    else:
        raise RuntimeError(
            f"Unsupported archive format: {ext or '(none)'} in {archive_path.name} (expected .ba2, .zip, .7z, or .rar)"
        )


def _is_junk_path(parts: tuple[str, ...]) -> bool:
    if any(p.lower() == "__macosx" for p in parts):
        return True
    return parts[-1].lower() in JUNK_BASENAMES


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
        if all(p[strip_count].lower() == first for p in all_file_parts):
            strip_count += 1
        else:
            break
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
        if low == "data" or low in MOD_DATA_SUBFOLDERS:
            return "/".join(dir_parts[:idx]) or "(root)"
    return "/".join(dir_parts)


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

    has_dll = any(r[0].suffix.lower() in DLL_EXTS for r in raw_files)
    has_data_content = any(
        r[0].suffix.lower() in (STRINGS_EXTS | {".ba2"})
        or any(p.lower() == "data" or p.lower() in MOD_DATA_SUBFOLDERS for p in r[1][:-1])
        for r in raw_files
    )

    unpacked_dirs: set[str] = set()
    has_strings = False

    for entry, raw_parts, rel_posix, size in raw_files:
        ext = entry.suffix.lower()
        name = entry.name
        norm_parts = _normalize_archive_parts(raw_parts, wrapper_strip, warning_flags)
        dir_parts = norm_parts[:-1]
        low_dirs = [p.lower() for p in dir_parts]

        if ext in DOC_EXTS:
            continue

        if ext in CONFIG_EXTS and name.lower() in PROTECTED_GAME_INIS:
            plan.warnings.append(f"Skipped core game INI inside archive: {rel_posix}")
            continue

        data_idx = next((i for i, p in enumerate(low_dirs) if p == "data"), -1)
        res_idx = next((i for i, p in enumerate(low_dirs) if p in MOD_DATA_SUBFOLDERS), -1)
        str_idx = next((i for i, p in enumerate(low_dirs) if p == "strings"), -1)

        if ext == ".txt":
            if _is_doc_txt(name) or (data_idx < 0 and res_idx < 0):
                continue

        variant = _compute_variant_group(dir_parts)
        for seg in low_dirs:
            if seg in UNPACKED_RESOURCE_FOLDERS:
                unpacked_dirs.add(seg)

        target_kind = ""
        target_rel = ""
        is_config = ext in CONFIG_EXTS or (ext == ".txt" and (data_idx >= 0 or res_idx >= 0))

        if ext == ".ba2":
            target_kind, target_rel = "ba2", name
        elif ext in STRINGS_EXTS:
            has_strings = True
            target_kind = "strings"
            if str_idx >= 0:
                target_rel = "/".join(["Strings", *dir_parts[str_idx + 1:], name])
            else:
                target_rel = f"Strings/{name}"
        elif ext in DLL_EXTS:
            target_kind, target_rel = "dll", name
        elif is_config:
            if data_idx >= 0:
                sub = [*dir_parts[data_idx + 1:], name]
                target_kind, target_rel = "config_data", "/".join(sub)
            elif res_idx >= 0:
                sub = [*dir_parts[res_idx:], name]
                target_kind, target_rel = "config_data", "/".join(sub)
            elif has_data_content and not has_dll:
                target_kind, target_rel = "config_data", name
            else:
                target_kind, target_rel = "config_root", name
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
        plan.warnings.append("Normalized outer wrapper folder inside archive.")
    if "peeled_game_wrapper" in warning_flags:
        plan.warnings.append("Normalized game folder wrapper (Fallout 76/Content/Data).")
    if "collapsed_data_data" in warning_flags:
        plan.warnings.append("Collapsed nested Data/Data/ path(s) to Data/.")
    if len(plan.variants) > 1:
        plan.warnings.append(
            f"Multiple variants/folders ({len(plan.variants)}) detected — choose which to install."
        )
    if has_strings:
        plan.warnings.append(
            "Contains loose Strings files — mismatched game patches can cause LOOKUP FAILED! Existing Strings will be backed up."
        )
    if unpacked_dirs and not any(e.target_kind == "ba2" for e in plan.entries):
        plan.warnings.append(
            f"Unpacked resource folders detected ({', '.join(sorted(unpacked_dirs))}) — preserved under Data/."
        )
    if plan.existing_config_conflicts:
        plan.warnings.append(
            f"Existing mod config(s) detected ({', '.join(plan.existing_config_conflicts[:4])}) — existing files will be backed up."
        )
    if plan.duplicate_targets:
        plan.warnings.append(
            f"Multiple files map to the same destination ({', '.join(plan.duplicate_targets[:3])}) — review selection."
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
        raise FileNotFoundError(f"Archive not found: {archive_path}")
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
    with tempfile.TemporaryDirectory(prefix="owlmanager76_scan_") as tmp_str:
        tmp = Path(tmp_str)
        _extract_to_temp(archive_path, tmp)
        return _classify_extracted_tree(archive_path, tmp, game_data_dir=game_data_dir)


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
        raise FileNotFoundError(f"Archive not found: {archive_path}")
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

    with tempfile.TemporaryDirectory(prefix="owlmanager76_") as tmp_str:
        tmp = Path(tmp_str)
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
                    result.installed_dlls.append(dst.name)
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
                    f"Cannot write {entry.target_rel} (is Fallout 76 running or folder read-only?): {exc}"
                ) from exc
            except OSError as exc:
                emit_exception(f"Copy failed for {entry.target_rel}", exc)
                raise RuntimeError(f"Failed copying {entry.target_rel}: {exc}") from exc

        _write_backup_manifest(game_root, stamp, archive_path.name, eff_policy, result)

        if not result.all_installed and not result.kept_existing_configs:
            detail = "; ".join(result.warnings) if result.warnings else "no .ba2, .strings, Data/ folder, config, or .dll files found"
            raise RuntimeError(f"Nothing installable in {archive_path.name}: {detail}")

    return result


def install_mod_archive(archive_path: Path, game_data_dir: Path) -> list[str]:
    """Backward-compatible wrapper returning installed .ba2 filenames (to register in Custom.ini)."""
    return install_mod_archive_detailed(archive_path, game_data_dir).installed_ba2s
