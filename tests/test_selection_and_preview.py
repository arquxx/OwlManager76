"""Tests for robust multi-checkbox selection, splitters, QSS invariants, and upgraded live preview."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication, QSplitter, QTreeWidgetItem

from owlmanager76.config import AppConfig
from owlmanager76.live_preview import Fallout76LivePreviewWidget, VisualPreviewState
from owlmanager76.qt_gui import OwlManager76Window
from owlmanager76.qt_theme import build_qss


def _img_bytes(pm) -> bytes:
    img = pm.toImage()
    return img.bits().asstring(img.sizeInBytes())


class SelectionAndPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp = tempfile.TemporaryDirectory()
        cls.tmp_path = Path(cls.tmp.name)
        cls.custom_ini = cls.tmp_path / "Fallout76Custom.ini"
        cls.prefs_ini = cls.tmp_path / "Fallout76Prefs.ini"
        cls.custom_ini.write_text("[Display]\nfDefaultWorldFOV=95\n", encoding="utf-8")
        cls.prefs_ini.write_text("[Display]\niSize W=1920\niSize H=1080\n", encoding="utf-8")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def _make_window(self) -> OwlManager76Window:
        cfg = AppConfig(ini_path=str(self.custom_ini), auto_check_updates=False, update_consent_asked=True, ui_mode="advanced")
        with mock.patch("owlmanager76.qt_gui.load_config", return_value=cfg), mock.patch(
            "owlmanager76.qt_gui.save_config"
        ), mock.patch.object(OwlManager76Window, "_run_browse"):
            win = OwlManager76Window(self.app)
        return win

    def _populate_nexus_tree(self, win: OwlManager76Window) -> None:
        rows = [
            (101, "MAIN", "Core Mod", "1.0", 2048),
            (102, "OPTIONAL", "4K Textures", "1.0", 4096),
            (103, "OPTIONAL", "Dark Theme", "1.1", 512),
            (104, "UPDATE", "Hotfix", "1.2", 256),
        ]
        win._updating_checks = True
        win.nexus_tree.clear()
        for fid, cat, name, ver, kb in rows:
            it = QTreeWidgetItem(["", str(fid), cat, name, ver, f"{kb} KB"])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Unchecked)
            it.setData(1, Qt.ItemDataRole.UserRole, fid)
            it.setData(5, Qt.ItemDataRole.UserRole, kb)
            win.nexus_tree.addTopLevelItem(it)
        win._updating_checks = False
        win._sync_nexus_selection_ui()

    def test_qss_invariants_and_selection_bar(self) -> None:
        forbidden = ("line-height", "box-sizing", "backdrop-filter")
        for mode in ("system", "light", "dark", "mojave", "amoled"):
            qss, _pal = build_qss(mode)
            self.assertIn("#checkSelectionBar", qss)
            self.assertIn("min-height: 24px;", qss)
            self.assertIn("height: 6px;", qss)
            for bad in forbidden:
                self.assertNotIn(bad, qss)

    def test_spacebar_multi_row_toggle_and_bulk_predicates(self) -> None:
        win = self._make_window()
        try:
            self._populate_nexus_tree(win)
            items = [win.nexus_tree.topLevelItem(i) for i in range(4)]
            # Highlight 3 rows (indices 0, 1, 2); leave index 3 unhighlighted
            win.nexus_tree.clearSelection()
            for idx in (0, 1, 2):
                items[idx].setSelected(True)

            space_scs = [
                sc for sc in win.nexus_tree.findChildren(QShortcut)
                if sc.key() == QKeySequence(Qt.Key.Key_Space)
            ]
            self.assertEqual(len(space_scs), 1)
            self.assertEqual(space_scs[0].context(), Qt.ShortcutContext.WidgetWithChildrenShortcut)

            # First Space checks all 3 highlighted rows
            space_scs[0].activated.emit()
            self.assertEqual([it.checkState(0) for it in items], [
                Qt.CheckState.Checked, Qt.CheckState.Checked, Qt.CheckState.Checked, Qt.CheckState.Unchecked
            ])
            self.assertEqual(win._checked_file_ids, {101, 102, 103})
            self.assertIn("3 file(s)", win.lbl_nexus_sel.text())

            # Second Space unchecks all 3 highlighted rows
            space_scs[0].activated.emit()
            self.assertEqual(win._checked_file_ids, set())

            # Bulk predicates + filter (visible_only=True)
            win._set_tree_checks(
                win.nexus_tree,
                lambda it: it.text(2).strip().upper() == "OPTIONAL",
                win._sync_nexus_selection_ui,
                visible_only=True,
            )
            self.assertEqual(win._checked_file_ids, {102, 103})

            win.nexus_filter.setText("dark")
            win._apply_nexus_filter()
            self.assertFalse(items[2].isHidden())
            self.assertTrue(items[0].isHidden())
            # Clear clears ALL (including hidden)
            win._set_tree_checks(
                win.nexus_tree,
                lambda _it: False,
                win._sync_nexus_selection_ui,
                visible_only=False,
            )
            self.assertEqual(win._checked_file_ids, set())

            # Check All while filtered checks only visible match (103)
            win._set_tree_checks(
                win.nexus_tree,
                lambda _it: True,
                win._sync_nexus_selection_ui,
                visible_only=True,
            )
            self.assertEqual(win._checked_file_ids, {103})
        finally:
            win.close()

    def test_download_selected_uses_all_highlighted_rows(self) -> None:
        win = self._make_window()
        try:
            self._populate_nexus_tree(win)
            win._current_mod = ("fallout76", 1234)
            win._checked_file_ids.clear()
            win.nexus_tree.clearSelection()
            for idx in (0, 2, 3):
                win.nexus_tree.topLevelItem(idx).setSelected(True)

            captured: dict[str, object] = {}

            def _fake_batch(mod_ids, file_ids, game=None):
                captured["mod_ids"] = mod_ids
                captured["file_ids"] = file_ids
                captured["game"] = game

            with mock.patch.object(win, "_run_batch_download", side_effect=_fake_batch):
                win._download_selected_files()
            self.assertEqual(captured["file_ids"], [101, 103, 104])
            self.assertEqual(captured["mod_ids"], [1234])
        finally:
            win.close()

    def test_browse_check_all_clear_sync_easy_cards_and_splitters(self) -> None:
        win = self._make_window()
        try:
            it = QTreeWidgetItem(["", "555", "Classic", "Test Mod", "UI", "Author", "10", "1/mo", "1%", "2026-01-01"])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Unchecked)
            it.setData(1, Qt.ItemDataRole.UserRole, 555)
            win.browse_tree.addTopLevelItem(it)

            with mock.patch.object(win, "_render_easy_mod_cards") as spy:
                win._check_all_browse()
                self.assertIn(555, win._checked_browse_ids)
                self.assertEqual(spy.call_count, 1)
                win._clear_browse_checks()
                self.assertEqual(win._checked_browse_ids, set())
                self.assertEqual(spy.call_count, 2)

            self.assertIsInstance(win.easy_preview_splitter, QSplitter)
            self.assertIsInstance(win.adv_preview_splitter, QSplitter)
            self.assertFalse(win.easy_preview_splitter.childrenCollapsible())
            self.assertFalse(win.adv_preview_splitter.childrenCollapsible())

            # _sync_easy_tweaks_from_ini calls _update_live_preview ONCE (not per toggle!)
            with mock.patch.object(win, "_update_live_preview") as prev_spy:
                win._sync_easy_tweaks_from_ini()
                self.assertEqual(prev_spy.call_count, 1)
        finally:
            win.close()

    def test_live_preview_scenes_ultrawide_reticle_and_hex(self) -> None:
        w = Fallout76LivePreviewWidget()
        w.resize(900, 290)

        st_16x9 = VisualPreviewState(
            res_w=1920, res_h=1080, fov=95, pipboy_rgb=(1.0, 0.71, 0.20), raw_mouse=True
        )
        self.assertEqual(w._pip_hex(st_16x9), "#FFB533")

        st_uw = VisualPreviewState(
            res_w=3440, res_h=1440, fov=105, pipboy_rgb=(1.0, 0.71, 0.20), raw_mouse=True
        )
        st_accel = VisualPreviewState(
            res_w=1920, res_h=1080, fov=95, pipboy_rgb=(1.0, 0.71, 0.20), raw_mouse=False
        )

        w.set_state(st_16x9)
        w.set_scene("day")
        b_day = _img_bytes(w.grab())
        w.set_scene("skyline")
        b_sky = _img_bytes(w.grab())
        w.set_scene("nuke")
        b_nuke = _img_bytes(w.grab())
        self.assertNotEqual(b_day, b_sky)
        self.assertNotEqual(b_sky, b_nuke)
        self.assertNotEqual(b_day, b_nuke)

        w.set_scene("day")
        w.set_state(st_uw)
        b_uw = _img_bytes(w.grab())
        self.assertNotEqual(b_day, b_uw)

        w.set_state(st_accel)
        b_accel = _img_bytes(w.grab())
        self.assertNotEqual(b_day, b_accel)

        w.set_state(st_16x9)
        w.set_compare_split(True)
        b_split = _img_bytes(w.grab())
        self.assertNotEqual(b_day, b_split)


if __name__ == "__main__":
    unittest.main()
