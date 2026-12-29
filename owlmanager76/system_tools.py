"""System integration, async thread pool, auto-startup, elevation, RAM cleaner & live sensors.

Pure Python stdlib + PyQt6 QRunnable/QThreadPool. All blocking work runs off the UI
thread; external URL launches are restricted to safe schemes (https, http, steam).
"""

from __future__ import annotations

import ctypes
import datetime as _dt
import gc
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .logger import emit

_AUTOSTART_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_AUTOSTART_VALUE_NAME = "OwlManager76"
_AUTOSTART_DESKTOP_NAME = "owlmanager76.desktop"
_SAFE_URL_SCHEMES = frozenset({"https", "http", "steam"})

_ACTIVE_WORKERS: set[Any] = set()
_ACTIVE_WORKERS_LOCK = threading.Lock()
_LAST_CPU_TIMES: tuple[int, int] | None = None


@dataclass(frozen=True)
class RamFreeResult:
    before_used_mb: int
    after_used_mb: int
    freed_mb: int
    total_mb: int
    processes_trimmed: int
    note: str = ""


@dataclass(frozen=True)
class SensorSnapshot:
    timestamp: str
    cpu_percent: float
    ram_used_mb: int
    ram_total_mb: int
    ram_percent: float
    gpu_name: str = ""
    gpu_temp_c: int | None = None
    gpu_util_percent: int | None = None
    gpu_vram_used_mb: int | None = None
    gpu_vram_total_mb: int | None = None
    gpu_power_w: float | None = None
    cpu_temp_c: float | None = None
    warning: str = ""


@dataclass(frozen=True)
class DiskUsageAlert:
    drive: str
    total_gb: float
    free_gb: float
    used_percent: float


def check_disk_usage_alerts(
    threshold_percent: float = 80.0,
    extra_paths: list[Path] | None = None,
) -> list[DiskUsageAlert]:
    """Return fixed drives/mounts whose disk usage meets or exceeds threshold_percent.

    Strictly skips K: on Windows (active EFI System Partition on VICTUS hosts).
    """
    thr = max(1.0, min(99.9, float(threshold_percent)))
    alerts: list[DiskUsageAlert] = []
    seen_roots: set[str] = set()

    if sys.platform == "win32":
        DRIVE_FIXED = 3
        get_drive_type = ctypes.windll.kernel32.GetDriveTypeW
        for code in range(ord("A"), ord("Z") + 1):
            letter = chr(code)
            if letter == "K":
                # Never alert on or propose cleanup/TRIM for active EFI System Partition K:
                continue
            root = f"{letter}:\\"
            try:
                if get_drive_type(root) != DRIVE_FIXED:
                    continue
                usage = shutil.disk_usage(root)
            except OSError:
                continue
            if usage.total <= 0:
                continue
            used_pct = round(((usage.total - usage.free) / usage.total) * 100.0, 1)
            if used_pct >= thr:
                alerts.append(
                    DiskUsageAlert(
                        drive=f"{letter}:",
                        total_gb=round(usage.total / (1024**3), 1),
                        free_gb=round(usage.free / (1024**3), 1),
                        used_percent=used_pct,
                    )
                )
    else:
        candidates = [Path("/"), Path.home(), *(extra_paths or [])]
        for p in candidates:
            if not p.exists():
                continue
            try:
                st = os.stat(p)
                dev_key = str(st.st_dev)
                if dev_key in seen_roots:
                    continue
                seen_roots.add(dev_key)
                usage = shutil.disk_usage(p)
            except OSError:
                continue
            if usage.total <= 0:
                continue
            used_pct = round(((usage.total - usage.free) / usage.total) * 100.0, 1)
            if used_pct >= thr:
                label = str(p)
                alerts.append(
                    DiskUsageAlert(
                        drive=label,
                        total_gb=round(usage.total / (1024**3), 1),
                        free_gb=round(usage.free / (1024**3), 1),
                        used_percent=used_pct,
                    )
                )

    alerts.sort(key=lambda a: a.used_percent, reverse=True)
    return alerts


