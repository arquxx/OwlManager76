"""Tests for mod update alerts, the mod database refresh and the Updates window."""

from __future__ import annotations

import datetime as dt
import os
import re
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from owlmanager76 import config as cfg_mod
from owlmanager76 import mod_db, mod_updates
from owlmanager76.config import AppConfig
from owlmanager76.mod_db import EmbeddedModDatabase
from owlmanager76.mod_state import InstalledModRecord
from owlmanager76.mod_updates import (
    DatabaseStatus,
    InstalledMod,
    ModUpdate,
    ModUpdateReport,
    NexusFile,
    RefreshCancelled,
    check_mod_updates,
    compare,
    find_installed_mods,
    newer_file,
    refresh_database,
)
from owlmanager76.mod_updates_ui import UpdatesDialog
from owlmanager76.nexus_api import NexusAPIError
from owlmanager76.qt_gui import OwlManager76Window


def _f(file_id: int, name: str, category: str = "MAIN", version: str = "", uploaded: int = 0) -> NexusFile:
    return NexusFile(file_id, name, version, category, uploaded)


def build_db(path: Path, built_at: str = "2026-12-20T00:00:00+00:00") -> EmbeddedModDatabase:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE db_meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute(
        "CREATE TABLE mods (mod_id INTEGER PRIMARY KEY, name TEXT, name_norm TEXT, author TEXT, uploader TEXT, "
        "category TEXT, version TEXT, endorsements INTEGER, downloads INTEGER, updated_at TEXT, summary TEXT)"
    )
    conn.execute(
        "CREATE TABLE mod_files (file_name_lower TEXT, file_name TEXT, stem_norm TEXT, ext TEXT, "
        "mod_id INTEGER, file_id INTEGER, file_size INTEGER, is_xscal INTEGER)"
    )
    conn.executemany(
        "INSERT INTO mods VALUES (?, ?, ?, '', '', '', '1.0', 1, 1, '2026-01-01', '')",
        [(10, "Fish", "fish"), (20, "Map", "map"), (30, "Copy", "copy")],
    )
    conn.executemany(
        "INSERT INTO mod_files VALUES (?, ?, ?, '.ba2', ?, ?, ?, 0)",
        [
            ("fish.ba2", "Fish.ba2", "fish", 10, 100, 5),
            ("fish.ba2", "Fish.ba2", "fish", 10, 110, 6),
            ("map.ba2", "Map.ba2", "map", 20, 200, 7),
            ("shared.ba2", "Shared.ba2", "shared", 20, 201, 8),
            ("shared.ba2", "Shared.ba2", "shared", 30, 300, 8),
        ],
    )
    conn.executemany("INSERT INTO db_meta VALUES (?, ?)", [("schema_version", "1"), ("built_at", built_at), ("mod_count", "3")])
    conn.commit()
    conn.close()
    return EmbeddedModDatabase(path, path.with_name("live.json"))


class NewerFileTests(unittest.TestCase):
    def test_same_file_with_a_new_version(self) -> None:
        files = [_f(1, "Fish v1.2", "OLD_VERSION"), _f(5, "Fish v1.3"), _f(6, "Fish 4K v1.3")]
        self.assertEqual(newer_file(1, files), (files[1], True))

    def test_newest_file_is_up_to_date(self) -> None:
        self.assertIsNone(newer_file(5, [_f(1, "Fish", "OLD_VERSION"), _f(5, "Fish")]))

    def test_another_variant_is_not_an_update(self) -> None:
        self.assertIsNone(newer_file(1, [_f(1, "Textures 2K"), _f(2, "Textures 4K"), _f(3, "Patch", "OPTIONAL")]))

    def test_versions_share_a_group_even_when_renamed(self) -> None:
        files = [
            NexusFile(1, "Old name", "1", "OLD_VERSION", group=7),
            NexusFile(2, "New name", "2", "MAIN", group=7),
            NexusFile(3, "Old name", "9", "MAIN", group=8),
        ]
        self.assertEqual(newer_file(1, files), (files[1], True))

    def test_test_build_is_not_the_next_version(self) -> None:
        files = [NexusFile(1, "Fish", "1", "MAIN", group=7), NexusFile(2, "Fish - TEST", "2", "OPTIONAL", group=7)]
        self.assertIsNone(newer_file(1, files))

    def test_archived_newer_file_is_not_offered(self) -> None:
        self.assertIsNone(newer_file(1, [_f(1, "Fish"), _f(2, "Fish", "ARCHIVED"), _f(3, "Fish", "")]))

    def test_author_links_are_followed_to_the_end(self) -> None:
        files = [_f(1, "A", "OLD_VERSION"), _f(2, "B", "OLD_VERSION"), _f(3, "C", "OPTIONAL"), _f(9, "D")]
        self.assertEqual(newer_file(1, files, {1: 2, 2: 3}), (files[2], True))
        self.assertEqual(newer_file(1, files, {1: 2, 2: 1}), (files[3], False))  # a loop must not hang

    def test_renamed_or_deleted_file_needs_confirmation(self) -> None:
        files = [_f(1, "Old name", "OLD_VERSION"), _f(5, "New name")]
        self.assertEqual(newer_file(1, files), (files[1], False))
        self.assertEqual(newer_file(2, files), (files[1], False))

    def test_browser_download_is_recognised_by_upload_time(self) -> None:
        files = [_f(1, "Fish", "OLD_VERSION", "1.0", 1700000000), _f(2, "Fish", "MAIN", "1.1", 1710000000)]
        known, update = compare(InstalledMod(10, "Fish", uploaded=1700000000), files)
        self.assertTrue(known)
        self.assertEqual((update.installed.version, update.newest.version), ("1.0", "1.1"))
        self.assertEqual(compare(InstalledMod(10, "Fish", uploaded=1), files), (False, None))


class InstalledModTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "Data"
        self.data.mkdir()
        self.db = build_db(self.root / "db.sqlite")

    def _put(self, name: str, size: int) -> None:
        (self.data / name).write_bytes(b"x" * size)

    def _record(self, **kw) -> InstalledModRecord:
        base = dict(record_id="nexus:10", display_name="Fish", nexus_mod_id=10, game_data_dir=str(self.data), ba2_files=["Fish.ba2"])
        return InstalledModRecord(**{**base, **kw})

    def test_unlinked_file_is_matched_by_name_and_size(self) -> None:
        self._put("Fish.ba2", 5)
        self.assertEqual([(m.mod_id, m.file_ids) for m in find_installed_mods(self.db, self.data, [], [])], [(10, {100})])

    def test_uncertain_files_are_left_out(self) -> None:
        self._put("Fish.ba2", 99)  # known name, unknown size
        self._put("Shared.ba2", 8)  # the same file in two mods
        self.assertEqual(find_installed_mods(self.db, self.data, [], []), [])

    def test_guessed_link_does_not_count_as_the_installed_version(self) -> None:
        self._put("Fish.ba2", 99)
        mods = find_installed_mods(self.db, self.data, [], [self._record(nexus_file_id=110)])
        self.assertEqual(mods[0].file_ids, set())

    def test_real_install_uses_its_recorded_file(self) -> None:
        self._put("Fish.ba2", 99)
        mods = find_installed_mods(self.db, self.data, [], [self._record(nexus_file_id=120, archive_name="Fish.zip")])
        self.assertEqual(mods[0].file_ids, {120})
        mods = find_installed_mods(self.db, self.data, [], [self._record(archive_name="Fish-10-1-2-1700000000 (1).zip")])
        self.assertEqual(mods[0].uploaded, 1700000000)

    def test_recorded_file_wins_over_an_older_one_with_the_same_archive(self) -> None:
        self._put("Fish.ba2", 6)  # listed in file 110, installed from 130, which Nexus has not listed yet
        mods = find_installed_mods(self.db, self.data, [], [self._record(nexus_file_id=130, archive_name="Fish.zip")])
        self.assertEqual(mods[0].file_ids, {110, 130})
        self.assertEqual(compare(mods[0], [_f(110, "Fish", "OLD_VERSION"), _f(130, "Fish")]), (True, None))

    def _check(self, **kw) -> ModUpdateReport:
        files = {10: [_f(100, "Fish 1.0", "OLD_VERSION", "1.0"), _f(130, "Fish 1.3", "MAIN", "1.3")]}
        with mock.patch.object(mod_updates, "fetch_mod_files", return_value=files), mock.patch.object(
            mod_updates, "database_status", return_value=DatabaseStatus("2026-12-20T00:00:00+00:00", 4)
        ):
            return check_mod_updates(self.db, self.data, [], [], **kw)

    def test_report_and_skipped_version(self) -> None:
        self._put("Fish.ba2", 5)
        report = self._check()
        self.assertEqual([(u.mod_id, u.newest.version) for u in report.updates], [(10, "1.3")])
        self.assertEqual((report.checked, report.database.changed_mods), (1, 4))
        self.assertEqual(self._check(skipped={"10": 130}).updates, [])
        self.assertEqual(len(self._check(skipped={"10": 129}).updates), 1)

    def test_network_failure_is_reported_not_shown_as_up_to_date(self) -> None:
        self._put("Fish.ba2", 5)
        with mock.patch.object(mod_updates, "_request_graphql", side_effect=NexusAPIError("offline")):
            report = check_mod_updates(self.db, self.data, [], [])
        self.assertEqual((report.checked, report.unknown), (0, []))
        self.assertIn("offline", report.errors)

    def test_falls_back_to_the_key_api(self) -> None:
        self._put("Fish.ba2", 5)
        files = [_f(100, "A", "OLD_VERSION"), _f(130, "B", "OPTIONAL")]
        with mock.patch.object(mod_updates, "_request_graphql", side_effect=NexusAPIError("x")), mock.patch.object(
            mod_updates, "_fetch_with_key", return_value=(files, {100: 130})
        ):
            report = check_mod_updates(self.db, self.data, [], [], api_key="k")
        self.assertEqual([u.newest.file_id for u in report.updates], [130])


class RefreshTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = build_db(self.root / "db.sqlite")
        self.target = self.root / "user" / "new.sqlite"

    def _graphql(self, query: str, variables: dict, **_kw) -> dict:
        """Mod 10 has 100 archives (two pages); mod 40 is new."""
        if "ChangedMods" in query:
            since = dt.datetime.fromtimestamp(int(variables["filter"]["updatedAt"][0]["value"]), dt.timezone.utc)
            self.assertEqual(since.date().isoformat(), "2026-11-20")  # reaches back past the Nexus listing delay
            nodes = [{"modId": 10, "name": "Fish", "version": "1.3"}, {"modId": 40, "name": "New one", "uploader": None}]
            return {"mods": {"totalCount": 2, "nodes": nodes}}
        out = {}
        for alias, ext, mid, offset in re.findall(
            r'(q\d+): modFileContents.*?value: "(\.\w+)".*?modId: \[\{value: (\d+).*?offset: (\d+)', query
        ):
            names = [f"a{i}.ba2" for i in range(100)] if (mid, ext) == ("10", ".ba2") else []
            page = names[int(offset) : int(offset) + 80]
            nodes = [{"fileId": 130, "modId": int(mid), "fileName": n, "fileSize": 9} for n in page]
            if (mid, ext, offset) == ("40", ".dll", "0"):
                nodes, names = [{"fileId": 400, "modId": 40, "fileName": "dxgi.dll", "fileSize": 3}], ["x"]
            out[alias] = {"totalCount": len(names), "nodes": nodes}
        return out

    def test_adds_changes_and_keeps_old_versions(self) -> None:
        with mock.patch.object(mod_updates, "_request_graphql", side_effect=self._graphql):
            self.assertEqual(refresh_database(self.db, target=self.target), 2)
        self.assertEqual(self.db.db_path, self.target)
        self.assertEqual(self.db.get_mod(40).name, "New one")
        self.assertEqual(self.db.get_mod(10).version, "1.3")
        self.assertEqual(self.db.file_id_for(10, "A99.ba2", 9), 130)
        self.assertEqual(self.db.file_id_for(10, "Fish.ba2", 5), 100)
        self.assertEqual(self.db.file_id_for(40, "dxgi.dll", 3), 400)
        self.assertEqual((self.db.meta()["mod_count"], self.db.meta()["file_count"]), ("4", "106"))
        self.assertGreater(self.db.meta()["built_at"], "2026-12-20T00:00:00+00:00")

    def test_failure_and_cancel_leave_the_old_list_in_use(self) -> None:
        cancel = threading.Event()
        cancel.set()
        with mock.patch.object(mod_updates, "_request_graphql", side_effect=self._graphql), self.assertRaises(RefreshCancelled):
            refresh_database(self.db, target=self.target, cancel=cancel)
        huge = {"mods": {"totalCount": 5000, "nodes": []}}
        with mock.patch.object(mod_updates, "_request_graphql", return_value=huge), self.assertRaises(NexusAPIError):
            refresh_database(self.db, target=self.target)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.db.db_path, self.root / "db.sqlite")

    def test_newest_database_wins(self) -> None:
        self.target.parent.mkdir()
        build_db(self.target, "2026-12-24T00:00:00+00:00")
        with mock.patch.object(mod_db, "find_embedded_mod_db", return_value=self.root / "db.sqlite"), mock.patch.object(
            mod_db, "updated_mod_db_path", return_value=self.target
        ):
            self.assertEqual(mod_db.find_current_mod_db(), self.target)
            conn = sqlite3.connect(self.target)
            conn.execute("UPDATE db_meta SET value = '2026-12-01T00:00:00+00:00' WHERE key = 'built_at'")
            conn.commit()
            conn.close()
            self.assertEqual(mod_db.find_current_mod_db(), self.root / "db.sqlite")
            self.target.write_bytes(b"damaged")
            self.assertEqual(mod_db.find_current_mod_db(), self.root / "db.sqlite")

    def test_only_an_old_list_is_worth_a_reminder(self) -> None:
        now = dt.datetime.now(dt.timezone.utc)
        self.assertFalse(DatabaseStatus((now - dt.timedelta(days=2)).isoformat(), 9).stale)
        self.assertTrue(DatabaseStatus((now - dt.timedelta(days=8)).isoformat(), 9).stale)
        self.assertFalse(DatabaseStatus((now - dt.timedelta(days=8)).isoformat(), 0).stale)


class UpdatesWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        ini = self.root / "Fallout76Custom.ini"
        ini.write_text("[Archive]\n", encoding="utf-8")
        cfg = AppConfig(game_data_dir=str(self.root), ini_path=str(ini), update_consent_asked=True)
        for patcher in (
            mock.patch("owlmanager76.qt_gui.load_config", return_value=cfg),
            mock.patch("owlmanager76.qt_gui.save_config"),
            mock.patch("owlmanager76.mod_updates_ui.save_config"),
            mock.patch("owlmanager76.qt_gui.load_mod_registry", return_value=[]),
            mock.patch.object(OwlManager76Window, "_run_browse"),
            mock.patch.dict(os.environ, {"NEXUS_API_KEY": ""}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.win = OwlManager76Window(self.app)
        self.addCleanup(self.win.close)
        self.fish = ModUpdate(10, "Fish", _f(1, "Fish", version="1.0"), _f(2, "Fish", version="1.1"), True)
        self.map = ModUpdate(20, "Map", _f(3, "Map", version="1"), _f(4, "Chart", version="2"), False)
        self.win._mod_update_report = ModUpdateReport(
            updates=[self.fish, self.map],
            checked=5,
            checked_at="2026-12-24T10:00:00",
            database=DatabaseStatus(dt.datetime.now(dt.timezone.utc).isoformat(), 7),
        )

    def test_banner_lists_mods_and_clears(self) -> None:
        self.win._update_mod_banner()
        self.assertFalse(self.win.mod_update_banner.isHidden())
        self.assertIn("Fish, Map", self.win.lbl_mod_update_banner.text())
        self.win._drop_mod_updates({10, 20})
        self.assertTrue(self.win.mod_update_banner.isHidden())

    def test_alert_goes_away_after_installing(self) -> None:
        rec = InstalledModRecord("nexus:10", "Fish", nexus_mod_id=10, installed_at="2026-12-24T10:05:00")
        with mock.patch("owlmanager76.qt_gui.load_mod_registry", return_value=[rec]):
            self.win._forget_installed_mod_updates()
        self.assertEqual([u.mod_id for u in self.win._mod_update_report.updates], [20])

    def test_only_checked_mods_are_updated(self) -> None:
        dlg = UpdatesDialog(self.win)
        self.assertEqual(dlg.tree.topLevelItemCount(), 2)
        self.assertEqual(dlg.tree.topLevelItem(1).checkState(0), Qt.CheckState.Unchecked)  # not certain
        with mock.patch.object(self.win, "_get_mod_updates") as get:
            dlg.btn_get.click()
        get.assert_called_once_with([self.fish])

    def test_skip_remembers_the_version(self) -> None:
        dlg = UpdatesDialog(self.win)
        dlg.tree.topLevelItem(1).setCheckState(0, Qt.CheckState.Checked)
        dlg.btn_skip.click()
        self.assertEqual(self.win.cfg.skipped_mod_updates, {"10": 2, "20": 4})
        self.assertEqual(dlg.tree.topLevelItemCount(), 0)
        self.assertFalse(dlg.btn_get.isEnabled())

    def test_download_route_depends_on_key_and_certainty(self) -> None:
        with mock.patch.object(self.win, "_prompt_open_mods_in_browser") as browser, mock.patch.object(
            self.win, "_download_selected_pairs"
        ) as direct, mock.patch.object(self.win, "_run_batch_download") as choose:
            self.win._get_mod_updates([self.fish])
            self.assertEqual(browser.call_args.kwargs["file_id_map"], {10: 2})
            self.win._get_mod_updates([self.fish, self.map])
            self.assertEqual(browser.call_args.kwargs["file_id_map"], {10: 2})
            with mock.patch.dict(os.environ, {"NEXUS_API_KEY": "k"}):
                self.win._get_mod_updates([self.fish])
                direct.assert_called_once_with([(10, 2)], "fallout76", "k")
                self.win._get_mod_updates([self.fish, self.map])
                choose.assert_called_once_with([10, 20], None, game="fallout76")

    def test_settings_round_trip(self) -> None:
        cfg = AppConfig(auto_check_mod_updates=True, skipped_mod_updates={"10": 2})
        with mock.patch.object(cfg_mod, "CONFIG_PATH", self.root / "c.json"), mock.patch.object(
            cfg_mod, "LEGACY_CONFIG_PATH", self.root / "none.json"
        ):
            cfg_mod.save_config(cfg)
            loaded = cfg_mod.load_config()
        self.assertTrue(loaded.auto_check_mod_updates)
        self.assertEqual(loaded.skipped_mod_updates, {"10": 2})


if __name__ == "__main__":
    unittest.main()
