"""Configuration, multi-platform Game Profiles, and Steam/Game Pass/PTS/Linux Proton discovery."""

from __future__ import annotations

import ctypes
import json
import os
import re
import string
import sys
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .linux_vulkan import STEAM_APP_ID, STEAM_PTS_APP_ID, proton_ini_path_from_game_dir
from .paths import (
    detect_ba2_tool_dir,
    get_config_file,
    get_default_downloads_dir,
    get_documents_dir,
    get_legacy_config_file,
)

CONFIG_PATH = get_config_file()
LEGACY_CONFIG_PATH = get_legacy_config_file()
DEFAULT_BA2_TOOL_DIR = detect_ba2_tool_dir()


def detect_my_games_dir() -> Path:
    """Resolve 'Documents/My Games/Fallout 76' handling Windows Known Folders, XDG, and OneDrive."""
    candidates: list[Path] = [get_documents_dir() / "My Games" / "Fallout 76"]
    if sys.platform == "win32":
        for env_name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            od = os.getenv(env_name, "").strip()
            if od:
                candidates.append(Path(od) / "Documents" / "My Games" / "Fallout 76")
        candidates.append(Path.home() / "OneDrive" / "Documents" / "My Games" / "Fallout 76")
    candidates.append(Path.home() / "Documents" / "My Games" / "Fallout 76")
    for c in candidates:
        if c.is_dir():
            return c
    return candidates[0]


DEFAULT_MY_GAMES = detect_my_games_dir()
DEFAULT_INI_STEAM = DEFAULT_MY_GAMES / "Fallout76Custom.ini"
DEFAULT_INI_GAMEPASS = DEFAULT_MY_GAMES / "Project76Custom.ini"
DEFAULT_DOWNLOADS_DIR = get_default_downloads_dir()
DEFAULT_UPDATE_ENDPOINTS: tuple[str, ...] = (
    "https://f76.online",
)
_LEGACY_INSECURE_ENDPOINTS: frozenset[str] = frozenset({
    "http://45.86.155.77:25555",
    "http://45.86.155.77:25545",
})

EDITION_LABELS: dict[str, str] = {
    "steam": "Steam",
    "gamepass": "Game Pass",
    "pts": "Steam PTS",
    "linux_proton": "Linux Proton / Vulkan",
}


def detect_ini_prefix(ini_dir: Path | None = None, edition: str = "") -> str:
    """Return 'Project76' for Game Pass/Xbox or when Project76*.ini is the only/explicit set, else 'Fallout76'."""
    if (edition or "").lower() == "gamepass":
        return "Project76"
    target = ini_dir if ini_dir is not None else detect_my_games_dir()
    if target.is_dir() and any((target / name).is_file() for name in ("Project76.ini", "Project76Custom.ini", "Project76Prefs.ini")):
        return "Project76"
    return "Fallout76"


def default_launch_url(edition: str) -> str:
    ed = (edition or "").lower()
    if ed == "pts":
        return f"steam://rungameid/{STEAM_PTS_APP_ID}"
    if ed in ("steam", "linux_proton"):
        return f"steam://rungameid/{STEAM_APP_ID}"
    return ""


def default_ini_for_edition(edition: str, ini_dir: Path | None = None) -> Path:
    mg = ini_dir if ini_dir is not None else detect_my_games_dir()
    return mg / ("Project76Custom.ini" if (edition or "").lower() == "gamepass" else "Fallout76Custom.ini")


def prefs_ini_for_custom(custom_ini_path: Path) -> Path:
    """Resolve matching Prefs INI for either Fallout76Custom.ini or Project76Custom.ini."""
    name = custom_ini_path.name
    if "custom" in name.lower():
        return custom_ini_path.with_name(re.sub(r"custom", "Prefs", name, flags=re.IGNORECASE))
    if name.lower().startswith("project76"):
        return custom_ini_path.with_name("Project76Prefs.ini")
    return custom_ini_path.with_name("Fallout76Prefs.ini")


