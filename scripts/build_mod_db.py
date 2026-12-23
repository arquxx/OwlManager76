"""Build the embedded offline Fallout 76 Nexus Mod Fingerprint SQLite database.

Queries Nexus GraphQL v2 (public, no API key required):
  1. All Fallout 76 mods (~3,460)
  2. All .ba2 and .dll archive file contents for gameId=2590 using adaptive modId slicing

Outputs: assets/f76_mod_db.sqlite (atomic replace, journal_mode=DELETE, VACUUMed).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as _dt
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
GRAPHQL_URL = "https://api.nexusmods.com/v2/graphql"
USER_AGENT = "OwlManager76-DBBuilder/3.2 (Fallout 76 Offline Mod Index)"
GAME_DOMAIN = "fallout76"
GAME_ID = 2590
RETRYABLE_CODES = {429, 500, 502, 503, 504}
PAGE_SIZE_MODS = 80  # Nexus GraphQL v2 caps mods/modFileContents responses at 80 rows/page
PAGE_SIZE_FILES = 80
MAX_RESULT_WINDOW = 9000

_VARIANT_SUFFIX_RE = re.compile(
    r"(?:[-_\s]+(?:uo|aio|main|optional|opt|patch|hotfix|fixed?|update|alt|lite|full|"
    r"textures?|meshes?|strings?|materials?|sounds?|scripts?|m|t|mb|tb|"
    r"[1248]k|hd|sd|v\d+(?:[._]\d+)*|\d+\.\d+(?:\.\d+)*))+$",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

_MODS_QUERY = """
query HarvestMods($filter: ModsFilter, $sort: [ModsSort!], $offset: Int, $count: Int) {
  mods(filter: $filter, sort: $sort, offset: $offset, count: $count) {
    totalCount
    nodes {
      modId
      name
      author
      version
      downloads
      endorsements
      updatedAt
      summary
      uploader { name }
      modCategory { name }
    }
  }
}
"""

_FILES_QUERY = """
query HarvestFiles($filter: ModFileContentSearchFilter, $offset: Int, $count: Int) {
  modFileContents(filter: $filter, offset: $offset, count: $count) {
    totalCount
    nodes {
      fileId
      modId
      fileName
      filePath
      fileExtension
      fileSize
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


def _gql(query: str, variables: dict[str, Any], timeout: float = 30.0, retries: int = 6) -> dict[str, Any]:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "accept": "application/json",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if data.get("errors"):
                msg = "; ".join(str(e.get("message", e)) for e in data["errors"][:2])
                raise RuntimeError(f"GraphQL error: {msg}")
            return data.get("data") or {}
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code in RETRYABLE_CODES and attempt < retries:
                ra = exc.headers.get("Retry-After")
                wait = float(ra) if (ra and ra.isdigit()) else min(2.0 ** attempt, 20.0)
                time.sleep(wait)
                continue
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")[:200]
            except Exception:
                pass
            raise RuntimeError(f"HTTP {exc.code}: {body}") from exc
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(min(1.5 * attempt, 12.0))
                continue
            raise RuntimeError(f"Network error: {exc}") from exc
    raise RuntimeError(f"Failed after {retries} retries: {last_err}")


def harvest_mods() -> dict[int, tuple[Any, ...]]:
    flt = {"gameDomainName": [{"value": GAME_DOMAIN, "op": "EQUALS"}]}
    sort = [{"createdAt": {"direction": "ASC"}}]
    first = _gql(_MODS_QUERY, {"filter": flt, "sort": sort, "offset": 0, "count": PAGE_SIZE_MODS})
    mods_obj = first.get("mods") or {}
    total = int(mods_obj.get("totalCount") or 0)
    print(f"[mods] totalCount={total}")
    rows: dict[int, tuple[Any, ...]] = {}

    def _ingest(nodes: list[dict[str, Any]]) -> None:
        for n in nodes:
            if not isinstance(n, dict) or n.get("modId") is None:
                continue
            mid = int(n["modId"])
            name = str(n.get("name") or "").strip()
            author = str(n.get("author") or "").strip()
            uploader_obj = n.get("uploader") or {}
            uploader = str(uploader_obj.get("name") or "").strip() if isinstance(uploader_obj, dict) else ""
            cat_obj = n.get("modCategory") or {}
            category = str(cat_obj.get("name") or "").strip() if isinstance(cat_obj, dict) else ""
            version = str(n.get("version") or "").strip()
            endorsements = int(n.get("endorsements") or 0)
            downloads = int(n.get("downloads") or 0)
            updated_at = str(n.get("updatedAt") or "")[:10]
            summary = re.sub(r"\s+", " ", str(n.get("summary") or "").strip())[:240]
            rows[mid] = (
                mid,
                name,
                normalize_mod_name(name),
                author,
                uploader,
                category,
                version,
                endorsements,
                downloads,
                updated_at,
                summary,
            )

    _ingest(mods_obj.get("nodes") or [])
    offsets = list(range(PAGE_SIZE_MODS, total, PAGE_SIZE_MODS))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futs = {
            pool.submit(_gql, _MODS_QUERY, {"filter": flt, "sort": sort, "offset": off, "count": PAGE_SIZE_MODS}): off
            for off in offsets
        }
        done = 0
        for fut in concurrent.futures.as_completed(futs):
            data = fut.result()
            _ingest((data.get("mods") or {}).get("nodes") or [])
            done += 1
            if done % 10 == 0 or done == len(offsets):
                print(f"[mods] fetched {done}/{len(offsets)} extra pages ({len(rows)} unique mods)")
    return rows


def _files_filter(ext: str, lo: int, hi: int) -> dict[str, Any]:
    return {
        "gameId": [{"value": GAME_ID, "op": "EQUALS"}],
        "fileExtensionExact": [{"value": ext, "op": "EQUALS"}],
        "modId": [{"value": lo, "op": "GTE"}, {"value": hi, "op": "LTE"}],
    }


def _collect_slices(ext: str, lo: int, hi: int, out: list[tuple[int, int, int]]) -> None:
    flt = _files_filter(ext, lo, hi)
    data = _gql(_FILES_QUERY, {"filter": flt, "offset": 0, "count": 1})
    total = int((data.get("modFileContents") or {}).get("totalCount") or 0)
    if total == 0:
        return
    if total > MAX_RESULT_WINDOW and lo < hi:
        mid = (lo + hi) // 2
        _collect_slices(ext, lo, mid, out)
        _collect_slices(ext, mid + 1, hi, out)
        return
    out.append((lo, hi, total))


def harvest_files(max_mod_id: int, workers: int = 6) -> dict[tuple[str, int, int], tuple[Any, ...]]:
    dedup: dict[tuple[str, int, int], tuple[Any, ...]] = {}
    lock = threading.Lock()
    step = 400
    for ext in (".ba2", ".dll"):
        slices: list[tuple[int, int, int]] = []
        lo = 1
        while lo <= max_mod_id:
            hi = min(lo + step - 1, max_mod_id)
            _collect_slices(ext, lo, hi, slices)
            lo = hi + 1
        total_est = sum(t for _, _, t in slices)
        print(f"[files {ext}] {len(slices)} slice(s), total rows={total_est}")

        jobs: list[tuple[int, int, int]] = []
        for s_lo, s_hi, s_tot in slices:
            for off in range(0, min(s_tot, MAX_RESULT_WINDOW), PAGE_SIZE_FILES):
                jobs.append((s_lo, s_hi, off))

        def _fetch_job(job: tuple[int, int, int]) -> list[dict[str, Any]]:
            j_lo, j_hi, j_off = job
            res = _gql(
                _FILES_QUERY,
                {"filter": _files_filter(ext, j_lo, j_hi), "offset": j_off, "count": PAGE_SIZE_FILES},
            )
            return (res.get("modFileContents") or {}).get("nodes") or []

        done = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_fetch_job, job) for job in jobs]
            for fut in concurrent.futures.as_completed(futs):
                nodes = fut.result()
                with lock:
                    for n in nodes:
                        if not isinstance(n, dict):
                            continue
                        fname = Path(str(n.get("fileName") or "").replace("\\", "/")).name.strip()
                        if not fname:
                            continue
                        mid = int(n.get("modId") or 0)
                        fid = int(n.get("fileId") or 0)
                        fsize = int(n.get("fileSize") or 0)
                        fpath_low = str(n.get("filePath") or "").replace("\\", "/").lower()
                        fname_low = fname.lower()
                        is_xscal = int(
                            ext == ".dll"
                            and (
                                "xscal" in fpath_low
                                or "/plugins/" in fpath_low
                                or fpath_low.startswith("plugins/")
                                or fname_low == "dxgi.dll"
                            )
                        )
                        key = (fname_low, mid, fsize)
                        prev = dedup.get(key)
                        if prev is None or fid > prev[5]:
                            dedup[key] = (
                                fname_low,
                                fname,
                                normalize_mod_stem(fname),
                                ext,
                                mid,
                                fid,
                                fsize,
                                is_xscal,
                            )
                done += 1
                if done % 50 == 0 or done == len(jobs):
                    print(f"[files {ext}] {done}/{len(jobs)} pages ({len(dedup)} unique fingerprints)")
    return dedup


def write_sqlite(
    out_path: Path,
    mods: dict[int, tuple[Any, ...]],
    files: dict[tuple[str, int, int], tuple[Any, ...]],
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(f".{out_path.name}.tmp")
    if tmp.exists():
        tmp.unlink()
    conn = sqlite3.connect(str(tmp))
    try:
        conn.execute("PRAGMA journal_mode=DELETE;")
        conn.execute("PRAGMA page_size=4096;")
        conn.execute("CREATE TABLE db_meta (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute(
            """
            CREATE TABLE mods (
                mod_id INTEGER PRIMARY KEY,
                name TEXT,
                name_norm TEXT,
                author TEXT,
                uploader TEXT,
                category TEXT,
                version TEXT,
                endorsements INTEGER,
                downloads INTEGER,
                updated_at TEXT,
                summary TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE mod_files (
                file_name_lower TEXT,
                file_name TEXT,
                stem_norm TEXT,
                ext TEXT,
                mod_id INTEGER,
                file_id INTEGER,
                file_size INTEGER,
                is_xscal INTEGER
            )
            """
        )
        conn.executemany(
            "INSERT INTO mods VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            sorted(mods.values(), key=lambda r: r[0]),
        )
        # Keep only files whose mod_id exists in mods (valid public mod links)
        valid_files = [r for r in files.values() if r[4] in mods]
        conn.executemany(
            "INSERT INTO mod_files VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            sorted(valid_files, key=lambda r: (r[0], r[4], -r[5])),
        )
        conn.execute("CREATE INDEX idx_mf_name ON mod_files(file_name_lower)")
        conn.execute("CREATE INDEX idx_mf_stem ON mod_files(stem_norm)")
        conn.execute("CREATE INDEX idx_mf_mod ON mod_files(mod_id)")
        conn.execute("CREATE INDEX idx_mods_name_norm ON mods(name_norm)")

        unique_names = len({r[0] for r in valid_files})
        meta_rows = [
            ("schema_version", "1"),
            ("built_at", _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")),
            ("game_domain", GAME_DOMAIN),
            ("game_id", str(GAME_ID)),
            ("mod_count", str(len(mods))),
            ("file_count", str(len(valid_files))),
            ("unique_filename_count", str(unique_names)),
        ]
        conn.executemany("INSERT INTO db_meta VALUES (?, ?)", meta_rows)
        conn.commit()
        conn.execute("VACUUM")
    finally:
        conn.close()
    os.replace(tmp, out_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build embedded Fallout 76 Nexus mod SQLite database.")
    parser.add_argument("--out", default=str(ROOT / "assets" / "f76_mod_db.sqlite"))
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()

    t0 = time.monotonic()
    mods = harvest_mods()
    max_mod_id = max(mods.keys()) + 50 if mods else 5000
    print(f"[build] max_mod_id={max_mod_id}, harvesting .ba2 & .dll contents...")
    files = harvest_files(max_mod_id, workers=max(1, min(args.workers, 8)))
    out_path = Path(args.out)
    write_sqlite(out_path, mods, files)
    elapsed = time.monotonic() - t0
    print(f"[done] Wrote {out_path} ({out_path.stat().st_size:,} B) in {elapsed:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
