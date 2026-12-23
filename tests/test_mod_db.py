"""Tests for the embedded Fallout 76 Nexus mod fingerprint DB, linker, and My Mods UI."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QDialog, QLineEdit

from owlmanager76.config import AppConfig
from owlmanager76.mod_db import (
    EmbeddedModDatabase,
    find_embedded_mod_db,
    live_lookup_file_on_nexus,
    normalize_mod_name,
    normalize_mod_stem,
)
from owlmanager76.mod_state import (
    InstalledModRecord,
    link_existing_mods_to_registry,
    load_mod_registry,
    save_mod_registry,
)
from owlmanager76.qt_gui import OwlManager76Window


def _build_synthetic_db(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("CREATE TABLE db_meta (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute(
            """
            CREATE TABLE mods (
                mod_id INTEGER PRIMARY KEY, name TEXT, name_norm TEXT, author TEXT, uploader TEXT,
                category TEXT, version TEXT, endorsements INTEGER, downloads INTEGER, updated_at TEXT, summary TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE mod_files (
                file_name_lower TEXT, file_name TEXT, stem_norm TEXT, ext TEXT,
                mod_id INTEGER, file_id INTEGER, file_size INTEGER, is_xscal INTEGER
            )
            """
        )
        conn.executemany(
            "INSERT INTO mods VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (3231, "BetterFishing", "betterfishing", "owlyyy", "owlyyyyy", "Gameplay", "0.2", 515, 10000, "2026-01-01", "Fishing QoL."),
                (9001, "Alpha Tool", "alphatool", "authorA", "authorA", "Utilities", "1.0", 200, 3000, "2026-02-01", "Tool A."),
                (9002, "Alpha Tool Alt", "alphatoolalt", "authorB", "authorB", "Utilities", "1.0", 50, 900, "2026-02-02", "Tool B."),
                (4183, "xScal - Fallout76 Scaleform Extender", "xscalfallout76scaleformextender", "DCHoaxer", "DCHoaxer", "Utilities", "1.0", 100, 5000, "2026-10-01", "Scaleform extender."),
            ],
        )
        conn.executemany(
            "INSERT INTO mod_files VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("betterfishing.ba2", "BetterFishing.ba2", "betterfishing", ".ba2", 3231, 17214, 70378, 0),
                ("shared.ba2", "Shared.ba2", "shared", ".ba2", 9001, 101, 1111, 0),
                ("shared.ba2", "Shared.ba2", "shared", ".ba2", 9002, 102, 2222, 0),
            ],
        )
        conn.executemany(
            "INSERT INTO db_meta VALUES (?, ?)",
            [("schema_version", "1"), ("mod_count", "4"), ("file_count", "3")],
        )
        conn.commit()
    finally:
        conn.close()


class SyntheticModDbTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="owl_mod_db_")
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "test_mod_db.sqlite"
        self.cache_path = self.root / "live_cache.json"
        self.reg_path = self.root / "mod_registry.json"
        _build_synthetic_db(self.db_path)
        self.db = EmbeddedModDatabase(db_path=self.db_path, cache_path=self.cache_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_normalization_helpers(self) -> None:
        self.assertEqual(normalize_mod_stem("*BetterFishing.ba2"), "betterfishing")
        self.assertEqual(normalize_mod_stem("InventOmaticStash-UO.ba2"), "inventomaticstash")
        self.assertEqual(normalize_mod_stem("TexLite_1K.ba2"), "texlite")
        self.assertEqual(normalize_mod_stem("Heartbags-M.ba2"), "heartbags")
        self.assertEqual(normalize_mod_stem("SmartDoc.dll.disabled"), "smartdoc")
        self.assertEqual(normalize_mod_name("Godd Howard - v2!"), "goddhowardv2")

    def test_match_ranking_exact_size_vs_exact_file_vs_stem_and_dxgi(self) -> None:
        # Exact Size beats higher-endorsed Exact File
        hits_sz = self.db.match_file("Shared.ba2", file_size=2222)
        self.assertEqual(hits_sz[0].mod_id, 9002)
        self.assertEqual(hits_sz[0].match_kind, "Exact Size")
        self.assertEqual(hits_sz[0].confidence, 100)
        self.assertEqual(hits_sz[1].mod_id, 9001)
        self.assertEqual(hits_sz[1].match_kind, "Exact File")

        # Unique Exact File without size
        hits_ex = self.db.match_file("BetterFishing.ba2", file_size=0)
        self.assertEqual(hits_ex[0].mod_id, 3231)
        self.assertEqual(hits_ex[0].match_kind, "Exact File")
        self.assertEqual(hits_ex[0].confidence, 92)

        # Stem match on variant suffix
        hits_stem = self.db.match_file("BetterFishing_2K.ba2", file_size=0)
        self.assertEqual(hits_stem[0].mod_id, 3231)
        self.assertEqual(hits_stem[0].match_kind, "Stem Match")
        self.assertEqual(hits_stem[0].confidence, 78)

        # dxgi.dll special case -> xScal #4183
        hits_dx = self.db.match_file("dxgi.dll", target_kind="dll")
        self.assertEqual(hits_dx[0].mod_id, 4183)
        self.assertEqual(hits_dx[0].confidence, 95)

    def test_link_existing_mods_groups_and_preserves_metadata(self) -> None:
        data_dir = self.root / "Fallout76" / "Data"
        data_dir.mkdir(parents=True)
        existing = InstalledModRecord(
            record_id="nexus:3231",
            display_name="BetterFishing",
            nexus_mod_id=3231,
            nexus_file_id=17214,
            archive_path=r"C:\kept\BetterFishing.zip",
            archive_kept=True,
            game_data_dir=str(data_dir),
            ba2_files=["BetterFishing.ba2"],
            expected_configs=["BetterFishing.json"],
            config_files=["BetterFishing.json"],
            backup_stamp="20261220_010101",
        )
        save_mod_registry([existing], self.reg_path)

        cnt = link_existing_mods_to_registry(
            data_dir,
            [
                {"nexus_mod_id": 3231, "display_name": "BetterFishing", "target_name": "BetterFishing_Alt.ba2", "target_kind": "ba2"},
                {"nexus_mod_id": 4183, "display_name": "xScal", "target_name": "dxgi.dll", "target_kind": "dll"},
                {"nexus_mod_id": 4183, "display_name": "xScal", "target_name": "XSCAL/Plugins/SmartDoc.dll", "target_kind": "xscal"},
            ],
            registry_path=self.reg_path,
        )
        self.assertEqual(cnt, 2)
        loaded = load_mod_registry(self.reg_path)
        by_id = {r.nexus_mod_id: r for r in loaded}
        self.assertEqual(by_id[3231].ba2_files, ["BetterFishing.ba2", "BetterFishing_Alt.ba2"])
        self.assertTrue(by_id[3231].archive_kept)
        self.assertEqual(by_id[3231].expected_configs, ["BetterFishing.json"])
        self.assertEqual(by_id[3231].backup_stamp, "20261220_010101")
        self.assertEqual(by_id[4183].dll_files, ["dxgi.dll"])
        self.assertEqual(by_id[4183].xscal_plugins, ["XSCAL/Plugins/SmartDoc.dll"])

    def test_live_lookup_caches_result(self) -> None:
        def _fake_gql(query: str, variables: dict[str, object], api_key: str = "") -> dict[str, object]:
            if "modFileContents" in query:
                return {"modFileContents": {"nodes": [{"fileId": 999, "modId": 3231, "fileName": "BrandNew.ba2", "fileSize": 1234}]}}
            return {"mods": {"nodes": []}}

        with mock.patch("owlmanager76.mod_db._request_graphql", side_effect=_fake_gql):
            hits = live_lookup_file_on_nexus("BrandNew.ba2", file_size=1234, db=self.db)

        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].mod_id, 3231)
        self.assertEqual(hits[0].match_kind, "Exact Size")
        self.assertTrue(self.cache_path.is_file())
        cached = self.db.match_file("BrandNew.ba2", file_size=1234)
        self.assertEqual(cached[0].mod_id, 3231)


class RealEmbeddedModDbTests(unittest.TestCase):
    def test_embedded_sqlite_bundle_integrity_and_spot_checks(self) -> None:
        path = find_embedded_mod_db()
        self.assertIsNotNone(path, "assets/f76_mod_db.sqlite must exist")
        db = EmbeddedModDatabase(db_path=path)
        meta = db.meta()
        self.assertGreaterEqual(int(meta.get("mod_count", "0")), 3000)
        self.assertGreaterEqual(int(meta.get("file_count", "0")), 10000)

        for fname, expected_mid in (
            ("BetterFishing.ba2", 3231),
            ("UniMap.ba2", 1534),
            ("TexLite_1K.ba2", 896),
            ("HUDModLoader.ba2", 3144),
            ("dxgi.dll", 4183),
        ):
            with self.subTest(fname=fname):
                hits = db.match_file(fname)
                self.assertTrue(hits, f"No embedded DB hit for {fname}")
                self.assertEqual(hits[0].mod_id, expected_mid)

        m2763 = db.get_mod(2763)
        self.assertIsNotNone(m2763)
        assert m2763 is not None
        self.assertIn("Godd Howard", m2763.name)


class MyModsEmbeddedDbUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="owl_mod_db_ui_")
        self.root = Path(self._tmp.name)
        self.game_root = self.root / "Fallout76"
        self.data_dir = self.game_root / "Data"
        self.data_dir.mkdir(parents=True)
        (self.data_dir / "BetterFishing.ba2").write_bytes(b"BTDX1")
        self.ini_path = self.root / "Fallout76Custom.ini"
        self.ini_path.write_text("[Archive]\nsResourceIndexFileList=BetterFishing.ba2\n", encoding="utf-8")
        self.reg_path = self.root / "mod_registry.json"
        self.cfg = AppConfig(
            game_data_dir=str(self.data_dir),
            ini_path=str(self.ini_path),
            auto_check_updates=False,
            update_consent_asked=True,
            ui_mode="advanced",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_order_tree_col6_shows_matched_then_linked_and_reinstall_prefills_id(self) -> None:
        with mock.patch("owlmanager76.qt_gui.load_config", return_value=self.cfg), mock.patch(
            "owlmanager76.qt_gui.save_config"
        ), mock.patch("owlmanager76.mod_state.get_mod_registry_file", return_value=self.reg_path), mock.patch.object(
            OwlManager76Window, "_run_browse"
        ):
            win = OwlManager76Window(self.app)
            self.addCleanup(win.close)
            self.assertEqual(win.order_tree.columnCount(), 7)
            it = win.order_tree.topLevelItem(0)
            self.assertIsNotNone(it)
            assert it is not None
            self.assertIn("⚡", it.text(6))
            self.assertIn("#3231", it.text(6))
            self.assertEqual(it.data(6, 256), 3231)  # Qt.ItemDataRole.UserRole == 256

            # Persist link -> column 6 becomes ✓ Linked
            link_existing_mods_to_registry(
                self.data_dir,
                [{"nexus_mod_id": 3231, "display_name": "BetterFishing", "target_name": "BetterFishing.ba2", "target_kind": "ba2"}],
                registry_path=self.reg_path,
            )
            win._render_load_order_list()
            it2 = win.order_tree.topLevelItem(0)
            assert it2 is not None
            self.assertIn("✓", it2.text(6))
            self.assertIn("#3231", it2.text(6))

            # Clear registry and ensure Reinstall dialog still pre-fills #3231 from embedded DB
            self.reg_path.unlink()
            captured_ids: list[str] = []

            def _capture_exec(dlg: QDialog) -> int:
                for ed in dlg.findChildren(QLineEdit):
                    if ed.text().strip().isdigit():
                        captured_ids.append(ed.text().strip())
                return 0

            with mock.patch.object(QDialog, "exec", new=_capture_exec):
                win._open_reinstall_mod_dialog("BetterFishing.ba2")
            self.assertIn("3231", captured_ids)


if __name__ == "__main__":
    unittest.main()