def _parse_vdf_library_paths(vdf_path: Path) -> list[Path]:
    """Parse Steam libraryfolders.vdf (both modern '"path"' and legacy '"1"' formats)."""
    if not vdf_path.is_file():
        return []
    try:
        txt = vdf_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    found: list[Path] = []
    seen: set[str] = set()
    # Modern VDF: "path"  "E:\\SteamLibrary"
    for raw in re.findall(r'"path"\s+"([^"]+)"', txt):
        cleaned = raw.replace("\\\\", "\\").strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            found.append(Path(cleaned))
    # Legacy VDF: "1"  "E:\\SteamLibrary"
    for raw in re.findall(r'^\s*"\d+"\s+"([A-Za-z]:\\[^"]+|/[^"]+)"', txt, flags=re.MULTILINE):
        cleaned = raw.replace("\\\\", "\\").strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            found.append(Path(cleaned))
    return found


def _parse_acf_installdir(acf_path: Path) -> str:
    """Parse Steam appmanifest_<appid>.acf to read exact 'installdir' folder name."""
    if not acf_path.is_file():
        return ""
    try:
        txt = acf_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r'"installdir"\s+"([^"]+)"', txt)
    return m.group(1).strip() if m else ""


def _parse_gaming_root_relpaths(gr_path: Path) -> list[str]:
    """Parse Windows Xbox App '.GamingRoot' binary file (RGBX header + UTF-16LE folder paths)."""
    if not gr_path.is_file():
        return []
    try:
        raw = gr_path.read_bytes()
    except OSError:
        return []
    if len(raw) < 10 or not raw.startswith(b"RGBX"):
        return []
    # Header is b"RGBX" (4) + version uint32 (4), followed by null-terminated UTF-16LE path(s)
    payload = raw[8:].decode("utf-16-le", errors="ignore")
    parts = [p.strip().strip("\\/") for p in payload.split("\x00") if p.strip().strip("\\/")]
    return parts


def discover_steam_libraries() -> list[tuple[Path, str]]:
    """Return deduplicated (steam_library_root, source_label) pairs across registry, VDF, and drives."""
    libs: list[tuple[Path, str]] = []
    seen: set[str] = set()

    def _add_lib(path: Path, source: str) -> None:
        try:
            norm = os.path.normcase(os.path.normpath(str(path)))
        except Exception:
            norm = str(path).lower()
        if norm in seen or not path.is_dir():
            return
        seen.add(norm)
        libs.append((path, source))

    seed_roots: list[tuple[Path, str]] = []
    if sys.platform == "win32":
        try:
            import winreg

            for hive, subkey, val_name in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
            ):
                try:
                    with winreg.OpenKey(hive, subkey) as k:
                        sp, _ = winreg.QueryValueEx(k, val_name)
                        if sp:
                            seed_roots.append((Path(sp), "Steam Registry"))
                except OSError:
                    continue
        except ImportError:
            pass
        for letter in string.ascii_uppercase[2:]:  # C..Z
            drv = Path(f"{letter}:\\")
            if not drv.exists():
                continue
            for rel in ("SteamLibrary", "Steam", r"Games\Steam", r"Games\SteamLibrary", r"Program Files (x86)\Steam"):
                cand = drv / rel
                if (cand / "steamapps").is_dir():
                    seed_roots.append((cand, f"Drive {letter}:"))
    else:
        home = Path.home()
        for cand, label in (
            (home / ".local/share/Steam", "Steam"),
            (home / ".steam/steam", "Steam"),
            (home / ".steam/root", "Steam"),
            (home / ".var/app/com.valvesoftware.Steam/.local/share/Steam", "Flatpak Steam"),
            (home / "snap/steam/common/.local/share/Steam", "Snap Steam"),
        ):
            if cand.is_dir():
                seed_roots.append((cand, label))

    for root, src in seed_roots:
        _add_lib(root, src)
        for vdf_name in ("libraryfolders.vdf", "config/libraryfolders.vdf"):
            vdf_file = root / "steamapps" / vdf_name if vdf_name == "libraryfolders.vdf" else root / vdf_name
            for extra in _parse_vdf_library_paths(vdf_file):
                _add_lib(extra, f"Steam VDF ({vdf_file.name})")
    return libs


