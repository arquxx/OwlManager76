"""The Updates window: the app, the mod list and the installed mods, each updated on its own."""

from __future__ import annotations

import threading
import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from . import VERSION_NAME, display_version
from .config import save_config
from .i18n import tr
from .mod_db import get_embedded_mod_db
from .mod_updates import ModUpdate, ModUpdateReport, RefreshCancelled, refresh_database

if TYPE_CHECKING:
    from .qt_gui import OwlManager76Window


class UpdatesDialog(QDialog):
    def __init__(self, window: OwlManager76Window) -> None:
        super().__init__(window)
        self.win = window
        self._open = True
        self._cancel = threading.Event()
        self.finished.connect(self._on_closed)
        self.setWindowTitle(tr("Updates"))
        self.resize(820, 600)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        self.lbl_app, self.btn_app = self._card(lay, tr("OwlManager76 app"), tr("Check"), self._app_clicked)
        self.lbl_db, self.btn_db = self._card(lay, tr("Mod list"), tr("Update mod list"), self.refresh_mod_list)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        lay.addWidget(self.progress)

        head = QLabel(tr("Your mods"))
        head.setObjectName("easyCardHeading")
        lay.addWidget(head)
        self.lbl_mods = QLabel()
        self.lbl_mods.setObjectName("mutedLabel")
        self.lbl_mods.setWordWrap(True)
        lay.addWidget(self.lbl_mods)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Mod"), tr("Installed"), tr("Newest"), tr("Released")])
        self.tree.setRootIsDecorated(False)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3):
            self.tree.header().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemChanged.connect(lambda _item, _col: self._sync_buttons())
        self.tree.itemDoubleClicked.connect(lambda item, _col: self._open_page(item))
        lay.addWidget(self.tree, 1)

        row = QHBoxLayout()
        self.btn_check = QPushButton(tr("Check mods"))
        self.btn_check.clicked.connect(self.check_mods)
        row.addWidget(self.btn_check)
        self.btn_page = QPushButton(tr("Open on Nexus"))
        self.btn_page.clicked.connect(lambda: self._open_page(self.tree.currentItem()))
        row.addWidget(self.btn_page)
        self.btn_skip = QPushButton(tr("Skip these versions"))
        self.btn_skip.setToolTip(tr("Hide the checked updates until the author releases another version"))
        self.btn_skip.clicked.connect(self._skip_checked)
        row.addWidget(self.btn_skip)
        row.addStretch(1)
        self.btn_get = QPushButton(tr("Update checked mods"))
        self.btn_get.setObjectName("btnEasyPrimary")
        self.btn_get.clicked.connect(self._get_checked)
        row.addWidget(self.btn_get)
        lay.addLayout(row)

        foot = QHBoxLayout()
        self.chk_auto = QCheckBox(tr("Check my mods when the app starts"))
        self.chk_auto.setChecked(window.cfg.auto_check_mod_updates)
        self.chk_auto.toggled.connect(window._set_auto_check_mod_updates)
        foot.addWidget(self.chk_auto)
        foot.addStretch(1)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        lay.addLayout(foot)

        self.render()

    def _card(self, lay: QVBoxLayout, title: str, button: str, on_click) -> tuple[QLabel, QPushButton]:
        card = QFrame()
        card.setObjectName("easySetupCard")
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 12, 16, 12)
        text = QVBoxLayout()
        head = QLabel(title)
        head.setObjectName("easyCardHeading")
        text.addWidget(head)
        detail = QLabel()
        detail.setObjectName("mutedLabel")
        detail.setWordWrap(True)
        text.addWidget(detail)
        row.addLayout(text, 1)
        btn = QPushButton(button)
        btn.setObjectName("easyPickBtn")
        btn.clicked.connect(lambda: on_click())
        row.addWidget(btn)
        lay.addWidget(card)
        return detail, btn

    def _on_closed(self, _result: int) -> None:
        self._open = False
        self._cancel.set()

    # ── Showing the state ───────────────────────────────────────────────────

    def render(self) -> None:
        self._render_app()
        self._render_db()
        self._render_mods()

    def _render_app(self) -> None:
        manifest = self.win._latest_update
        if manifest is not None:
            self.lbl_app.setText(
                tr("Version {version} is available. You have {current}.", version=display_version(manifest.version), current=VERSION_NAME)
            )
            self.btn_app.setText(tr("See update"))
        else:
            self.lbl_app.setText(tr("You have version {current}.", current=VERSION_NAME))
            self.btn_app.setText(tr("Check"))

    def _render_db(self) -> None:
        meta = get_embedded_mod_db().meta()
        if not meta:
            self.lbl_db.setText(tr("The mod list is missing. Reinstall OwlManager76 to restore it."))
            self.btn_db.setEnabled(False)
            return
        text = tr(
            "Used to recognise your mods. {count:,} mods, from {date}.",
            count=int(meta.get("mod_count") or 0),
            date=meta.get("built_at", "")[:10],
        )
        report = self.win._mod_update_report
        status = report.database if report else None
        if status is not None:
            text += " " + (
                tr("{count} new or changed since then.", count=status.changed_mods)
                if status.changed_mods
                else tr("It is up to date.")
            )
        self.lbl_db.setText(text)
        self.btn_db.setEnabled(status is None or status.changed_mods > 0)

    def _render_mods(self) -> None:
        report: ModUpdateReport | None = self.win._mod_update_report
        updates = report.updates if report else []
        self.tree.blockSignals(True)
        self.tree.clear()
        for upd in updates:
            item = QTreeWidgetItem([
                upd.name,
                upd.installed.version or tr("older"),
                upd.newest.version or upd.newest.name,
                upd.newest.uploaded_date,
            ])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Checked if upd.exact else Qt.CheckState.Unchecked)
            item.setData(0, Qt.ItemDataRole.UserRole, upd)
            item.setToolTip(
                0,
                upd.newest.name
                if upd.exact
                else tr("The author no longer offers your file. The newest one is {name}, so look at the mod page first.", name=upd.newest.name),
            )
            self.tree.addTopLevelItem(item)
        self.tree.blockSignals(False)
        self.lbl_mods.setText(self._mods_summary(report))
        self.lbl_mods.setToolTip("\n".join(report.unknown[:30]) if report else "")
        self._sync_buttons()

    def _mods_summary(self, report: ModUpdateReport | None) -> str:
        if not Path(self.win.cfg.game_data_dir).is_dir():
            return tr("Set your Fallout 76 Data folder in Setup to check your mods.")
        if report is None:
            return tr("Not checked yet.")
        if report.errors and not report.checked:
            return tr("Could not check your mods: {error}", error=report.errors[0])
        parts = [tr("{count} checked, {newer} with a newer version.", count=report.checked, newer=len(report.updates))]
        if report.unknown:
            parts.append(tr("{count} could not be recognised, so check them on Nexus Mods.", count=len(report.unknown)))
        if report.errors:
            parts.append(tr("Some checks failed: {error}", error=report.errors[0]))
        return " ".join(parts)

    def _checked(self) -> list[ModUpdate]:
        items = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        return [it.data(0, Qt.ItemDataRole.UserRole) for it in items if it.checkState(0) == Qt.CheckState.Checked]

    def _sync_buttons(self) -> None:
        any_checked = bool(self._checked())
        self.btn_get.setEnabled(any_checked)
        self.btn_skip.setEnabled(any_checked)
        self.btn_page.setEnabled(self.tree.topLevelItemCount() > 0)

    # ── Actions ─────────────────────────────────────────────────────────────

    def _app_clicked(self) -> None:
        if self.win._latest_update is not None:
            self.win._show_update_dialog(self.win._latest_update)
        else:
            self.win._check_for_updates(silent=False)
        self._render_app()

    def check_mods(self) -> None:
        self.btn_check.setEnabled(False)
        self.btn_db.setEnabled(False)
        self.lbl_mods.setText(tr("Checking your mods on Nexus Mods..."))

        def _done() -> None:
            if self._open:
                self.btn_check.setEnabled(True)
                self.render()

        self.win._check_mod_updates(_done)

    def refresh_mod_list(self) -> None:
        self.btn_db.setEnabled(False)
        self.btn_check.setEnabled(False)
        self.progress.setValue(0)
        self.progress.setVisible(True)
        key = self.win.cfg.effective_api_key()

        def _finish() -> None:
            self.progress.setVisible(False)
            self.btn_check.setEnabled(True)

        def _ok(_count: int) -> None:
            self.win._refresh_load_order()
            if self._open:
                _finish()
                self.check_mods()  # a newer list can recognise more mods

        def _err(exc: Exception) -> None:
            if not self._open or isinstance(exc, RefreshCancelled):
                return
            _finish()
            self._render_db()
            QMessageBox.warning(self, tr("Mod list not updated"), str(exc))

        def _progress(pct: int, message: str) -> None:
            if self._open:
                self.progress.setValue(pct)
                self.lbl_db.setText(message)

        self.win.runner.start(
            lambda report: refresh_database(
                get_embedded_mod_db(), api_key=key, progress=report, cancel=self._cancel
            ),
            _ok,
            _err,
            on_progress=_progress,
        )

    def _open_page(self, item: QTreeWidgetItem | None) -> None:
        item = item or self.tree.topLevelItem(0)
        if item is not None:
            upd: ModUpdate = item.data(0, Qt.ItemDataRole.UserRole)
            webbrowser.open(self.win._nexus_files_url(upd.mod_id, "fallout76"))

    def _skip_checked(self) -> None:
        picked = self._checked()
        for upd in picked:
            self.win.cfg.skipped_mod_updates[str(upd.mod_id)] = upd.newest.file_id
        save_config(self.win.cfg)
        self.win._drop_mod_updates({upd.mod_id for upd in picked})
        self.render()

    def _get_checked(self) -> None:
        picked = self._checked()
        self.accept()
        self.win._get_mod_updates(picked)
