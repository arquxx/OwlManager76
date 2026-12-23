"""Tests for '*' disabled load-order helpers, snapshots, primary picks, and Load Order / xScal UI."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication

from owlmanager76.archive_extract import detect_xscal_status
from owlmanager76.config import AppConfig
from owlmanager76.ini_manager import (
    count_load_order_states,
    find_unlisted_archives,
    is_disabled_archive,
    list_load_order_snapshots,
    load_load_order_snapshot,
    merge_installed_archives,
    read_archive_list,
    remove_game_archives,
    remove_missing_archives,
    save_load_order_snapshot,
    set_archive_enabled,
    strip_archive_prefix,
    toggle_all_archives,
    write_archive_list,
)
from owlmanager76.nexus_api import get_featured_mods, get_primary_mods
from owlmanager76.qt_gui import OwlManager76Window
from owlmanager76.qt_theme import build_qss


class LoadOrderHelpersAndSnapshotsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="owl_lo_")
        self.root = Path(self._tmp.name)
        self.data_dir = self.root / "Fallout76" / "Data"
        self.data_dir.mkdir(parents=True)
        (self.data_dir / "ModA.ba2").write_bytes(b"BTDX1")
        (self.data_dir / "ModB.ba2").write_bytes(b"BTDX2")
        (self.data_dir / "BetterFishing.ba2").write_bytes(b"BTDX3")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_asterisk_prefix_and_list_helpers(self) -> None:
        self.assertTrue(is_disabled_archive("*ModA.ba2"))
        self.assertFalse(is_disabled_archive("ModA.ba2"))
        self.assertEqual(strip_archive_prefix("**ModA.ba2"), "ModA.ba2")
        self.assertEqual(set_archive_enabled("ModA.ba2", False), "*ModA.ba2")
        self.assertEqual(set_archive_enabled("*ModA.ba2", False), "*ModA.ba2")
        self.assertEqual(set_archive_enabled("*ModA.ba2", True), "ModA.ba2")

        toggled = toggle_all_archives(["ModA.ba2", "*ModB.ba2"], False)
        self.assertEqual(toggled, ["*ModA.ba2", "*ModB.ba2"])
        self.assertEqual(toggle_all_archives(toggled, True), ["ModA.ba2", "ModB.ba2"])

        merged = merge_installed_archives(["*ModA.ba2", "ModB.ba2"], ["ModA.ba2", "BetterFishing.ba2"])
        self.assertEqual(merged, ["ModA.ba2", "ModB.ba2", "BetterFishing.ba2"])

        self.assertEqual(find_unlisted_archives(self.data_dir, ["*ModA.ba2", "ModB.ba2"]), ["BetterFishing.ba2"])
        kept, removed = remove_missing_archives(self.data_dir, ["*ModA.ba2", "*Ghost.ba2", "ModB.ba2"])
        self.assertEqual(kept, ["*ModA.ba2", "ModB.ba2"])
        self.assertEqual(removed, ["*Ghost.ba2"])

        g_kept, g_rem = remove_game_archives(["*SeventySix - Textures01.ba2", "ModA.ba2"])
        self.assertEqual(g_kept, ["ModA.ba2"])
        self.assertEqual(g_rem, ["*SeventySix - Textures01.ba2"])

        en, dis, miss = count_load_order_states(["ModA.ba2", "*ModB.ba2", "Missing.ba2"], self.data_dir)
        self.assertEqual((en, dis, miss), (2, 1, 1))

    def test_write_read_dedup_and_snapshot_formats(self) -> None:
        ini = self.root / "Fallout76Custom.ini"
        write_archive_list(ini, ["ModA.ba2", "*ModB.ba2", "modb.ba2", "*"])
        self.assertEqual(read_archive_list(ini), ["ModA.ba2", "*ModB.ba2"])

        snap_dir = self.root / "snapshots"
        snap = save_load_order_snapshot(
            snap_dir / "main.json",
            ["ModA.ba2", "*ModB.ba2"],
            name="Main Setup",
            xscal_plugins={"SmartDoc.dll": True, "Wheel.dll": False},
        )
        loaded = load_load_order_snapshot(snap)
        self.assertEqual(loaded["name"], "Main Setup")
        self.assertEqual(loaded["entries"], ["ModA.ba2", "*ModB.ba2"])
        self.assertEqual(loaded["xscal_plugins"], {"SmartDoc.dll": True, "Wheel.dll": False})
        self.assertEqual(len(list_load_order_snapshots(snap_dir)), 1)

        txt = self.root / "order.txt"
        txt.write_text("sResourceIndexFileList=ModA.ba2,*ModB.ba2\n", encoding="utf-8")
        self.assertEqual(load_load_order_snapshot(txt)["entries"], ["ModA.ba2", "*ModB.ba2"])

        ini_data = load_load_order_snapshot(ini)
        self.assertEqual(ini_data["entries"], ["ModA.ba2", "*ModB.ba2"])

    def test_primary_featured_mods_are_xscal_and_betterfishing(self) -> None:
        feat = get_featured_mods()
        self.assertEqual(feat[0].mod_id, 4183)
        self.assertTrue(feat[0].is_primary)
        self.assertEqual(feat[1].mod_id, 3231)
        self.assertTrue(feat[1].is_primary)
        prim = get_primary_mods()
        self.assertEqual([m.mod_id for m in prim], [4183, 3231])


class LoadOrderAndXScalUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="owl_lo_ui_")
        self.root = Path(self._tmp.name)
        self.game_root = self.root / "Fallout76"
        self.data_dir = self.game_root / "Data"
        self.data_dir.mkdir(parents=True)
        (self.data_dir / "ModA.ba2").write_bytes(b"BTDX1")
        (self.data_dir / "ModB.ba2").write_bytes(b"BTDX2")
        (self.data_dir / "BetterFishing.ba2").write_bytes(b"BTDX3")
        (self.game_root / "dxgi.dll").write_bytes(b"MZdxgi")
        (self.game_root / "xscal.ini").write_text("[Main]\n", encoding="utf-8")
        self.plug_dir = self.data_dir / "XSCAL" / "Plugins"
        self.plug_dir.mkdir(parents=True)
        (self.plug_dir / "SmartDoc.dll").write_bytes(b"MZdoc")
        (self.plug_dir / "SmartDoc.dll.sig").write_bytes(b"SIG")
        self.snap_dir = self.root / "load_orders"
        self.custom_ini = self.root / "Fallout76Custom.ini"
        self.custom_ini.write_text(
            "[Archive]\nsResourceIndexFileList=ModA.ba2,ModB.ba2,BetterFishing.ba2\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_window(self, ui_mode: str = "advanced") -> OwlManager76Window:
        cfg = AppConfig(
            game_data_dir=str(self.data_dir),
            ini_path=str(self.custom_ini),
            auto_check_updates=False,
            update_consent_asked=True,
            ui_mode=ui_mode,
        )
        with mock.patch("owlmanager76.qt_gui.load_config", return_value=cfg), mock.patch(
            "owlmanager76.qt_gui.save_config"
        ), mock.patch("owlmanager76.qt_gui.get_load_orders_dir", return_value=self.snap_dir), mock.patch.object(
            OwlManager76Window, "_run_browse"
        ):
            return OwlManager76Window(self.app)

    def test_easy_mode_exposes_my_mods_load_order_view(self) -> None:
        win = self._make_window(ui_mode="easy")
        try:
            self.assertFalse(win._nav_btns["ini"][0].isHidden())
            self.assertIn("MY MODS", win._nav_btns["ini"][0].text())
            win._select_view("ini")
            win._apply_ui_mode("easy", save=False)
            self.assertEqual(win._active_view, "ini")
            self.assertEqual(win._order_title_lbl.text(), "MY MODS & LOAD ORDER")
        finally:
            win.close()

    def test_order_tree_uncheck_space_disable_all_enable_all_and_xscal_toggle(self) -> None:
        win = self._make_window(ui_mode="advanced")
        try:
            self.assertEqual(win.order_tree.topLevelItemCount(), 3)
            # Uncheck row 1 (ModB.ba2) -> prefixes '*'
            win.order_tree.topLevelItem(1).setCheckState(0, Qt.CheckState.Unchecked)
            self.assertEqual(win._load_order, ["ModA.ba2", "*ModB.ba2", "BetterFishing.ba2"])
            self.assertTrue(win._order_dirty)
            self.assertIn("Disabled (*)", win.order_tree.topLevelItem(1).text(3))

            # Spacebar toggles highlighted rows (0 and 2)
            win.order_tree.clearSelection()
            win.order_tree.topLevelItem(0).setSelected(True)
            win.order_tree.topLevelItem(2).setSelected(True)
            space_scs = [
                sc for sc in win.order_tree.findChildren(QShortcut)
                if sc.key() == QKeySequence(Qt.Key.Key_Space)
            ]
            self.assertEqual(len(space_scs), 1)
            space_scs[0].activated.emit()
            self.assertEqual(win._load_order, ["*ModA.ba2", "*ModB.ba2", "*BetterFishing.ba2"])

            # Re-enable all, then Disable All creates an automatic safety snapshot
            win._enable_all_mods()
            self.assertEqual(win._load_order, ["ModA.ba2", "ModB.ba2", "BetterFishing.ba2"])
            with mock.patch("owlmanager76.qt_gui.get_load_orders_dir", return_value=self.snap_dir):
                win._disable_all_mods()
            self.assertEqual(win._load_order, ["*ModA.ba2", "*ModB.ba2", "*BetterFishing.ba2"])
            snaps = list_load_order_snapshots(self.snap_dir)
            self.assertEqual(len(snaps), 1)
            self.assertEqual(snaps[0][1]["entries"], ["ModA.ba2", "ModB.ba2", "BetterFishing.ba2"])

            # xScal plugin detection & checkbox toggle (.dll <-> .dll.disabled)
            self.assertEqual(win.xscal_tree.topLevelItemCount(), 1)
            self.assertIn("Core Detected", win.lbl_xscal_status.text())
            win.xscal_tree.topLevelItem(0).setCheckState(0, Qt.CheckState.Unchecked)
            self.assertTrue((self.plug_dir / "SmartDoc.dll.disabled").is_file())
            self.assertFalse(detect_xscal_status(self.data_dir).plugins[0].enabled)
            win.xscal_tree.topLevelItem(0).setCheckState(0, Qt.CheckState.Checked)
            self.assertTrue((self.plug_dir / "SmartDoc.dll").is_file())

            # Snapshot apply restores both BA2 states and xScal plugin states
            win._apply_xscal_plugin_states({"SmartDoc.dll": False})
            self.assertTrue((self.plug_dir / "SmartDoc.dll.disabled").is_file())
            win._apply_xscal_plugin_states({"SmartDoc.dll": True})
            self.assertTrue((self.plug_dir / "SmartDoc.dll").is_file())
        finally:
            win.close()

    def test_qss_contains_new_selectors_and_no_forbidden_props(self) -> None:
        forbidden = ("line-height", "box-sizing", "backdrop-filter")
        for mode in ("system", "light", "dark", "mojave", "amoled"):
            qss, _pal = build_qss(mode)
            for sel in (
                "#navBtnEasyActive_ini",
                "#easyStepCard_order",
                "#btnEasyCyan",
                "#btnDangerSoft",
                "#primaryPicksBar",
                "#easyPrimaryBadge",
                "#xscalStatusBar",
            ):
                self.assertIn(sel, qss)
            for bad in forbidden:
                self.assertNotIn(bad, qss)


if __name__ == "__main__":
    unittest.main()
