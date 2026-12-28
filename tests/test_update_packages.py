"""The in-app update must install the package that fits this copy of the app."""

from __future__ import annotations

import hashlib
import hmac
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

from owlmanager76 import updater
from owlmanager76.updater import UpdateError, apply_update, canonical_manifest_payload

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
try:
    import update_server
finally:
    sys.path.pop(0)

ENDPOINT = "https://f76.online"
SOURCE_SHA = "a" * 64
WINDOWS_SHA = "b" * 64


def _sign(url: str, sha: str, size: int, secret: str = "s3cret") -> str:
    return hmac.new(secret.encode(), canonical_manifest_payload("9.0.0", "stable", url, sha, size), hashlib.sha256).hexdigest()


def _manifest(**windows_extra: object) -> dict:
    return {
        "version": "9.0.0",
        "channel": "stable",
        "url": "/downloads/src.zip",
        "sha256": SOURCE_SHA,
        "size_bytes": 10,
        "platforms": {
            "source": {"url": "/downloads/src.zip", "sha256": SOURCE_SHA, "size_bytes": 10},
            "windows": {"url": "/downloads/win.zip", "sha256": WINDOWS_SHA, "size_bytes": 20, **windows_extra},
        },
    }


def _frozen(exe: Path | str = "OwlManager76.exe"):
    return mock.patch.multiple(sys, frozen=True, executable=str(exe), create=True)


class ManifestPackageTests(unittest.TestCase):
    def _parse(self, raw: dict, secret: str = "") -> updater.UpdateManifest:
        return updater._parse_manifest_dict(raw, ENDPOINT, sha256_required=True, hmac_secret=secret)

    def test_windows_app_takes_the_windows_package(self) -> None:
        with _frozen():
            m = self._parse(_manifest())
        self.assertEqual((m.url, m.sha256, m.size_bytes), (f"{ENDPOINT}/downloads/win.zip", WINDOWS_SHA, 20))

    def test_source_install_takes_the_source_package(self) -> None:
        m = self._parse(_manifest())
        self.assertEqual((m.url, m.sha256, m.size_bytes), (f"{ENDPOINT}/downloads/src.zip", SOURCE_SHA, 10))

    def test_windows_package_needs_its_own_checksum(self) -> None:
        with _frozen(), self.assertRaises(updater.IntegrityError):
            self._parse(_manifest(sha256=""))

    def test_windows_package_signature_is_checked(self) -> None:
        url = "/downloads/win.zip"  # signed as published
        with _frozen():
            self._parse(_manifest(signature=_sign(url, WINDOWS_SHA, 20)), secret="s3cret")
            with self.assertRaises(updater.IntegrityError):
                self._parse(_manifest(signature=_sign(url, SOURCE_SHA, 20)), secret="s3cret")
            with self.assertRaises(updater.IntegrityError):
                self._parse(_manifest(), secret="s3cret")


class NoticeForOldAppsTests(unittest.TestCase):
    """The Windows app up to 4.2.0 can't update itself, so its update window has to say so."""

    def _changelog(self, query: str) -> str:
        handler = update_server._make_handler(Path(), {"version": "9.0.0", "changelog": "New things."})
        server = http.server.HTTPServer(("127.0.0.1", 0), handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.handle_request)
        thread.start()
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/api/update/manifest.json{query}", timeout=5) as resp:
            manifest = json.load(resp)
        thread.join()
        self.assertEqual(manifest["version"], "9.0.0")
        return manifest["changelog"]

    def test_old_apps_are_told_to_download_by_hand(self) -> None:
        for version in ("3.1.0", "4.2.0", "v4.1.0"):
            with self.subTest(version=version):
                text = self._changelog(f"?channel=stable&current={version}")
                self.assertTrue(text.endswith("New things."))
                # The app shows the first 217 characters before asking to install.
                self.assertIn("https://f76.online/#download", text[:217])
                self.assertIn("https://f76.online/pl/#download", text[:217])

    def test_other_readers_get_the_plain_changelog(self) -> None:
        for query in ("", "?channel=stable&current=4.2.1", "?current=4.10.0", "?current=nonsense"):
            with self.subTest(query=query):
                self.assertEqual(self._changelog(query), "New things.")


class ApplyPackageTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "Zażółć gęślą"
        self.app = self.dir / "app"
        (self.app / "_internal").mkdir(parents=True)
        self.exe = self.app / "OwlManager76.exe"
        self.exe.write_bytes(b"old")
        patcher = mock.patch.object(updater, "UPDATE_CACHE_DIR", self.dir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _zip(self, files: dict[str, bytes]) -> Path:
        path = self.dir / "update.zip"
        with zipfile.ZipFile(path, "w") as zf:
            for name, data in files.items():
                zf.writestr(name, data)
        return path

    def _apply(self, package: Path) -> updater.ApplyResult:
        return apply_update(package, self.app, "9.0.0", "4.2.0", stage_dir=self.dir / "stage", backup_dir=self.dir / "bak")

    def test_windows_app_refuses_a_source_package(self) -> None:
        package = self._zip({"OwlManager76-9.0.0/main.py": b"", "OwlManager76-9.0.0/owlmanager76/x.py": b""})
        with _frozen(self.exe), self.assertRaises(UpdateError):
            self._apply(package)
        self.assertEqual(sorted(p.name for p in self.app.iterdir()), ["OwlManager76.exe", "_internal"])

    def test_source_install_refuses_a_windows_package(self) -> None:
        package = self._zip({"OwlManager76/OwlManager76.exe": b"new", "OwlManager76/_internal/a.dll": b"new"})
        with self.assertRaises(UpdateError):
            self._apply(package)
        self.assertEqual(self.exe.read_bytes(), b"old")

    def test_source_install_still_updates_in_place(self) -> None:
        self._apply(self._zip({"OwlManager76-9.0.0/main.py": b"new", "OwlManager76-9.0.0/owlmanager76/x.py": b"new"}))
        self.assertEqual((self.app / "main.py").read_bytes(), b"new")

    def test_windows_backup_holds_the_program_and_not_user_files(self) -> None:
        # The installer's folder is also where the app keeps its own data.
        (self.app / "cache").mkdir()
        (self.app / "cache" / "big.zip").write_bytes(b"user")
        (self.app / "load_orders").mkdir()
        (self.app / "load_orders" / "mine.json").write_bytes(b"user")
        (self.app / "_internal" / "a.dll").write_bytes(b"old")
        with _frozen(self.exe):
            backup = updater.create_app_backup(self.app, "4.2.0", backup_dir=self.dir / "bak")
        with zipfile.ZipFile(backup) as zf:
            self.assertEqual(sorted(n.replace("\\", "/") for n in zf.namelist()), ["OwlManager76.exe", "_internal/a.dll"])

    def test_backup_handles_pre_1980_file_timestamps(self) -> None:
        dll = self.app / "_internal" / "a.dll"
        dll.write_bytes(b"old-dll")
        main_py = self.app / "main.py"
        main_py.write_bytes(b"old-main")
        os.utime(self.exe, (0, 0))
        os.utime(dll, (0, 0))
        os.utime(main_py, (0, 0))

        with _frozen(self.exe):
            win_backup = updater.create_app_backup(self.app, "4.2.0", backup_dir=self.dir / "bak_win")
        with zipfile.ZipFile(win_backup) as zf:
            infos = zf.infolist()
            self.assertEqual(sorted(i.filename.replace("\\", "/") for i in infos), ["OwlManager76.exe", "_internal/a.dll"])
            for info in infos:
                self.assertGreaterEqual(info.date_time, (1980, 1, 1, 0, 0, 0))

        src_pkg = self._zip({"OwlManager76-9.0.0/main.py": b"new-main", "OwlManager76-9.0.0/owlmanager76/x.py": b"new"})
        res = apply_update(src_pkg, self.app, "9.0.0", "4.2.0", stage_dir=self.dir / "stage_ts", backup_dir=self.dir / "bak_src")
        self.assertIsNotNone(res.backup_path)
        with zipfile.ZipFile(res.backup_path) as zf:
            for info in zf.infolist():
                self.assertGreaterEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
        self.assertEqual(main_py.read_bytes(), b"new-main")

    def test_linux_tarball_has_valid_mtimes_and_scripts_use_touch_extract(self) -> None:
        import tarfile

        root = Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root / "scripts"))
        try:
            import build_release
        finally:
            sys.path.pop(0)

        out = self.dir / "lin_out"
        out.mkdir()
        tgz = build_release.build_linux_tarball(out, "10.4.0")
        with tarfile.open(tgz, "r:gz") as tf:
            members = tf.getmembers()
            self.assertGreater(len(members), 0)
            for m in members:
                self.assertGreaterEqual(m.mtime, 315532800, f"{m.name} has pre-1980 mtime {m.mtime}")

        self.assertIn("tar -xzmf", (root / "scripts" / "linux_sfx_stub.sh").read_text(encoding="utf-8"))
        self.assertIn("tar -xzmf", (root / "site" / "install.sh").read_text(encoding="utf-8"))

    def _build_exe(self, name: str, body: str) -> bytes:
        out = self.dir / name
        src = self.dir / f"{name}.cs"
        src.write_text("class P { static void Main() { %s } }" % body, encoding="utf-8-sig")
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command",
             "Add-Type -Path $env:SRC -OutputAssembly $env:OUT -OutputType ConsoleApplication"],
            env={**os.environ, "SRC": str(src), "OUT": str(out)}, check=True,
        )
        return out.read_bytes()

    def _run_and_replace(self, prepare) -> tuple[bytes, bytes]:
        """Run a program as the app, let prepare() write the helper, and wait for the new program."""
        started = self.dir / "started.txt"
        old = self._build_exe("old.exe", "System.Threading.Thread.Sleep(4000);")
        new = self._build_exe("new.exe", 'System.IO.File.WriteAllText(@"%s", "new");' % started)
        self.exe.write_bytes(old)
        running = subprocess.Popen([str(self.exe)])
        self.addCleanup(running.wait)
        with _frozen(self.exe), mock.patch.object(updater.os, "getpid", return_value=running.pid):
            helper = prepare(new)
        self.assertEqual(self.exe.read_bytes(), old)
        updater.launch_detached_helper(helper)
        deadline = time.monotonic() + 60
        while not started.is_file() and time.monotonic() < deadline:
            time.sleep(0.25)
        log = self.dir / "apply_update.log"
        self.assertTrue(started.is_file(), log.read_text("utf-8-sig") if log.is_file() else "the new program was not started")
        return self.exe.read_bytes(), new

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_windows_update_replaces_the_running_exe_and_restarts_it(self) -> None:
        def prepare(new: bytes) -> Path:
            package = self._zip({"OwlManager76/OwlManager76.exe": new, "OwlManager76/_internal/a.dll": b"new"})
            return self._apply(package).helper_script

        installed, new = self._run_and_replace(prepare)
        self.assertEqual(installed, new)
        self.assertEqual((self.app / "_internal" / "a.dll").read_bytes(), b"new")

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_windows_rollback_replaces_the_running_exe_and_keeps_user_files(self) -> None:
        (self.app / "mine.json").write_bytes(b"now")

        def prepare(previous: bytes) -> Path:
            backup = self._zip({"OwlManager76.exe": previous, "_internal/a.dll": b"previous", "mine.json": b"then"})
            return updater.prepare_windows_rollback(backup, self.app, stage_dir=self.dir / "stage")

        installed, previous = self._run_and_replace(prepare)
        self.assertEqual(installed, previous)
        self.assertEqual((self.app / "_internal" / "a.dll").read_bytes(), b"previous")
        self.assertEqual((self.app / "mine.json").read_bytes(), b"now")


if __name__ == "__main__":
    unittest.main()