# ── Hardening: URL Scheme Validation ────────────────────────────────────────

def safe_open_url(url: str) -> bool:
    """Open URL only if scheme is strictly https, http, or steam."""
    raw = (url or "").strip()
    if not raw:
        return False
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() not in _SAFE_URL_SCHEMES:
        emit("WARN", f"Blocked unsafe URL scheme in safe_open_url: {parsed.scheme!r}")
        return False
    if parsed.scheme.lower() in ("http", "https") and not parsed.hostname:
        return False
    try:
        return bool(webbrowser.open(raw))
    except Exception as exc:
        emit("WARN", f"Failed to open URL {raw!r}: {exc}")
        return False


# ── Async Worker Pool (PyQt6 QThreadPool) ───────────────────────────────────

def run_async(
    fn: Callable[[], Any],
    on_done: Callable[[Any], None] | None = None,
    on_err: Callable[[Exception], None] | None = None,
) -> Any:
    """Execute fn on the global QThreadPool without blocking the Qt UI thread."""
    from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal

    class _Signals(QObject):
        done = pyqtSignal(object)
        err = pyqtSignal(object)

    class _AsyncWorker(QRunnable):
        def __init__(self) -> None:
            super().__init__()
            self.signals = _Signals()
            self.setAutoDelete(False)

        def run(self) -> None:
            try:
                res = fn()
            except Exception as exc:
                self.signals.err.emit(exc)
            else:
                self.signals.done.emit(res)

    worker = _AsyncWorker()

    def _cleanup() -> None:
        with _ACTIVE_WORKERS_LOCK:
            _ACTIVE_WORKERS.discard(worker)

    def _handle_done(res: Any) -> None:
        try:
            if on_done is not None:
                on_done(res)
        except RuntimeError:
            # Widget already deleted while task was running
            pass
        finally:
            _cleanup()

    def _handle_err(exc: Exception) -> None:
        try:
            if on_err is not None:
                on_err(exc)
        except RuntimeError:
            pass
        finally:
            _cleanup()

    worker.signals.done.connect(_handle_done)
    worker.signals.err.connect(_handle_err)
    with _ACTIVE_WORKERS_LOCK:
        _ACTIVE_WORKERS.add(worker)
    QThreadPool.globalInstance().start(worker)
    return worker


# ── Auto-Startup (Windows Registry / Linux XDG autostart) ───────────────────

def _launch_command_parts() -> list[str]:
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable).resolve()), "--minimized"]
    main_py = Path(__file__).resolve().parent.parent / "main.py"
    exe = Path(sys.executable).resolve()
    if sys.platform == "win32":
        pyw = exe.with_name("pythonw.exe")
        if pyw.is_file():
            exe = pyw
    return [str(exe), str(main_py), "--minimized"]


def _linux_autostart_path() -> Path:
    xdg = os.getenv("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "autostart" / _AUTOSTART_DESKTOP_NAME


def is_autostart_enabled() -> bool:
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _AUTOSTART_REG_KEY) as k:
                val, _ = winreg.QueryValueEx(k, _AUTOSTART_VALUE_NAME)
                return bool(str(val).strip())
        except OSError:
            return False
    return _linux_autostart_path().is_file()


def set_autostart(enabled: bool) -> Path | str:
    """Enable or disable OS login auto-startup (launches with --minimized)."""
    if sys.platform == "win32":
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _AUTOSTART_REG_KEY, 0, winreg.KEY_SET_VALUE
        ) as k:
            if enabled:
                cmd = subprocess.list2cmdline(_launch_command_parts())
                winreg.SetValueEx(k, _AUTOSTART_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                emit("INFO", f"Enabled Windows auto-startup: {cmd}")
                return cmd
            try:
                winreg.DeleteValue(k, _AUTOSTART_VALUE_NAME)
            except FileNotFoundError:
                pass
            emit("INFO", "Disabled Windows auto-startup.")
            return ""

    desktop = _linux_autostart_path()
    if enabled:
        parts = _launch_command_parts()
        exec_line = " ".join(f'"{p}"' if " " in p else p for p in parts)
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=OwlManager76\n"
            "Comment=Fallout 76 Mod Manager & Floating Chat\n"
            f"Exec={exec_line}\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n"
        )
        desktop.parent.mkdir(parents=True, exist_ok=True)
        desktop.write_text(content, encoding="utf-8", newline="\n")
        emit("INFO", f"Enabled Linux auto-startup: {desktop}")
    else:
        desktop.unlink(missing_ok=True)
        emit("INFO", "Disabled Linux auto-startup.")
    return desktop