def discover_xbox_gaming_roots() -> list[tuple[Path, str]]:
    """Return deduplicated (xbox_games_root, source_label) pairs using .GamingRoot & XboxGames across C..Z."""
    roots: list[tuple[Path, str]] = []
    seen: set[str] = set()
    if sys.platform != "win32":
        return roots

    def _add(path: Path, src: str) -> None:
        key = os.path.normcase(os.path.normpath(str(path)))
        if key in seen or not path.is_dir():
            return
        seen.add(key)
        roots.append((path, src))

    for letter in string.ascii_uppercase[2:]:  # C..Z
        drv = Path(f"{letter}:\\")
        if not drv.exists():
            continue
        gr = drv / ".GamingRoot"
        if gr.is_file():
            for rel in _parse_gaming_root_relpaths(gr):
                _add(drv / rel, f".GamingRoot ({letter}:\\{rel})")
        _add(drv / "XboxGames", f"XboxGames ({letter}:)")
        _add(drv / "WindowsGames", f"WindowsGames ({letter}:)")
    _add(Path(r"C:\Program Files\ModifiableWindowsApps"), "ModifiableWindowsApps")
    return roots


def detect_edition_for_path(data_dir: str) -> str:
    low = (data_dir or "").lower()
    if "xboxgames" in low or "modifiablewindowsapps" in low or "windowsapps" in low:
        return "gamepass"
    if "playtest" in low:
        return "pts"
    if "compatdata" in low or (sys.platform.startswith("linux") and "fallout76" in low):
        return "linux_proton"
    return "steam"


@dataclass
class GameProfile:
    id: str
    name: str
    edition: str = "steam"  # steam | gamepass | pts | linux_proton
    game_data_dir: str = ""
    ini_path: str = str(DEFAULT_INI_STEAM)
    launch_url: str = f"steam://rungameid/{STEAM_APP_ID}"
    dxvk_max_fps: int = 120
    icon: str = "template:owl"  # "template:<id>" or path to imported PNG


def discover_installs() -> list[dict[str, str]]:
    """Discover custom Steam libraries (registry + libraryfolders.vdf + ACF), Game Pass (.GamingRoot), PTS, and Proton."""
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    my_games = detect_my_games_dir()
    steam_ini = my_games / "Fallout76Custom.ini"
    gp_ini = my_games / "Project76Custom.ini"

    def _add(edition: str, path: Path, ini_path: Path, source: str = "") -> None:
        key = os.path.normcase(os.path.normpath(str(path)))
        if key in seen or not path.is_dir():
            return
        has_esm = (path / "SeventySix.esm").is_file()
        seen.add(key)
        prefs = prefs_ini_for_custom(ini_path)
        prefix = "Project76" if ini_path.name.lower().startswith("project76") else "Fallout76"
        found.append(
            {
                "edition": edition,
                "data_dir": str(path),
                "ini_path": str(ini_path),
                "prefs_path": str(prefs),
                "ini_prefix": prefix,
                "source": source or EDITION_LABELS.get(edition, edition),
                "has_esm": "1" if has_esm else "0",
                "launch_url": default_launch_url(edition),
            }
        )

    # 1. All Steam libraries (registry + libraryfolders.vdf + appmanifest_<appid>.acf)
    for lib_root, src in discover_steam_libraries():
        steamapps = lib_root / "steamapps"
        common = steamapps / "common"
        for app_id, edition, fallback_dir in (
            (STEAM_APP_ID, "steam" if sys.platform == "win32" else "linux_proton", "Fallout76"),
            (STEAM_PTS_APP_ID, "pts", "Fallout 76 Playtest"),
        ):
            installdir = _parse_acf_installdir(steamapps / f"appmanifest_{app_id}.acf") or fallback_dir
            for folder_name in dict.fromkeys((installdir, fallback_dir)):
                data_dir = common / folder_name / "Data"
                if not data_dir.is_dir():
                    continue
                if sys.platform == "win32":
                    ini_p = steam_ini
                else:
                    ini_p = proton_ini_path_from_game_dir(data_dir, is_pts=(edition == "pts")) or steam_ini
                _add(edition, data_dir, ini_p, source=src)

    # 2. Windows Xbox / Game Pass custom libraries (.GamingRoot + XboxGames + ModifiableWindowsApps)
    if sys.platform == "win32":
        for xg_root, src in discover_xbox_gaming_roots():
            for direct_rel in (Path("Fallout 76/Content/Data"), Path("Fallout 76/Data")):
                cand = xg_root / direct_rel
                if cand.is_dir():
                    _add("gamepass", cand, gp_ini, source=src)
            try:
                children = list(xg_root.iterdir())
            except OSError:
                continue
            for child in children:
                if not child.is_dir():
                    continue
                nm = child.name.lower()
                if "fallout" in nm and "76" in nm:
                    for sub in (child / "Content" / "Data", child / "Data"):
                        if sub.is_dir():
                            _add("gamepass", sub, gp_ini, source=src)

    found.sort(key=lambda item: (item["has_esm"] != "1", item["edition"] not in ("steam", "linux_proton", "gamepass")))
    return found


