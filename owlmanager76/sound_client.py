"""Starts, stops and talks to the sound keeper, which runs as its own process beside the app."""

from __future__ import annotations

import getpass
import hashlib
import json
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from PyQt6.QtNetwork import QLocalSocket

from .logger import emit, emit_exception
from .sound_routes import SoundSettings, load_settings, save_settings

KEEPER_FLAG = "--sound-keeper"
KEEPER_QUIT_FLAG = "--sound-keeper-quit"  # also used by the Windows installer and uninstaller
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_NAME = "OwlManager76 Sound"
_CONNECT_MS = 400
_REPLY_MS = 2000


def server_name() -> str:
    """One keeper per Windows user, also when an installed and a portable app are both present."""
    user = hashlib.sha256(getpass.getuser().encode("utf-8", "replace")).hexdigest()[:12]
    return f"OwlManager76-sound-{user}"


def request(command: str, **data: Any) -> dict[str, Any] | None:
    """Send one command to the keeper and return its answer, or None when it isn't running."""
    socket = QLocalSocket()
    socket.connectToServer(server_name())
    if not socket.waitForConnected(_CONNECT_MS):
        return None
    socket.write(json.dumps({"cmd": command, **data}).encode("utf-8") + b"\n")
    socket.flush()
    raw = b""
    deadline = time.monotonic() + _REPLY_MS / 1000
    while not raw.endswith(b"\n") and time.monotonic() < deadline:
        if not socket.waitForReadyRead(200) and socket.state() != QLocalSocket.LocalSocketState.ConnectedState:
            break
        raw += bytes(socket.readAll())
    socket.abort()
    try:
        answer = json.loads(raw)
    except ValueError:
        return None
    return answer if isinstance(answer, dict) else None


def launch_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, KEEPER_FLAG]
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    main_py = Path(__file__).resolve().parent.parent / "main.py"
    return [str(windowless if windowless.is_file() else python), str(main_py), KEEPER_FLAG]


def start_keeper() -> None:
    subprocess.Popen(
        launch_command(),
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )


def stop_keeper(timeout: float = 5.0) -> bool:
    """Ask the keeper to quit and wait until it has. Its files stay locked while it runs."""
    answer = request("quit")
    if answer is None:
        return True
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _process_alive(int(answer.get("pid") or 0)):
            return True
        time.sleep(0.1)
    emit("WARN", "The sound keeper did not close in time.")
    return False


def _process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        synchronize, wait_timeout = 0x00100000, 0x102
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.restype = ctypes.c_void_p
        handle = kernel32.OpenProcess(synchronize, False, pid)
        if not handle:
            return False
        try:
            return kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 0) == wait_timeout
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
    try:
        # A finished child stays a zombie until its parent looks, so read the state instead of signalling it.
        return Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def apply_settings(settings: SoundSettings) -> None:
    """Save the choices and make the keeper follow them, starting or stopping it as needed."""
    if not settings.enabled:
        stop_keeper()
        save_settings(settings)
        return
    if request("set", settings=asdict(settings)) is None:
        save_settings(settings)
        start_keeper()


def start_if_enabled() -> None:
    """Bring the keeper back after an update or a crash. Does nothing when it is off or running."""
    if sys.platform != "win32" or not load_settings().enabled:
        return
    if request("status") is None:
        start_keeper()


def autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            return bool(winreg.QueryValueEx(key, _RUN_NAME)[0])
    except OSError:
        return False


def set_autostart(on: bool) -> None:
    """Start the keeper with Windows, for this user only. No administrator rights are needed."""
    if sys.platform != "win32":
        return
    import winreg

    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            if on:
                winreg.SetValueEx(key, _RUN_NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(launch_command()))
            else:
                winreg.DeleteValue(key, _RUN_NAME)
    except FileNotFoundError:
        pass
    except OSError as exc:
        emit_exception("Could not change whether the sound keeper starts with Windows", exc)
        raise


def quit_keeper(forget: bool = False) -> None:
    """Used by the installer before it replaces files, and with forget=True by the uninstaller."""
    stop_keeper()
    if forget:
        try:
            set_autostart(False)
        except OSError:
            pass
