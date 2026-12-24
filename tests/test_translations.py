"""Tests for the interface languages: catalogs, number forms, language offer and switch, and the Polish site."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QRawFont
from PyQt6.QtWidgets import QApplication, QMessageBox

import build_site_pl
import check_translations
from ba2_samples import write_general
from owlmanager76 import i18n, qt_gui, startup
from owlmanager76.config import AppConfig
from owlmanager76.i18n import set_language, tr
from owlmanager76.qt_i18n import TrComboBox

POLISH_LETTERS = "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ"


class CatalogTests(unittest.TestCase):
    def tearDown(self) -> None:
        set_language("en")

    def test_every_app_text_has_a_polish_translation(self) -> None:
        self.assertEqual(check_translations.problems("pl"), [])

    def test_polish_site_matches_the_english_pages(self) -> None:
        files, problems = build_site_pl.build()
        self.assertEqual(problems, [])
        for path, text in files.items():
            self.assertEqual(path.read_text(encoding="utf-8"), text, f"{path.name}: run scripts/build_site_pl.py")

    def test_untranslated_site_text_is_reported(self) -> None:
        translate = build_site_pl.Translator({"Known": "Znane"})
        page = build_site_pl.translate_page('<p title="Known">Known</p>\n<p>Brand new</p>', translate)
        self.assertEqual(page, '<p title="Znane">Znane</p>\n<p>Brand new</p>')
        self.assertEqual(translate.missing, ["Brand new"])

    def test_number_forms(self) -> None:
        set_language("pl")
        with mock.patch.dict(i18n._catalog, {"{count} mods": "{count} {count|mod|mody|modów}"}):
            got = [tr("{count} mods", count=n) for n in (0, 1, 2, 5, 12, 22, 25, 112)]
        self.assertEqual(got, ["0 modów", "1 mod", "2 mody", "5 modów", "12 modów", "22 mody", "25 modów", "112 modów"])

    def test_missing_text_and_unknown_language_fall_back_to_english(self) -> None:
        set_language("pl")
        self.assertEqual(tr("Not in the catalog {name}", name="x"), "Not in the catalog x")
        self.assertEqual(set_language("xx"), "en")
        self.assertEqual(tr("Cancel"), "Cancel")

    def test_system_language(self) -> None:
        with mock.patch.object(i18n.sys, "platform", "linux"):
            for value, expected in (("pl_PL.UTF-8", "pl"), ("en_US.UTF-8", "en"), ("de_DE", "en")):
                with mock.patch.dict(os.environ, {"LC_ALL": value}):
                    self.assertEqual(i18n.system_language(), expected)


class LanguageUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="owl_lang_")
        self.addCleanup(tmp.cleanup)
        self.addCleanup(set_language, "en")
        self.addCleanup(qt_gui.keep_main_window, None)
        self.dir = Path(tmp.name)
        self._reset_ini_files()

    def _reset_ini_files(self) -> None:
        (self.dir / "Fallout76Custom.ini").write_text("[Display]\nfDefaultWorldFOV=95\n", encoding="utf-8")
        (self.dir / "Fallout76Prefs.ini").write_text("[Display]\niSize W=1920\niSize H=1080\n", encoding="utf-8")

    def _window(self, language: str) -> qt_gui.OwlManager76Window:
        self.cfg = AppConfig(
            ini_path=str(self.dir / "Fallout76Custom.ini"),
            auto_check_updates=False,
            update_consent_asked=True,
            ui_mode="easy",
            language=language,
        )
        for patch in (
            mock.patch("owlmanager76.qt_gui.load_config", return_value=self.cfg),
            mock.patch("owlmanager76.qt_gui.save_config"),
            mock.patch.object(qt_gui.OwlManager76Window, "_run_browse"),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        set_language(language)
        win = qt_gui.OwlManager76Window(self.app)
        self.addCleanup(win.close)
        return win

    def test_combo_shows_polish_and_returns_english(self) -> None:
        set_language("pl")
        combo = TrComboBox()
        combo.addItems(["Keep Current", "Windowed"])
        combo.setCurrentText("Windowed")
        self.assertEqual(combo.currentText(), "Windowed")
        self.assertEqual(combo.model().index(1, 0).data(), tr("Windowed"))
        self.assertNotEqual(tr("Windowed"), "Windowed")

    def test_bundled_fonts_have_polish_letters(self) -> None:
        for path in sorted((ROOT / "assets" / "fonts").glob("*.ttf")):
            font = QRawFont(str(path), 16)
            missing = [ch for ch in POLISH_LETTERS if not font.supportsCharacter(ch)]
            self.assertEqual(missing, [], path.name)

    def test_english_is_the_default(self) -> None:
        self.assertEqual(AppConfig().language, "en")

    def test_offer_only_on_polish_systems_and_only_once(self) -> None:
        for label, expected in (("Polski", "pl"), ("English", "en")):
            shown: list[str] = []

            def _exec(box: QMessageBox, label: str = label, shown: list[str] = shown) -> int:
                shown.append(box.text())
                next(b for b in box.buttons() if b.text() == label).click()
                return 0

            cfg = AppConfig()
            with mock.patch("owlmanager76.startup.system_language", return_value="pl"), mock.patch(
                "owlmanager76.startup.save_config"
            ) as save, mock.patch.object(QMessageBox, "exec", new=_exec):
                startup.offer_system_language(cfg)
                startup.offer_system_language(cfg)
            self.assertEqual((cfg.language, cfg.language_asked), (expected, True))
            self.assertEqual(len(shown), 1)
            save.assert_called_once()

        cfg = AppConfig()
        with mock.patch("owlmanager76.startup.system_language", return_value="en"), mock.patch.object(QMessageBox, "exec") as shown:
            startup.offer_system_language(cfg)
        shown.assert_not_called()
        self.assertEqual(cfg.language, "en")

    def test_switching_language_rebuilds_the_window(self) -> None:
        win = self._window("en")
        qt_gui.keep_main_window(win)
        self.assertEqual(win.windowTitle(), tr("OwlManager76 v{app_version} — Fallout 76 Mod & BA2 Manager", app_version=qt_gui.VERSION_NAME))
        win._change_language("pl")
        for _ in range(5):
            self.app.processEvents()
        new = qt_gui._main_window
        self.addCleanup(new.close)
        self.assertIsNot(new, win)
        self.assertEqual(self.cfg.language, "pl")
        self.assertEqual(new._tweaks_title_lbl.text(), "Wygląd gry")

    def test_easy_settings_save_the_same_ini_values_in_both_languages(self) -> None:
        saved = {}
        for language in ("en", "pl"):
            self._reset_ini_files()
            win = self._window(language)
            win._select_view("tweaks")
            win.easy_win_mode.setCurrentIndex(3)
            win._set_easy_shadow("High (2048 / 90k)")
            win.easy_aniso_combo.setCurrentIndex(4)
            with mock.patch.object(QMessageBox, "information"), mock.patch.object(QMessageBox, "question"), mock.patch.object(QMessageBox, "critical") as failed:
                win._apply_easy_tweaks()
            failed.assert_not_called()
            saved[language] = [(self.dir / name).read_text(encoding="utf-8") for name in ("Fallout76Custom.ini", "Fallout76Prefs.ini")]
        self.assertIn("iMaxAnisotropy=16", saved["en"][1])
        self.assertEqual(saved["en"], saved["pl"])

    def test_ba2_studio_is_polish(self) -> None:
        from owlmanager76.ba2_engine import Ba2Error, read_ba2
        from owlmanager76.ba2_studio import Ba2StudioWindow

        set_language("pl")
        broken = self.dir / "Broken.ba2"
        broken.write_bytes(b"not an archive")
        with self.assertRaisesRegex(Ba2Error, "nie jest archiwum BA2"):
            read_ba2(broken)
        good = self.dir / "Good.ba2"
        write_general(good, [("a/one.txt", b"1", False), ("a/two.txt", b"22", False)])
        window = Ba2StudioWindow()
        self.addCleanup(window.close)
        window._show_archive(read_ba2(good))
        self.assertIn("2 pliki", window.summary.text())
        self.assertEqual(window._model.headerData(1, Qt.Orientation.Horizontal), "Rozmiar")


if __name__ == "__main__":
    unittest.main()
