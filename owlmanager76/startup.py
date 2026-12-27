"""Starts the PyQt6 app. The loading screen is up before the large main window module is imported."""

from __future__ import annotations

import sys

from PyQt6.QtWidgets import QApplication, QMessageBox

from .config import AppConfig, load_config, save_config
from .i18n import DEFAULT_LANGUAGE, set_language, system_language, tr
from .loading_screen import LoadingScreen
from .logger import emit_exception
from .paths import ensure_process_temp_dir
from .qt_i18n import install_qt_translation
from .qt_theme import build_qpalette, build_qss, load_app_fonts
from .sound_client import start_if_enabled


def offer_system_language(cfg: AppConfig) -> None:
    """Offer Polish once on a Polish system. English stays the default until the user picks."""
    if cfg.language_asked or cfg.language != DEFAULT_LANGUAGE or system_language() != "pl":
        return
    box = QMessageBox()
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle("OwlManager76")
    box.setText("Używać OwlManager76 po polsku?\nUse OwlManager76 in Polish?")
    box.setInformativeText("Język zmienisz w każdej chwili na dole okna.\nYou can change the language at the bottom of the window.")
    polish = box.addButton("Polski", QMessageBox.ButtonRole.AcceptRole)
    english = box.addButton("English", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(polish)
    box.setEscapeButton(english)
    box.exec()
    cfg.language = "pl" if box.clickedButton() == polish else DEFAULT_LANGUAGE
    cfg.language_asked = True
    try:
        save_config(cfg)
    except Exception as exc:
        emit_exception("Could not save the chosen language", exc)


def run_app() -> None:
    ensure_process_temp_dir()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    load_app_fonts()
    cfg = load_config()
    qss, pal = build_qss(cfg.theme)
    app.setPalette(build_qpalette(pal))
    app.setStyleSheet(qss)
    offer_system_language(cfg)
    set_language(cfg.language)
    install_qt_translation(app)

    screen = LoadingScreen()
    screen.show()
    app.processEvents()
    try:
        screen.step(tr("Loading the app..."), 10)
        from .qt_gui import OwlManager76Window, keep_main_window

        window = OwlManager76Window(app, on_step=screen.step)
        keep_main_window(window)
        screen.step(tr("Ready."), 100)
        window.greet()
        start_minimized = "--minimized" in sys.argv and cfg.minimize_to_tray and getattr(window, "_tray", None) is not None
        if start_minimized:
            window._notify_tray(tr("OwlManager76 started in the system tray."))
        else:
            window.show()
        app.processEvents()
    finally:
        screen.close()
    start_if_enabled()
    sys.exit(app.exec())
