"""Mod installation event tracking, instance copy (Folder + Xbox/Game Pass), and broken-mod diagnostics."""

from __future__ import annotations

import datetime as _dt
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from .i18n import tr
from .archive_extract import (
    CONFIG_EXTS,
    ROOT_GAME_CONFIGS,
    ROOT_PROXY_DLLS,
    STRINGS_EXTS,
    InstallResult,
    _atomic_copy,
    _backup_existing_file,
    _find_subdir_ci,
    _unique_backup_stamp,
    _write_backup_manifest,
    detect_xscal_status,
    relocate_misplaced_xscal_dlls,
    resolve_xscal_dirs,
)
from .config import (
    GameProfile,
    default_ini_for_edition,
    discover_installs,
    prefs_ini_for_custom,
)
from .game_guard import ensure_game_closed
from .ini_manager import (
    backup_ini,
    is_disabled_archive,
    is_game_archive,
    load_ini_document,
    save_ini_document,
    save_load_order_snapshot,
    strip_archive_prefix,
)
from .logger import emit
from .paths import get_mod_registry_file

COMPANION_CONFIG_SUBDIRS: tuple[str, ...] = (
    "HUDModLoader",
    "MCM",
    "config",
    "configs",
    "settings",
)


def _norm_dir_key(path: Path | str) -> str:
    try:
        return os.path.normcase(os.path.normpath(str(Path(path).resolve())))
    except OSError:
        return os.path.normcase(os.path.normpath(str(path)))