# ── Elevation Helpers ───────────────────────────────────────────────────────

def is_process_elevated() -> bool:
    if sys.platform == "win32":
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


def relaunch_as_admin(extra_args: list[str] | None = None) -> bool:
    """Attempt UAC elevation relaunch on Windows (ShellExecuteW + COM fallback)."""
    if sys.platform != "win32":
        return False
    args = list(sys.argv[1:])
    for arg in extra_args or ():
        if arg not in args:
            args.append(arg)
    if getattr(sys, "frozen", False):
        exe = str(Path(sys.executable).resolve())
        params = subprocess.list2cmdline(args)
        cwd = str(Path(sys.executable).resolve().parent)
    else:
        main_py = Path(__file__).resolve().parent.parent / "main.py"
        exe = str(Path(sys.executable).resolve())
        params = subprocess.list2cmdline([str(main_py), *args])
        cwd = str(main_py.parent)

    try:
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, cwd, 1)
        if rc > 32:
            emit("INFO", "Launched elevated OwlManager76 instance via ShellExecuteW.")
            return True
        if rc in (5, 1223):
            emit("WARN", f"Elevation cancelled or denied (ShellExecuteW rc={rc}).")
            return False
    except Exception as exc:
        emit("WARN", f"ShellExecuteW elevation failed ({exc}); trying COM fallback.")

    try:
        ps_cmd = (
            "(New-Object -ComObject Shell.Application).ShellExecute("
            f"'{exe.replace(chr(39), chr(39)*2)}', "
            f"'{params.replace(chr(39), chr(39)*2)}', "
            f"'{cwd.replace(chr(39), chr(39)*2)}', 'runas', 1)"
        )
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        emit("INFO", "Requested elevated relaunch via COM ShellExecute.")
        return True
    except Exception as exc:
        emit("WARN", f"COM elevation fallback failed: {exc}")
        return False


# ── Memory Reading & RAM Cleaner ────────────────────────────────────────────