def detect_fo76_data_dir() -> str:
    installs = discover_installs()
    return installs[0]["data_dir"] if installs else ""


def build_default_profiles() -> list[GameProfile]:
    installs = discover_installs()
    profiles: list[GameProfile] = []
    used_labels: set[str] = set()
    for item in installs:
        ed = item["edition"]
        base_name = EDITION_LABELS.get(ed, ed)
        label = base_name if base_name not in used_labels else f"{base_name} ({Path(item['data_dir']).drive or 'Alt'})"
        if item["has_esm"] != "1" and len(installs) > 1:
            label += " [no esm]"
        used_labels.add(label)
        profiles.append(
            GameProfile(
                id=uuid.uuid4().hex[:8],
                name=label,
                edition=ed,
                game_data_dir=item["data_dir"],
                ini_path=item["ini_path"],
                launch_url=item["launch_url"],
            )
        )
    if not profiles:
        profiles.append(
            GameProfile(
                id="default",
                name="Steam (Default)",
                edition="steam",
                game_data_dir="",
                ini_path=str(DEFAULT_INI_STEAM),
                launch_url=default_launch_url("steam"),
            )
        )
    return profiles


BROWSE_PAGE_SIZE_MIN = 5
BROWSE_PAGE_SIZE_MAX = 200


def clamp_browse_page_size(value: int) -> int:
    return max(BROWSE_PAGE_SIZE_MIN, min(BROWSE_PAGE_SIZE_MAX, value))


