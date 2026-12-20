"""Tests for startup auto-update consent prompt and persistent update reminder banner."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QMessageBox

from owlmanager76 import config as cfg_mod
from owlmanager76.config import AppConfig
from owlmanager76.qt_gui import OwlManager76Window
from owlmanager76.qt_theme import build_qss
from owlmanager76.updater import UpdateCheckResult, UpdateManifest


class UpdateConsentAndReminderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp = tempfile.TemporaryDirectory()
        cls.tmp_path = Path(cls.tmp.name)
        cls.custom_ini = cls.tmp_path / "Fallout76Custom.ini"
        cls.custom_ini.write_text("[Display]\nfDefaultWorldFOV=95\n", encoding="utf-8")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def _make_window(self, *, auto_check: bool = False, consent_asked: bool = False) -> OwlManager76Window:
        cfg = AppConfig(
            ini_path=str(self.custom_ini),
            auto_check_updates=auto_check,
            update_consent_asked=consent_asked,
            ui_mode="advanced",
        )
        with mock.patch("owlmanager76.qt_gui.load_config", return_value=cfg), mock.patch(
            "owlmanager76.qt_gui.save_config"
        ), mock.patch.object(OwlManager76Window, "_run_browse"):
            return OwlManager76Window(self.app)

    def test_defaults_opt_in_and_persist_round_trip(self) -> None:
        cfg = AppConfig()
        self.assertFalse(cfg.auto_check_updates)
        self.assertFalse(cfg.update_consent_asked)

        cfg_file = self.tmp_path / "cfg_roundtrip.json"
        legacy_file = self.tmp_path / "legacy_missing.json"
        cfg.auto_check_updates = True
        cfg.update_consent_asked = True
        with mock.patch.object(cfg_mod, "CONFIG_PATH", cfg_file), mock.patch.object(
            cfg_mod, "LEGACY_CONFIG_PATH", legacy_file
        ):
            cfg_mod.save_config(cfg)
            loaded = cfg_mod.load_config()
        self.assertTrue(loaded.auto_check_updates)
        self.assertTrue(loaded.update_consent_asked)

    def test_prompt_yes_enables_and_triggers_silent_check(self) -> None:
        win = self._make_window(auto_check=False, consent_asked=False)
        try:
            with mock.patch("owlmanager76.qt_gui.save_config") as m_save, mock.patch.object(
                win, "_check_for_updates"
            ) as m_check, mock.patch.object(
                QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes
            ):
                enabled = win._prompt_startup_update_consent()
            self.assertTrue(enabled)
            self.assertTrue(win.cfg.update_consent_asked)
            self.assertTrue(win.cfg.auto_check_updates)
            self.assertTrue(win.chk_upd_auto.isChecked())
            m_save.assert_called_once_with(win.cfg)
            m_check.assert_called_once_with(silent=True)
        finally:
            win.close()

    def test_prompt_no_disables_and_skips_check(self) -> None:
        win = self._make_window(auto_check=False, consent_asked=False)
        try:
            with mock.patch("owlmanager76.qt_gui.save_config") as m_save, mock.patch.object(
                win, "_check_for_updates"
            ) as m_check, mock.patch.object(
                QMessageBox, "exec", return_value=QMessageBox.StandardButton.No
            ):
                enabled = win._prompt_startup_update_consent()
            self.assertFalse(enabled)
            self.assertTrue(win.cfg.update_consent_asked)
            self.assertFalse(win.cfg.auto_check_updates)
            self.assertFalse(win.chk_upd_auto.isChecked())
            m_save.assert_called_once_with(win.cfg)
            m_check.assert_not_called()
        finally:
            win.close()

    def test_prompt_skipped_when_already_asked(self) -> None:
        win = self._make_window(auto_check=False, consent_asked=True)
        try:
            with mock.patch.object(QMessageBox, "exec") as m_exec:
                enabled = win._prompt_startup_update_consent()
            self.assertFalse(enabled)
            m_exec.assert_not_called()
        finally:
            win.close()

    def test_update_found_shows_banner_pill_and_reminds_when_visible(self) -> None:
        win = self._make_window(auto_check=True, consent_asked=True)
        try:
            manifest = UpdateManifest(
                version="9.9.9",
                channel="stable",
                url="/downloads/OwlManager76-9.9.9.zip",
                sha256="a" * 64,
                size_bytes=123456,
                changelog="Test reminder release notes.",
                endpoint_used="https://f76.online",
            )
            res = UpdateCheckResult(
                update_available=True,
                current_version="3.1.0",
                endpoint_used="https://f76.online",
                manifest=manifest,
            )
            with mock.patch.object(win, "isVisible", return_value=True), mock.patch.object(
                win, "_remind_update_available"
            ) as m_remind:
                win._handle_update_check_result(res, silent=True)
            self.assertFalse(win.btn_update_pill.isHidden())
            self.assertIn("9.9.9", win.btn_update_pill.text())
            self.assertFalse(win.update_banner.isHidden())
            self.assertIn("9.9.9", win.lbl_update_banner.text())
            m_remind.assert_called_once_with(manifest)

            # Skip version persists and hides both banner and pill
            with mock.patch("owlmanager76.qt_gui.save_config") as m_save:
                win._skip_latest_update()
            self.assertEqual(win.cfg.update_skipped_version, "9.9.9")
            self.assertTrue(win.btn_update_pill.isHidden())
            self.assertTrue(win.update_banner.isHidden())
            m_save.assert_called_once_with(win.cfg)
        finally:
            win.close()

    def test_qss_contains_update_banner_without_forbidden_props(self) -> None:
        forbidden = ("line-height", "box-sizing", "backdrop-filter")
        for mode in ("system", "light", "dark", "mojave", "amoled"):
            qss, _pal = build_qss(mode)
            self.assertIn("#updateBanner", qss)
            self.assertIn("#updateBannerLabel", qss)
            for bad in forbidden:
                self.assertNotIn(bad, qss)


if __name__ == "__main__":
    unittest.main()
