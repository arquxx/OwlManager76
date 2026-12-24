"""Regression tests for reported bugs:
1. Mod selection UI (QTreeWidget indicators, Easy Mode clickable cards & selection bar, checkbox sorting)
2. Easy Mode clarity & smart Custom/Prefs INI preset routing + zero phantom unsaved changes
3. Verbose logging (ring-buffer replay, caller tags, emit_exception frames) & QThread callback exception safety
4. Resilient Windows temp folder handling & Inno Setup installer hardening
5. Manual (non-API-key / free-account) Nexus download watcher & continuity dialog
"""

from __future__ import annotations

import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from owlmanager76.config import AppConfig
from owlmanager76.ini_manager import (
    get_ini_value,
    parse_ini_sections,
    split_ini_sections_for_targets,
)
from owlmanager76.logger import emit, emit_exception, set_ui_sink
from owlmanager76.manual_download import (
    ManualDownloadWatcher,
    ManualNexusDownloadDialog,
    match_archive_to_mod_id,
)
from owlmanager76.nexus_api import ModSummary
from owlmanager76.paths import get_safe_temp_root, safe_temp_dir
from owlmanager76.preset_dialog import PresetDialog
from owlmanager76.qt_gui import OwlManager76Window, SortableTreeItem
from owlmanager76.qt_theme import build_qss
from owlmanager76.qt_workers import BackgroundRunner
from owlmanager76.theme import resolve_theme

ROOT = Path(__file__).resolve().parent.parent


