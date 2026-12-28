"""Regression tests verifying category and view transitions run asynchronously without UI stalls."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PyQt6.QtWidgets import QApplication

from owlmanager76 import external_tools as et
from owlmanager76 import gallery as gal
from owlmanager76 import performance_ui, thumb_cache
from owlmanager76.config import AppConfig
from owlmanager76.nexus_api import ModSummary
from owlmanager76.qt_gui import OwlManager76Window


def _wait_until(app: QApplication, predicate, timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(predicate())


def _sample_mod(mod_id: int, thumb_url: str = "") -> ModSummary:
    return ModSummary(
        mod_id=mod_id,
        name=f"Mod #{mod_id}",
        summary="Test mod summary",
        author="tester",
        version="1.0",
        category="User Interface",
        endorsements=100 + mod_id,
        downloads=1000,
        file_size_kb=128,
        created_at="2025-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
        adult_content=False,
        thumbnail_url=thumb_url,
    )


class AsyncCategoryAndViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def _make_window(self, base: Path, *, ui_mode: str = "easy") -> OwlManager76Window:
        data_dir = base / "Data"
        data_dir.mkdir(exist_ok=True)
        custom_ini = base / "Fallout76Custom.ini"
        custom_ini.write_text("[Archive]\nsResourceIndexFileList=\n", encoding="utf-8")
        cfg = AppConfig(
            ini_path=str(custom_ini),
            game_data_dir=str(data_dir),
            auto_check_updates=False,
            auto_check_mod_updates=False,
            auto_check_tool_updates=False,
            update_consent_asked=True,
            system_setup_prompt_asked=True,
            ui_mode=ui_mode,
        )
        with (
            mock.patch("owlmanager76.qt_gui.load_config", return_value=cfg),
            mock.patch("owlmanager76.qt_gui.save_config"),
            mock.patch.object(OwlManager76Window, "_run_browse"),
        ):
            win = OwlManager76Window(self.app)
        self.addCleanup(win.deleteLater)
        self.addCleanup(win.close)
        return win

    def test_cached_thumb_direct_url_lookup_avoids_glob_scan(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td)
            url = "https://staticdelivery.nexusmods.com/mods/2590/images/thumbnails/42/sample.jpg"
            tag = thumb_cache._url_tag(url)
            expected = cache_dir / f"fallout76_42_{tag}.jpg"
            expected.write_bytes(b"\xff\xd8\xff\xe0test")

            with mock.patch.object(Path, "glob", side_effect=AssertionError("glob should not run for exact URL")):
                hit = thumb_cache.cached_thumb(42, "fallout76", url, cache_dir=cache_dir)
            self.assertEqual(hit, expected)

    def test_easy_mod_cards_render_progressively_and_cancel_on_category_switch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            win = self._make_window(Path(td), ui_mode="easy")
            mods = [_sample_mod(i) for i in range(1, 31)]
            win._easy_browse_rows = mods
            win._render_easy_mod_cards()
            # First chunk renders immediately without stalling for all 30 cards
            self.assertEqual(len(win._easy_card_toggle_map), 12)
            self.assertTrue(_wait_until(self.app, lambda: len(win._easy_card_toggle_map) == 30))

            # Switching category cancels any in-flight thumbnail jobs cleanly
            with mock.patch.object(win, "_cancel_thumb_jobs", wraps=win._cancel_thumb_jobs) as cancel_spy:
                win._easy_browse_rows = mods[:5]
                win._render_easy_mod_cards()
            cancel_spy.assert_called_once()
            self.assertEqual(len(win._easy_card_toggle_map), 5)

    def test_mod_thumbnails_decode_off_main_thread(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            img_path = base / "thumb.png"
            Image.new("RGB", (120, 90), color=(30, 140, 90)).save(img_path)
            win = self._make_window(base, ui_mode="easy")
            ui_tid = threading.get_ident()
            worker_tids: list[int] = []

            def _fake_cached(*_a, **_kw) -> Path:
                worker_tids.append(threading.get_ident())
                return img_path

            url = "https://staticdelivery.nexusmods.com/mods/2590/images/thumbnails/99/thumb.png"
            with mock.patch("owlmanager76.qt_gui.cached_thumb", side_effect=_fake_cached):
                win._easy_browse_rows = [_sample_mod(99, thumb_url=url)]
                win._render_easy_mod_cards()
                self.assertTrue(_wait_until(self.app, lambda: len(win._thumb_pixmap_cache) == 1))

            self.assertEqual(len(worker_tids), 1)
            self.assertNotEqual(worker_tids[0], ui_tid)

    def test_settings_backups_and_gallery_and_tools_scan_off_main_thread(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            ui_tid = threading.get_ident()
            win = self._make_window(base, ui_mode="advanced")

            # 1. Settings -> backups scan runs asynchronously and populates tree
            (base / "Fallout76Custom.ini.bak").write_text("[Display]\n", encoding="utf-8")
            win._select_view("settings")
            self.assertTrue(_wait_until(self.app, lambda: win.backups_tree.topLevelItemCount() >= 1))

            # 2. Gallery -> discover_photo_dirs runs off the UI thread
            gal_tids: list[int] = []

            def _fake_discover(_game_dir):
                gal_tids.append(threading.get_ident())
                return []

            with mock.patch.object(gal, "discover_photo_dirs", side_effect=_fake_discover):
                win._select_view("gallery")
                self.assertTrue(_wait_until(self.app, lambda: len(gal_tids) == 1))
            self.assertNotEqual(gal_tids[0], ui_tid)

            # 3. Companion Tools -> local state scan runs off the UI thread
            tools_tids: list[int] = []

            def _fake_tools_state():
                tools_tids.append(threading.get_ident())
                return {}

            with mock.patch.object(et, "load_tools_state", side_effect=_fake_tools_state):
                win._select_view("tools")
                self.assertTrue(_wait_until(self.app, lambda: len(tools_tids) == 1))
            self.assertNotEqual(tools_tids[0], ui_tid)

            # 4. Performance -> process_names runs off the UI thread
            perf_tids: list[int] = []

            def _fake_procs():
                perf_tids.append(threading.get_ident())
                return set()

            with (
                mock.patch.object(performance_ui, "process_names", side_effect=_fake_procs),
                mock.patch.object(performance_ui, "_ON_WINDOWS", False),
            ):
                win._select_view("performance")
                self.assertTrue(_wait_until(self.app, lambda: len(perf_tids) == 1))
            self.assertNotEqual(perf_tids[0], ui_tid)


if __name__ == "__main__":
    unittest.main()
