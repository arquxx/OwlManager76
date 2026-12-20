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
import os
import shutil
import stat
from dataclasses import dataclass, field
from pathlib import Path

SECTION_HEADER = "[archive]"
KEY_LIST = "sresourceindexfilelist"
KEY_LEGACY_LIST = "sresourcearchive2list"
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
    """Split a value or header line into (content, inline_comment_with_leading_space)."""
    # Bethesda INIs commonly use ';' or '#' for comments (avoid breaking ;/ lines which are full-line comments)
    for idx, ch in enumerate(text):
        if ch in (";", "#"):
            return text[:idx].rstrip(), (" " + text[idx:] if idx > 0 and text[idx - 1].isspace() else text[idx:])
    return text, ""


def parse_ini_document(text: str, *, strict: bool = False) -> IniDocument:
    """Parse INI text with UTF-8 BOM tolerance, duplicate-section merging, and comment preservation."""
    if text.startswith("\ufeff"):
        text = text[1:]
    newline = "\r\n" if ("\r\n" in text or not text) else "\n"
    doc = IniDocument(newline=newline)

    current: IniSection | None = None
    merged_map: dict[str, IniSection] = {}

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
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
                    raise IniParseError(f"Unclosed section header on line {line_no}", line_no)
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
            val, inline_c = _split_inline_comment(v_part)
            val = val.strip()
            if inline_c and not inline_c.startswith((" ", "\t")):
                inline_c = " " + inline_c
            if current is None:
                current = doc.ensure_section("General")
                merged_map["general"] = current
            current.entries.append(IniEntry(kind="kv", key=key, value=val, inline_comment=inline_c))
            continue

        if strict:
            raise IniParseError(f"Expected key=value on line {line_no}: {stripped}", line_no)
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
    text = ini_path.read_text(encoding="utf-8-sig", errors="replace")
    return parse_ini_document(text, strict=strict)


def get_ini_error_context(ini_path: Path, line_num: int, message: str) -> str:
    """Return a +-2 line snippet surrounding a malformed INI line (QC2 diagnostic style)."""
    if not ini_path.is_file() or line_num <= 0:
        return message
    lines = ini_path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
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
        tmp.write_text(doc.render(), encoding="utf-8")
        os.replace(tmp, ini_path)
    finally:
        if was_readonly and bypass_readonly:
            set_file_readonly(ini_path, True)
    return backup_path


def _split_ba2_list(value: str, sep: str = ",") -> list[str]:
    items: list[str] = []
    seen: set[str] = set()
    for part in value.split(sep):
        cleaned = part.strip()
        if not cleaned:
            continue
        low = cleaned.lower()
        if low in seen:
            continue
        seen.add(low)
        items.append(cleaned)
    return items


def is_game_archive(name: str) -> bool:
    return name.strip().lower().startswith(VANILLA_PREFIX)


def find_unlisted_archives(data_dir: Path, active_list: list[str]) -> list[str]:
    """Return non-vanilla .ba2 files in Data/ that are not yet in active_list."""
    if not data_dir.is_dir():
        return []
    active_low = {x.lower() for x in active_list}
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
    """Split active_list into (kept_existing, removed_missing) against Data/."""
    if not data_dir.is_dir():
        return list(active_list), []
    present = {p.name.lower() for p in data_dir.iterdir() if p.is_file() and p.suffix.lower() == ".ba2"}
    kept: list[str] = []
    removed: list[str] = []
    for item in active_list:
        if item.lower() in present:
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