class TestTempDirAndInstallerHardening(unittest.TestCase):
    def test_safe_temp_root_falls_back_when_env_temp_broken(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            bogus = base / "nonexistent_dir" / "deep"
            with mock.patch.dict(os.environ, {"TEMP": str(bogus), "TMP": str(bogus)}), mock.patch(
                "owlmanager76.paths.get_cache_dir", return_value=base / "cache"
            ):
                root = get_safe_temp_root(fallback_parent=base)
                self.assertTrue(root.is_dir())
                with safe_temp_dir(prefix="unit_", fallback_parent=base) as work:
                    self.assertTrue(work.is_dir())
                    (work / "probe.txt").write_text("ok", encoding="utf-8")
                self.assertFalse(work.exists())

    def test_inno_iss_uses_resilient_temp_and_non_solid_compression(self) -> None:
        iss = (ROOT / "scripts" / "owlmanager76.iss").read_text(encoding="utf-8")
        self.assertIn("SolidCompression=no", iss)
        self.assertIn("Compression=lzma2/normal", iss)
        self.assertIn("PrivilegesRequiredOverridesAllowed=dialog", iss)
        self.assertIn("function InitializeSetup(): Boolean;", iss)


class TestVerboseLoggingAndExceptionHandling(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_logger_ring_buffer_replays_early_messages_and_exception_frame(self) -> None:
        set_ui_sink(None)
        emit("INFO", "early-boot-diagnostic-marker")
        try:
            raise ValueError("boom-diagnostic")
        except ValueError as exc:
            emit_exception("unit-context", exc)

        captured: list[tuple[str, str]] = []
        set_ui_sink(lambda lvl, line: captured.append((lvl, line)), replay=True)
        try:
            texts = [line for _l, line in captured]
            self.assertTrue(any("early-boot-diagnostic-marker" in t for t in texts))
            self.assertTrue(
                any("unit-context" in t and "ValueError" in t and "boom-diagnostic" in t for t in texts),
                f"Expected structured exception line in {texts[-5:]}",
            )
        finally:
            set_ui_sink(None)

    def test_background_runner_catches_on_ok_exception_and_quits_thread(self) -> None:
        runner = BackgroundRunner()
        caught: list[Exception] = []

        def _bad_ok(_res):
            raise RuntimeError("ui-slot-explosion")

        def _on_err(exc: Exception):
            caught.append(exc)

        runner.start(lambda: 42, _bad_ok, _on_err)
        for _ in range(80):
            self.app.processEvents()
            if caught and not runner._active:
                break
            import time

            time.sleep(0.01)

        self.assertEqual(len(caught), 1)
        self.assertIn("ui-slot-explosion", str(caught[0]))
        self.assertEqual(runner._active, [])


class TestSmartIniRoutingAndEasyMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_split_ini_sections_routes_prefs_and_preserves_resolution(self) -> None:
        sample = {
            "Display": {
                "iSize W": "1920",
                "iSize H": "1080",
                "iPresentInterval": "0",
                "iShadowMapResolution": "1024",
                "fDefaultWorldFOV": "100",
            },
            "Pipboy": {
                "fPipboyEffectColorR": "0.4",
                "bQuickboyMode": "1",
            },
            "General": {
                "sIntroSequence": "",
            },
        }
        custom_ov, prefs_ov, skipped = split_ini_sections_for_targets(
            sample, source_name="featured_all_optimizations.ini", preserve_resolution=True
        )
        self.assertIn("[Display] iSize W", skipped)
        self.assertIn("[Display] iSize H", skipped)
        self.assertEqual(prefs_ov["Display"]["iPresentInterval"], "0")
        self.assertEqual(prefs_ov["Display"]["iShadowMapResolution"], "1024")
        self.assertEqual(prefs_ov["Pipboy"]["fPipboyEffectColorR"], "0.4")
        self.assertEqual(custom_ov["Display"]["fDefaultWorldFOV"], "100")
        self.assertEqual(custom_ov["Pipboy"]["bQuickboyMode"], "1")
        self.assertEqual(custom_ov["General"]["sIntroSequence"], "")
        self.assertNotIn("iSize W", prefs_ov["Display"])

    def test_easy_mode_has_zero_phantom_unsaved_changes_and_smart_preset_apply(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            custom_ini = base / "Fallout76Custom.ini"
            prefs_ini = base / "Fallout76Prefs.ini"
            custom_ini.write_text("[Display]\nfDefaultWorldFOV=95\n", encoding="utf-8")
            prefs_ini.write_text("[Display]\niSize W=2560\niSize H=1440\niPresentInterval=1\n", encoding="utf-8")

            preset = base / "test_combo_preset.ini"
            preset.write_text(
                "[Display]\niSize W=1920\niSize H=1080\niPresentInterval=0\n[General]\nsIntroSequence=\n",
                encoding="utf-8",
            )

            cfg = AppConfig(
                ini_path=str(custom_ini),
                game_data_dir=str(base / "Data"),
                auto_check_updates=False,
                update_consent_asked=True,
                ui_mode="easy",
            )
            with mock.patch("owlmanager76.qt_gui.load_config", return_value=cfg), mock.patch(
                "owlmanager76.qt_gui.save_config"
            ), mock.patch.object(OwlManager76Window, "_run_browse"):
                win = OwlManager76Window(self.app)
            try:
                # Opening Easy Mode with untouched controls must show 0 staged overrides
                ov_c, ov_p = win._build_staged_easy_overrides()
                self.assertEqual(ov_c, {})
                self.assertEqual(ov_p, {})
                self.assertIn("Synced", win.easy_dirty_badge.text())

                # Changing a single toggle stages ONLY that toggle
                win.easy_toggles["skip_intro"][4].setChecked(True)
                ov_c2, ov_p2 = win._build_staged_easy_overrides()
                self.assertEqual(ov_c2, {"General": {"sIntroSequence": ""}})
                self.assertEqual(ov_p2, {})

                # Smart preset apply in Easy Mode routes to both files & preserves 2560x1440
                with mock.patch.object(PresetDialog, "exec", return_value=PresetDialog.DialogCode.Accepted), \
                        mock.patch.object(win, "_ask_keep_preset", return_value=True), \
                        mock.patch("owlmanager76.qt_gui.save_config"):
                    win._merge_preset_file(preset)

                c_secs = parse_ini_sections(custom_ini)
                p_secs = parse_ini_sections(prefs_ini)
                self.assertEqual(get_ini_value(c_secs, "General", "sIntroSequence", "MISSING"), "")
                self.assertEqual(get_ini_value(p_secs, "Display", "iPresentInterval", ""), "0")
                self.assertEqual(get_ini_value(p_secs, "Display", "iSize W", ""), "2560")
                self.assertEqual(get_ini_value(p_secs, "Display", "iSize H", ""), "1440")
            finally:
                win.close()


class TestModSelectionUiFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_qss_styles_tree_indicators_without_forbidden_props(self) -> None:
        for mode in ("system", "light", "dark", "mojave", "amoled"):
            qss, _pal = build_qss(mode)
            self.assertIn("QTreeWidget::indicator", qss)
            self.assertIn("QTreeWidget::item", qss)
            for bad in ("line-height", "box-sizing", "backdrop-filter"):
                self.assertNotIn(bad, qss)

    def test_easy_mod_cards_selection_bar_and_checkbox_column_width(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            custom_ini = base / "Fallout76Custom.ini"
            custom_ini.write_text("[Archive]\nsResourceIndexFileList=\n", encoding="utf-8")
            cfg = AppConfig(
                ini_path=str(custom_ini),
                game_data_dir=str(base / "Data"),
                auto_check_updates=False,
                update_consent_asked=True,
                ui_mode="easy",
            )
            with mock.patch("owlmanager76.qt_gui.load_config", return_value=cfg), mock.patch(
                "owlmanager76.qt_gui.save_config"
            ), mock.patch.object(OwlManager76Window, "_run_browse"):
                win = OwlManager76Window(self.app)
            try:
                self.assertEqual(win.browse_tree.columnWidth(0), 42)
                m = ModSummary(
                    mod_id=3231,
                    name="Better Fishing",
                    summary="Improves fishing UI",
                    author="owlyyy",
                    version="1.4",
                    category="User Interface",
                    endorsements=500,
                    downloads=5000,
                    file_size_kb=256,
                    created_at="2025-01-01T00:00:00Z",
                    updated_at="2026-01-01T00:00:00Z",
                    adult_content=False,
                )
                win._browse_raw_items = [m]
                win._render_browse_rows()
                self.assertEqual(len(win._easy_card_toggle_map), 1)
                mid, card, btn, base_obj = next(iter(win._easy_card_toggle_map.values()))
                self.assertEqual(mid, 3231)
                self.assertGreaterEqual(btn.minimumWidth(), 110)

                win._toggle_easy_mod_card(mid, card, btn, base_obj)
                self.assertIn(3231, win._checked_browse_ids)
                self.assertIn("1 mod", win.easy_sel_lbl.text())
                self.assertFalse(win.easy_btn_clear_sel.isHidden())

                win._clear_browse_checks()
                self.assertEqual(win._checked_browse_ids, set())
                self.assertTrue(win.easy_btn_clear_sel.isHidden())
            finally:
                win.close()

    def test_sortable_tree_item_sorts_checked_state_on_empty_col0(self) -> None:
        a = SortableTreeItem(["", "1"])
        b = SortableTreeItem(["", "2"])
        a.setFlags(a.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        b.setFlags(b.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        a.setCheckState(0, Qt.CheckState.Unchecked)
        b.setCheckState(0, Qt.CheckState.Checked)
        self.assertTrue(a < b)
        self.assertFalse(b < a)


class TestManualNexusDownloadContinuity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_match_archive_to_mod_id(self) -> None:
        self.assertEqual(
            match_archive_to_mod_id(Path("BetterFishing-3231-1-4-17123456.zip"), [4183, 3231]),
            3231,
        )
        self.assertEqual(
            match_archive_to_mod_id(Path("xScal-4183-0-9.7z"), [4183, 3231]),
            4183,
        )
        self.assertEqual(
            match_archive_to_mod_id(Path("CustomArchive.zip"), [4183, 3231]),
            4183,
        )

    def test_watcher_ignores_baseline_tracks_crdownload_and_waits_for_stability(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dl = Path(td)
            old_zip = dl / "OldMod-100-1-0.zip"
            old_zip.write_bytes(b"old-content")

            watcher = ManualDownloadWatcher([dl], min_stable_polls=2)
            watcher.snapshot()

            # Pre-existing file must not trigger
            r0 = watcher.poll()
            self.assertEqual(r0.ready_files, [])
            self.assertEqual(r0.in_progress_names, [])

            # Browser partial file shows in_progress and does not trigger ready
            part = dl / "BetterFishing-3231-1-4.zip.crdownload"
            part.write_bytes(b"partial")
            r1 = watcher.poll()
            self.assertEqual(r1.ready_files, [])
            self.assertIn(part.name, r1.in_progress_names)

            # Browser renames .crdownload -> .zip; first poll records size, second confirms stability
            finished = dl / "BetterFishing-3231-1-4.zip"
            part.rename(finished)
            r2 = watcher.poll()
            self.assertEqual(r2.ready_files, [])
            r3 = watcher.poll()
            self.assertEqual(r3.ready_files, [finished])

            # Already-handled file never triggers twice
            r4 = watcher.poll()
            self.assertEqual(r4.ready_files, [])

    def test_manual_dialog_detects_and_installs_mod_with_continuity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dl = Path(td)
            installed_calls: list[tuple[Path, int]] = []

            def _fake_install(arch: Path, mid: int) -> tuple[bool, str]:
                installed_calls.append((arch, mid))
                return True, f"Installed {arch.name}"

            dlg = ManualNexusDownloadDialog(
                None,
                mods=[(3231, "Better Fishing", "https://www.nexusmods.com/fallout76/mods/3231?tab=files")],
                watch_dirs=[dl],
                pal=resolve_theme("dark"),
                install_callback=_fake_install,
                auto_open_browser=False,
            )
            try:
                dlg._poll_timer.stop()
                zpath = dl / "BetterFishing-3231-1-4.zip"
                with zipfile.ZipFile(zpath, "w") as zf:
                    zf.writestr("BetterFishing.ba2", b"BTDXdummy")

                # Poll twice so size stability check triggers auto-install
                dlg._on_poll_tick()
                self.assertEqual(installed_calls, [])
                dlg._on_poll_tick()
                self.assertEqual(installed_calls, [(zpath, 3231)])
                self.assertEqual(dlg.installed_count, 1)
                self.assertIn("Installed", dlg._rows[3231].text(2))
            finally:
                dlg.close()


if __name__ == "__main__":
    unittest.main()
