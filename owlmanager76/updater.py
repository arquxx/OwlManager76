"""Robust HTTPS auto-updater for OwlManager76.

Defaults to HTTPS endpoint https://f76.online with automatic multi-endpoint
failover support. Uses pure Python stdlib only.

Security & reliability guarantees:
- Strict URL scheme validation (http/https only; blocks HTTPS->HTTP downgrade)
- Dual-port failover with exponential backoff retries & per-endpoint diagnostics
- Streaming .part download with size cap, cancellation, and live SHA-256 verification
- Optional constant-time HMAC-SHA256 manifest signature verification
- Zip-slip / path traversal / symlink / decompression-bomb archive guards
- Timestamped backup archive + atomic staging swap with automatic rollback on failure
- Safe handling of locked files via a PowerShell apply-and-restart helper in the packaged Windows app
"""

from __future__ import annotations

import ctypes
import datetime as _dt
import hashlib
import hmac
import http.client
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from . import __version__, display_version
from .i18n import tr
from .logger import emit
from .paths import get_update_backups_dir, get_updates_dir

DEFAULT_UPDATE_ENDPOINTS: tuple[str, ...] = (
    "https://f76.online",
)


def _allow_insecure_http() -> bool:
    return os.getenv("OWLMANAGER_ALLOW_INSECURE_HTTP", "").strip().lower() in ("1", "true", "yes")

MANIFEST_PATHS: tuple[str, ...] = (
    "/api/update/manifest.json",
    "/manifest.json",
    "/version.json",
)

UPDATE_CACHE_DIR = get_updates_dir()
UPDATE_BACKUP_DIR = get_update_backups_dir()
UPDATE_STAGE_DIR = UPDATE_CACHE_DIR / "stage"

MAX_MANIFEST_BYTES = 512 * 1024  # 512 KB
MAX_UPDATE_BYTES = 250 * 1024 * 1024  # 250 MB
MAX_EXTRACTED_BYTES = 500 * 1024 * 1024  # 500 MB
MAX_BACKUPS_KEEP = 5
DOWNLOAD_CHUNK_BYTES = 64 * 1024
USER_AGENT = f"OwlManager76/{__version__} (+AutoUpdater)"

# Never overwrite user state, venvs, downloads, or repo metadata during in-place update.
PROTECTED_TOP_NAMES = {
    ".venv",
    ".git",
    "__pycache__",
    "downloads",
    "update_backups",
    "updates",
    ".owlmanager76_config.json",
}

WINDOWS_EXE = "OwlManager76.exe"
# What the Windows package consists of. The installer's folder also holds the user's data.
WINDOWS_APP_NAMES = (WINDOWS_EXE, "_internal")

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_SEMVER_RE = re.compile(
    r"^\s*v?(?P<major>\d+)\.(?P<minor>\d+)(?:\.(?P<patch>\d+))?(?:-(?P<pre>[0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?\s*$"
)


class UpdateError(RuntimeError):
    """Base error for auto-updater operations."""


class IntegrityError(UpdateError):
    """Raised when SHA-256 checksum or manifest signature verification fails."""


class CancelledError(UpdateError):
    """Raised when a user cancels an active update download."""


@dataclass(frozen=True)
class UpdateManifest:
    version: str
    channel: str
    url: str
    sha256: str
    size_bytes: int
    changelog: str
    published_at: str = ""
    min_version: str = ""
    mandatory: bool = False
    signature: str = ""
    endpoint_used: str = ""


@dataclass(frozen=True)
class EndpointProbeResult:
    endpoint: str
    reachable: bool
    status_code: int | None
    latency_ms: float
    detail: str


@dataclass(frozen=True)
class UpdateCheckResult:
    current_version: str
    update_available: bool
    manifest: UpdateManifest | None
    endpoint_used: str
    errors: list[str] = field(default_factory=list)
    skipped: bool = False


@dataclass(frozen=True)
class ApplyResult:
    applied_version: str
    files_updated: int
    backup_path: Path | None
    restart_required: bool
    helper_script: Path | None = None