def _dedup_strs(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        s = str(raw).replace("\\", "/").strip()
        if not s:
            continue
        low = s.lower()
        if low not in seen:
            seen.add(low)
            out.append(s)
    return out


# ── 1. Mod Installation Event Tracking (mod_registry.json) ──────────────────


@dataclass
class InstalledModRecord:
    record_id: str
    display_name: str
    game_domain: str = "fallout76"
    nexus_mod_id: int = 0
    nexus_file_id: int = 0
    archive_name: str = ""
    archive_path: str = ""
    archive_kept: bool = False
    installed_at: str = ""
    game_data_dir: str = ""
    ba2_files: list[str] = field(default_factory=list)
    xscal_plugins: list[str] = field(default_factory=list)
    dll_files: list[str] = field(default_factory=list)
    string_files: list[str] = field(default_factory=list)
    config_files: list[str] = field(default_factory=list)
    expected_configs: list[str] = field(default_factory=list)
    data_files: list[str] = field(default_factory=list)
    sidecar_configs: list[str] = field(default_factory=list)
    backup_stamp: str = ""


def load_mod_registry(registry_path: Path | None = None) -> list[InstalledModRecord]:
    path = registry_path or get_mod_registry_file()
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = raw.get("records", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    out: list[InstalledModRecord] = []
    for item in rows:
        if not isinstance(item, dict) or not item.get("record_id"):
            continue
        out.append(
            InstalledModRecord(
                record_id=str(item["record_id"]),
                display_name=str(item.get("display_name") or item.get("archive_name") or item["record_id"]),
                game_domain=str(item.get("game_domain") or "fallout76"),
                nexus_mod_id=int(item.get("nexus_mod_id") or 0),
                nexus_file_id=int(item.get("nexus_file_id") or 0),
                archive_name=str(item.get("archive_name") or ""),
                archive_path=str(item.get("archive_path") or ""),
                archive_kept=bool(item.get("archive_kept")),
                installed_at=str(item.get("installed_at") or ""),
                game_data_dir=str(item.get("game_data_dir") or ""),
                ba2_files=list(item.get("ba2_files") or []),
                xscal_plugins=list(item.get("xscal_plugins") or []),
                dll_files=list(item.get("dll_files") or []),
                string_files=list(item.get("string_files") or []),
                config_files=list(item.get("config_files") or []),
                expected_configs=list(item.get("expected_configs") or []),
                data_files=list(item.get("data_files") or []),
                sidecar_configs=list(item.get("sidecar_configs") or []),
                backup_stamp=str(item.get("backup_stamp") or ""),
            )
        )
    return out


def save_mod_registry(records: list[InstalledModRecord], registry_path: Path | None = None) -> Path:
    path = registry_path or get_mod_registry_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "updated_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "records": [asdict(r) for r in records],
    }
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise
    return path


def records_for_game_dir(records: list[InstalledModRecord], game_data_dir: Path) -> list[InstalledModRecord]:
    key = _norm_dir_key(game_data_dir)
    return [r for r in records if r.game_data_dir and _norm_dir_key(r.game_data_dir) == key]


def record_mod_install(
    game_data_dir: Path,
    install_result: InstallResult,
    *,
    display_name: str,
    archive_name: str,
    archive_path: Path | None = None,
    archive_kept: bool = False,
    nexus_mod_id: int = 0,
    nexus_file_id: int = 0,
    game_domain: str = "fallout76",
    registry_path: Path | None = None,
) -> InstalledModRecord:
    """Record or update an installed mod event with all unpacked files and configs."""
    rec_id = f"nexus:{nexus_mod_id}" if nexus_mod_id > 0 else f"local:{archive_name.lower()}"
    dir_key = _norm_dir_key(game_data_dir)
    expected_cfgs = _dedup_strs(list(install_result.installed_configs) + list(install_result.kept_existing_configs))
    new_rec = InstalledModRecord(
        record_id=rec_id,
        display_name=(display_name.strip() or archive_name or rec_id),
        game_domain=game_domain or "fallout76",
        nexus_mod_id=int(nexus_mod_id or 0),
        nexus_file_id=int(nexus_file_id or 0),
        archive_name=archive_name,
        archive_path=str(archive_path) if (archive_kept and archive_path is not None) else "",
        archive_kept=bool(archive_kept and archive_path is not None),
        installed_at=_dt.datetime.now().isoformat(timespec="seconds"),
        game_data_dir=str(game_data_dir),
        ba2_files=_dedup_strs(list(install_result.installed_ba2s)),
        xscal_plugins=_dedup_strs(list(install_result.installed_xscal_plugins)),
        dll_files=_dedup_strs(list(install_result.installed_dlls)),
        string_files=_dedup_strs(list(install_result.installed_strings)),
        config_files=expected_cfgs,
        expected_configs=expected_cfgs,
        data_files=_dedup_strs(list(install_result.installed_data_files)),
        sidecar_configs=_dedup_strs(list(install_result.sidecar_configs)),
        backup_stamp=install_result.backup_stamp,
    )

    records = load_mod_registry(registry_path)
    primary_ba2s = {x.lower() for x in new_rec.ba2_files}
    primary_xscal = {Path(x).name.lower() for x in new_rec.xscal_plugins}
    replaced = False
    for idx, existing in enumerate(records):
        if existing.game_data_dir and _norm_dir_key(existing.game_data_dir) != dir_key:
            continue
        same_id = existing.record_id.lower() == rec_id.lower()
        overlap_ba2 = bool(primary_ba2s and primary_ba2s.intersection(x.lower() for x in existing.ba2_files))
        overlap_xscal = bool(
            primary_xscal and primary_xscal.intersection(Path(x).name.lower() for x in existing.xscal_plugins)
        )
        if same_id or overlap_ba2 or overlap_xscal:
            records[idx] = new_rec
            replaced = True
            break
    if not replaced:
        records.append(new_rec)
    save_mod_registry(records, registry_path)
    emit("INFO", f"Tracked mod install: {new_rec.display_name} ({rec_id}) -> {len(new_rec.ba2_files)} BA2, {len(new_rec.xscal_plugins)} xScal, {len(new_rec.expected_configs)} config(s)")
    return new_rec


def find_mod_record_for_target(
    records: list[InstalledModRecord],
    target_name: str,
    game_data_dir: Path | None = None,
) -> InstalledModRecord | None:
    """Locate the InstalledModRecord matching a BA2, xScal plugin, root DLL, or mod name."""
    pool = records_for_game_dir(records, game_data_dir) if game_data_dir is not None else records
    clean = strip_archive_prefix(target_name).replace("\\", "/").strip()
    if not clean:
        return None
    low = clean.lower()
    if low.endswith(".disabled"):
        low = low[: -len(".disabled")]
    base_low = Path(low).name.lower()

    for rec in reversed(pool):
        if any(x.lower() == base_low or strip_archive_prefix(x).lower() == base_low for x in rec.ba2_files):
            return rec
        if any(
            x.replace("\\", "/").lower() == low or Path(x).name.lower() == base_low
            for x in rec.xscal_plugins
        ):
            return rec
        if any(Path(x).name.lower() == base_low for x in rec.dll_files):
            return rec
    for rec in reversed(pool):
        if rec.display_name.lower() == low or rec.archive_name.lower() == base_low:
            return rec
    return None


def link_existing_mods_to_registry(
    game_data_dir: Path,
    links: list[dict[str, object]],
    registry_path: Path | None = None,
) -> int:
    """Group and link pre-existing installed BA2/xScal/DLL files to Nexus mod IDs in mod_registry.json."""
    if not links:
        return 0
    dir_key = _norm_dir_key(game_data_dir)
    records = load_mod_registry(registry_path)
    grouped: dict[int, dict[str, object]] = {}
    for raw in links:
        mid = int(raw.get("nexus_mod_id") or 0)  # type: ignore[arg-type]
        if mid <= 0:
            continue
        tname = strip_archive_prefix(str(raw.get("target_name") or "").strip())
        if not tname:
            continue
        tkind = str(raw.get("target_kind") or "ba2").strip().lower()
        bucket = grouped.setdefault(
            mid,
            {
                "display_name": str(raw.get("display_name") or tname).strip() or tname,
                "game_domain": str(raw.get("game_domain") or "fallout76").strip() or "fallout76",
                "nexus_file_id": int(raw.get("nexus_file_id") or 0),  # type: ignore[arg-type]
                "ba2_files": [],
                "xscal_plugins": [],
                "dll_files": [],
            },
        )
        if not bucket["display_name"] and raw.get("display_name"):
            bucket["display_name"] = str(raw["display_name"]).strip()
        if int(raw.get("nexus_file_id") or 0) > int(bucket["nexus_file_id"]):  # type: ignore[arg-type]
            bucket["nexus_file_id"] = int(raw.get("nexus_file_id") or 0)  # type: ignore[arg-type]
        if tkind == "xscal":
            bucket["xscal_plugins"].append(tname)  # type: ignore[attr-defined]
        elif tkind == "dll":
            bucket["dll_files"].append(tname)  # type: ignore[attr-defined]
        else:
            bucket["ba2_files"].append(tname)  # type: ignore[attr-defined]

    if not grouped:
        return 0

    now_iso = _dt.datetime.now().isoformat(timespec="seconds")
    linked_count = 0
    for mid, info in grouped.items():
        rec_id = f"nexus:{mid}"
        existing_idx = -1
        for idx, ex in enumerate(records):
            if ex.game_data_dir and _norm_dir_key(ex.game_data_dir) != dir_key:
                continue
            if ex.nexus_mod_id == mid or ex.record_id.lower() == rec_id.lower():
                existing_idx = idx
                break
        if existing_idx >= 0:
            ex = records[existing_idx]
            ex.display_name = str(info["display_name"]) or ex.display_name
            ex.game_domain = str(info["game_domain"]) or ex.game_domain
            ex.nexus_mod_id = mid
            ex.nexus_file_id = int(info["nexus_file_id"]) or ex.nexus_file_id  # type: ignore[arg-type]
            ex.ba2_files = _dedup_strs(list(ex.ba2_files) + list(info["ba2_files"]))  # type: ignore[arg-type]
            ex.xscal_plugins = _dedup_strs(list(ex.xscal_plugins) + list(info["xscal_plugins"]))  # type: ignore[arg-type]
            ex.dll_files = _dedup_strs(list(ex.dll_files) + list(info["dll_files"]))  # type: ignore[arg-type]
            if not ex.installed_at:
                ex.installed_at = now_iso
        else:
            records.append(
                InstalledModRecord(
                    record_id=rec_id,
                    display_name=str(info["display_name"]),
                    game_domain=str(info["game_domain"]),
                    nexus_mod_id=mid,
                    nexus_file_id=int(info["nexus_file_id"]),  # type: ignore[arg-type]
                    installed_at=now_iso,
                    game_data_dir=str(game_data_dir),
                    ba2_files=_dedup_strs(list(info["ba2_files"])),  # type: ignore[arg-type]
                    xscal_plugins=_dedup_strs(list(info["xscal_plugins"])),  # type: ignore[arg-type]
                    dll_files=_dedup_strs(list(info["dll_files"])),  # type: ignore[arg-type]
                )
            )
        linked_count += 1

    save_mod_registry(records, registry_path)
    emit("INFO", f"Linked {linked_count} Nexus mod record(s) into mod_registry.json")
    return linked_count


def _resolve_tracked_path(rel_key: str, game_data_dir: Path, game_root: Path) -> Path:
    norm = rel_key.replace("\\", "/").lstrip("/")
    if norm.lower().startswith("data/"):
        sub = norm[5:]
        return game_data_dir.joinpath(*[p for p in sub.split("/") if p])
    if norm.lower().startswith("xscal/"):
        xscal_dir, plugins_dir, addr_lib_dir = resolve_xscal_dirs(game_data_dir)
        parts = [p for p in norm.split("/") if p]
        if len(parts) >= 2 and parts[1].lower() == "plugins":
            return plugins_dir.joinpath(*parts[2:])
        if len(parts) >= 2 and parts[1].lower() == "addresslibrary":
            return addr_lib_dir.joinpath(*parts[2:])
        return xscal_dir.joinpath(*parts[1:])
    if norm.lower().startswith("strings/"):
        return game_data_dir.joinpath(*[p for p in norm.split("/") if p])
    return game_root.joinpath(*[p for p in norm.split("/") if p])


# ── 2. Instance Copy & Xbox / Game Pass Migration ───────────────────────────


@dataclass
class CopyItem:
    category: str  # "INI & Load Order" | "BA2 Mod" | "xScal" | "Config" | "Strings & Data"
    label: str
    src: Path
    dst: Path
    size_bytes: int
    exists_at_dst: bool
    selected_default: bool = True
    note: str = ""


@dataclass
class InstanceCopyPlan:
    mode: str  # "folder" | "xbox"
    source_data_dir: Path
    source_ini_path: Path
    target_data_dir: Path
    target_ini_path: Path
    target_root_dir: Path
    items: list[CopyItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    load_order: list[str] = field(default_factory=list)
    xscal_plugins: dict[str, bool] = field(default_factory=dict)


@dataclass
class InstanceCopyResult:
    copied_files: list[str] = field(default_factory=list)
    backed_up_files: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    manifest_path: str = ""
    backup_dir: str = ""


def find_xbox_target(
    profiles: list[GameProfile],
    discovered: list[dict[str, str]] | None = None,
) -> tuple[str, str]:
    """Return (xbox_data_dir, project76_custom_ini_path) from profiles or live discovery."""
    for p in profiles:
        if (p.edition or "").lower() == "gamepass" and p.game_data_dir:
            return p.game_data_dir, (p.ini_path or str(default_ini_for_edition("gamepass")))
    insts = discovered if discovered is not None else discover_installs()
    for item in insts:
        if (item.get("edition") or "").lower() == "gamepass" and item.get("data_dir"):
            return item["data_dir"], item.get("ini_path") or str(default_ini_for_edition("gamepass"))
    return "", str(default_ini_for_edition("gamepass"))


def build_instance_copy_plan(
    source_data_dir: Path,
    source_ini_path: Path,
    load_order: list[str],
    *,
    mode: str,
    target_dir: Path,
    target_ini_path: Path | None = None,
    records: list[InstalledModRecord] | None = None,
) -> InstanceCopyPlan:
    """Build a deduplicated, inspectable copy plan for a saved folder instance or Xbox/Game Pass install."""
    eff_mode = "xbox" if mode == "xbox" else "folder"
    source_root = source_data_dir.parent
    src_prefs_ini = prefs_ini_for_custom(source_ini_path)

    if eff_mode == "folder":
        target_root = target_dir / "game_root"
        target_data = target_dir / "Data"
        target_ini_dir = target_dir / "inis"
        dst_custom_ini = target_ini_dir / source_ini_path.name
        dst_prefs_ini = target_ini_dir / src_prefs_ini.name
    else:
        target_data = target_dir
        target_root = target_dir.parent
        dst_custom_ini = target_ini_path or default_ini_for_edition("gamepass")
        dst_prefs_ini = prefs_ini_for_custom(dst_custom_ini)

    xst = detect_xscal_status(source_data_dir) if source_data_dir.is_dir() else None
    xscal_states = {p.name: p.enabled for p in xst.plugins} if xst else {}

    plan = InstanceCopyPlan(
        mode=eff_mode,
        source_data_dir=source_data_dir,
        source_ini_path=source_ini_path,
        target_data_dir=target_data,
        target_ini_path=dst_custom_ini,
        target_root_dir=target_root,
        load_order=list(load_order),
        xscal_plugins=xscal_states,
    )

    if eff_mode == "xbox" and source_data_dir.exists() and target_data.exists():
        if _norm_dir_key(source_data_dir) == _norm_dir_key(target_data):
            plan.warnings.append(tr("Source and target Xbox Data folders are identical!"))

    seen_pairs: set[tuple[str, str]] = set()

    def _add(category: str, label: str, src: Path, dst: Path, note: str = "", default_sel: bool = True) -> None:
        if not src.is_file():
            return
        pair_key = (_norm_dir_key(src), _norm_dir_key(dst))
        if pair_key in seen_pairs:
            return
        seen_pairs.add(pair_key)
        try:
            sz = src.stat().st_size
        except OSError:
            sz = 0
        plan.items.append(
            CopyItem(
                category=category,
                label=label,
                src=src,
                dst=dst,
                size_bytes=sz,
                exists_at_dst=dst.is_file(),
                selected_default=default_sel,
                note=note,
            )
        )

    # 1. Custom & Prefs INIs (never base game Fallout76.ini / Project76.ini)
    ini_note = tr("Translates {name} → {name2}", name=source_ini_path.name, name2=dst_custom_ini.name) if eff_mode == "xbox" else tr("Includes active & '*' disabled load order")
    _add("INI & Load Order", dst_custom_ini.name, source_ini_path, dst_custom_ini, note=ini_note)
    prefs_note = tr("Translates {name} → {name2}", name=src_prefs_ini.name, name2=dst_prefs_ini.name) if eff_mode == "xbox" else tr("Display & visual preferences")
    _add("INI & Load Order", dst_prefs_ini.name, src_prefs_ini, dst_prefs_ini, note=prefs_note)

    # 2. BA2s listed in load order (active & '*' disabled)
    for entry in load_order:
        base = strip_archive_prefix(entry)
        if not base or is_game_archive(base):
            continue
        state_note = tr("Disabled (*) in load order") if is_disabled_archive(entry) else tr("Active in load order")
        _add("BA2 Mod", base, source_data_dir / base, target_data / base, note=state_note)

    # 3. xScal core + AddressLibrary + Plugins
    if xst is not None:
        dxgi_src = source_root / "dxgi.dll"
        if dxgi_src.is_file():
            note = tr("xScal core loader (Game Pass uses gamepass AddressLibrary .bin!)") if eff_mode == "xbox" else tr("xScal core loader")
            if eff_mode == "xbox":
                plan.warnings.append(tr("Xbox / Game Pass needs the Game Pass Address Library (.bin) if copying xScal dxgi.dll."))
            _add("xScal", "dxgi.dll", dxgi_src, target_root / "dxgi.dll", note=note)
        xini_src = source_root / "xscal.ini"
        if xini_src.is_file():
            _add("xScal", "xscal.ini", xini_src, target_root / "xscal.ini", note="xScal core config")

        _, src_plug_dir, src_addr_dir = resolve_xscal_dirs(source_data_dir)
        if src_addr_dir.is_dir():
            for af in sorted(src_addr_dir.rglob("*"), key=lambda p: p.as_posix().lower()):
                if af.is_file():
                    rel = af.relative_to(src_addr_dir)
                    _add("xScal", f"XSCAL/AddressLibrary/{rel.as_posix()}", af, target_data / "XSCAL" / "AddressLibrary" / rel, note="Address Library")
        if src_plug_dir.is_dir():
            for pf in sorted(src_plug_dir.rglob("*"), key=lambda p: p.as_posix().lower()):
                if pf.is_file():
                    rel = pf.relative_to(src_plug_dir)
                    cat = "Config" if pf.suffix.lower() in CONFIG_EXTS else "xScal"
                    note = tr("Plugin config") if cat == "Config" else (tr("Disabled plugin") if pf.name.lower().endswith(".disabled") else tr("xScal plugin"))
                    _add(cat, f"XSCAL/Plugins/{rel.as_posix()}", pf, target_data / "XSCAL" / "Plugins" / rel, note=note)

    # 4. Tracked files from mod_registry.json
    src_records = records_for_game_dir(records or [], source_data_dir)
    for rec in src_records:
        for b in rec.ba2_files:
            base = strip_archive_prefix(b)
            _add("BA2 Mod", base, source_data_dir / base, target_data / base, note=tr("Tracked from {display_name}", display_name=rec.display_name))
        for d in rec.dll_files:
            _add("xScal" if d.lower() in ROOT_PROXY_DLLS else "Strings & Data", d, source_root / d, target_root / d, note=tr("Tracked from {display_name}", display_name=rec.display_name))
        for s in rec.string_files:
            src_s = _resolve_tracked_path(f"Data/{s}", source_data_dir, source_root)
            _add("Strings & Data", f"Data/{s}", src_s, target_data / Path(*s.split("/")), note=tr("Tracked from {display_name}", display_name=rec.display_name))
        for c in rec.config_files:
            src_c = _resolve_tracked_path(c, source_data_dir, source_root)
            if c.lower().startswith("data/"):
                sub = c[5:]
                dst_c = target_data / Path(*[p for p in sub.split("/") if p])
            else:
                dst_c = target_root / Path(*[p for p in c.split("/") if p])
            _add("Config", c, src_c, dst_c, note=tr("Tracked config ({display_name})", display_name=rec.display_name))
        for df in rec.data_files:
            src_d = _resolve_tracked_path(f"Data/{df}", source_data_dir, source_root)
            _add("Strings & Data", f"Data/{df}", src_d, target_data / Path(*df.split("/")), note=tr("Tracked from {display_name}", display_name=rec.display_name))

    # 5. Untracked companion mod configs under known Data subfolders
    for sub_name in COMPANION_CONFIG_SUBDIRS:
        sub_dir = _find_subdir_ci(source_data_dir, sub_name)
        if not sub_dir or not sub_dir.is_dir():
            continue
        for cf in sorted(sub_dir.rglob("*"), key=lambda p: p.as_posix().lower()):
            if cf.is_file() and cf.suffix.lower() in CONFIG_EXTS:
                rel = cf.relative_to(source_data_dir)
                _add("Config", f"Data/{rel.as_posix()}", cf, target_data / rel, note=tr("Companion mod config"))

    return plan


def execute_instance_copy(
    plan: InstanceCopyPlan,
    selected_items: list[CopyItem],
    *,
    backup_existing: bool = True,
    progress_cb: Callable[[int, str], None] | None = None,
    registry_path: Path | None = None,
) -> InstanceCopyResult:
    """Execute selected CopyItems atomically with backups and optional manifest/registry cloning."""
    ensure_game_closed()
    res = InstanceCopyResult()
    backup_root = plan.target_root_dir if plan.mode == "xbox" else plan.target_data_dir.parent
    stamp = _unique_backup_stamp(backup_root)
    bak_tracker = InstallResult()
    total = max(1, len(selected_items))

    for idx, item in enumerate(selected_items, start=1):
        if progress_cb is not None:
            progress_cb(int((idx - 1) * 100 / total), tr("[{idx}/{total}] Copying {label}...", idx=idx, total=total, label=item.label))
        try:
            if not item.src.is_file():
                res.errors.append(tr("Source missing: {label}", label=item.label))
                continue
            if backup_existing and item.dst.is_file():
                if item.category == "INI & Load Order":
                    bp = backup_ini(item.dst)
                    res.backed_up_files.append(str(bp))
                else:
                    _backup_existing_file(item.dst, backup_root, stamp, bak_tracker)
            _atomic_copy(item.src, item.dst)
            res.copied_files.append(item.label)
        except Exception as exc:
            res.errors.append(f"{item.label}: {exc}")

    if bak_tracker.backed_up_files:
        _write_backup_manifest(backup_root, stamp, f"instance_copy_{plan.mode}", "backup_and_replace", bak_tracker)
        res.backed_up_files.extend(bak_tracker.backed_up_files)
        res.backup_dir = bak_tracker.backup_dir

    if plan.mode == "folder":
        inst_root = plan.target_data_dir.parent
        inst_root.mkdir(parents=True, exist_ok=True)
        mf_path = inst_root / "instance_manifest.json"
        snap_path = inst_root / "load_order_snapshot.json"
        payload = {
            "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
            "source_data_dir": str(plan.source_data_dir),
            "source_ini_path": str(plan.source_ini_path),
            "load_order": list(plan.load_order),
            "xscal_plugins": dict(plan.xscal_plugins),
            "copied_files": list(res.copied_files),
            "errors": list(res.errors),
        }
        tmp = mf_path.with_name(f".{mf_path.name}.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, mf_path)
        save_load_order_snapshot(
            snap_path,
            plan.load_order,
            name=f"Instance ({inst_root.name})",
            xscal_plugins=plan.xscal_plugins,
        )
        res.manifest_path = str(mf_path)
    elif plan.mode == "xbox" and res.copied_files:
        # Clone tracked mod records onto the Xbox target Data dir so broken-mod detection works there too
        try:
            all_recs = load_mod_registry(registry_path)
            src_recs = records_for_game_dir(all_recs, plan.source_data_dir)
            dst_key = _norm_dir_key(plan.target_data_dir)
            if src_recs:
                kept = [r for r in all_recs if _norm_dir_key(r.game_data_dir) != dst_key]
                for sr in src_recs:
                    cloned = InstalledModRecord(**asdict(sr))
                    cloned.game_data_dir = str(plan.target_data_dir)
                    kept.append(cloned)
                save_mod_registry(kept, registry_path)
        except Exception as exc:
            emit("WARN", f"Could not clone mod records to Xbox profile: {exc}")

    if progress_cb is not None:
        progress_cb(100, tr("Copied {count} file(s).", count=len(res.copied_files)))
    return res


INSTANCE_MANIFEST_NAME = "instance_manifest.json"
_IMPORT_SKIP_DIRS = {"_owlmanager76_backups", "__pycache__"}


def is_exported_instance_dir(path: Path) -> bool:
    """True for a folder made by 'Save a copy to a folder...' (or one that looks like it)."""
    if not path.is_dir():
        return False
    if (path / INSTANCE_MANIFEST_NAME).is_file():
        return True
    return (path / "Data").is_dir() and ((path / "inis").is_dir() or (path / "game_root").is_dir())


def read_instance_manifest(instance_dir: Path) -> dict[str, object]:
    """Return the saved manifest of an exported instance, or {} when it is missing or unreadable."""
    mf = instance_dir / INSTANCE_MANIFEST_NAME
    try:
        data = json.loads(mf.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _iter_instance_files(base: Path) -> list[Path]:
    """Regular files under base, never following links and skipping backup folders."""
    out: list[Path] = []
    if not base.is_dir() or base.is_symlink():
        return out
    base_res = base.resolve()
    for root, dirs, files in os.walk(base, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d.lower() not in _IMPORT_SKIP_DIRS and not (Path(root) / d).is_symlink())
        for name in sorted(files):
            p = Path(root) / name
            if p.is_symlink() or not p.is_file():
                continue
            try:
                p.resolve().relative_to(base_res)
            except ValueError:
                continue
            out.append(p)
    return out


def build_instance_import_plan(
    instance_dir: Path,
    target_data_dir: Path,
    target_ini_path: Path,
) -> InstanceCopyPlan:
    """Plan restoring an exported instance folder into the active game (the reverse of a folder copy).

    INIs are renamed to the target edition's names, so a Steam export can be imported into Game Pass.
    """
    target_root = target_data_dir.parent
    manifest = read_instance_manifest(instance_dir)
    raw_order = manifest.get("load_order")
    load_order = [str(x) for x in raw_order] if isinstance(raw_order, list) else []
    raw_xs = manifest.get("xscal_plugins")
    xscal_states = {str(k): bool(v) for k, v in raw_xs.items()} if isinstance(raw_xs, dict) else {}
    plan = InstanceCopyPlan(
        mode="import",
        source_data_dir=instance_dir / "Data",
        source_ini_path=instance_dir / "inis" / target_ini_path.name,
        target_data_dir=target_data_dir,
        target_ini_path=target_ini_path,
        target_root_dir=target_root,
        load_order=load_order,
        xscal_plugins=xscal_states,
    )
    if not is_exported_instance_dir(instance_dir):
        plan.warnings.append(tr("This folder is not an OwlManager76 instance (no Data, inis or instance_manifest.json)."))
        return plan
    if not manifest:
        plan.warnings.append(tr("No instance_manifest.json found; importing the files that are there."))
    if _norm_dir_key(instance_dir / "Data") == _norm_dir_key(target_data_dir):
        plan.warnings.append(tr("The instance folder is the active game folder. Pick another folder."))
        return plan

    def _add(category: str, label: str, src: Path, dst: Path, note: str = "", default_sel: bool = True) -> None:
        try:
            sz = src.stat().st_size
        except OSError:
            sz = 0
        plan.items.append(CopyItem(category, label, src, dst, sz, dst.is_file(), default_sel, note))

    # 1. INIs, renamed to this edition's Custom / Prefs names
    dst_prefs = prefs_ini_for_custom(target_ini_path)
    for f in _iter_instance_files(instance_dir / "inis"):
        low = f.name.lower()
        if f.parent != instance_dir / "inis" or f.suffix.lower() != ".ini":
            continue
        if low.endswith("custom.ini"):
            _add("INI & Load Order", f.name, f, target_ini_path, tr("Restores load order into {name}", name=target_ini_path.name))
        elif low.endswith("prefs.ini"):
            _add("INI & Load Order", f.name, f, dst_prefs, tr("Display & visual preferences → {name}", name=dst_prefs.name))

    # 2. Data/ files (BA2s, strings, XSCAL plugins, configs)
    data_src = instance_dir / "Data"
    for f in _iter_instance_files(data_src):
        rel = f.relative_to(data_src)
        low = f.name.lower()
        parts_low = [p.lower() for p in rel.parts]
        if low.endswith(".ba2"):
            cat = "BA2 Mod"
        elif parts_low and parts_low[0] == "xscal":
            cat = "Config" if f.suffix.lower() in CONFIG_EXTS else "xScal"
        elif f.suffix.lower() in CONFIG_EXTS:
            cat = "Config"
        else:
            cat = "Strings & Data"
        _add(cat, f"Data/{rel.as_posix()}", f, target_data_dir / rel)

    # 3. game_root/ files (dxgi.dll, xscal.ini, plugin DLLs next to Fallout76.exe)
    root_src = instance_dir / "game_root"
    for f in _iter_instance_files(root_src):
        rel = f.relative_to(root_src)
        if f.name.lower() in PROTECTED_IMPORT_ROOT_FILES:
            continue
        is_dll = f.suffix.lower() == ".dll"
        note = tr("DLL next to Fallout76.exe. Only import instances you made or trust.") if is_dll else ""
        cat = "xScal" if (f.name.lower() in ROOT_PROXY_DLLS or f.name.lower() == "xscal.ini") else ("Config" if f.suffix.lower() in CONFIG_EXTS else "Strings & Data")
        _add(cat, rel.as_posix(), f, target_root / rel, note)

    if not plan.items:
        plan.warnings.append(tr("Nothing to import was found in this folder."))
    return plan


# Never written by an import, whatever an instance folder holds
PROTECTED_IMPORT_ROOT_FILES = {"fallout76.exe", "project76_gamepass.exe", "fallout76.ini", "project76.ini"}


# ── 3. Broken Mod Detection & Safe Auto-Fix ─────────────────────────────────


@dataclass
class ModIssue:
    code: str
    severity: str  # "ERROR" | "WARN"
    mod_name: str
    title: str
    detail: str
    path: str = ""
    fix_action: str = ""
    auto_fixable: bool = False


def _is_valid_ba2(path: Path) -> bool:
    try:
        if path.stat().st_size < 16:
            return False
        with path.open("rb") as fh:
            return fh.read(4) == b"BTDX"
    except OSError:
        return False


def scan_broken_mods(
    game_data_dir: Path,
    ini_path: Path,
    load_order: list[str],
    records: list[InstalledModRecord] | None = None,
) -> list[ModIssue]:
    """Detect missing/corrupt BA2s, wrong placements, missing configs, xScal issues & broken INI invalidation."""
    issues: list[ModIssue] = []
    if not game_data_dir.is_dir():
        return issues
    game_root = game_data_dir.parent

    present_ba2: dict[str, Path] = {}
    try:
        for p in game_data_dir.iterdir():
            if p.is_file() and p.suffix.lower() == ".ba2":
                present_ba2[p.name.lower()] = p
    except OSError:
        pass

    missing_ba2_low: set[str] = set()
    for entry in load_order:
        base = strip_archive_prefix(entry)
        if not base:
            continue
        low = base.lower()
        if low not in present_ba2:
            missing_ba2_low.add(low)
            issues.append(
                ModIssue(
                    code="missing_ba2",
                    severity="ERROR",
                    mod_name=base,
                    title=tr("Missing BA2 Archive"),
                    detail=tr("Listed in {name} ({entry}) but not found in Data/.", name=ini_path.name, entry=entry),
                    path=str(game_data_dir / base),
                    fix_action="reinstall_mod",
                    auto_fixable=False,
                )
            )
        elif not is_game_archive(base) and not _is_valid_ba2(present_ba2[low]):
            issues.append(
                ModIssue(
                    code="corrupt_ba2",
                    severity="ERROR",
                    mod_name=base,
                    title=tr("Corrupt or Empty BA2"),
                    detail=tr("{base} is empty or missing the BTDX BA2 header.", base=base),
                    path=str(present_ba2[low]),
                    fix_action="reinstall_mod",
                    auto_fixable=False,
                )
            )

    # Wrong placement: nested Data/Data/
    nested_data = _find_subdir_ci(game_data_dir, "data")
    if nested_data and nested_data.is_dir():
        nested_files = [p for p in nested_data.rglob("*") if p.is_file()]
        if nested_files:
            issues.append(
                ModIssue(
                    code="wrong_placement",
                    severity="ERROR",
                    mod_name="Data/Data",
                    title=tr("Nested Data/Data Folder"),
                    detail=tr("Found {count} file(s) inside Data/Data/ — game ignores this path.", count=len(nested_files)),
                    path=str(nested_data),
                    fix_action="flatten_data_data",
                    auto_fixable=True,
                )
            )

    # Wrong placement: non-vanilla .ba2 in game_root
    try:
        for p in sorted(game_root.iterdir(), key=lambda x: x.name.lower()):
            if p.is_file() and p.suffix.lower() == ".ba2" and not is_game_archive(p.name):
                issues.append(
                    ModIssue(
                        code="wrong_placement",
                        severity="ERROR",
                        mod_name=p.name,
                        title=tr("BA2 in Game Root (Wrong Folder)"),
                        detail=tr("{name} is next to Fallout76.exe instead of Data/.", name=p.name),
                        path=str(p),
                        fix_action="move_root_ba2",
                        auto_fixable=True,
                    )
                )
    except OSError:
        pass

    # Wrong placement: dxgi.dll / xscal.ini inside Data/
    try:
        for p in sorted(game_data_dir.iterdir(), key=lambda x: x.name.lower()):
            if not p.is_file():
                continue
            low = p.name.lower()
            if low in ("dxgi.dll", "xscal.ini") or low in ROOT_GAME_CONFIGS:
                issues.append(
                    ModIssue(
                        code="wrong_placement",
                        severity="ERROR",
                        mod_name=p.name,
                        title=tr("xScal Core File Inside Data/"),
                        detail=tr("{name} must live next to Fallout76.exe (game root), not inside Data/.", name=p.name),
                        path=str(p),
                        fix_action="move_data_xscal_core",
                        auto_fixable=True,
                    )
                )
            elif p.suffix.lower() in STRINGS_EXTS:
                issues.append(
                    ModIssue(
                        code="wrong_placement",
                        severity="ERROR",
                        mod_name=p.name,
                        title=tr("Loose Strings Outside Data/Strings/"),
                        detail=tr("{name} is directly inside Data/ instead of Data/Strings/.", name=p.name),
                        path=str(p),
                        fix_action="move_loose_strings",
                        auto_fixable=True,
                    )
                )
    except OSError:
        pass

    # xScal status & misplaced DLLs
    xst = detect_xscal_status(game_data_dir)
    if xst.misplaced_dlls:
        names = ", ".join(p.name for p in xst.misplaced_dlls[:5])
        issues.append(
            ModIssue(
                code="wrong_placement",
                severity="ERROR",
                mod_name=tr("xScal Plugins"),
                title=tr("Misplaced xScal Plugin DLL(s)"),
                detail=tr("{count} plugin DLL(s) in Data/ or Data/Plugins/ instead of Data/XSCAL/Plugins/: {names}", count=len(xst.misplaced_dlls), names=names),
                path=str(xst.misplaced_dlls[0]),
                fix_action="relocate_xscal_dlls",
                auto_fixable=True,
            )
        )
    enabled_plugins = [p for p in xst.plugins if p.enabled]
    if enabled_plugins and not xst.core_installed:
        issues.append(
            ModIssue(
                code="xscal_missing_core",
                severity="ERROR",
                mod_name="xScal (#4183)",
                title=tr("xScal Core Missing"),
                detail=tr("{count} enabled xScal plugin(s) found, but dxgi.dll is missing from game root.", count=len(enabled_plugins)),
                path=str(game_root / "dxgi.dll"),
                fix_action="install_xscal",
                auto_fixable=False,
            )
        )
    elif enabled_plugins and xst.core_installed and not xst.address_library_files:
        issues.append(
            ModIssue(
                code="xscal_missing_addrlib",
                severity="WARN",
                mod_name="xScal AddressLibrary",
                title=tr("xScal Address Library Missing"),
                detail=tr("No .bin file found in Data/XSCAL/AddressLibrary/. Launch the game or install the matching Address Library."),
                path=str(resolve_xscal_dirs(game_data_dir)[2]),
                fix_action="",
                auto_fixable=False,
            )
        )

    # INI archive invalidation check
    has_active_mods = any(not is_disabled_archive(x) and strip_archive_prefix(x) for x in load_order)
    if has_active_mods and ini_path.is_file():
        doc = load_ini_document(ini_path)
        inv = (doc.get("Archive", "bInvalidateOlderFiles") or "").strip()
        dirs_final = (doc.get("Archive", "sResourceDataDirsFinal") or "").strip()
        if inv != "1" or dirs_final != "":
            issues.append(
                ModIssue(
                    code="missing_invalidation",
                    severity="ERROR",
                    mod_name=ini_path.name,
                    title=tr("Archive Invalidation Misconfigured"),
                    detail=tr("Expected bInvalidateOlderFiles=1 and empty sResourceDataDirsFinal (got '{inv}' / '{dirs_final}').", inv=inv, dirs_final=dirs_final),
                    path=str(ini_path),
                    fix_action="repair_ini_invalidation",
                    auto_fixable=True,
                )
            )

    # Tracked mod integrity & missing configs
    for rec in records_for_game_dir(records or [], game_data_dir):
        for cfg_key in rec.expected_configs:
            dst = _resolve_tracked_path(cfg_key, game_data_dir, game_root)
            if not dst.is_file():
                issues.append(
                    ModIssue(
                        code="missing_config",
                        severity="WARN",
                        mod_name=rec.display_name,
                        title=tr("Missing Mod Config File"),
                        detail=tr("Expected config '{cfg_key}' installed with this mod is missing.", cfg_key=cfg_key),
                        path=str(dst),
                        fix_action="reinstall_mod",
                        auto_fixable=False,
                    )
                )
        for b in rec.ba2_files:
            base = strip_archive_prefix(b)
            if base.lower() not in present_ba2 and base.lower() not in missing_ba2_low:
                issues.append(
                    ModIssue(
                        code="missing_tracked_file",
                        severity="WARN",
                        mod_name=rec.display_name,
                        title=tr("Missing Tracked BA2"),
                        detail=tr("Tracked archive '{base}' is missing from Data/.", base=base),
                        path=str(game_data_dir / base),
                        fix_action="reinstall_mod",
                        auto_fixable=False,
                    )
                )
        for xp in rec.xscal_plugins:
            dst_on = _resolve_tracked_path(xp, game_data_dir, game_root)
            dst_off = dst_on.with_name(f"{dst_on.name}.disabled")
            if not dst_on.is_file() and not dst_off.is_file():
                issues.append(
                    ModIssue(
                        code="missing_tracked_file",
                        severity="WARN",
                        mod_name=rec.display_name,
                        title=tr("Missing Tracked xScal Plugin"),
                        detail=tr("Tracked plugin '{xp}' is missing.", xp=xp),
                        path=str(dst_on),
                        fix_action="reinstall_mod",
                        auto_fixable=False,
                    )
                )
        for s_rel in rec.string_files:
            dst_s = _resolve_tracked_path(f"Data/{s_rel}", game_data_dir, game_root)
            if not dst_s.is_file():
                issues.append(
                    ModIssue(
                        code="missing_tracked_file",
                        severity="WARN",
                        mod_name=rec.display_name,
                        title=tr("Missing Tracked Strings File"),
                        detail=tr("Tracked file 'Data/{s_rel}' is missing.", s_rel=s_rel),
                        path=str(dst_s),
                        fix_action="reinstall_mod",
                        auto_fixable=False,
                    )
                )
        for sc_key in rec.sidecar_configs:
            dst_sc = _resolve_tracked_path(sc_key, game_data_dir, game_root)
            if dst_sc.is_file():
                issues.append(
                    ModIssue(
                        code="sidecar_config",
                        severity="WARN",
                        mod_name=rec.display_name,
                        title=tr("Unmerged Config Update (.new)"),
                        detail=tr("Sidecar config '{sc_key}' exists — review & merge into your active config.", sc_key=sc_key),
                        path=str(dst_sc),
                        fix_action="",
                        auto_fixable=False,
                    )
                )

    # Loose Strings advisory (single grouped warning)
    strings_dir = _find_subdir_ci(game_data_dir, "strings")
    if strings_dir and strings_dir.is_dir():
        try:
            str_files = [p for p in strings_dir.iterdir() if p.is_file() and p.suffix.lower() in STRINGS_EXTS]
        except OSError:
            str_files = []
        if str_files:
            issues.append(
                ModIssue(
                    code="loose_strings_warning",
                    severity="WARN",
                    mod_name="Data/Strings",
                    title=tr("Loose Strings Present (Patch Advisory)"),
                    detail=tr("{count} loose .strings file(s) found — update or remove after game patches if you see LOOKUP FAILED!", count=len(str_files)),
                    path=str(strings_dir),
                    fix_action="",
                    auto_fixable=False,
                )
            )

    issues.sort(key=lambda i: (0 if i.severity == "ERROR" else 1, i.mod_name.lower(), i.title.lower()))
    return issues


def fix_broken_mod_issue(issue: ModIssue, game_data_dir: Path, ini_path: Path) -> str:
    """Apply a safe, backed-up auto-fix for a ModIssue. Returns human-readable summary."""
    ensure_game_closed()
    game_root = game_data_dir.parent
    stamp = _unique_backup_stamp(game_root)
    bak_res = InstallResult()

    if issue.fix_action == "relocate_xscal_dlls":
        moved = relocate_misplaced_xscal_dlls(game_data_dir)
        return tr("Relocated {count} file(s) into Data/XSCAL/Plugins/.", count=len(moved))

    if issue.fix_action == "move_root_ba2":
        src = Path(issue.path)
        if not src.is_file():
            return tr("File already moved.")
        dst = game_data_dir / src.name
        if dst.is_file():
            _backup_existing_file(dst, game_root, stamp, bak_res)
        _atomic_copy(src, dst)
        src.unlink()
        _write_backup_manifest(game_root, stamp, "fix_root_ba2", "backup_and_replace", bak_res)
        return tr("Moved {name} to Data/.", name=src.name)

    if issue.fix_action == "move_data_xscal_core":
        src = Path(issue.path)
        if not src.is_file():
            return tr("File already moved.")
        dst = game_root / src.name
        if dst.is_file():
            _backup_existing_file(dst, game_root, stamp, bak_res)
        _atomic_copy(src, dst)
        src.unlink()
        _write_backup_manifest(game_root, stamp, "fix_xscal_core", "backup_and_replace", bak_res)
        return tr("Moved {name} to game root.", name=src.name)

    if issue.fix_action == "move_loose_strings":
        src = Path(issue.path)
        if not src.is_file():
            return tr("File already moved.")
        dst = game_data_dir / "Strings" / src.name
        if dst.is_file():
            _backup_existing_file(dst, game_root, stamp, bak_res)
        _atomic_copy(src, dst)
        src.unlink()
        _write_backup_manifest(game_root, stamp, "fix_loose_strings", "backup_and_replace", bak_res)
        return tr("Moved {name} to Data/Strings/.", name=src.name)

    if issue.fix_action == "flatten_data_data":
        nested = _find_subdir_ci(game_data_dir, "data")
        if not nested or not nested.is_dir():
            return tr("Data/Data/ already clean.")
        moved_cnt = 0
        for src in sorted((p for p in nested.rglob("*") if p.is_file()), key=lambda p: p.as_posix().lower()):
            rel = src.relative_to(nested)
            dst = game_data_dir / rel
            if dst.is_file():
                _backup_existing_file(dst, game_root, stamp, bak_res)
            _atomic_copy(src, dst)
            src.unlink()
            moved_cnt += 1
        for d in sorted((p for p in nested.rglob("*") if p.is_dir()), reverse=True):
            try:
                d.rmdir()
            except OSError:
                pass
        try:
            nested.rmdir()
        except OSError:
            pass
        _write_backup_manifest(game_root, stamp, "flatten_data_data", "backup_and_replace", bak_res)
        return tr("Flattened {moved_cnt} file(s) from Data/Data/ into Data/.", moved_cnt=moved_cnt)

    if issue.fix_action == "repair_ini_invalidation":
        doc = load_ini_document(ini_path)
        doc.set("Archive", "bInvalidateOlderFiles", "1")
        doc.set("Archive", "sResourceDataDirsFinal", "")
        bak = save_ini_document(ini_path, doc, make_backup=True)
        return tr("Repaired archive invalidation in {name}", name=ini_path.name) + (tr(" (backup: {name})", name=bak.name) if bak else "")

    return tr("No automatic fix available for this issue.")
