"""NVIDIA driver profile for Fallout 76: 16x anisotropic filtering, Fast V-Sync and an FPS cap.

NVIDIA Profile Inspector (MIT licence) writes the profile. It is downloaded from its own GitHub
release the first time and checked against a fixed SHA-256. This module reads the driver's settings
itself, which needs no administrator rights: before a change to remember the old values, and after
it to see what the driver really kept, because a silent import reports nothing.

Setting ids and values are from NVIDIA's NvApiDriverSettings.h, structures and function ids from
https://github.com/Orbmu2k/nvidiaProfileInspector
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import io
import json
import os
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

from .game_guard import ensure_game_closed, process_names
from .i18n import tr
from .logger import emit
from .paths import get_data_dir, safe_temp_dir
from .win_elevate import ElevationCancelled, run_elevated

INSPECTOR_VERSION = "3.0.2.3"
INSPECTOR_PAGE = "https://github.com/Orbmu2k/nvidiaProfileInspector"
INSPECTOR_URL = f"{INSPECTOR_PAGE}/releases/download/v{INSPECTOR_VERSION}/nvidiaProfileInspector.zip"
# From the winget manifest Orbmu2k.nvidiaProfileInspector 3.0.2.3
INSPECTOR_SHA256 = "e2d12f0956377efd0021bf5b1f63e5b05ecd6732a311274db679dbe598ad4e61"
_INSPECTOR_EXE = "nvidiaProfileInspector.exe"
_MAX_DOWNLOAD = 64 * 1024 * 1024

DEFAULT_PROFILE_NAME = "Fallout 76"
SAFE_CAPS = (62, 122)
MAX_CAP = 1023

ANISO_MODE, ANISO_LEVEL = 0x10D2BB16, 0x101E61A9
VSYNC, FPS_CAP = 0x00A879CF, 0x10835002
_VSYNC_FAST = 0x18888888
_SETTING_NAMES = {
    ANISO_MODE: "Anisotropic filtering mode",
    ANISO_LEVEL: "Anisotropic filtering setting",
    VSYNC: "Vertical Sync",
    FPS_CAP: "Frame Rate Limiter",
}

_OK, _END_ENUMERATION, _PROFILE_NOT_FOUND, _EXECUTABLE_NOT_FOUND = 0, -7, -163, -166
_VALUE_TYPES = ("Dword", "Binary", "AnsiString", "String", "Qword")
_STRING_MAX = 2048
_VALUE_BYTES = 4100
_Text = ctypes.c_uint16 * _STRING_MAX


class NvidiaError(RuntimeError):
    """The NVIDIA profile could not be read or changed. The text is ready to show."""


# ── Driver structures ───────────────────────────────────────────────────────


class _Setting(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_uint32),
        ("name", _Text),
        ("id", ctypes.c_uint32),
        ("type", ctypes.c_uint32),
        ("location", ctypes.c_uint32),  # 0 = set in this profile, other values = inherited
        ("is_default", ctypes.c_uint32),  # the current value is the one NVIDIA ships
        ("has_default", ctypes.c_uint32),
        ("default", ctypes.c_uint8 * _VALUE_BYTES),
        ("current", ctypes.c_uint8 * _VALUE_BYTES),
    ]


class _Application(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_uint32),
        ("is_default", ctypes.c_uint32),
        ("name", _Text),
        ("friendly_name", _Text),
        ("launcher", _Text),
        ("file_in_folder", _Text),
        ("flags", ctypes.c_uint32),
        ("command_line", _Text),
    ]


class _Profile(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_uint32),
        ("name", _Text),
        ("gpu_support", ctypes.c_uint32),
        ("is_default", ctypes.c_uint32),
        ("app_count", ctypes.c_uint32),
        ("setting_count", ctypes.c_uint32),
    ]


def _version(struct: type[ctypes.Structure], number: int) -> int:
    return ctypes.sizeof(struct) | number << 16


def _text(units: Any) -> str:
    raw = bytes(units).decode("utf-16-le", "replace")
    return raw.split("\0", 1)[0]


def _wide(text: str) -> Any:
    return _Text(*memoryview(text.encode("utf-16-le")).cast("H"))


def _value_text(kind: int, raw: bytes) -> str:
    """Write a value the way Profile Inspector stores it in a .nip file."""
    if kind == 0:
        return str(int.from_bytes(raw[:4], "little"))
    if kind == 1:
        size = int.from_bytes(raw[:4], "little")
        return base64.b64encode(raw[4 : 4 + size]).decode("ascii")
    if kind == 2:
        return raw.split(b"\0", 1)[0].decode("mbcs" if sys.platform == "win32" else "latin-1", "replace")
    if kind == 3:
        return raw.decode("utf-16-le", "replace").split("\0", 1)[0]
    return str(int.from_bytes(raw[:8], "little"))


# ── Reading ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class SettingValue:
    name: str
    value: str
    kind: str = "Dword"


@dataclass
class DriverProfile:
    name: str = DEFAULT_PROFILE_NAME
    exists: bool = False
    apps: list[tuple[str, str]] = field(default_factory=list)  # program, file that must be in its folder
    # Values someone set by hand or with a tool. NVIDIA's own defaults are not in here.
    custom: dict[int, SettingValue] = field(default_factory=dict)
    # Every value the profile holds itself, NVIDIA's defaults included
    values: dict[int, str] = field(default_factory=dict)

    def has(self, wanted: dict[int, int]) -> bool:
        return all(self.values.get(key) == str(value) for key, value in wanted.items())


class _Nvapi:
    """The few read-only driver functions this module needs."""

    _IDS = {
        "Initialize": (0x0150E828,),
        "Unload": (0xD22BDD7E,),
        "CreateSession": (0x0694D52E,),
        "DestroySession": (0xDAD9CFF8,),
        "LoadSettings": (0x375DBD6B,),
        "FindApplicationByName": (0xEEE566B2,),
        "FindProfileByName": (0x7E4A9A0B,),
        "GetProfileInfo": (0x61CD6FD6,),
        "EnumApplications": (0x7FA2173A,),
        "EnumSettings": (0xCFD6983E, 0xAE3039DA),
    }

    def __init__(self, library: Any) -> None:
        query = library.nvapi_QueryInterface
        query.argtypes = (ctypes.c_uint32,)
        query.restype = ctypes.c_void_p
        self._functions: dict[str, Any] = {}
        prototype = ctypes.CFUNCTYPE(ctypes.c_int)
        for name, ids in self._IDS.items():
            address = next(filter(None, map(query, ids)), None)
            if not address:
                raise NvidiaError(tr("This NVIDIA driver is too old for driver profiles. Update the driver and try again."))
            self._functions[name] = prototype(address)

    def status(self, name: str, *args: Any) -> int:
        return self._functions[name](*args)

    def call(self, name: str, *args: Any) -> None:
        code = self.status(name, *args)
        if code != _OK:
            raise NvidiaError(tr("The NVIDIA driver refused to read its settings ({name}, code {code}).", name=name, code=code))


def _load_nvapi() -> Any | None:
    """Return the driver's library, or None when this computer has no NVIDIA driver."""
    if sys.platform != "win32":
        return None
    try:
        return ctypes.CDLL("nvapi64.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    except OSError:
        return None


def _entries(api: _Nvapi, call: str, struct: type[ctypes.Structure], version: int, *handles: Any) -> Iterator[Any]:
    start, batch = 0, 64
    while True:
        rows = (struct * batch)()
        for row in rows:
            row.version = version
        count = ctypes.c_uint32(batch)
        code = api.status(call, *handles, ctypes.c_uint32(start), ctypes.byref(count), rows)
        if code == _END_ENUMERATION:
            return
        if code != _OK:
            raise NvidiaError(tr("The NVIDIA driver refused to read its settings ({name}, code {code}).", name=call, code=code))
        yield from rows[: count.value]
        if count.value < batch:
            return
        start += count.value


def read_profile(exe: str, library: Any | None = None) -> DriverProfile | None:
    """Read the driver profile that applies to a game. None means there is no NVIDIA driver."""
    library = library or _load_nvapi()
    if library is None:
        return None
    api = _Nvapi(library)
    if api.status("Initialize") != _OK:
        return None  # driver installed, but no NVIDIA card is active
    session, handle = ctypes.c_void_p(), ctypes.c_void_p()
    try:
        api.call("CreateSession", ctypes.byref(session))
        try:
            api.call("LoadSettings", session)
            app = _Application(version=_version(_Application, 4))
            code = api.status("FindApplicationByName", session, _wide(exe), ctypes.byref(handle), ctypes.byref(app))
            if code == _EXECUTABLE_NOT_FOUND:
                code = api.status("FindProfileByName", session, _wide(DEFAULT_PROFILE_NAME), ctypes.byref(handle))
                if code == _PROFILE_NOT_FOUND:
                    return DriverProfile()
            if code != _OK:
                raise NvidiaError(tr("The NVIDIA driver refused to read its settings ({name}, code {code}).", name="FindApplicationByName", code=code))

            info = _Profile(version=_version(_Profile, 1))
            api.call("GetProfileInfo", session, handle, ctypes.byref(info))
            profile = DriverProfile(name=_text(info.name), exists=True)
            for row in _entries(api, "EnumApplications", _Application, _version(_Application, 4), session, handle):
                profile.apps.append((_text(row.name), _text(row.file_in_folder)))
            for row in _entries(api, "EnumSettings", _Setting, _version(_Setting, 1), session, handle):
                if row.location != 0 or row.type >= len(_VALUE_TYPES):
                    continue
                value = _value_text(row.type, bytes(row.current))
                profile.values[row.id] = value
                if not row.is_default:
                    profile.custom[row.id] = SettingValue(_text(row.name), value, _VALUE_TYPES[row.type])
            return profile
        finally:
            api.status("DestroySession", session)
    finally:
        api.status("Unload")


# ── Profile Inspector files ─────────────────────────────────────────────────


def wanted_settings(anisotropic: bool, fast_sync: bool, fps_cap: int | None) -> dict[int, int]:
    wanted: dict[int, int] = {}
    if anisotropic:
        wanted |= {ANISO_MODE: 1, ANISO_LEVEL: 16}
    if fast_sync:
        wanted[VSYNC] = _VSYNC_FAST
    if fps_cap is not None:
        if not SAFE_CAPS[0] <= fps_cap <= MAX_CAP:
            raise ValueError(f"FPS cap out of range: {fps_cap}")
        wanted[FPS_CAP] = fps_cap
    return wanted


def build_nip(profile: str, apps: list[tuple[str, str]], settings: dict[int, SettingValue]) -> bytes:
    """A .nip file, the format Profile Inspector imports and exports."""
    root = ET.Element("ArrayOfProfile")
    node = ET.SubElement(root, "Profile")
    ET.SubElement(node, "ProfileName").text = profile
    names = ET.SubElement(node, "Executeables")  # spelled like this in the format
    for app, _file in apps:
        ET.SubElement(names, "string").text = app
    rows = ET.SubElement(node, "Settings")
    for key, setting in settings.items():
        row = ET.SubElement(rows, "ProfileSetting")
        ET.SubElement(row, "SettingNameInfo").text = setting.name
        ET.SubElement(row, "SettingID").text = str(key)
        ET.SubElement(row, "SettingValue").text = setting.value
        ET.SubElement(row, "ValueType").text = setting.kind
    files = ET.SubElement(node, "ExecutableFindFiles")
    for app, file in apps:
        if file:
            ET.SubElement(files, "ExecutableFindFile", Executable=app, FindFile=file)
    ET.indent(root)
    return b"\xff\xfe" + ('<?xml version="1.0" encoding="utf-16"?>\n' + ET.tostring(root, "unicode")).encode("utf-16-le")


def _folder() -> Path:
    return get_data_dir() / "nvidia"


def _undo_file() -> Path:
    return _folder() / "undo.json"


def fetch_inspector(progress: Callable[[int, str], None] | None = None) -> bytes:
    """Return Profile Inspector's release archive, downloaded once and checked every time."""
    archive = _folder() / f"inspector-{INSPECTOR_VERSION}.zip"
    if archive.is_file():
        data = archive.read_bytes()
        if hashlib.sha256(data).hexdigest() == INSPECTOR_SHA256:
            return data
        emit("WARN", "The stored Profile Inspector archive is damaged and is downloaded again")
    if progress:
        progress(10, tr("Downloading NVIDIA Profile Inspector..."))
    request = urllib.request.Request(INSPECTOR_URL, headers={"User-Agent": "OwlManager76"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read(_MAX_DOWNLOAD + 1)
    except OSError as exc:
        raise NvidiaError(tr("NVIDIA Profile Inspector could not be downloaded: {exc}", exc=exc)) from exc
    if hashlib.sha256(data).hexdigest() != INSPECTOR_SHA256:
        raise NvidiaError(tr("The downloaded NVIDIA Profile Inspector is not the expected file, so it was not used."))
    archive.parent.mkdir(parents=True, exist_ok=True)
    tmp = archive.with_name(archive.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, archive)
    emit("OK", f"NVIDIA Profile Inspector {INSPECTOR_VERSION} downloaded and verified")
    return data


def _run_import(nip: bytes, mode: str, progress: Callable[[int, str], None] | None) -> None:
    if _INSPECTOR_EXE.lower() in process_names():
        # An open window would take over the import and finish it at some later moment
        raise NvidiaError(tr("Close NVIDIA Profile Inspector first, then try again."))
    archive = fetch_inspector(progress)
    if progress:
        progress(60, tr("Waiting for your answer in the Windows permission window..."))
    with safe_temp_dir("nvidia_") as tmp:
        # Unpacked again from the checked archive each time, because it runs as administrator
        with zipfile.ZipFile(io.BytesIO(archive)) as zf:
            zf.extractall(tmp / "inspector")
        profile = tmp / "Fallout76.nip"
        profile.write_bytes(nip)
        run_elevated(tmp / "inspector" / _INSPECTOR_EXE, [str(profile), "-silentImport", mode], show=True)


# ── Changing ────────────────────────────────────────────────────────────────


def _read_undo() -> dict[int, SettingValue | None]:
    """Values from before OwlManager76 changed them. None means the setting was not set."""
    try:
        raw = json.loads(_undo_file().read_text(encoding="utf-8"))
        return {int(key): SettingValue(*old) if old else None for key, old in raw.items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def _write_undo(previous: dict[int, SettingValue | None]) -> None:
    if not previous:
        _undo_file().unlink(missing_ok=True)
        return
    raw = {str(key): [old.name, old.value, old.kind] if old else None for key, old in previous.items()}
    tmp = _undo_file().with_suffix(".tmp")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(json.dumps(raw, indent=2), encoding="utf-8")
    os.replace(tmp, _undo_file())


def can_undo() -> bool:
    return bool(_read_undo())


def _require_profile(exe: str) -> DriverProfile:
    profile = read_profile(exe)
    if profile is None:
        raise NvidiaError(tr("No active NVIDIA graphics card was found."))
    return profile


def _kept(profile: DriverProfile, target: dict[int, SettingValue], removed: set[int]) -> bool:
    return all(profile.values.get(key) == new.value for key, new in target.items()) and not removed & profile.custom.keys()


def apply_settings(exe: str, wanted: dict[int, int], progress: Callable[[int, str], None] | None = None) -> DriverProfile:
    """Make the game's driver profile hold the wanted settings, and check that the driver kept them.

    A setting OwlManager76 changed earlier and that is no longer wanted gets its old value back.
    Everything else in the profile stays as it is.
    """
    ensure_game_closed()
    profile = _require_profile(exe)
    previous = _read_undo()
    target = dict(profile.custom)
    for key, old in previous.items():
        if key not in wanted:
            target.pop(key, None)
            if old:
                target[key] = old
    for key, value in wanted.items():
        target[key] = SettingValue(_SETTING_NAMES[key], str(value))

    undo: dict[int, SettingValue | None] = {}
    for key, value in wanted.items():
        if key in previous:
            undo[key] = previous[key]
        elif profile.values.get(key) != str(value):
            undo[key] = profile.custom.get(key)
    removed = profile.custom.keys() - target.keys()
    changed = {key: new for key, new in target.items() if profile.values.get(key) != new.value}
    if not removed and not changed:
        _write_undo(undo)
        return profile

    _folder().mkdir(parents=True, exist_ok=True)
    (_folder() / "before-last-change.nip").write_bytes(build_nip(profile.name, profile.apps, profile.custom))
    _write_undo(previous | undo)  # on disk before the driver changes, in case the app is closed meanwhile
    try:
        if removed:
            # Only a full replace can take a setting out again, so it carries the whole profile
            _run_import(build_nip(profile.name, profile.apps or [(exe, "")], target), "-replaceImport", progress)
        else:
            _run_import(build_nip(profile.name, [(exe, "")], changed), "-mergeImport", progress)
    except (ElevationCancelled, NvidiaError):
        _write_undo(previous)  # nothing was changed
        raise
    after = _require_profile(exe)
    if not _kept(after, target, removed):
        raise NvidiaError(tr("The NVIDIA driver did not keep every setting. Open the Fallout 76 profile in the NVIDIA app and check it."))
    _write_undo(undo)
    emit("OK", f"NVIDIA profile '{after.name}': set {len(changed)}, removed {len(removed)}")
    return after


def undo_settings(exe: str, progress: Callable[[int, str], None] | None = None) -> DriverProfile:
    """Put back the values from before the first change. Other changes to the profile stay."""
    return apply_settings(exe, {}, progress)
