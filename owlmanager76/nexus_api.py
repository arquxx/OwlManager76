"""Pure-stdlib Nexus Mods API client (REST v1 + GraphQL v2 browse + streaming download)."""

from __future__ import annotations

import datetime as _dt
import json
import re
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import quote, unquote, urlparse, urlsplit, urlunsplit

from . import __version__, net
from .i18n import tr
from .logger import emit, emit_exception
from .net import USER_AGENT, NetCancelled, NetError

BASE_URL = "https://api.nexusmods.com/v1"
GRAPHQL_URL = "https://api.nexusmods.com/v2/graphql"
# Required by the Nexus Mods API Acceptable Use Policy
APP_HEADERS = {"User-Agent": USER_AGENT, "Application-Name": "OwlManager76", "Application-Version": __version__}

_MOD_URL_RE = re.compile(r"nexusmods\.com/([^/]+)/mods/(\d+)", re.IGNORECASE)
_DIRECT_MOD_ID_RE = re.compile(r"#?(\d+)")
_GAME_IDS: dict[str, str] = {"fallout76": "2590"}
_GAME_ID_QUERY = """
query ResolveGameId($domain: String!) {
  game(domainName: $domain) {
    id
  }
}
"""

SORT_OPTIONS: dict[str, tuple[str, str]] = {
    "Most Endorsed": ("endorsements", "DESC"),
    "Most Downloaded": ("downloads", "DESC"),
    "Unique Downloads": ("uniqueDownloads", "DESC"),
    "Recently Updated": ("updatedAt", "DESC"),
    "Newest Uploads": ("createdAt", "DESC"),
    "Last Comment": ("lastComment", "DESC"),
    "Name (A-Z)": ("name", "ASC"),
    "Largest Size": ("size", "DESC"),
    "Smallest Size": ("size", "ASC"),
}

LOCAL_SORT_OPTIONS: tuple[str, ...] = (
    "Momentum (Rising)",
    "Endorsements / Month",
    "Endorsement Ratio %",
)

NEXUS_PAGE_LIMIT = 80  # Nexus returns at most 80 mods per request, whatever count is asked for
MAX_BROWSE_COUNT = 400  # largest browse_mods() result, five requests

STALE_CUTOFF_DAYS = 730  # 2 full years

# Exact mod IDs only so actively maintained unofficial forks (e.g. #3006, #3815) remain visible
OBSOLETE_MOD_REASONS: dict[int, str] = {
    287: "Superseded by modern extenders (xScal / ZFE).",
    124: "Redundant/2y+ stale — native Punch Card loadouts built in (see #3006 for active fork).",
    84: "2018 archive (8y+ stale) — superseded by modern plan/tagging mods (e.g. #1409).",
    102: "2020 archive (6y+ stale) — superseded by modern ESP/glow mods.",
}

# Mods the OwlManager76 maintainers flag as fraudulent. They stay visible with a warning so people can see
# why, but OwlManager76 never features them and asks before downloading one.
FRAUD_FLAG_REASON = "Flagged as fraudulent by the OwlManager76 maintainers. Do not install."
FLAGGED_MOD_REASONS: dict[int, str] = {
    151: FRAUD_FLAG_REASON,  # Text Chat (Now with Clans) by Liyalai
}
_FLAGGED_AUTHOR_NAMES: tuple[tuple[str, str], ...] = (("liyalai", "text chat"),)

# Other mod managers do the same job as OwlManager76 and fight over the same files, so they are hidden
# by default. Searching for one by ID or link still shows it.
MOD_MANAGER_IDS: frozenset[int] = frozenset({221, 546, 2090, 3674})
_MOD_MANAGER_RE = re.compile(
    r"\bmod[\s_-]*(?:manager|organi[sz]er)\b|\bmo2\b|\bvortex\s+(?:extension|plugin|support)\b", re.IGNORECASE
)

# Mods known to ship selectable presets, variants or ready-made config templates
PRESET_SUPPORT: dict[int, bool] = {
    949: True,  # Optimized Textures: 1K / 2K packs
    1409: True,  # Tagged Rare Plans: several tagging variants
    1534: True,  # Uni Map: sample map sizes
}
_PRESET_HINT_RE = re.compile(
    r"\bpresets?\b|\bvariants?\b|\btemplates?\b|\bconfigurable\b|\b(?:1|2|4)k\b|\bversions? (?:for|with)\b|\boptional files?\b",
    re.IGNORECASE,
)


def flag_reason_for(mod_id: int, name: str = "", author: str = "", game: str = "fallout76") -> str:
    """Return why a mod is flagged as fraudulent, or an empty string."""
    if game != "fallout76":
        return ""
    if mod_id in FLAGGED_MOD_REASONS:
        return FLAGGED_MOD_REASONS[mod_id]
    low_name, low_author = name.casefold(), author.casefold()
    if any(a in low_author and n in low_name for a, n in _FLAGGED_AUTHOR_NAMES):
        return FRAUD_FLAG_REASON
    return ""


def is_mod_manager_mod(mod_id: int, name: str = "", game: str = "fallout76") -> bool:
    """True for other mod managers (but never for OwlManager76 itself)."""
    if "owlmanager" in name.casefold().replace(" ", ""):
        return False
    if game == "fallout76" and mod_id in MOD_MANAGER_IDS:
        return True
    return bool(_MOD_MANAGER_RE.search(name))


def presets_supported(mod_id: int, name: str = "", summary: str = "") -> bool:
    """Whether a mod ships presets, variants or config templates to choose from."""
    if mod_id in PRESET_SUPPORT:
        return PRESET_SUPPORT[mod_id]
    return bool(_PRESET_HINT_RE.search(f"{name} {summary}"))


