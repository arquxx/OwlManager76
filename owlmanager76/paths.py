"""Universal cross-platform user directory resolution (Windows Known Folders / XDG / macOS / Portable).

Replaces all hardcoded ~/AppData, ~/Documents, ~/Downloads, and ~/.owlmanager76 paths.
Respects OWLMANAGER_HOME environment variable or a '.portable' marker next to the executable.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Iterator

from .i18n import tr

APP_NAME = "OwlManager76"
APP_SLUG = "owlmanager76"


def _portable_root() -> Path | None:
    env_home = os.getenv("OWLMANAGER_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser().resolve()
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if (exe_dir / ".portable").is_file():
            return exe_dir / "data"
    return None


def _win_sh_folder(csidl: int) -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0 and buf.value:
            return Path(buf.value)
    except Exception:
        pass
    return None


def _win_known_folder_downloads() -> Path | None:
    """Resolve Windows FOLDERID_Downloads via SHGetKnownFolderPath (handles custom drives)."""
    if sys.platform != "win32":
        return None
    try:
        import uuid

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_uint32),
                ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        fid = uuid.UUID("{374DE290-123F-4565-9164-39C4925E467B}")
        guid = _GUID.from_buffer_copy(fid.bytes_le)
        ptr = ctypes.c_void_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ptr)) == 0 and ptr.value:
            try:
                return Path(ctypes.wstring_at(ptr.value))
            finally:
                ctypes.windll.ole32.CoTaskMemFree(ptr)
    except Exception:
        pass
    return None


def _xdg_user_dir(key: str) -> Path | None:
    """Parse ~/.config/user-dirs.dirs on Linux/POSIX (handles localized Downloads/Documents)."""
    if sys.platform == "win32":
        return None
    cfg_home = Path(os.getenv("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    dirs_file = cfg_home / "user-dirs.dirs"
    if not dirs_file.is_file():
        return None
    try:
        txt = dirs_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = re.search(rf'^{re.escape(key)}="([^"]+)"', txt, flags=re.MULTILINE)
    if not m:
        return None
    raw = m.group(1).replace("$HOME", str(Path.home()))
    return Path(raw)


def get_config_dir() -> Path:
    """User configuration directory."""
    port = _portable_root()
    if port:
        return port / "config"
    if sys.platform == "win32":
        base = _win_sh_folder(26) or (Path(os.getenv("APPDATA")) if os.getenv("APPDATA") else None) or (Path.home() / "AppData" / "Roaming")
        return base / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    xdg = os.getenv("XDG_CONFIG_HOME", "").strip()
    return (Path(xdg) if xdg else Path.home() / ".config") / APP_SLUG


def get_data_dir() -> Path:
    """Persistent application data directory (backups, icons, state)."""
    port = _portable_root()
    if port:
        return port
    if sys.platform == "win32":
        base = _win_sh_folder(28) or (Path(os.getenv("LOCALAPPDATA")) if os.getenv("LOCALAPPDATA") else None) or (Path.home() / "AppData" / "Local")
        return base / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    xdg = os.getenv("XDG_DATA_HOME", "").strip()
    return (Path(xdg) if xdg else Path.home() / ".local" / "share") / APP_SLUG


def get_cache_dir() -> Path:
    """Temporary/regenerable cache directory (downloaded update archives & staging)."""
    port = _portable_root()
    if port:
        return port / "cache"
    if sys.platform == "win32":
        return get_data_dir() / "cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / APP_NAME
    xdg = os.getenv("XDG_CACHE_HOME", "").strip()
    return (Path(xdg) if xdg else Path.home() / ".cache") / APP_SLUG


def get_log_dir() -> Path:
    """Rotating log directory (XDG_STATE_HOME on Linux, LOCALAPPDATA on Windows)."""
    port = _portable_root()
    if port:
        return port / "logs"
    if sys.platform == "win32":
        return get_data_dir() / "logs"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / APP_NAME
    xdg = os.getenv("XDG_STATE_HOME", "").strip()
    return (Path(xdg) if xdg else Path.home() / ".local" / "state") / APP_SLUG / "logs"


def get_documents_dir() -> Path:
    if sys.platform == "win32":
        return _win_sh_folder(5) or (Path.home() / "Documents")
    return _xdg_user_dir("XDG_DOCUMENTS_DIR") or (Path.home() / "Documents")


def get_downloads_dir() -> Path:
    if sys.platform == "win32":
        return _win_known_folder_downloads() or (Path.home() / "Downloads")
    return _xdg_user_dir("XDG_DOWNLOAD_DIR") or (Path.home() / "Downloads")


def get_config_file() -> Path:
    return get_config_dir() / "config.json"


def get_legacy_config_file() -> Path:
    return Path.home() / ".owlmanager76_config.json"


def get_icons_dir() -> Path:
    return get_data_dir() / "icons"


def get_updates_dir() -> Path:
    return get_cache_dir() / "updates"


def get_update_backups_dir() -> Path:
    return get_data_dir() / "update_backups"


def get_load_orders_dir() -> Path:
    return get_data_dir() / "load_orders"


def get_mod_registry_file() -> Path:
    return get_data_dir() / "mod_registry.json"


def get_mod_db_cache_file() -> Path:
    return get_data_dir() / "mod_db_live_cache.json"


def get_crash_guard_dir() -> Path:
    return get_data_dir() / "crash_guard"


def get_crash_guard_rollback_file() -> Path:
    return get_crash_guard_dir() / "rollback_state.json"


def get_win_optimizer_rollback_file() -> Path:
    return get_data_dir() / "win_optimizer_rollback.json"


def get_tools_dir() -> Path:
    return get_data_dir() / "tools"


def get_tools_state_file() -> Path:
    return get_tools_dir() / "state.json"


def get_default_downloads_dir() -> Path:
    return get_downloads_dir() / APP_NAME


def detect_ba2_tool_dir() -> str:
    """Auto-detect optional local BA2 engine/studio dir without hardcoding a nonexistent user path."""
    env_dir = os.getenv("OWLMANAGER_BA2_DIR", "").strip()
    if env_dir and Path(env_dir).is_dir():
        return env_dir
    for cand in (
        get_documents_dir() / "_c_o_mpile",
        Path.home() / "Documents" / "_c_o_mpile",
    ):
        if (cand / "ba2_engine.py").is_file():
            return str(cand)
    return ""


def _probe_writable_dir(candidate: Path) -> bool:
    """Create candidate if needed and verify real write+delete permission."""
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        probe = candidate / f".owl_probe_{os.getpid()}_{uuid.uuid4().hex[:8]}"
        probe.write_bytes(b"ok")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def get_safe_temp_root(fallback_parent: Path | None = None) -> Path:
    """Return a verified writable temporary directory even when Windows %TEMP% is broken or AV-blocked."""
    candidates: list[Path] = [
        get_cache_dir() / "tmp",
    ]
    for env_key in ("TEMP", "TMP", "TMPDIR"):
        raw = os.environ.get(env_key, "").strip()
        if raw:
            candidates.append(Path(raw) / APP_NAME)
    try:
        candidates.append(Path(tempfile.gettempdir()) / APP_NAME)
    except Exception:
        pass
    candidates.append(Path.home() / ".owlmanager76_tmp")
    if fallback_parent is not None:
        candidates.append(fallback_parent / ".owlmanager76_tmp")
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "tmp")

    tried: list[str] = []
    seen: set[str] = set()
    for cand in candidates:
        try:
            key = os.path.normcase(os.path.normpath(str(cand)))
        except Exception:
            key = str(cand)
        if key in seen:
            continue
        seen.add(key)
        if _probe_writable_dir(cand):
            return cand
        tried.append(str(cand))

    raise RuntimeError(
        tr(
            "No writable temporary directory is available on this system. "
            "Tried: {tried}. "
            "Check free disk space and Windows Defender / Controlled Folder Access permissions.",
            tried=', '.join(tried),
        )
    )


def ensure_process_temp_dir() -> Path:
    """Ensure Python tempfile and subprocesses have a valid, writable TEMP directory."""
    safe_root = get_safe_temp_root()
    current_temp = os.environ.get("TEMP", "").strip()
    if not current_temp or not _probe_writable_dir(Path(current_temp)):
        os.environ["TEMP"] = str(safe_root)
        os.environ["TMP"] = str(safe_root)
    tempfile.tempdir = str(safe_root)
    return safe_root


def _rmtree_resilient(path: Path) -> None:
    """Remove a temp tree with short Windows AV-lock retries; never raises on cleanup."""
    if not path.exists():
        return
    for attempt in range(4):
        try:
            shutil.rmtree(path)
            return
        except OSError:
            if attempt < 3:
                time.sleep(0.08 * (attempt + 1))
    shutil.rmtree(path, ignore_errors=True)


@contextlib.contextmanager
def safe_temp_dir(prefix: str = "owlmanager76_", fallback_parent: Path | None = None) -> Iterator[Path]:
    """Context manager creating a writable temp subdirectory with resilient cleanup."""
    root = get_safe_temp_root(fallback_parent=fallback_parent)
    tmp_path = root / f"{prefix}{os.getpid()}_{uuid.uuid4().hex[:10]}"
    tmp_path.mkdir(parents=True, exist_ok=True)
    try:
        yield tmp_path
    finally:
        _rmtree_resilient(tmp_path)


def open_path_cross_platform(path: Path) -> None:
    """Open a file or folder with the OS default application (Windows / Linux / macOS)."""
    target = str(path)
    if sys.platform == "win32":
        os.startfile(target)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])
