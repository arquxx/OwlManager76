"""Presets say what they change, where each explanation comes from, and can be undone."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QMessageBox

from owlmanager76 import ini_explanations as ex
from owlmanager76.config import AppConfig
from owlmanager76.ini_knowledge import INI_RULES
from owlmanager76.ini_manager import parse_ini_sections
from owlmanager76.preset_dialog import PresetDialog
from owlmanager76.preset_guide import PRESET_GUIDES, preset_changes
from owlmanager76.qt_gui import OwlManager76Window

ROOT = Path(__file__).resolve().parent.parent
PRESETS = sorted((ROOT / "presets").glob("*.ini"))


class TestExplanations(unittest.TestCase):
    def test_every_explanation_names_a_known_source(self) -> None:
        for name, entry in ex.EXPLANATIONS.items():
            with self.subTest(setting=name):
                self.assertTrue(entry.text)
                self.assertIn(entry.source, ex.SOURCES)
                self.assertEqual(bool(entry.caution), bool(entry.caution_source))
                if entry.caution_source:
                    self.assertIn(entry.caution_source, ex.SOURCES)
        for source in ex.SOURCES.values():
            self.assertTrue(source.url.startswith("https://"))
            self.assertIn(source.kind, ex.KIND_LABELS)
            self.assertIn(source.kind, ex.KIND_HINTS)

    def test_every_source_is_used(self) -> None:
        used = {e.source for e in ex.EXPLANATIONS.values()} | {e.caution_source for e in ex.EXPLANATIONS.values()}
        self.assertEqual(set(ex.SOURCES) - used, set())

    def test_explanations_belong_to_settings_the_app_knows(self) -> None:
        known = {(s.lower(), k.lower()) for s, k in INI_RULES}
        for path in PRESETS:
            known |= {(s.lower(), k.lower()) for s, kv in parse_ini_sections(path).items() for k in kv}
        self.assertEqual(set(ex.EXPLANATIONS) - known, set())

    def test_a_setting_without_a_source_says_so(self) -> None:
        self.assertIsNone(ex.explain("Display", "fMadeUpSetting"))
        self.assertEqual(ex.full_text("Display", "fMadeUpSetting"), ex.NO_SOURCE_TEXT)

    def test_presets_avoid_values_that_guides_link_to_crashes(self) -> None:
        for path in PRESETS:
            sections = parse_ini_sections(path)
            with self.subTest(preset=path.name):
                self.assertEqual(sections.get("Grass", {}).get("iMinGrassSize", "20"), "20")
                self.assertEqual(sections.get("Water", {}).get("bUseWaterHiRes", "0"), "0")

    def test_every_preset_has_a_guide(self) -> None:
        self.assertEqual({p.stem for p in PRESETS}, set(PRESET_GUIDES))

    def test_changes_compare_with_the_current_values(self) -> None:
        rows = preset_changes({"Display": {"a": "1", "b": "2", "c": ""}}, {"display": {"A": "1", "b": "3"}})
        self.assertEqual([(r.key, r.before, r.changes) for r in rows], [("a", "1", False), ("b", "3", True), ("c", None, True)])

    def test_web_studio_presets_match_the_app(self) -> None:
        for preset in json.loads((ROOT / "site" / "app" / "data" / "presets.json").read_text(encoding="utf-8")):
            with self.subTest(preset=preset["id"]):
                self.assertEqual(preset["sections"], parse_ini_sections(ROOT / "presets" / preset["filename"]))

    def test_web_studio_data_is_up_to_date(self) -> None:
        run = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "build_studio_data.py"), "--check"], capture_output=True, text=True
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


class TestPresetWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        self.custom = base / "Fallout76Custom.ini"
        self.prefs = base / "Fallout76Prefs.ini"
        self.custom.write_bytes(b"; my notes\r\n[Display]\r\nfDefaultWorldFOV=95\r\n")
        self.prefs.write_bytes(b"[Display]\r\niSize W=2560\r\niPresentInterval=1\r\n")
        self.before = (self.custom.read_bytes(), self.prefs.read_bytes())
        self.preset = base / "mine.ini"
        self.preset.write_text(
            "[Display]\niSize W=1920\niPresentInterval=0\nfDefaultWorldFOV=95\nfMadeUpSetting=3\n[General]\nsIntroSequence=\n",
            encoding="utf-8",
        )
        cfg = AppConfig(
            ini_path=str(self.custom), game_data_dir=str(base / "Data"),
            auto_check_updates=False, update_consent_asked=True, ui_mode="easy",
        )
        with mock.patch("owlmanager76.qt_gui.load_config", return_value=cfg), mock.patch(
            "owlmanager76.qt_gui.save_config"
        ), mock.patch.object(OwlManager76Window, "_run_browse"):
            self.win = OwlManager76Window(self.app)
        self.addCleanup(self.win.close)

    def _dialog(self) -> PresetDialog:
        dlg = PresetDialog(self.win, self.preset, parse_ini_sections(self.preset))
        self.addCleanup(dlg.deleteLater)
        return dlg

    def _apply(self, keep: bool) -> None:
        with mock.patch.object(PresetDialog, "exec", return_value=PresetDialog.DialogCode.Accepted), mock.patch.object(
            self.win, "_ask_keep_preset", return_value=keep
        ), mock.patch("owlmanager76.qt_gui.save_config"):
            self.win._merge_preset_file(self.preset)

    def _files(self) -> tuple[bytes, bytes]:
        return self.custom.read_bytes(), self.prefs.read_bytes()

    def test_lists_only_real_changes_and_keeps_the_screen_size(self) -> None:
        dlg = self._dialog()
        keys = {dlg.tree.topLevelItem(i).text(1) for i in range(dlg.tree.topLevelItemCount())}
        self.assertEqual(keys, {"iPresentInterval", "fMadeUpSetting", "sIntroSequence"})
        self.assertIn("3 of 4", dlg.lbl_counts.text())
        self.assertIn("3", dlg.btn_apply.text())
        self.assertEqual(self._files(), self.before)

    def test_filters(self) -> None:
        dlg = self._dialog()
        dlg.show_combo.setCurrentIndex(2)
        self.assertEqual(dlg.tree.topLevelItemCount(), 1)
        self.assertEqual(dlg.tree.topLevelItem(0).text(0), ex.NO_SOURCE_TEXT)
        self.assertFalse(dlg.btn_source.isVisibleTo(dlg))
        dlg.show_combo.setCurrentIndex(3)
        self.assertEqual(dlg.tree.topLevelItemCount(), 4)
        dlg.search.setText("intro video")
        self.assertEqual([dlg.tree.topLevelItem(0).text(1), dlg.tree.topLevelItemCount()], ["sIntroSequence", 1])
        self.assertTrue(dlg.btn_source.isVisibleTo(dlg))

    def test_nothing_to_do_when_the_preset_is_in_place(self) -> None:
        self._apply(keep=True)
        dlg = self._dialog()
        self.assertFalse(dlg.btn_apply.isEnabled())
        self.assertIn("don't need to do anything", dlg.lbl_next.text())

    def test_cancel_changes_nothing(self) -> None:
        with mock.patch.object(PresetDialog, "exec", return_value=PresetDialog.DialogCode.Rejected):
            self.win._merge_preset_file(self.preset)
        self.assertEqual(self._files(), self.before)

    def test_undo_restores_both_files_exactly(self) -> None:
        self._apply(keep=True)
        self.assertNotEqual(self._files(), self.before)
        self.custom.write_bytes(self.before[0])
        self.prefs.write_bytes(self.before[1])
        self._apply(keep=False)
        self.assertEqual(self._files(), self.before)

    def test_a_failed_save_leaves_no_half_applied_preset(self) -> None:
        from owlmanager76 import qt_gui

        real = qt_gui.apply_ini_overrides

        def save(path: Path, *args: object, **kwargs: object) -> object:
            if path == self.prefs:
                raise OSError("disk full")
            return real(path, *args, **kwargs)

        with mock.patch.object(qt_gui, "apply_ini_overrides", save), mock.patch.object(QMessageBox, "critical") as shown:
            self._apply(keep=True)
        shown.assert_called_once()
        self.assertEqual(self._files(), self.before)


if __name__ == "__main__":
    unittest.main()
