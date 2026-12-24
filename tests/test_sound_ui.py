"""The Sound window explains what is missing and passes the choices on."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QWidget

from owlmanager76.sound_routes import Device, SoundSettings
from owlmanager76.sound_ui import SoundDialog
from owlmanager76.theme import resolve_theme

OUT = [Device("spk", "Speakers", True), Device("c", "CABLE Input (VB-Audio Virtual Cable)")]
IN = [Device("mic", "Microphone", True), Device("co", "CABLE Output (VB-Audio Virtual Cable)")]


class SoundDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, outputs: list[Device], inputs: list[Device], settings: SoundSettings) -> SoundDialog:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.client = mock.Mock()
        self.client.request.return_value = None
        self.client.autostart_enabled.return_value = False
        for name, value in (
            ("list_devices", lambda: (outputs, inputs)),
            ("load_settings", lambda: settings),
            ("sound_client", self.client),
        ):
            patch = mock.patch(f"owlmanager76.sound_ui.{name}", value)
            patch.start()
            self.addCleanup(patch.stop)
        window = QWidget()
        window.resize(1000, 800)
        window.pal = resolve_theme("dark")
        window.cfg = SimpleNamespace(game_data_dir=str(Path(tmp.name) / "Data"), downloads_dir=tmp.name)
        self.addCleanup(window.deleteLater)
        return SoundDialog(window)

    def test_cannot_be_turned_on_without_a_cable(self) -> None:
        dlg = self.dialog(OUT[:1], IN[:1], SoundSettings())
        self.assertFalse(dlg.btn_power.isEnabled())
        self.assertIn("Install VB-CABLE", dlg.lbl_cable.text())

    def test_turning_on_saves_the_choices_and_starts_with_windows(self) -> None:
        dlg = self.dialog(OUT, IN, SoundSettings())
        self.assertEqual([dlg.cmb_output.itemText(i) for i in range(dlg.cmb_output.count())], ["Automatic", "Speakers"])
        dlg.cmb_output.setCurrentIndex(1)
        dlg.btn_power.click()
        self.client.apply_settings.assert_called_with(SoundSettings(enabled=True, output="spk"))
        self.client.set_autostart.assert_called_with(True)
        self.assertIn("CABLE Input", dlg.lbl_game.text())

    def test_asks_for_a_second_cable_for_the_microphone(self) -> None:
        dlg = self.dialog(OUT, IN, SoundSettings())
        dlg.chk_mic.setChecked(True)
        self.assertIn("their own cable", dlg.lbl_cable.text())

    def test_an_unplugged_choice_is_kept(self) -> None:
        dlg = self.dialog(OUT, IN, SoundSettings(output="headset"))
        self.assertEqual(dlg.cmb_output.currentData(), "headset")
        self.client.apply_settings.assert_not_called()


if __name__ == "__main__":
    unittest.main()
