"""Entry point for OwlManager76 v3.0.0 (PyQt6 default; pass --tk for legacy Tkinter UI).

--ba2-studio [archive.ba2] opens only the BA2 Studio window.
--sound-keeper keeps the game's sound and microphone connected, with a tray icon and no window.
--sound-keeper-quit stops it (used by the Windows installer), and with --forget also removes its autostart.
"""

from __future__ import annotations

import sys
import threading
import traceback
from pathlib import Path


def _show_fatal(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)
    # Show readable GUI alert if PyQt6 failed (e.g. double-clicked without .venv)
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, msg, "OwlManager76 Error", 0x10)
        except Exception:
            pass


def _install_qt_message_handler() -> None:
    """Forward Qt framework warnings/criticals/fatals into owlmanager76 rotating logger."""
    try:
        from PyQt6.QtCore import QtMsgType, qInstallMessageHandler
        from owlmanager76.logger import emit

        def _qt_handler(msg_type, _ctx, message: str) -> None:
            txt = (message or "").strip()
            if not txt:
                return
            if msg_type in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
                emit("ERROR", f"[Qt] {txt}")
            elif msg_type == QtMsgType.QtWarningMsg:
                emit("WARN", f"[Qt] {txt}")
            else:
                emit("DEBUG", f"[Qt] {txt}")

        qInstallMessageHandler(_qt_handler)
    except Exception:
        pass


def _install_global_exception_hooks() -> None:
    """Install sys.excepthook, threading.excepthook, and Qt message handler to log & surface crashes."""
    def _log_crash(kind: str, exc_type, exc_value, exc_tb) -> str:
        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        try:
            from owlmanager76.logger import emit_exception

            emit_exception(f"Unhandled {kind}", exc_value)
        except Exception:
            pass
        print(f"[OwlManager76] Unhandled {kind}:\n{tb_text}", file=sys.stderr, flush=True)
        return tb_text

    def _sys_hook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        tb_text = _log_crash("exception", exc_type, exc_value, exc_tb)
        try:
            from PyQt6.QtWidgets import QApplication, QMessageBox
            from owlmanager76.i18n import tr
            from owlmanager76.logger import LOG_FILE
            from owlmanager76.paths import open_path_cross_platform

            if QApplication.instance() is not None:
                box = QMessageBox()
                box.setIcon(QMessageBox.Icon.Critical)
                box.setWindowTitle(tr("OwlManager76 Unexpected Error"))
                box.setText(f"{exc_type.__name__}: {exc_value}")
                box.setInformativeText(tr("Full details were written to:\n{LOG_FILE}", LOG_FILE=LOG_FILE))
                box.setDetailedText(tb_text)
                btn_log = box.addButton(tr("Open Log File"), QMessageBox.ButtonRole.ActionRole)
                box.addButton(QMessageBox.StandardButton.Ok)
                box.exec()
                if box.clickedButton() == btn_log and LOG_FILE.is_file():
                    open_path_cross_platform(LOG_FILE)
                return
        except Exception:
            pass
        _show_fatal(f"{exc_type.__name__}: {exc_value}\n\n{tb_text[-700:]}")

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        _log_crash(f"thread exception ({args.thread.name if args.thread else 'worker'})", args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook


def _preflight_runtime_env() -> None:
    """Ensure a valid temp dir exists and catch running frozen .exe from inside an unextracted ZIP."""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if not (exe_dir / "_internal").is_dir():
            _show_fatal(
                "OwlManager76 was launched without its '_internal' folder.\n\n"
                "If you double-clicked OwlManager76.exe inside a ZIP file, please EXTRACT the entire "
                "ZIP archive to a normal folder first (e.g. C:\\Games\\OwlManager76), then run OwlManager76.exe."
            )
            sys.exit(1)
    try:
        from owlmanager76.paths import ensure_process_temp_dir

        ensure_process_temp_dir()
    except Exception as exc:
        _show_fatal(
            f"Temporary folder check failed:\n{exc}\n\n"
            "Verify your Windows %TEMP% folder exists and is not blocked by antivirus."
        )
        sys.exit(1)


def main() -> None:
    _preflight_runtime_env()
    _install_global_exception_hooks()
    if "--tk" in sys.argv:
        from owlmanager76.gui import run_gui

        run_gui()
        return

    try:
        import PyQt6  # noqa: F401
        import PIL  # noqa: F401
    except ImportError as exc:
        root = Path(__file__).resolve().parent
        hint = "launch_owlmanager76.bat" if sys.platform == "win32" else "./launch_linux.sh"
        _show_fatal(
            f"Missing dependency: {exc}\n\n"
            f"Please start OwlManager76 using {hint}\n"
            f"(it automatically installs PyQt6 and Pillow into .venv),\n"
            f"or run: pip install -r \"{root / 'requirements.txt'}\""
        )
        sys.exit(1)

    _install_qt_message_handler()
    try:
        if "--ba2-studio" in sys.argv:
            from owlmanager76.ba2_studio import run_ba2_studio

            after_flag = sys.argv[sys.argv.index("--ba2-studio") + 1 :]
            run_ba2_studio(Path(after_flag[0]) if after_flag else None)
            return

        if "--sound-keeper" in sys.argv:
            from owlmanager76.sound_keeper import run_sound_keeper

            sys.exit(run_sound_keeper())
        if "--sound-keeper-quit" in sys.argv:
            from owlmanager76.sound_client import quit_keeper

            quit_keeper(forget="--forget" in sys.argv)
            return

        from owlmanager76.qt_gui import run_qt_gui

        run_qt_gui()
    except Exception as exc:
        try:
            from owlmanager76.logger import emit_exception

            emit_exception("Fatal startup error", exc)
        except Exception:
            pass
        _show_fatal(f"OwlManager76 failed to start:\n\n{traceback.format_exc()}")
        sys.exit(1)


if __name__ == "__main__":
    main()