def is_windows_app() -> bool:
    """Return True for the packaged Windows app, which can't run a source update."""
    return bool(getattr(sys, "frozen", False))


def parse_semver(version: str) -> tuple[int, int, int, int, str]:
    """Parse version string into a sortable tuple (major, minor, patch, is_release, pre).

    Final releases sort higher than pre-releases of the same numeric version:
    2.2.0-beta.1 < 2.2.0
    """
    m = _SEMVER_RE.match(version or "")
    if not m:
        raise UpdateError(tr("Invalid semantic version: {version}", version=repr(version)))
    major = int(m.group("major"))
    minor = int(m.group("minor"))
    patch = int(m.group("patch") or 0)
    pre = (m.group("pre") or "").strip()
    is_release = 0 if pre else 1
    return (major, minor, patch, is_release, pre.lower())


def is_newer_version(candidate: str, current: str) -> bool:
    return parse_semver(candidate) > parse_semver(current)


def normalize_endpoint(raw: str) -> str:
    """Validate and normalize an update endpoint URL (http/https only)."""
    cleaned = (raw or "").strip().rstrip("/")
    if not cleaned:
        raise UpdateError(tr("Empty update endpoint URL."))
    if "://" not in cleaned:
        cleaned = f"http://{cleaned}"
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise UpdateError(tr("Unsupported endpoint scheme {scheme} (only http/https allowed).", scheme=repr(parsed.scheme)))
    if not parsed.hostname:
        raise UpdateError(tr("Invalid update endpoint URL: {raw}", raw=repr(raw)))
    return cleaned


def _validate_download_url(raw_url: str, base_endpoint: str) -> str:
    resolved = urllib.parse.urljoin(base_endpoint.rstrip("/") + "/", (raw_url or "").strip())
    parsed_res = urllib.parse.urlparse(resolved)
    parsed_base = urllib.parse.urlparse(base_endpoint)
    if parsed_res.scheme not in ("http", "https"):
        raise UpdateError(tr("Blocked unsafe update download URL scheme: {scheme}", scheme=repr(parsed_res.scheme)))
    if parsed_res.scheme == "http" and not _allow_insecure_http():
        raise IntegrityError(
            tr("Blocked insecure plain-HTTP update URL (use https:// or set OWLMANAGER_ALLOW_INSECURE_HTTP=1).")
        )
    if parsed_base.scheme == "https" and parsed_res.scheme == "http":
        raise IntegrityError(tr("Blocked HTTPS -> HTTP downgrade in update download URL."))
    if not parsed_res.hostname:
        raise UpdateError(tr("Invalid download URL: {raw_url}", raw_url=repr(raw_url)))
    return resolved


def canonical_manifest_payload(version: str, channel: str, url: str, sha256: str, size_bytes: int) -> bytes:
    """Canonical bytes covered by optional HMAC-SHA256 manifest signature."""
    raw = f"{version.strip()}|{channel.strip().lower()}|{url.strip()}|{sha256.strip().lower()}|{int(size_bytes)}"
    return raw.encode("utf-8")


def verify_manifest_signature(manifest: UpdateManifest, secret: str) -> bool:
    """Verify optional HMAC-SHA256 signature using constant-time compare."""
    sec = (secret or "").strip()
    if not sec:
        return True
    if not manifest.signature:
        raise IntegrityError(tr("Update manifest is missing required HMAC signature."))
    expected = hmac.new(
        sec.encode("utf-8"),
        canonical_manifest_payload(
            manifest.version,
            manifest.channel,
            manifest.url,
            manifest.sha256,
            manifest.size_bytes,
        ),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected.lower(), manifest.signature.strip().lower()):
        raise IntegrityError(tr("Update manifest HMAC signature mismatch — aborting update."))
    return True


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


