"""Run one Windows program with administrator rights and wait for it. Windows asks the user first."""

from __future__ import annotations

import ctypes
import subprocess
from pathlib import Path

from .i18n import tr

_SEE_MASK_NOCLOSEPROCESS = 0x40
_SEE_MASK_NOASYNC = 0x100
_SW_HIDE, _SW_SHOW = 0, 1
_ERROR_CANCELLED = 1223
_WAIT_OBJECT_0 = 0


class ElevationCancelled(RuntimeError):
    """The user answered No to the Windows permission prompt."""


class _ShellExecuteInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("fMask", ctypes.c_uint32),
        ("hwnd", ctypes.c_void_p),
        ("lpVerb", ctypes.c_wchar_p),
        ("lpFile", ctypes.c_wchar_p),
        ("lpParameters", ctypes.c_wchar_p),
        ("lpDirectory", ctypes.c_wchar_p),
        ("nShow", ctypes.c_int),
        ("hInstApp", ctypes.c_void_p),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", ctypes.c_wchar_p),
        ("hkeyClass", ctypes.c_void_p),
        ("dwHotKey", ctypes.c_uint32),
        ("hIconOrMonitor", ctypes.c_void_p),
        ("hProcess", ctypes.c_void_p),
    ]


def run_elevated(program: Path, args: list[str], *, show: bool = False, timeout: float = 120.0) -> int:
    """Return the exit code. show=False hides a console window. Raises ElevationCancelled, TimeoutError or OSError."""
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
    kernel32.GetExitCodeProcess.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32))
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)

    info = _ShellExecuteInfo(
        cbSize=ctypes.sizeof(_ShellExecuteInfo),
        fMask=_SEE_MASK_NOCLOSEPROCESS | _SEE_MASK_NOASYNC,
        lpVerb="runas",
        lpFile=str(program),
        lpParameters=subprocess.list2cmdline(args),
        lpDirectory=str(program.parent),
        nShow=_SW_SHOW if show else _SW_HIDE,
    )
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        code = ctypes.get_last_error()
        if code == _ERROR_CANCELLED:
            raise ElevationCancelled(tr("Windows asked for permission and the answer was No. Nothing was changed."))
        raise ctypes.WinError(code)
    try:
        if kernel32.WaitForSingleObject(info.hProcess, int(timeout * 1000)) != _WAIT_OBJECT_0:
            raise TimeoutError(tr("{name} did not finish in time.", name=program.name))
        exit_code = ctypes.c_uint32()
        kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(exit_code))
        return exit_code.value
    finally:
        kernel32.CloseHandle(info.hProcess)