@dataclass
class AppConfig:
    game_data_dir: str = ""
    ini_path: str = str(DEFAULT_INI_STEAM)
    downloads_dir: str = str(DEFAULT_DOWNLOADS_DIR)
    ba2_tool_dir: str = str(DEFAULT_BA2_TOOL_DIR)
    game_domain: str = "fallout76"
    game_edition: str = "steam"  # steam | gamepass | pts | linux_proton
    theme: str = "system"  # system | light | dark | mojave | amoled
    ui_mode: str = "advanced"  # easy | advanced
    language: str = "en"  # en | pl
    language_asked: bool = False  # True once a language was offered or picked
    tutorial_seen: bool = False  # it opens by itself only on the first start
    # Optional fallback only if NEXUS_API_KEY env var is not set. Stored locally in ~/.owlmanager76_config.json.
    nexus_api_key: str = ""
    profiles: list[GameProfile] = field(default_factory=list)
    active_profile_id: str = ""
    # Auto-updater settings (HTTPS default: https://f76.online)
    update_endpoints: list[str] = field(default_factory=lambda: list(DEFAULT_UPDATE_ENDPOINTS))
    update_channel: str = "stable"  # stable | beta
    auto_check_updates: bool = False
    update_consent_asked: bool = False
    update_sha256_required: bool = True
    update_hmac_secret: str = ""  # Optional; env var OWLMANAGER_UPDATE_SECRET takes precedence
    update_skipped_version: str = ""
    update_last_checked: str = ""
    auto_check_mod_updates: bool = False
    auto_check_tool_updates: bool = False
    tools_include_prereleases: bool = True
    fine_timer: bool = False  # hold a 0.5 ms Windows timer request while the game runs
    crash_guard_watch_on_launch: bool = False  # start D3D11 Crash Guard WatchStream when clicking PLAY
    skipped_mod_updates: dict[str, int] = field(default_factory=dict)  # Nexus mod id -> newest skipped file id
    archive_keep_policy: str = "ask"  # ask | keep | delete
    browse_page_size: int = 40  # mods per page in the mod browser
    support_ask: bool = True  # False once the user said not to ask for a donation, or opened a donation link
    support_tweaks_applied: bool = False  # tweaks were applied since the last time the app asked
    support_asked_on: str = ""  # ISO date
    start_with_os: bool = False
    minimize_to_tray: bool = True
    auto_elevate_prompt: bool = False
    always_run_as_admin: bool = False
    admin_prompt_asked: bool = False
    log_sensors_enabled: bool = False
    sensor_poll_seconds: int = 10
    chat_nickname: str = ""
    chat_room: str = "appalachia"
    chat_passphrase: str = ""
    chat_endpoint: str = "https://f76.online"
    chat_opacity: int = 92
    chat_auto_show_in_game: bool = True
    chat_auto_fade: bool = False
    chat_click_through_hotkey: str = "Ctrl+Shift+T"
    system_setup_prompt_asked: bool = False
    auto_optimize_on_startup: bool = False
    disk_alert_threshold_percent: int = 80

    def effective_api_key(self) -> str:
        env_key = os.getenv("NEXUS_API_KEY", "").strip()
        if env_key:
            return env_key
        return self.nexus_api_key.strip()

    def active_profile(self) -> GameProfile | None:
        for p in self.profiles:
            if p.id == self.active_profile_id:
                return p
        return self.profiles[0] if self.profiles else None

    def sync_from_active_profile(self) -> None:
        prof = self.active_profile()
        if prof is None:
            return
        self.active_profile_id = prof.id
        self.game_edition = prof.edition
        self.game_data_dir = prof.game_data_dir
        self.ini_path = prof.ini_path