def _win_memory_status() -> tuple[int, int, float]:
    class _MEMSTATUS(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_uint32),
            ("dwMemoryLoad", ctypes.c_uint32),
            ("ullTotalPhys", ctypes.c_uint64),
            ("ullAvailPhys", ctypes.c_uint64),
            ("ullTotalPageFile", ctypes.c_uint64),
            ("ullAvailPageFile", ctypes.c_uint64),
            ("ullTotalVirtual", ctypes.c_uint64),
            ("ullAvailVirtual", ctypes.c_uint64),
            ("ullAvailExtendedVirtual", ctypes.c_uint64),
        ]

    ms = _MEMSTATUS()
    ms.dwLength = ctypes.sizeof(_MEMSTATUS)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
        return (0, 0, 0.0)
    total_mb = int(ms.ullTotalPhys // (1024 * 1024))
    avail_mb = int(ms.ullAvailPhys // (1024 * 1024))
    used_mb = max(0, total_mb - avail_mb)
    return (used_mb, total_mb, float(ms.dwMemoryLoad))


def _linux_memory_status() -> tuple[int, int, float]:
    try:
        text = Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return (0, 0, 0.0)
    m_tot = re.search(r"^MemTotal:\s*(\d+)\s*kB", text, flags=re.MULTILINE)
    m_avl = re.search(r"^MemAvailable:\s*(\d+)\s*kB", text, flags=re.MULTILINE)
    if not m_tot:
        return (0, 0, 0.0)
    total_mb = int(m_tot.group(1)) // 1024
    avail_mb = (int(m_avl.group(1)) // 1024) if m_avl else 0
    used_mb = max(0, total_mb - avail_mb)
    pct = round(used_mb * 100.0 / total_mb, 1) if total_mb > 0 else 0.0
    return (used_mb, total_mb, pct)


def _read_memory_status() -> tuple[int, int, float]:
    if sys.platform == "win32":
        return _win_memory_status()
    return _linux_memory_status()


def free_ram() -> RamFreeResult:
    """Safely trim accessible working sets on Windows or collect Python garbage on Linux."""
    before_used, total_mb, _ = _read_memory_status()
    gc.collect()
    trimmed = 0
    note = ""

    if sys.platform == "win32":
        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        PROCESS_SET_QUOTA = 0x0100
        TH32CS_SNAPPROCESS = 0x00000002

        class _PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", ctypes.c_uint32),
                ("cntUsage", ctypes.c_uint32),
                ("th32ProcessID", ctypes.c_uint32),
                ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", ctypes.c_uint32),
                ("cntThreads", ctypes.c_uint32),
                ("th32ParentProcessID", ctypes.c_uint32),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", ctypes.c_uint32),
                ("szExeFile", ctypes.c_wchar * 260),
            ]

        snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap and snap != ctypes.c_void_p(-1).value:
            try:
                pe = _PROCESSENTRY32W()
                pe.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
                ok = kernel32.Process32FirstW(snap, ctypes.byref(pe))
                while ok:
                    pid = pe.th32ProcessID
                    if pid > 4:
                        h = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                        if h:
                            try:
                                if psapi.EmptyWorkingSet(h):
                                    trimmed += 1
                                else:
                                    kernel32.SetProcessWorkingSetSize(h, ctypes.c_size_t(-1), ctypes.c_size_t(-1))
                            except Exception:
                                pass
                            finally:
                                kernel32.CloseHandle(h)
                    ok = kernel32.Process32NextW(snap, ctypes.byref(pe))
            finally:
                kernel32.CloseHandle(snap)
        note = f"Trimmed {trimmed} accessible process working set(s)."
    else:
        note = (
            "Python garbage collected (non-root). To drop Linux kernel page caches manually: "
            "sync && echo 3 | sudo tee /proc/sys/vm/drop_caches"
        )

    after_used, _, _ = _read_memory_status()
    freed = max(0, before_used - after_used)
    emit("OK", f"RAM cleanup: before={before_used}MB after={after_used}MB freed={freed}MB trimmed={trimmed}")
    return RamFreeResult(
        before_used_mb=before_used,
        after_used_mb=after_used,
        freed_mb=freed,
        total_mb=total_mb,
        processes_trimmed=trimmed,
        note=note,
    )


# ── Live System Sensors ─────────────────────────────────────────────────────

def _read_cpu_percent() -> float:
    global _LAST_CPU_TIMES
    if sys.platform == "win32":
        class _FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]

        idle_ft, kernel_ft, user_ft = _FILETIME(), _FILETIME(), _FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle_ft), ctypes.byref(kernel_ft), ctypes.byref(user_ft)
        ):
            return 0.0

        def _val(ft: _FILETIME) -> int:
            return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

        idle = _val(idle_ft)
        total = _val(kernel_ft) + _val(user_ft)
    else:
        try:
            line = Path("/proc/stat").read_text(encoding="utf-8", errors="replace").splitlines()[0]
            nums = [int(x) for x in line.split()[1:]]
            idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
            total = sum(nums)
        except Exception:
            return 0.0

    prev = _LAST_CPU_TIMES
    _LAST_CPU_TIMES = (idle, total)
    if prev is None:
        return 0.0
    d_idle = idle - prev[0]
    d_total = total - prev[1]
    if d_total <= 0:
        return 0.0
    return round(max(0.0, min(100.0, (1.0 - (d_idle / d_total)) * 100.0)), 1)


