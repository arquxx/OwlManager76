"""The "Performance and fixes" page, and the window's refusal to change files while the game runs."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication, QMessageBox, QPushButton

from owlmanager76 import game_guard, nvidia_profile, performance_ui, qt_gui, shader_cache, system_timer
from owlmanager76.config import AppConfig
from owlmanager76.game_guard import GameRunningError
from owlmanager76.nvidia_profile import ANISO_LEVEL, ANISO_MODE, FPS_CAP, VSYNC, DriverProfile
from owlmanager76.shader_cache import CacheInfo, PurgeResult
from owlmanager76.win_elevate import ElevationCancelled

Yes, No = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


class Now:
    """Runs background work at once, so a test sees the result right after the click."""

    def start(self, fn, on_ok, on_err, on_progress=None) -> None:
        try:
            result = fn(lambda *_args: None) if on_progress else fn()
        except Exception as exc:
            on_err(exc)
        else:
            on_ok(result)


class WindowCase(unittest.TestCase):
    on_windows = True

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def patch(self, target, name: str, new):
        patch = mock.patch.object(target, name, new)
        self.addCleanup(patch.stop)
        return patch.start()

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.data = self.base / "Data"
        self.data.mkdir()
        self.custom = self.base / "Fallout76Custom.ini"
        self.custom.write_bytes(b"[Display]\r\nfDefaultWorldFOV=95\r\n")
        self.prefs = self.base / "Fallout76Prefs.ini"
        self.prefs.write_bytes(b"[Display]\r\niPresentInterval=1\r\n")
        self.cfg = AppConfig(
            ini_path=str(self.custom), game_data_dir=str(self.data), auto_check_updates=False, update_consent_asked=True, ui_mode="easy"
        )
        self.programs: set[str] = set()
        self.profile: DriverProfile | None = DriverProfile("Fallout 76", True)
        self.reach = "switch"
        self.shared = False
        self.patch(game_guard, "process_names", lambda: self.programs)
        self.patch(performance_ui, "process_names", lambda: self.programs)
        self.patch(performance_ui, "_ON_WINDOWS", self.on_windows)
        self.patch(performance_ui, "save_config", mock.Mock())
        self.patch(system_timer, "reach", lambda: self.reach)
        self.patch(system_timer, "shared_requests_on", lambda: self.shared)
        self.patch(nvidia_profile, "read_profile", lambda _exe: self.profile)
        self.can_undo = False
        self.patch(nvidia_profile, "can_undo", lambda: self.can_undo)
        self.patch(shader_cache, "find_caches", lambda: [CacheInfo("DirectX", [], 2, 3 * 1024**2)])
        self.info = self.patch(QMessageBox, "information", mock.Mock())
        self.question = self.patch(QMessageBox, "question", mock.Mock(return_value=Yes))
        self.warning = self.patch(QMessageBox, "warning", mock.Mock(return_value=No))
        self.win = self.window()
        self.page = self.win.performance_page

    def window(self) -> qt_gui.OwlManager76Window:
        with (
            mock.patch.object(qt_gui, "load_config", return_value=self.cfg),
            mock.patch.object(qt_gui, "save_config"),
            mock.patch.object(qt_gui.OwlManager76Window, "_run_browse"),
        ):
            win = qt_gui.OwlManager76Window(self.app)
        win.runner = Now()
        self.addCleanup(self.discard, win)
        return win

    def discard(self, win: qt_gui.OwlManager76Window) -> None:
        """Every window still alive slows the next one down, because the theme restyles them all."""
        win.close()
        win.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def said(self) -> str:
        return " | ".join(str(arg) for call in self.info.call_args_list for arg in call.args[1:])


class PageTests(WindowCase):
    def test_opens_from_the_menu_in_both_modes(self) -> None:
        for mode in ("easy", "advanced"):
            with mock.patch.object(qt_gui, "save_config"), mock.patch.object(self.win, "_run_browse"):
                self.win._apply_ui_mode(mode)
            self.win._select_view("performance")
            self.assertEqual(self.win._active_view, "performance")
            self.assertFalse(self.win._nav_btns["performance"][0].isHidden())
            self.assertIn("16x filtering off, Fast V-Sync off, frame rate limit off", self.page.lbl_nvidia.text())
            self.assertFalse(self.page.game_vsync_row.isHidden())
        self.assertIn("iPresentInterval", self.page.lbl_game_vsync.text())
        self.prefs.write_bytes(b"[Display]\r\niPresentInterval=0\r\n")
        self.page.refresh()
        self.assertTrue(self.page.game_vsync_row.isHidden())

    def test_no_nvidia_card(self) -> None:
        self.profile = None
        self.page.refresh()
        self.assertTrue(self.page.nvidia_box.isHidden())
        self.assertIn("No active NVIDIA", self.page.lbl_nvidia.text())

    def test_applies_what_is_ticked(self) -> None:
        self.page.refresh()
        self.page.rad_caps[122].setChecked(True)
        after = DriverProfile("Fallout 76", True, values={ANISO_MODE: "1", ANISO_LEVEL: "16", VSYNC: str(0x18888888), FPS_CAP: "122"})
        with mock.patch.object(nvidia_profile, "apply_settings", return_value=after) as apply:
            self.page.btn_nvidia.click()
        self.assertEqual(apply.call_args.args[:2], ("Fallout76.exe", {ANISO_MODE: 1, ANISO_LEVEL: 16, VSYNC: 0x18888888, FPS_CAP: 122}))
        self.warning.assert_not_called()
        self.assertIn("16x filtering on, Fast V-Sync on, frame rate limit 122 FPS", self.page.lbl_nvidia.text())
        self.assertIn("Undo", self.said())

    def test_more_than_122_needs_a_second_yes(self) -> None:
        self.page.refresh()
        self.assertTrue(self.page.risk_row.isHidden())
        self.page.rad_higher.setChecked(True)
        self.assertFalse(self.page.risk_row.isHidden())
        self.assertGreater(self.page.spin_cap.minimum(), 122)
        self.page.spin_cap.setValue(200)
        with mock.patch.object(nvidia_profile, "apply_settings", return_value=self.profile) as apply:
            self.page.btn_nvidia.click()
            apply.assert_not_called()
            self.warning.return_value = Yes
            self.page.btn_nvidia.click()
        self.assertEqual(apply.call_args.args[1][FPS_CAP], 200)

    def test_shows_the_choices_that_are_already_set(self) -> None:
        self.can_undo = True
        self.profile = DriverProfile("Fallout 76", True, values={VSYNC: str(0x18888888), FPS_CAP: "165"})
        self.page.refresh()
        self.assertFalse(self.page.chk_aniso.isChecked())
        self.assertTrue(self.page.chk_fast.isChecked())
        self.assertEqual(self.page._chosen_cap(), 165)
        self.assertTrue(self.page.btn_nvidia_undo.isEnabled())
        with mock.patch.object(nvidia_profile, "undo_settings", return_value=DriverProfile("Fallout 76", True)) as undo:
            self.page.btn_nvidia_undo.click()
        self.assertEqual(undo.call_args.args[0], "Fallout76.exe")

    def test_keeps_a_limit_that_was_there_before(self) -> None:
        for cap, chosen in ((62, 62), (122, 122), (60, None), (144, 144)):
            self.profile = DriverProfile("Fallout 76", True, values={FPS_CAP: str(cap)})
            self.page.refresh()
            self.assertEqual(self.page._chosen_cap(), chosen)
            self.assertTrue(self.page.chk_aniso.isChecked() and self.page.chk_fast.isChecked())

    def test_game_pass_has_its_own_program_name(self) -> None:
        self.cfg.game_edition = "gamepass"
        self.assertEqual(self.page._exe(), "Project76_GamePass.exe")

    def test_no_in_the_windows_prompt_is_not_an_error(self) -> None:
        self.page.refresh()
        with (
            mock.patch.object(nvidia_profile, "apply_settings", side_effect=ElevationCancelled("The answer was No.")),
            mock.patch.object(QMessageBox, "exec", side_effect=AssertionError("error window")),
        ):
            self.page.btn_nvidia.click()
        self.assertIn("The answer was No.", self.said())
        self.assertTrue(self.page.nvidia_box.isEnabled())

    def test_clears_only_ticked_caches_after_a_question(self) -> None:
        self.page.refresh()
        self.assertFalse(self.page.btn_caches.isEnabled())
        self.assertTrue(self.page.chk_caches["AMD"].isHidden())
        self.page.chk_caches["DirectX"].setChecked(True)
        with mock.patch.object(shader_cache, "clear_caches", return_value=PurgeResult(1, 1024**2, 1)) as clear:
            self.question.return_value = No
            self.page.btn_caches.click()
            clear.assert_not_called()
            self.question.return_value = Yes
            self.page.btn_caches.click()
        self.assertEqual([c.name for c in clear.call_args.args[0]], ["DirectX"])
        self.assertIn("Removed 1.0 MB", self.said())
        self.assertIn("1 file is in use", self.said())

    def test_marks_overlay_programs_that_run(self) -> None:
        self.programs = {"discord.exe", "rtss.exe"}
        self.page.refresh()
        running = [programs[0] for label, programs in self.page.lbl_overlays if not label.isHidden()]
        self.assertEqual(running, ["discord.exe", "msiafterburner.exe"])

    def test_timer_is_held_only_while_the_game_runs(self) -> None:
        request = self.page.request = mock.Mock(active=False)
        request.set.side_effect = lambda on: setattr(request, "active", on)
        with mock.patch.object(system_timer, "current_ms", return_value=0.5):
            self.programs = {"fallout76.exe"}
            self.win._watch_game()
            self.assertFalse(request.active)  # off until the user turns it on
            self.page.chk_timer.setChecked(True)
            self.assertTrue(self.cfg.fine_timer)
            self.assertTrue(request.active)
            self.programs = set()
            self.win._watch_game()
        self.assertFalse(request.active)

    def test_timer_is_not_offered_where_it_cannot_reach_the_game(self) -> None:
        self.reach = "self"
        self.cfg.fine_timer = True
        page = self.window().performance_page
        self.assertFalse(page.chk_timer.isEnabled())
        self.assertFalse(page.chk_timer.isChecked())
        self.assertTrue(page.btn_timer.isHidden())

    def test_windows_timer_setting_can_be_turned_on_and_off(self) -> None:
        def change(on: bool) -> None:
            self.shared = on

        with mock.patch.object(system_timer, "set_shared_requests", side_effect=change) as setting:
            self.question.return_value = No
            self.page.btn_timer.click()
            setting.assert_not_called()
            self.question.return_value = Yes
            self.page.btn_timer.click()
            self.assertTrue(self.shared)
            self.assertIn("off", self.page.btn_timer.text())
            self.page.btn_timer.click()
        self.assertFalse(self.shared)

    def test_opens_the_sound_window(self) -> None:
        sound = mock.Mock()
        with mock.patch.dict("sys.modules", {"owlmanager76.sound_ui": sound}):
            next(b for b in self.page.findChildren(QPushButton) if b.text() == "Open").click()
        sound.SoundDialog.assert_called_once_with(self.win)


class LinuxPageTests(WindowCase):
    on_windows = False

    def test_shows_only_what_works_there(self) -> None:
        self.win._select_view("performance")
        self.win._watch_game()
        self.assertFalse(hasattr(self.page, "nvidia_box"))
        self.assertFalse(hasattr(self.page, "chk_timer"))
        self.assertEqual(len(self.page.lbl_overlays), 2)
        self.assertNotIn("Open", [b.text() for b in self.page.findChildren(QPushButton)])


class RunningGameTests(WindowCase):
    def setUp(self) -> None:
        super().setUp()
        self.before = self.custom.read_bytes(), self.prefs.read_bytes()
        self.programs = {"fallout76.exe"}

    def assertNothingChanged(self) -> None:
        self.assertEqual((self.custom.read_bytes(), self.prefs.read_bytes()), self.before)

    def test_banner_follows_the_game(self) -> None:
        self.assertTrue(self.win.game_banner.isHidden())
        self.win._watch_game()
        self.assertFalse(self.win.game_banner.isHidden())
        self.programs = set()
        self.win._watch_game()
        self.assertTrue(self.win.game_banner.isHidden())

    def test_actions_stop_before_they_ask_anything(self) -> None:
        self.page.refresh()
        self.page.chk_caches["DirectX"].setChecked(True)
        preset = self.base / "mine.ini"
        preset.write_text("[Display]\nfDefaultWorldFOV=90\n", encoding="utf-8")
        win = self.win
        actions = {
            "save the load order": win._save_load_order,
            "apply the easy settings": win._apply_easy_tweaks,
            "apply a preset": lambda: win._merge_preset_file(preset),
            "add a setting": win._add_ini_key_dialog,
            "install archives": win._install_local_archives_dialog,
            "download and install": lambda: win._download_selected_pairs([(1, 1)], "fallout76", "key"),
            "turn on every plugin": lambda: win._set_all_xscal_plugins(True),
            "move plugins": win._fix_misplaced_xscal_dlls,
            "apply Linux settings": win.linux_optimizer_page._apply_linux_qol,
            "change the driver": self.page._apply_nvidia,
            "undo the driver": self.page._undo_nvidia,
            "clear shader caches": self.page._clear_caches,
        }
        refuse = mock.Mock(side_effect=AssertionError("went on although the game runs"))
        with (
            mock.patch.object(qt_gui.QFileDialog, "getOpenFileNames", refuse),
            mock.patch.object(qt_gui.QInputDialog, "getText", refuse),
            mock.patch.object(qt_gui.PresetDialog, "exec", refuse),
            mock.patch.object(win, "_run_bg", refuse),
        ):
            for name, action in actions.items():
                with self.subTest(action=name):
                    self.info.reset_mock()
                    action()
                    self.info.assert_called_once()
                    self.assertIn("Close Fallout 76 first", self.said())
        self.assertNothingChanged()

    def test_backups_are_not_restored(self) -> None:
        backup = self.custom.with_name("Fallout76Custom.ini.20260101_000000.bak")
        backup.write_bytes(b"[Display]\r\nfDefaultWorldFOV=80\r\n")
        row = mock.Mock()
        row.data.return_value = ("ini_bak", str(backup))
        with mock.patch.object(self.win.backups_tree, "selectedItems", return_value=[row]):
            self.win._restore_selected_backup()
            self.assertIn("Close Fallout 76 first", self.said())
            self.assertNothingChanged()
            self.programs = set()
            self.win._restore_selected_backup()
        self.assertEqual(self.custom.read_bytes(), backup.read_bytes())

    def test_undo_of_a_preset_waits_for_the_game_to_close(self) -> None:
        self.programs = set()
        preset = self.base / "mine.ini"
        preset.write_text("[Display]\nfDefaultWorldFOV=90\n", encoding="utf-8")
        answers = []

        def ask(_title: str, _changed: int) -> bool:
            # The player looks around in the game first, presses Undo, then closes the game and presses it again
            self.programs = set() if answers else {"fallout76.exe"}
            answers.append(False)
            return False

        with (
            mock.patch.object(qt_gui.PresetDialog, "exec", return_value=qt_gui.PresetDialog.DialogCode.Accepted),
            mock.patch.object(self.win, "_ask_keep_preset", ask),
        ):
            self.win._merge_preset_file(preset)
        self.assertEqual(len(answers), 2)
        self.assertIn("Close Fallout 76 first", self.said())
        self.assertNothingChanged()

    def test_a_game_started_during_the_work_gives_the_same_plain_message(self) -> None:
        def work() -> None:
            raise GameRunningError()

        failed = mock.Mock()
        with mock.patch.object(QMessageBox, "exec", side_effect=AssertionError("error window")):
            self.win._run_bg(work, mock.Mock(), "Copying", on_err=failed)
        failed.assert_called_once()
        self.assertIn("Close Fallout 76 first", self.said())


if __name__ == "__main__":
    unittest.main()
