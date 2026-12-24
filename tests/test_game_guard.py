"""Nothing may change game files while Fallout 76 is running."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from owlmanager76 import game_guard
from owlmanager76.archive_extract import install_mod_archive_detailed, relocate_misplaced_xscal_dlls, toggle_xscal_plugin
from owlmanager76.diff_editor import save_merged_file
from owlmanager76.game_guard import GameRunningError, ensure_game_closed, is_game_running, process_names
from owlmanager76.ini_manager import apply_ini_overrides, write_archive_list
from owlmanager76.linux_vulkan import write_dxvk_conf
from owlmanager76.mod_state import ModIssue, execute_instance_copy, fix_broken_mod_issue


def running(*names: str):
    return mock.patch.object(game_guard, "process_names", lambda: {n.lower() for n in names})


class DetectionTests(unittest.TestCase):
    def test_finds_steam_and_game_pass_versions(self) -> None:
        for exe in ("Fallout76.exe", "FALLOUT76.EXE", "Project76_GamePass.exe"):
            with running("explorer.exe", exe):
                self.assertTrue(is_game_running(), exe)
        with running("explorer.exe", "Fallout4.exe", "OwlManager76.exe"):
            self.assertFalse(is_game_running())

    def test_error_names_the_action_and_the_reason(self) -> None:
        with running("Fallout76.exe"), self.assertRaises(GameRunningError) as caught:
            ensure_game_closed("Install the sound file")
        self.assertTrue(str(caught.exception).startswith("Install the sound file\n\nClose Fallout 76 first."))
        with running():
            ensure_game_closed("Install the sound file")

    def test_reads_the_real_process_list(self) -> None:
        # A copy of a harmless program under the game's name stands in for the game
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            fake = Path(tmp) / "Fallout76.exe"
            if sys.platform == "win32":
                system = Path(os.environ["SystemRoot"]) / "System32" / "ping.exe"
                args = ["-n", "30", "127.0.0.1"]
            else:
                # Not sleep: the one in newer Ubuntu refuses to run under another name
                system, args = Path("/bin/sh"), ["-c", "read line"]
            fake.write_bytes(system.read_bytes())
            fake.chmod(0o755)
            self.assertFalse(is_game_running())
            proc = subprocess.Popen([str(fake), *args], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
            try:
                deadline = time.monotonic() + 10
                while "fallout76.exe" not in process_names() and time.monotonic() < deadline:
                    time.sleep(0.05)  # the name appears a moment after the start
                self.assertIn("fallout76.exe", process_names())
                self.assertTrue(is_game_running())
            finally:
                proc.kill()
                proc.communicate()
            self.assertFalse(is_game_running())

    def test_linux_reads_the_windows_path_proton_uses(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for pid, cmdline in (
                ("10", b"Z:\\games\\Fallout76\\Fallout76.exe\0-arg\0"),
                ("11", b"/usr/bin/reaper\0--\0/games/Project76_GamePass.exe\0"),
                ("12", b""),
            ):
                (Path(tmp) / pid).mkdir()
                (Path(tmp) / pid / "cmdline").write_bytes(cmdline)
            (Path(tmp) / "self").mkdir()
            self.assertEqual(game_guard._linux_process_names(Path(tmp)), {"fallout76.exe", "reaper"})


class RefuseWhileRunningTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "Fallout76" / "Data"
        plugins = self.data / "XSCAL" / "Plugins"
        plugins.mkdir(parents=True)
        self.plugin = plugins / "A.dll"
        self.plugin.write_bytes(b"MZ")
        (self.data / "XSCAL" / "xscal.ini").write_text("", encoding="utf-8")
        (self.data / "B.dll").write_bytes(b"MZ")
        self.ini = self.root / "Fallout76Custom.ini"
        self.ini.write_text("[Display]\niPresentInterval=1\n", encoding="utf-8")
        self.archive = self.root / "Mod.zip"
        with zipfile.ZipFile(self.archive, "w") as zf:
            zf.writestr("Mod.ba2", b"BTDX")

    def _snapshot(self) -> dict[str, bytes]:
        return {str(p.relative_to(self.root)): p.read_bytes() for p in sorted(self.root.rglob("*")) if p.is_file()}

    def test_every_writer_refuses_and_leaves_files_alone(self) -> None:
        issue = ModIssue(code="c", severity="WARN", mod_name="B", title="t", detail="d", path=str(self.data / "B.dll"), fix_action="relocate_xscal_dlls")
        writers = {
            "ini": lambda: apply_ini_overrides(self.ini, {"Display": {"iPresentInterval": "0"}}),
            "load order": lambda: write_archive_list(self.ini, ["A.ba2"]),
            "install": lambda: install_mod_archive_detailed(self.archive, self.data),
            "xscal toggle": lambda: toggle_xscal_plugin(self.plugin, False),
            "xscal move": lambda: relocate_misplaced_xscal_dlls(self.data),
            "fix": lambda: fix_broken_mod_issue(issue, self.data, self.ini),
            "copy": lambda: execute_instance_copy(mock.Mock(), []),
            "merge editor": lambda: save_merged_file(self.ini, "x"),
            "dxvk": lambda: write_dxvk_conf(self.data),
        }
        before = self._snapshot()
        with running("Fallout76.exe"):
            for name, write in writers.items():
                with self.subTest(name), self.assertRaises(GameRunningError):
                    write()
        self.assertEqual(self._snapshot(), before)
        with running():
            apply_ini_overrides(self.ini, {"Display": {"iPresentInterval": "0"}})
        self.assertIn("iPresentInterval=0", self.ini.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
