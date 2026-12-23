"""Tests for Nexus GraphQL v2 search fixes and Get Mods Easy/Advanced UI behavior."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QLabel, QPushButton

from owlmanager76.config import AppConfig
from owlmanager76.nexus_api import BrowseResult, ModSummary, browse_mods
from owlmanager76.qt_gui import OwlManager76Window


def _sample_mod_node(mod_id: int = 2763, updated_at: str = "2024-07-28T22:14:43Z") -> dict[str, object]:
    return {
        "modId": mod_id,
        "name": "Godd Howard but he is everywhere",
        "author": "owlyyy",
        "version": "1.0",
        "downloads": 96,
        "endorsements": 5,
        "fileSize": 1024,
        "createdAt": "2024-07-28T22:14:43Z",
        "updatedAt": updated_at,
        "adultContent": False,
        "summary": "Replaces generic paintings with Todd Howard.",
        "modCategory": {"name": "Models and Textures"},
    }


class NexusBrowseModsFilterTests(unittest.TestCase):
    def test_explicit_query_bypasses_stale_cutoff_and_uses_or_wildcard(self) -> None:
        captured: list[dict[str, object]] = []

        def _fake_gql(_query: str, variables: dict[str, object], api_key: str = "") -> dict[str, object]:
            captured.append(variables)
            return {
                "mods": {
                    "totalCount": 1,
                    "facetsData": {},
                    "nodes": [_sample_mod_node(2763, "2024-07-28T22:14:43Z")],
                }
            }

        with mock.patch("owlmanager76.nexus_api._request_graphql", side_effect=_fake_gql):
            res = browse_mods(query="Godd Howard", hide_obsolete=True)

        self.assertEqual([m.mod_id for m in res.items], [2763])
        flt = captured[0]["filter"]
        assert isinstance(flt, dict)
        self.assertNotIn("updatedAt", flt)
        self.assertEqual(flt["gameDomainName"], [{"value": "fallout76", "op": "EQUALS"}])
        or_block = flt["filter"][0]
        self.assertEqual(or_block["op"], "OR")
        self.assertEqual(or_block["name"], [{"value": "Godd Howard", "op": "WILDCARD"}])
        self.assertEqual(or_block["nameStemmed"], [{"value": "Godd Howard", "op": "EQUALS"}])
        self.assertEqual(or_block["author"], [{"value": "Godd Howard", "op": "WILDCARD"}])
        self.assertEqual(or_block["uploader"], [{"value": "Godd Howard", "op": "WILDCARD"}])

    def test_empty_browse_keeps_stale_cutoff_when_hide_obsolete(self) -> None:
        captured: list[dict[str, object]] = []

        def _fake_gql(_query: str, variables: dict[str, object], api_key: str = "") -> dict[str, object]:
            captured.append(variables)
            return {
                "mods": {
                    "totalCount": 1,
                    "facetsData": {},
                    "nodes": [_sample_mod_node(2763, "2024-07-28T22:14:43Z")],
                }
            }

        with mock.patch("owlmanager76.nexus_api._request_graphql", side_effect=_fake_gql):
            res = browse_mods(query="", hide_obsolete=True)

        flt = captured[0]["filter"]
        assert isinstance(flt, dict)
        self.assertIn("updatedAt", flt)
        self.assertEqual(res.items, [])

    def test_direct_url_and_id_use_game_id_and_mod_id_without_filters(self) -> None:
        for raw in ("https://www.nexusmods.com/fallout76/mods/2763", "2763", "#2763"):
            with self.subTest(raw=raw):
                captured: list[dict[str, object]] = []

                def _fake_gql(_query: str, variables: dict[str, object], api_key: str = "") -> dict[str, object]:
                    captured.append(variables)
                    return {
                        "mods": {
                            "totalCount": 1,
                            "facetsData": {},
                            "nodes": [_sample_mod_node(2763, "2024-07-28T22:14:43Z")],
                        }
                    }

                with mock.patch("owlmanager76.nexus_api._request_graphql", side_effect=_fake_gql):
                    res = browse_mods(
                        query=raw,
                        category="User Interface",
                        min_endorsements=500,
                        updated_within_days=30,
                        hide_adult=True,
                        hide_obsolete=True,
                    )

                self.assertEqual([m.mod_id for m in res.items], [2763])
                flt = captured[0]["filter"]
                self.assertEqual(
                    flt,
                    {
                        "gameId": [{"value": "2590", "op": "EQUALS"}],
                        "modId": [{"value": "2763", "op": "EQUALS"}],
                    },
                )

    def test_author_filter_uses_wildcard(self) -> None:
        captured: list[dict[str, object]] = []

        def _fake_gql(_query: str, variables: dict[str, object], api_key: str = "") -> dict[str, object]:
            captured.append(variables)
            return {
                "mods": {
                    "totalCount": 1,
                    "facetsData": {},
                    "nodes": [_sample_mod_node(2763, "2024-07-28T22:14:43Z")],
                }
            }

        with mock.patch("owlmanager76.nexus_api._request_graphql", side_effect=_fake_gql):
            res = browse_mods(author="owlyyy", hide_obsolete=True)

        self.assertEqual([m.mod_id for m in res.items], [2763])
        flt = captured[0]["filter"]
        assert isinstance(flt, dict)
        self.assertNotIn("updatedAt", flt)
        self.assertEqual(
            flt["filter"],
            [
                {
                    "op": "OR",
                    "author": [{"value": "owlyyy", "op": "WILDCARD"}],
                    "uploader": [{"value": "owlyyy", "op": "WILDCARD"}],
                }
            ],
        )


class GetModsUiSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="owl_search_ui_")
        self.root = Path(self._tmp.name)
        self.game_dir = self.root / "Fallout76"
        self.data_dir = self.game_dir / "Data"
        self.data_dir.mkdir(parents=True)
        self.ini_path = self.root / "Fallout76Custom.ini"
        self.ini_path.write_text("[Archive]\nsResourceIndexFileList=\n", encoding="utf-8")
        self.cfg = AppConfig(
            game_data_dir=str(self.data_dir),
            ini_path=str(self.ini_path),
            ui_mode="easy",
            update_consent_asked=True,
            auto_check_updates=False,
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_window(self) -> tuple[OwlManager76Window, list[dict[str, object]]]:
        calls: list[dict[str, object]] = []

        def _fake_browse(**kwargs: object) -> BrowseResult:
            calls.append(kwargs)
            q = str(kwargs.get("query") or "")
            if q == "Godd Howard":
                item = ModSummary(
                    mod_id=2763,
                    name="Godd Howard but he is everywhere",
                    author="owlyyy",
                    version="1.0",
                    category="Models and Textures",
                    downloads=96,
                    endorsements=5,
                    file_size_kb=1024,
                    created_at="2024-07-28T22:14:43Z",
                    updated_at="2024-07-28T22:14:43Z",
                    adult_content=False,
                    summary="Replaces paintings with Todd Howard.",
                    tier="Stale",
                    days_since_update=874,
                )
                return BrowseResult(total_count=1, items=[item], categories={})
            return BrowseResult(total_count=0, items=[], categories={})

        def _sync_bg(self_win: OwlManager76Window, fn, on_ok, label: str, with_progress: bool = False, on_err=None) -> None:
            try:
                res = fn()
            except Exception as exc:
                if on_err is not None:
                    on_err(exc)
                return
            on_ok(res)

        patches = [
            mock.patch("owlmanager76.qt_gui.load_config", return_value=self.cfg),
            mock.patch("owlmanager76.qt_gui.save_config"),
            mock.patch("owlmanager76.qt_gui.browse_mods", side_effect=_fake_browse),
            mock.patch.object(OwlManager76Window, "_run_bg", new=_sync_bg),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        win = OwlManager76Window(self.app)
        self.addCleanup(win.close)
        return win, calls

    def test_easy_mode_search_exits_featured_and_ignores_hidden_adv_filters(self) -> None:
        win, calls = self._make_window()
        calls.clear()

        # Set hidden Advanced filters that previously broke Easy Mode searches
        win.browse_tier.setCurrentText("Active Giant")
        win.browse_min_end.setText("9999")
        win.browse_updated.setCurrentText("Last 7 days")
        win.browse_author.setText("someone_else")
        win.chk_hide_obs.setChecked(True)

        # Enter ★ Featured category, then search for "Godd Howard"
        idx_feat = win.browse_cat.findText("★ Featured")
        self.assertGreaterEqual(idx_feat, 0)
        win.browse_cat.setCurrentIndex(idx_feat)

        calls.clear()
        win.browse_query.setText("Godd Howard")
        win._run_browse(reset_page=True)

        self.assertEqual(win.browse_cat.currentIndex(), 0)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["query"], "Godd Howard")
        self.assertEqual(calls[0]["author"], "")
        self.assertEqual(calls[0]["min_endorsements"], 0)
        self.assertEqual(calls[0]["updated_within_days"], 0)
        self.assertFalse(calls[0]["hide_obsolete"])
        self.assertEqual([m.mod_id for m in win._easy_browse_rows], [2763])

        labels = [w.text() for w in win.findChildren(QLabel)]
        self.assertTrue(any("Godd Howard" in txt for txt in labels))

    def test_easy_mode_empty_result_shows_no_mods_found_not_loading(self) -> None:
        win, _calls = self._make_window()
        win.browse_query.setText("definitely_nonexistent_mod_xyz")
        win._run_browse(reset_page=True)

        labels = [w.text() for w in win.findChildren(QLabel)]
        self.assertTrue(any("No mods found" in txt for txt in labels))
        self.assertFalse(any("Loading mods..." in txt for txt in labels))
        btns = [b.text() for b in win.findChildren(QPushButton)]
        self.assertTrue(any("Search All Categories / Reset Filters" in t for t in btns))


if __name__ == "__main__":
    unittest.main()
