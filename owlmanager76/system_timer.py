"""Ask Windows for its finest timer step, 0.5 ms, while Fallout 76 runs.

Since Windows 10 version 2004 a request counts only for the program that makes it. Windows 11 and
Server 2022 can share requests between programs again when the registry value below is 1, after a
restart. Windows 10 has no such switch, so there the game can't be reached from another program.

Sources:
https://learn.microsoft.com/windows/win32/api/timeapi/nf-timeapi-timebeginperiod
https://github.com/amitxv/TimerResolution
https://community.pcgamingwiki.com/files/file/2563-global-timer-resolution-requests-windows-11
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

from .win_elevate import run_elevated

SOURCE_URL = "https://learn.microsoft.com/windows/win32/api/timeapi/nf-timeapi-timebeginperiod"

_UNITS_PER_MS = 10_000  # Windows counts in steps of 100 ns
_WANTED = 5_000
_KEY = r"SYSTEM\CurrentControlSet\Control\Session Manager\kernel"
_VALUE = "GlobalTimerResolutionRequests"

_BUILD_PER_PROGRAM = 19041  # Windows 10 version 2004
_BUILD_SHARED_SWITCH = 20348  # Windows Server 2022, then Windows 11

_PROCESS_POWER_THROTTLING = 4
_IGNORE_TIMER_RESOLUTION = 0x4


class _PowerThrottling(ctypes.Structure):
    _fields_ = [("Version", ctypes.c_uint32), ("ControlMask", ctypes.c_uint32), ("StateMask", ctypes.c_uint32)]


def reach(build: int | None = None) -> str:
    """How far a request goes on this computer.

    "all": every program. "switch": every program once the Windows setting is on. "self": only the
    program that asks, so the game is out of reach. "none": not Windows.
    """
    if build is None:
        if sys.platform != "win32":
            return "none"
        build = sys.getwindowsversion().build
    if build < _BUILD_PER_PROGRAM:
        return "all"
    return "switch" if build >= _BUILD_SHARED_SWITCH else "self"


def current_ms() -> float:
    """The timer step in use right now, in milliseconds."""
    coarsest, finest, current = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_ulong()
    ctypes.WinDLL("ntdll").NtQueryTimerResolution(ctypes.byref(coarsest), ctypes.byref(finest), ctypes.byref(current))
    return current.value / _UNITS_PER_MS


class TimerRequest:
    """Holds the request. Windows drops it by itself when this program ends."""

    def __init__(self) -> None:
        self.active = False

    def set(self, on: bool) -> None:
        if on == self.active:
            return
        if on:
            self._keep_when_hidden()
        current = ctypes.c_ulong()
        status = ctypes.WinDLL("ntdll").NtSetTimerResolution(ctypes.c_ulong(_WANTED), ctypes.c_ubyte(on), ctypes.byref(current))
        if on and status != 0:
            raise OSError(f"NtSetTimerResolution failed: 0x{status & 0xFFFFFFFF:08X}")
        self.active = on

    @staticmethod
    def _keep_when_hidden() -> None:
        """Windows 11 ignores the requests of windows it can't see, and the game covers this one."""
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetProcessInformation.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32)
        state = _PowerThrottling(1, _IGNORE_TIMER_RESOLUTION, 0)
        # Fails harmlessly on versions that never ignore requests
        kernel32.SetProcessInformation(
            kernel32.GetCurrentProcess(), _PROCESS_POWER_THROTTLING, ctypes.byref(state), ctypes.sizeof(state)
        )


def shared_requests_on() -> bool:
    """Whether Windows is set to share timer requests between programs."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _KEY) as key:
            return winreg.QueryValueEx(key, _VALUE)[0] == 1
    except OSError:
        return False


def _reg_args(on: bool) -> list[str]:
    path = rf"HKLM\{_KEY}"
    if on:
        return ["add", path, "/v", _VALUE, "/t", "REG_DWORD", "/d", "1", "/f"]
    return ["delete", path, "/v", _VALUE, "/f"]


def set_shared_requests(on: bool) -> None:
    """Turn the Windows setting on, or remove it, which is how Windows ships. Needs a restart to count."""
    if on == shared_requests_on():
        return
    reg = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "reg.exe"
    code = run_elevated(reg, _reg_args(on))
    if code != 0 or shared_requests_on() != on:
        raise OSError(f"reg.exe ended with code {code}")
