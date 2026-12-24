"""One shared answer to "is Fallout 76 running?", used by everything that changes game files.

Functions that write into the game's folders or settings call ensure_game_closed() first, so the
rule holds no matter which window started the action. The process list is read again on every call.
"""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

from .i18n import tr

# Steam and PTS use the first name, the Xbox app / Game Pass version the second.
GAME_EXES = ("Fallout76.exe", "Project76_GamePass.exe")

_TH32CS_SNAPPROCESS = 0x2
_INVALID_HANDLE = ctypes.c_void_p(-1).value


class GameRunningError(RuntimeError):
    """A change was refused because Fallout 76 is running."""

    def __init__(self, action: str = "") -> None:
        reason = tr("Close Fallout 76 first. Changing files while the game is running can damage them or lose your changes.")
        super().__init__(f"{action}\n\n{reason}" if action else reason)
        self.action = action


class _ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_uint32),
        ("cntUsage", ctypes.c_uint32),
        ("th32ProcessID", ctypes.c_uint32),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", ctypes.c_uint32),
        ("cntThreads", ctypes.c_uint32),
        ("th32ParentProcessID", ctypes.c_uint32),
        ("pcPriClassBase", ctypes.c_int32),
        ("dwFlags", ctypes.c_uint32),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def _windows_process_names() -> set[str]:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = (ctypes.c_uint32, ctypes.c_uint32)
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    for name in ("Process32FirstW", "Process32NextW"):
        getattr(kernel32, name).argtypes = (ctypes.c_void_p, ctypes.POINTER(_ProcessEntry))
        getattr(kernel32, name).restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)

    snapshot = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if snapshot in (None, _INVALID_HANDLE):
        raise OSError(ctypes.get_last_error(), "CreateToolhelp32Snapshot failed")
    names: set[str] = set()
    try:
        entry = _ProcessEntry(dwSize=ctypes.sizeof(_ProcessEntry))
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            names.add(entry.szExeFile.lower())
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return names


def _linux_process_names(proc: Path = Path("/proc")) -> set[str]:
    """Names from the first argument of each process. Under Proton that is the Windows path of the .exe."""
    names: set[str] = set()
    for folder in proc.iterdir():
        if not folder.name.isdigit():
            continue
        try:
            first = (folder / "cmdline").read_bytes().split(b"\0", 1)[0]
        except OSError:
            continue  # the process ended meanwhile
        name = first.decode("utf-8", "replace").replace("\\", "/").rsplit("/", 1)[-1]
        if name:
            names.add(name.lower())
    return names


def process_names() -> set[str]:
    """Lower-case program names of every running process. Empty when the system won't say."""
    try:
        if sys.platform == "win32":
            return _windows_process_names()
        if sys.platform.startswith("linux"):
            return _linux_process_names()
    except OSError:
        pass
    return set()


def is_game_running() -> bool:
    names = process_names()
    return any(exe.lower() in names for exe in GAME_EXES)


def ensure_game_closed(action: str = "") -> None:
    """Raise GameRunningError when Fallout 76 is running.

    action is a short translated name of what was asked for, shown above the reason.
    """
    if is_game_running():
        raise GameRunningError(action)
