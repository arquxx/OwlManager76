"""The "Crash Guard" page: D3D11/DXGI crash diagnostics, reversible remediation, and live WatchStream."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import crash_guard as cg
from .config import save_config
from .i18n import tr
from .logger import emit, emit_exception
from .paths import open_path_cross_platform
from .qt_theme import mono_font
from .theme import ThemePalette, status_colors

if TYPE_CHECKING:
    from .qt_gui import OwlManager76Window

_ON_WINDOWS = sys.platform == "win32"


def _muted(text: str = "") -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("mutedLabel")
    lbl.setWordWrap(True)
    return lbl


def _make_table(headers: list[str]) -> QTableWidget:
    tbl = QTableWidget(0, len(headers))
    tbl.setHorizontalHeaderLabels(headers)
    tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    tbl.setAlternatingRowColors(True)
    tbl.verticalHeader().setVisible(False)
    tbl.horizontalHeader().setStretchLastSection(True)
    tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    tbl.setMinimumHeight(170)
    return tbl


def _table_item(text: str, color: str | None = None, tip: str = "") -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    if color:
        item.setForeground(QColor(color))
    if tip:
        item.setToolTip(tip)
    return item


def _clear_layout(lay: QVBoxLayout | QHBoxLayout) -> None:
    while lay.count():
        child = lay.takeAt(0)
        w = child.widget()
        if w is not None:
            w.deleteLater()
        elif child.layout() is not None:
            _clear_layout(child.layout())  # type: ignore[arg-type]


class _WatchSignals(QObject):
    watch_event = pyqtSignal(object)
    watch_error = pyqtSignal(object)
    watch_finished = pyqtSignal()


class _ActionConfirmDialog(QDialog):
    """Preview-first confirmation dialog displaying exact -DryRun planned changes."""

    def __init__(
        self,
        parent: QWidget,
        title: str,
        preview: cg.ActionResult,
    ) -> None:
        super().__init__(parent)
        self.choice = "cancel"  # cancel | apply | elevate
        self.setWindowTitle(title)
        self.setMinimumWidth(560)
        self.setMinimumHeight(300)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        head = QLabel(tr("Planned changes preview (dry run)"))
        head.setObjectName("easyCardHeading")
        lay.addWidget(head)

        needs_elev = preview.needs_admin and not preview.is_admin
        if needs_elev:
            warn = QLabel(
                tr(
                    "Some planned steps require Administrator privileges. "
                    "You can run this action as Administrator (Windows will ask for permission)."
                )
            )
            warn.setObjectName("dirtyBadge")
            warn.setWordWrap(True)
            lay.addWidget(warn)

        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setFont(mono_font(9))
        lines: list[str] = []
        if preview.changes:
            lines.append(tr("Changes ({count}):", count=len(preview.changes)))
            for ch in preview.changes:
                adm = f" [{tr('Admin required')}]" if ch.requires_admin else ""
                lines.append(f"  - {ch.kind}: {ch.target}{adm}")
            lines.append("")
        if preview.messages:
            lines.append(tr("Details:"))
            for msg in preview.messages:
                lines.append(f"  {msg}")
        if not lines:
            lines.append(tr("No changes are required."))
        view.setPlainText("\n".join(lines))
        lay.addWidget(view, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        has_changes = bool(preview.changes)

        btn_cancel = QPushButton(tr("Cancel"))
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)

        if has_changes and needs_elev:
            if preview.has_non_admin_changes:
                btn_std = QPushButton(tr("Run Non-Admin Steps Only"))
                btn_std.clicked.connect(self._pick_apply)
                btn_row.addWidget(btn_std)
            btn_elev = QPushButton(tr("Run as Administrator"))
            btn_elev.setObjectName("btnEasyPrimary")
            btn_elev.clicked.connect(self._pick_elevate)
            btn_row.addWidget(btn_elev)
        elif has_changes:
            btn_apply = QPushButton(tr("Apply changes"))
            btn_apply.setObjectName("btnEasyPrimary")
            btn_apply.clicked.connect(self._pick_apply)
            btn_row.addWidget(btn_apply)
        lay.addLayout(btn_row)

    def _pick_apply(self) -> None:
        self.choice = "apply"
        self.accept()

    def _pick_elevate(self) -> None:
        self.choice = "elevate"
        self.accept()


class _CrashAlertDialog(QDialog):
    """Modal surfaced when WatchStream emits crash_captured or silent_d3d11_crash."""

    def __init__(
        self,
        parent: QWidget,
        event: cg.WatchEvent,
        on_action: Callable[[cg.ActionRequest], None],
    ) -> None:
        super().__init__(parent)
        self._on_action = on_action
        is_silent = event.event_type == "silent_d3d11_crash"
        self.setWindowTitle(
            tr("Silent Post-D3D11 Crash Detected") if is_silent else tr("Fallout 76 Crash Captured")
        )
        self.setMinimumWidth(540)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        verdict_raw = event.data.get("verdict")
        verdict = cg.parse_verdict(verdict_raw) if isinstance(verdict_raw, dict) else cg.CrashVerdict()

        title = QLabel(
            verdict.headline
            or (
                tr("The game exited early right after D3D11 initialization without an Event ID 1000.")
                if is_silent
                else tr("A crash event was recorded by Windows Event Log.")
            )
        )
        title.setObjectName("easyCardHeading")
        title.setWordWrap(True)
        lay.addWidget(title)

        details: list[str] = []
        crash_raw = event.data.get("crash")
        if isinstance(crash_raw, dict):
            mod = str(crash_raw.get("ModuleName") or "unknown")
            off = str(crash_raw.get("FaultOffset") or "")
            exc_code = str(crash_raw.get("ExceptionCode") or "")
            exc_name = str(crash_raw.get("ExceptionName") or "")
            mod_path = str(crash_raw.get("ModulePath") or "")
            details.append(f"{tr('Faulting module')}: {mod}" + (f" @ {off}" if off else ""))
            details.append(f"{tr('Exception')}: {exc_code}" + (f" ({exc_name})" if exc_name else ""))
            if mod_path:
                details.append(f"{tr('Module path')}: {mod_path}")
        elif is_silent:
            elapsed = event.data.get("elapsedSeconds")
            if elapsed is not None:
                details.append(tr("Exited after {sec}s without Event ID 1000.", sec=elapsed))

        if verdict.mechanism:
            details.append("")
            details.append(verdict.mechanism)

        if details:
            box = QLabel("\n".join(details))
            box.setWordWrap(True)
            box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lay.addWidget(box)

        if verdict.recommended_actions:
            rec_lbl = QLabel(tr("Quick fixes (preview shown before changing anything):"))
            rec_lbl.setObjectName("mutedLabel")
            lay.addWidget(rec_lbl)
            for rec in verdict.recommended_actions:
                btn_text = f"{rec.label} [{tr('Admin')}]" if rec.requires_admin else rec.label
                btn = QPushButton(btn_text)
                btn.setObjectName("btnAccent")
                btn.setToolTip(rec.reason)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _c=False, r=rec: self._trigger(r))
                lay.addWidget(btn)

        foot = QHBoxLayout()
        foot.addStretch(1)
        btn_close = QPushButton(tr("Close"))
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        lay.addLayout(foot)

    def _trigger(self, rec: cg.RecommendedAction) -> None:
        try:
            req = cg.action_request_from_recommendation(rec)
        except cg.CrashGuardError as exc:
            QMessageBox.warning(self, tr("Crash Guard"), str(exc))
            return
        self.accept()
        self._on_action(req)


class CrashGuardPage(QWidget):
    def __init__(self, window: OwlManager76Window, service: cg.CrashGuardService | None = None) -> None:
        super().__init__()
        self.win = window
        self.service = service or cg.CrashGuardService()
        self._snapshot: cg.ScanSnapshot | None = None
        self._audit_trace: list[cg.AuditTraceEntry] = []
        self._watch_log_lines: list[str] = []
        self._watch_session: cg.CrashWatchSession | None = None
        self._scanning = False
        self._dirty = True
        self._has_scanned = False

        self._watch_signals = _WatchSignals(self)
        self._watch_signals.watch_event.connect(self._on_watch_event, Qt.ConnectionType.QueuedConnection)
        self._watch_signals.watch_error.connect(self._on_watch_error, Qt.ConnectionType.QueuedConnection)
        self._watch_signals.watch_finished.connect(self._on_watch_finished, Qt.ConnectionType.QueuedConnection)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)
        window._section_header(
            lay,
            tr("D3D11 Crash Guard"),
            tr("Diagnose Fallout 76 / xScal crashes, hook collisions, and overlays with preview-first reversible fixes."),
        )
        self._body = window._page_body

        if not _ON_WINDOWS:
            self._build_non_windows()
            return

        self._build_controls_bar()
        self._build_missing_path_banner()
        self._build_watch_strip()
        self._build_verdict_card()
        self._build_tabs()
        self._build_audit_drawer()
        self._body.addStretch(1)

    # ── Layout builders ─────────────────────────────────────────────────────

    def _build_non_windows(self) -> None:
        card = QFrame()
        card.setObjectName("easySetupCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 14, 18, 16)
        cl.setSpacing(8)
        head = QLabel(tr("Windows-only diagnostics"))
        head.setObjectName("easyCardHeading")
        cl.addWidget(head)
        cl.addWidget(
            _muted(
                tr(
                    "D3D11 Crash Guard uses Windows Event Logs, PE header checks, and Win32 overlay detection. "
                    "On Linux, use the Linux / Vulkan page for Proton and DXVK troubleshooting."
                )
            )
        )
        btn = QPushButton(tr("Open Linux and Vulkan"))
        btn.setObjectName("easyPickBtn")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda: self.win._select_view("linux"))
        cl.addWidget(btn, alignment=Qt.AlignmentFlag.AlignLeft)
        self._body.addWidget(card)
        self._body.addStretch(1)

    def _card(self, title: str = "") -> QVBoxLayout:
        card = QFrame()
        card.setObjectName("easySetupCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(8)
        if title:
            head = QLabel(title)
            head.setObjectName("easyCardHeading")
            lay.addWidget(head)
        self._body.addWidget(card)
        return lay

    def _build_controls_bar(self) -> None:
        card = self._card()

        top = QHBoxLayout()
        self.lbl_game_dir = QLabel(tr("Game folder: not scanned yet"))
        self.lbl_game_dir.setWordWrap(True)
        top.addWidget(self.lbl_game_dir, 1)

        self.lbl_admin_badge = QLabel(tr("Standard User"))
        self.lbl_admin_badge.setObjectName("pillMuted")
        top.addWidget(self.lbl_admin_badge)

        self.lbl_rollback_badge = QLabel(tr("Pending rollback: 0"))
        self.lbl_rollback_badge.setObjectName("pillMuted")
        top.addWidget(self.lbl_rollback_badge)

        self.lbl_last_scan = QLabel("")
        self.lbl_last_scan.setObjectName("pillMuted")
        top.addWidget(self.lbl_last_scan)
        card.addLayout(top)

        btns = QHBoxLayout()
        self.btn_scan = QPushButton(tr("Rescan"))
        self.btn_scan.setObjectName("btnEasyPrimary")
        self.btn_scan.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_scan.clicked.connect(self.refresh)
        btns.addWidget(self.btn_scan)

        self.btn_watch = QPushButton(tr("Watch Next Launch"))
        self.btn_watch.setObjectName("btnAccent")
        self.btn_watch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_watch.clicked.connect(self._toggle_watch)
        btns.addWidget(self.btn_watch)

        self.chk_watch_on_launch = QCheckBox(tr("Auto-watch on PLAY"))
        self.chk_watch_on_launch.setChecked(bool(self.win.cfg.crash_guard_watch_on_launch))
        self.chk_watch_on_launch.toggled.connect(self._on_watch_on_launch_toggled)
        btns.addWidget(self.chk_watch_on_launch)

        btns.addStretch(1)

        self.btn_export = QPushButton(tr("Export Report"))
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export.clicked.connect(self._export_report)
        btns.addWidget(self.btn_export)

        self.btn_tui = QPushButton(tr("Open Standalone TUI"))
        self.btn_tui.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tui.clicked.connect(self._open_tui)
        btns.addWidget(self.btn_tui)
        card.addLayout(btns)

    def _build_missing_path_banner(self) -> None:
        self.missing_path_card = QFrame()
        self.missing_path_card.setObjectName("stickyActionBar")
        self.missing_path_card.hide()
        ml = QHBoxLayout(self.missing_path_card)
        ml.setContentsMargins(14, 8, 14, 8)
        self.lbl_missing_path = QLabel(
            tr("Fallout 76 installation folder was not found. Pick your Data folder in Settings for full xScal and proxy auditing.")
        )
        self.lbl_missing_path.setObjectName("dirtyBadge")
        self.lbl_missing_path.setWordWrap(True)
        ml.addWidget(self.lbl_missing_path, 1)
        btn_settings = QPushButton(tr("Open Settings"))
        btn_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_settings.clicked.connect(lambda: self.win._select_view("settings"))
        ml.addWidget(btn_settings)
        self._body.addWidget(self.missing_path_card)

    def _build_watch_strip(self) -> None:
        self.watch_strip = QFrame()
        self.watch_strip.setObjectName("primaryPicksBar")
        self.watch_strip.hide()
        wl = QHBoxLayout(self.watch_strip)
        wl.setContentsMargins(14, 8, 14, 8)
        self.lbl_watch_status = QLabel(tr("Live Watch active — waiting for Fallout 76 to launch..."))
        self.lbl_watch_status.setWordWrap(True)
        wl.addWidget(self.lbl_watch_status, 1)
        btn_stop = QPushButton(tr("Stop Watch"))
        btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_stop.clicked.connect(self.stop_watch)
        wl.addWidget(btn_stop)
        self._body.addWidget(self.watch_strip)

    def _build_verdict_card(self) -> None:
        card = self._card()
        head_row = QHBoxLayout()
        self.lbl_severity = QLabel("INFO")
        self.lbl_severity.setObjectName("pillAccent")
        head_row.addWidget(self.lbl_severity)
        self.lbl_verdict_headline = QLabel(tr("Run a scan to inspect D3D11 hooks, overlays, and recent crash events."))
        self.lbl_verdict_headline.setObjectName("easyCardHeading")
        self.lbl_verdict_headline.setWordWrap(True)
        head_row.addWidget(self.lbl_verdict_headline, 1)
        card.addLayout(head_row)

        self.lbl_mechanism = _muted("")
        card.addWidget(self.lbl_mechanism)

        self.lbl_stale_log = QLabel("")
        self.lbl_stale_log.setObjectName("dirtyBadge")
        self.lbl_stale_log.setWordWrap(True)
        self.lbl_stale_log.hide()
        card.addWidget(self.lbl_stale_log)

        self.lbl_evidence = QLabel("")
        self.lbl_evidence.setWordWrap(True)
        self.lbl_evidence.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_evidence.hide()
        card.addWidget(self.lbl_evidence)

        self.rec_actions_wrap = QWidget()
        self.rec_actions_layout = QHBoxLayout(self.rec_actions_wrap)
        self.rec_actions_layout.setContentsMargins(0, 4, 0, 0)
        self.rec_actions_layout.setSpacing(8)
        self.rec_actions_wrap.hide()
        card.addWidget(self.rec_actions_wrap)

    def _build_tabs(self) -> None:
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_overlays_tab(), tr("Overlays & Hooks"))
        self.tabs.addTab(self._build_dir_audit_tab(), tr("xScal & Directory Audit"))
        self.tabs.addTab(self._build_events_tab(), tr("Event Logs & Dumps"))
        self.tabs.addTab(self._build_remediation_tab(), tr("Fix & Isolation"))
        self._body.addWidget(self.tabs)

    def _build_overlays_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(8)

        self.tbl_overlays = _make_table([
            tr("Risk"),
            tr("Name"),
            tr("Process"),
            tr("PID"),
            tr("Flags"),
            tr("Hook Note"),
        ])
        lay.addWidget(self.tbl_overlays)

        self.lbl_reg_hooks = _muted(tr("Registry hooks: not scanned yet."))
        lay.addWidget(self.lbl_reg_hooks)

        self.lbl_live_mods = _muted(tr("Live process modules: not scanned yet."))
        lay.addWidget(self.lbl_live_mods)

        self.tbl_live_mods = _make_table([tr("Module"), tr("Reason"), tr("File Path")])
        self.tbl_live_mods.setMinimumHeight(110)
        self.tbl_live_mods.hide()
        lay.addWidget(self.tbl_live_mods)
        return tab

    def _build_dir_audit_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(8)

        self.lbl_xscal_summary = QLabel(tr("xScal audit: not scanned yet."))
        self.lbl_xscal_summary.setWordWrap(True)
        lay.addWidget(self.lbl_xscal_summary)

        self.lbl_d3d11_warning = QLabel("")
        self.lbl_d3d11_warning.setObjectName("dirtyBadge")
        self.lbl_d3d11_warning.setWordWrap(True)
        self.lbl_d3d11_warning.hide()
        lay.addWidget(self.lbl_d3d11_warning)

        lay.addWidget(QLabel(tr("Root proxy DLLs")))
        self.tbl_proxies = _make_table([
            tr("Risk"),
            tr("File"),
            tr("PE Bitness"),
            tr("Size (KB)"),
            tr("Category"),
            tr("Version Info"),
        ])
        self.tbl_proxies.setMinimumHeight(120)
        lay.addWidget(self.tbl_proxies)

        lay.addWidget(QLabel(tr("Active plugin DLLs")))
        self.tbl_plugins = _make_table([
            tr("Plugin"),
            tr("PE Bitness"),
            tr("Size (KB)"),
            tr("Modified"),
        ])
        self.tbl_plugins.setMinimumHeight(120)
        lay.addWidget(self.tbl_plugins)

        self.lbl_quarantined = _muted(tr("Quarantined items: 0"))
        lay.addWidget(self.lbl_quarantined)

        lay.addWidget(QLabel(tr("xscal.log tail")))
        self.txt_xscal_log = QPlainTextEdit()
        self.txt_xscal_log.setReadOnly(True)
        self.txt_xscal_log.setFont(mono_font(9))
        self.txt_xscal_log.setMaximumHeight(160)
        lay.addWidget(self.txt_xscal_log)
        return tab

    def _build_events_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(8)

        summary_row = QHBoxLayout()
        self.lbl_events_summary = QLabel(tr("Event logs: not scanned yet."))
        self.lbl_events_summary.setWordWrap(True)
        summary_row.addWidget(self.lbl_events_summary, 1)
        self.btn_toggle_wer = QPushButton(tr("Enable WER Dumps"))
        self.btn_toggle_wer.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_wer.clicked.connect(
            lambda: self._preview_and_apply(cg.ActionRequest("EnableWerDumps", label=tr("Enable WER Crash Dumps")))
        )
        summary_row.addWidget(self.btn_toggle_wer)
        lay.addLayout(summary_row)

        self.tbl_events = _make_table([
            tr("Timestamp"),
            tr("Faulting Module"),
            tr("Offset"),
            tr("Exception"),
            tr("Meaning"),
            tr("Module Path"),
        ])
        lay.addWidget(self.tbl_events)

        dumps_head = QHBoxLayout()
        self.lbl_dumps_count = QLabel(tr("Crash dumps (.dmp): 0"))
        dumps_head.addWidget(self.lbl_dumps_count, 1)
        self.btn_open_dumps = QPushButton(tr("Open Dump Folder"))
        self.btn_open_dumps.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_dumps.setEnabled(False)
        self.btn_open_dumps.clicked.connect(self._open_dump_folder)
        dumps_head.addWidget(self.btn_open_dumps)
        lay.addLayout(dumps_head)

        self.tbl_dumps = _make_table([tr("File"), tr("Size (MB)"), tr("Modified"), tr("Path")])
        self.tbl_dumps.setMinimumHeight(110)
        lay.addWidget(self.tbl_dumps)
        return tab

    def _build_remediation_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(10)

        lay.addWidget(
            _muted(tr("Every mutating action shows a dry-run preview dialog first and records rollback state."))
        )

        # Overlays & services
        ov_card = QFrame()
        ov_card.setObjectName("easySetupCard")
        ov_lay = QVBoxLayout(ov_card)
        ov_lay.addWidget(QLabel(tr("Overlay & Hook Remediation")))
        self.chk_disable_services = QCheckBox(tr("Stop and disable persistent audio OSD services (Nahimic / Sonic Studio) [Admin]"))
        self.chk_disable_services.setChecked(True)
        ov_lay.addWidget(self.chk_disable_services)
        self.chk_disable_reghooks = QCheckBox(tr("Disable GameDVR / AppInit_DLLs registry hooks (HKLM requires Admin)"))
        self.chk_disable_reghooks.setChecked(True)
        ov_lay.addWidget(self.chk_disable_reghooks)
        self.chk_disable_tasks = QCheckBox(tr("Disable AMD auto-respawn scheduled tasks (StartCN / StartDVR) [Admin]"))
        self.chk_disable_tasks.setChecked(True)
        ov_lay.addWidget(self.chk_disable_tasks)
        ov_btns = QHBoxLayout()
        self.btn_kill_overlays = QPushButton(tr("Force-Disable Overlays"))
        self.btn_kill_overlays.setObjectName("btnAccent")
        self.btn_kill_overlays.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_kill_overlays.clicked.connect(self._on_kill_overlays)
        ov_btns.addWidget(self.btn_kill_overlays)
        self.btn_suppress_amd = QPushButton(tr("Suppress Laptop AMD Overlay"))
        self.btn_suppress_amd.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_suppress_amd.setToolTip(
            tr(
                "Stops AMD Adrenalin/DVR overlay processes, disables StartCN/StartDVR respawn tasks and AMD DVR flags. "
                "Keeps the AMD iGPU display driver intact. Fully reversible via Undo / Restore All."
            )
        )
        self.btn_suppress_amd.clicked.connect(
            lambda: self._preview_and_apply(
                cg.ActionRequest("SuppressAmdOverlay", label=tr("Suppress Laptop AMD Overlay"))
            )
        )
        ov_btns.addWidget(self.btn_suppress_amd)
        self.btn_quarantine_proxies = QPushButton(tr("Quarantine Competing Proxy DLLs"))
        self.btn_quarantine_proxies.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_quarantine_proxies.clicked.connect(
            lambda: self._preview_and_apply(
                cg.ActionRequest("QuarantineProxies", label=tr("Quarantine Competing Proxy DLLs"))
            )
        )
        ov_btns.addWidget(self.btn_quarantine_proxies)
        ov_btns.addStretch(1)
        ov_lay.addLayout(ov_btns)
        lay.addWidget(ov_card)

        # Plugin isolation
        plug_card = QFrame()
        plug_card.setObjectName("easySetupCard")
        plug_lay = QVBoxLayout(plug_card)
        plug_lay.addWidget(QLabel(tr("Reversible Plugin Crash Isolation")))
        p_row = QHBoxLayout()
        self.btn_quarantine_faulting = QPushButton(tr("Quarantine Faulting / Corrupt"))
        self.btn_quarantine_faulting.clicked.connect(self._on_quarantine_faulting)
        p_row.addWidget(self.btn_quarantine_faulting)
        self.btn_bisect_plugins = QPushButton(tr("Bisect Half"))
        self.btn_bisect_plugins.clicked.connect(
            lambda: self._preview_and_apply(
                cg.ActionRequest("QuarantinePlugins", plugin_mode="BisectHalf", label=tr("Bisect Plugins (Disable Half)"))
            )
        )
        p_row.addWidget(self.btn_bisect_plugins)
        self.btn_zero_baseline = QPushButton(tr("0-Plugin Baseline"))
        self.btn_zero_baseline.clicked.connect(
            lambda: self._preview_and_apply(
                cg.ActionRequest("QuarantinePlugins", plugin_mode="All", label=tr("0-Plugin Baseline (Quarantine All)"))
            )
        )
        p_row.addWidget(self.btn_zero_baseline)
        p_row.addStretch(1)
        plug_lay.addLayout(p_row)

        keep_row = QHBoxLayout()
        keep_row.addWidget(QLabel(tr("Keep Only 1 Plugin:")))
        self.combo_keep_plugin = QComboBox()
        self.combo_keep_plugin.setMinimumWidth(220)
        keep_row.addWidget(self.combo_keep_plugin)
        self.btn_keep_single = QPushButton(tr("Isolate Selected"))
        self.btn_keep_single.clicked.connect(self._on_keep_single_plugin)
        keep_row.addWidget(self.btn_keep_single)
        keep_row.addStretch(1)
        plug_lay.addLayout(keep_row)
        lay.addWidget(plug_card)

        # Config, WER & Restore All
        misc_row = QHBoxLayout()
        self.btn_disable_priority = QPushButton(tr("Disable xScalPriority in xscal.ini"))
        self.btn_disable_priority.clicked.connect(
            lambda: self._preview_and_apply(
                cg.ActionRequest("DisableXScalPriority", label=tr("Disable xScalPriority"))
            )
        )
        misc_row.addWidget(self.btn_disable_priority)
        self.btn_enable_wer = QPushButton(tr("Enable WER Crash Dumps (.dmp) [Admin]"))
        self.btn_enable_wer.clicked.connect(
            lambda: self._preview_and_apply(
                cg.ActionRequest("EnableWerDumps", label=tr("Enable WER Crash Dumps"))
            )
        )
        misc_row.addWidget(self.btn_enable_wer)
        misc_row.addStretch(1)
        self.btn_restore_all = QPushButton(tr("Undo / Restore All (0)"))
        self.btn_restore_all.setObjectName("btnEasyPrimary")
        self.btn_restore_all.setEnabled(False)
        self.btn_restore_all.clicked.connect(
            lambda: self._preview_and_apply(
                cg.ActionRequest("RestoreAll", label=tr("Undo / Restore All"))
            )
        )
        misc_row.addWidget(self.btn_restore_all)
        lay.addLayout(misc_row)
        lay.addStretch(1)
        return tab

    def _build_audit_drawer(self) -> None:
        self.btn_toggle_trace = QPushButton(tr("Show Audit Trace (0)"))
        self.btn_toggle_trace.setCheckable(True)
        self.btn_toggle_trace.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_trace.toggled.connect(self._on_toggle_trace)
        self._body.addWidget(self.btn_toggle_trace, alignment=Qt.AlignmentFlag.AlignLeft)

        self.txt_audit_trace = QPlainTextEdit()
        self.txt_audit_trace.setReadOnly(True)
        self.txt_audit_trace.setFont(mono_font(8))
        self.txt_audit_trace.setMaximumHeight(160)
        self.txt_audit_trace.hide()
        self._body.addWidget(self.txt_audit_trace)

    # ── Theme & lifecycle hooks ─────────────────────────────────────────────

    def set_palette(self, pal: ThemePalette) -> None:
        if _ON_WINDOWS and self._snapshot is not None:
            self._apply_snapshot(self._snapshot)

    def on_profile_changed(self) -> None:
        self._dirty = True
        if _ON_WINDOWS and self.win._active_view == "crash_guard":
            self.refresh()

    def refresh_if_needed(self) -> None:
        if not _ON_WINDOWS:
            return
        if self._dirty or not self._has_scanned:
            self.refresh()

    def shutdown(self) -> None:
        """Stop any running WatchStream PowerShell process cleanly on window close / exit."""
        if _ON_WINDOWS:
            self.stop_watch()

    # ── Scan & rendering ────────────────────────────────────────────────────

    def refresh(self) -> None:
        if not _ON_WINDOWS or self._scanning:
            return
        self._scanning = True
        self._dirty = False
        self.btn_scan.setEnabled(False)
        self.lbl_verdict_headline.setText(tr("Scanning D3D11 hooks, overlays, plugins, and Windows Event Logs..."))
        data_dir = self.win.cfg.game_data_dir
        edition = self.win.cfg.game_edition

        def _work() -> tuple[cg.ScanSnapshot, tuple[cg.AuditTraceEntry, ...]]:
            return self.service.scan(game_data_dir=data_dir, edition=edition)

        def _ok(result: tuple[cg.ScanSnapshot, tuple[cg.AuditTraceEntry, ...]]) -> None:
            self._scanning = False
            self._has_scanned = True
            self.btn_scan.setEnabled(True)
            snap, trace = result
            self._snapshot = snap
            self._audit_trace = list(trace)
            self._apply_snapshot(snap)
            self._render_audit_trace()

        def _err(exc: Exception) -> None:
            self._scanning = False
            self.btn_scan.setEnabled(True)
            self.lbl_verdict_headline.setText(tr("Crash Guard scan failed: {exc}", exc=exc))
            if isinstance(exc, cg.CrashGuardError) and exc.audit_trace:
                self._audit_trace = list(exc.audit_trace)
                self._render_audit_trace()

        self.win._run_bg(_work, _ok, tr("Scanning D3D11 Crash Guard..."), on_err=_err)

    def _apply_snapshot(self, snap: cg.ScanSnapshot) -> None:
        sc = status_colors(self.win.pal)
        self.lbl_game_dir.setText(
            tr("Game folder: {path}", path=snap.game_dir)
            if snap.game_dir
            else tr("Game folder: not detected")
        )
        self.missing_path_card.setVisible(not snap.dir_audit.directory_found)

        self.lbl_admin_badge.setText(tr("Administrator") if snap.is_admin else tr("Standard User"))
        self.lbl_admin_badge.setStyleSheet(
            f"color: {sc['OK'] if snap.is_admin else sc['WARN']}; font-weight: 700;"
        )
        rb_total = snap.rollback_state.total_pending
        self.lbl_rollback_badge.setText(tr("Pending rollback: {count}", count=rb_total))
        self.lbl_last_scan.setText(snap.last_scan_iso or "")

        # Verdict card
        v = snap.verdict
        sev_color = {
            "CRITICAL": sc["ERROR"],
            "HIGH": sc["WARN"],
        }.get(v.severity, sc["OK"])
        self.lbl_severity.setText(v.severity)
        self.lbl_severity.setStyleSheet(f"color: {sev_color}; font-weight: 800;")
        self.lbl_verdict_headline.setText(v.headline or tr("Scan complete."))
        self.lbl_mechanism.setText(v.mechanism)
        if v.stale_log_warning:
            self.lbl_stale_log.setText(v.stale_log_warning)
            self.lbl_stale_log.show()
        else:
            self.lbl_stale_log.hide()
        if v.evidence:
            self.lbl_evidence.setText("\n".join(f"• {e}" for e in v.evidence))
            self.lbl_evidence.show()
        else:
            self.lbl_evidence.hide()

        _clear_layout(self.rec_actions_layout)
        if v.recommended_actions:
            for rec in v.recommended_actions:
                btn_txt = f"{rec.label} [{tr('Admin')}]" if rec.requires_admin else rec.label
                btn = QPushButton(btn_txt)
                btn.setObjectName("btnAccent")
                btn.setToolTip(rec.reason)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _c=False, r=rec: self._on_recommended_action(r))
                self.rec_actions_layout.addWidget(btn)
            self.rec_actions_layout.addStretch(1)
            self.rec_actions_wrap.show()
        else:
            self.rec_actions_wrap.hide()

        # Overlays tab
        self.tbl_overlays.setRowCount(len(snap.overlays))
        for row, ov in enumerate(snap.overlays):
            risk_col = {"HIGH": sc["ERROR"], "MEDIUM": sc["WARN"]}.get(ov.risk, self.win.pal.fg_muted)
            flags: list[str] = []
            if ov.protected:
                flags.append(tr("Protected launcher"))
            if ov.is_service:
                flags.append(tr("Service"))
            if ov.is_task:
                flags.append(tr("Task"))
            self.tbl_overlays.setItem(row, 0, _table_item(ov.risk, risk_col))
            self.tbl_overlays.setItem(row, 1, _table_item(ov.name))
            self.tbl_overlays.setItem(row, 2, _table_item(ov.process_name))
            self.tbl_overlays.setItem(row, 3, _table_item(ov.pids))
            self.tbl_overlays.setItem(row, 4, _table_item(", ".join(flags) or "—"))
            self.tbl_overlays.setItem(row, 5, _table_item(ov.hook_note, tip=ov.path))

        rh = snap.reg_hooks
        reg_summary = tr(
            "Registry hooks — Game Bar: {bar} | GameDVR: {dvr} | AppInit x64: {x64} | AppInit x86: {x86} | WER LocalDumps: {wer}",
            bar=tr("on") if rh.game_bar_enabled else tr("off"),
            dvr=tr("on") if rh.game_dvr_enabled else tr("off"),
            x64=rh.app_init_x64_dlls if rh.app_init_x64_active else tr("off"),
            x86=rh.app_init_x86_dlls if rh.app_init_x86_active else tr("off"),
            wer=tr("on") if rh.wer_local_dumps_on else tr("off"),
        )
        amd_summary = tr(
            "AMD auto-respawn — StartCN: {cn} | StartDVR: {dvr} | AMD DVR flags: {flags}",
            cn=tr("on") if rh.amd_start_cn_task_enabled else tr("off"),
            dvr=tr("on") if rh.amd_start_dvr_task_enabled else tr("off"),
            flags=tr("on") if rh.amd_dvr_reg_active else tr("off"),
        )
        if rh.hybrid_amd_nvidia_detected:
            amd_summary += " | " + tr("Hybrid AMD iGPU + NVIDIA GPU detected")
        self.lbl_reg_hooks.setText(f"{reg_summary}\n{amd_summary}")
        lm = snap.live_modules
        if not lm.is_running:
            self.lbl_live_mods.setText(tr("Live process modules: {exe} is not running.", exe=snap.process_name))
            self.tbl_live_mods.hide()
        elif lm.access_denied:
            self.lbl_live_mods.setText(
                tr("Live process modules: PID {pid} is running (run as Administrator to inspect DLLs).", pid=lm.process_id)
            )
            self.tbl_live_mods.hide()
        else:
            self.lbl_live_mods.setText(
                tr(
                    "Live process modules: PID {pid}, {total} loaded, {sus} suspicious.",
                    pid=lm.process_id,
                    total=lm.total_modules,
                    sus=len(lm.suspicious_mods),
                )
            )
            self.tbl_live_mods.setRowCount(len(lm.suspicious_mods))
            for row, sm in enumerate(lm.suspicious_mods):
                self.tbl_live_mods.setItem(row, 0, _table_item(sm.module_name, sc["ERROR"]))
                self.tbl_live_mods.setItem(row, 1, _table_item(sm.reason))
                self.tbl_live_mods.setItem(row, 2, _table_item(sm.file_name))
            self.tbl_live_mods.setVisible(bool(lm.suspicious_mods))

        # xScal & Directory Audit tab
        da = snap.dir_audit
        skew_txt = tr("VERSION SKEW") if da.version_skew else tr("Matched / OK")
        prio_txt = tr("enabled") if da.priority_enabled else tr("off")
        self.lbl_xscal_summary.setText(
            tr(
                "xScal Core: {xv} | Address Library: {av} | Runtime: {rv} | Skew: {skew} | xScalPriority: {prio} | Plugins: {active} active, {quar} quarantined",
                xv=da.xscal_version or "—",
                av=da.addr_lib_version or "—",
                rv=da.runtime_version or "—",
                skew=skew_txt,
                prio=prio_txt,
                active=len(da.plugin_files),
                quar=len(da.quarantined_items),
            )
        )
        self.lbl_xscal_summary.setStyleSheet(
            f"color: {sc['ERROR']}; font-weight: 700;" if da.version_skew else ""
        )
        if da.d3d11_hook_boundary:
            self.lbl_d3d11_warning.setText(
                tr(
                    "xscal.log stopped right at D3D11CreateDeviceAndSwapChain (intercepted imports: {cnt}).",
                    cnt=da.d3d11_intercept_count,
                )
            )
            self.lbl_d3d11_warning.show()
        else:
            self.lbl_d3d11_warning.hide()

        self.tbl_proxies.setRowCount(len(da.proxy_dlls))
        for row, px in enumerate(da.proxy_dlls):
            risk_col = {"HIGH": sc["ERROR"], "MEDIUM": sc["WARN"]}.get(px.risk, sc["OK"])
            owner_txt = f"{px.file_name} ({tr('xScal Core')})" if px.is_xscal_owner else px.file_name
            bit_col = sc["ERROR"] if px.bitness and px.bitness != "x64" else None
            self.tbl_proxies.setItem(row, 0, _table_item(px.risk, risk_col))
            self.tbl_proxies.setItem(row, 1, _table_item(owner_txt, sc["OK"] if px.is_xscal_owner else None))
            self.tbl_proxies.setItem(row, 2, _table_item(px.bitness, bit_col))
            self.tbl_proxies.setItem(row, 3, _table_item(f"{px.size_kb:.1f}"))
            self.tbl_proxies.setItem(row, 4, _table_item(px.category))
            self.tbl_proxies.setItem(row, 5, _table_item(px.version_info, tip=px.full_path))

        self.tbl_plugins.setRowCount(len(da.plugin_files))
        self.combo_keep_plugin.clear()
        for row, pf in enumerate(da.plugin_files):
            bad = bool(pf.bitness and pf.bitness != "x64")
            self.tbl_plugins.setItem(row, 0, _table_item(pf.name, sc["ERROR"] if bad else None, tip=pf.full_name))
            self.tbl_plugins.setItem(row, 1, _table_item(pf.bitness, sc["ERROR"] if bad else sc["OK"]))
            self.tbl_plugins.setItem(row, 2, _table_item(f"{pf.size_kb:.1f}"))
            self.tbl_plugins.setItem(row, 3, _table_item(pf.last_write_time))
            self.combo_keep_plugin.addItem(pf.name, pf.name)
        self.btn_keep_single.setEnabled(bool(da.plugin_files))

        if da.quarantined_items:
            q_names = ", ".join(f"{it.file_name} ({it.category})" for it in da.quarantined_items)
            self.lbl_quarantined.setText(
                tr("Quarantined items ({count}): {names}", count=len(da.quarantined_items), names=q_names)
            )
        else:
            self.lbl_quarantined.setText(tr("Quarantined items: 0"))

        self.txt_xscal_log.setPlainText("\n".join(da.last_log_lines) if da.last_log_lines else tr("(xscal.log not found or empty)"))

        # Event logs tab
        ev = snap.events
        self.lbl_events_summary.setText(
            tr(
                "Event 1000 crashes: {c1000} | Event 1001 WER: {c1001} | Event 4101 GPU TDR: {c4101} | WER LocalDumps: {wer}",
                c1000=len(ev.app_crashes),
                c1001=len(ev.wer_reports),
                c4101=len(ev.gpu_tdrs),
                wer=tr("on") if rh.wer_local_dumps_on else tr("off"),
            )
        )
        self.btn_toggle_wer.setEnabled(not rh.wer_local_dumps_on)
        self.btn_enable_wer.setEnabled(not rh.wer_local_dumps_on)

        self.tbl_events.setRowCount(len(ev.app_crashes))
        for row, ce in enumerate(ev.app_crashes):
            self.tbl_events.setItem(row, 0, _table_item(ce.time_created_iso))
            self.tbl_events.setItem(row, 1, _table_item(ce.module_name, sc["ERROR"]))
            self.tbl_events.setItem(row, 2, _table_item(ce.fault_offset))
            self.tbl_events.setItem(row, 3, _table_item(f"{ce.exception_code} {ce.exception_name}".strip(), sc["WARN"]))
            self.tbl_events.setItem(row, 4, _table_item(ce.exception_meaning))
            self.tbl_events.setItem(row, 5, _table_item(ce.module_path))

        self.lbl_dumps_count.setText(tr("Crash dumps (.dmp): {count}", count=len(ev.crash_dumps)))
        self.btn_open_dumps.setEnabled(bool(ev.crash_dumps) or bool(rh.wer_dump_folder))
        self.tbl_dumps.setRowCount(len(ev.crash_dumps))
        for row, dump in enumerate(ev.crash_dumps):
            self.tbl_dumps.setItem(row, 0, _table_item(dump.name))
            self.tbl_dumps.setItem(row, 1, _table_item(f"{dump.size_mb:.2f}"))
            self.tbl_dumps.setItem(row, 2, _table_item(dump.last_write_time))
            self.tbl_dumps.setItem(row, 3, _table_item(dump.full_path))

        # Rollback counter on Restore All
        self.btn_restore_all.setText(tr("Undo / Restore All ({count})", count=rb_total))
        self.btn_restore_all.setEnabled(rb_total > 0)

    def _render_audit_trace(self) -> None:
        lines = [f"[{e.time}] [{e.level}] [{e.component}] {e.message}" for e in self._audit_trace]
        lines.extend(self._watch_log_lines)
        self.btn_toggle_trace.setText(
            tr("Hide Audit Trace ({count})", count=len(lines))
            if self.btn_toggle_trace.isChecked()
            else tr("Show Audit Trace ({count})", count=len(lines))
        )
        self.txt_audit_trace.setPlainText("\n".join(lines))

    def _on_toggle_trace(self, checked: bool) -> None:
        self.txt_audit_trace.setVisible(checked)
        self._render_audit_trace()

    # ── Remediation (preview-first) ─────────────────────────────────────────

    def _on_recommended_action(self, rec: cg.RecommendedAction) -> None:
        try:
            req = cg.action_request_from_recommendation(rec)
        except cg.CrashGuardError as exc:
            QMessageBox.warning(self, tr("Crash Guard"), str(exc))
            return
        self._preview_and_apply(req)

    def _on_kill_overlays(self) -> None:
        self._preview_and_apply(
            cg.ActionRequest(
                "KillOverlays",
                disable_services=self.chk_disable_services.isChecked(),
                disable_reg_hooks=self.chk_disable_reghooks.isChecked(),
                disable_scheduled_tasks=self.chk_disable_tasks.isChecked(),
                label=tr("Force-Disable Overlays"),
            )
        )

    def _on_quarantine_faulting(self) -> None:
        target = self._snapshot.verdict.faulting_plugin_name if self._snapshot else ""
        self._preview_and_apply(
            cg.ActionRequest(
                "QuarantinePlugins",
                plugin_mode="FaultingOnly",
                target_plugin=target,
                label=tr("Quarantine Faulting / Corrupt Plugins"),
            )
        )

    def _on_keep_single_plugin(self) -> None:
        target = str(self.combo_keep_plugin.currentData() or "").strip()
        if not target:
            QMessageBox.information(self, tr("Crash Guard"), tr("Select a plugin to keep active first."))
            return
        self._preview_and_apply(
            cg.ActionRequest(
                "QuarantinePlugins",
                plugin_mode="KeepSingle",
                target_plugin=target,
                label=tr("Keep Only {name}", name=target),
            )
        )

    def _preview_and_apply(self, req: cg.ActionRequest) -> None:
        if not _ON_WINDOWS:
            return
        if req.action_id in cg.FILE_MUTATING_ACTIONS and not self.win._game_closed():
            return
        data_dir = self.win.cfg.game_data_dir
        edition = self.win.cfg.game_edition
        label = req.label or req.action_id

        def _dry_run() -> cg.ActionResult:
            return self.service.run_action(req, game_data_dir=data_dir, edition=edition, dry_run=True)

        def _on_preview(preview: cg.ActionResult) -> None:
            if preview.audit_trace:
                self._audit_trace = list(preview.audit_trace)
                self._render_audit_trace()
            dlg = _ActionConfirmDialog(self, label, preview)
            if dlg.exec() != QDialog.DialogCode.Accepted or dlg.choice == "cancel":
                return
            self._execute_action(req, elevate=(dlg.choice == "elevate"))

        self.win._run_bg(_dry_run, _on_preview, tr("Previewing {label}...", label=label))

    def _execute_action(self, req: cg.ActionRequest, *, elevate: bool) -> None:
        if req.action_id in cg.FILE_MUTATING_ACTIONS and not self.win._game_closed():
            return
        data_dir = self.win.cfg.game_data_dir
        edition = self.win.cfg.game_edition
        label = req.label or req.action_id

        def _apply() -> cg.ActionResult:
            return self.service.run_action(
                req, game_data_dir=data_dir, edition=edition, dry_run=False, elevate=elevate
            )

        def _done(result: cg.ActionResult) -> None:
            if result.audit_trace:
                self._audit_trace = list(result.audit_trace)
                self._render_audit_trace()
            msg = "\n".join(result.messages) if result.messages else tr("Done.")
            QMessageBox.information(self, label, msg)
            self.refresh()
            self.win._refresh_xscal_panel()
            self.win._refresh_home_cards()

        self.win._run_bg(_apply, _done, tr("Applying {label}...", label=label))

    # ── Export, dumps folder & standalone TUI ───────────────────────────────

    def _export_report(self) -> None:
        if not _ON_WINDOWS:
            return
        out_path, _flt = QFileDialog.getSaveFileName(
            self,
            tr("Export Crash Guard Report"),
            "OwlManager76_D3D11CrashReport.txt",
            tr("Text files (*.txt);;All files (*)"),
        )
        if not out_path:
            return
        data_dir = self.win.cfg.game_data_dir
        edition = self.win.cfg.game_edition

        def _work() -> cg.ExportResult:
            return self.service.export_report(output_path=out_path, game_data_dir=data_dir, edition=edition)

        def _done(res: cg.ExportResult) -> None:
            if res.audit_trace:
                self._audit_trace = list(res.audit_trace)
                self._render_audit_trace()
            QMessageBox.information(
                self,
                tr("Report Exported"),
                tr("Saved diagnostic report to:\n{path}", path=res.output_path or out_path),
            )

        self.win._run_bg(_work, _done, tr("Exporting Crash Guard report..."))

    def _open_tui(self) -> None:
        if not _ON_WINDOWS:
            return
        try:
            self.service.open_standalone_tui(
                game_data_dir=self.win.cfg.game_data_dir,
                edition=self.win.cfg.game_edition,
            )
        except Exception as exc:
            emit_exception("Failed to launch standalone Crash Guard TUI", exc)
            QMessageBox.warning(self, tr("Crash Guard"), str(exc))

    def _open_dump_folder(self) -> None:
        if not self._snapshot:
            return
        if self._snapshot.events.crash_dumps:
            folder = Path(self._snapshot.events.crash_dumps[0].full_path).parent
        elif self._snapshot.reg_hooks.wer_dump_folder:
            folder = Path(self._snapshot.reg_hooks.wer_dump_folder)
        else:
            return
        if folder.is_dir():
            open_path_cross_platform(folder)

    # ── Live WatchStream ────────────────────────────────────────────────────

    def _on_watch_on_launch_toggled(self, checked: bool) -> None:
        self.win.cfg.crash_guard_watch_on_launch = checked
        save_config(self.win.cfg)

    def _toggle_watch(self) -> None:
        if self._watch_session is not None and self._watch_session.running:
            self.stop_watch()
        else:
            self.ensure_watch_started()

    def ensure_watch_started(self) -> None:
        if not _ON_WINDOWS:
            return
        if self._watch_session is not None and self._watch_session.running:
            return
        try:
            self._watch_session = self.service.start_watch(
                game_data_dir=self.win.cfg.game_data_dir,
                edition=self.win.cfg.game_edition,
                on_event=self._watch_signals.watch_event.emit,
                on_error=self._watch_signals.watch_error.emit,
                on_finished=self._watch_signals.watch_finished.emit,
            )
        except Exception as exc:
            emit_exception("Failed to start Crash Guard WatchStream", exc)
            QMessageBox.warning(self, tr("Crash Guard"), str(exc))
            return
        self.watch_strip.show()
        self.lbl_watch_status.setText(tr("Live Watch active — waiting for Fallout 76 to launch..."))
        self.btn_watch.setText(tr("Stop Watch"))

    def stop_watch(self) -> None:
        if self._watch_session is not None:
            session = self._watch_session
            self._watch_session = None
            session.stop()
        self.watch_strip.hide()
        self.btn_watch.setText(tr("Watch Next Launch"))

    def _on_watch_event(self, event: cg.WatchEvent) -> None:
        t = event.event_type
        self._watch_log_lines.append(f"[{event.timestamp}] [WATCH] {t}")
        if len(self._watch_log_lines) > 100:
            self._watch_log_lines = self._watch_log_lines[-100:]
        self._render_audit_trace()

        if t == "process_detected":
            pid = event.data.get("pid", "?")
            self.lbl_watch_status.setText(tr("Detected game running (PID {pid}) — monitoring hooks...", pid=pid))
        elif t == "hooks_snapshot":
            ovs = event.data.get("overlays") or []
            cnt = len(ovs) if isinstance(ovs, list) else 1
            emit("INFO", f"[CrashGuard/watch] Overlay snapshot: {cnt} active hook(s).")
        elif t == "injected_modules":
            sus = event.data.get("SuspiciousMods") or []
            if sus:
                names = ", ".join(str(x.get("ModuleName", "")) for x in (sus if isinstance(sus, list) else [sus]) if isinstance(x, dict))
                self.lbl_watch_status.setText(tr("Suspicious injected DLL(s): {names}", names=names))
        elif t == "process_exited":
            self.lbl_watch_status.setText(tr("Game exited — checking Windows Event Log for crashes..."))
        elif t == "process_exited_clean":
            self.lbl_watch_status.setText(tr("Game exited cleanly (no Event ID 1000). Continuing to watch..."))
        elif t in ("crash_captured", "silent_d3d11_crash"):
            self.stop_watch()
            dlg = _CrashAlertDialog(self, event, self._preview_and_apply)
            dlg.exec()
            self.refresh()
        elif t == "watch_stopped":
            self.stop_watch()

    def _on_watch_error(self, exc: Exception) -> None:
        emit("WARN", f"[CrashGuard/watch] {exc}")

    def _on_watch_finished(self) -> None:
        if self._watch_session is not None and not self._watch_session.running:
            self._watch_session = None
        self.watch_strip.hide()
        self.btn_watch.setText(tr("Watch Next Launch"))
