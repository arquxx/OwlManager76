"""Bethesda Fallout 76 INI parser/editor & resource-list manager.

Incorporates battle-tested patterns from FelisDiligens/QuickConfiguration2 (feature/ini-parser):
- UTF-8 BOM handling (utf-8-sig) and CRLF line-ending fidelity
- Case-insensitive duplicate section merging ([GamePlay] / [Gameplay])
- Full comment preservation (whole-line, inline on headers/keys, blank lines, trailing EOF)
- Safe read-only bypass + restore on save
- Typed accessors, error context snippets, and resource-list hygiene helpers
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import stat
from dataclasses import dataclass, field
from pathlib import Path

from .game_guard import ensure_game_closed
from .i18n import tr
from .text_encoding import decode_text, encode_text

SECTION_HEADER = "[archive]"
KEY_LIST = "sresourceindexfilelist"
KEY_LEGACY_LIST = "sresourcearchive2list"
ARCHIVE_LIST_KEYS = frozenset({KEY_LIST, KEY_LEGACY_LIST})
KEY_INVALIDATE = "binvalidateolderfiles"
KEY_DATA_DIRS = "sresourcedatadirsfinal"

VANILLA_PREFIX = "seventysix - "

# Curated basic INI tweaks (section, key, label, default_value)
BASIC_TWEAKS: list[tuple[str, str, str, str]] = [
    ("General", "sIntroSequence", "Skip intro videos", ""),
    ("General", "uMainMenuDelayBeforeAllowSkip", "Instant main menu skip", "0"),
    ("General", "bSkipSplash", "Skip splash screen", "1"),
    ("General", "bAlwaysActive", "Keep game active when unfocused", "1"),
    ("Display", "iSize W", "Screen width px (Prefs INI)", "1920"),
    ("Display", "iSize H", "Screen height px (Prefs INI)", "1080"),
    ("Display", "bFull Screen", "Exclusive Fullscreen (Prefs INI)", "0"),
    ("Display", "bBorderless", "Borderless Window (Prefs INI)", "1"),
    ("Display", "bMaximizeWindow", "Maximize window (Prefs INI)", "0"),
    ("Display", "iMaxAnisotropy", "Anisotropic filtering (Prefs INI)", "16"),
    ("Display", "iPresentInterval", "VSync (0=off, 1=on)", "0"),
    ("Display", "fDefaultWorldFOV", "World FOV", "100"),
    ("Camera", "fDefault1stPersonFOV", "1st-Person FOV", "100"),
    ("Camera", "f3rdPersonAimFOV", "3rd-Person Aim FOV", "110"),
    ("ImageSpace", "bDoDepthOfField", "Depth of Field (0=off)", "0"),
    ("ImageSpace", "bMBEnable", "Motion Blur (0=off)", "0"),
    ("ImageSpace", "bLensFlare", "Lens Flare (0=off)", "0"),
    ("ScreenSplatter", "bBloodSplatterEnabled", "Blood Splatter (0=off)", "0"),
    ("Grass", "bAllowCreateGrass", "Enable Grass (0=off)", "1"),
    ("Controls", "bMouseAcceleration", "Mouse Acceleration (0=off)", "0"),
]


class IniParseError(ValueError):
    """Raised when an INI file contains a malformed line."""

    def __init__(self, message: str, line_num: int = 0) -> None:
        super().__init__(message)
        self.line_num = line_num


@dataclass
class IniEntry:
    kind: str  # "kv" | "comment" | "blank"
    key: str = ""
    value: str = ""
    inline_comment: str = ""
    raw: str = ""


@dataclass
class IniSection:
    name: str
    inline_comment: str = ""
    entries: list[IniEntry] = field(default_factory=list)


@dataclass
class IniDocument:
    """Round-trip comment-preserving INI model with duplicate-section merging."""

    preamble: list[str] = field(default_factory=list)
    sections: list[IniSection] = field(default_factory=list)
    trailing_lines: list[str] = field(default_factory=list)
    newline: str = "\r\n"
    encoding: str = "utf-8"

    def find_section(self, name: str) -> IniSection | None:
        low = name.strip().lower()
        for sec in self.sections:
            if sec.name.lower() == low:
                return sec
        return None

    def ensure_section(self, name: str) -> IniSection:
        existing = self.find_section(name)
        if existing is not None:
            return existing
        sec = IniSection(name=name.strip())
        self.sections.append(sec)
        return sec

    def get(self, section: str, key: str, default: str | None = None) -> str | None:
        sec = self.find_section(section)
        if sec is None:
            return default
        k_low = key.strip().lower()
        for entry in sec.entries:
            if entry.kind == "kv" and entry.key.lower() == k_low:
                return entry.value
        return default

    def set(self, section: str, key: str, value: str) -> bool:
        """Set key in section (preserving inline comment). Returns True if value changed/added."""
        sec = self.ensure_section(section)
        k_clean = key.strip()
        k_low = k_clean.lower()
        val_str = str(value)

        matched: IniEntry | None = None
        new_entries: list[IniEntry] = []
        changed = False
        for entry in sec.entries:
            if entry.kind == "kv" and entry.key.lower() == k_low:
                if matched is None:
                    if entry.value != val_str:
                        entry.value = val_str
                        changed = True
                    matched = entry
                    new_entries.append(entry)
                else:
                    # Deduplicate repeated key inside same section; keep any inline comment as standalone
                    if entry.inline_comment:
                        new_entries.append(IniEntry(kind="comment", raw=entry.inline_comment.lstrip()))
                    changed = True
                continue
            new_entries.append(entry)

        sec.entries = new_entries
        if matched is None:
            sec.entries.append(IniEntry(kind="kv", key=k_clean, value=val_str))
            return True
        return changed

    def delete_key(self, section: str, key: str) -> bool:
        """Delete key from section while preserving any inline comment as a standalone comment."""
        sec = self.find_section(section)
        if sec is None:
            return False
        k_low = key.strip().lower()
        new_entries: list[IniEntry] = []
        removed = False
        for entry in sec.entries:
            if entry.kind == "kv" and entry.key.lower() == k_low:
                removed = True
                if entry.inline_comment:
                    new_entries.append(IniEntry(kind="comment", raw=entry.inline_comment.lstrip()))
                continue
            new_entries.append(entry)
        sec.entries = new_entries
        return removed

    def as_dict(self) -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {}
        for sec in self.sections:
            kv = out.setdefault(sec.name, {})
            for entry in sec.entries:
                if entry.kind == "kv":
                    kv[entry.key] = entry.value
        return out

    # Typed accessors (matching QC2 IniAccessors semantics)
    def get_bool(self, section: str, key: str, default: bool = False) -> bool:
        raw = self.get(section, key)
        if raw is None:
            return default
        low = raw.strip().lower()
        if not low:
            return False
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off"):
            return False
        try:
            return float(low) > 0
        except ValueError:
            return default

    def get_int(self, section: str, key: str, default: int = 0) -> int:
        raw = self.get(section, key)
        if raw is None or not raw.strip():
            return default
        try:
            return int(float(raw.strip()))
        except ValueError:
            return default

    def get_float(self, section: str, key: str, default: float = 0.0) -> float:
        raw = self.get(section, key)
        if raw is None or not raw.strip():
            return default
        try:
            return float(raw.strip())
        except ValueError:
            return default

    def get_list(self, section: str, key: str, sep: str = ",") -> list[str]:
        raw = self.get(section, key)
        if raw is None:
            return []
        return _split_ba2_list(raw, sep=sep)

    def render(self) -> str:
        lines: list[str] = list(self.preamble)
        for sec in self.sections:
            hdr = f"[{sec.name}]"
            if sec.inline_comment:
                hdr += sec.inline_comment
            lines.append(hdr)
            for entry in sec.entries:
                if entry.kind == "kv":
                    line = f"{entry.key}={entry.value}"
                    if entry.inline_comment:
                        line += entry.inline_comment
                    lines.append(line)
                elif entry.kind == "blank":
                    lines.append("")
                else:
                    lines.append(entry.raw)
        lines.extend(self.trailing_lines)
        return self.newline.join(lines) + self.newline


def _split_inline_comment(text: str) -> tuple[str, str]:
    """Split text into (content, inline comment), keeping the spaces before the comment with it.

    '#' starts a comment only at the start or after a space, so "abc#1" stays whole.
    """
    for idx, ch in enumerate(text):
        if ch == ";" or (ch == "#" and (idx == 0 or text[idx - 1].isspace())):
            content = text[:idx].rstrip()
            return content, text[len(content) :]
    return text, ""


def _split_archive_list_comment(text: str) -> tuple[str, str]:
    """Like _split_inline_comment, for a list of .ba2 names, which can contain '#' and ';'."""
    for idx, ch in enumerate(text):
        if ch not in (";", "#"):
            continue
        content = text[:idx].rstrip()
        after_a_name = content.lower().endswith(".ba2")
        if after_a_name or (".ba2" not in text[idx:].lower() and (idx == 0 or text[idx - 1].isspace())):
            return content, text[len(content) :]
    return text, ""


def parse_ini_document(text: str, *, strict: bool = False) -> IniDocument:
    """Parse INI text with UTF-8 BOM tolerance, duplicate-section merging, and comment preservation."""
    if text.startswith("\ufeff"):
        text = text[1:]
    newline = "\r\n" if ("\r\n" in text or not text) else "\n"
    doc = IniDocument(newline=newline)

    current: IniSection | None = None
    merged_map: dict[str, IniSection] = {}

    # Not str.splitlines(): it also splits on characters that can appear inside a value.
    lines = re.split(r"\r\n|\r|\n", text)
    if lines[-1] == "":
        lines.pop()
    for line_no, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped:
            if current is None:
                doc.preamble.append("")
            else:
                current.entries.append(IniEntry(kind="blank"))
            continue

        if stripped.startswith((";", "#")):
            if current is None:
                doc.preamble.append(raw_line)
            else:
                current.entries.append(IniEntry(kind="comment", raw=raw_line))
            continue

        if stripped.startswith("["):
            close_idx = stripped.find("]")
            if close_idx == -1:
                if strict:
                    raise IniParseError(tr("Unclosed section header on line {line_no}", line_no=line_no), line_no)
                if current is not None:
                    current.entries.append(IniEntry(kind="comment", raw=raw_line))
                else:
                    doc.preamble.append(raw_line)
                continue
            sec_name = stripped[1:close_idx].strip()
            after = stripped[close_idx + 1 :]
            _, inline_c = _split_inline_comment(after) if after.strip() else ("", "")
            if after.strip() and not inline_c:
                inline_c = ""
            elif after.startswith((" ", "\t")) and inline_c and not inline_c.startswith((" ", "\t")):
                inline_c = " " + inline_c

            sec_low = sec_name.lower()
            if sec_low in merged_map:
                # Merge case-insensitive duplicate section (keeps surviving header's inline comment)
                current = merged_map[sec_low]
                if inline_c and not current.inline_comment:
                    current.inline_comment = inline_c
            else:
                sec = IniSection(name=sec_name, inline_comment=inline_c)
                doc.sections.append(sec)
                merged_map[sec_low] = sec
                current = sec
            continue

        if "=" in raw_line:
            k_part, v_part = raw_line.split("=", 1)
            key = k_part.strip()
            split_comment = _split_archive_list_comment if key.lower() in ARCHIVE_LIST_KEYS else _split_inline_comment
            val, inline_c = split_comment(v_part)
            val = val.strip()
            if current is None:
                current = doc.ensure_section("General")
                merged_map["general"] = current
            current.entries.append(IniEntry(kind="kv", key=key, value=val, inline_comment=inline_c))
            continue

        if strict:
            raise IniParseError(tr("Expected key=value on line {line_no}: {stripped}", line_no=line_no, stripped=stripped), line_no)
        if current is None:
            doc.preamble.append(raw_line)
        else:
            current.entries.append(IniEntry(kind="comment", raw=raw_line))

    # Move trailing blank/comment lines at end of last section cleanly to trailing_lines
    if doc.sections:
        last = doc.sections[-1]
        tail: list[str] = []
        while last.entries and last.entries[-1].kind in ("blank", "comment"):
            e = last.entries.pop()
            tail.append("" if e.kind == "blank" else e.raw)
        tail.reverse()
        doc.trailing_lines = tail

    return doc


def load_ini_document(ini_path: Path, *, strict: bool = False) -> IniDocument:
    if not ini_path.is_file():
        return IniDocument()
    text, encoding = decode_text(ini_path.read_bytes())
    doc = parse_ini_document(text, strict=strict)
    doc.encoding = encoding
    return doc


def get_ini_error_context(ini_path: Path, line_num: int, message: str) -> str:
    """Return a +-2 line snippet surrounding a malformed INI line (QC2 diagnostic style)."""
    if not ini_path.is_file() or line_num <= 0:
        return message
    lines = decode_text(ini_path.read_bytes())[0].splitlines()
    out = [f"{ini_path.name}:{line_num} — {message}"]
    for n in range(max(1, line_num - 2), min(len(lines), line_num + 2) + 1):
        marker = ">>" if n == line_num else "  "
        out.append(f"{marker} {n:4d} | {lines[n - 1]}")
    return "\n".join(out)


def is_file_readonly(path: Path) -> bool:
    if not path.is_file():
        return False
    return not bool(path.stat().st_mode & stat.S_IWRITE)


def set_file_readonly(path: Path, readonly: bool) -> None:
    if not path.is_file():
        return
    mode = path.stat().st_mode
    if readonly:
        os.chmod(path, mode & ~(stat.S_IWRITE | stat.S_IWGRP | stat.S_IWOTH))
    else:
        os.chmod(path, mode | stat.S_IWRITE)


def save_ini_document(
    ini_path: Path,
    doc: IniDocument,
    *,
    make_backup: bool = True,
    bypass_readonly: bool = True,
) -> Path | None:
    """Atomically write IniDocument, optionally bypassing & restoring Windows read-only flag."""
    ensure_game_closed()
    backup_path: Path | None = None
    was_readonly = is_file_readonly(ini_path)
    if ini_path.is_file() and make_backup:
        backup_path = backup_ini(ini_path)
    else:
        ini_path.parent.mkdir(parents=True, exist_ok=True)

    if was_readonly and bypass_readonly:
        set_file_readonly(ini_path, False)
    try:
        tmp = ini_path.with_name(ini_path.name + ".tmp")
        tmp.write_bytes(encode_text(doc.render(), doc.encoding))
        os.replace(tmp, ini_path)
    finally:
        if was_readonly and bypass_readonly:
            set_file_readonly(ini_path, True)
    return backup_path


def is_disabled_archive(name: str) -> bool:
    """Return True if an archive list entry is disabled with a leading '*' prefix."""
    return name.strip().startswith("*")


def strip_archive_prefix(name: str) -> str:
    """Return the bare archive filename with any leading '*' prefix stripped."""
    return name.strip().lstrip("*").strip()


def set_archive_enabled(name: str, enabled: bool) -> str:
    """Return archive entry prefixed with '*' when disabled, or bare filename when enabled."""
    base = strip_archive_prefix(name)
    if not base:
        return ""
    return base if enabled else f"*{base}"


def toggle_all_archives(active_list: list[str], enabled: bool) -> list[str]:
    """Enable or disable every entry in active_list while preserving exact order."""
    out: list[str] = []
    for item in active_list:
        updated = set_archive_enabled(item, enabled)
        if updated:
            out.append(updated)
    return out


def merge_installed_archives(current: list[str], installed: list[str]) -> list[str]:
    """Merge installed .ba2 names into current list, re-enabling disabled '*' entries in place."""
    merged = list(current)
    index_by_low: dict[str, int] = {}
    for idx, item in enumerate(merged):
        base_low = strip_archive_prefix(item).lower()
        if base_low and base_low not in index_by_low:
            index_by_low[base_low] = idx
    for name in installed:
        clean = strip_archive_prefix(name)
        if not clean:
            continue
        low = clean.lower()
        if low in index_by_low:
            merged[index_by_low[low]] = clean
        else:
            index_by_low[low] = len(merged)
            merged.append(clean)
    return merged


def count_load_order_states(active_list: list[str], data_dir: Path | None = None) -> tuple[int, int, int]:
    """Return (enabled_count, disabled_count, missing_count) for active_list."""
    present: set[str] | None = None
    if data_dir is not None and data_dir.is_dir():
        found = {p.name.lower() for p in data_dir.iterdir() if p.is_file() and p.suffix.lower() == ".ba2"}
        if found:
            present = found
    enabled = 0
    disabled = 0
    missing = 0
    for item in active_list:
        base = strip_archive_prefix(item)
        if not base:
            continue
        if is_disabled_archive(item):
            disabled += 1
        else:
            enabled += 1
        if present is not None and base.lower() not in present:
            missing += 1
    return enabled, disabled, missing


def _split_ba2_list(value: str, sep: str = ",") -> list[str]:
    items: list[str] = []
    seen: set[str] = set()
    for part in value.split(sep):
        cleaned = part.strip()
        if not cleaned:
            continue
        base = strip_archive_prefix(cleaned)
        if not base:
            continue
        low = base.lower()
        if low in seen:
            continue
        seen.add(low)
        items.append(cleaned if not is_disabled_archive(cleaned) else f"*{base}")
    return items


def is_game_archive(name: str) -> bool:
    return strip_archive_prefix(name).lower().startswith(VANILLA_PREFIX)


def find_unlisted_archives(data_dir: Path, active_list: list[str]) -> list[str]:
    """Return non-vanilla .ba2 files in Data/ that are not yet in active_list (ignoring '*')."""
    if not data_dir.is_dir():
        return []
    active_low = {strip_archive_prefix(x).lower() for x in active_list if strip_archive_prefix(x)}
    return sorted(
        (
            p.name
            for p in data_dir.iterdir()
            if p.is_file()
            and p.suffix.lower() == ".ba2"
            and not is_game_archive(p.name)
            and p.name.lower() not in active_low
        ),
        key=str.lower,
    )


def remove_missing_archives(data_dir: Path, active_list: list[str]) -> tuple[list[str], list[str]]:
    """Split active_list into (kept_existing, removed_missing) against Data/ (respecting '*')."""
    if not data_dir.is_dir():
        return list(active_list), []
    present = {p.name.lower() for p in data_dir.iterdir() if p.is_file() and p.suffix.lower() == ".ba2"}
    kept: list[str] = []
    removed: list[str] = []
    for item in active_list:
        if strip_archive_prefix(item).lower() in present:
            kept.append(item)
        else:
            removed.append(item)
    return kept, removed


def remove_game_archives(active_list: list[str]) -> tuple[list[str], list[str]]:
    """Strip accidental vanilla 'SeventySix - *' archives from a custom archive list."""
    kept: list[str] = []
    removed: list[str] = []
    for item in active_list:
        if is_game_archive(item):
            removed.append(item)
        else:
            kept.append(item)
    return kept, removed


def backup_ini(ini_path: Path) -> Path:
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = ini_path.with_name(f"{ini_path.name}.{stamp}.bak")
    shutil.copy2(ini_path, backup)
    return backup


def read_archive_list(ini_path: Path, key: str = "sResourceIndexFileList") -> list[str]:
    doc = load_ini_document(ini_path)
    return doc.get_list("Archive", key)


def write_archive_list(
    ini_path: Path,
    ba2_names: list[str],
    make_backup: bool = True,
    *,
    key: str = "sResourceIndexFileList",
    bypass_readonly: bool = True,
) -> Path | None:
    doc = load_ini_document(ini_path)
    cleaned_list = _split_ba2_list(",".join(ba2_names))
    doc.set("Archive", key, ",".join(cleaned_list))
    doc.set("Archive", "bInvalidateOlderFiles", "1")
    doc.set("Archive", "sResourceDataDirsFinal", "")
    return save_ini_document(ini_path, doc, make_backup=make_backup, bypass_readonly=bypass_readonly)


def switch_archive_key(
    ini_path: Path,
    old_key: str,
    new_key: str,
    *,
    make_backup: bool = True,
    bypass_readonly: bool = True,
) -> tuple[Path | None, list[str]]:
    """Migrate comma-separated archive list from old_key to new_key, merging without duplicates."""
    doc = load_ini_document(ini_path)
    old_items = doc.get_list("Archive", old_key)
    new_items = doc.get_list("Archive", new_key)
    merged = _split_ba2_list(",".join(new_items + old_items))
    doc.delete_key("Archive", old_key)
    doc.set("Archive", new_key, ",".join(merged))
    backup = save_ini_document(ini_path, doc, make_backup=make_backup, bypass_readonly=bypass_readonly)
    return backup, merged


def parse_ini_sections(ini_path: Path) -> dict[str, dict[str, str]]:
    """Read active section -> {key: value} mapping (duplicate sections merged case-insensitively)."""
    return load_ini_document(ini_path).as_dict()


def get_ini_value(sections: dict[str, dict[str, str]], section: str, key: str, default: str = "") -> str:
    s_low = section.lower()
    k_low = key.lower()
    for sec_name, kv in sections.items():
        if sec_name.lower() != s_low:
            continue
        for k, v in kv.items():
            if k.lower() == k_low:
                return v
    return default


# Canonical Fallout 76 keys read from Fallout76Prefs.ini / Project76Prefs.ini
PREFS_ONLY_KEYS: frozenset[tuple[str, str]] = frozenset({
    ("display", "isize w"),
    ("display", "isize h"),
    ("display", "ilocation x"),
    ("display", "ilocation y"),
    ("display", "iadapterindex"),
    ("display", "iadapteroutputindex"),
    ("display", "sd3ddevice"),
    ("display", "bfull screen"),
    ("display", "bfullscreen"),
    ("display", "bborderless"),
    ("display", "bmaximizewindow"),
    ("display", "btopmostwindow"),
    ("display", "ipresentinterval"),
    ("display", "imaxanisotropy"),
    ("display", "igraphicpreset"),
    ("display", "ishadowmapresolution"),
    ("display", "fshadowdistance"),
    ("display", "fdirshadowdistance"),
    ("display", "idirshadowsplits"),
    ("display", "uishadowfilter"),
    ("display", "uiorthoshadowfilter"),
    ("display", "fblendsplitdirshadow"),
    ("display", "ffirstslicedistance"),
    ("display", "bvolumetriclightingenable"),
    ("display", "ivolumetriclightingquality"),
    ("display", "ivolumetriclightingtexturequality"),
    ("display", "bsaoenable"),
    ("display", "bbackgroundaoenable"),
    ("display", "bactorselfshadowing"),
    ("display", "bdohighdynamicrange"),
    ("display", "bdotonemapping"),
    ("display", "santialiasing"),
    ("display", "itexmipmapskip"),
    ("display", "uwatershadowfilter"),
    ("pipboy", "fpipboyeffectcolorr"),
    ("pipboy", "fpipboyeffectcolorg"),
    ("pipboy", "fpipboyeffectcolorb"),
    ("pipboy", "fquickboyeffectcolorr"),
    ("pipboy", "fquickboyeffectcolorg"),
    ("pipboy", "fquickboyeffectcolorb"),
    ("pipboy", "fpaeffectcolorr"),
    ("pipboy", "fpaeffectcolorg"),
    ("pipboy", "fpaeffectcolorb"),
})

# Display hardware / resolution keys preserved when applying general presets
PRESET_PROTECTED_DISPLAY_KEYS: frozenset[tuple[str, str]] = frozenset({
    ("display", "isize w"),
    ("display", "isize h"),
    ("display", "ilocation x"),
    ("display", "ilocation y"),
    ("display", "iadapterindex"),
    ("display", "iadapteroutputindex"),
    ("display", "sd3ddevice"),
})


def is_prefs_ini_key(section: str, key: str) -> bool:
    """Return True if (section, key) belongs in Fallout76Prefs.ini / Project76Prefs.ini."""
    return (section.strip().lower(), key.strip().lower()) in PREFS_ONLY_KEYS


def split_ini_sections_for_targets(
    sections: dict[str, dict[str, str]],
    *,
    source_name: str = "",
    preserve_resolution: bool = True,
) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]], list[str]]:
    """Smart-route preset sections into (custom_overrides, prefs_overrides, skipped_keys).

    - Preserves user display resolution/adapter keys when preserve_resolution=True.
    - Pure Prefs presets (filename contains 'prefs') route all remaining keys to prefs_overrides.
    - All other presets route PREFS_ONLY_KEYS to prefs_overrides and everything else to custom_overrides.
    """
    custom_ov: dict[str, dict[str, str]] = {}
    prefs_ov: dict[str, dict[str, str]] = {}
    skipped: list[str] = []
    pure_prefs = "prefs" in (source_name or "").lower()

    for sec, kv in sections.items():
        for k, v in kv.items():
            pair = (sec.strip().lower(), k.strip().lower())
            if preserve_resolution and pair in PRESET_PROTECTED_DISPLAY_KEYS:
                skipped.append(f"[{sec}] {k}")
                continue
            if pure_prefs or pair in PREFS_ONLY_KEYS:
                prefs_ov.setdefault(sec, {})[k] = str(v)
            else:
                custom_ov.setdefault(sec, {})[k] = str(v)
    return custom_ov, prefs_ov, skipped


def apply_ini_overrides(
    ini_path: Path,
    overrides: dict[str, dict[str, str]],
    *,
    make_backup: bool = True,
    bypass_readonly: bool = True,
) -> tuple[Path | None, int]:
    """Merge {section: {key: value}} into ini_path with BOM/duplicate/comment/readonly safety."""
    if not overrides:
        return None, 0
    doc = load_ini_document(ini_path)
    changed = 0
    for sec, kv in overrides.items():
        for k, v in kv.items():
            if doc.set(sec, k, str(v)):
                changed += 1
    backup = save_ini_document(ini_path, doc, make_backup=make_backup, bypass_readonly=bypass_readonly)
    return backup, changed


def save_load_order_snapshot(
    path: Path,
    entries: list[str],
    *,
    name: str = "",
    xscal_plugins: dict[str, bool] | None = None,
) -> Path:
    """Atomically save a named load-order snapshot (including '*' disabled states & xScal plugins)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    cleaned = _split_ba2_list(",".join(entries))
    payload = {
        "name": (name.strip() or path.stem),
        "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "ini_key": "sResourceIndexFileList",
        "entries": cleaned,
        "xscal_plugins": dict(xscal_plugins) if xscal_plugins else {},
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


def load_load_order_snapshot(path: Path) -> dict[str, object]:
    """Load a load-order snapshot from .json, .ini/.bak, or .txt."""
    if not path.is_file():
        raise FileNotFoundError(tr("Snapshot file not found: {path}", path=path))
    suf = path.suffix.lower()
    mtime_iso = _dt.datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")

    if suf == ".json":
        raw_obj = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw_obj, dict):
            raise ValueError(tr("Invalid snapshot JSON in {name}", name=path.name))
        raw_entries = raw_obj.get("entries", [])
        if isinstance(raw_entries, str):
            entries = _split_ba2_list(raw_entries)
        elif isinstance(raw_entries, list):
            entries = _split_ba2_list(",".join(str(x) for x in raw_entries))
        else:
            entries = []
        raw_plugins = raw_obj.get("xscal_plugins", {})
        plugins: dict[str, bool] = {}
        if isinstance(raw_plugins, dict):
            for k, v in raw_plugins.items():
                if str(k).strip():
                    plugins[str(k).strip()] = bool(v)
        return {
            "name": str(raw_obj.get("name") or path.stem),
            "created_at": str(raw_obj.get("created_at") or mtime_iso),
            "entries": entries,
            "xscal_plugins": plugins,
        }

    if suf in (".ini", ".bak"):
        doc = load_ini_document(path)
        entries = doc.get_list("Archive", "sResourceIndexFileList")
        if not entries:
            entries = doc.get_list("Archive", "sResourceArchive2List")
        return {
            "name": path.name,
            "created_at": mtime_iso,
            "entries": entries,
            "xscal_plugins": {},
        }

    text, _encoding = decode_text(path.read_bytes())
    parsed_val = ""
    for line in text.splitlines():
        st = line.strip()
        low = st.lower()
        if low.startswith("sresourceindexfilelist=") or low.startswith("sresourcearchive2list="):
            parsed_val = st.split("=", 1)[1].strip()
            break
    if parsed_val:
        entries = _split_ba2_list(parsed_val)
    else:
        tokens: list[str] = []
        for line in text.splitlines():
            st = line.strip()
            if not st or st.startswith((";", "#")):
                continue
            tokens.extend(p.strip() for p in st.split(",") if p.strip())
        entries = _split_ba2_list(",".join(tokens))
    return {
        "name": path.stem,
        "created_at": mtime_iso,
        "entries": entries,
        "xscal_plugins": {},
    }


def list_load_order_snapshots(snapshots_dir: Path) -> list[tuple[Path, dict[str, object]]]:
    """List valid *.json load-order snapshots sorted newest-first."""
    if not snapshots_dir.is_dir():
        return []
    found: list[tuple[Path, dict[str, object]]] = []
    for p in snapshots_dir.glob("*.json"):
        if not p.is_file():
            continue
        try:
            data = load_load_order_snapshot(p)
            found.append((p, data))
        except Exception:
            continue
    found.sort(key=lambda pair: str(pair[1].get("created_at") or ""), reverse=True)
    return found