def _probe_nvidia_gpu() -> tuple[str, int | None, int | None, int | None, int | None, float | None]:
    try:
        kwargs: dict[str, Any] = {"capture_output": True, "text": True, "timeout": 1.5}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw",
                "--format=csv,noheader,nounits",
            ],
            **kwargs,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return ("", None, None, None, None, None)
        line = proc.stdout.strip().splitlines()[0]
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 6:
            return ("", None, None, None, None, None)

        def _to_int(s: str) -> int | None:
            try:
                return int(float(s))
            except ValueError:
                return None

        def _to_float(s: str) -> float | None:
            try:
                return round(float(s), 1)
            except ValueError:
                return None

        return (parts[0], _to_int(parts[1]), _to_int(parts[2]), _to_int(parts[3]), _to_int(parts[4]), _to_float(parts[5]))
    except Exception:
        return ("", None, None, None, None, None)


def _probe_linux_cpu_temp() -> float | None:
    if not sys.platform.startswith("linux"):
        return None
    hwmon = Path("/sys/class/hwmon")
    if not hwmon.is_dir():
        return None
    for chip in sorted(hwmon.glob("hwmon*")):
        try:
            name = (chip / "name").read_text(encoding="utf-8", errors="replace").strip().lower()
        except OSError:
            continue
        if any(k in name for k in ("k10temp", "coretemp", "zenpower", "cpu_thermal")):
            for tfile in sorted(chip.glob("temp*_input")):
                try:
                    mc = int(tfile.read_text(encoding="utf-8").strip())
                    if 0 < mc < 150000:
                        return round(mc / 1000.0, 1)
                except (OSError, ValueError):
                    continue
    return None


def probe_system_sensors() -> SensorSnapshot:
    """Collect a fast (<300ms typical) snapshot of CPU, RAM, GPU, and thermal warnings."""
    ram_used, ram_total, ram_pct = _read_memory_status()
    cpu_pct = _read_cpu_percent()
    g_name, g_temp, g_util, g_vused, g_vtot, g_pow = _probe_nvidia_gpu()
    cpu_temp = _probe_linux_cpu_temp()

    warns: list[str] = []
    if g_temp is not None and g_temp >= 85:
        warns.append(f"GPU {g_temp}°C")
    if cpu_temp is not None and cpu_temp >= 90:
        warns.append(f"CPU {cpu_temp:.0f}°C")
    if ram_pct >= 92:
        warns.append(f"RAM {ram_pct:.0f}%")

    return SensorSnapshot(
        timestamp=_dt.datetime.now().strftime("%H:%M:%S"),
        cpu_percent=cpu_pct,
        ram_used_mb=ram_used,
        ram_total_mb=ram_total,
        ram_percent=ram_pct,
        gpu_name=g_name,
        gpu_temp_c=g_temp,
        gpu_util_percent=g_util,
        gpu_vram_used_mb=g_vused,
        gpu_vram_total_mb=g_vtot,
        gpu_power_w=g_pow,
        cpu_temp_c=cpu_temp,
        warning=", ".join(warns),
    )


def format_sensor_line(snap: SensorSnapshot) -> str:
    """Format a compact status-bar/log sensor line."""
    parts = [f"CPU {snap.cpu_percent:.0f}%"]
    if snap.cpu_temp_c is not None:
        parts.append(f"{snap.cpu_temp_c:.0f}°C")
    if snap.ram_total_mb > 0:
        parts.append(f"RAM {snap.ram_used_mb / 1024:.1f}/{snap.ram_total_mb / 1024:.1f}G ({snap.ram_percent:.0f}%)")
    if snap.gpu_temp_c is not None:
        gpu_s = f"GPU {snap.gpu_temp_c}°C"
        if snap.gpu_util_percent is not None:
            gpu_s += f" {snap.gpu_util_percent}%"
        if snap.gpu_power_w is not None:
            gpu_s += f" {snap.gpu_power_w:.0f}W"
        parts.append(gpu_s)
    line = "  |  ".join(parts)
    if snap.warning:
        line += f"  [WARN: {snap.warning}]"
    return line
