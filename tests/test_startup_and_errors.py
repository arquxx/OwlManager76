"""Tests for the loading screen, the error report and the error window."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import main as app_main  # noqa: E402
from owlmanager76 import error_report, error_window, startup  # noqa: E402
from owlmanager76.config import AppConfig  # noqa: E402
from owlmanager76.i18n import set_language  # noqa: E402
from owlmanager76.loading_screen import DESIGNS, LoadingScreen, splash_file  # noqa: E402
from owlmanager76.qt_gui import OwlManager76Window  # noqa: E402

app = QApplication.instance() or QApplication(["test"])


def _raised(exc: Exception) -> Exception:
    try:
        raise exc
    except Exception as caught:
        return caught


class ReportTests(unittest.TestCase):
    # Built from parts, because CI rejects files that contain real-looking user folders.
    WIN = "C:" + "\\" + "Users" + "\\"

    def test_user_names_and_keys_are_left_out(self) -> None:
        home = self.WIN + "Jan Kowalski"
        text = "\n".join(
            [
                home + r"\Documents\My Games\Fallout 76",
                repr(home + r"\AppData"),
                home.replace("\\", "/") + "/Downloads",
                "D:" + self.WIN[2:] + r"Anna\Desktop\mod.7z",
                "/" + "home" + "/deck/.local/share",
                "https://cdn.example/file.7z?md5=abc123&expires=99&user_id=4242",
                "apikey header SECRET-KEY",
            ]
        )
        with mock.patch.object(error_report.Path, "home", return_value=home):
            clean = error_report.redact(text, "SECRET-KEY")
        for private in ("Jan", "Kowalski", "Anna", "deck", "abc123", "4242", "SECRET-KEY"):
            self.assertNotIn(private, clean)
        self.assertIn(r"~\Documents\My Games\Fallout 76", clean)
        self.assertIn(r"\Desktop\mod.7z", clean)

    def test_report_names_the_error_and_where_it_happened(self) -> None:
        report = error_report.build_report("Reading INI", _raised(ValueError("bad line 12")))
        for part in ("Context:  Reading INI", "ValueError: bad line 12", "in _raised", "log lines"):
            self.assertIn(part, report)

    def test_a_damaged_settings_file_does_not_stop_the_report(self) -> None:
        with mock.patch.object(error_report, "load_config", side_effect=OSError("disk")):
            report = error_report.build_report("Startup", _raised(ValueError("x")))
        self.assertIn("could not be read (OSError: disk)", report)


class ErrorWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        error_window._center = None
        self.addCleanup(setattr, sys, "excepthook", sys.excepthook)
        self.addCleanup(setattr, threading, "excepthook", threading.excepthook)
        app_main._install_global_exception_hooks()
        stderr = mock.patch("sys.stderr")
        stderr.start()
        self.addCleanup(stderr.stop)
        self.addCleanup(self._close)

    def _window(self) -> error_window.ErrorWindow | None:
        for _ in range(5):
            app.processEvents()
        return error_window._get_center()._open_window()

    def _close(self) -> None:
        window = self._window()
        if window is not None:
            window.close()
        app.processEvents()

    def _raise_in_event_loop(self, exc: Exception) -> None:
        def fail() -> None:
            raise exc

        QTimer.singleShot(0, fail)

    def test_an_error_nobody_caught_opens_one_window(self) -> None:
        self._raise_in_event_loop(KeyError("first"))
        window = self._window()
        self.assertIsNotNone(window)
        self.assertIn("KeyError: 'first'", window.lbl_summary.text())
        self.assertIn("in fail", window.report())
        self.assertTrue(window.lbl_more.isHidden())

        self._raise_in_event_loop(ValueError("second"))
        self._raise_in_event_loop(ValueError("second"))
        self.assertIs(self._window(), window)
        self.assertIn("2 more errors", window.lbl_more.text())
        self.assertEqual(window.report().count("OwlManager76 error report"), 2)

    def test_a_repeating_error_does_not_reopen_the_closed_window(self) -> None:
        with mock.patch.object(error_window.time, "monotonic") as clock:
            clock.return_value = 100.0
            self._raise_in_event_loop(KeyError("again"))
            self._window().close()
            for second in (101.0, 105.0, 109.0):  # each repeat starts the wait anew
                clock.return_value = second
                self._raise_in_event_loop(KeyError("again"))
                self.assertIsNone(self._window())
            clock.return_value = 120.0
            self._raise_in_event_loop(KeyError("again"))
            self.assertIsNotNone(self._window())

    def test_an_error_in_another_thread_opens_the_window(self) -> None:
        def fail() -> None:
            raise RuntimeError("from a thread")

        worker = threading.Thread(target=fail)
        worker.start()
        worker.join()
        window = self._window()
        self.assertIn("from a thread", window.report())
        self.assertIs(window.thread(), app.thread())

    def test_a_failed_task_names_the_step(self) -> None:
        error_window.show_task_error(None, "Fetching files...", _raised(OSError("offline")))
        window = self._window()
        self.assertIn("This step failed: Fetching files", [w.text() for w in window.findChildren(error_window.QLabel)])
        window.close()
        # Trying again at once must show the error again.
        error_window.show_task_error(None, "Fetching files...", _raised(OSError("offline")))
        self.assertIsNotNone(self._window())

    def test_copy_and_save(self) -> None:
        error_window.show_task_error(None, "Zażółć", _raised(OSError("offline")))
        window = self._window()
        window.btn_copy.click()
        self.assertEqual(app.clipboard().text(), window.report())
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "report.txt"
            with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                window.btn_save.click()
            self.assertEqual(target.read_text(encoding="utf-8"), window.report())
            self.assertIn(str(target), window.lbl_note.text())
            missing = Path(tmp) / "gone" / "report.txt"
            with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(missing), "")):
                window.btn_save.click()
            self.assertIn("Could not save", window.lbl_note.text())

    def test_a_plain_message_replaces_a_window_that_cannot_open(self) -> None:
        with mock.patch.object(error_window, "SceneBanner", side_effect=RuntimeError("no paint")), mock.patch.object(
            QMessageBox, "critical"
        ) as plain:
            self._raise_in_event_loop(KeyError("original"))
            self.assertIsNone(self._window())
        plain.assert_called_once()
        self.assertIn("original", plain.call_args.args[2])

    def test_a_failed_start_shows_the_report_and_exits(self) -> None:
        shown: list[str] = []
        with mock.patch.object(startup, "run_app", side_effect=RuntimeError("no start")), mock.patch.object(
            error_window.ErrorWindow, "exec", new=lambda window: shown.append(window.report())
        ), mock.patch.object(sys, "argv", ["main.py"]), mock.patch.object(app_main, "_install_qt_message_handler"):
            with self.assertRaises(SystemExit) as stop:
                app_main.main()
        self.assertEqual(stop.exception.code, 1)
        self.assertIn("RuntimeError: no start", shown[0])


    @unittest.skipUnless(sys.platform == "win32", "Windows empties its clipboard when the owner exits without handing it over")
    def test_the_copied_report_survives_closing_the_app(self) -> None:
        script = (
            "import sys; from PyQt6.QtCore import QTimer; from owlmanager76 import error_window as ew\n"
            "show = ew.ErrorWindow.showEvent\n"
            "def on_show(window, event):\n"
            "    show(window, event)\n"
            "    QTimer.singleShot(300, lambda: (window.btn_copy.click(), window.btn_close.click()))\n"
            "ew.ErrorWindow.showEvent = on_show\n"
            "ew.show_fatal_error(RuntimeError('copied and closed'))\n"
            "sys.exit(1)\n"
        )
        env = os.environ | {"QT_QPA_PLATFORM": "windows"}
        done = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 1, done.stderr)
        pasted = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"], capture_output=True, text=True, timeout=60
        ).stdout
        self.assertIn("RuntimeError: copied and closed", pasted)


class LoadingScreenTests(unittest.TestCase):
    def tearDown(self) -> None:
        set_language("en")

    def test_every_design_draws_in_both_languages(self) -> None:
        for language in ("en", "pl"):
            set_language(language)
            for design in DESIGNS:
                with self.subTest(design=design, language=language):
                    self.assertTrue(splash_file(design).is_file())
                    screen = LoadingScreen(design)
                    self.assertFalse(screen._art.isNull())
                    screen.step("Halfway", 50)
                    image = screen.grab().toImage()
                    y = round((screen.height() - 18) * image.devicePixelRatio())
                    self.assertNotEqual(image.pixelColor(image.width() // 4, y), image.pixelColor(image.width() * 3 // 4, y))

    def test_words_on_a_picture_follow_the_language(self) -> None:
        for language in ("en", "pl"):
            set_language(language)
            self.assertEqual(splash_file("valley").name, f"valley-{language}.jpg")
            self.assertEqual(splash_file("gear").name, "gear.jpg")

    def test_a_missing_picture_does_not_stop_the_start(self) -> None:
        LoadingScreen("not a design").grab()

    def test_the_bar_never_goes_back(self) -> None:
        screen = LoadingScreen()
        screen.step("a", 60)
        screen.step("b", 40)
        self.assertEqual((screen.message, screen.percent), ("b", 60))

    def test_the_main_window_reports_rising_steps(self) -> None:
        steps: list[tuple[str, int]] = []
        with mock.patch(
            "owlmanager76.qt_gui.load_config",
            return_value=AppConfig(update_consent_asked=True, auto_check_updates=False, system_setup_prompt_asked=True),
        ), mock.patch.object(OwlManager76Window, "_run_browse"):
            window = OwlManager76Window(app, on_step=lambda message, percent: steps.append((message, percent)))
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        percents = [percent for _message, percent in steps]
        self.assertGreaterEqual(len(steps), 4)
        self.assertEqual(percents, sorted(set(percents)))
        self.assertTrue(all(10 < percent < 100 for percent in percents))

    def test_the_screen_closes_when_the_main_window_fails(self) -> None:
        screens: list[LoadingScreen] = []

        class Screen(LoadingScreen):
            def __init__(self) -> None:
                super().__init__()
                screens.append(self)

        with mock.patch.object(startup, "QApplication", return_value=app), mock.patch.object(
            startup, "LoadingScreen", Screen
        ), mock.patch.object(startup, "offer_system_language"), mock.patch(
            "owlmanager76.qt_gui.OwlManager76Window", side_effect=RuntimeError("broken")
        ):
            with self.assertRaisesRegex(RuntimeError, "broken"):
                startup.run_app()
        self.assertFalse(screens[0].isVisible())


if __name__ == "__main__":
    unittest.main()
