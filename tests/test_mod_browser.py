"""Tests for sorting, page size and keyboard shortcuts in the mod browser."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from owlmanager76 import config, nexus_api
from owlmanager76.config import AppConfig, load_config
from owlmanager76.nexus_api import BrowseResult, ModSummary, browse_mods, sort_mods
from owlmanager76.qt_gui import OwlManager76Window


def _mod(mod_id: int, **values: object) -> ModSummary:
    fields: dict[str, object] = dict(
        name=f"Mod {mod_id:03}", author=f"author {mod_id % 7}", version="1", category="Weapons", downloads=mod_id * 3,
        endorsements=mod_id, file_size_kb=mod_id, created_at="", updated_at="", adult_content=False, summary="",
        tier="Rising Star" if mod_id % 2 else "Niche", momentum_score=float(mod_id * 37 % 307),
    )
    fields.update(values)
    return ModSummary(mod_id=mod_id, **fields)  # type: ignore[arg-type]


class BrowseRequestTests(unittest.TestCase):
    def _browse(self, total: int, **kwargs: object) -> tuple[BrowseResult, list[dict]]:
        requests: list[dict] = []

        def _gql(_query: str, variables: dict, api_key: str = "") -> dict:
            requests.append(variables)
            first, count = variables["offset"], min(80, variables["count"])  # Nexus never returns more than 80
            nodes = [{"modId": i, "name": f"m{i}", "updatedAt": "2024-01-01T00:00:00Z"} for i in range(first, min(total, first + count))]
            return {"mods": {"totalCount": total, "facetsData": {}, "nodes": nodes}}

        with mock.patch.object(nexus_api, "_request_graphql", side_effect=_gql):
            return browse_mods(hide_obsolete=False, hide_mod_managers=False, **kwargs), requests  # type: ignore[arg-type]

    def test_more_than_80_mods_are_loaded_in_several_requests(self) -> None:
        res, requests = self._browse(1000, count=200, offset=200, include_categories=True)
        self.assertEqual([m.mod_id for m in res.items], list(range(200, 400)))
        self.assertEqual([(r["offset"], r["count"]) for r in requests], [(200, 80), (280, 80), (360, 40)])
        self.assertEqual([bool(r["facets"]) for r in requests], [True, False, False])

    def test_requests_stop_at_the_last_mod(self) -> None:
        res, requests = self._browse(100, count=400)
        self.assertEqual(len(res.items), 100)
        self.assertEqual(len(requests), 2)

    def test_sort_mods_follows_the_choice_and_can_be_reversed(self) -> None:
        mods = [_mod(2), _mod(3), _mod(1)]
        self.assertEqual([m.mod_id for m in sort_mods(mods, "Most Endorsed")], [3, 2, 1])
        self.assertEqual([m.mod_id for m in sort_mods(mods, "Name (A-Z)")], [1, 2, 3])
        self.assertEqual([m.mod_id for m in sort_mods(mods, "Name (A-Z)", descending=True)], [3, 2, 1])


class PageSizeConfigTests(unittest.TestCase):
    def test_saved_page_size_is_read_and_kept_in_range(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            for saved, expected in ((25, 25), (1, 5), (9999, 200), ("50", 40), (True, 40)):
                with self.subTest(saved=saved), mock.patch.object(config, "CONFIG_PATH", path):
                    path.write_text(json.dumps({"browse_page_size": saved}), encoding="utf-8")
                    self.assertEqual(load_config().browse_page_size, expected)


class ModBrowserWindowTests(unittest.TestCase):
    TOTAL = 300

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def _window(self, ui_mode: str = "advanced") -> OwlManager76Window:
        tmp = tempfile.TemporaryDirectory(prefix="owl_browser_")
        self.addCleanup(tmp.cleanup)
        ini = Path(tmp.name) / "Fallout76Custom.ini"
        ini.write_text("[Archive]\nsResourceIndexFileList=\n", encoding="utf-8")
        cfg = AppConfig(game_data_dir=tmp.name, ini_path=str(ini), ui_mode=ui_mode, update_consent_asked=True)
        self.calls: list[dict] = []
        self.offline = False

        def _browse(**kwargs) -> BrowseResult:
            self.calls.append(kwargs)
            if self.offline:
                raise OSError("offline")
            mods = [_mod(i) for i in range(1, self.TOTAL + 1)]
            mods = sort_mods(mods, kwargs["sort_label"], None if kwargs["sort_direction"] is None else kwargs["sort_direction"] == "DESC")
            return BrowseResult(self.TOTAL, mods[kwargs["offset"] : kwargs["offset"] + kwargs["count"]], {})

        def _sync(_win, fn, on_ok, _label, with_progress=False, on_err=None) -> None:
            try:
                res = fn()
            except OSError as exc:
                on_err(exc)
                return
            on_ok(res)

        self.save = mock.Mock()
        for patch in (
            mock.patch("owlmanager76.qt_gui.load_config", return_value=cfg),
            mock.patch("owlmanager76.qt_gui.save_config", self.save),
            mock.patch("owlmanager76.qt_gui.browse_mods", side_effect=_browse),
            mock.patch.object(OwlManager76Window, "_run_bg", new=_sync),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        win = OwlManager76Window(self.app)
        self.addCleanup(win.close)
        win._select_view("browse")
        win.show()
        win.activateWindow()
        QTest.qWaitForWindowActive(win)
        self.calls.clear()
        return win

    @staticmethod
    def _ids(win: OwlManager76Window) -> list[int]:
        return [int(win.browse_tree.topLevelItem(i).text(1)) for i in range(win.browse_tree.topLevelItemCount())]

    def test_column_click_sorts_all_results_and_second_click_reverses(self) -> None:
        win = self._window()
        header = win.browse_tree.header()
        header.sectionClicked.emit(3)
        self.assertEqual(self._ids(win)[:3], [1, 2, 3])
        self.assertEqual(self.calls[-1]["sort_label"], "Name (A-Z)")
        header.sectionClicked.emit(3)
        self.assertEqual(self._ids(win)[:3], [300, 299, 298])
        self.assertEqual(self.calls[-1]["sort_direction"], "DESC")
        titles = win.browse_tree.headerItem()
        self.assertEqual([titles.text(i) for i in range(11) if titles.text(i)[-1] in "↓↑"], ["Name ↓"])
        # A sort without a column shows no arrow, and the order from Nexus stays untouched
        win.browse_sort.setCurrentText("Smallest Size")
        self.assertEqual([titles.text(i) for i in range(11) if titles.text(i)[-1] in "↓↑"], [])
        self.assertEqual(self._ids(win)[:3], [1, 2, 3])

    def test_column_nexus_cannot_sort_arranges_only_the_page(self) -> None:
        win = self._window()
        before = set(self._ids(win))
        win.browse_tree.header().sectionClicked.emit(1)
        self.assertEqual(self._ids(win), sorted(before))
        self.assertEqual(self.calls, [])
        win.btn_sort_dir.click()
        self.assertEqual(self._ids(win), sorted(before, reverse=True))

    def test_momentum_and_standing_cover_every_page(self) -> None:
        win = self._window()
        win._apply_lens("rising")
        self.assertEqual(len(self.calls), 1)
        expected = [m.mod_id for m in sort_mods([_mod(i) for i in range(300, 0, -1) if i % 2], "Momentum (Rising)")]
        shown = self._ids(win)
        while win.btn_next.isEnabled():
            win._change_page(1)
            shown += self._ids(win)
        self.assertEqual(shown, expected)
        self.assertEqual(len(self.calls), 1)  # the other pages came from the list already loaded
        win._reload_browse()
        self.assertEqual(len(self.calls), 2)

    def test_leaving_featured_with_another_filter_searches_nexus_again(self) -> None:
        win = self._window()
        win._apply_lens("featured")
        self.assertEqual(self.calls, [])
        self.assertIn(4183, self._ids(win))
        win._apply_lens("all")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self._ids(win)[0], 300)

    def test_typed_page_size_is_used_saved_and_keeps_the_place(self) -> None:
        win = self._window()
        win._change_page(2)  # mods 220 to 181
        self.calls.clear()
        win.browse_page_size.lineEdit().selectAll()
        QTest.keyClicks(win.browse_page_size.lineEdit(), "12")
        QTest.keyClick(win.browse_page_size.lineEdit(), Qt.Key.Key_Return)
        self.assertEqual(win.cfg.browse_page_size, 12)
        self.save.assert_called_once()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self._ids(win)), 12)
        self.assertIn(220, self._ids(win))
        for typed, used in (("9999", 200), ("abc", 200), ("", 200), ("2", 5)):
            win.browse_page_size.setEditText(typed)
            win._on_browse_page_size_changed()
            self.assertEqual((win.browse_page_size.currentText(), win.cfg.browse_page_size), (str(used), used))

    def test_failed_page_change_stays_on_the_page_shown(self) -> None:
        win = self._window()
        self.offline = True
        win._change_page(1)
        self.assertEqual(win._browse_offset, 0)

    def test_shortcuts_move_between_search_list_and_pages(self) -> None:
        win = self._window()
        win.browse_tree.setFocus()
        QTest.keyClick(win.browse_tree, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(win.browse_query.hasFocus())
        QTest.keyClicks(win.browse_query, "a/b")
        self.assertEqual(win.browse_query.text(), "a/b")
        QTest.keyClick(win.browse_query, Qt.Key.Key_Escape)
        self.assertTrue(win.browse_tree.hasFocus())
        self.assertEqual(win._selected_browse_mod().mod_id, 300)
        QTest.keyClick(win.browse_tree, Qt.Key.Key_Space)
        self.assertEqual(win._checked_browse_ids, {300})
        QTest.keyClick(win.browse_tree, Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier)
        self.assertEqual(self._ids(win)[0], 260)
        self.assertEqual(win._selected_browse_mod().mod_id, 260)
        QTest.keyClick(win.browse_tree, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
        self.assertEqual(self._ids(win)[0], 300)
        QTest.keyClick(win.browse_tree, Qt.Key.Key_Slash)
        self.assertTrue(win.browse_query.hasFocus())
        with mock.patch.object(win, "_prompt_open_mods_in_browser") as prompt, mock.patch.dict(os.environ, {"NEXUS_API_KEY": ""}):
            QTest.keyClick(win.browse_query, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
        prompt.assert_called_once_with([300])

    def test_enter_opens_the_mod_and_shortcuts_stop_on_other_pages(self) -> None:
        win = self._window()
        win._focus_browse_list()
        with mock.patch.object(win, "_fetch_mod_files") as fetch:
            QTest.keyClick(win.browse_tree, Qt.Key.Key_Return)
        fetch.assert_called_once()
        self.assertEqual(win.nexus_input.text(), "300")
        self.calls.clear()
        QTest.keyClick(win, Qt.Key.Key_F5)
        self.assertEqual(self.calls, [])

    def test_easy_mode_has_sorting_and_leaves_out_advanced_shortcuts(self) -> None:
        win = self._window("easy")
        self.assertTrue(win.browse_sort.isVisible())
        win.browse_sort.setCurrentText("Name (A-Z)")
        self.assertEqual([m.mod_id for m in win._easy_browse_rows[:2]], [1, 2])
        with mock.patch("owlmanager76.qt_gui.webbrowser.open") as opened:
            QTest.keyClick(win, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier)
        opened.assert_not_called()


if __name__ == "__main__":
    unittest.main()
