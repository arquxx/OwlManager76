"""Tests for the BA2 Studio window and how the app starts it."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ba2_samples import write_general  # noqa: E402

import main as app_main  # noqa: E402
from owlmanager76 import ba2_bridge, ba2_studio  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class LaunchTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="owl_ba2_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ba2 = write_general(self.root / "Test.ba2", [("a.txt", b"abc", False)])

    def _command(self, tool_dir: Path) -> list[str]:
        with mock.patch.object(ba2_bridge.subprocess, "Popen") as popen:
            ba2_bridge.launch_ba2_studio(tool_dir, self.ba2)
        return popen.call_args.args[0]

    def test_from_source_starts_main_with_the_studio_flag(self) -> None:
        self.assertEqual(
            self._command(Path("")), [sys.executable, str(ROOT / "main.py"), "--ba2-studio", str(self.ba2)]
        )

    def test_installed_app_starts_its_own_exe(self) -> None:
        (self.root / "ba2_studio.py").write_text("", encoding="utf-8")
        with mock.patch.object(sys, "frozen", True, create=True):
            # An installed app has no Python to run a separate script with.
            self.assertEqual(self._command(self.root), [sys.executable, "--ba2-studio", str(self.ba2)])

    def test_own_studio_in_the_tool_folder_is_preferred(self) -> None:
        own = self.root / "ba2_studio.py"
        own.write_text("", encoding="utf-8")
        self.assertEqual(self._command(self.root), [sys.executable, str(own), str(self.ba2)])

    def test_main_passes_the_archive_to_the_studio(self) -> None:
        with mock.patch.object(ba2_studio, "run_ba2_studio") as run, mock.patch.object(
            sys, "argv", ["main.py", "--ba2-studio", str(self.ba2)]
        ), mock.patch.object(app_main, "_install_global_exception_hooks"), mock.patch.object(
            app_main, "_install_qt_message_handler"
        ):
            app_main.main()
        run.assert_called_once_with(self.ba2)


class StudioWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="owl_ba2_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ba2 = write_general(
            self.root / "Test.ba2",
            [("Interface\\a.swf", b"abc", False), ("Sound\\b.xwm", b"hello" * 90, True), ("Interface\\c.swf", b"c", False)],
        )
        self.win = ba2_studio.Ba2StudioWindow()
        self.addCleanup(self.win.close)

    def wait_idle(self) -> None:
        end = time.monotonic() + 10
        while self.win.busy and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertFalse(self.win.busy)

    def open_sample(self) -> None:
        self.win.open_archive(self.ba2)
        self.wait_idle()

    def test_lists_every_file(self) -> None:
        self.open_sample()
        self.assertEqual(self.win.visible_paths(), ["Interface/a.swf", "Interface/c.swf", "Sound/b.xwm"])
        self.assertIn("3 files", self.win.summary.text())

    def test_filter_narrows_the_list(self) -> None:
        self.open_sample()
        self.win.search.setText("SOUND")
        self.assertEqual(self.win.visible_paths(), ["Sound/b.xwm"])

    def test_extracts_only_the_selected_files(self) -> None:
        self.open_sample()
        self.win.search.setText("sound")
        self.win.table.selectAll()
        self.win.extract_to(self.root / "out", self.win.selected_entries())
        self.wait_idle()
        self.assertEqual([p.name for p in (self.root / "out").rglob("*") if p.is_file()], ["b.xwm"])

    def test_check_reports_the_compressed_sound(self) -> None:
        self.open_sample()
        self.win.run_audit()
        self.wait_idle()
        self.assertIn("Sound/b.xwm", self.win.report.toPlainText())

    def test_broken_archive_shows_the_reason_and_keeps_the_window_usable(self) -> None:
        self.ba2.write_bytes(b"not an archive")
        self.open_sample()
        self.assertIn("BA2", self.win.report.toPlainText())
        self.assertFalse(self.win.btn_extract_all.isEnabled())


if __name__ == "__main__":
    unittest.main()
