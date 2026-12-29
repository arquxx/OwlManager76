"""The app asks for a donation only after tweaks were applied and it was opened again, and stops when told to."""

from __future__ import annotations

import html
import os
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox

from owlmanager76 import config as cfg_mod
from owlmanager76.config import AppConfig
from owlmanager76.i18n import set_language
from owlmanager76.preset_dialog import PresetDialog
from owlmanager76.qt_gui import OwlManager76Window
from owlmanager76.support import ALL_LINKS, DONATION_LINKS, REVOLUT_INVITE, should_ask
from owlmanager76.support_ui import SupportDialog
from owlmanager76.updater import UpdateCheckResult, UpdateManifest

ROOT = Path(__file__).resolve().parent.parent


class ShouldAskTests(unittest.TestCase):
    TODAY = date(2027, 1, 31)

    def _due(self, **values: object) -> bool:
        return should_ask(AppConfig(**values), self.TODAY)

    def test_never_before_tweaks_were_applied(self) -> None:
        self.assertFalse(self._due())
        self.assertTrue(self._due(support_tweaks_applied=True))

    def test_at_most_once_a_month(self) -> None:
        for asked_on, due in (("2027-01-31", False), ("2027-01-02", False), ("2027-01-01", True), ("damaged", True), ("2030-01-01", True)):
            with self.subTest(asked_on=asked_on):
                self.assertEqual(self._due(support_tweaks_applied=True, support_asked_on=asked_on), due)

    def test_never_again_after_no(self) -> None:
        self.assertFalse(self._due(support_tweaks_applied=True, support_ask=False))


class LinkTests(unittest.TestCase):
    def test_the_website_offers_the_same_links_and_codes(self) -> None:
        for page in ("site/index.html", "site/pl/index.html"):
            text = (ROOT / page).read_text(encoding="utf-8")
            for link in ALL_LINKS:
                with self.subTest(page=page, link=link.key):
                    self.assertTrue(f'href="{html.escape(link.url)}"' in text and f'src="/assets/support/{link.key}.svg"' in text)
                    self.assertTrue((ROOT / "site" / "assets" / "support" / f"{link.key}.svg").is_file())

    def test_the_revolut_invitation_hides_itself_8_hours_before_the_offer_ends(self) -> None:
        until = REVOLUT_INVITE.shown_until
        self.assertEqual(until, datetime(2027, 1, 2, 16, tzinfo=timezone(timedelta(hours=1))))
        self.assertTrue(REVOLUT_INVITE.shown(until - timedelta(seconds=1)))
        self.assertFalse(REVOLUT_INVITE.shown(until))
        self.assertTrue(all(link.shown(until) for link in ALL_LINKS if link is not REVOLUT_INVITE))
        for page in ("site/index.html", "site/pl/index.html"):  # the site hides it at the same time
            self.assertIn(f'data-until="{until.isoformat()}"', (ROOT / page).read_text(encoding="utf-8"))


class DonationWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(set_language, "en")
        self.addCleanup(self._close_windows)
        base = Path(folder.name)
        self.ini = base / "Fallout76Custom.ini"
        self.ini.write_text("[Display]\nfDefaultWorldFOV=95\n", encoding="utf-8")
        self.preset = base / "mine.ini"
        self.preset.write_text("[Display]\nfDefaultWorldFOV=100\n", encoding="utf-8")
        for target, value in (("CONFIG_PATH", base / "config.json"), ("LEGACY_CONFIG_PATH", base / "none.json")):
            patcher = mock.patch.object(cfg_mod, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        cfg_mod.save_config(
            AppConfig(
                ini_path=str(self.ini),
                game_data_dir=str(base / "Data"),
                update_consent_asked=True,
                system_setup_prompt_asked=True,
                admin_prompt_asked=True,
            )
        )

    def _start(self) -> OwlManager76Window:
        """Start the app the way startup.run_app() does, with the settings that are on disk."""
        with mock.patch.object(OwlManager76Window, "_run_browse"):
            win = OwlManager76Window(self.app)
        win.show()
        self.addCleanup(win.close)
        win.ask_for_support()
        return win

    def _apply_preset(self, win: OwlManager76Window, keep: bool = True) -> None:
        with mock.patch.object(PresetDialog, "exec", return_value=PresetDialog.DialogCode.Accepted), mock.patch.object(
            win, "_ask_keep_preset", return_value=keep
        ):
            win._merge_preset_file(self.preset)

    @staticmethod
    def _close_windows() -> None:
        """A window left open would count as an open window in the tests that run after these."""
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, SupportDialog):
                widget.close()

    @staticmethod
    def _window(win: OwlManager76Window) -> SupportDialog | None:
        return next((d for d in win.findChildren(SupportDialog) if d.isVisible()), None)

    def test_asks_once_when_opened_again_after_tweaks(self) -> None:
        first = self._start()
        self.assertIsNone(self._window(first))
        self._apply_preset(first)
        self.assertIsNone(self._window(first))
        first.close()

        dialog = self._window(self._start())
        self.assertIsNotNone(dialog)
        self.assertFalse(dialog.btn_never.isHidden())
        dialog.btn_close.click()

        self.assertIsNone(self._window(self._start()))

    def test_an_undone_preset_does_not_count(self) -> None:
        self._apply_preset(self._start(), keep=False)
        self.assertIsNone(self._window(self._start()))

    def test_game_look_changes_count(self) -> None:
        win = self._start()
        changes = ({"Display": {"fDefaultWorldFOV": "100"}}, {})
        with mock.patch.object(win, "_build_staged_easy_overrides", return_value=changes), mock.patch.object(QMessageBox, "information"):
            win._apply_easy_tweaks()
        self.assertIsNotNone(self._window(self._start()))

    def test_no_and_an_opened_link_both_end_the_question(self) -> None:
        for answer in ("never", "open"):
            with self.subTest(answer=answer):
                cfg = cfg_mod.load_config()
                cfg.support_ask, cfg.support_tweaks_applied, cfg.support_asked_on = True, True, ""
                cfg_mod.save_config(cfg)
                dialog = self._window(self._start())
                if answer == "never":
                    dialog.btn_never.click()
                    self.assertFalse(dialog.isVisible())
                else:
                    with mock.patch("owlmanager76.support_ui.webbrowser.open") as opened:
                        dialog._open_button(DONATION_LINKS[0], "", "").click()
                    opened.assert_called_once_with(DONATION_LINKS[0].url)
                self.assertFalse(cfg_mod.load_config().support_ask)

    def test_the_header_button_opens_it_any_time(self) -> None:
        for language in ("en", "pl"):
            set_language(language)
            win = self._start()
            self.assertFalse(win.btn_support.isHidden())
            win.btn_support.click()
            dialog = self._window(win)
            self.assertTrue(dialog.btn_never.isHidden())
            codes = [label for label in dialog.findChildren(QLabel) if label.accessibleName()]
            self.assertEqual(len(codes), sum(link.shown() for link in ALL_LINKS))
            for code in codes:  # a cut code can't be scanned
                self.assertGreaterEqual(code.height(), code.pixmap().deviceIndependentSize().height())
                self.assertTrue(code.parentWidget().rect().contains(code.geometry()))
            for text in dialog.findChildren(QLabel):
                self.assertGreaterEqual(text.height(), text.heightForWidth(text.width()), text.text())
            dialog.close()
        for link in ALL_LINKS:
            self.assertFalse(QPixmap(str(link.code_file)).isNull())
        self.assertTrue(cfg_mod.load_config().support_ask)

    def test_an_ended_offer_is_not_shown(self) -> None:
        ended = replace(REVOLUT_INVITE, shown_until=datetime(2020, 1, 1, tzinfo=timezone.utc))
        with mock.patch("owlmanager76.support_ui.REVOLUT_INVITE", ended):
            win = self._start()
            win.btn_support.click()
            dialog = self._window(win)
            codes = [label for label in dialog.findChildren(QLabel) if label.accessibleName()]
            self.assertEqual(len(codes), len(ALL_LINKS) - 1)
            self.assertNotIn("Revolut?", " ".join(label.text() for label in dialog.findChildren(QLabel)))
            dialog.close()

    def test_an_update_reminder_does_not_cover_it(self) -> None:
        win = self._start()
        win.btn_support.click()
        manifest = UpdateManifest(version="99.0.0", channel="stable", url="/x.zip", sha256="a" * 64, size_bytes=1, changelog="", endpoint_used="")
        result = UpdateCheckResult(update_available=True, current_version="1", endpoint_used="", manifest=manifest)
        with mock.patch.object(win, "_remind_update_available") as remind:
            win._handle_update_check_result(result, silent=True)
        remind.assert_not_called()
        self.assertFalse(win.update_banner.isHidden())


if __name__ == "__main__":
    unittest.main()