class _NoDowngradeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old_scheme = urllib.parse.urlparse(req.full_url).scheme
        new_scheme = urllib.parse.urlparse(newurl).scheme
        if new_scheme not in ("http", "https"):
            raise IntegrityError(tr("Blocked unsafe redirect scheme: {new_scheme}", new_scheme=repr(new_scheme)))
        if old_scheme == "https" and new_scheme == "http":
            raise IntegrityError(tr("Blocked HTTPS -> HTTP redirect downgrade."))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_url(url: str, timeout: float) -> http.client.HTTPResponse:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "http" and not _allow_insecure_http():
        raise IntegrityError(
            tr("Blocked insecure plain-HTTP update URL (use https:// or set OWLMANAGER_ALLOW_INSECURE_HTTP=1).")
        )
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, */*"})
    handlers: list[urllib.request.BaseHandler] = [_NoDowngradeRedirectHandler()]
    if url.lower().startswith("https://"):
        handlers.append(urllib.request.HTTPSHandler(context=_build_ssl_context()))
    opener = urllib.request.build_opener(*handlers)
    return opener.open(req, timeout=timeout)


def _retry_delay(attempt: int) -> float:
    return min(2.0, 0.35 * (2**attempt))


def _resolve_endpoints(endpoints: list[str] | tuple[str, ...] | None) -> list[str]:
    source = list(endpoints) if endpoints else list(DEFAULT_UPDATE_ENDPOINTS)
    seen: set[str] = set()
    clean: list[str] = []
    for raw in source:
        if not (raw or "").strip():
            continue
        norm = normalize_endpoint(raw)
        if norm not in seen:
            seen.add(norm)
            clean.append(norm)
    if not clean:
        clean = list(DEFAULT_UPDATE_ENDPOINTS)
    return clean


def _parse_manifest_dict(
    raw: dict,
    endpoint_used: str,
    sha256_required: bool,
    hmac_secret: str,
) -> UpdateManifest:
    if not isinstance(raw, dict):
        raise UpdateError(tr("Manifest JSON must be an object."))
    version = str(raw.get("version") or "").strip()
    parse_semver(version)  # validates syntax

    if is_windows_app():
        platforms = raw.get("platforms")
        package = platforms.get("windows") if isinstance(platforms, dict) else None
        if isinstance(package, dict):
            raw = {**raw, **{k: package.get(k) for k in ("url", "sha256", "size_bytes", "signature")}}

    url = str(raw.get("url") or raw.get("download_url") or "").strip()
    if not url:
        raise UpdateError(tr("Manifest is missing 'url'."))
    resolved_url = _validate_download_url(url, endpoint_used)

    sha256 = str(raw.get("sha256") or raw.get("hash") or raw.get("checksum") or "").strip().lower()
    if sha256_required and not sha256:
        raise IntegrityError(tr("Manifest is missing required 'sha256' checksum."))
    if sha256 and not _SHA256_RE.match(sha256):
        raise IntegrityError(tr("Manifest contains invalid SHA-256 hex digest: {sha256}", sha256=repr(sha256)))

    try:
        size_bytes = max(0, int(raw.get("size_bytes") or raw.get("size") or 0))
    except (TypeError, ValueError) as exc:
        raise UpdateError(tr("Invalid size_bytes in manifest: {exc}", exc=exc)) from exc
    if size_bytes > MAX_UPDATE_BYTES:
        raise IntegrityError(tr("Update size {size_bytes} exceeds cap {MAX_UPDATE_BYTES} bytes.", size_bytes=size_bytes, MAX_UPDATE_BYTES=MAX_UPDATE_BYTES))

    channel = str(raw.get("channel") or "stable").strip().lower()
    changelog = str(raw.get("changelog") or raw.get("notes") or "").strip()
    published_at = str(raw.get("published_at") or "").strip()
    min_version = str(raw.get("min_version") or "").strip()
    mandatory = bool(raw.get("mandatory", False))
    signature = str(raw.get("signature") or "").strip()

    manifest = UpdateManifest(
        version=version,
        channel=channel,
        url=resolved_url,
        sha256=sha256,
        size_bytes=size_bytes,
        changelog=changelog,
        published_at=published_at,
        min_version=min_version,
        mandatory=mandatory,
        signature=signature,
        endpoint_used=endpoint_used,
    )
    verify_manifest_signature(replace(manifest, url=url), hmac_secret)  # signed as published
    return manifest


def probe_update_endpoints(
    endpoints: list[str] | tuple[str, ...] | None = None,
    timeout: float = 3.0,
) -> list[EndpointProbeResult]:
    """Probe each configured update endpoint (default: https://f76.online)."""
    results: list[EndpointProbeResult] = []
    for ep in _resolve_endpoints(endpoints):
        t0 = time.perf_counter()
        last_err = ""
        status_code: int | None = None
        reachable = False
        for path in ("/health", *MANIFEST_PATHS):
            url = f"{ep}{path}"
            try:
                with _open_url(url, timeout=timeout) as resp:
                    status_code = getattr(resp, "status", 200)
                    resp.read(256)
                    reachable = 200 <= int(status_code) < 400
                    last_err = f"OK ({path})"
                    break
            except urllib.error.HTTPError as exc:
                status_code = exc.code
                if exc.code == 404:
                    last_err = f"HTTP 404 on {path}"
                    continue
                reachable = True  # Server is responding on TCP/HTTP
                last_err = f"HTTP {exc.code} on {path}"
                break
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                break
        latency_ms = (time.perf_counter() - t0) * 1000.0
        results.append(
            EndpointProbeResult(
                endpoint=ep,
                reachable=reachable,
                status_code=status_code,
                latency_ms=round(latency_ms, 1),
                detail=last_err,
            )
        )
    return results


def check_for_updates(
    current_version: str = __version__,
    endpoints: list[str] | tuple[str, ...] | None = None,
    channel: str = "stable",
    timeout: float = 4.0,
    max_retries: int = 1,
    sha256_required: bool = True,
    hmac_secret: str = "",
    skipped_version: str = "",
) -> UpdateCheckResult:
    """Query update endpoints with automatic port failover and manifest validation."""
    eps = _resolve_endpoints(endpoints)
    errors: list[str] = []
    ch = (channel or "stable").strip().lower()
    qs = urllib.parse.urlencode({"channel": ch, "current": current_version})
    env_secret = os.getenv("OWLMANAGER_UPDATE_SECRET", "").strip()
    secret = env_secret or (hmac_secret or "").strip()

    for ep in eps:
        for path in MANIFEST_PATHS:
            url = f"{ep}{path}?{qs}" if path.startswith("/api/") else f"{ep}{path}"
            for attempt in range(max_retries + 1):
                try:
                    with _open_url(url, timeout=timeout) as resp:
                        raw_bytes = resp.read(MAX_MANIFEST_BYTES + 1)
                        if len(raw_bytes) > MAX_MANIFEST_BYTES:
                            raise IntegrityError(tr("Manifest exceeds maximum allowed size."))
                    data = json.loads(raw_bytes.decode("utf-8"))
                    manifest = _parse_manifest_dict(data, ep, sha256_required=sha256_required, hmac_secret=secret)

                    # Channel filter: allow stable manifest on beta channel, never vice-versa unless matching
                    if ch == "stable" and manifest.channel not in ("stable", "release", ""):
                        errors.append(f"{ep}{path}: channel mismatch ({manifest.channel})")
                        break

                    if manifest.min_version:
                        try:
                            if parse_semver(current_version) < parse_semver(manifest.min_version):
                                raise UpdateError(
                                    tr("Current version {current_version} is below minimum supported {min_version}.", current_version=current_version, min_version=manifest.min_version)
                                )
                        except UpdateError as exc:
                            errors.append(f"{ep}: {exc}")
                            break

                    newer = is_newer_version(manifest.version, current_version)
                    skipped = bool(
                        newer
                        and not manifest.mandatory
                        and skipped_version
                        and manifest.version.lstrip("v") == skipped_version.lstrip("v")
                    )
                    emit("INFO", f"Update check via {ep}: current={current_version}, remote={manifest.version}, newer={newer}")
                    return UpdateCheckResult(
                        current_version=current_version,
                        update_available=newer and not skipped,
                        manifest=manifest,
                        endpoint_used=ep,
                        errors=errors,
                        skipped=skipped,
                    )
                except urllib.error.HTTPError as exc:
                    if exc.code == 404:
                        break  # Try next manifest path
                    errors.append(f"{ep}{path}: HTTP {exc.code}")
                    if exc.code in (429, 500, 502, 503, 504) and attempt < max_retries:
                        time.sleep(_retry_delay(attempt))
                        continue
                    break
                except (IntegrityError, json.JSONDecodeError, UpdateError) as exc:
                    errors.append(f"{ep}{path}: {exc}")
                    break
                except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
                    errors.append(f"{ep}{path}: {exc}")
                    if attempt < max_retries:
                        time.sleep(_retry_delay(attempt))
                        continue
                    break

    emit("WARN", f"All update endpoints unreachable/invalid ({len(errors)} error(s)).")
    return UpdateCheckResult(
        current_version=current_version,
        update_available=False,
        manifest=None,
        endpoint_used="",
        errors=errors,
    )


def _candidate_download_urls(manifest: UpdateManifest, endpoints: list[str]) -> list[str]:
    """Build ordered artifact URLs so if port 25555 fails mid-download we fail over to 25545."""
    urls: list[str] = [manifest.url]
    parsed = urllib.parse.urlparse(manifest.url)
    path_q = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    for ep in endpoints:
        alt = _validate_download_url(path_q, ep)
        if alt not in urls:
            urls.append(alt)
    return urls


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(DOWNLOAD_CHUNK_BYTES)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def download_update(
    manifest: UpdateManifest,
    dest_dir: Path = UPDATE_CACHE_DIR,
    endpoints: list[str] | tuple[str, ...] | None = None,
    timeout: float = 20.0,
    max_retries: int = 2,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Download update archive with dual-port failover, streaming SHA-256 verification, and atomic rename."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_ver = re.sub(r"[^0-9A-Za-z._-]", "_", manifest.version)
    final_path = dest_dir / f"OwlManager76-{safe_ver}.zip"
    part_path = final_path.with_suffix(".zip.part")

    eps = _resolve_endpoints(endpoints)
    urls = _candidate_download_urls(manifest, eps)
    errors: list[str] = []

    for url in urls:
        for attempt in range(max_retries + 1):
            if cancel_event and cancel_event.is_set():
                part_path.unlink(missing_ok=True)
                raise CancelledError(tr("Update download cancelled by user."))
            try:
                if progress_cb:
                    progress_cb(0, manifest.size_bytes, tr("Connecting to {url}...", url=url))
                with _open_url(url, timeout=timeout) as resp:
                    header_len = resp.headers.get("Content-Length")
                    total = manifest.size_bytes or (int(header_len) if header_len and header_len.isdigit() else 0)
                    if total > MAX_UPDATE_BYTES:
                        raise IntegrityError(tr("Server reported oversized update ({total} bytes).", total=total))
                    hasher = hashlib.sha256()
                    downloaded = 0
                    with part_path.open("wb") as out:
                        while True:
                            if cancel_event and cancel_event.is_set():
                                out.close()
                                part_path.unlink(missing_ok=True)
                                raise CancelledError(tr("Update download cancelled by user."))
                            chunk = resp.read(DOWNLOAD_CHUNK_BYTES)
                            if not chunk:
                                break
                            downloaded += len(chunk)
                            if downloaded > MAX_UPDATE_BYTES:
                                out.close()
                                part_path.unlink(missing_ok=True)
                                raise IntegrityError(tr("Update stream exceeded maximum allowed size."))
                            hasher.update(chunk)
                            out.write(chunk)
                            if progress_cb:
                                pct = int(downloaded * 100 / total) if total > 0 else 0
                                progress_cb(downloaded, total, tr("Downloading v{version} ({pct}%)...", version=display_version(manifest.version), pct=pct))

                if manifest.size_bytes and downloaded != manifest.size_bytes:
                    part_path.unlink(missing_ok=True)
                    raise IntegrityError(
                        tr("Downloaded size mismatch: expected {size_bytes} bytes, got {downloaded}.", size_bytes=manifest.size_bytes, downloaded=downloaded)
                    )
                digest = hasher.hexdigest().lower()
                if manifest.sha256 and digest != manifest.sha256.lower():
                    part_path.unlink(missing_ok=True)
                    raise IntegrityError(
                        tr("SHA-256 mismatch! Expected {value}..., got {value2}...", value=manifest.sha256[:16], value2=digest[:16])
                    )

                os.replace(part_path, final_path)
                emit("OK", f"Downloaded & verified update v{manifest.version} from {url} (sha256={digest[:12]}...)")
                if progress_cb:
                    progress_cb(downloaded, downloaded, tr("Verified v{version} (SHA-256 OK)", version=display_version(manifest.version)))
                return final_path
            except (CancelledError, IntegrityError):
                raise
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, http.client.HTTPException) as exc:
                part_path.unlink(missing_ok=True)
                errors.append(f"{url} (try {attempt + 1}): {exc}")
                if attempt < max_retries:
                    time.sleep(_retry_delay(attempt))
                    continue
                break

    raise UpdateError(tr("Failed to download update from all endpoints:\n") + "\n".join(errors))


def _is_symlink_info(info: zipfile.ZipInfo) -> bool:
    return (info.external_attr >> 16) & 0o170000 == 0o120000


def _strip_common_root(stage_dir: Path) -> Path:
    entries = [p for p in stage_dir.iterdir() if p.name not in ("__MACOSX",)]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return stage_dir


def extract_update_archive(zip_path: Path, stage_dir: Path = UPDATE_STAGE_DIR) -> Path:
    """Safely extract update archive with zip-slip, symlink, and decompression-bomb guards."""
    active_stage = stage_dir
    if active_stage.exists():
        try:
            shutil.rmtree(active_stage)
        except OSError as exc:
            # Windows AV / Explorer can transiently lock old stage files; switch to a fresh stage dir
            fallback_name = f"{stage_dir.name}_{int(time.time())}_{os.getpid()}"
            active_stage = stage_dir.parent / fallback_name
            emit("WARN", f"Could not clear previous update stage dir ({exc}); using fresh stage {active_stage}")
    try:
        active_stage.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        from .paths import get_safe_temp_root

        active_stage = get_safe_temp_root() / f"update_stage_{int(time.time())}_{os.getpid()}"
        active_stage.mkdir(parents=True, exist_ok=True)
        emit("WARN", f"Update stage dir unavailable ({exc}); fell back to {active_stage}")
    stage_resolved = active_stage.resolve()
    total_uncompressed = 0
    emit("INFO", f"Extracting update archive {zip_path.name} -> {stage_resolved}")

    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            if _is_symlink_info(info):
                raise IntegrityError(tr("Blocked symlink entry in update archive: {filename}", filename=info.filename))
            norm_name = info.filename.replace("\\", "/")
            if norm_name.startswith("/") or ".." in Path(norm_name).parts or ":" in norm_name.split("/")[0]:
                raise IntegrityError(tr("Blocked unsafe path in update archive: {filename}", filename=info.filename))
            total_uncompressed += info.file_size
            if total_uncompressed > MAX_EXTRACTED_BYTES:
                raise IntegrityError(tr("Update archive exceeds safe extracted size limit."))
            target = (stage_resolved / norm_name).resolve()
            try:
                target.relative_to(stage_resolved)
            except ValueError as exc:
                raise IntegrityError(tr("Zip-slip attempt blocked: {filename}", filename=info.filename)) from exc
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst, length=DOWNLOAD_CHUNK_BYTES)

    return _strip_common_root(active_stage)


def _prune_old_backups(backup_dir: Path, keep: int = MAX_BACKUPS_KEEP) -> None:
    if not backup_dir.is_dir():
        return
    zips = sorted(backup_dir.glob("backup_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in zips[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


def create_app_backup(app_root: Path, current_version: str = __version__, backup_dir: Path = UPDATE_BACKUP_DIR) -> Path:
    """Create a timestamped backup zip of current application files (excluding protected user/venv dirs)."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_ver = re.sub(r"[^0-9A-Za-z._-]", "_", current_version)
    bak_path = backup_dir / f"backup_{safe_ver}_{stamp}.zip"

    with zipfile.ZipFile(bak_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in app_root.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(app_root)
            if rel.parts[0] in PROTECTED_TOP_NAMES or (is_windows_app() and rel.parts[0] not in WINDOWS_APP_NAMES):
                continue
            if "__pycache__" in rel.parts or rel.suffix == ".pyc":
                continue
            zf.write(path, arcname=str(rel))

    _prune_old_backups(backup_dir)
    emit("INFO", f"Created pre-update backup: {bak_path.name}")
    return bak_path


def list_backups(backup_dir: Path = UPDATE_BACKUP_DIR) -> list[Path]:
    if not backup_dir.is_dir():
        return []
    return sorted(backup_dir.glob("backup_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)


def rollback_from_backup(backup_zip: Path, app_root: Path) -> int:
    """Restore application files from a previously created backup zip."""
    if not backup_zip.is_file():
        raise UpdateError(tr("Backup archive not found: {backup_zip}", backup_zip=backup_zip))
    root_resolved = app_root.resolve()
    restored = 0
    with zipfile.ZipFile(backup_zip, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            rel = Path(info.filename.replace("\\", "/"))
            if rel.parts and rel.parts[0] in PROTECTED_TOP_NAMES:
                continue
            dest = (root_resolved / rel).resolve()
            dest.relative_to(root_resolved)
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(dest.suffix + ".rollback.tmp")
            with zf.open(info, "r") as src, tmp.open("wb") as dst:
                shutil.copyfileobj(src, dst, length=DOWNLOAD_CHUNK_BYTES)
            os.replace(tmp, dest)
            restored += 1
    emit("WARN", f"Rolled back {restored} file(s) from {backup_zip.name}")
    return restored


def _ps_quote(value: Path | str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _write_windows_apply_helper(staged_root: Path, app_root: Path, restore_zip: Path | None) -> Path:
    """Write the PowerShell script that swaps the program files once the app has closed."""
    helper = UPDATE_CACHE_DIR / "apply_update.ps1"
    names = ", ".join(_ps_quote(name) for name in WINDOWS_APP_NAMES)
    restore = f"Expand-Archive -LiteralPath {_ps_quote(restore_zip)} -DestinationPath $dst -Force" if restore_zip else ""
    script = f"""$ErrorActionPreference = 'Stop'
$src = {_ps_quote(staged_root)}
$dst = {_ps_quote(app_root)}
$log = {_ps_quote(helper.with_suffix(".log"))}
Wait-Process -Id {os.getpid()} -Timeout 60 -ErrorAction SilentlyContinue
for ($try = 1; $try -le 10; $try++) {{
    try {{
        foreach ($name in @({names})) {{
            Copy-Item -LiteralPath (Join-Path $src $name) -Destination $dst -Recurse -Force
        }}
        break
    }} catch {{
        "Try ${{try}}: $_" | Out-File -FilePath $log -Append -Encoding utf8
        if ($try -eq 10) {{
            try {{ {restore} }} catch {{ "Restore: $_" | Out-File -FilePath $log -Append -Encoding utf8 }}
        }} else {{
            Start-Sleep -Seconds 1
        }}
    }}
}}
$env:PYINSTALLER_RESET_ENVIRONMENT = '1'
Start-Process -FilePath (Join-Path $dst {_ps_quote(WINDOWS_EXE)}) -WorkingDirectory $dst
"""
    helper.parent.mkdir(parents=True, exist_ok=True)
    # Windows PowerShell reads a script without a BOM as ANSI, which breaks a path with Polish letters.
    helper.write_text(script, encoding="utf-8-sig")
    return helper


def prepare_windows_rollback(backup_zip: Path, app_root: Path, stage_dir: Path = UPDATE_STAGE_DIR) -> Path:
    """Unpack a backup and return the helper that restores it once the app has closed."""
    staged_root = extract_update_archive(backup_zip, stage_dir=stage_dir)
    _check_package(staged_root)
    return _write_windows_apply_helper(staged_root, app_root, None)


def _check_package(staged_root: Path) -> None:
    """Refuse a package made for another kind of install, before any file is changed."""
    if is_windows_app():
        fits = all((staged_root / name).exists() for name in WINDOWS_APP_NAMES)
    else:
        fits = (staged_root / "main.py").is_file()
    if not fits:
        raise UpdateError(
            tr("This update file doesn't fit your version of the app. Nothing was changed. Download the new version from https://f76.online/#download")
        )


def apply_update(
    zip_path: Path,
    app_root: Path,
    new_version: str,
    current_version: str = __version__,
    stage_dir: Path = UPDATE_STAGE_DIR,
    backup_dir: Path = UPDATE_BACKUP_DIR,
) -> ApplyResult:
    """Extract, back up, and atomically apply update with automatic rollback on any failure."""
    staged_root = extract_update_archive(zip_path, stage_dir=stage_dir)
    _check_package(staged_root)
    backup_zip = create_app_backup(app_root, current_version=current_version, backup_dir=backup_dir)

    root_resolved = app_root.resolve()
    planned: list[tuple[Path, Path]] = []
    for src in staged_root.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(staged_root)
        if rel.parts and rel.parts[0] in PROTECTED_TOP_NAMES:
            continue
        dest = (root_resolved / rel).resolve()
        dest.relative_to(root_resolved)
        planned.append((src, dest))

    if not planned:
        raise UpdateError(tr("Update archive contained no installable files."))

    if is_windows_app():  # Its files are locked until it closes
        helper = _write_windows_apply_helper(staged_root, app_root, backup_zip)
        return ApplyResult(
            applied_version=new_version,
            files_updated=len(planned),
            backup_path=backup_zip,
            restart_required=True,
            helper_script=helper,
        )

    updated_count = 0
    try:
        for src, dest in planned:
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(dest.suffix + ".upd.tmp")
            shutil.copy2(src, tmp)
            os.replace(tmp, dest)
            updated_count += 1
    except Exception as exc:
        emit("ERROR", f"Update apply failed after {updated_count} file(s), rolling back: {exc}")
        try:
            rollback_from_backup(backup_zip, app_root)
        except Exception as rb_exc:
            emit("ERROR", f"CRITICAL rollback failure: {rb_exc}")
        raise UpdateError(tr("Update failed and was rolled back: {exc}", exc=exc)) from exc
    finally:
        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)

    emit("OK", f"Applied update v{new_version}: {updated_count} file(s) updated.")
    return ApplyResult(
        applied_version=new_version,
        files_updated=updated_count,
        backup_path=backup_zip,
        restart_required=True,
    )


def launch_detached_helper(helper_script: Path) -> None:
    """Spawn PowerShell detached apply script on Windows."""
    if sys.platform != "win32":
        raise UpdateError(tr("Detached PowerShell helper is Windows-only."))
    from .sound_client import stop_keeper

    stop_keeper()  # It runs from the same .exe. The new version starts it again.
    # PyInstaller points the DLL search path at _internal, and child processes inherit it. The helper
    # would then load, and lock, the files it has to replace.
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(helper_script)],
        cwd=str(helper_script.parent),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        close_fds=True,
    )


def restart_application() -> None:
    """Relaunch OwlManager76 cleanly."""
    app_root = Path(__file__).resolve().parent.parent
    main_py = app_root / "main.py"
    args = [sys.executable, str(main_py)] + [a for a in sys.argv[1:]]
    subprocess.Popen(args, cwd=str(app_root), close_fds=True)
