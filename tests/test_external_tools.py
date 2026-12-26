"""Tests for managed companion tools (asset selection, SHA-256 checks, safe extraction, launch, and UI)."""

from __future__ import annotations

import hashlib
import io
import os
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication, QMessageBox

from owlmanager76 import external_tools as et
from owlmanager76 import external_tools_ui as etu
from owlmanager76 import net, qt_gui
from owlmanager76.config import AppConfig


class NowRunner:
    def start(self, work, ok, err=None, progress=None) -> None:
        try:
            result = work(progress) if progress is not None else work()
        except Exception as exc:  # noqa: BLE001
            if err is not None:
                err(exc)
            else:
                raise
        else:
            ok(result)


def _asset(name: str, url: str = "", size: int = 1000, digest: str = "") -> dict:
    item = {
        "name": name,
        "browser_download_url": url or f"https://example.com/dl/{name}",
        "size": size,
    }
    if digest:
        item["digest"] = digest
    return item


def _make_zip_bytes(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel, body in files.items():
            zf.writestr(rel, body)
    return buf.getvalue()


def _make_tar_gz_bytes(files: dict[str, bytes], *, symlink: tuple[str, str] | None = None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for rel, body in files.items():
            info = tarfile.TarInfo(rel)
            info.size = len(body)
            tf.addfile(info, io.BytesIO(body))
        if symlink is not None:
            s_name, s_target = symlink
            s_info = tarfile.TarInfo(s_name)
            s_info.type = tarfile.SYMTYPE
            s_info.linkname = s_target
            tf.addfile(s_info)
    return buf.getvalue()


class AssetSelectionTests(unittest.TestCase):
    def test_rtx_210mhz_fix_win_and_linux_with_sidecar(self) -> None:
        spec = et.get_tool_spec("rtx_210mhz_fix")
        releases = [
            {
                "tag_name": "v3.2.2",
                "name": "v3.2.2",
                "published_at": "2026-12-25T04:07:11Z",
                "prerelease": False,
                "draft": False,
                "assets": [
                    _asset("nv-210mhz-toolkit-v3.2.2-win64.zip", size=291803),
                    _asset("rtx-mobile-210mhz-fix-linux-x86_64.tar.gz", size=89142),
                    _asset("SHA256SUMS-win64.txt", size=101),
                    _asset("SHA256SUMS.txt", size=108),
                ],
            }
        ]
        win_rel = et.select_release_asset(spec, releases, platform="win32")
        self.assertEqual(win_rel.asset_name, "nv-210mhz-toolkit-v3.2.2-win64.zip")
        self.assertEqual(win_rel.checksum_asset_name, "SHA256SUMS-win64.txt")

        lin_rel = et.select_release_asset(spec, releases, platform="linux")
        self.assertEqual(lin_rel.asset_name, "rtx-mobile-210mhz-fix-linux-x86_64.tar.gz")
        self.assertEqual(lin_rel.checksum_asset_name, "SHA256SUMS.txt")

    def test_nvidia_profile_inspector_prerelease_and_linux_unsupported(self) -> None:
        spec = et.get_tool_spec("nvidia_profile_inspector")
        releases = [
            {
                "tag_name": "v3.0.2.3",
                "prerelease": True,
                "draft": False,
                "assets": [_asset("nvidiaProfileInspector.zip")],
            },
            {
                "tag_name": "v3.0.2.1",
                "prerelease": False,
                "draft": False,
                "assets": [_asset("nvidiaProfileInspector.zip")],
            },
        ]
        self.assertEqual(
            et.select_release_asset(spec, releases, platform="win32", include_prereleases=True).version_tag,
            "v3.0.2.3",
        )
        self.assertEqual(
            et.select_release_asset(spec, releases, platform="win32", include_prereleases=False).version_tag,
            "v3.0.2.1",
        )
        with self.assertRaises(et.UnsupportedPlatformError):
            et.select_release_asset(spec, releases, platform="linux")

    def test_nifskope_prefers_qt6_clang_on_windows_and_linuxqt6(self) -> None:
        spec = et.get_tool_spec("nifskope")
        releases = [
            {
                "tag_name": "v2.0.dev11-20251230",
                "prerelease": False,
                "draft": False,
                "assets": [
                    _asset("NifSkope_2_0_2025-12-30-win64qt5_gcc.7z"),
                    _asset("NifSkope_2_0_2025-12-30-win64qt6_gcc.7z"),
                    _asset("NifSkope_2_0_2025-12-30-win64qt6_clang.7z"),
                    _asset("NifSkope_2_0_2025-12-30-linuxqt6_x64.7z"),
                ],
            }
        ]
        self.assertEqual(
            et.select_release_asset(spec, releases, platform="win32").asset_name,
            "NifSkope_2_0_2025-12-30-win64qt6_clang.7z",
        )
        self.assertEqual(
            et.select_release_asset(spec, releases, platform="linux").asset_name,
            "NifSkope_2_0_2025-12-30-linuxqt6_x64.7z",
        )

    def test_jpexs_nightly_vs_stable_and_excludes_cli_lib_macos(self) -> None:
        spec = et.get_tool_spec("jpexs")
        releases = [
            {
                "tag_name": "nightly3776",
                "prerelease": True,
                "draft": False,
                "assets": [
                    _asset("ffdec_26.6.0_nightly3776_macosx.zip"),
                    _asset("ffdec_cli_26.6.0_nightly3776.zip"),
                    _asset("ffdec_lib_26.6.0_nightly3776.zip"),
                    _asset("ffdec_lib_javadoc_26.6.0_nightly3776.zip"),
                    _asset("ffdec_26.6.0_nightly3776.zip"),
                    _asset("ffdec_26.6.0_nightly3776.AppImage"),
                ],
            },
            {
                "tag_name": "version26.6.0",
                "prerelease": False,
                "draft": False,
                "assets": [
                    _asset("ffdec_26.6.0.zip"),
                    _asset("ffdec_26.6.0.AppImage"),
                ],
            },
        ]
        win_nightly = et.select_release_asset(spec, releases, platform="win32", include_prereleases=True)
        self.assertEqual(win_nightly.version_tag, "nightly3776")
        self.assertEqual(win_nightly.asset_name, "ffdec_26.6.0_nightly3776.zip")

        lin_nightly = et.select_release_asset(spec, releases, platform="linux", include_prereleases=True)
        self.assertEqual(lin_nightly.asset_name, "ffdec_26.6.0_nightly3776.AppImage")

        win_stable = et.select_release_asset(spec, releases, platform="win32", include_prereleases=False)
        self.assertEqual(win_stable.version_tag, "version26.6.0")
        self.assertEqual(win_stable.asset_name, "ffdec_26.6.0.zip")

    def test_parse_sha256_sums(self) -> None:
        digest = "a" * 64
        text = f"# comment\n{digest} *nv-210mhz-toolkit-v3.2.2-win64.zip\n"
        self.assertEqual(et.parse_sha256_sums(text, "nv-210mhz-toolkit-v3.2.2-win64.zip"), digest)
        self.assertEqual(et.parse_sha256_sums(text, "other.zip"), "")


class ExtractionAndInstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.tools_dir = self.base / "tools"
        self.state_file = self.tools_dir / "state.json"
        for target, val in (
            ("get_tools_dir", lambda: self.tools_dir),
            ("get_tools_state_file", lambda: self.state_file),
        ):
            p = mock.patch.object(et, target, val)
            p.start()
            self.addCleanup(p.stop)

    def test_zip_slip_blocked(self) -> None:
        bad_zip = self.base / "bad.zip"
        bad_zip.write_bytes(_make_zip_bytes({"../evil.exe": b"boom"}))
        with self.assertRaises(et.ToolError):
            et.extract_tool_archive(bad_zip, self.base / "out")

    def test_tar_traversal_and_symlink_blocked(self) -> None:
        bad_tar = self.base / "bad.tar.gz"
        bad_tar.write_bytes(_make_tar_gz_bytes({"../evil": b"boom"}))
        with self.assertRaises(et.ToolError):
            et.extract_tool_archive(bad_tar, self.base / "out1")

        sym_tar = self.base / "sym.tar.gz"
        sym_tar.write_bytes(_make_tar_gz_bytes({"ok": b"1"}, symlink=("link", "/etc/passwd")))
        with self.assertRaises(et.ToolError):
            et.extract_tool_archive(sym_tar, self.base / "out2")

    def test_install_verifies_sha256_unwraps_single_root_and_updates_state(self) -> None:
        payload = _make_zip_bytes({"toolkit/nv-210mhz-gui.exe": b"MZfake", "toolkit/README.md": b"hi"})
        sha = hashlib.sha256(payload).hexdigest()
        release = et.RemoteReleaseInfo(
            tool_id="rtx_210mhz_fix",
            version_tag="v3.2.2",
            release_name="v3.2.2",
            published_at="2026-12-25T04:07:11Z",
            prerelease=False,
            asset_name="nv-210mhz-toolkit-v3.2.2-win64.zip",
            asset_url="https://example.com/toolkit.zip",
            asset_size=len(payload),
            expected_sha256="",
            checksum_url="https://example.com/SHA256SUMS-win64.txt",
            checksum_asset_name="SHA256SUMS-win64.txt",
        )

        class _FakeStream:
            size = len(payload)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def __iter__(self):
                yield payload

        with (
            mock.patch.object(et.ToolSpec, "supports_platform", return_value=True),
            mock.patch.object(et, "find_launch_executable", side_effect=lambda _s, root: root / "nv-210mhz-gui.exe"),
            mock.patch.object(net, "request", return_value=net.Response(200, {}, f"{sha}  {release.asset_name}\n".encode(), release.checksum_url)),
            mock.patch.object(net, "open_stream", return_value=_FakeStream()),
        ):
            entry = et.install_or_update_tool("rtx_210mhz_fix", release=release)

        self.assertEqual(entry.version_tag, "v3.2.2")
        self.assertEqual(entry.sha256, sha)
        self.assertEqual(entry.executable_rel, "nv-210mhz-gui.exe")
        self.assertTrue((self.tools_dir / "rtx_210mhz_fix" / "nv-210mhz-gui.exe").is_file())
        self.assertIn("rtx_210mhz_fix", et.load_tools_state())

        # Check update detects newer release and missing executable
        newer = et.RemoteReleaseInfo(**{**release.__dict__, "version_tag": "v3.3.0"})
        with (
            mock.patch.object(et, "fetch_github_releases", return_value=[{"tag_name": "v3.3.0", "assets": [_asset(release.asset_name)]}]),
            mock.patch.object(et, "select_release_asset", return_value=newer),
        ):
            st = et.check_tool_update("rtx_210mhz_fix")
        self.assertTrue(st.update_available)
        self.assertFalse(st.executable_missing)

        (self.tools_dir / "rtx_210mhz_fix" / "nv-210mhz-gui.exe").unlink()
        with (
            mock.patch.object(et, "fetch_github_releases", return_value=[{"tag_name": "v3.2.2", "assets": [_asset(release.asset_name)]}]),
            mock.patch.object(et, "select_release_asset", return_value=release),
        ):
            st_missing = et.check_tool_update("rtx_210mhz_fix")
        self.assertTrue(st_missing.executable_missing)

        # Uninstall cleans folder & state
        et.uninstall_tool("rtx_210mhz_fix")
        self.assertFalse((self.tools_dir / "rtx_210mhz_fix").exists())
        self.assertNotIn("rtx_210mhz_fix", et.load_tools_state())

    def test_sha256_mismatch_rejected(self) -> None:
        payload = _make_zip_bytes({"nvidiaProfileInspector.exe": b"MZbad"})
        release = et.RemoteReleaseInfo(
            tool_id="nvidia_profile_inspector",
            version_tag="v3.0.2.3",
            release_name="v3.0.2.3",
            published_at="2026-10-13T17:28:05Z",
            prerelease=True,
            asset_name="nvidiaProfileInspector.zip",
            asset_url="https://example.com/npi.zip",
            asset_size=len(payload),
            expected_sha256="0" * 64,
        )

        class _FakeStream:
            size = len(payload)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def __iter__(self):
                yield payload

        with (
            mock.patch.object(et.ToolSpec, "supports_platform", return_value=True),
            mock.patch.object(net, "open_stream", return_value=_FakeStream()),
        ):
            with self.assertRaises(et.ToolIntegrityError):
                et.install_or_update_tool("nvidia_profile_inspector", release=release)
        self.assertFalse((self.tools_dir / "nvidia_profile_inspector").exists())

    def test_launch_tool_elevated_on_windows_and_normal_popen(self) -> None:
        tdir = self.tools_dir / "rtx_210mhz_fix"
        tdir.mkdir(parents=True)
        exe = tdir / "nv-210mhz-gui.exe"
        exe.write_bytes(b"MZ")
        et.save_tools_state(
            {
                "rtx_210mhz_fix": et.InstalledToolState(
                    tool_id="rtx_210mhz_fix",
                    version_tag="v3.2.2",
                    install_dir=str(tdir),
                    executable_rel="nv-210mhz-gui.exe",
                )
            }
        )
        fake_shell = mock.Mock()
        fake_shell.ShellExecuteW.return_value = 42
        with (
            mock.patch.object(et.sys, "platform", "win32"),
            mock.patch.object(et.ctypes, "windll", mock.Mock(shell32=fake_shell), create=True),
        ):
            launched = et.launch_tool("rtx_210mhz_fix")
        self.assertEqual(launched, exe)
        fake_shell.ShellExecuteW.assert_called_once()

        # Non-admin tool uses Popen
        ndir = self.tools_dir / "nifskope"
        ndir.mkdir(parents=True)
        nexe = ndir / "NifSkope.exe"
        nexe.write_bytes(b"MZ")
        st = et.load_tools_state()
        st["nifskope"] = et.InstalledToolState(
            tool_id="nifskope",
            version_tag="v2.0.dev11-20251230",
            install_dir=str(ndir),
            executable_rel="NifSkope.exe",
        )
        et.save_tools_state(st)
        with mock.patch.object(et.subprocess, "Popen") as popen:
            et.launch_tool("nifskope")
        popen.assert_called_once_with([str(nexe)], cwd=str(ndir))


class ExternalToolsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.data = self.base / "Data"
        self.data.mkdir()
        self.custom = self.base / "Fallout76Custom.ini"
        self.custom.write_text("[Display]\nfDefaultWorldFOV=95\n", encoding="utf-8")
        self.cfg = AppConfig(
            ini_path=str(self.custom),
            game_data_dir=str(self.data),
            auto_check_updates=False,
            auto_check_tool_updates=False,
            update_consent_asked=True,
            ui_mode="easy",
        )
        for p in (
            mock.patch.object(et, "load_tools_state", return_value={}),
            mock.patch.object(QMessageBox, "information", mock.Mock()),
        ):
            p.start()
            self.addCleanup(p.stop)
        with (
            mock.patch.object(qt_gui, "load_config", return_value=self.cfg),
            mock.patch.object(qt_gui, "save_config"),
            mock.patch.object(qt_gui.OwlManager76Window, "_run_browse"),
        ):
            self.win = qt_gui.OwlManager76Window(self.app)
        self.win.runner = NowRunner()
        self.page = self.win.tools_page
        self.addCleanup(self._discard, self.win)

    def _discard(self, win: qt_gui.OwlManager76Window) -> None:
        win.close()
        win.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_renders_all_four_tools_without_unsolicited_network(self) -> None:
        with mock.patch.object(et, "check_all_tool_updates") as check_all:
            self.win._select_view("tools")
            check_all.assert_not_called()
        self.assertFalse(self.win._nav_btns["tools"][0].isHidden())
        self.assertEqual(set(self.page._cards.keys()), {"rtx_210mhz_fix", "nvidia_profile_inspector", "nifskope", "jpexs"})
        self.page.set_palette(self.win.pal)

    def test_check_updates_updates_badges_and_update_all_button(self) -> None:
        spec = et.get_tool_spec("rtx_210mhz_fix")
        remote = et.RemoteReleaseInfo(
            tool_id="rtx_210mhz_fix",
            version_tag="v3.3.0",
            release_name="v3.3.0",
            published_at="2026-12-26T00:00:00Z",
            prerelease=False,
            asset_name="nv-210mhz-toolkit-v3.3.0-win64.zip",
            asset_url="https://example.com/toolkit.zip",
            asset_size=300000,
        )
        results = [
            et.ToolUpdateStatus(
                spec=spec,
                installed=et.InstalledToolState(tool_id="rtx_210mhz_fix", version_tag="v3.2.2"),
                remote=remote,
                update_available=True,
                supported=True,
            )
        ]
        with mock.patch.object(et, "check_all_tool_updates", return_value=results):
            self.page.check_all_updates(silent=True)
        self.assertTrue(self.page.btn_update_all.isEnabled())
        self.assertIn("1", self.page.btn_update_all.text())
        self.assertIn("v3.3.0", self.page._cards["rtx_210mhz_fix"].status_badge.text())


if __name__ == "__main__":
    unittest.main()
