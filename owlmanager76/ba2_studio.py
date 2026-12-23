"""BA2 Studio: a window for searching, checking and extracting one BA2 archive."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PyQt6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent, QIcon
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from .ba2_engine import Ba2Archive, Ba2AuditReport, Ba2Entry, audit_ba2_for_fo76, extract_entries, read_ba2
from .config import load_config
from .i18n import N_, set_language, tr
from .logger import emit_exception
from .qt_i18n import install_qt_translation
from .qt_theme import build_qpalette, build_qss, load_app_fonts, mono_font
from .qt_workers import BackgroundRunner

_ICON = Path(__file__).resolve().parent.parent / "assets" / "owlmanager76.ico"
_MAX_ERRORS_SHOWN = 200


def _size_text(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


def _files_text(count: int) -> str:
    return tr("{count:,} file" if count == 1 else "{count:,} files", count=count)


class _EntryModel(QAbstractTableModel):
    HEADERS = (N_("File"), N_("Size"), N_("Compressed"))

    def __init__(self) -> None:
        super().__init__()
        self.entries: list[Ba2Entry] = []

    def set_entries(self, entries: list[Ba2Entry]) -> None:
        self.beginResetModel()
        self.entries = entries
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802, B008
        return 0 if parent.isValid() else len(self.entries)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802, B008
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return tr(self.HEADERS[section])
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        entry = self.entries[index.row()]
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return (entry.path, _size_text(entry.effective_size), tr("Yes" if entry.is_compressed else "No"))[column]
        if role == Qt.ItemDataRole.UserRole:  # sorting
            return (entry.path.lower(), entry.effective_size, entry.is_compressed)[column]
        if role == Qt.ItemDataRole.ToolTipRole and column == 0:
            return entry.path
        if role == Qt.ItemDataRole.TextAlignmentRole and column == 1:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None


class Ba2StudioWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.archive: Ba2Archive | None = None
        self.busy = False
        self._runner = BackgroundRunner()
        self.setAcceptDrops(True)
        self.setMinimumSize(720, 480)
        self.resize(1040, 700)
        self.setWindowTitle("BA2 Studio")
        if _ICON.is_file():
            self.setWindowIcon(QIcon(str(_ICON)))

        self.btn_open = QPushButton(tr("Open archive..."))
        self.btn_open.clicked.connect(self._pick_archive)
        self.btn_audit = QPushButton(tr("Check for Fallout 76"))
        self.btn_audit.clicked.connect(self.run_audit)
        self.btn_extract_selected = QPushButton(tr("Extract selected..."))
        self.btn_extract_selected.clicked.connect(lambda: self._pick_folder(self.selected_entries()))
        self.btn_extract_all = QPushButton(tr("Extract all..."))
        self.btn_extract_all.setObjectName("btnAccent")
        self.btn_extract_all.clicked.connect(lambda: self._pick_folder(self.archive.entries if self.archive else []))
        buttons = QHBoxLayout()
        buttons.addWidget(self.btn_open)
        buttons.addWidget(self.btn_audit)
        buttons.addStretch(1)
        buttons.addWidget(self.btn_extract_selected)
        buttons.addWidget(self.btn_extract_all)

        self.summary = QLabel(tr("Open a .ba2 archive, or drop one here."))
        self.summary.setWordWrap(True)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search files by name or folder"))
        self.search.setClearButtonEnabled(True)

        self._model = _EntryModel()
        self._proxy = QSortFilterProxyModel()
        self._proxy.setSourceModel(self._model)
        self._proxy.setSortRole(Qt.ItemDataRole.UserRole)
        self._proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.search.textChanged.connect(self._proxy.setFilterFixedString)
        self.table = QTableView()
        self.table.setModel(self._proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.resizeSection(1, 110)
        header.resizeSection(2, 130)
        self.table.selectionModel().selectionChanged.connect(self._update_buttons)

        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setFont(mono_font(9))
        self.report.setPlaceholderText(tr("Results appear here."))
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.table)
        split.addWidget(self.report)
        split.setSizes([480, 140])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        layout.addLayout(buttons)
        layout.addWidget(self.summary)
        layout.addWidget(self.search)
        layout.addWidget(split, 1)
        self._update_buttons()

    # ── State ───────────────────────────────────────────────────────────────

    def visible_paths(self) -> list[str]:
        return [self._proxy.index(row, 0).data() for row in range(self._proxy.rowCount())]

    def selected_entries(self) -> list[Ba2Entry]:
        rows = self.table.selectionModel().selectedRows()
        return [self._model.entries[self._proxy.mapToSource(index).row()] for index in rows]

    def _update_buttons(self) -> None:
        ready = not self.busy and self.archive is not None
        self.btn_open.setEnabled(not self.busy)
        self.btn_audit.setEnabled(ready)
        self.btn_extract_all.setEnabled(ready and bool(self._model.entries))
        self.btn_extract_selected.setEnabled(ready and self.table.selectionModel().hasSelection())

    def _run(
        self,
        label: str,
        fn: Callable[..., Any],
        on_ok: Callable[[Any], None],
        on_progress: Callable[[int, str], None] | None = None,
    ) -> None:
        if self.busy:
            return
        self.busy = True
        self._update_buttons()
        self.report.setPlainText(label)

        def finish(result: Any) -> None:
            self.busy = False
            on_ok(result)
            self._update_buttons()

        def fail(exc: Exception) -> None:
            self.busy = False
            emit_exception(f"BA2 Studio: {label}", exc)
            self.report.setPlainText(str(exc))
            self._update_buttons()

        self._runner.start(fn, finish, fail, on_progress)

    # ── Actions ─────────────────────────────────────────────────────────────

    def open_archive(self, path: Path) -> None:
        if self.busy:
            return
        self.archive = None
        self._model.set_entries([])
        self.summary.setText(path.name)
        self._run(tr("Opening {name}...", name=path.name), lambda: read_ba2(path), self._show_archive)

    def _show_archive(self, archive: Ba2Archive) -> None:
        self.archive = archive
        self._model.set_entries(archive.entries)
        self.search.clear()
        self.setWindowTitle(f"{archive.path.name} - BA2 Studio")
        kind = tr("General" if archive.archive_type == "GNRL" else "Textures")
        total = _size_text(sum(e.effective_size for e in archive.entries))
        self.summary.setText(
            tr(
                "{name}  |  {kind}, version {version}  |  {files}, {size} extracted",
                name=archive.path.name,
                kind=kind,
                version=archive.version,
                files=_files_text(len(archive.entries)),
                size=total,
            )
        )
        self.report.clear()

    def run_audit(self) -> None:
        archive = self.archive
        if archive is None:
            return

        def show(report: Ba2AuditReport) -> None:
            if not report.findings:
                self.report.setPlainText(tr("No problems found."))
                return
            lines = [tr("Errors: {errors}  |  Warnings: {warnings}", errors=report.error_count, warnings=report.warn_count)]
            self.report.setPlainText("\n".join(lines + [f"[{tr(f.severity)}] {f.message}" for f in report.findings]))

        self._run(tr("Checking {name}...", name=archive.path.name), lambda: audit_ba2_for_fo76(archive), show)

    def extract_to(self, folder: Path, entries: list[Ba2Entry]) -> None:
        archive = self.archive
        if archive is None or not entries:
            return

        def work(progress: Callable[[int, str], None]) -> tuple[int, list[str]]:
            last = -1

            def report_percent(step: Any) -> None:
                nonlocal last
                percent = step.done * 100 // step.total
                if percent != last:
                    last = percent
                    progress(percent, step.path)

            return extract_entries(archive, entries, folder, progress_cb=report_percent)

        def show(result: tuple[int, list[str]]) -> None:
            count, errors = result
            lines = [tr("Extracted {files} to {folder}", files=_files_text(count), folder=folder)]
            if errors:
                lines.append(tr("Could not extract {files}:", files=_files_text(len(errors))))
                lines += errors[:_MAX_ERRORS_SHOWN]
                if len(errors) > _MAX_ERRORS_SHOWN:
                    lines.append(tr("...and {count} more.", count=len(errors) - _MAX_ERRORS_SHOWN))
            self.report.setPlainText("\n".join(lines))

        self._run(
            tr("Extracting {files}...", files=_files_text(len(entries))),
            work,
            show,
            lambda percent, name: self.report.setPlainText(tr("Extracting... {percent}%\n{name}", percent=percent, name=name)),
        )

    def _pick_archive(self) -> None:
        start = str(self.archive.path.parent) if self.archive else load_config().game_data_dir
        picked, _ = QFileDialog.getOpenFileName(self, tr("Open archive"), start, tr("BA2 archives (*.ba2)"))
        if picked:
            self.open_archive(Path(picked))

    def _pick_folder(self, entries: list[Ba2Entry]) -> None:
        if not entries:
            return
        folder = QFileDialog.getExistingDirectory(self, tr("Extract {files} to", files=_files_text(len(entries))))
        if folder:
            self.extract_to(Path(folder), entries)

    # ── Window events ───────────────────────────────────────────────────────

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if any(u.toLocalFile().lower().endswith(".ba2") for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        for url in event.mimeData().urls():
            if url.toLocalFile().lower().endswith(".ba2"):
                self.open_archive(Path(url.toLocalFile()))
                return

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.busy:
            self.report.setPlainText(tr("Still working. Close the window when this finishes."))
            event.ignore()
            return
        super().closeEvent(event)


def run_ba2_studio(ba2_path: Path | None = None) -> None:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    config = load_config()
    set_language(config.language)
    install_qt_translation(app)
    load_app_fonts()
    qss, pal = build_qss(config.theme)
    app.setPalette(build_qpalette(pal))
    app.setStyleSheet(qss)
    window = Ba2StudioWindow()
    window.show()
    if ba2_path is not None:
        window.open_archive(ba2_path)
    sys.exit(app.exec())
