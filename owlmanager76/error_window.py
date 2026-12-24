"""The error window: what went wrong, and a report the user can save to a file or copy.

One window is open at a time. Errors that arrive meanwhile are added to its report.
"""

from __future__ import annotations

import datetime as _dt
import sys
import threading
import time
import traceback
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import logger
from .config import load_config
from .error_report import build_report, summarize
from .i18n import tr
from .paths import get_downloads_dir, open_path_cross_platform
from .qt_theme import build_qpalette, build_qss, load_app_fonts, mono_font
from .scenery import SceneBanner, View
from .theme import ThemePalette, resolve_theme

_MAX_REPORTS = 20
_REPEAT_SECONDS = 5.0


def _palette() -> ThemePalette:
    try:
        return resolve_theme(load_config().theme)
    except Exception:  # the settings file itself may be damaged
        return resolve_theme("dark")


class ErrorWindow(QDialog):
    def __init__(self, heading: str, lead: str, summary: str, report: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reports = [report]
        self._more = 0
        self.setWindowTitle(tr("OwlManager76 Error"))
        self.resize(720, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 16)
        lay.setSpacing(0)

        banner = SceneBanner(_palette(), View(focal=1.9, center=0.72, horizon=0.56), 104, fade=1.0)
        banner.set_worried(True)
        title_lay = QVBoxLayout(banner)
        title_lay.setContentsMargins(20, 0, 20, 0)
        title = QLabel(heading)
        title.setObjectName("sectionTitle")
        title_lay.addWidget(title, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(banner)

        body = QVBoxLayout()
        body.setContentsMargins(20, 14, 20, 0)
        body.setSpacing(10)
        lay.addLayout(body, 1)
        body.addWidget(self._text(lead))
        self.lbl_summary = self._text(summary, "easyCardHeading")
        self.lbl_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.addWidget(self.lbl_summary)
        self.lbl_more = self._text("")
        self.lbl_more.hide()
        body.addWidget(self.lbl_more)

        self.txt_report = QPlainTextEdit()
        self.txt_report.setReadOnly(True)
        self.txt_report.setFont(mono_font(9))
        self.txt_report.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.txt_report.setAccessibleName(tr("Error report"))
        body.addWidget(self.txt_report, 1)
        self.lbl_note = self._text(
            tr("The report leaves out your user name in folder paths and your Nexus Mods key."), "mutedLabel"
        )
        body.addWidget(self.lbl_note)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_save = QPushButton(tr("Save to file..."))
        self.btn_save.setObjectName("btnEasyPrimary")
        self.btn_save.setDefault(True)
        self.btn_save.clicked.connect(self._save)
        self.btn_copy = QPushButton(tr("Copy report"))
        self.btn_copy.clicked.connect(self._copy)
        self.btn_log = QPushButton(tr("Open Log File"))
        self.btn_log.clicked.connect(self._open_log)
        self.btn_close = QPushButton(tr("Close"))
        self.btn_close.clicked.connect(self.reject)
        for button in (self.btn_save, self.btn_copy, self.btn_log):
            row.addWidget(button)
        row.addStretch(1)
        row.addWidget(self.btn_close)
        body.addLayout(row)
        self._show_reports()

    @staticmethod
    def _text(text: str, name: str = "") -> QLabel:
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        if name:
            label.setObjectName(name)
        return label

    def report(self) -> str:
        return ("\n" + "=" * 72 + "\n\n").join(self._reports)

    def add(self, report: str | None) -> None:
        """Count one more error. `report` is None when the report already has the same one."""
        self._more += 1
        if report is not None and len(self._reports) < _MAX_REPORTS:
            self._reports.append(report)
            self._show_reports()
        self.lbl_more.setText(
            tr("{count} more {count|error|errors} happened while this window was open.", count=self._more)
        )
        self.lbl_more.show()

    def _show_reports(self) -> None:
        self.txt_report.setPlainText(self.report())

    def _copy(self) -> None:
        QApplication.clipboard().setText(self.report())
        self.lbl_note.setText(tr("Copied. You can paste the report now."))

    def _save(self) -> None:
        name = f"OwlManager76-error-{_dt.datetime.now():%Y%m%d-%H%M%S}.txt"
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Save error report"), str(get_downloads_dir() / name), tr("Text files (*.txt)")
        )
        if not path:
            return
        try:
            Path(path).write_text(self.report(), encoding="utf-8")
        except OSError as exc:
            self.lbl_note.setText(tr("Could not save the report: {exc}", exc=exc))
        else:
            self.lbl_note.setText(tr("Saved to {path}", path=path))

    def _open_log(self) -> None:
        if logger.LOG_FILE.is_file():
            open_path_cross_platform(logger.LOG_FILE)
        else:
            self.lbl_note.setText(tr("File not found:\n{path}", path=logger.LOG_FILE))


def _signature(exc: BaseException) -> tuple[str, str, int]:
    """The kind of error and the line that raised it."""
    frames = traceback.extract_tb(exc.__traceback__)
    return (type(exc).__name__, frames[-1].filename, frames[-1].lineno or 0) if frames else (type(exc).__name__, str(exc), 0)


class _ErrorCenter(QObject):
    """Lives in the main thread and decides whether an error opens a window, joins one or is a repeat."""

    raised = pyqtSignal(str, object)

    def __init__(self) -> None:
        super().__init__()
        self.window: ErrorWindow | None = None
        self._in_window: set[tuple[str, str, int]] = set()
        self._last_seen: dict[tuple[str, str, int], float] = {}

    def _on_raised(self, context: str, exc: BaseException) -> None:
        now, key = time.monotonic(), _signature(exc)
        last = self._last_seen.get(key)
        self._last_seen[key] = now
        if self._open_window() is None and last is not None and now - last < _REPEAT_SECONDS:
            return  # an error that repeats by itself must not reopen the window the user just closed
        self.show_error(
            tr("Something went wrong"),
            tr("OwlManager76 ran into an unexpected error. You can keep using it. If something looks wrong, restart it."),
            context,
            exc,
            QApplication.activeModalWidget() or QApplication.activeWindow(),
        )

    def _open_window(self) -> ErrorWindow | None:
        if self.window is not None and (sip.isdeleted(self.window) or not self.window.isVisible()):
            self.window = None
        return self.window

    def show_error(self, heading: str, lead: str, context: str, exc: BaseException, parent: QWidget | None) -> None:
        key = _signature(exc)
        window = self._open_window()
        if window is not None:
            window.add(None if key in self._in_window else build_report(context, exc))
            self._in_window.add(key)
            return
        try:
            self.window = ErrorWindow(heading, lead, summarize(exc), build_report(context, exc), parent)
            self._in_window = {key}
            self.window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            self.window.open()
        except Exception as window_exc:
            self.window = None
            logger.emit_exception("The error window failed", window_exc)
            QMessageBox.critical(parent, tr("OwlManager76 Error"), summarize(exc))


_center: _ErrorCenter | None = None
_center_lock = threading.Lock()


def _get_center() -> _ErrorCenter:
    global _center
    with _center_lock:
        if _center is None or sip.isdeleted(_center):
            _center = _ErrorCenter()
            app = QApplication.instance()
            if app is not None:
                _center.moveToThread(app.thread())
            # Queued, so a window never opens in the middle of a paint event or in another thread.
            # Connected after the move, because PyQt binds the slot to the thread the object is in now.
            _center.raised.connect(_center._on_raised, Qt.ConnectionType.QueuedConnection)
        return _center


def report_unexpected(context: str, exc: BaseException) -> None:
    """Show an error nobody caught. Safe to call from any thread."""
    _get_center().raised.emit(context, exc)


def show_task_error(parent: QWidget | None, label: str, exc: BaseException) -> None:
    """Show that a task the user started has failed. Call it from the main thread."""
    _get_center().show_error(
        tr("That did not work"), tr("This step failed: {label}", label=label.rstrip(". …")), label, exc, parent
    )


def show_fatal_error(exc: BaseException) -> None:
    """Show why the app could not start, and wait until the user closes the window."""
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    if not app.styleSheet():
        app.setStyle("Fusion")
        load_app_fonts()
        qss, pal = build_qss(_palette().name)
        app.setPalette(build_qpalette(pal))
        app.setStyleSheet(qss)
    ErrorWindow(
        tr("OwlManager76 could not start"),
        tr("Save or copy the report below, and include it when you ask for help."),
        summarize(exc),
        build_report("Startup", exc),
    ).exec()