TIER_OPTIONS: tuple[str, ...] = (
    "All Tiers",
    "Active Giant",
    "Rising Star",
    "Hidden Gem",
    "Classic Giant",
    "Active",
    "Established",
    "Stale",
    "Obsolete",
    "Niche",
)

_BROWSE_QUERY = """
query BrowseMods(
  $filter: ModsFilter
  $sort: [ModsSort!]
  $offset: Int
  $count: Int
  $facets: ModsFacet
) {
  mods(
    filter: $filter
    sort: $sort
    offset: $offset
    count: $count
    facets: $facets
  ) {
    totalCount
    facetsData
    nodes {
      modId
      name
      author
      version
      downloads
      endorsements
      fileSize
      createdAt
      updatedAt
      adultContent
      summary
      thumbnailUrl
      modCategory {
        name
      }
    }
  }
}
"""

_COLLECTIONS_QUERY = """
query BrowseCollections(
  $filter: CollectionsSearchFilter
  $sort: [CollectionsSearchSort!]
  $offset: Int
  $count: Int
) {
  collectionsV2(filter: $filter, sort: $sort, offset: $offset, count: $count) {
    totalCount
    nodes {
      id
      slug
      name
      summary
      adultContent
      endorsements
      totalDownloads
      tileImage {
        url
      }
      user {
        name
      }
      latestPublishedRevision {
        revisionNumber
        modCount
        fileSize
        updatedAt
      }
      category {
        name
      }
    }
  }
}
"""

_COLLECTION_REVISION_QUERY = """
query CollectionMods(
  $slug: String!
  $revision: Int
  $viewAdultContent: Boolean
  $domainName: String
) {
  collectionRevision(
    slug: $slug
    revision: $revision
    viewAdultContent: $viewAdultContent
    domainName: $domainName
  ) {
    revisionNumber
    modCount
    adultContent
    modFiles {
      fileId
      optional
      file {
        mod {
          modId
          name
          author
          version
          downloads
          endorsements
          fileSize
          createdAt
          updatedAt
          adultContent
          summary
          thumbnailUrl
          modCategory {
            name
          }
        }
      }
    }
  }
}
"""


class NexusAPIError(NetError):
    """Raised when a Nexus Mods API request fails."""


def _parse_iso_dt(raw: str) -> _dt.datetime | None:
    if not raw:
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = _dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_dt.timezone.utc)
    return dt


def compute_mod_standing(
    *,
    endorsements: int,
    downloads: int,
    created_at: str,
    updated_at: str,
    obsolete_reason: str = "",
    now: _dt.datetime | None = None,
) -> tuple[str, float, float, float, int, int]:
    """Return (tier, endorse_per_month, endorse_ratio_pct, momentum_score, age_days, days_since_update)."""
    ref = now or _dt.datetime.now(_dt.timezone.utc)
    created_dt = _parse_iso_dt(created_at) or ref
    updated_dt = _parse_iso_dt(updated_at) or created_dt

    age_days = max(1, (ref - created_dt).days)
    days_since_update = max(0, (ref - updated_dt).days)

    # Floor age at ~7.5 days so brand-new mods don't blow up to infinite velocity
    age_months = max(age_days / 30.4375, 0.25)
    endorse_per_month = endorsements / age_months
    endorse_ratio_pct = (endorsements / max(downloads, 1)) * 100.0

    # Smooth exponential recency decay (no arbitrary day cliffs)
    # 0d=1.00, 30d=0.92, 90d=0.77, 180d=0.60, 365d=0.38, 540d=0.27, >2000d->0.12
    import math

    recency_w = 0.12 + 0.88 * math.exp(-days_since_update / 300.0)

    # Balanced score rewarding rapid endorsement rate + strong endorse/download ratio + freshness
    # Uses log scaling on velocity so mega-giants don't completely drown out smaller rising mods
    velocity_term = math.log1p(max(0.0, endorse_per_month)) * 22.0
    ratio_term = min(endorse_ratio_pct, 12.0) * 6.5
    volume_bonus = min(math.log10(max(endorsements, 1)) * 5.0, 20.0)
    momentum_score = (velocity_term + ratio_term + volume_bonus) * recency_w

    # Transparent, mutually-exclusive standing tier
    if obsolete_reason:
        tier = "Obsolete"
        momentum_score = 0.0
    elif endorsements >= 1000 and days_since_update <= 180:
        tier = "Active Giant"
    elif endorsements >= 1000 and age_days >= 365:
        tier = "Classic Giant"
    elif days_since_update <= 120 and (
        endorse_per_month >= 15.0 or (endorse_ratio_pct >= 3.0 and endorsements >= 20)
    ):
        tier = "Rising Star"
    elif endorsements < 600 and endorsements >= 15 and endorse_ratio_pct >= 3.5 and days_since_update <= 240:
        tier = "Hidden Gem"
    elif days_since_update <= 120:
        tier = "Active"
    elif days_since_update >= STALE_CUTOFF_DAYS:
        tier = "Stale"
    elif age_days >= 365 and endorsements >= 150:
        tier = "Established"
    elif days_since_update > 540:
        tier = "Stale"
    else:
        tier = "Niche"

    return tier, endorse_per_month, endorse_ratio_pct, momentum_score, age_days, days_since_update


