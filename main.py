"""Entry point for OwlManager76 v3.0.0 (PyQt6 default; pass --tk for legacy Tkinter UI)."""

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


def _install_global_exception_hooks() -> None:
    """Install sys.excepthook and threading.excepthook to log & surface unexpected crashes."""
    def _log_crash(kind: str, exc_type, exc_value, exc_tb) -> str:
        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        try:
            from owlmanager76.logger import emit

            emit("ERROR", f"Unhandled {kind}: {exc_value}\n{tb_text}")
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

            if QApplication.instance() is not None:
                QMessageBox.critical(
                    None,
                    "OwlManager76 Unexpected Error",
                    f"{exc_type.__name__}: {exc_value}\n\nDetails were written to the activity log.\n\n{tb_text[-700:]}",
                )
                return
        except Exception:
            pass
        _show_fatal(f"{exc_type.__name__}: {exc_value}\n\n{tb_text[-700:]}")

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        _log_crash(f"thread exception ({args.thread.name if args.thread else 'worker'})", args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook


def main() -> None:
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

    try:
        from owlmanager76.qt_gui import run_qt_gui

        run_qt_gui()
    except Exception:
        _show_fatal(f"OwlManager76 failed to start:\n\n{traceback.format_exc()}")
        sys.exit(1)


if __name__ == "__main__":
    main()
