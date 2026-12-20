"""Tests for OwlManager76 packaging: Windows Inno Setup installer, Linux .run header LF hygiene, and update_server."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from owlmanager76 import __version__

ROOT = Path(__file__).resolve().parent.parent
RELEASE_DIR = Path(os.environ.get("OWLMANAGER_RELEASE_DIR", str(ROOT / "dist_release")))
WIN_SFX = RELEASE_DIR / f"OwlManager76-{__version__}-windows-installer.exe"
LIN_RUN = RELEASE_DIR / f"OwlManager76-{__version__}-linux.run"


class TestPackagingScriptsAndServer(unittest.TestCase):
    def test_shell_scripts_use_lf_line_endings(self) -> None:
        for rel in ("launch_linux.sh", "scripts/linux_sfx_stub.sh", "site/install.sh"):
            raw = (ROOT / rel).read_bytes()
            self.assertNotIn(b"\r\n", raw, f"CRLF detected in {rel}")
            self.assertNotIn(b"\r", raw, f"CR detected in {rel}")
            self.assertTrue(raw.startswith(b"#!/usr/bin/env bash\n"), f"Bad shebang in {rel}")

    @unittest.skipUnless(LIN_RUN.is_file(), "Built linux.run artifact not present")
    def test_linux_run_header_is_lf_and_has_sentinel(self) -> None:
        raw = LIN_RUN.read_bytes()
        marker = b"\n__OWLMANAGER76_ARCHIVE__\n"
        idx = raw.find(marker)
        self.assertGreater(idx, 0, "Archive sentinel missing in .run bundle")
        header = raw[: idx + len(marker)]
        self.assertNotIn(b"\r", header, "CR found in .run header")
        # gzip magic right after sentinel
        payload_start = idx + len(marker)
        self.assertEqual(raw[payload_start : payload_start + 2], b"\x1f\x8b", "Payload after sentinel is not gzip")

    def test_update_server_discovers_all_platforms_and_mime_types(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import update_server  # type: ignore
        finally:
            sys.path.remove(str(ROOT / "scripts"))

        with tempfile.TemporaryDirectory() as tmp:
            rdir = Path(tmp)
            names = [
                "OwlManager76-3.1.0.zip",
                "OwlManager76-3.1.0-windows-x64.zip",
                "OwlManager76-3.1.0-windows-installer.exe",
                "OwlManager76-3.1.0-linux.tar.gz",
                "OwlManager76-3.1.0-linux.run",
            ]
            for n in names:
                (rdir / n).write_bytes(f"dummy:{n}".encode("utf-8"))

            # Verify handler MIME detection logic via source inspection + manifest assembly
            manifest_src = (ROOT / "scripts" / "update_server.py").read_text(encoding="utf-8")
            self.assertIn('platforms["windows_sfx"]', manifest_src)
            self.assertIn('platforms["linux_run"]', manifest_src)
            self.assertIn("application/vnd.microsoft.portable-executable", manifest_src)
            self.assertIn("application/x-sh", manifest_src)
            self.assertIn("application/gzip", manifest_src)

            # Live HTTP test of _make_handler for /downloads/ MIME types
            import http.server
            import threading
            import urllib.request

            manifest = {"version": "3.1.0", "platforms": {}}
            handler_cls = update_server._make_handler(rdir, manifest)
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                expected_mimes = {
                    "OwlManager76-3.1.0-windows-installer.exe": "application/vnd.microsoft.portable-executable",
                    "OwlManager76-3.1.0-windows-x64.zip": "application/zip",
                    "OwlManager76-3.1.0-linux.run": "application/x-sh",
                    "OwlManager76-3.1.0-linux.tar.gz": "application/gzip",
                }
                for fname, mime in expected_mimes.items():
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/downloads/{fname}", timeout=5) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertEqual(resp.headers.get("Content-Type"), mime, fname)
                        self.assertEqual(resp.read(), f"dummy:{fname}".encode("utf-8"))
            finally:
                srv.shutdown()
                srv.server_close()


@unittest.skipUnless(sys.platform == "win32" and WIN_SFX.is_file(), "Windows Inno Setup artifact not present")
class TestWindowsInnoInstaller(unittest.TestCase):
    def test_inno_installer_pe_and_no_custom_dropper_artifacts(self) -> None:
        raw = WIN_SFX.read_bytes()
        self.assertTrue(raw.startswith(b"MZ"), "Installer missing MZ PE header")
        self.assertIn(b"Inno Setup", raw, "Installer missing Inno Setup signature string")
        self.assertNotIn(b"OWLSFX01", raw, "Legacy custom SFX magic should not be present")
        self.assertNotIn(b"WScript.Shell", raw, "Legacy WScript.Shell COM call should not be present")

    def test_silent_portable_install_and_zero_uninstaller(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "owl_app"
            res = subprocess.run(
                [
                    str(WIN_SFX),
                    "/VERYSILENT",
                    "/SUPPRESSMSGBOXES",
                    "/NORESTART",
                    f"/DIR={dest}",
                    "/PORTABLE",
                    "/NOICONS",
                ],
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertEqual(res.returncode, 0, f"stderr={res.stderr} stdout={res.stdout}")
            self.assertTrue((dest / "OwlManager76.exe").is_file())
            self.assertTrue((dest / "_internal").is_dir())
            self.assertTrue((dest / ".portable").is_file())
            self.assertFalse((dest / "unins000.exe").exists(), "Portable install must not write unins000.exe")


if __name__ == "__main__":
    unittest.main()