@dataclass
class ModSummary:
    mod_id: int
    name: str
    author: str
    version: str
    category: str
    downloads: int
    endorsements: int
    file_size_kb: int
    created_at: str
    updated_at: str
    adult_content: bool
    summary: str
    tier: str = "Niche"
    endorse_per_month: float = 0.0
    endorse_ratio_pct: float = 0.0
    momentum_score: float = 0.0
    age_days: int = 0
    days_since_update: int = 0
    obsolete_reason: str = ""
    is_primary: bool = False
    thumbnail_url: str = ""
    flagged_reason: str = ""
    is_mod_manager: bool = False
    has_presets: bool = False

    @property
    def display_size(self) -> str:
        if self.file_size_kb >= 1024:
            return f"{self.file_size_kb / 1024:.1f} MB"
        return f"{self.file_size_kb} KB"

    @property
    def updated_date(self) -> str:
        return self.updated_at[:10] if self.updated_at else ""

    @property
    def display_rate(self) -> str:
        if self.endorse_per_month >= 100:
            return tr("{rate:.0f}/m", rate=self.endorse_per_month)
        return tr("{rate:.1f}/m", rate=self.endorse_per_month)

    @property
    def display_ratio(self) -> str:
        return f"{self.endorse_ratio_pct:.1f}%"


@dataclass
class BrowseResult:
    total_count: int
    items: list[ModSummary]
    categories: dict[str, int]


@dataclass
class CollectionSummary:
    collection_id: int
    slug: str
    name: str
    author: str
    summary: str
    category: str
    endorsements: int
    downloads: int
    adult_content: bool
    mod_count: int
    revision_number: int
    updated_at: str
    file_size_kb: int = 0
    thumbnail_url: str = ""

    @property
    def updated_date(self) -> str:
        return self.updated_at[:10] if self.updated_at else ""


@dataclass
class CollectionBrowseResult:
    total_count: int
    items: list[CollectionSummary]


@dataclass
class ModFileInfo:
    file_id: int
    name: str
    version: str
    category_name: str
    size_kb: int
    file_name: str
    uploaded_timestamp: int

    @property
    def display_size(self) -> str:
        if self.size_kb >= 1024:
            return f"{self.size_kb / 1024:.1f} MB"
        return f"{self.size_kb} KB"


def parse_mod_input(raw: str, default_game: str = "fallout76") -> tuple[str, int]:
    """Parse either a numeric mod ID (e.g. '1234') or a Nexus mod URL."""
    text = raw.strip()
    if not text:
        raise ValueError(tr("Enter a Nexus mod ID or URL."))

    match = _MOD_URL_RE.search(text)
    if match:
        return match.group(1).lower(), int(match.group(2))

    if text.isdigit():
        return default_game.lower(), int(text)

    raise ValueError(tr("Could not parse mod ID or Nexus URL from: {raw}", raw=repr(raw)))


def _nexus_error(exc: NetError) -> NetError:
    """Explain what an error status means on Nexus Mods. Other failures keep their text."""
    if isinstance(exc, (NexusAPIError, NetCancelled)):
        return exc
    text = str(exc)
    if exc.status is not None:
        hints = {
            401: tr("Invalid or revoked API key — check NEXUS_API_KEY or Settings."),
            403: tr("Access denied — direct download links require Nexus Mods Premium."),
            404: tr("Mod or file not found on Nexus Mods."),
            429: tr("Rate limit hit — wait a moment before retrying."),
        }
        reason = next((s.phrase for s in HTTPStatus if s == exc.status), "")
        detail = hints.get(exc.status) or exc.body.decode("utf-8", errors="replace").strip()[:160]
        text = " — ".join(filter(None, [tr("HTTP {code} ({reason})", code=exc.status, reason=reason), detail]))
    return NexusAPIError(text, exc.kind, status=exc.status, body=exc.body, retry_after=exc.retry_after)


def _request_json(url: str, api_key: str) -> Any:
    key = api_key.strip()
    if not key:
        raise NexusAPIError(tr("No Nexus API key configured. Set NEXUS_API_KEY or configure it in Settings."))
    emit("DEBUG", f"REST GET {url}")
    try:
        return net.request(url, headers={"apikey": key, "accept": "application/json", **APP_HEADERS}).json()
    except NetError as exc:
        raise _nexus_error(exc) from exc


def validate_user(api_key: str) -> dict[str, Any]:
    data = _request_json(f"{BASE_URL}/users/validate.json", api_key)
    if not isinstance(data, dict):
        raise NexusAPIError(tr("Unexpected response from /users/validate.json"))
    return data


def list_mod_files(api_key: str, mod_id: int, game: str = "fallout76") -> list[ModFileInfo]:
    return _parse_mod_files(_request_json(f"{BASE_URL}/games/{game}/mods/{mod_id}/files.json", api_key))


def _parse_mod_files(data: Any) -> list[ModFileInfo]:
    raw_files = data.get("files", []) if isinstance(data, dict) else []
    results: list[ModFileInfo] = []
    for item in raw_files:
        if not isinstance(item, dict) or "file_id" not in item:
            continue
        results.append(
            ModFileInfo(
                file_id=int(item["file_id"]),
                name=str(item.get("name", "")),
                version=str(item.get("version", "")),
                category_name=str(item.get("category_name") or ""),
                size_kb=int(item.get("size_kb") or item.get("size") or 0),
                file_name=str(item.get("file_name", "")),
                uploaded_timestamp=int(item.get("uploaded_timestamp") or 0),
            )
        )
    results.sort(key=lambda f: f.uploaded_timestamp, reverse=True)
    return results