def load_config() -> AppConfig:
    defaults = build_default_profiles()
    cfg = AppConfig(
        game_data_dir=defaults[0].game_data_dir,
        ini_path=defaults[0].ini_path,
        game_edition=defaults[0].edition,
        profiles=defaults,
        active_profile_id=defaults[0].id,
    )
    cfg_source = CONFIG_PATH if CONFIG_PATH.is_file() else (LEGACY_CONFIG_PATH if LEGACY_CONFIG_PATH.is_file() else None)
    if cfg_source is None:
        return cfg
    try:
        raw = json.loads(cfg_source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return cfg

    if not isinstance(raw, dict):
        return cfg

    cfg.tutorial_seen = True  # settings from before the tutorial existed: this person knows the app
    for key in (
        "game_data_dir",
        "ini_path",
        "downloads_dir",
        "ba2_tool_dir",
        "game_domain",
        "game_edition",
        "theme",
        "ui_mode",
        "language",
        "nexus_api_key",
        "active_profile_id",
        "update_channel",
        "update_hmac_secret",
        "update_skipped_version",
        "update_last_checked",
        "support_asked_on",
        "chat_nickname",
        "chat_room",
        "chat_passphrase",
        "chat_endpoint",
        "chat_click_through_hotkey",
    ):
        val = raw.get(key)
        if isinstance(val, str) and (val.strip() or key in ("nexus_api_key", "update_hmac_secret", "update_skipped_version", "chat_nickname", "chat_passphrase")):
            setattr(cfg, key, val.strip())

    raw_eps = raw.get("update_endpoints")
    if isinstance(raw_eps, list):
        cleaned_eps = [str(e).strip() for e in raw_eps if isinstance(e, str) and e.strip()]
        if cleaned_eps:
            if all(e.rstrip("/") in _LEGACY_INSECURE_ENDPOINTS for e in cleaned_eps):
                cfg.update_endpoints = list(DEFAULT_UPDATE_ENDPOINTS)
            else:
                cfg.update_endpoints = cleaned_eps

    for bkey in (
        "auto_check_updates",
        "update_consent_asked",
        "language_asked",
        "tutorial_seen",
        "update_sha256_required",
        "auto_check_mod_updates",
        "auto_check_tool_updates",
        "tools_include_prereleases",
        "fine_timer",
        "crash_guard_watch_on_launch",
        "support_ask",
        "support_tweaks_applied",
        "start_with_os",
        "minimize_to_tray",
        "auto_elevate_prompt",
        "always_run_as_admin",
        "admin_prompt_asked",
        "log_sensors_enabled",
        "chat_auto_show_in_game",
        "chat_auto_fade",
        "system_setup_prompt_asked",
        "auto_optimize_on_startup",
    ):
        bval = raw.get(bkey)
        if isinstance(bval, bool):
            setattr(cfg, bkey, bval)

    raw_poll = raw.get("sensor_poll_seconds")
    if isinstance(raw_poll, int) and not isinstance(raw_poll, bool):
        cfg.sensor_poll_seconds = max(3, min(300, raw_poll))
    raw_chat_op = raw.get("chat_opacity")
    if isinstance(raw_chat_op, int) and not isinstance(raw_chat_op, bool):
        cfg.chat_opacity = max(45, min(100, raw_chat_op))
    raw_disk_thr = raw.get("disk_alert_threshold_percent")
    if isinstance(raw_disk_thr, int) and not isinstance(raw_disk_thr, bool):
        cfg.disk_alert_threshold_percent = max(50, min(98, raw_disk_thr))

    raw_skipped = raw.get("skipped_mod_updates")
    if isinstance(raw_skipped, dict):
        cfg.skipped_mod_updates = {str(k): v for k, v in raw_skipped.items() if isinstance(v, int)}

    raw_keep = raw.get("archive_keep_policy")
    if isinstance(raw_keep, str) and raw_keep.strip().lower() in ("ask", "keep", "delete"):
        cfg.archive_keep_policy = raw_keep.strip().lower()

    raw_page_size = raw.get("browse_page_size")
    if isinstance(raw_page_size, int) and not isinstance(raw_page_size, bool):
        cfg.browse_page_size = clamp_browse_page_size(raw_page_size)

    raw_profiles = raw.get("profiles")
    if isinstance(raw_profiles, list) and raw_profiles:
        loaded_profs: list[GameProfile] = []
        for item in raw_profiles:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            loaded_profs.append(
                GameProfile(
                    id=str(item["id"]),
                    name=str(item.get("name") or "Profile"),
                    edition=str(item.get("edition") or "steam"),
                    game_data_dir=str(item.get("game_data_dir") or ""),
                    ini_path=str(item.get("ini_path") or DEFAULT_INI_STEAM),
                    launch_url=str(item.get("launch_url") or default_launch_url(str(item.get("edition") or "steam"))),
                    dxvk_max_fps=int(item.get("dxvk_max_fps") or 120),
                    icon=str(item.get("icon") or "template:owl"),
                )
            )
        if loaded_profs:
            cfg.profiles = loaded_profs
    else:
        # Migrate legacy single-profile config cleanly
        if cfg.game_data_dir:
            cfg.profiles = [
                GameProfile(
                    id="primary",
                    name=EDITION_LABELS.get(cfg.game_edition, "Primary"),
                    edition=cfg.game_edition,
                    game_data_dir=cfg.game_data_dir,
                    ini_path=cfg.ini_path,
                    launch_url=default_launch_url(cfg.game_edition),
                )
            ]
            cfg.active_profile_id = "primary"

    if not cfg.active_profile_id and cfg.profiles:
        cfg.active_profile_id = cfg.profiles[0].id
    return cfg


def save_config(cfg: AppConfig) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(cfg), indent=2), encoding="utf-8")
    if os.name != "nt":
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
    os.replace(tmp, CONFIG_PATH)
