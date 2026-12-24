"""Build the packaged Windows app and let it update itself, the way a user would.

    python scripts/verify_windows_update.py --work-dir D:/owl_update [--live]

Builds the app twice (an old and a new version), serves the new one with update_server.py, then
presses the real buttons: update from the Updates window, roll back, and update from the reminder
shown at startup. --live also updates from https://f76.online. Needs Windows, PyInstaller and pywinauto.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OLD, NEW = "4.1.9", "9.0.0"
PORT = 25599
LOCAL = f"http://127.0.0.1:{PORT}"


def build(work: Path, ver: str) -> Path:
    """Build one version from a copy of the repository. Return the release folder."""
    src, out = work / f"src_{ver}", work / f"release_{ver}"
    if not out.is_dir():
        shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns(".git", "dist_release", "__pycache__"))
        init = src / "owlmanager76" / "__init__.py"
        text, n = re.subn(r'__version__ = "[^"]+"', f'__version__ = "{ver}"', init.read_text(encoding="utf-8"))
        assert n == 1, "version line not found"
        init.write_text(text, encoding="utf-8")
        out.mkdir()
        code = (
            "import sys; from pathlib import Path; sys.path.insert(0, 'scripts'); import build_release as b;"
            f"o = Path(sys.argv[1]); b.build_source_zip(o, '{ver}'); b.build_windows_zip(o, '{ver}', None)"
        )
        subprocess.run([sys.executable, "-c", code, str(out)], cwd=src, check=True)
    return out


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Install:
    """One installed copy, laid out like the installer does: the data folder is the program folder."""

    def __init__(self, base: Path, release: Path, endpoint: str, *, auto_check: bool) -> None:
        from pywinauto import Desktop

        self._desktop = Desktop
        self.base = base
        self.app = base / "OwlManager76"
        self.exe = self.app / "OwlManager76.exe"
        base.mkdir(parents=True)
        with zipfile.ZipFile(release / f"OwlManager76-{OLD}-windows-x64.zip") as zf:
            zf.extractall(base)
        self.data = self.app
        config = self.data / "config" / "config.json"
        config.parent.mkdir()
        config.write_text(json.dumps({
            "ui_mode": "easy", "language": "en", "language_asked": True, "update_consent_asked": True,
            "auto_check_updates": auto_check, "auto_check_mod_updates": True, "update_endpoints": [endpoint],
        }), encoding="utf-8")
        self.mine = self.data / "load_orders" / "mine.json"
        self.mine.parent.mkdir()
        self.mine.write_text("mine", encoding="utf-8")
        self.env = {**os.environ, "OWLMANAGER_HOME": str(self.data), "OWLMANAGER_ALLOW_INSECURE_HTTP": "1"}

    def start(self) -> None:
        subprocess.Popen([str(self.exe)], env=self.env, cwd=str(self.app))

    def pids(self) -> list[int]:
        out = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command",
             "Get-Process OwlManager76 -ErrorAction SilentlyContinue | Where-Object Path -eq $env:EXE | ForEach-Object Id"],
            env={**os.environ, "EXE": str(self.exe)}, capture_output=True, text=True,
        ).stdout
        return [int(x) for x in out.split()]

    def press(self, pattern: str, timeout: float = 60, kind: str = "Button") -> None:
        """Press the button or tab whose text matches, in whichever window of the app has it."""
        deadline = time.monotonic() + timeout
        seen: set[str] = set()
        while time.monotonic() < deadline:
            for pid in self.pids():
                try:
                    windows = self._desktop(backend="uia").windows(process=pid)
                    for window in windows:
                        for button in window.descendants(control_type=kind):
                            name = button.window_text().strip()
                            seen.add(name)
                            if re.fullmatch(pattern, name) and button.is_enabled() and button.is_visible():
                                print(f"  press {name!r} in {window.window_text()!r}", flush=True)
                                button.invoke() if kind == "Button" else button.select()
                                return
                except Exception as exc:  # a window closed while it was being read
                    seen.add(f"<{type(exc).__name__}: {exc}>")
            time.sleep(0.5)
        raise AssertionError(f"no button {pattern!r}; saw {sorted(seen)}")

    def log(self) -> str:
        return "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in (self.data / "logs").glob("*.log*"))

    def starts(self, ver: str) -> int:
        return self.log().count(f"Session Diagnostics | OwlManager76 v{ver} ")

    def wait_for_start(self, ver: str, count: int, old_pids: list[int], timeout: float = 150) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            pids = self.pids()
            if self.starts(ver) >= count and len(pids) == 1 and pids[0] not in old_pids:
                return
            time.sleep(1)
        helper_log = self.data / "cache" / "updates" / "apply_update.log"
        raise AssertionError(
            f"v{ver} did not start (start {count}). Running: {self.pids()}, before: {old_pids}. Helper log: "
            + (helper_log.read_text("utf-8-sig") if helper_log.is_file() else "none")
        )

    def close(self) -> None:
        subprocess.run(["taskkill", "/F", "/IM", "OwlManager76.exe"], capture_output=True)
        time.sleep(1)


def check(name: str, ok: bool) -> None:
    print(f"  {'PASS' if ok else 'FAIL'}: {name}", flush=True)
    assert ok, name


def expected_exe(release: Path, ver: str) -> str:
    with zipfile.ZipFile(release / f"OwlManager76-{ver}-windows-x64.zip") as zf:
        return hashlib.sha256(zf.read("OwlManager76/OwlManager76.exe")).hexdigest()


def screenshot(path: Path) -> None:
    try:
        from PIL import ImageGrab

        ImageGrab.grab().save(path)
    except Exception as exc:
        print(f"  no screenshot: {exc}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--live", action="store_true", help="also update from https://f76.online")
    args = ap.parse_args()
    work = args.work_dir.resolve()
    work.mkdir(parents=True, exist_ok=True)
    shots = work / "result"
    shutil.rmtree(shots, ignore_errors=True)
    shots.mkdir()
    old, new = build(work, OLD), build(work, NEW)
    server = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "update_server.py"), "--bind", "127.0.0.1", "--ports", str(PORT),
         "--dir", str(new), "--version", NEW, "--zip", f"OwlManager76-{NEW}.zip", "--notes", "Test release"]
    )
    # A folder name with Polish letters and a space, like many Windows user folders.
    installs = work / f"Użytkownik Żółw {int(time.time())}"
    old_exe, new_exe = expected_exe(old, OLD), expected_exe(new, NEW)

    def from_updates_window() -> None:
        inst = Install(installs / "window", old, LOCAL, auto_check=False)
        current.append(inst)
        inst.start()
        inst.press("SETUP|Setup")
        inst.press(r"My mods\.\.\.")
        inst.press("Check")
        pids = inst.pids()
        inst.press("Download & Install")
        inst.press("OK", timeout=180)
        inst.wait_for_start(NEW, 1, pids)
        check("the program file is the new one", sha(inst.exe) == new_exe)
        check("the user's file is still there", inst.mine.read_text(encoding="utf-8") == "mine")

        inst.press("SETUP|Setup")
        inst.press("ADVANCED|Advanced")
        inst.press("SETTINGS|Settings")
        inst.press("Appearance & Updates", kind="TabItem")
        pids = inst.pids()
        inst.press("Rollback.*")
        inst.press("Yes")
        inst.wait_for_start(OLD, 2, pids)
        check("rollback brings the old program file back", sha(inst.exe) == old_exe)
        check("the user's file is still there", inst.mine.read_text(encoding="utf-8") == "mine")

    def from_startup_reminder() -> None:
        inst = Install(installs / "startup", old, LOCAL, auto_check=True)
        current.append(inst)
        inst.start()
        inst.press("View & Install")
        pids = inst.pids()
        inst.press("Download & Install")
        inst.press("OK", timeout=180)
        inst.wait_for_start(NEW, 1, pids)
        check("the program file is the new one", sha(inst.exe) == new_exe)

    def from_live_server() -> None:
        with urllib.request.urlopen(urllib.request.Request(
            "https://f76.online/manifest.json", headers={"User-Agent": "OwlManager76 update test"}
        )) as resp:
            live = json.load(resp)["version"]
        inst = Install(installs / "live", old, "https://f76.online", auto_check=True)
        current.append(inst)
        inst.start()
        inst.press("View & Install")
        pids = inst.pids()
        inst.press("Download & Install")
        inst.press("OK", timeout=300)
        inst.wait_for_start(live, 1, pids)
        check(f"the program file changed to the live {live}", sha(inst.exe) != old_exe)

    current: list[Install] = []
    failed = []
    scenarios = [from_updates_window, from_startup_reminder] + ([from_live_server] if args.live else [])
    try:
        for scenario in scenarios:
            print(f"== {scenario.__name__}", flush=True)
            try:
                scenario()
            except Exception:
                traceback.print_exc()
                failed.append(scenario.__name__)
            screenshot(shots / f"{scenario.__name__}.png")
            if current:
                (shots / f"{scenario.__name__}.log").write_text(current[-1].log(), encoding="utf-8")
                current[-1].close()
    finally:
        server.kill()
    print("FAILED: " + ", ".join(failed) if failed else "WINDOWS UPDATE CHECK PASSED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
