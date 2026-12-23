"""Tests for mod installation tracking, archive keep policy, instance copy (Folder/Xbox), and broken-mod diagnostics."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from owlmanager76 import config as cfg_mod
from owlmanager76.archive_extract import InstallResult
from owlmanager76.config import AppConfig, GameProfile
from owlmanager76.mod_state import (
    build_instance_copy_plan,
    execute_instance_copy,
    find_mod_record_for_target,
    find_xbox_target,
    fix_broken_mod_issue,
    load_mod_registry,
    record_mod_install,
    scan_broken_mods,
)
from owlmanager76.qt_gui import OwlManager76Window
from owlmanager76.qt_theme import build_qss


class ModStateCopyAndHealthTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="owl_ms_")
        self.root = Path(self._tmp.name)
        self.steam_root = self.root / "SteamFO76"
        self.steam_data = self.steam_root / "Data"
        self.steam_data.mkdir(parents=True)
        self.steam_ini = self.root / "MyGames" / "Fallout76Custom.ini"
        self.steam_prefs = self.root / "MyGames" / "Fallout76Prefs.ini"
        self.steam_ini.parent.mkdir(parents=True)
        self.steam_ini.write_text(
            "[Archive]\nsResourceIndexFileList=GoodMod.ba2,*OffMod.ba2\n"
            "bInvalidateOlderFiles=1\nsResourceDataDirsFinal=\n",
            encoding="utf-8",
        )
        self.steam_prefs.write_text("[Display]\niSize W=2560\niSize H=1440\n", encoding="utf-8")

        (self.steam_data / "GoodMod.ba2").write_bytes(b"BTDX\x01\x00\x00\x00" + b"\x00" * 32)
        (self.steam_data / "OffMod.ba2").write_bytes(b"BTDX\x01\x00\x00\x00" + b"\x00" * 32)
        (self.steam_root / "dxgi.dll").write_bytes(b"MZdxgi")
        (self.steam_root / "xscal.ini").write_text("[Main]\n", encoding="utf-8")
        plug_dir = self.steam_data / "XSCAL" / "Plugins"
        plug_dir.mkdir(parents=True)
        (plug_dir / "SmartDoc.dll").write_bytes(b"MZdoc")
        (plug_dir / "SmartDoc.json").write_text('{"heal": true}', encoding="utf-8")
        addr_dir = self.steam_data / "XSCAL" / "AddressLibrary"
        addr_dir.mkdir(parents=True)
        (addr_dir / "version-steam.bin").write_bytes(b"ADDR")
        cfg_file = self.steam_data / "GoodMod" / "settings.json"
        cfg_file.parent.mkdir(parents=True)
        cfg_file.write_text('{"enabled": true}', encoding="utf-8")

        self.reg_path = self.root / "mod_registry.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_archive_keep_policy_config_round_trip(self) -> None:
        cfg = AppConfig()
        self.assertEqual(cfg.archive_keep_policy, "ask")
        cfg_file = self.root / "cfg.json"
        legacy = self.root / "missing_legacy.json"
        for policy in ("keep", "delete", "ask"):
            cfg.archive_keep_policy = policy
            with mock.patch.object(cfg_mod, "CONFIG_PATH", cfg_file), mock.patch.object(
                cfg_mod, "LEGACY_CONFIG_PATH", legacy
            ):
                cfg_mod.save_config(cfg)
                loaded = cfg_mod.load_config()
            self.assertEqual(loaded.archive_keep_policy, policy)

    def test_mod_registry_track_upsert_and_lookup(self) -> None:
        arch = self.root / "GoodMod.zip"
        arch.write_bytes(b"PK\x03\x04")
        ir = InstallResult(
            installed_ba2s=["GoodMod.ba2"],
            installed_xscal_plugins=["XSCAL/Plugins/SmartDoc.dll"],
            installed_configs=["Data/GoodMod/settings.json"],
            sidecar_configs=["Data/GoodMod/settings.new.json"],
            backup_stamp="20261220_050000",
        )
        rec1 = record_mod_install(
            self.steam_data,
            ir,
            display_name="Good Mod",
            archive_name=arch.name,
            archive_path=arch,
            archive_kept=True,
            nexus_mod_id=9001,
            nexus_file_id=42,
            registry_path=self.reg_path,
        )
        self.assertEqual(rec1.record_id, "nexus:9001")
        self.assertTrue(rec1.archive_kept)

        # Upsert on reinstall without duplicating
        record_mod_install(
            self.steam_data,
            ir,
            display_name="Good Mod Updated",
            archive_name=arch.name,
            archive_path=None,
            archive_kept=False,
            nexus_mod_id=9001,
            nexus_file_id=43,
            registry_path=self.reg_path,
        )
        loaded = load_mod_registry(self.reg_path)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].display_name, "Good Mod Updated")
        self.assertEqual(loaded[0].nexus_file_id, 43)
        self.assertFalse(loaded[0].archive_kept)

        self.assertIsNotNone(find_mod_record_for_target(loaded, "*GoodMod.ba2", self.steam_data))
        self.assertIsNotNone(find_mod_record_for_target(loaded, "SmartDoc.dll.disabled", self.steam_data))

    def test_copy_instance_folder_and_xbox_translation_with_backups(self) -> None:
        ir = InstallResult(
            installed_ba2s=["GoodMod.ba2"],
            installed_configs=["Data/GoodMod/settings.json"],
        )
        record_mod_install(
            self.steam_data,
            ir,
            display_name="Good Mod",
            archive_name="GoodMod.zip",
            nexus_mod_id=777,
            registry_path=self.reg_path,
        )
        recs = load_mod_registry(self.reg_path)
        order = ["GoodMod.ba2", "*OffMod.ba2"]

        # 1. Folder instance copy
        inst_dir = self.root / "SavedInstance"
        f_plan = build_instance_copy_plan(
            self.steam_data,
            self.steam_ini,
            order,
            mode="folder",
            target_dir=inst_dir,
            records=recs,
        )
        f_res = execute_instance_copy(f_plan, f_plan.items, backup_existing=True, registry_path=self.reg_path)
        self.assertEqual(f_res.errors, [])
        self.assertTrue((inst_dir / "Data" / "GoodMod.ba2").is_file())
        self.assertTrue((inst_dir / "Data" / "GoodMod" / "settings.json").is_file())
        self.assertTrue((inst_dir / "Data" / "XSCAL" / "Plugins" / "SmartDoc.dll").is_file())
        self.assertTrue((inst_dir / "game_root" / "dxgi.dll").is_file())
        self.assertTrue((inst_dir / "inis" / "Fallout76Custom.ini").is_file())
        self.assertTrue((inst_dir / "inis" / "Fallout76Prefs.ini").is_file())
        self.assertTrue((inst_dir / "instance_manifest.json").is_file())
        self.assertTrue((inst_dir / "load_order_snapshot.json").is_file())
        mf = json.loads((inst_dir / "instance_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(mf["load_order"], order)

        # 2. Xbox / Game Pass copy (INI translation + backups + record cloning)
        xbox_root = self.root / "XboxGames" / "Fallout 76" / "Content"
        xbox_data = xbox_root / "Data"
        xbox_data.mkdir(parents=True)
        xbox_ini = self.root / "MyGames" / "Project76Custom.ini"
        xbox_prefs = self.root / "MyGames" / "Project76Prefs.ini"
        xbox_ini.write_text("[Archive]\nsResourceIndexFileList=OldXbox.ba2\n", encoding="utf-8")
        xbox_prefs.write_text("[Display]\niSize W=1280\niSize H=720\n", encoding="utf-8")
        (xbox_data / "GoodMod.ba2").write_bytes(b"BTDX_OLD_XBOX___")

        gp_dir, gp_ini = find_xbox_target(
            [GameProfile(id="gp", name="Game Pass", edition="gamepass", game_data_dir=str(xbox_data), ini_path=str(xbox_ini))]
        )
        self.assertEqual(gp_dir, str(xbox_data))
        self.assertEqual(gp_ini, str(xbox_ini))

        x_plan = build_instance_copy_plan(
            self.steam_data,
            self.steam_ini,
            order,
            mode="xbox",
            target_dir=xbox_data,
            target_ini_path=xbox_ini,
            records=recs,
        )
        self.assertTrue(any("Game Pass" in w for w in x_plan.warnings))
        x_res = execute_instance_copy(x_plan, x_plan.items, backup_existing=True, registry_path=self.reg_path)
        self.assertEqual(x_res.errors, [])
        self.assertIn("GoodMod.ba2", xbox_ini.read_text(encoding="utf-8"))
        self.assertIn("iSize W=2560", xbox_prefs.read_text(encoding="utf-8"))
        self.assertTrue(list(xbox_ini.parent.glob("Project76Custom.ini.*.bak")))
        self.assertTrue(list((xbox_root / "_OwlManager76_Backups").rglob("GoodMod.ba2")))
        # Cloned mod record exists for Xbox Data dir
        recs_after = load_mod_registry(self.reg_path)
        self.assertIsNotNone(find_mod_record_for_target(recs_after, "GoodMod.ba2", xbox_data))

    def test_scan_broken_mods_and_auto_fixes(self) -> None:
        # Introduce every category of issue
        (self.steam_data / "Corrupt.ba2").write_bytes(b"NOTBTDX0000000000")
        (self.steam_data / "Data" / "Nested").mkdir(parents=True)
        (self.steam_data / "Data" / "Nested" / "oops.txt").write_text("bad", encoding="utf-8")
        (self.steam_root / "RootMod.ba2").write_bytes(b"BTDX\x01\x00\x00\x00" + b"\x00" * 24)
        (self.steam_data / "dxgi.dll").write_bytes(b"MZwrong")
        (self.steam_data / "SeventySix_en.strings").write_bytes(b"STR")
        bad_plug_dir = self.steam_data / "Plugins"
        bad_plug_dir.mkdir()
        (bad_plug_dir / "Lost.dll").write_bytes(b"MZlost")
        (self.steam_data / "GoodMod" / "settings.new.json").write_text('{"new": 1}', encoding="utf-8")
        self.steam_ini.write_text(
            "[Archive]\nsResourceIndexFileList=GoodMod.ba2,Corrupt.ba2,Missing.ba2\n"
            "bInvalidateOlderFiles=0\nsResourceDataDirsFinal=STRINGS\\\n",
            encoding="utf-8",
        )
        # Missing tracked config
        record_mod_install(
            self.steam_data,
            InstallResult(
                installed_ba2s=["GoodMod.ba2"],
                installed_configs=["Data/GoodMod/missing_cfg.json"],
                sidecar_configs=["Data/GoodMod/settings.new.json"],
            ),
            display_name="Good Mod",
            archive_name="GoodMod.zip",
            registry_path=self.reg_path,
        )
        recs = load_mod_registry(self.reg_path)
        order = ["GoodMod.ba2", "Corrupt.ba2", "Missing.ba2"]
        issues = scan_broken_mods(self.steam_data, self.steam_ini, order, recs)
        codes = {i.code for i in issues}
        actions = {i.fix_action for i in issues}
        self.assertIn("missing_ba2", codes)
        self.assertIn("corrupt_ba2", codes)
        self.assertIn("wrong_placement", codes)
        self.assertIn("missing_invalidation", codes)
        self.assertIn("missing_config", codes)
        self.assertIn("sidecar_config", codes)
        self.assertIn("flatten_data_data", actions)
        self.assertIn("move_root_ba2", actions)
        self.assertIn("move_data_xscal_core", actions)
        self.assertIn("move_loose_strings", actions)
        self.assertIn("relocate_xscal_dlls", actions)
        self.assertIn("repair_ini_invalidation", actions)

        # Apply all safe auto-fixes
        for iss in issues:
            if iss.auto_fixable:
                fix_broken_mod_issue(iss, self.steam_data, self.steam_ini)
        self.assertTrue((self.steam_data / "RootMod.ba2").is_file())
        self.assertTrue((self.steam_data / "Strings" / "SeventySix_en.strings").is_file())
        self.assertTrue((self.steam_data / "XSCAL" / "Plugins" / "Lost.dll").is_file())
        self.assertFalse((self.steam_data / "dxgi.dll").exists())
        self.assertFalse((self.steam_data / "Data").exists())
        self.assertIn("bInvalidateOlderFiles=1", self.steam_ini.read_text(encoding="utf-8"))

        # Check xScal missing core & missing AddressLibrary detectors
        (self.steam_root / "dxgi.dll").unlink()
        iss_no_core = scan_broken_mods(self.steam_data, self.steam_ini, ["GoodMod.ba2"], [])
        self.assertIn("xscal_missing_core", {i.code for i in iss_no_core})
        (self.steam_root / "dxgi.dll").write_bytes(b"MZdxgi")
        (self.steam_data / "XSCAL" / "AddressLibrary" / "version-steam.bin").unlink()
        iss_no_addr = scan_broken_mods(self.steam_data, self.steam_ini, ["GoodMod.ba2"], [])
        self.assertIn("xscal_missing_addrlib", {i.code for i in iss_no_addr})


class ModStateUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="owl_ms_ui_")
        self.root = Path(self._tmp.name)
        self.game_root = self.root / "FO76"
        self.data_dir = self.game_root / "Data"
        self.data_dir.mkdir(parents=True)
        (self.data_dir / "GoodMod.ba2").write_bytes(b"BTDX\x01\x00\x00\x00" + b"\x00" * 32)
        self.ini = self.root / "Fallout76Custom.ini"
        self.ini.write_text(
            "[Archive]\nsResourceIndexFileList=GoodMod.ba2\nbInvalidateOlderFiles=1\nsResourceDataDirsFinal=\n",
            encoding="utf-8",
        )
        self.reg_path = self.root / "mod_registry.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_window(self, keep_policy: str = "ask") -> OwlManager76Window:
        cfg = AppConfig(
            game_data_dir=str(self.data_dir),
            ini_path=str(self.ini),
            auto_check_updates=False,
            update_consent_asked=True,
            archive_keep_policy=keep_policy,
        )
        with mock.patch("owlmanager76.qt_gui.load_config", return_value=cfg), mock.patch(
            "owlmanager76.qt_gui.save_config"
        ), mock.patch("owlmanager76.mod_state.get_mod_registry_file", return_value=self.reg_path), mock.patch.object(
            OwlManager76Window, "_run_browse"
        ):
            return OwlManager76Window(self.app)

    def test_buttons_health_badge_and_archive_keep_policies(self) -> None:
        win = self._make_window(keep_policy="keep")
        try:
            self.assertTrue(hasattr(win, "btn_copy_xbox"))
            self.assertTrue(hasattr(win, "btn_save_instance"))
            self.assertTrue(hasattr(win, "btn_gdrive_placeholder"))
            self.assertIn("Healthy", win.btn_health_check.text())

            # Introduce broken placement and refresh health badge
            (self.game_root / "Oops.ba2").write_bytes(b"BTDX\x01\x00\x00\x00" + b"\x00" * 24)
            with mock.patch("owlmanager76.mod_state.get_mod_registry_file", return_value=self.reg_path):
                win._refresh_broken_mods_badge()
            self.assertIn("Broken", win.btn_health_check.text())

            # Test keep vs delete policies
            arch = self.root / "dl.zip"
            arch.write_bytes(b"PK\x03\x04")
            self.assertTrue(win._ask_keep_mod_archive([arch]))
            self.assertTrue(arch.is_file())

            win.cfg.archive_keep_policy = "delete"
            self.assertFalse(win._ask_keep_mod_archive([arch]))
            self.assertFalse(arch.exists())
        finally:
            win.close()

    def test_qss_new_buttons_and_no_forbidden_props(self) -> None:
        forbidden = ("line-height", "box-sizing", "backdrop-filter")
        for mode in ("system", "light", "dark", "mojave", "amoled"):
            qss, _pal = build_qss(mode)
            for sel in ("#btnXboxCopy", "#btnHealthOk", "#btnHealthWarn"):
                self.assertIn(sel, qss)
            for bad in forbidden:
                self.assertNotIn(bad, qss)


if __name__ == "__main__":
    unittest.main()