def list_mod_files_with_updates(
    api_key: str, mod_id: int, game: str = "fallout76"
) -> tuple[list[ModFileInfo], dict[int, int]]:
    """Return a mod's files and its author's "this file replaces that one" links as {old id: new id}."""
    data = _request_json(f"{BASE_URL}/games/{game}/mods/{mod_id}/files.json", api_key)
    links = data.get("file_updates") if isinstance(data, dict) else None
    return _parse_mod_files(data), {
        int(r["old_file_id"]): int(r["new_file_id"])
        for r in links or []
        if isinstance(r, dict) and r.get("old_file_id") and r.get("new_file_id")
    }


def get_download_url(api_key: str, mod_id: int, file_id: int, game: str = "fallout76") -> str:
    mirrors = _request_json(
        f"{BASE_URL}/games/{game}/mods/{mod_id}/files/{file_id}/download_link.json",
        api_key,
    )
    if not isinstance(mirrors, list) or not mirrors or not mirrors[0].get("URI"):
        raise NexusAPIError(
            tr("No direct download mirrors returned. Direct links require a Nexus Mods Premium account.")
        )
    return str(mirrors[0]["URI"])


_ARCHIVE_EXTS = {".ba2", ".zip", ".7z", ".rar"}
_CD_UTF8_RE = re.compile(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)")
_CD_PLAIN_RE = re.compile(r'filename\s*=\s*"?([^";]+)"?')


def _sanitize_download_url(url: str) -> str:
    """Percent-encode spaces and control characters in CDN URLs without double-encoding."""
    parts = urlsplit(url.strip())
    safe_path = quote(parts.path, safe="/%:@!$&'()*+,;=-._~")
    safe_query = quote(parts.query, safe="=&?%:@!$'()*+,;/-._~")
    return urlunsplit((parts.scheme, parts.netloc, safe_path, safe_query, parts.fragment))


def _content_disposition_filename(header_val: str) -> str:
    if not header_val:
        return ""
    m = _CD_UTF8_RE.search(header_val)
    if m:
        return unquote(m.group(1)).strip()
    m = _CD_PLAIN_RE.search(header_val)
    if m:
        return m.group(1).strip()
    return ""


def _sniff_archive_ext(path: Path) -> str:
    """Detect archive extension from magic bytes when filename lacks one."""
    try:
        with path.open("rb") as fh:
            head = fh.read(8)
    except OSError:
        return ""
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        return ".zip"
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return ".7z"
    if head.startswith(b"Rar!\x1a\x07"):
        return ".rar"
    if head.startswith(b"BTDX"):
        return ".ba2"
    return ""


def _safe_filename(name: str, fallback: str) -> str:
    base = Path(name).name.strip().rstrip(". ")
    if not base or base in (".", ".."):
        return fallback
    return re.sub(r'[<>:"/\\|?*]', "_", base)


def _download_once(
    url: str, tmp: Path, progress_cb: Callable[[int, int], None] | None, timeout: float
) -> tuple[str, int]:
    """Write the file to tmp. Returns the name the server gives it, if any, and its size."""
    with net.open_stream(url, timeout=timeout) as stream, tmp.open("wb") as fh:
        done = 0
        for chunk in stream:
            fh.write(chunk)
            done += len(chunk)
            if progress_cb is not None:
                progress_cb(done, stream.size)
        return _content_disposition_filename(stream.headers.get("Content-Disposition") or ""), done


