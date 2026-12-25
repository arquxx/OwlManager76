"""Find newer versions of installed mods, and refresh the mod database from Nexus Mods.

Both parts read the public Nexus Mods API from the user's own computer:

- Mods: every installed file is matched to the Nexus file it came from, and that file is compared
  with the files its author offers now. A mod is only reported when there is a newer file for it.
- Mod database: only mods that changed since the database was made are fetched. The result is saved
  in the user's data folder and never replaces the copy that ships with the app.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import os
import re
import shutil
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from . import net
from .i18n import tr
from .logger import emit
from .mod_db import (
    GAME_ID,
    EmbeddedModDatabase,
    normalize_mod_name,
    normalize_mod_stem,
    updated_mod_db_path,
)
from .mod_state import InstalledModRecord
from .nexus_api import NexusAPIError, _request_graphql, list_mod_files_with_updates

GAME_DOMAIN = "fallout76"
ACTIVE_CATEGORIES = {"MAIN", "UPDATE", "OPTIONAL", "MISCELLANEOUS"}
MODS_PER_REQUEST = 20
CONTENT_LOOKUPS_PER_REQUEST = 10
PAGE_SIZE = 80  # Nexus returns at most 80 rows per page
MAX_CHANGED_MODS = 1000  # above this a new app version is the better source
STALE_AFTER_DAYS = 7
# Nexus lists the contents of a new file more than a week after its upload (measured 2026-12-24),
# so each refresh also reads again what changed in the weeks before the last one.
CONTENT_DELAY = _dt.timedelta(days=30)

Progress = Callable[[int, str], None]

# "BetterFishing v1.2" and "BetterFishing 1.3" are versions of one file; "2K" and "4K" are not.
_VERSION_RE = re.compile(r"(?<![a-z0-9])(?:v\s*\d+(?:[._]\d+)*|\d+(?:[._]\d+)+)[a-z]?(?![a-z0-9])", re.IGNORECASE)
# Browser downloads are named <file name>-<mod id>-<version>-<upload time>.<ext>
_UPLOAD_TIME_RE = re.compile(r"-(\d{10})(?:\s*\(\d+\))?\.\w+$")


@dataclass(frozen=True)
class NexusFile:
    file_id: int
    name: str
    version: str
    category: str
    uploaded: int = 0
    group: int = 0  # Nexus puts the versions of one file in one group

    @property
    def active(self) -> bool:
        return self.category.upper() in ACTIVE_CATEGORIES

    @property
    def uploaded_date(self) -> str:
        if self.uploaded <= 0:
            return ""
        return _dt.datetime.fromtimestamp(self.uploaded, _dt.timezone.utc).strftime("%Y-%m-%d")


@dataclass
class InstalledMod:
    """One Nexus mod found in the game folder and the Nexus files its archives came from."""

    mod_id: int
    name: str
    file_ids: set[int] = field(default_factory=set)
    uploaded: int = 0  # upload time from the name of a browser download, if known


@dataclass(frozen=True)
class ModUpdate:
    mod_id: int
    name: str
    installed: NexusFile
    newest: NexusFile
    exact: bool  # False when the author renamed the file, so the user should confirm which one to get


@dataclass(frozen=True)
class DatabaseStatus:
    built_at: str
    changed_mods: int

    @property
    def age_days(self) -> int:
        built = _parse_time(self.built_at)
        return (_dt.datetime.now(_dt.timezone.utc) - built).days if built else 0

    @property
    def stale(self) -> bool:
        return self.changed_mods > 0 and self.age_days >= STALE_AFTER_DAYS


@dataclass
class ModUpdateReport:
    updates: list[ModUpdate] = field(default_factory=list)
    checked: int = 0
    unknown: list[str] = field(default_factory=list)
    database: DatabaseStatus | None = None
    checked_at: str = ""
    errors: list[str] = field(default_factory=list)


class RefreshCancelled(RuntimeError):
    """Raised when the user closes the window during a mod database refresh."""


def _parse_time(raw: str) -> _dt.datetime | None:
    try:
        parsed = _dt.datetime.fromisoformat((raw or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)


def _chunks(items: list[Any], size: int) -> Iterable[list[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


# ── Installed mods ──────────────────────────────────────────────────────────


def find_installed_mods(
    db: EmbeddedModDatabase,
    data_dir: Path,
    load_order: list[str],
    records: list[InstalledModRecord],
) -> list[InstalledMod]:
    """Group the installed archives and plugins by Nexus mod and find the file each one came from."""
    found: dict[int, InstalledMod] = {}
    for match in db.scan_installed_mods(data_dir, load_order, records):
        if match.file_size <= 0 or match.selected is None:
            continue
        rec = match.existing_record if match.status == "linked" else None
        if rec is not None:
            if (rec.game_domain or GAME_DOMAIN).lower() != GAME_DOMAIN:
                continue
            mod_id, name = rec.nexus_mod_id, rec.display_name
        else:
            # Without a link, only a file of the same name and size in a single mod is certain.
            exact = [c for c in match.candidates if c.size_exact]
            if len(exact) != 1:
                continue
            mod_id, name = exact[0].mod_id, exact[0].name
        mod = found.setdefault(mod_id, InstalledMod(mod_id, name))
        file_id = db.file_id_for(mod_id, match.target_name, match.file_size)
        if file_id:
            mod.file_ids.add(file_id)
        # Links guess the file from its name; only a real install knows which file it was.
        if rec is not None and rec.archive_name:
            if rec.nexus_file_id > 0:
                mod.file_ids.add(rec.nexus_file_id)
            elif stamp := _UPLOAD_TIME_RE.search(rec.archive_name):
                mod.uploaded = int(stamp.group(1))
    return sorted(found.values(), key=lambda m: m.name.lower())


# ── Comparing versions ──────────────────────────────────────────────────────


def _file_label(name: str) -> str:
    return normalize_mod_name(_VERSION_RE.sub(" ", name))


def newer_file(
    installed_id: int, files: list[NexusFile], replaced_by: dict[int, int] | None = None
) -> tuple[NexusFile, bool] | None:
    """Return the file that replaces an installed one and whether that is certain, or None."""
    by_id = {f.file_id: f for f in files}
    current = by_id.get(installed_id)
    newer = [f for f in files if f.active and f.file_id > installed_id]
    if not newer:
        return None

    # The author's own "this file replaces that one" links
    successor, seen = installed_id, set()
    while replaced_by and successor in replaced_by and successor not in seen:
        seen.add(successor)
        successor = replaced_by[successor]
    if successor != installed_id and (target := by_id.get(successor)) and target.active:
        return target, True

    if current is not None:
        same = [f for f in newer if current.group and f.group == current.group] or [
            f for f in newer if _file_label(f.name) == _file_label(current.name)
        ]
        if current.active:  # both are on offer: a test build or add-on is not the next version
            same = [f for f in same if f.category.upper() in ("MAIN", "UPDATE", current.category.upper())]
        if same:
            return max(same, key=lambda f: f.file_id), True
        if current.active:
            return None  # still offered: the newer files are other variants or add-ons
    mains = [f for f in newer if f.category.upper() == "MAIN"]
    return (max(mains, key=lambda f: f.file_id), False) if mains else None


def compare(
    mod: InstalledMod, files: list[NexusFile], replaced_by: dict[int, int] | None = None
) -> tuple[bool, ModUpdate | None]:
    """Return (could the installed version be recognised, the update if there is one)."""
    ids = set(mod.file_ids)
    if mod.uploaded:
        ids |= {f.file_id for f in files if f.uploaded == mod.uploaded}
    if not ids or not files:
        return False, None
    by_id = {f.file_id: f for f in files}
    best: ModUpdate | None = None
    for file_id in sorted(ids):
        hit = newer_file(file_id, files, replaced_by)
        if hit is None or hit[0].file_id in ids:
            continue
        if best is None or hit[0].file_id > best.newest.file_id:
            installed = by_id.get(file_id) or NexusFile(file_id, "", "", "")
            best = ModUpdate(mod.mod_id, mod.name, installed, hit[0], hit[1])
    return True, best


# ── Nexus Mods requests ─────────────────────────────────────────────────────


def fetch_mod_files(mod_ids: list[int], api_key: str = "") -> dict[int, list[NexusFile]]:
    """Return the files of several mods, many mods per request and without an API key."""
    out: dict[int, list[NexusFile]] = {}
    for chunk in _chunks(mod_ids, MODS_PER_REQUEST):
        parts = [
            f"m{int(mid)}: modFiles(modId: {int(mid)}, gameId: {GAME_ID}) {{ fileId name version category date groupId }}"
            for mid in chunk
        ]
        data = _request_graphql("query InstalledModFiles { " + " ".join(parts) + " }", {}, api_key=api_key)
        for mid in chunk:
            out[mid] = [
                NexusFile(
                    file_id=int(n["fileId"]),
                    name=str(n.get("name") or ""),
                    version=str(n.get("version") or ""),
                    category=str(n.get("category") or ""),
                    uploaded=int(n.get("date") or 0),
                    group=int(n.get("groupId") or 0),
                )
                for n in data.get(f"m{mid}") or []
                if isinstance(n, dict) and n.get("fileId")
            ]
    return out


def _fetch_with_key(mod_id: int, api_key: str) -> tuple[list[NexusFile], dict[int, int]]:
    files, replaced_by = list_mod_files_with_updates(api_key, mod_id, GAME_DOMAIN)
    return [NexusFile(f.file_id, f.name, f.version, f.category_name, f.uploaded_timestamp) for f in files], replaced_by


def database_status(db: EmbeddedModDatabase, api_key: str = "") -> DatabaseStatus | None:
    """Count the Nexus mods that are new or changed since the mod database was made."""
    built_at = db.meta().get("built_at", "")
    built = _parse_time(built_at)
    if built is None:
        return None
    data = _request_graphql(_CHANGED_MODS_QUERY, _changed_mods_variables(built, 0, 1), api_key=api_key)
    return DatabaseStatus(built_at, int((data.get("mods") or {}).get("totalCount") or 0))


def check_mod_updates(
    db: EmbeddedModDatabase,
    data_dir: Path,
    load_order: list[str],
    records: list[InstalledModRecord],
    *,
    api_key: str = "",
    skipped: dict[str, int] | None = None,
) -> ModUpdateReport:
    """Look for newer versions of the installed mods and a newer mod database."""
    report = ModUpdateReport(checked_at=_dt.datetime.now().isoformat(timespec="seconds"))
    installed = find_installed_mods(db, data_dir, load_order, records) if data_dir.is_dir() else []

    files: dict[int, list[NexusFile]] = {}
    chains: dict[int, dict[int, int]] = {}
    wanted = [m.mod_id for m in installed if m.file_ids or m.uploaded]
    try:
        files = fetch_mod_files(wanted, api_key)
    except NexusAPIError as exc:
        emit("WARN", f"Mod file check failed: {exc}")
        if exc.unreachable:
            report.errors.append(str(exc))
            return report
        if api_key:
            for mod_id in wanted:
                try:
                    files[mod_id], chains[mod_id] = _fetch_with_key(mod_id, api_key)
                except NexusAPIError as key_exc:
                    report.errors.append(f"#{mod_id}: {key_exc}")
        else:
            report.errors.append(str(exc))

    for mod in installed:
        if mod.mod_id in wanted and mod.mod_id not in files:
            continue  # not checked; the error is already in the report
        known, update = compare(mod, files.get(mod.mod_id, []), chains.get(mod.mod_id))
        if not known:
            report.unknown.append(mod.name)
            continue
        report.checked += 1
        if update and update.newest.file_id > int((skipped or {}).get(str(mod.mod_id), 0)):
            report.updates.append(update)

    try:
        report.database = database_status(db, api_key)
    except NexusAPIError as exc:
        report.errors.append(str(exc))
    emit(
        "INFO",
        f"Mod update check: {report.checked} checked, {len(report.updates)} newer, "
        f"{len(report.unknown)} not recognised, {len(report.errors)} error(s)",
    )
    return report


# ── Mod database refresh ────────────────────────────────────────────────────

_CHANGED_MODS_QUERY = """
query ChangedMods($filter: ModsFilter, $sort: [ModsSort!], $offset: Int, $count: Int) {
  mods(filter: $filter, sort: $sort, offset: $offset, count: $count) {
    totalCount
    nodes {
      modId name author version downloads endorsements updatedAt summary
      uploader { name }
      modCategory { name }
    }
  }
}
"""


def _changed_mods_variables(since: _dt.datetime, offset: int, count: int) -> dict[str, Any]:
    return {
        "filter": {
            "gameDomainName": [{"value": GAME_DOMAIN, "op": "EQUALS"}],
            "updatedAt": [{"value": str(int(since.timestamp())), "op": "GTE"}],
        },
        "sort": [{"updatedAt": {"direction": "ASC"}}],
        "offset": offset,
        "count": count,
    }


def _content_lookup(mod_id: int, ext: str, offset: int) -> str:
    return (
        f"modFileContents(filter: {{gameId: [{{value: {GAME_ID}, op: EQUALS}}], "
        f'fileExtensionExact: [{{value: "{ext}", op: EQUALS}}], '
        f"modId: [{{value: {int(mod_id)}, op: GTE}}, {{value: {int(mod_id)}, op: LTE}}]}}, offset: {offset}, count: {PAGE_SIZE}) "
        "{ totalCount nodes { fileId modId fileName filePath fileSize } }"
    )


def _fetch_changed_mods(since: _dt.datetime, api_key: str, check: Callable[[], None]) -> list[tuple[Any, ...]]:
    rows: dict[int, tuple[Any, ...]] = {}
    offset, total = 0, 1
    while offset < total:
        check()
        data = _request_graphql(_CHANGED_MODS_QUERY, _changed_mods_variables(since, offset, PAGE_SIZE), api_key=api_key)
        page = data.get("mods") or {}
        total = int(page.get("totalCount") or 0)
        if total > MAX_CHANGED_MODS:
            raise NexusAPIError(
                tr("The mod list is too old to refresh ({count} changes). Update OwlManager76 to get a new one.", count=total)
            )
        for n in page.get("nodes") or []:
            if not isinstance(n, dict) or not n.get("modId"):
                continue
            name = str(n.get("name") or "").strip()
            rows[int(n["modId"])] = (
                int(n["modId"]),
                name,
                normalize_mod_name(name),
                str(n.get("author") or "").strip(),
                str((n.get("uploader") or {}).get("name") or "").strip(),
                str((n.get("modCategory") or {}).get("name") or "").strip(),
                str(n.get("version") or "").strip(),
                int(n.get("endorsements") or 0),
                int(n.get("downloads") or 0),
                str(n.get("updatedAt") or "")[:10],
                re.sub(r"\s+", " ", str(n.get("summary") or "").strip())[:240],
            )
        offset += PAGE_SIZE
    return list(rows.values())


def _content_row(node: dict[str, Any], ext: str) -> tuple[Any, ...] | None:
    name = Path(str(node.get("fileName") or "").replace("\\", "/")).name.strip()
    if not name:
        return None
    low, folder = name.lower(), str(node.get("filePath") or "").replace("\\", "/").lower()
    is_xscal = ext == ".dll" and (
        "xscal" in folder or "/plugins/" in folder or folder.startswith("plugins/") or low == "dxgi.dll"
    )
    return (
        low,
        name,
        normalize_mod_stem(name),
        ext,
        int(node.get("modId") or 0),
        int(node.get("fileId") or 0),
        int(node.get("fileSize") or 0),
        int(is_xscal),
    )


def _fetch_contents(
    mod_ids: list[int], api_key: str, check: Callable[[], None], step: Callable[[int, int], None]
) -> list[tuple[Any, ...]]:
    """Return one row per archive name and size, keeping the newest Nexus file that contains it."""
    rows: dict[tuple[str, int, int], tuple[Any, ...]] = {}
    pending = [(mid, ext, 0) for mid in mod_ids for ext in (".ba2", ".dll")]
    done = 0
    while pending:
        check()
        batch, pending = pending[:CONTENT_LOOKUPS_PER_REQUEST], pending[CONTENT_LOOKUPS_PER_REQUEST:]
        parts = [f"q{i}: {_content_lookup(*lookup)}" for i, lookup in enumerate(batch)]
        data = _request_graphql("query ChangedFiles { " + " ".join(parts) + " }", {}, api_key=api_key)
        for i, (mid, ext, offset) in enumerate(batch):
            page = data.get(f"q{i}") or {}
            for node in page.get("nodes") or []:
                row = _content_row(node, ext) if isinstance(node, dict) else None
                if row is None:
                    continue
                key = (row[0], row[4], row[6])
                if key not in rows or row[5] > rows[key][5]:
                    rows[key] = row
            if offset + PAGE_SIZE < int(page.get("totalCount") or 0):
                pending.append((mid, ext, offset + PAGE_SIZE))
        done += len(batch)
        step(done, done + len(pending))
    return list(rows.values())


def _write_refreshed(source: Path, target: Path, mods: list[tuple], files: list[tuple], built_at: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp")
    try:
        shutil.copyfile(source, tmp)
        with contextlib.closing(sqlite3.connect(tmp)) as conn, conn:
            conn.executemany("INSERT OR REPLACE INTO mods VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", mods)
            # Rows of older versions stay: they are how an outdated installed file is recognised.
            conn.executemany(
                "DELETE FROM mod_files WHERE file_name_lower = ? AND mod_id = ? AND file_size = ?",
                [(r[0], r[4], r[6]) for r in files],
            )
            conn.executemany("INSERT INTO mod_files VALUES (?, ?, ?, ?, ?, ?, ?, ?)", files)
            meta = {
                "built_at": built_at,
                "mod_count": conn.execute("SELECT COUNT(*) FROM mods").fetchone()[0],
                "file_count": conn.execute("SELECT COUNT(*) FROM mod_files").fetchone()[0],
                "unique_filename_count": conn.execute(
                    "SELECT COUNT(DISTINCT file_name_lower) FROM mod_files"
                ).fetchone()[0],
            }
            conn.executemany("INSERT OR REPLACE INTO db_meta VALUES (?, ?)", [(k, str(v)) for k, v in meta.items()])
        for attempt in range(5):
            try:
                os.replace(tmp, target)
                return
            except PermissionError:  # Windows: another thread is reading the old copy
                if attempt == 4:
                    raise
                time.sleep(0.2)
    finally:
        tmp.unlink(missing_ok=True)


def refresh_database(
    db: EmbeddedModDatabase,
    *,
    api_key: str = "",
    target: Path | None = None,
    progress: Progress | None = None,
    cancel: threading.Event | None = None,
) -> int:
    """Bring the mod database up to date and switch to it. Returns the number of changed mods."""
    source = db.db_path
    since = _parse_time(db.meta().get("built_at", ""))
    if source is None or since is None:
        raise NexusAPIError(tr("The mod list is missing. Reinstall OwlManager76 to restore it."))
    report = progress or (lambda _pct, _msg: None)

    def _check() -> None:
        if cancel is not None and cancel.is_set():
            raise RefreshCancelled()

    started = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
    report(2, tr("Looking for changed mods..."))
    with net.cancelled_by(cancel or threading.Event()):
        mods = _fetch_changed_mods(since - CONTENT_DELAY, api_key, _check)
        files = _fetch_contents(
            [m[0] for m in mods],
            api_key,
            _check,
            lambda done, total: report(5 + done * 90 // max(1, total), tr("Reading the files of {count} mods...", count=len(mods))),
        )
    _check()
    report(97, tr("Saving the mod list..."))
    target = target or updated_mod_db_path()
    _write_refreshed(source, target, mods, files, started)
    db.use(target)
    emit("OK", f"Mod database refreshed: {len(mods)} mod(s), {len(files)} file(s)")
    return len(mods)
