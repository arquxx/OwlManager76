"""Embedded offline Fallout 76 Nexus Mod Fingerprint database & auto-linker."""

from __future__ import annotations

import contextlib
import datetime as _dt
import difflib
import json
import os
import re
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .archive_extract import detect_xscal_status
from .ba2_bridge import list_ba2_files
from .ini_manager import is_game_archive, strip_archive_prefix
from .logger import emit
from .mod_state import InstalledModRecord, find_mod_record_for_target
from .net import NetError
from .nexus_api import _request_graphql, browse_mods
from .paths import get_data_dir, get_mod_db_cache_file

GAME_ID = 2590  # Fallout 76 on Nexus Mods
_SCHEMA_VERSION = "1"

_VARIANT_SUFFIX_RE = re.compile(
    r"(?:[-_\s]+(?:uo|aio|main|optional|opt|patch|hotfix|fixed?|update|alt|lite|full|"
    r"textures?|meshes?|strings?|materials?|sounds?|scripts?|m|t|mb|tb|"
    r"[1248]k|hd|sd|v\d+(?:[._]\d+)*|\d+\.\d+(?:\.\d+)*))+$",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

_LIVE_FILE_CONTENT_QUERY = """
query LookupFileContent($filter: ModFileContentSearchFilter, $count: Int) {
  modFileContents(filter: $filter, count: $count) {
    nodes {
      fileId
      modId
      fileName
      fileSize
    }
  }
}
"""

_LIVE_MODS_BY_ID_QUERY = """
query LookupModsById($filter: ModsFilter, $count: Int) {
  mods(filter: $filter, count: $count) {
    nodes {
      modId
      name
      author
      version
      endorsements
      downloads
      updatedAt
      summary
      uploader { name }
      modCategory { name }
    }
  }
}
"""


def normalize_mod_name(raw: str) -> str:
    return _NON_ALNUM_RE.sub("", (raw or "").strip().lower())


def normalize_mod_stem(filename: str) -> str:
    s = Path((filename or "").replace("\\", "/")).name.strip()
    while s.startswith("*"):
        s = s[1:]
    low = s.lower()
    if low.endswith(".disabled"):
        s = s[: -len(".disabled")]
        low = s.lower()
    for ext in (".ba2", ".dll"):
        if low.endswith(ext):
            s = s[: -len(ext)]
            break
    prev = None
    cur = s
    while cur != prev:
        prev = cur
        cur = _VARIANT_SUFFIX_RE.sub("", cur).strip(" -_")
    return _NON_ALNUM_RE.sub("", (cur or s).lower())


@dataclass
class ModDbEntry:
    mod_id: int
    name: str
    author: str = ""
    uploader: str = ""
    category: str = ""
    version: str = ""
    endorsements: int = 0
    downloads: int = 0
    updated_at: str = ""
    summary: str = ""

    @property
    def nexus_url(self) -> str:
        return f"https://www.nexusmods.com/fallout76/mods/{self.mod_id}"


@dataclass
class ModMatchCandidate:
    mod_id: int
    name: str
    author: str
    category: str
    endorsements: int
    downloads: int
    updated_at: str
    summary: str
    match_kind: str  # "Exact Size" | "Exact File" | "Stem Match" | "Name Match" | "Live Lookup" | "Manual"
    confidence: int
    matched_file: str = ""
    matched_file_id: int = 0
    size_exact: bool = False
    is_xscal: bool = False


@dataclass
class InstalledScanMatch:
    target_name: str
    target_kind: str  # "ba2" | "xscal" | "dll"
    file_size: int
    disk_path: str
    status: str  # "linked" | "matched" | "unlinked"
    existing_record: InstalledModRecord | None = None
    candidates: list[ModMatchCandidate] = field(default_factory=list)
    selected: ModMatchCandidate | None = None
    checked_default: bool = False


def find_embedded_mod_db() -> Path | None:
    """Locate bundled assets/f76_mod_db.sqlite across dev, PyInstaller _MEIPASS, and portable layouts."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / "f76_mod_db.sqlite")
    candidates.append(Path(__file__).resolve().parent.parent / "assets" / "f76_mod_db.sqlite")
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "_internal" / "assets" / "f76_mod_db.sqlite")
        candidates.append(exe_dir / "assets" / "f76_mod_db.sqlite")
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def updated_mod_db_path() -> Path:
    """Where the user's refreshed copy of the mod database is kept."""
    return get_data_dir() / "f76_mod_db.sqlite"


def _read_db_meta(path: Path | None) -> dict[str, str]:
    if path is None or not path.is_file():
        return {}
    try:
        with contextlib.closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as conn:
            return {str(k): str(v) for k, v in conn.execute("SELECT key, value FROM db_meta")}
    except sqlite3.Error:
        return {}


def find_current_mod_db() -> Path | None:
    """Return the newer of the shipped database and the user's refreshed copy."""
    shipped, updated = find_embedded_mod_db(), updated_mod_db_path()
    meta = _read_db_meta(updated)
    if meta.get("schema_version") != _SCHEMA_VERSION:
        return shipped
    return updated if meta.get("built_at", "") > _read_db_meta(shipped).get("built_at", "") else shipped


def _clean_target_filename(filename: str) -> str:
    name = Path(strip_archive_prefix(filename).replace("\\", "/")).name.strip()
    if name.lower().endswith(".disabled"):
        name = name[: -len(".disabled")]
    return name


def _load_live_cache(path: Path) -> dict[str, list[dict[str, Any]]]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw.get("entries", {}) if isinstance(raw, dict) and isinstance(raw.get("entries"), dict) else {}


def _save_live_cache(path: Path, entries: dict[str, list[dict[str, Any]]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "updated_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "entries": entries,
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


class EmbeddedModDatabase:
    """Thread-safe read-only query wrapper around the mod database plus live cache."""

    def __init__(self, db_path: Path | None = None, cache_path: Path | None = None) -> None:
        self.db_path = db_path if db_path is not None else find_current_mod_db()
        self.cache_path = cache_path if cache_path is not None else get_mod_db_cache_file()
        self._meta_cache: dict[str, str] | None = None

    def is_available(self) -> bool:
        return bool(self.db_path is not None and self.db_path.is_file())

    def _connect(self) -> sqlite3.Connection:
        if not self.is_available():
            raise FileNotFoundError("Embedded mod database not found.")
        assert self.db_path is not None
        uri = f"{self.db_path.resolve().as_uri()}?mode=ro"
        return sqlite3.connect(uri, uri=True, check_same_thread=False)

    def meta(self) -> dict[str, str]:
        if self._meta_cache is not None:
            return dict(self._meta_cache)
        if not self.is_available():
            return {}
        try:
            with contextlib.closing(self._connect()) as conn:
                rows = conn.execute("SELECT key, value FROM db_meta").fetchall()
            self._meta_cache = {str(k): str(v) for k, v in rows}
            return dict(self._meta_cache)
        except sqlite3.Error:
            return {}

    def use(self, db_path: Path) -> None:
        """Switch to another database file, such as a refreshed copy."""
        self.db_path = db_path
        self._meta_cache = None

    def file_id_for(self, mod_id: int, filename: str, file_size: int) -> int:
        """Return the newest Nexus file of a mod that contains this exact archive, or 0."""
        if not self.is_available() or mod_id <= 0 or file_size <= 0:
            return 0
        try:
            with contextlib.closing(self._connect()) as conn:
                row = conn.execute(
                    "SELECT MAX(file_id) FROM mod_files WHERE file_name_lower = ? AND mod_id = ? AND file_size = ?",
                    (_clean_target_filename(filename).lower(), int(mod_id), int(file_size)),
                ).fetchone()
        except sqlite3.Error:
            return 0
        return int(row[0] or 0) if row else 0

    def get_mod(self, mod_id: int) -> ModDbEntry | None:
        if not self.is_available() or mod_id <= 0:
            return None
        try:
            with contextlib.closing(self._connect()) as conn:
                row = conn.execute(
                    "SELECT mod_id, name, author, uploader, category, version, endorsements, downloads, updated_at, summary "
                    "FROM mods WHERE mod_id = ?",
                    (int(mod_id),),
                ).fetchone()
        except sqlite3.Error:
            return None
        if not row:
            return None
        return ModDbEntry(
            mod_id=int(row[0]),
            name=str(row[1] or ""),
            author=str(row[2] or ""),
            uploader=str(row[3] or ""),
            category=str(row[4] or ""),
            version=str(row[5] or ""),
            endorsements=int(row[6] or 0),
            downloads=int(row[7] or 0),
            updated_at=str(row[8] or ""),
            summary=str(row[9] or ""),
        )

    def search_mods_local(self, query: str, limit: int = 30) -> list[ModDbEntry]:
        if not self.is_available():
            return []
        q = (query or "").strip()
        lim = max(1, min(100, int(limit)))
        try:
            with contextlib.closing(self._connect()) as conn:
                if not q:
                    rows = conn.execute(
                        "SELECT mod_id, name, author, uploader, category, version, endorsements, downloads, updated_at, summary "
                        "FROM mods ORDER BY endorsements DESC, downloads DESC LIMIT ?",
                        (lim,),
                    ).fetchall()
                elif q.lstrip("#").isdigit():
                    mid = int(q.lstrip("#"))
                    rows = conn.execute(
                        "SELECT mod_id, name, author, uploader, category, version, endorsements, downloads, updated_at, summary "
                        "FROM mods WHERE mod_id = ?",
                        (mid,),
                    ).fetchall()
                else:
                    like = f"%{q}%"
                    norm = f"%{normalize_mod_name(q)}%"
                    rows = conn.execute(
                        "SELECT mod_id, name, author, uploader, category, version, endorsements, downloads, updated_at, summary "
                        "FROM mods WHERE name LIKE ? OR author LIKE ? OR uploader LIKE ? OR name_norm LIKE ? "
                        "ORDER BY endorsements DESC, downloads DESC LIMIT ?",
                        (like, like, like, norm, lim),
                    ).fetchall()
        except sqlite3.Error:
            return []
        return [
            ModDbEntry(
                mod_id=int(r[0]),
                name=str(r[1] or ""),
                author=str(r[2] or ""),
                uploader=str(r[3] or ""),
                category=str(r[4] or ""),
                version=str(r[5] or ""),
                endorsements=int(r[6] or 0),
                downloads=int(r[7] or 0),
                updated_at=str(r[8] or ""),
                summary=str(r[9] or ""),
            )
            for r in rows
        ]

    def cache_live_candidates(self, filename: str, candidates: list[ModMatchCandidate]) -> None:
        key = _clean_target_filename(filename).lower()
        if not key:
            return
        entries = _load_live_cache(self.cache_path)
        entries[key] = [
            {
                "mod_id": c.mod_id,
                "name": c.name,
                "author": c.author,
                "category": c.category,
                "endorsements": c.endorsements,
                "downloads": c.downloads,
                "updated_at": c.updated_at,
                "summary": c.summary,
                "match_kind": c.match_kind,
                "confidence": c.confidence,
                "matched_file": c.matched_file,
                "matched_file_id": c.matched_file_id,
                "size_exact": c.size_exact,
                "is_xscal": c.is_xscal,
            }
            for c in candidates
        ]
        _save_live_cache(self.cache_path, entries)

    def match_file(self, filename: str, file_size: int = 0, target_kind: str = "ba2") -> list[ModMatchCandidate]:
        clean = _clean_target_filename(filename)
        if not clean:
            return []
        low = clean.lower()

        # 1. Special-case xScal core proxy DLL
        if low == "dxgi.dll":
            entry = self.get_mod(4183)
            return [
                ModMatchCandidate(
                    mod_id=4183,
                    name=entry.name if entry else "xScal - Fallout76 Scaleform Extender",
                    author=entry.author if entry else "DCHoaxer",
                    category=entry.category if entry else "Utilities",
                    endorsements=entry.endorsements if entry else 0,
                    downloads=entry.downloads if entry else 0,
                    updated_at=entry.updated_at if entry else "",
                    summary=entry.summary if entry else "Core xScal Scaleform extender & plugin loader.",
                    match_kind="Exact File",
                    confidence=95,
                    matched_file="dxgi.dll",
                    size_exact=False,
                    is_xscal=True,
                )
            ]

        # 2. Check live cache first
        cached = _load_live_cache(self.cache_path).get(low)
        if cached:
            out_cached = [
                ModMatchCandidate(
                    mod_id=int(d.get("mod_id") or 0),
                    name=str(d.get("name") or ""),
                    author=str(d.get("author") or ""),
                    category=str(d.get("category") or ""),
                    endorsements=int(d.get("endorsements") or 0),
                    downloads=int(d.get("downloads") or 0),
                    updated_at=str(d.get("updated_at") or ""),
                    summary=str(d.get("summary") or ""),
                    match_kind=str(d.get("match_kind") or "Live Lookup"),
                    confidence=int(d.get("confidence") or 85),
                    matched_file=str(d.get("matched_file") or clean),
                    matched_file_id=int(d.get("matched_file_id") or 0),
                    size_exact=bool(d.get("size_exact")),
                    is_xscal=bool(d.get("is_xscal")),
                )
                for d in cached
                if int(d.get("mod_id") or 0) > 0
            ]
            if out_cached:
                return out_cached[:8]

        if not self.is_available():
            return []

        results: dict[int, ModMatchCandidate] = {}
        try:
            with contextlib.closing(self._connect()) as conn:
                # 3. Exact filename match
                rows = conn.execute(
                    """
                    SELECT mf.mod_id, mf.file_id, mf.file_name, mf.file_size, mf.is_xscal,
                           m.name, m.author, m.category, m.endorsements, m.downloads, m.updated_at, m.summary
                    FROM mod_files mf
                    INNER JOIN mods m ON m.mod_id = mf.mod_id
                    WHERE mf.file_name_lower = ?
                    ORDER BY m.endorsements DESC, mf.file_id DESC
                    """,
                    (low,),
                ).fetchall()

                if rows:
                    distinct_mods = {int(r[0]) for r in rows}
                    base_conf = 92 if len(distinct_mods) == 1 else 86
                    for r in rows:
                        mid = int(r[0])
                        fid = int(r[1] or 0)
                        fsize = int(r[3] or 0)
                        size_ok = bool(file_size > 0 and fsize == int(file_size))
                        conf = 100 if size_ok else base_conf
                        kind = "Exact Size" if size_ok else "Exact File"
                        prev = results.get(mid)
                        if prev is None or conf > prev.confidence or (conf == prev.confidence and fid > prev.matched_file_id):
                            results[mid] = ModMatchCandidate(
                                mod_id=mid,
                                name=str(r[5] or ""),
                                author=str(r[6] or ""),
                                category=str(r[7] or ""),
                                endorsements=int(r[8] or 0),
                                downloads=int(r[9] or 0),
                                updated_at=str(r[10] or ""),
                                summary=str(r[11] or ""),
                                match_kind=kind,
                                confidence=conf,
                                matched_file=str(r[2] or clean),
                                matched_file_id=fid,
                                size_exact=size_ok,
                                is_xscal=bool(r[4]) or (target_kind == "xscal"),
                            )
                else:
                    # 4. Stem match
                    stem = normalize_mod_stem(clean)
                    if len(stem) >= 4:
                        s_rows = conn.execute(
                            """
                            SELECT mf.mod_id, mf.file_id, mf.file_name, mf.file_size, mf.is_xscal,
                                   m.name, m.author, m.category, m.endorsements, m.downloads, m.updated_at, m.summary
                            FROM mod_files mf
                            INNER JOIN mods m ON m.mod_id = mf.mod_id
                            WHERE mf.stem_norm = ?
                            ORDER BY m.endorsements DESC, mf.file_id DESC
                            """,
                            (stem,),
                        ).fetchall()
                        for r in s_rows:
                            mid = int(r[0])
                            fid = int(r[1] or 0)
                            if mid in results and fid <= results[mid].matched_file_id:
                                continue
                            results[mid] = ModMatchCandidate(
                                mod_id=mid,
                                name=str(r[5] or ""),
                                author=str(r[6] or ""),
                                category=str(r[7] or ""),
                                endorsements=int(r[8] or 0),
                                downloads=int(r[9] or 0),
                                updated_at=str(r[10] or ""),
                                summary=str(r[11] or ""),
                                match_kind="Stem Match",
                                confidence=78,
                                matched_file=str(r[2] or clean),
                                matched_file_id=fid,
                                size_exact=False,
                                is_xscal=bool(r[4]) or (target_kind == "xscal"),
                            )

                    # 5. Normalized mod name substring / fuzzy match
                    if not results and len(stem) >= 5:
                        m_rows = conn.execute(
                            "SELECT mod_id, name, name_norm, author, category, endorsements, downloads, updated_at, summary FROM mods"
                        ).fetchall()
                        for r in m_rows:
                            nn = str(r[2] or "")
                            if not nn:
                                continue
                            score = 0
                            if stem == nn:
                                score = 76
                            elif stem in nn or (len(nn) >= 5 and nn in stem):
                                ratio = difflib.SequenceMatcher(None, stem, nn).ratio()
                                if ratio >= 0.55 or len(stem) >= 8:
                                    score = 68 + int(min(ratio, 1.0) * 7)
                            else:
                                ratio = difflib.SequenceMatcher(None, stem, nn).ratio()
                                if ratio >= 0.74:
                                    score = 68 + int((ratio - 0.74) * 30)
                            if score > 0:
                                mid = int(r[0])
                                results[mid] = ModMatchCandidate(
                                    mod_id=mid,
                                    name=str(r[1] or ""),
                                    author=str(r[3] or ""),
                                    category=str(r[4] or ""),
                                    endorsements=int(r[5] or 0),
                                    downloads=int(r[6] or 0),
                                    updated_at=str(r[7] or ""),
                                    summary=str(r[8] or ""),
                                    match_kind="Name Match",
                                    confidence=min(76, score),
                                    matched_file=clean,
                                    size_exact=False,
                                    is_xscal=(target_kind == "xscal"),
                                )
        except sqlite3.Error as exc:
            emit("WARN", f"Embedded mod DB query failed for {clean}: {exc}")
            return []

        ranked = sorted(
            results.values(),
            key=lambda c: (c.confidence, int(c.size_exact), c.endorsements, c.downloads),
            reverse=True,
        )
        return ranked[:8]

    def scan_installed_mods(
        self,
        data_dir: Path,
        load_order: list[str],
        records: list[InstalledModRecord],
        *,
        include_unlisted: bool = True,
    ) -> list[InstalledScanMatch]:
        """Scan installed BA2s, xScal plugins, and root dxgi.dll against registry + embedded DB."""
        targets: list[tuple[str, str, int, Path]] = []
        seen: set[tuple[str, str]] = set()

        disk_ba2s: dict[str, Path] = {}
        if data_dir.is_dir():
            for p in list_ba2_files(data_dir):
                disk_ba2s[p.name.lower()] = p

        for entry in load_order:
            base = strip_archive_prefix(entry)
            if not base or is_game_archive(base):
                continue
            key = ("ba2", base.lower())
            if key in seen:
                continue
            seen.add(key)
            p = disk_ba2s.get(base.lower(), data_dir / base)
            sz = p.stat().st_size if p.is_file() else 0
            targets.append((base, "ba2", sz, p))

        if include_unlisted:
            for low, p in sorted(disk_ba2s.items()):
                if is_game_archive(p.name):
                    continue
                key = ("ba2", low)
                if key in seen:
                    continue
                seen.add(key)
                sz = p.stat().st_size if p.is_file() else 0
                targets.append((p.name, "ba2", sz, p))

        if data_dir.is_dir():
            xst = detect_xscal_status(data_dir)
            if xst.core_installed:
                dxgi = data_dir.parent / "dxgi.dll"
                sz = dxgi.stat().st_size if dxgi.is_file() else 0
                targets.append(("dxgi.dll", "dll", sz, dxgi))
            for plug in xst.plugins:
                key = ("xscal", plug.rel_path.lower())
                if key in seen:
                    continue
                seen.add(key)
                targets.append((plug.rel_path, "xscal", plug.size_bytes, plug.path))

        out: list[InstalledScanMatch] = []
        for tname, tkind, sz, path in targets:
            rec = find_mod_record_for_target(records, tname, data_dir if data_dir.is_dir() else None)
            if rec is not None and rec.nexus_mod_id > 0:
                entry = self.get_mod(rec.nexus_mod_id)
                sel = ModMatchCandidate(
                    mod_id=rec.nexus_mod_id,
                    name=rec.display_name or (entry.name if entry else f"Mod #{rec.nexus_mod_id}"),
                    author=entry.author if entry else "",
                    category=entry.category if entry else "",
                    endorsements=entry.endorsements if entry else 0,
                    downloads=entry.downloads if entry else 0,
                    updated_at=entry.updated_at if entry else "",
                    summary=entry.summary if entry else "",
                    match_kind="Linked",
                    confidence=100,
                    matched_file=tname,
                    matched_file_id=rec.nexus_file_id,
                    is_xscal=(tkind == "xscal"),
                )
                out.append(
                    InstalledScanMatch(
                        target_name=tname,
                        target_kind=tkind,
                        file_size=sz,
                        disk_path=str(path),
                        status="linked",
                        existing_record=rec,
                        candidates=[sel],
                        selected=sel,
                        checked_default=False,
                    )
                )
                continue

            cands = self.match_file(tname, sz, tkind)
            top = cands[0] if cands else None
            auto_sel = bool(top and (top.confidence >= 85 or (len(cands) == 1 and top.confidence >= 78)))
            out.append(
                InstalledScanMatch(
                    target_name=tname,
                    target_kind=tkind,
                    file_size=sz,
                    disk_path=str(path),
                    status="matched" if top else "unlinked",
                    existing_record=rec,
                    candidates=cands,
                    selected=top if auto_sel else (top if cands else None),
                    checked_default=auto_sel,
                )
            )
        return out


def live_lookup_file_on_nexus(
    filename: str,
    file_size: int = 0,
    *,
    api_key: str = "",
    db: EmbeddedModDatabase | None = None,
) -> list[ModMatchCandidate]:
    """Fallback keyless Nexus GraphQL v2 lookup for mods newer than the embedded DB snapshot.

    Raises NetError when Nexus Mods can't be reached, so that a caller with many files doesn't wait for each.
    """
    clean = _clean_target_filename(filename)
    if not clean:
        return []
    database = db or get_embedded_mod_db()
    results: dict[int, ModMatchCandidate] = {}

    try:
        data = _request_graphql(
            _LIVE_FILE_CONTENT_QUERY,
            {
                "filter": {
                    "gameId": [{"value": 2590, "op": "EQUALS"}],
                    "fileNameWildcard": [{"value": clean, "op": "EQUALS"}],
                },
                "count": 20,
            },
            api_key=api_key,
        )
        nodes = (data.get("modFileContents") or {}).get("nodes") or []
        mod_ids = sorted({int(n["modId"]) for n in nodes if isinstance(n, dict) and n.get("modId")})
        meta_map: dict[int, ModDbEntry] = {}
        missing_ids: list[int] = []
        for mid in mod_ids:
            e = database.get_mod(mid)
            if e is not None:
                meta_map[mid] = e
            else:
                missing_ids.append(mid)
        if missing_ids:
            m_data = _request_graphql(
                _LIVE_MODS_BY_ID_QUERY,
                {
                    "filter": {
                        "gameId": [{"value": "2590", "op": "EQUALS"}],
                        "filter": [{"op": "OR", "modId": [{"value": str(i), "op": "EQUALS"} for i in missing_ids[:15]]}],
                    },
                    "count": 20,
                },
                api_key=api_key,
            )
            for mn in (m_data.get("mods") or {}).get("nodes") or []:
                if not isinstance(mn, dict) or not mn.get("modId"):
                    continue
                mid = int(mn["modId"])
                up = mn.get("uploader") or {}
                cat = mn.get("modCategory") or {}
                meta_map[mid] = ModDbEntry(
                    mod_id=mid,
                    name=str(mn.get("name") or f"Mod #{mid}"),
                    author=str(mn.get("author") or ""),
                    uploader=str(up.get("name") or "") if isinstance(up, dict) else "",
                    category=str(cat.get("name") or "") if isinstance(cat, dict) else "",
                    version=str(mn.get("version") or ""),
                    endorsements=int(mn.get("endorsements") or 0),
                    downloads=int(mn.get("downloads") or 0),
                    updated_at=str(mn.get("updatedAt") or "")[:10],
                    summary=str(mn.get("summary") or "")[:240],
                )

        for n in nodes:
            if not isinstance(n, dict) or not n.get("modId"):
                continue
            mid = int(n["modId"])
            fid = int(n.get("fileId") or 0)
            fsize = int(n.get("fileSize") or 0)
            size_ok = bool(file_size > 0 and fsize == int(file_size))
            conf = 100 if size_ok else 90
            info = meta_map.get(mid)
            if info is None:
                continue
            prev = results.get(mid)
            if prev is None or conf > prev.confidence or (conf == prev.confidence and fid > prev.matched_file_id):
                results[mid] = ModMatchCandidate(
                    mod_id=mid,
                    name=info.name,
                    author=info.author,
                    category=info.category,
                    endorsements=info.endorsements,
                    downloads=info.downloads,
                    updated_at=info.updated_at,
                    summary=info.summary,
                    match_kind="Exact Size" if size_ok else "Live Lookup",
                    confidence=conf,
                    matched_file=str(n.get("fileName") or clean),
                    matched_file_id=fid,
                    size_exact=size_ok,
                )
    except Exception as exc:
        if isinstance(exc, NetError) and (exc.unreachable or exc.kind == "cancelled"):
            raise
        emit("WARN", f"Live Nexus modFileContents lookup failed for {clean}: {exc}")

    if not results:
        stem = normalize_mod_stem(clean)
        if len(stem) >= 4:
            try:
                br = browse_mods(query=stem, hide_obsolete=False, count=5, api_key=api_key)
                for m in br.items:
                    results[m.mod_id] = ModMatchCandidate(
                        mod_id=m.mod_id,
                        name=m.name,
                        author=m.author,
                        category=m.category,
                        endorsements=m.endorsements,
                        downloads=m.downloads,
                        updated_at=m.updated_date,
                        summary=m.summary,
                        match_kind="Live Lookup",
                        confidence=74,
                        matched_file=clean,
                    )
            except Exception as exc:
                if isinstance(exc, NetError) and (exc.unreachable or exc.kind == "cancelled"):
                    raise
                emit("WARN", f"Live Nexus browse fallback failed for {stem}: {exc}")

    ranked = sorted(
        results.values(),
        key=lambda c: (c.confidence, int(c.size_exact), c.endorsements, c.downloads),
        reverse=True,
    )[:8]
    if ranked:
        database.cache_live_candidates(clean, ranked)
    return ranked


_DEFAULT_DB: EmbeddedModDatabase | None = None


def get_embedded_mod_db() -> EmbeddedModDatabase:
    global _DEFAULT_DB
    if _DEFAULT_DB is None:
        _DEFAULT_DB = EmbeddedModDatabase()
    return _DEFAULT_DB
