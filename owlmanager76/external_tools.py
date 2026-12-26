"""Managed companion tools: check, download, verify, safely extract, update, and launch.

Zero Qt imports. Uses owlmanager76.net for HTTPS requests and supports GitHub Releases for:
- NVIDIA RTX Mobile 210 MHz Fix (SimphiweGithub/Nvidia-RTX-Mobile-210MHz-Fix)
- NVIDIA Profile Inspector (Orbmu2k/nvidiaProfileInspector)
- NifSkope fo76utils fork (fo76utils/nifskope)
- JPEXS Free Flash Decompiler / FFDec (jindrapetrik/jpexs-decompiler)
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import threading
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import net
from .archive_extract import _validate_7z_listing
from .i18n import tr
from .logger import emit
from .net import NetError
from .paths import get_tools_dir, get_tools_state_file, safe_temp_dir

MAX_TOOL_DOWNLOAD_BYTES = 200 * 1024 * 1024  # 200 MB
MAX_TOOL_EXTRACTED_BYTES = 512 * 1024 * 1024  # 512 MB
MAX_TOOL_FILES = 5000

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_GITHUB_API_BASE = "https://api.github.com"


class ToolError(RuntimeError):
    """User-facing error raised by companion tool operations."""


class UnsupportedPlatformError(ToolError):
    """Raised when a tool has no supported build for the current operating system."""


class ToolIntegrityError(ToolError):
    """Raised when a downloaded archive fails SHA-256 verification."""


@dataclass(frozen=True)
class AssetPattern:
    """Ordered regex matcher for selecting the best release asset on a platform."""

    pattern: str
    exclude: str = ""
    sidecar_names: tuple[str, ...] = ()


@dataclass(frozen=True)
class ToolSpec:
    tool_id: str
    name: str
    repo: str
    license_name: str
    category: str
    description: str
    safety_note: str
    platforms: tuple[str, ...]
    allow_prerelease: bool
    assets_by_platform: dict[str, tuple[AssetPattern, ...]]
    launch_candidates: dict[str, tuple[str, ...]]
    needs_admin: bool = False
    supports_admin_launch: bool = False
    requires_7z: bool = False
    requires_java_if_zip: bool = False

    @property
    def github_url(self) -> str:
        return f"https://github.com/{self.repo}"

    @property
    def releases_url(self) -> str:
        return f"https://github.com/{self.repo}/releases"

    def supports_platform(self, platform: str = sys.platform) -> bool:
        norm = "win32" if platform.startswith("win") else ("linux" if platform.startswith("linux") else platform)
        return norm in self.platforms


@dataclass(frozen=True)
class RemoteReleaseInfo:
    tool_id: str
    version_tag: str
    release_name: str
    published_at: str
    prerelease: bool
    asset_name: str
    asset_url: str
    asset_size: int
    expected_sha256: str = ""
    checksum_url: str = ""
    checksum_asset_name: str = ""
    release_notes: str = ""
    html_url: str = ""


@dataclass
class InstalledToolState:
    tool_id: str
    version_tag: str = ""
    asset_name: str = ""
    sha256: str = ""
    install_dir: str = ""
    executable_rel: str = ""
    installed_at: str = ""
    prerelease: bool = False
    release_notes: str = ""


@dataclass(frozen=True)
class ToolUpdateStatus:
    spec: ToolSpec
    installed: InstalledToolState | None = None
    remote: RemoteReleaseInfo | None = None
    update_available: bool = False
    executable_missing: bool = False
    supported: bool = True
    error: str = ""


TOOL_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        tool_id="rtx_210mhz_fix",
        name="NVIDIA RTX Mobile 210 MHz Fix",
        repo="SimphiweGithub/Nvidia-RTX-Mobile-210MHz-Fix",
        license_name="GPL-3.0",
        category="GPU & Performance",
        description="Reversible in-memory VBIOS override fixing laptop RTX 40/30/20 & GTX 16 GPUs stuck at 210 MHz (SW Power Cap).",
        safety_note="Does not flash SPI VBIOS. Windows requires Administrator rights and keeps automatic rollback backups.",
        platforms=("win32", "linux"),
        allow_prerelease=False,
        assets_by_platform={
            "win32": (
                AssetPattern(
                    r"^nv-210mhz-toolkit-.*-win64\.zip$",
                    sidecar_names=("SHA256SUMS-win64.txt", "SHA256SUMS.txt"),
                ),
            ),
            "linux": (
                AssetPattern(
                    r"^rtx-mobile-210mhz-fix-linux-.*\.tar\.gz$",
                    sidecar_names=("SHA256SUMS.txt",),
                ),
            ),
        },
        launch_candidates={
            "win32": ("nv-210mhz-gui.exe", "nv-210mhz-fix.exe"),
            "linux": ("nv-210mhz-gui", "nv-210mhz-fix"),
        },
        needs_admin=True,
        supports_admin_launch=True,
    ),
    ToolSpec(
        tool_id="nvidia_profile_inspector",
        name="NVIDIA Profile Inspector",
        repo="Orbmu2k/nvidiaProfileInspector",
        license_name="MIT",
        category="GPU & Performance",
        description="Inspect and edit hidden NVIDIA driver profile flags (FPS cap, Fast V-Sync, LOD, ReBAR, anisotropic filtering).",
        safety_note="Separate interactive companion build. OwlManager76's own silent .nip import stays SHA-256 pinned for safety.",
        platforms=("win32",),
        allow_prerelease=True,
        assets_by_platform={
            "win32": (
                AssetPattern(r"^nvidiaProfileInspector.*\.zip$"),
            ),
        },
        launch_candidates={
            "win32": ("nvidiaProfileInspector.exe",),
        },
        needs_admin=False,
        supports_admin_launch=True,
    ),
    ToolSpec(
        tool_id="nifskope",
        name="NifSkope (fo76utils)",
        repo="fo76utils/nifskope",
        license_name="BSD / GPL",
        category="Modding & Assets",
        description="Updated fo76utils fork of NifSkope for viewing and editing Fallout 76 NIF meshes, materials, and Havok collision.",
        safety_note="Requires 7-Zip (7z) to unpack .7z releases.",
        platforms=("win32", "linux"),
        allow_prerelease=False,
        assets_by_platform={
            "win32": (
                AssetPattern(r"win64qt6_clang\.7z$"),
                AssetPattern(r"win64qt6_gcc\.7z$"),
                AssetPattern(r"win64qt5_gcc\.7z$"),
                AssetPattern(r"win64.*\.(7z|zip)$"),
            ),
            "linux": (
                AssetPattern(r"linuxqt6_x64\.7z$"),
                AssetPattern(r"linux.*\.(7z|tar\.gz|zip)$"),
            ),
        },
        launch_candidates={
            "win32": ("NifSkope.exe",),
            "linux": ("NifSkope",),
        },
        requires_7z=True,
    ),
    ToolSpec(
        tool_id="jpexs",
        name="JPEXS Free Flash Decompiler (FFDec)",
        repo="jindrapetrik/jpexs-decompiler",
        license_name="GPL-3.0",
        category="Modding & Assets",
        description="Open-source SWF / Scaleform decompiler and editor for Fallout 76 HUD, Pip-Boy, and UI ActionScript mods.",
        safety_note="On Windows, .zip builds require Java (JRE 8+). On Linux, AppImage bundles its own Java runtime.",
        platforms=("win32", "linux"),
        allow_prerelease=True,
        assets_by_platform={
            "win32": (
                AssetPattern(
                    r"^ffdec_\d[\w.-]*\.zip$",
                    exclude=r"(_macosx|_cli_|_lib_|_javadoc_)",
                ),
            ),
            "linux": (
                AssetPattern(r"^ffdec_.*\.AppImage$"),
                AssetPattern(
                    r"^ffdec_\d[\w.-]*\.zip$",
                    exclude=r"(_macosx|_cli_|_lib_|_javadoc_)",
                ),
            ),
        },
        launch_candidates={
            "win32": ("ffdec.exe", "ffdec.bat", "ffdec.jar"),
            "linux": ("*.AppImage", "ffdec.sh", "ffdec.jar"),
        },
        requires_java_if_zip=True,
    ),
)

TOOL_SPECS_BY_ID: dict[str, ToolSpec] = {spec.tool_id: spec for spec in TOOL_SPECS}


def get_tool_spec(tool_id: str) -> ToolSpec:
    spec = TOOL_SPECS_BY_ID.get(tool_id)
    if spec is None:
        raise ToolError(f"Unknown companion tool id: {tool_id!r}")
    return spec


def _norm_platform(platform: str = sys.platform) -> str:
    if platform.startswith("win"):
        return "win32"
    if platform.startswith("linux"):
        return "linux"
    return platform


# ── Tool dependency probes ──────────────────────────────────────────────────


def find_7z_binary() -> str | None:
    """Locate 7-Zip binary (PATH, Program Files, Program Files (x86))."""
    found = shutil.which("7z") or shutil.which("7za")
    if found:
        return found
    for cand in (
        Path(r"C:\Program Files\7-Zip\7z.exe"),
        Path(r"C:\Program Files (x86)\7-Zip\7z.exe"),
    ):
        if cand.is_file():
            return str(cand)
    return None


def find_java_binary(*, gui: bool = True) -> str | None:
    """Locate Java runtime (javaw/java on PATH or JAVA_HOME)."""
    names = ("javaw", "java") if (gui and sys.platform == "win32") else ("java", "javaw")
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    java_home = os.getenv("JAVA_HOME", "").strip()
    if java_home:
        for name in names:
            ext = ".exe" if sys.platform == "win32" else ""
            cand = Path(java_home) / "bin" / f"{name}{ext}"
            if cand.is_file():
                return str(cand)
    return None


# ── GitHub Releases API & asset selection ───────────────────────────────────


def _github_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def fetch_github_releases(
    repo: str,
    *,
    per_page: int = 10,
    cancel: threading.Event | None = None,
) -> list[dict[str, Any]]:
    """Fetch recent GitHub releases for `owner/repo` via HTTPS."""
    url = f"{_GITHUB_API_BASE}/repos/{repo}/releases?per_page={max(1, min(30, int(per_page)))}"
    try:
        resp = net.request(url, headers=_github_headers(), timeout=20.0, cancel=cancel)
    except NetError as exc:
        raise ToolError(f"Could not check releases for {repo}: {exc}") from exc
    data = resp.json()
    if not isinstance(data, list):
        raise ToolError(f"Unexpected GitHub releases response for {repo}.")
    return [r for r in data if isinstance(r, dict)]


def _extract_asset_digest(asset: dict[str, Any]) -> str:
    raw = str(asset.get("digest") or "").strip()
    if raw.lower().startswith("sha256:"):
        raw = raw.split(":", 1)[1].strip()
    return raw.lower() if _SHA256_RE.match(raw) else ""


def parse_sha256_sums(text: str, filename: str) -> str:
    """Parse `<64hex>  <filename>` or `<64hex> *<filename>` checksum files."""
    target_low = Path(filename).name.lower()
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest, fname = parts[0].strip().lower(), parts[1].strip().lstrip("*").strip()
        if not _SHA256_RE.match(digest):
            continue
        if fname.lower() == target_low or Path(fname).name.lower() == target_low:
            return digest
    return ""


def _pick_asset(spec: ToolSpec, release: dict[str, Any], plat: str) -> tuple[dict[str, Any], AssetPattern] | None:
    patterns = spec.assets_by_platform.get(plat) or ()
    assets = [a for a in (release.get("assets") or []) if isinstance(a, dict)]
    if not patterns or not assets:
        return None
    for pat in patterns:
        rx = re.compile(pat.pattern, re.IGNORECASE)
        ex = re.compile(pat.exclude, re.IGNORECASE) if pat.exclude else None
        for asset in assets:
            name = str(asset.get("name") or "")
            url = str(asset.get("browser_download_url") or "")
            if not name or not url:
                continue
            if ex is not None and ex.search(name):
                continue
            if rx.search(name):
                return asset, pat
    return None


def _pick_sidecar(release: dict[str, Any], pat: AssetPattern, chosen_name: str) -> tuple[str, str]:
    assets = [a for a in (release.get("assets") or []) if isinstance(a, dict)]
    by_lower = {str(a.get("name") or "").lower(): a for a in assets}
    for cand_name in pat.sidecar_names:
        hit = by_lower.get(cand_name.lower())
        if hit and hit.get("browser_download_url"):
            return str(hit.get("name") or ""), str(hit["browser_download_url"])
    exact_sidecar = by_lower.get(f"{chosen_name}.sha256".lower())
    if exact_sidecar and exact_sidecar.get("browser_download_url"):
        return str(exact_sidecar.get("name") or ""), str(exact_sidecar["browser_download_url"])
    return "", ""


def select_release_asset(
    spec: ToolSpec,
    releases: list[dict[str, Any]],
    *,
    platform: str = sys.platform,
    include_prereleases: bool | None = None,
) -> RemoteReleaseInfo:
    """Pick the best matching non-draft GitHub release and asset for `spec` on `platform`."""
    plat = _norm_platform(platform)
    if not spec.supports_platform(plat):
        raise UnsupportedPlatformError(
            tr("{name} is not available for this operating system.", name=spec.name)
        )

    use_pre = spec.allow_prerelease if include_prereleases is None else (spec.allow_prerelease and include_prereleases)
    non_draft = [r for r in releases if not r.get("draft")]

    def _search(allow_pre: bool) -> RemoteReleaseInfo | None:
        for rel in non_draft:
            is_pre = bool(rel.get("prerelease"))
            if is_pre and not allow_pre:
                continue
            picked = _pick_asset(spec, rel, plat)
            if picked is None:
                continue
            asset, pat = picked
            asset_name = str(asset.get("name") or "")
            checksum_name, checksum_url = _pick_sidecar(rel, pat, asset_name)
            return RemoteReleaseInfo(
                tool_id=spec.tool_id,
                version_tag=str(rel.get("tag_name") or "").strip(),
                release_name=str(rel.get("name") or rel.get("tag_name") or "").strip(),
                published_at=str(rel.get("published_at") or "").strip(),
                prerelease=is_pre,
                asset_name=asset_name,
                asset_url=str(asset.get("browser_download_url") or "").strip(),
                asset_size=int(asset.get("size") or 0),
                expected_sha256=_extract_asset_digest(asset),
                checksum_url=checksum_url,
                checksum_asset_name=checksum_name,
                release_notes=str(rel.get("body") or "").strip(),
                html_url=str(rel.get("html_url") or spec.releases_url).strip(),
            )
        return None

    chosen = _search(use_pre)
    if chosen is None and not use_pre:
        # Graceful fallback if a repo currently only ships prereleases matching this platform
        chosen = _search(True)
    if chosen is None:
        raise ToolError(tr("No compatible release asset found for {name} on {platform}.", name=spec.name, platform=plat))
    return chosen


# ── Local state persistence ─────────────────────────────────────────────────


def load_tools_state() -> dict[str, InstalledToolState]:
    state_file = get_tools_state_file()
    if not state_file.is_file():
        return {}
    try:
        raw = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, InstalledToolState] = {}
    for tid, item in raw.items():
        if not isinstance(item, dict):
            continue
        out[str(tid)] = InstalledToolState(
            tool_id=str(tid),
            version_tag=str(item.get("version_tag") or ""),
            asset_name=str(item.get("asset_name") or ""),
            sha256=str(item.get("sha256") or ""),
            install_dir=str(item.get("install_dir") or ""),
            executable_rel=str(item.get("executable_rel") or ""),
            installed_at=str(item.get("installed_at") or ""),
            prerelease=bool(item.get("prerelease")),
            release_notes=str(item.get("release_notes") or ""),
        )
    return out


def save_tools_state(state: dict[str, InstalledToolState]) -> None:
    state_file = get_tools_state_file()
    state_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {tid: asdict(entry) for tid, entry in sorted(state.items())}
    tmp = state_file.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, state_file)


def installed_executable_path(entry: InstalledToolState | None) -> Path | None:
    if entry is None or not entry.install_dir or not entry.executable_rel:
        return None
    base = Path(entry.install_dir)
    exe = base / entry.executable_rel
    try:
        if exe.is_file() and exe.resolve().is_relative_to(base.resolve()):
            return exe
    except OSError:
        return None
    return None


# ── Update checking ─────────────────────────────────────────────────────────


def check_tool_update(
    tool_id: str,
    *,
    include_prereleases: bool = True,
    cancel: threading.Event | None = None,
) -> ToolUpdateStatus:
    spec = get_tool_spec(tool_id)
    installed = load_tools_state().get(tool_id)
    exe_missing = installed is not None and installed_executable_path(installed) is None
    if not spec.supports_platform():
        return ToolUpdateStatus(spec=spec, installed=installed, supported=False, executable_missing=exe_missing)
    try:
        releases = fetch_github_releases(spec.repo, cancel=cancel)
        remote = select_release_asset(spec, releases, include_prereleases=include_prereleases)
    except Exception as exc:
        emit("WARN", f"[Tools] Failed checking {spec.name}: {exc}")
        return ToolUpdateStatus(
            spec=spec,
            installed=installed,
            supported=True,
            executable_missing=exe_missing,
            error=str(exc),
        )
    update_avail = False
    if installed is not None and not exe_missing:
        update_avail = bool(remote.version_tag and remote.version_tag != installed.version_tag)
    return ToolUpdateStatus(
        spec=spec,
        installed=installed,
        remote=remote,
        update_available=update_avail,
        executable_missing=exe_missing,
        supported=True,
    )


def check_all_tool_updates(
    *,
    include_prereleases: bool = True,
    cancel: threading.Event | None = None,
) -> list[ToolUpdateStatus]:
    return [
        check_tool_update(spec.tool_id, include_prereleases=include_prereleases, cancel=cancel)
        for spec in TOOL_SPECS
    ]


# ── Download, verification & safe extraction ────────────────────────────────


def _resolve_expected_sha256(
    release: RemoteReleaseInfo,
    *,
    cancel: threading.Event | None = None,
) -> str:
    expected = (release.expected_sha256 or "").strip().lower()
    if release.checksum_url:
        try:
            body = net.request(
                release.checksum_url,
                timeout=15.0,
                max_bytes=256 * 1024,
                cancel=cancel,
            ).body.decode("utf-8", errors="replace")
            parsed = parse_sha256_sums(body, release.asset_name)
            if parsed:
                if expected and expected != parsed:
                    raise ToolIntegrityError(
                        tr("Checksum conflict between GitHub digest and {name}.", name=release.checksum_asset_name or "SHA256SUMS")
                    )
                expected = parsed
        except ToolIntegrityError:
            raise
        except NetError as exc:
            emit("WARN", f"[Tools] Could not fetch checksum sidecar {release.checksum_url}: {exc}")
    return expected


def _download_verified(
    release: RemoteReleaseInfo,
    dest_path: Path,
    *,
    progress: Callable[[int, str], None] | None = None,
    cancel: threading.Event | None = None,
) -> str:
    expected = _resolve_expected_sha256(release, cancel=cancel)
    hasher = hashlib.sha256()
    part = dest_path.with_name(dest_path.name + ".part")
    downloaded = 0
    if progress:
        progress(10, tr("Downloading {name}...", name=release.asset_name))
    try:
        with net.open_stream(release.asset_url, timeout=30.0, cancel=cancel) as stream:
            total = stream.size or release.asset_size
            with part.open("wb") as fh:
                for chunk in stream:
                    downloaded += len(chunk)
                    if downloaded > MAX_TOOL_DOWNLOAD_BYTES:
                        raise ToolError(tr("Downloaded file exceeds safety size limit ({mb} MB).", mb=MAX_TOOL_DOWNLOAD_BYTES // (1024 * 1024)))
                    hasher.update(chunk)
                    fh.write(chunk)
                    if progress and total > 0:
                        pct = 10 + int(60 * min(1.0, downloaded / total))
                        progress(pct, tr("Downloading {name} ({pct}%)...", name=release.asset_name, pct=int(100 * min(1.0, downloaded / total))))
    except NetError as exc:
        part.unlink(missing_ok=True)
        raise ToolError(tr("Download failed for {name}: {exc}", name=release.asset_name, exc=exc)) from exc
    except Exception:
        part.unlink(missing_ok=True)
        raise

    digest = hasher.hexdigest().lower()
    if expected and digest != expected:
        part.unlink(missing_ok=True)
        raise ToolIntegrityError(
            tr(
                "SHA-256 verification failed for {name} (expected {exp}, got {got}).",
                name=release.asset_name,
                exp=expected[:12],
                got=digest[:12],
            )
        )
    os.replace(part, dest_path)
    return digest


def _extract_zip_safe(archive_path: Path, dest_dir: Path) -> None:
    root = dest_dir.resolve()
    try:
        with zipfile.ZipFile(archive_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_TOOL_FILES:
                raise ToolError(f"Archive {archive_path.name} exceeds max file count ({MAX_TOOL_FILES}).")
            total = 0
            for info in infos:
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise ToolError(f"Blocked symlink in {archive_path.name}: {info.filename}")
                norm = info.filename.replace("\\", "/")
                if norm.startswith("/") or _WIN_DRIVE_RE.match(norm):
                    raise ToolError(f"Blocked absolute path in {archive_path.name}: {info.filename}")
                target = (dest_dir / info.filename).resolve()
                if not target.is_relative_to(root):
                    raise ToolError(f"Blocked path traversal in {archive_path.name}: {info.filename}")
                total += max(0, info.file_size)
                if total > MAX_TOOL_EXTRACTED_BYTES:
                    raise ToolError(f"Archive {archive_path.name} exceeds max extracted size limit.")
            zf.extractall(dest_dir)
    except zipfile.BadZipFile as exc:
        raise ToolError(f"Corrupt ZIP archive {archive_path.name}: {exc}") from exc


def _extract_tar_safe(archive_path: Path, dest_dir: Path) -> None:
    root = dest_dir.resolve()
    try:
        with tarfile.open(archive_path, "r:*") as tf:
            members = tf.getmembers()
            if len(members) > MAX_TOOL_FILES:
                raise ToolError(f"Archive {archive_path.name} exceeds max file count ({MAX_TOOL_FILES}).")
            total = 0
            for m in members:
                if m.issym() or m.islnk() or m.isdev() or m.isfifo():
                    raise ToolError(f"Blocked link/special file in {archive_path.name}: {m.name}")
                norm = m.name.replace("\\", "/")
                parts = [p for p in norm.split("/") if p]
                if norm.startswith("/") or _WIN_DRIVE_RE.match(norm) or ".." in parts:
                    raise ToolError(f"Blocked unsafe path in {archive_path.name}: {m.name}")
                target = (dest_dir / m.name).resolve()
                if not target.is_relative_to(root):
                    raise ToolError(f"Blocked path traversal in {archive_path.name}: {m.name}")
                total += max(0, m.size)
                if total > MAX_TOOL_EXTRACTED_BYTES:
                    raise ToolError(f"Archive {archive_path.name} exceeds max extracted size limit.")
            for m in members:
                tf.extract(m, dest_dir)
    except (tarfile.TarError, OSError) as exc:
        raise ToolError(f"Failed extracting tar archive {archive_path.name}: {exc}") from exc


def _extract_7z_safe(archive_path: Path, dest_dir: Path) -> None:
    seven_z = find_7z_binary()
    if not seven_z:
        raise ToolError(
            tr("7-Zip is required to unpack {name}. Install 7-Zip and try again.", name=archive_path.name)
        )
    try:
        list_proc = subprocess.run(
            [seven_z, "l", "-slt", str(archive_path)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise ToolError(f"7-Zip failed inspecting {archive_path.name}: {exc}") from exc
    if list_proc.returncode != 0:
        raise ToolError(f"7-Zip listing failed for {archive_path.name}: {list_proc.stderr.strip() or list_proc.stdout.strip()}")
    _validate_7z_listing(list_proc.stdout, archive_path.name)
    try:
        proc = subprocess.run(
            [seven_z, "x", "-y", f"-o{dest_dir}", str(archive_path)],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise ToolError(f"7-Zip failed extracting {archive_path.name}: {exc}") from exc
    if proc.returncode != 0:
        raise ToolError(f"7-Zip extraction failed for {archive_path.name}: {proc.stderr.strip() or proc.stdout.strip()}")


def extract_tool_archive(archive_path: Path, dest_dir: Path, *, asset_name: str = "") -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = (asset_name or archive_path.name).lower()
    if name.endswith(".appimage"):
        target = dest_dir / (asset_name or archive_path.name)
        shutil.copy2(archive_path, target)
        if os.name != "nt":
            os.chmod(target, 0o755)
        return
    if name.endswith(".zip"):
        _extract_zip_safe(archive_path, dest_dir)
        return
    if name.endswith((".tar.gz", ".tgz", ".tar.xz", ".tar")):
        _extract_tar_safe(archive_path, dest_dir)
        return
    if name.endswith(".7z"):
        _extract_7z_safe(archive_path, dest_dir)
        return
    raise ToolError(f"Unsupported tool archive format: {asset_name or archive_path.name}")


def _unwrap_single_root(folder: Path) -> Path:
    entries = list(folder.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return folder


def find_launch_executable(spec: ToolSpec, root_dir: Path, *, platform: str = sys.platform) -> Path | None:
    plat = _norm_platform(platform)
    candidates = spec.launch_candidates.get(plat) or ()
    for cand in candidates:
        if "*" in cand:
            hits = sorted(p for p in root_dir.rglob(cand) if p.is_file())
            if hits:
                return hits[0]
            continue
        direct = root_dir / cand
        if direct.is_file():
            return direct
        cand_low = cand.lower()
        for p in sorted(root_dir.rglob("*")):
            if p.is_file() and p.name.lower() == cand_low:
                return p
    return None


def install_or_update_tool(
    tool_id: str,
    release: RemoteReleaseInfo | None = None,
    *,
    include_prereleases: bool = True,
    progress: Callable[[int, str], None] | None = None,
    cancel: threading.Event | None = None,
) -> InstalledToolState:
    """Download, verify, safely extract, and atomically install/update a companion tool."""
    spec = get_tool_spec(tool_id)
    if not spec.supports_platform():
        raise UnsupportedPlatformError(tr("{name} is not available for this operating system.", name=spec.name))

    if release is None:
        if progress:
            progress(5, tr("Checking latest release for {name}...", name=spec.name))
        releases = fetch_github_releases(spec.repo, cancel=cancel)
        release = select_release_asset(spec, releases, include_prereleases=include_prereleases)

    if release.asset_name.lower().endswith(".7z") and not find_7z_binary():
        raise ToolError(
            tr("7-Zip is required to install {name}. Install 7-Zip and try again.", name=spec.name)
        )

    tools_dir = get_tools_dir()
    tools_dir.mkdir(parents=True, exist_ok=True)
    target_dir = tools_dir / spec.tool_id
    token = uuid.uuid4().hex[:8]
    stage_dir = tools_dir / f".stage_{spec.tool_id}_{token}"
    backup_dir = tools_dir / f".bak_{spec.tool_id}_{token}"

    try:
        with safe_temp_dir(f"tool_{spec.tool_id}_") as tmp_dir:
            archive_path = tmp_dir / release.asset_name
            digest = _download_verified(release, archive_path, progress=progress, cancel=cancel)
            if progress:
                progress(75, tr("Extracting {name}...", name=spec.name))
            extract_tool_archive(archive_path, stage_dir, asset_name=release.asset_name)

        content_root = _unwrap_single_root(stage_dir)
        exe_path = find_launch_executable(spec, content_root)
        if exe_path is None:
            raise ToolError(
                tr("Installed archive for {name} did not contain the expected executable.", name=spec.name)
            )
        if os.name != "nt":
            try:
                os.chmod(exe_path, os.stat(exe_path).st_mode | 0o111)
            except OSError:
                pass
        exe_rel = exe_path.relative_to(content_root).as_posix()

        if progress:
            progress(92, tr("Finalizing {name}...", name=spec.name))

        swapped_backup = False
        try:
            if target_dir.exists():
                os.replace(target_dir, backup_dir)
                swapped_backup = True
            os.replace(content_root, target_dir)
        except OSError as exc:
            if swapped_backup and backup_dir.exists() and not target_dir.exists():
                try:
                    os.replace(backup_dir, target_dir)
                except OSError:
                    pass
            raise ToolError(
                tr("Could not replace {name} files. Close the tool if it is running and try again. ({exc})", name=spec.name, exc=exc)
            ) from exc
        finally:
            shutil.rmtree(backup_dir, ignore_errors=True)
            shutil.rmtree(stage_dir, ignore_errors=True)

        import datetime as _dt

        entry = InstalledToolState(
            tool_id=spec.tool_id,
            version_tag=release.version_tag,
            asset_name=release.asset_name,
            sha256=digest,
            install_dir=str(target_dir),
            executable_rel=exe_rel,
            installed_at=_dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            prerelease=release.prerelease,
            release_notes=release.release_notes,
        )
        state = load_tools_state()
        state[spec.tool_id] = entry
        save_tools_state(state)
        if progress:
            progress(100, tr("{name} {tag} is ready.", name=spec.name, tag=release.version_tag))
        emit("OK", f"[Tools] Installed {spec.name} {release.version_tag} ({release.asset_name}, sha256={digest[:12]}...)")
        return entry
    except Exception:
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise


def uninstall_tool(tool_id: str) -> None:
    spec = get_tool_spec(tool_id)
    target_dir = get_tools_dir() / spec.tool_id
    if target_dir.exists():
        try:
            shutil.rmtree(target_dir)
        except OSError as exc:
            raise ToolError(
                tr("Could not remove {name}. Close the tool if it is running and try again. ({exc})", name=spec.name, exc=exc)
            ) from exc
    state = load_tools_state()
    if tool_id in state:
        del state[tool_id]
        save_tools_state(state)
    emit("INFO", f"[Tools] Uninstalled {spec.name}.")


# ── Launching ───────────────────────────────────────────────────────────────


def launch_tool(tool_id: str, *, as_admin: bool = False) -> Path:
    spec = get_tool_spec(tool_id)
    entry = load_tools_state().get(tool_id)
    exe = installed_executable_path(entry)
    if exe is None:
        raise ToolError(tr("{name} is not installed yet.", name=spec.name))

    ext = exe.suffix.lower()
    if spec.requires_java_if_zip and ext in (".jar", ".exe", ".bat") and not find_java_binary():
        raise ToolError(
            tr("{name} requires Java (JRE 8+) to run. Install Java and try again.", name=spec.name)
        )

    elevate = (as_admin or spec.needs_admin) and sys.platform == "win32"
    if elevate:
        if ext == ".jar":
            java = find_java_binary(gui=True) or "javaw.exe"
            verb_target = java
            params = f'-jar "{exe}"'
        elif ext == ".bat":
            verb_target = "cmd.exe"
            params = f'/c ""{exe}""'
        else:
            verb_target = str(exe)
            params = ""
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", verb_target, params, str(exe.parent), 1)
        if ret <= 32:
            if ret == 5 or ret == 1223:
                raise ToolError(tr("Administrator permission was declined for {name}.", name=spec.name))
            raise ToolError(tr("Could not launch {name} as Administrator (ShellExecute code {code}).", name=spec.name, code=ret))
        emit("INFO", f"[Tools] Launched {spec.name} elevated: {exe}")
        return exe

    if ext == ".jar":
        java = find_java_binary(gui=True)
        if not java:
            raise ToolError(tr("Java is required to run {name}.", name=spec.name))
        cmd = [java, "-jar", str(exe)]
    elif ext == ".bat" and sys.platform == "win32":
        cmd = ["cmd.exe", "/c", str(exe)]
    else:
        if os.name != "nt":
            try:
                os.chmod(exe, os.stat(exe).st_mode | 0o111)
            except OSError:
                pass
        cmd = [str(exe)]

    subprocess.Popen(cmd, cwd=str(exe.parent))
    emit("INFO", f"[Tools] Launched {spec.name}: {exe}")
    return exe
