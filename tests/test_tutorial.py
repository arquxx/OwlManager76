"""The tutorial opens on the first start only, asks nothing else until it is closed, and shows the preset's real values."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication

from owlmanager76 import config as cfg_mod
from owlmanager76.config import AppConfig, load_config, save_config
from owlmanager76.i18n import set_language
from owlmanager76.ini_knowledge import lookup_rule
from owlmanager76.ini_manager import get_ini_value, parse_ini_sections
from owlmanager76.qt_gui import OwlManager76Window
from owlmanager76.tutorial import FACTS, PRESET, TutorialDialog
from owlmanager76.tutorial_art import FILE_LINES

ROOT = Path(__file__).resolve().parent.parent
PRESET_VALUES = parse_ini_sections(ROOT / "presets" / f"{PRESET}.ini")


class ValueTests(unittest.TestCase):
    def test_the_file_on_the_tv_is_the_real_preset(self) -> None:
        for section, key, value in FILE_LINES:
            with self.subTest(key=key):
                self.assertEqual(float(get_ini_value(PRESET_VALUES, section, key, "nan")), float(value))

    def test_every_fact_changes_a_known_default(self) -> None:
        for fact in FACTS:
            with self.subTest(key=fact.key):
                self.assertIsNotNone(lookup_rule(fact.section, fact.key))
                before, after = fact.values(PRESET_VALUES)
                self.assertNotEqual(before, after)

    def test_the_shadow_numbers_in_the_text_are_right(self) -> None:
        shadow = next(fact for fact in FACTS if fact.key == "iShadowMapResolution")
        before, after = shadow.values(PRESET_VALUES)
        self.assertEqual((before**2 // 1_000_000, 100 - 100 * after**2 / before**2), (4, 75))
        self.assertIn("4 million", shadow.before)
        self.assertIn("75%", shadow.after)


class TutorialTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.Type.DeferredDelete)
        self.addCleanup(set_language, "en")
        self.base = Path(folder.name)
        self.config = self.base / "config.json"
        for target, value in (("CONFIG_PATH", self.config), ("LEGACY_CONFIG_PATH", self.base / "none.json")):
            patcher = mock.patch.object(cfg_mod, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _save(self, **values: object) -> None:
        values.setdefault("system_setup_prompt_asked", True)
        values.setdefault("admin_prompt_asked", True)
        save_config(AppConfig(ini_path=str(self.base / "Fallout76Custom.ini"), game_data_dir=str(self.base / "Data"), **values))

    def _wait(self, ms: int = 0) -> None:
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def _window(self) -> OwlManager76Window:
        with mock.patch.object(OwlManager76Window, "_run_browse"):
            win = OwlManager76Window(self.app)
        self.addCleanup(win.deleteLater)  # a window that stays slows down every later one
        self.addCleanup(win.close)
        return win

    def _start(self) -> OwlManager76Window:
        """Start the app the way startup.run_app() does, and wait until its first question would be there."""
        win = self._window()
        win.greet()
        win.show()
        self._wait(900)
        return win

    def _dialog(self, win: OwlManager76Window) -> TutorialDialog | None:
        return next((d for d in win.findChildren(TutorialDialog) if d.isVisible()), None)

    def test_opens_once_and_the_update_question_waits_for_it(self) -> None:
        self._save()
        with mock.patch.object(OwlManager76Window, "_prompt_startup_update_consent") as consent:
            win = self._start()
            dialog = self._dialog(win)
            self.assertIsNotNone(dialog)
            consent.assert_not_called()
            self.assertFalse(load_config().tutorial_seen)  # closing the app now shows it again next time
            dialog.btn_skip.click()
            self._wait()
            consent.assert_called_once()
            self.assertTrue(load_config().tutorial_seen)
            win.close()
            self.assertIsNone(self._dialog(self._start()))

    def test_people_who_already_use_the_app_are_not_stopped(self) -> None:
        self._save(update_consent_asked=True)
        old = json.loads(self.config.read_text(encoding="utf-8"))
        del old["tutorial_seen"]
        self.config.write_text(json.dumps(old), encoding="utf-8")
        win = self._start()
        self.assertIsNone(self._dialog(win))
        win.btn_tutorial.click()
        self.assertIsNotNone(self._dialog(win))

    def test_the_door_picks_the_mode_and_skipping_keeps_it(self) -> None:
        self._save(update_consent_asked=True, tutorial_seen=True, ui_mode="advanced")
        win = self._start()
        with mock.patch.object(win, "_run_browse"):
            for door, mode in ((None, "advanced"), ("btn_rookie", "easy"), (None, "easy"), ("btn_insider", "advanced")):
                with self.subTest(door=door):
                    win.show_tutorial()
                    dialog = self._dialog(win)
                    if door:
                        getattr(dialog, door).click()
                        self.assertEqual(dialog.pages.currentIndex(), 1)
                    dialog.btn_skip.click()
                    self._wait()
                    self.assertEqual((win.cfg.ui_mode, load_config().ui_mode), (mode, mode))

    def test_the_last_part_leads_to_the_preset(self) -> None:
        self._save()
        order: list[str] = []
        with mock.patch.object(
            OwlManager76Window, "_apply_recommended_easy_preset", lambda _w: order.append("preset")
        ), mock.patch.object(OwlManager76Window, "_prompt_startup_update_consent", lambda _w: order.append("updates")):
            win = self._start()
            dialog = self._dialog(win)
            dialog.btn_insider.click()
            while not dialog.btn_tweaks.isVisible():
                dialog.btn_next.click()
            self.assertFalse(dialog.btn_skip.isVisible())
            dialog.btn_tweaks.click()
            self._wait()
        self.assertEqual(order, ["preset", "updates"])

    def test_the_channel_changes_the_values(self) -> None:
        self._save(update_consent_asked=True, tutorial_seen=True)
        dialog = TutorialDialog(self._window())
        self.addCleanup(dialog.close)
        dialog.next()
        self.assertEqual(dialog.pages.currentIndex(), 0)  # only a door leads on
        dialog.btn_rookie.click()
        dialog.next()
        self.assertEqual([label.text() for label in dialog._values], ["70°", "On", "2048²", "5 s"])
        dialog.btn_next.click()  # first the other channel, then the next part
        self.assertEqual([label.text() for label in dialog._values], ["100°", "Off", "1024²", "0 s"])
        self.assertTrue(dialog.btn_after.isChecked())
        dialog.btn_before.click()
        self.assertEqual(dialog._values[0].text(), "70°")
        dialog.btn_after.click()
        dialog.btn_next.click()
        self.assertEqual(dialog.pages.currentIndex(), 3)

    def test_finds_the_game_from_the_last_part(self) -> None:
        self._save(update_consent_asked=True, tutorial_seen=True)
        win = self._window()
        dialog = TutorialDialog(win)
        self.addCleanup(dialog.close)
        self.assertFalse(dialog.btn_find.isHidden())

        def found(auto_save: bool) -> None:
            data = self.base / "Data"
            data.mkdir()
            (data / "SeventySix.esm").write_bytes(b"TES4")

        with mock.patch.object(win, "_auto_detect_installs", found):
            dialog.btn_find.click()
        self.assertTrue(dialog.btn_find.isHidden())
        self.assertIn(str(self.base / "Data"), dialog.lbl_game.text())

    def test_every_part_fits_and_paints_in_both_languages(self) -> None:
        self._save(update_consent_asked=True, tutorial_seen=True)
        win = self._window()
        for language in ("en", "pl"):
            set_language(language)
            dialog = TutorialDialog(win)
            dialog.show()
            for mode in ("easy", "advanced"):
                dialog._enter(mode)
                for part in range(dialog.pages.count()):
                    with self.subTest(language=language, mode=mode, part=part):
                        dialog._go(part)
                        self.app.processEvents()
                        need = dialog.pages.currentWidget().layout().heightForWidth(dialog.pages.width())
                        self.assertLessEqual(need, dialog.pages.height())
                        self.assertFalse(dialog.grab().isNull())
            dialog.close()


if __name__ == "__main__":
    unittest.main()