def stream_download(
    url: str,
    dest_dir: Path,
    fallback_name: str,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    timeout: float = 60.0,
    attempts: int = 3,
) -> Path:
    """Download a file to dest_dir atomically using a .part temporary file. Starts again when the connection breaks."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    clean_url = _sanitize_download_url(url)
    url_name = Path(unquote(urlsplit(clean_url).path)).name
    target = dest_dir / _safe_filename(url_name, fallback_name)
    tmp = target.with_name(target.name + ".part")

    emit("INFO", f"Download start: {target.name} -> {dest_dir}")
    try:
        for attempt in range(1, attempts + 1):
            try:
                cd_name, done = _download_once(clean_url, tmp, progress_cb, timeout)
                break
            except NetError as exc:
                if attempt == attempts or not exc.temporary:
                    raise
                emit("WARN", f"Download of {target.name} broke off ({exc}), starting again")
                net.pause(net.RETRY_WAIT * attempt)
    except (NetError, OSError) as exc:
        tmp.unlink(missing_ok=True)
        if isinstance(exc, NetCancelled):
            raise
        emit_exception(f"Download failed for {target.name}", exc)
        if isinstance(exc, NetError) and exc.status is not None:
            raise _nexus_error(exc) from exc
        kind = exc.kind if isinstance(exc, NetError) else ""
        raise NexusAPIError(tr("Download failed for {name}: {exc}", name=target.name, exc=exc), kind) from exc
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise

    # Prefer Content-Disposition filename when URL path had no known archive extension
    if target.suffix.lower() not in _ARCHIVE_EXTS and cd_name:
        cand = dest_dir / _safe_filename(cd_name, target.name)
        if cand.suffix.lower() in _ARCHIVE_EXTS:
            emit("INFO", f"Download filename from Content-Disposition: {target.name} -> {cand.name}")
            target = cand

    # Fallback: sniff magic bytes if filename still lacks a valid archive extension
    if target.suffix.lower() not in _ARCHIVE_EXTS:
        sniffed = _sniff_archive_ext(tmp)
        if sniffed:
            emit("INFO", f"Detected archive format '{sniffed}' via magic bytes for {target.name}")
            target = target.with_name(target.name + sniffed)
        else:
            fb_ext = Path(fallback_name).suffix.lower()
            if fb_ext in _ARCHIVE_EXTS:
                emit("WARN", f"Using fallback extension '{fb_ext}' for {target.name}")
                target = target.with_name(target.name + fb_ext)

    tmp.replace(target)
    emit("OK", f"Download complete: {target} ({done} B)")
    return target


def _request_graphql(query: str, variables: dict[str, Any], api_key: str = "") -> dict[str, Any]:
    headers = {"Content-Type": "application/json", "accept": "application/json", **APP_HEADERS}
    if api_key.strip():
        headers["apikey"] = api_key.strip()
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    try:
        # These queries only read, so sending one again is safe
        data = net.request(GRAPHQL_URL, method="POST", headers=headers, body=payload, attempts=3).json()
    except NetError as exc:
        raise _nexus_error(exc) from exc

    if not isinstance(data, dict):
        raise NexusAPIError(tr("Unexpected GraphQL response format."))
    if data.get("errors"):
        msg = "; ".join(str(e.get("message", e)) for e in data["errors"][:3])
        raise NexusAPIError(tr("GraphQL error: {msg}", msg=msg))
    return data.get("data") or {}


def _try_parse_direct_mod_query(raw: str, default_game: str = "fallout76") -> tuple[str, int] | None:
    """Return (game_domain, mod_id) if raw is a Nexus mod URL or numeric ID (e.g. '2763' or '#2763')."""
    text = raw.strip()
    if not text:
        return None
    match = _MOD_URL_RE.search(text)
    if match:
        return match.group(1).lower(), int(match.group(2))
    m_id = _DIRECT_MOD_ID_RE.fullmatch(text)
    if m_id:
        return (default_game.strip().lower() or "fallout76"), int(m_id.group(1))
    return None


def _resolve_game_id(domain: str, api_key: str = "") -> str:
    """Resolve and cache the numeric Nexus gameId for a game domain name."""
    norm = (domain or "fallout76").strip().lower()
    if norm in _GAME_IDS:
        return _GAME_IDS[norm]
    try:
        data = _request_graphql(_GAME_ID_QUERY, {"domain": norm}, api_key=api_key)
        game_obj = data.get("game") or {}
        gid = str(game_obj.get("id") or "").strip()
        if gid:
            _GAME_IDS[norm] = gid
            return gid
    except Exception as exc:
        emit("WARN", f"Could not resolve Nexus gameId for '{norm}': {exc}")
    return ""


def sort_mods(items: list[ModSummary], sort_label: str, descending: bool | None = None) -> list[ModSummary]:
    """Sort mods the way a sort choice does, for lists that are already loaded."""
    keys: dict[str, Any] = {
        "Most Endorsed": lambda m: m.endorsements,
        "Most Downloaded": lambda m: m.downloads,
        "Recently Updated": lambda m: m.updated_at,
        "Newest Uploads": lambda m: m.created_at,
        "Name (A-Z)": lambda m: m.name.casefold(),
        "Largest Size": lambda m: m.file_size_kb,
        "Smallest Size": lambda m: m.file_size_kb,
        "Momentum (Rising)": lambda m: m.momentum_score,
        "Endorsements / Month": lambda m: m.endorse_per_month,
        "Endorsement Ratio %": lambda m: m.endorse_ratio_pct,
    }
    key = keys.get(sort_label)
    if key is None:
        return list(items)
    return sorted(items, key=key, reverse=sorts_descending(sort_label) if descending is None else descending)


def sorts_descending(sort_label: str) -> bool:
    """Return True when a sort choice normally puts the highest value first."""
    return SORT_OPTIONS.get(sort_label, ("", "DESC"))[1] == "DESC"


def browse_mods(
    *,
    game: str = "fallout76",
    query: str = "",
    search_description: bool = False,
    author: str = "",
    category: str = "",
    min_endorsements: int = 0,
    min_downloads: int = 0,
    updated_within_days: int = 0,
    hide_adult: bool = False,
    hide_obsolete: bool = False,
    hide_mod_managers: bool = True,
    direct_download_only: bool = False,
    sort_label: str = "Most Endorsed",
    sort_direction: str | None = None,
    offset: int = 0,
    count: int = 30,
    include_categories: bool = False,
    api_key: str = "",
) -> BrowseResult:
    """Browse, search, filter, and sort Nexus Mods via GraphQL v2 (works without API key for public listings)."""
    target_game = game.strip().lower() or "fallout76"
    text = query.strip()
    author_text = author.strip()
    direct = _try_parse_direct_mod_query(text, target_game) if text else None
    is_explicit_search = bool(direct or text or author_text)

    if direct:
        target_game, target_mod_id = direct
        gid = _resolve_game_id(target_game, api_key=api_key)
        if gid:
            flt: dict[str, Any] = {
                "gameId": [{"value": gid, "op": "EQUALS"}],
                "modId": [{"value": str(target_mod_id), "op": "EQUALS"}],
            }
            apply_obsolete_filter = False
        else:
            direct = None

    if not direct:
        flt = {
            "gameDomainName": [{"value": target_game, "op": "EQUALS"}],
        }

        if text:
            q_or: dict[str, Any] = {
                "op": "OR",
                "name": [{"value": text, "op": "WILDCARD"}],
                "nameStemmed": [{"value": text, "op": "EQUALS"}],
                "author": [{"value": text, "op": "WILDCARD"}],
                "uploader": [{"value": text, "op": "WILDCARD"}],
            }
            if search_description:
                q_or["description"] = [{"value": text, "op": "MATCHES"}]
            flt.setdefault("filter", []).append(q_or)

        if author_text:
            flt.setdefault("filter", []).append(
                {
                    "op": "OR",
                    "author": [{"value": author_text, "op": "WILDCARD"}],
                    "uploader": [{"value": author_text, "op": "WILDCARD"}],
                }
            )

        if category.strip() and category.strip() != "All Categories":
            flt["categoryName"] = [{"value": category.strip(), "op": "EQUALS"}]

        if hide_adult:
            flt["adultContent"] = [{"value": False, "op": "EQUALS"}]

        if direct_download_only:
            flt["directDownloadEnabled"] = [{"value": True, "op": "EQUALS"}]

        if min_endorsements > 0:
            flt["endorsements"] = [{"value": int(min_endorsements), "op": "GTE"}]

        if min_downloads > 0:
            flt["downloads"] = [{"value": int(min_downloads), "op": "GTE"}]

        apply_obsolete_filter = bool(hide_obsolete and not is_explicit_search)
        effective_days = updated_within_days
        if apply_obsolete_filter and (effective_days <= 0 or effective_days > STALE_CUTOFF_DAYS):
            effective_days = STALE_CUTOFF_DAYS
        if effective_days > 0:
            cutoff = int((_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=effective_days)).timestamp())
            flt["updatedAt"] = [{"value": str(cutoff), "op": "GTE"}]

    sort_field, default_dir = SORT_OPTIONS.get(sort_label, ("endorsements", "DESC"))
    direction = (sort_direction or default_dir).upper()
    if direction not in ("ASC", "DESC"):
        direction = default_dir

    variables: dict[str, Any] = {
        "filter": flt,
        "sort": [{sort_field: {"direction": direction}}],
        "offset": max(0, int(offset)),
        "count": 0,
        "facets": {"categoryName": []} if include_categories else {},
    }

    wanted = max(1, min(MAX_BROWSE_COUNT, int(count)))
    start = variables["offset"]
    mods_obj: dict[str, Any] = {}
    nodes: dict[Any, dict[str, Any]] = {}  # by mod id, as a mod can move between two requests
    total_count = 0
    for done in range(0, wanted, NEXUS_PAGE_LIMIT):
        request = {**variables, "offset": start + done, "count": min(NEXUS_PAGE_LIMIT, wanted - done)}
        if done:
            request["facets"] = {}
        page = _request_graphql(_BROWSE_QUERY, request, api_key=api_key).get("mods") or {}
        if not done:
            mods_obj = page
            total_count = int(page.get("totalCount") or 0)
        for node in page.get("nodes") or []:
            if isinstance(node, dict) and node.get("modId") is not None:
                nodes.setdefault(node["modId"], node)
        if start + done + NEXUS_PAGE_LIMIT >= total_count:
            break
    facets_data = mods_obj.get("facetsData") or {}
    raw_cats = facets_data.get("categoryName") or {}
    categories = {str(k): int(v) for k, v in raw_cats.items()} if isinstance(raw_cats, dict) else {}

    now_utc = _dt.datetime.now(_dt.timezone.utc)
    items: list[ModSummary] = []
    for n in nodes.values():
        cat_obj = n.get("modCategory") or {}
        cat_name = str(cat_obj.get("name", "")) if isinstance(cat_obj, dict) else ""
        end_count = int(n.get("endorsements") or 0)
        dl_count = int(n.get("downloads") or 0)
        c_at = str(n.get("createdAt") or "")
        u_at = str(n.get("updatedAt") or "")
        mod_id = int(n["modId"])
        obs_reason = OBSOLETE_MOD_REASONS.get(mod_id, "") if target_game == "fallout76" else ""
        if apply_obsolete_filter and obs_reason:
            continue
        tier, rate, ratio, score, age_d, upd_d = compute_mod_standing(
            endorsements=end_count,
            downloads=dl_count,
            created_at=c_at,
            updated_at=u_at,
            obsolete_reason=obs_reason,
            now=now_utc,
        )
        if apply_obsolete_filter and upd_d >= STALE_CUTOFF_DAYS:
            continue
        mod_name = str(n.get("name") or "")
        mod_summary = str(n.get("summary") or "").replace("\r", " ").strip()
        manager = is_mod_manager_mod(mod_id, mod_name, target_game)
        if manager and hide_mod_managers and not direct:
            continue
        items.append(
            ModSummary(
                mod_id=mod_id,
                name=mod_name,
                author=str(n.get("author") or ""),
                version=str(n.get("version") or ""),
                category=cat_name,
                downloads=dl_count,
                endorsements=end_count,
                file_size_kb=int(n.get("fileSize") or 0),
                created_at=c_at,
                updated_at=u_at,
                adult_content=bool(n.get("adultContent")),
                summary=mod_summary,
                tier=tier,
                endorse_per_month=rate,
                endorse_ratio_pct=ratio,
                momentum_score=score,
                age_days=age_d,
                days_since_update=upd_d,
                obsolete_reason=obs_reason,
                is_primary=(mod_id in PRIMARY_MOD_IDS) if target_game == "fallout76" else False,
                thumbnail_url=_safe_thumbnail_url(n.get("thumbnailUrl")),
                flagged_reason=flag_reason_for(mod_id, mod_name, str(n.get("author") or ""), target_game),
                is_mod_manager=manager,
                has_presets=presets_supported(mod_id, mod_name, mod_summary),
            )
        )

    return BrowseResult(total_count=total_count, items=items, categories=categories)


def _node_to_mod_summary(n: dict[str, Any], target_game: str, now_utc: _dt.datetime) -> ModSummary | None:
    if not isinstance(n, dict) or n.get("modId") is None:
        return None
    cat_obj = n.get("modCategory") or {}
    cat_name = str(cat_obj.get("name", "")) if isinstance(cat_obj, dict) else ""
    end_count = int(n.get("endorsements") or 0)
    dl_count = int(n.get("downloads") or 0)
    c_at = str(n.get("createdAt") or "")
    u_at = str(n.get("updatedAt") or "")
    mod_id = int(n["modId"])
    obs_reason = OBSOLETE_MOD_REASONS.get(mod_id, "") if target_game == "fallout76" else ""
    tier, rate, ratio, score, age_d, upd_d = compute_mod_standing(
        endorsements=end_count,
        downloads=dl_count,
        created_at=c_at,
        updated_at=u_at,
        obsolete_reason=obs_reason,
        now=now_utc,
    )
    mod_name = str(n.get("name") or "")
    mod_author = str(n.get("author") or "")
    mod_summary = str(n.get("summary") or "").replace("\r", " ").strip()
    return ModSummary(
        mod_id=mod_id,
        name=mod_name,
        author=mod_author,
        version=str(n.get("version") or ""),
        category=cat_name,
        downloads=dl_count,
        endorsements=end_count,
        file_size_kb=int(n.get("fileSize") or 0),
        created_at=c_at,
        updated_at=u_at,
        adult_content=bool(n.get("adultContent")),
        summary=mod_summary,
        tier=tier,
        endorse_per_month=rate,
        endorse_ratio_pct=ratio,
        momentum_score=score,
        age_days=age_d,
        days_since_update=upd_d,
        obsolete_reason=obs_reason,
        is_primary=(mod_id in PRIMARY_MOD_IDS) if target_game == "fallout76" else False,
        thumbnail_url=_safe_thumbnail_url(n.get("thumbnailUrl")),
        flagged_reason=flag_reason_for(mod_id, mod_name, mod_author, target_game),
        is_mod_manager=is_mod_manager_mod(mod_id, mod_name, target_game),
        has_presets=presets_supported(mod_id, mod_name, mod_summary),
    )


def browse_collections(
    *,
    game: str = "fallout76",
    query: str = "",
    hide_adult: bool = False,
    sort_label: str = "Most Endorsed",
    sort_direction: str | None = None,
    offset: int = 0,
    count: int = 50,
    api_key: str = "",
) -> CollectionBrowseResult:
    """Fetch Nexus Mods collections for a game via GraphQL v2 (works without API key)."""
    target_game = game.strip().lower() or "fallout76"
    flt: dict[str, Any] = {"gameDomain": [{"value": target_game, "op": "EQUALS"}]}
    text = query.strip()
    if text:
        flt["generalSearch"] = [{"value": text, "op": "WILDCARD"}]
    if hide_adult:
        flt["adultContent"] = [{"value": False, "op": "EQUALS"}]

    col_sort_map = {
        "Most Endorsed": ("endorsements", "DESC"),
        "Most Downloaded": ("downloads", "DESC"),
        "Recently Updated": ("recentRating", "DESC"),
        "Newest Uploads": ("createdAt", "DESC"),
        "Name (A-Z)": ("name", "ASC"),
    }
    sort_field, default_dir = col_sort_map.get(sort_label, ("endorsements", "DESC"))
    direction = (sort_direction or default_dir).upper()
    if direction not in ("ASC", "DESC"):
        direction = default_dir

    wanted = max(1, min(MAX_BROWSE_COUNT, int(count)))
    variables = {
        "filter": flt,
        "sort": [{sort_field: {"direction": direction}}],
        "offset": max(0, int(offset)),
        "count": wanted,
    }
    data = _request_graphql(_COLLECTIONS_QUERY, variables, api_key=api_key).get("collectionsV2") or {}
    total_count = int(data.get("totalCount") or 0)
    items: list[CollectionSummary] = []
    for node in data.get("nodes") or []:
        if not isinstance(node, dict) or not node.get("slug"):
            continue
        rev = node.get("latestPublishedRevision") or {}
        cat_obj = node.get("category") or {}
        user_obj = node.get("user") or {}
        tile_obj = node.get("tileImage") or {}
        raw_size = rev.get("fileSize") or 0
        try:
            size_kb = int(raw_size) // 1024
        except (TypeError, ValueError):
            size_kb = 0
        items.append(
            CollectionSummary(
                collection_id=int(node.get("id") or 0),
                slug=str(node["slug"]),
                name=str(node.get("name") or node["slug"]),
                author=str(user_obj.get("name") or ""),
                summary=str(node.get("summary") or "").replace("\r", " ").strip(),
                category=str(cat_obj.get("name") or "Collection"),
                endorsements=int(node.get("endorsements") or 0),
                downloads=int(node.get("totalDownloads") or 0),
                adult_content=bool(node.get("adultContent")),
                mod_count=int(rev.get("modCount") or 0),
                revision_number=int(rev.get("revisionNumber") or 0),
                updated_at=str(rev.get("updatedAt") or ""),
                file_size_kb=size_kb,
                thumbnail_url=_safe_thumbnail_url(tile_obj.get("url") if isinstance(tile_obj, dict) else ""),
            )
        )
    return CollectionBrowseResult(total_count=total_count, items=items)


def get_collection_mods(
    slug: str,
    *,
    revision: int | None = None,
    game: str = "fallout76",
    view_adult: bool = True,
    api_key: str = "",
) -> list[ModSummary]:
    """Fetch the deduplicated mod list inside a Nexus Mods collection revision."""
    target_game = game.strip().lower() or "fallout76"
    variables: dict[str, Any] = {
        "slug": slug.strip(),
        "viewAdultContent": bool(view_adult),
        "domainName": target_game,
    }
    if revision is not None and int(revision) > 0:
        variables["revision"] = int(revision)
    rev_obj = (
        _request_graphql(_COLLECTION_REVISION_QUERY, variables, api_key=api_key).get("collectionRevision") or {}
    )
    now_utc = _dt.datetime.now(_dt.timezone.utc)
    seen: set[int] = set()
    items: list[ModSummary] = []
    for entry in rev_obj.get("modFiles") or []:
        if not isinstance(entry, dict):
            continue
        file_obj = entry.get("file") or {}
        mod_node = file_obj.get("mod") if isinstance(file_obj, dict) else None
        summary = _node_to_mod_summary(mod_node, target_game, now_utc)
        if summary is None or summary.mod_id in seen:
            continue
        seen.add(summary.mod_id)
        items.append(summary)
    return items


def _safe_thumbnail_url(raw: Any) -> str:
    """Keep only https thumbnails served by Nexus Mods."""
    url = str(raw or "").strip()
    if not url:
        return ""
    parts = urlparse(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not (host == "nexusmods.com" or host.endswith(".nexusmods.com")):
        return ""
    return url


PRIMARY_MOD_IDS: tuple[int, ...] = (4183, 3231)

# Curated, live-verified Fallout 76 Featured picks (zero obsolete/superseded mods).
FEATURED_MODS: tuple[dict[str, object], ...] = (
    {
        "mod_id": 4183,
        "name": "xScal - Fallout76 Scaleform Extender",
        "author": "DCHoaxer",
        "category": "Utilities",
        "endorsements": 0,
        "primary": True,
        "summary": "Essential core Scaleform UI extender, Libdeflate fast-load engine & .dll plugin loader (dxgi.dll + Data/XSCAL/Plugins/).",
    },
    {
        "mod_id": 3231,
        "name": "BetterFishing - Relax and Catch More Fish",
        "author": "owlyyy",
        "category": "Gameplay Effects and Changes",
        "endorsements": 515,
        "primary": True,
        "summary": "Smoother, clearer fishing visuals and HUD quality-of-life improvements by owlyyy.",
    },
    {
        "mod_id": 3615,
        "name": "Better Abraxo Finder 150 challenge ESP - Red Laser",
        "author": "owlyyy n bethesda",
        "category": "Models and Textures",
        "endorsements": 148,
        "summary": "High-visibility red laser marker for Abraxo challenge hunts.",
    },
    {
        "mod_id": 55,
        "name": "RatMonkeys Easy Sorting and Tagging",
        "author": "L0n36unm4n",
        "category": "User Interface",
        "endorsements": 3012,
        "summary": "Clean inventory prefixes and sorting tags for fast gear management.",
    },
    {
        "mod_id": 1316,
        "name": "Fast Terminals - Instantly text display",
        "author": "Unikko",
        "category": "User Interface",
        "endorsements": 1772,
        "summary": "Displays terminal text instantaneously without slow typewriter delay.",
    },
    {
        "mod_id": 146,
        "name": "IconSortingTags",
        "author": "McGuffin",
        "category": "User Interface",
        "endorsements": 1644,
        "summary": "Crisp icon prefixes beside inventory categories, meds, food, and armor.",
    },
    {
        "mod_id": 949,
        "name": "Fallout76 Optimized Textures",
        "author": "Gaz",
        "category": "Performance",
        "endorsements": 1537,
        "summary": "Cleaner, lower-overhead texture pack for smoother framerate and less VRAM use.",
    },
    {
        "mod_id": 1534,
        "name": "Uni Map - Multi Map Extender",
        "author": "Unikko",
        "category": "User Interface",
        "endorsements": 1368,
        "summary": "Extended, sharp world map with optional event & resource overlays.",
    },
    {
        "mod_id": 1409,
        "name": "Tagged Rare Plans and Apparel",
        "author": "datablitz7",
        "category": "User Interface",
        "endorsements": 1189,
        "summary": "Clearly flags rare plans, recipes, and apparel so nothing gets scrapped.",
    },
    {
        "mod_id": 3106,
        "name": "Improved HUD",
        "author": "DCHoaxer",
        "category": "User Interface",
        "endorsements": 1111,
        "summary": "Modern, uncluttered HUD polish for cleaner combat and exploration.",
    },
)


def get_featured_mods() -> list[ModSummary]:
    """Return curated Featured ModSummary items instantly (works online or offline)."""
    items: list[ModSummary] = []
    for entry in FEATURED_MODS:
        items.append(
            ModSummary(
                mod_id=int(entry["mod_id"]),
                name=str(entry["name"]),
                author=str(entry["author"]),
                version="latest",
                category=str(entry["category"]),
                downloads=0,
                endorsements=int(entry["endorsements"]),
                file_size_kb=0,
                created_at="",
                updated_at="",
                adult_content=False,
                summary=str(entry["summary"]),
                tier="Featured",
                is_primary=bool(entry.get("primary", False)),
                has_presets=presets_supported(int(entry["mod_id"]), str(entry["name"]), str(entry["summary"])),
            )
        )
    return items


def get_primary_mods() -> list[ModSummary]:
    """Return the primary recommended starter mods (xScal + BetterFishing)."""
    return [m for m in get_featured_mods() if m.is_primary]
