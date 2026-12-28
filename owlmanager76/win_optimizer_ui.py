"""Windows System Optimizer module UI for OwlManager76.

Read-only first: hardware caveats (BIOS age & missing fixes, RAM XMP mismatch,
Resizable BAR off, temperatures & throttling, outdated drivers & PnP errors,
protected/safe disk volumes, biggest directories), plus preview-first reversible
performance & StartAllBack-like Windows 11 shell tweaks, safe NTFS TRIM, and safe
space reclamation.
"""

from __future__ import annotations

import os
import sys
import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import win_optimizer as wo
from .i18n import tr
from .logger import emit, emit_exception
from .theme import ThemePalette, status_colors

if TYPE_CHECKING:
    from .qt_gui import OwlManager76Window

_ON_WINDOWS = sys.platform == "win32"


def _muted(text: str = "") -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("mutedLabel")
    lbl.setWordWrap(True)
    return lbl


def _severity_color(sev: str, pal: ThemePalette | None) -> str:
    if pal is None:
        return {"CRITICAL": "#F85149", "HIGH": "#FF7B72", "WARN": "#E3B341", "OK": "#3FB950"}.get(sev, "#8B949E")
    sc = status_colors(pal)
    if sev in ("CRITICAL", "HIGH"):
        return sc["ERROR"]
    if sev == "WARN":
        return sc["WARN"]
    if sev == "OK":
        return sc["OK"]
    return pal.muted


class _PlanPreviewDialog(QDialog):
    """Native preview-first confirmation dialog showing Change | Current | Apply | Revert | Risk | Reboot?."""

    def __init__(self, parent: QWidget, title: str, plans: list[wo.OptimizerActionPlan], skipped: list[str], is_admin: bool) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(860, 440)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        need_admin = any(p.requires_admin for p in plans)
        intro = QLabel(tr("Review the exact changes before anything is modified:"))
        intro.setWordWrap(True)
        lay.addWidget(intro)

        tree = QTreeWidget()
        tree.setColumnCount(6)
        tree.setHeaderLabels([tr("Change"), tr("Current"), tr("Apply"), tr("Revert"), tr("Risk"), tr("Reboot?")])
        tree.setRootIsDecorated(False)
        hdr = tree.header()
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for p in plans:
            reboot_txt = tr("Yes") if p.needs_reboot else (tr("Explorer") if p.needs_explorer_restart else tr("No"))
            risk_txt = f"[{p.risk}]" + (tr(" (Admin)") if p.requires_admin else "")
            it = QTreeWidgetItem([p.label, p.current, p.apply, p.revert, risk_txt, reboot_txt])
            tree.addTopLevelItem(it)
        tree.setColumnWidth(0, 210)
        tree.setColumnWidth(1, 130)
        tree.setColumnWidth(3, 160)
        tree.setColumnWidth(4, 95)
        tree.setColumnWidth(5, 72)
        lay.addWidget(tree, 1)

        if skipped:
            sk = _muted(tr("Skipped / Protected:") + " " + " | ".join(skipped[:6]))
            lay.addWidget(sk)

        self.elevate_requested = False
        if need_admin and not is_admin:
            warn = QLabel(tr("One or more selected actions need Administrator rights. A Windows UAC prompt will appear if you continue."))
            warn.setWordWrap(True)
            lay.addWidget(warn)
            self.elevate_requested = True

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok_btn = btns.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText(tr("Apply (Run as Admin)") if self.elevate_requested else tr("Apply Changes"))
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)


class WindowsOptimizerPage(QWidget):
    """First-class Windows optimization, hardware-caveat, driver, thermal, and storage module."""

    def __init__(self, window: OwlManager76Window, service: wo.WindowsOptimizerService | None = None) -> None:
        super().__init__()
        self.win = window
        self.service = service or wo.WindowsOptimizerService()
        self._snapshot: wo.OptimizerSnapshot | None = None
        self._scanning = False
        self._has_scanned = False
        self._tweak_checks: dict[str, QCheckBox] = {}
        self._reclaim_checks: dict[str, QCheckBox] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)
        window._section_header(
            lay,
            tr("Windows System Optimizer"),
            tr("Read-only hardware & BIOS audit first. Every tweak, TRIM, and cleanup previews its changes with backup & revert."),
        )
        self._body = window._page_body

        if not _ON_WINDOWS:
            card = self._make_card(
                tr("Windows-only system diagnostics"),
                tr("BIOS, XMP, Resizable BAR, NTFS TRIM, and Windows 11 shell tweaks are available on Windows. Use Linux and Vulkan for Proton tuning."),
            )
            btn = QPushButton(tr("Open Linux and Vulkan"))
            btn.clicked.connect(lambda: window._select_view("linux"))
            card.addWidget(btn, alignment=Qt.AlignmentFlag.AlignLeft)
            self._body.addStretch(1)
            return

        # Top action bar
        top_bar = QFrame()
        top_bar.setObjectName("primaryPicksBar")
        tb = QHBoxLayout(top_bar)
        tb.setContentsMargins(12, 8, 12, 8)
        tb.setSpacing(8)
        self.btn_scan = QPushButton(tr("Scan System"))
        self.btn_scan.setObjectName("btnAccent")
        self.btn_scan.clicked.connect(self.refresh)
        tb.addWidget(self.btn_scan)

        self.btn_restore = QPushButton(tr("Undo / Restore All (0)"))
        self.btn_restore.clicked.connect(self._preview_and_restore)
        tb.addWidget(self.btn_restore)

        self.btn_restart_explorer = QPushButton(tr("Restart Explorer"))
        self.btn_restart_explorer.clicked.connect(self._restart_explorer)
        tb.addWidget(self.btn_restart_explorer)

        self.btn_export = QPushButton(tr("Export Report"))
        self.btn_export.clicked.connect(self._export_report)
        tb.addWidget(self.btn_export)

        tb.addStretch(1)
        self.lbl_admin = _muted(tr("Not scanned yet"))
        tb.addWidget(self.lbl_admin)
        self._body.addWidget(top_bar)

        # Prioritized findings summary strip
        self._findings_card = self._make_card(tr("Prioritized Caveats & Findings"), tr("Click Scan System to probe BIOS age, XMP, ReBAR, thermals, outdated drivers, and disks."))
        self._findings_lay = QVBoxLayout()
        self._findings_lay.setSpacing(4)
        self._findings_card.addLayout(self._findings_lay)

        # Sub-tabs for clean organization
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_hardware_tab(), tr("Hardware, BIOS && Caveats"))
        self.tabs.addTab(self._build_tweaks_tab(), tr("Performance && Shell"))
        self.tabs.addTab(self._build_thermals_tab(), tr("Temps && Throttling"))
        self.tabs.addTab(self._build_drivers_tab(), tr("Drivers && Issues"))
        self.tabs.addTab(self._build_storage_tab(), tr("Disks && Space Reclaim"))
        self._body.addWidget(self.tabs, 1)

    def _make_card(self, title: str, subtitle: str = "") -> QVBoxLayout:
        card = QFrame()
        card.setObjectName("easySetupCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(6)
        head = QLabel(title)
        head.setObjectName("easyModTitle")
        lay.addWidget(head)
        if subtitle:
            lay.addWidget(_muted(subtitle))
        self._body.addWidget(card)
        return lay

    def _tab_card(self, parent_lay: QVBoxLayout, title: str, subtitle: str = "") -> QVBoxLayout:
        card = QFrame()
        card.setObjectName("easySetupCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)
        head = QLabel(title)
        head.setObjectName("easyModTitle")
        lay.addWidget(head)
        if subtitle:
            lay.addWidget(_muted(subtitle))
        parent_lay.addWidget(card)
        return lay

    # ── Tab builders ────────────────────────────────────────────────────────

    def _build_hardware_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(10)

        # BIOS & Motherboard
        bios_l = self._tab_card(lay, tr("Motherboard && BIOS Version"))
        self.lbl_bios_head = QLabel(tr("Scan to inspect BIOS version, release date, and age."))
        self.lbl_bios_head.setWordWrap(True)
        bios_l.addWidget(self.lbl_bios_head)
        self.lbl_bios_missing = _muted("")
        bios_l.addWidget(self.lbl_bios_missing)
        brow = QHBoxLayout()
        self.btn_bios_support = QPushButton(tr("Open Vendor BIOS Support"))
        self.btn_bios_support.setEnabled(False)
        self.btn_bios_support.clicked.connect(self._open_bios_support)
        brow.addWidget(self.btn_bios_support)
        self.btn_bios_guide = QPushButton(tr("Safe BIOS Update Guide"))
        self.btn_bios_guide.clicked.connect(self._show_bios_guide)
        brow.addWidget(self.btn_bios_guide)
        brow.addStretch(1)
        bios_l.addLayout(brow)

        # RAM & XMP
        ram_l = self._tab_card(lay, tr("RAM && XMP / DOCP / EXPO"))
        self.lbl_ram_head = QLabel(tr("Scan to check rated RAM speed vs running speed."))
        self.lbl_ram_head.setWordWrap(True)
        ram_l.addWidget(self.lbl_ram_head)
        self.ram_tree = QTreeWidget()
        self.ram_tree.setColumnCount(5)
        self.ram_tree.setHeaderLabels([tr("Slot"), tr("Manufacturer"), tr("Size"), tr("Rated MHz"), tr("Running MHz")])
        self.ram_tree.setRootIsDecorated(False)
        self.ram_tree.setMaximumHeight(130)
        ram_l.addWidget(self.ram_tree)
        self.lbl_ram_fix = _muted("")
        ram_l.addWidget(self.lbl_ram_fix)

        # Resizable BAR
        rebar_l = self._tab_card(lay, tr("GPU && Resizable BAR (ReBAR / SAM)"))
        self.lbl_rebar_head = QLabel(tr("Scan to detect Resizable BAR status."))
        self.lbl_rebar_head.setWordWrap(True)
        rebar_l.addWidget(self.lbl_rebar_head)
        self.lbl_rebar_detail = _muted("")
        rebar_l.addWidget(self.lbl_rebar_detail)

        lay.addStretch(1)
        return w

    def _build_tweaks_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(10)

        self.lbl_power_warn = _muted("")
        lay.addWidget(self.lbl_power_warn)

        self._perf_card = self._tab_card(
            lay,
            tr("Performance Boost Tweaks"),
            tr("All tweaks are reversible and recorded in rollback state before applying."),
        )
        self._perf_box = QVBoxLayout()
        self._perf_box.setSpacing(4)
        self._perf_card.addLayout(self._perf_box)

        self._shell_card = self._tab_card(
            lay,
            tr("StartAllBack-like Windows 11 Shell"),
            tr("Classic context menu, left taskbar, no clutter, instant menus, and zero Bing web search lag."),
        )
        self._shell_box = QVBoxLayout()
        self._shell_box.setSpacing(4)
        self._shell_card.addLayout(self._shell_box)

        act_row = QHBoxLayout()
        self.btn_apply_tweaks = QPushButton(tr("Preview && Apply Selected Tweaks"))
        self.btn_apply_tweaks.setObjectName("btnAccent")
        self.btn_apply_tweaks.clicked.connect(self._preview_and_apply_tweaks)
        act_row.addWidget(self.btn_apply_tweaks)
        self.btn_select_safe = QPushButton(tr("Select Unapplied [safe] Tweaks"))
        self.btn_select_safe.clicked.connect(self._select_unapplied_safe)
        act_row.addWidget(self.btn_select_safe)
        act_row.addStretch(1)
        lay.addLayout(act_row)

        # Encrypted DNS (SSL / DNS-over-HTTPS)
        dns_l = self._tab_card(
            lay,
            tr("Encrypted DNS (SSL / DNS-over-HTTPS)"),
            tr("Protect DNS lookups with HTTPS encryption using Cloudflare, AdGuard, Quad9, or Google on your current or all active networks."),
        )
        self.lbl_dns_status = _muted(tr("Run Scan System to inspect active network DNS encryption."))
        dns_l.addWidget(self.lbl_dns_status)
        drow = QHBoxLayout()
        drow.addWidget(QLabel(tr("Provider:")))
        self.cmb_dns_provider = QComboBox()
        for key, meta in wo.DNS_PROVIDERS.items():
            self.cmb_dns_provider.addItem(meta["label"], key)
        drow.addWidget(self.cmb_dns_provider, 2)
        drow.addWidget(QLabel(tr("Scope:")))
        self.cmb_dns_scope = QComboBox()
        self.cmb_dns_scope.addItem(tr("Current Active Network"), "Current")
        self.cmb_dns_scope.addItem(tr("All Active Networks"), "All")
        drow.addWidget(self.cmb_dns_scope, 1)
        dns_l.addLayout(drow)
        dact = QHBoxLayout()
        self.btn_apply_dns = QPushButton(tr("Preview && Apply Encrypted DNS"))
        self.btn_apply_dns.setObjectName("btnAccent")
        self.btn_apply_dns.clicked.connect(self._preview_and_apply_dns)
        dact.addWidget(self.btn_apply_dns)
        dact.addStretch(1)
        dns_l.addLayout(dact)

        lay.addStretch(1)
        return w

    def _build_thermals_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(10)

        top = QHBoxLayout()
        btn_ref = QPushButton(tr("Refresh Sensors"))
        btn_ref.clicked.connect(self.refresh)
        top.addWidget(btn_ref)
        top.addStretch(1)
        lay.addLayout(top)

        cpu_l = self._tab_card(lay, tr("CPU Clocks && Throttling Events"))
        self.lbl_cpu = QLabel(tr("Scan to read CPU clock speed, load, and Event ID 37 throttling history."))
        self.lbl_cpu.setWordWrap(True)
        cpu_l.addWidget(self.lbl_cpu)

        gpu_l = self._tab_card(lay, tr("GPU Temperature, Power && Throttle Flags"))
        self.gpu_tree = QTreeWidget()
        self.gpu_tree.setColumnCount(5)
        self.gpu_tree.setHeaderLabels([tr("GPU"), tr("Temp"), tr("Clock"), tr("Power"), tr("Throttle Flags")])
        self.gpu_tree.setRootIsDecorated(False)
        self.gpu_tree.setMaximumHeight(120)
        gpu_l.addWidget(self.gpu_tree)

        disk_l = self._tab_card(lay, tr("Thermal Zones && Drive SMART Temps"))
        self.lbl_zones = _muted("")
        disk_l.addWidget(self.lbl_zones)
        self.disk_temp_tree = QTreeWidget()
        self.disk_temp_tree.setColumnCount(5)
        self.disk_temp_tree.setHeaderLabels([tr("Drive"), tr("Type"), tr("Health"), tr("Temp"), tr("Wear")])
        self.disk_temp_tree.setRootIsDecorated(False)
        self.disk_temp_tree.setMaximumHeight(140)
        disk_l.addWidget(self.disk_temp_tree)

        lay.addStretch(1)
        return w

    def _build_drivers_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(10)

        drv_l = self._tab_card(
            lay,
            tr("Outdated Signed Drivers (2+ years old)"),
            tr("Old Wi-Fi, GPU, Audio, or Chipset drivers often cause packet loss, stutters, or disconnects."),
        )
        self.drv_tree = QTreeWidget()
        self.drv_tree.setColumnCount(6)
        self.drv_tree.setHeaderLabels([tr("Severity"), tr("Class"), tr("Device"), tr("Provider"), tr("Version"), tr("Date / Age")])
        self.drv_tree.setRootIsDecorated(False)
        drv_l.addWidget(self.drv_tree, 1)

        err_l = self._tab_card(lay, tr("Unresolved Device Manager Errors"))
        self.err_tree = QTreeWidget()
        self.err_tree.setColumnCount(4)
        self.err_tree.setHeaderLabels([tr("Device"), tr("Class"), tr("Code"), tr("Hint")])
        self.err_tree.setRootIsDecorated(False)
        self.err_tree.setMaximumHeight(150)
        err_l.addWidget(self.err_tree)
        return w

    def _build_storage_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(10)

        self.disk_warn_card = QFrame()
        self.disk_warn_card.setObjectName("updateBanner")
        self.disk_warn_card.setVisible(False)
        dw_lay = QHBoxLayout(self.disk_warn_card)
        dw_lay.setContentsMargins(10, 8, 10, 8)
        self.lbl_disk_warn = QLabel("")
        self.lbl_disk_warn.setWordWrap(True)
        dw_lay.addWidget(self.lbl_disk_warn, 1)
        btn_dw_temp = QPushButton(tr("Clean Temp"))
        btn_dw_temp.clicked.connect(self._quick_clean_temp)
        dw_lay.addWidget(btn_dw_temp)
        btn_dw_trim = QPushButton(tr("Trim SSDs"))
        btn_dw_trim.clicked.connect(self._preview_and_trim)
        dw_lay.addWidget(btn_dw_trim)
        btn_dw_loosen = QPushButton(tr("Loosen Up Space"))
        btn_dw_loosen.clicked.connect(self._quick_loosen_space)
        dw_lay.addWidget(btn_dw_loosen)
        lay.addWidget(self.disk_warn_card)

        vol_l = self._tab_card(
            lay,
            tr("Disk Volumes && Safe SSD TRIM"),
            tr("EFI System Partitions and Unknown/Linux partitions are strictly protected and skipped."),
        )
        self.lbl_trim_status = _muted("")
        vol_l.addWidget(self.lbl_trim_status)
        self.vol_tree = QTreeWidget()
        self.vol_tree.setColumnCount(6)
        self.vol_tree.setHeaderLabels([tr("Drive"), tr("Label"), tr("FS"), tr("Free / Total"), tr("Health"), tr("TRIM Status")])
        self.vol_tree.setRootIsDecorated(False)
        self.vol_tree.setMaximumHeight(160)
        vol_l.addWidget(self.vol_tree)
        vrow = QHBoxLayout()
        self.btn_trim = QPushButton(tr("Preview && TRIM Safe NTFS Volumes"))
        self.btn_trim.setObjectName("btnAccent")
        self.btn_trim.clicked.connect(self._preview_and_trim)
        vrow.addWidget(self.btn_trim)
        vrow.addStretch(1)
        vol_l.addLayout(vrow)

        # Biggest directories scanner
        dir_l = self._tab_card(lay, tr("Biggest Directories Scanner"))
        drow = QHBoxLayout()
        self.edit_scan_path = QLineEdit(str(Path.home()))
        drow.addWidget(self.edit_scan_path, 1)
        btn_pick = QPushButton(tr("Browse..."))
        btn_pick.clicked.connect(self._pick_scan_path)
        drow.addWidget(btn_pick)
        self.btn_scan_dirs = QPushButton(tr("Scan Biggest Folders"))
        self.btn_scan_dirs.clicked.connect(self._scan_dirs)
        drow.addWidget(self.btn_scan_dirs)
        dir_l.addLayout(drow)
        self.dir_tree = QTreeWidget()
        self.dir_tree.setColumnCount(4)
        self.dir_tree.setHeaderLabels([tr("Folder"), tr("Size"), tr("% of Total"), tr("Path")])
        self.dir_tree.setRootIsDecorated(False)
        self.dir_tree.setMaximumHeight(180)
        self.dir_tree.itemDoubleClicked.connect(self._open_dir_item)
        dir_l.addWidget(self.dir_tree)

        # Safe reclaim checkboxes
        rec_l = self._tab_card(lay, tr("Safe Space Reclaim"))
        for rid, label in (
            ("UserTemp", tr("User Temp Folder (>1h old files) [safe]")),
            ("WindowsTemp", tr("Windows System Temp (>1h old files) [safe, Admin]")),
            ("RecycleBin", tr("Empty Recycle Bin [low]")),
            ("DeliveryOpt", tr("Delivery Optimization Cache [safe, Admin]")),
            ("WindowsUpdateCache", tr("Windows Update Download Cache [low, Admin]")),
            ("DismComponentCleanup", tr("DISM WinSxS Component Cleanup (reversible, no ResetBase) [low, Admin]")),
        ):
            chk = QCheckBox(label)
            self._reclaim_checks[rid] = chk
            rec_l.addWidget(chk)
        self._reclaim_checks["UserTemp"].setChecked(True)
        self.lbl_reclaim_est = _muted("")
        rec_l.addWidget(self.lbl_reclaim_est)
        rrow = QHBoxLayout()
        self.btn_reclaim = QPushButton(tr("Preview && Reclaim Space"))
        self.btn_reclaim.clicked.connect(self._preview_and_reclaim)
        rrow.addWidget(self.btn_reclaim)
        rrow.addStretch(1)
        rec_l.addLayout(rrow)
        return w

    # ── Theme & lifecycle hooks ─────────────────────────────────────────────

    def set_palette(self, pal: ThemePalette) -> None:
        if _ON_WINDOWS and self._snapshot is not None:
            self._apply_snapshot(self._snapshot, pal)

    def refresh_if_needed(self) -> None:
        if _ON_WINDOWS and not self._has_scanned:
            self.refresh()

    # ── Actions ─────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        if not _ON_WINDOWS or self._scanning:
            return
        self._scanning = True
        self.btn_scan.setEnabled(False)
        self.lbl_admin.setText(tr("Scanning system..."))

        def _done(snap: wo.OptimizerSnapshot) -> None:
            self._scanning = False
            self._has_scanned = True
            self.btn_scan.setEnabled(True)
            self._snapshot = snap
            self._apply_snapshot(snap, getattr(self.win, "pal", None))

        def _err(exc: Exception) -> None:
            self._scanning = False
            self.btn_scan.setEnabled(True)
            self.lbl_admin.setText(tr("Scan failed"))
            emit_exception("WindowsOptimizer scan failed", exc)

        self.win._run_bg(self.service.scan, _done, tr("Scanning Windows hardware & settings..."), on_err=_err)

    def _apply_snapshot(self, snap: wo.OptimizerSnapshot, pal: ThemePalette | None) -> None:
        self.lbl_admin.setText(tr("Administrator") if snap.is_admin else tr("Standard User"))
        self.btn_restore.setText(tr("Undo / Restore All ({count})", count=snap.pending_rollback_count))
        self.btn_restore.setEnabled(snap.pending_rollback_count > 0)

        # Findings
        while self._findings_lay.count():
            it = self._findings_lay.takeAt(0)
            if it and it.widget():
                it.widget().deleteLater()
        for f in snap.findings:
            lbl = QLabel(f"<b>[{f.severity}] {f.category}:</b> {f.headline}")
            lbl.setWordWrap(True)
            lbl.setStyleSheet(f"color: {_severity_color(f.severity, pal)};")
            lbl.setToolTip(f.detail)
            self._findings_lay.addWidget(lbl)

        # BIOS
        b = snap.bios
        bios_color = _severity_color(b.severity, pal)
        self.lbl_bios_head.setText(
            f"<b style='color:{bios_color}'>{b.headline}</b><br>"
            + tr(
                "Motherboard: {vendor} {model} (rev {rev}) • BIOS: {ver} ({date})",
                vendor=b.board_vendor or b.system_vendor,
                model=b.board_model or b.system_model,
                rev=b.board_version or "?",
                ver=b.bios_version or "?",
                date=b.release_date or "?",
            )
        )
        if b.missing_items:
            self.lbl_bios_missing.setText("What you may be missing:\n• " + "\n• ".join(b.missing_items))
        else:
            self.lbl_bios_missing.setText(tr("No critical BIOS age warnings."))
        self.btn_bios_support.setEnabled(bool(b.support_url))

        # RAM
        r = snap.ram
        rcol = _severity_color(r.severity, pal)
        self.lbl_ram_head.setText(f"<b style='color:{rcol}'>{r.headline}</b>")
        self.ram_tree.clear()
        for st in r.sticks:
            self.ram_tree.addTopLevelItem(
                QTreeWidgetItem([
                    st.slot,
                    st.manufacturer,
                    f"{st.capacity_gb:g} GB",
                    f"{st.speed_mhz} MHz",
                    f"{st.configured_clock_mhz} MHz",
                ])
            )
        self.lbl_ram_fix.setText("\n".join(r.fix_steps) if r.fix_steps else r.detail)

        # ReBAR
        rb = snap.rebar
        rbcol = _severity_color(rb.severity, pal)
        gpu_names = ", ".join(rb.gpus) or tr("Unknown GPU")
        self.lbl_rebar_head.setText(
            f"<b style='color:{rbcol}'>{rb.status}</b> — {gpu_names} ({rb.bar_mb} MiB BAR)"
        )
        parts = [rb.caveat]
        if rb.fix_steps:
            parts.extend(rb.fix_steps)
        self.lbl_rebar_detail.setText("\n".join(parts))

        # Power Lasso warning + tweaks checkboxes
        if snap.power_plan.process_lasso_running or snap.power_plan.is_bitsum_plan:
            self.lbl_power_warn.setText(
                tr("Process Lasso / Bitsum power plan active: {name}. Check Process Lasso rules before switching power plans.", name=snap.power_plan.name)
            )
        else:
            self.lbl_power_warn.setText(tr("Active power plan: {name}", name=snap.power_plan.name))

        prev_checked = {tid for tid, cb in self._tweak_checks.items() if cb.isChecked()}
        for box in (self._perf_box, self._shell_box):
            while box.count():
                it = box.takeAt(0)
                if it and it.widget():
                    it.widget().deleteLater()
        self._tweak_checks.clear()
        for t in snap.tweaks:
            state_tag = tr("[APPLIED]") if t.applied else tr("[OFF]")
            adm_tag = tr(" [Admin]") if t.requires_admin else ""
            chk = QCheckBox(f"{state_tag} {t.label} [{t.risk}]{adm_tag} — {t.current}")
            chk.setToolTip(f"{t.description}\nRevert: {t.revert}")
            chk.setChecked(t.id in prev_checked)
            self._tweak_checks[t.id] = chk
            if t.group == "Shell":
                self._shell_box.addWidget(chk)
            else:
                self._perf_box.addWidget(chk)

        # Thermals
        th = snap.thermals
        self.lbl_cpu.setText(
            f"<b>{th.cpu_name}</b> — {th.cpu_current_mhz} / {th.cpu_max_mhz} MHz • "
            f"{th.cpu_load_percent}% load • Event ID 37 throttles (7d): {th.cpu_throttle_events_7d}"
        )
        self.gpu_tree.clear()
        for g in th.gpus:
            flags = ", ".join(g.throttle_reasons) if g.throttle_reasons else tr("None")
            it = QTreeWidgetItem([
                g.name,
                f"{g.temp_c} °C",
                f"{g.clock_current_mhz}/{g.clock_max_mhz} MHz",
                f"{g.power_watts:.1f} W",
                flags,
            ])
            if g.temp_c >= 87 or g.throttle_reasons:
                it.setForeground(1, QColor(_severity_color("HIGH", pal)))
            self.gpu_tree.addTopLevelItem(it)
        if th.thermal_zones:
            self.lbl_zones.setText(" • ".join(f"{n}: {c:.1f} °C" for n, c in th.thermal_zones))
        else:
            self.lbl_zones.setText(tr("No ACPI thermal zone sensors exposed."))
        self.disk_temp_tree.clear()
        for d in th.disks:
            temp_s = f"{d.temperature_c} °C" if d.temperature_c is not None else "n/a"
            wear_s = f"{d.wear_percent}%" if d.wear_percent is not None else "n/a"
            self.disk_temp_tree.addTopLevelItem(
                QTreeWidgetItem([d.friendly_name, d.media_type, d.health_status, temp_s, wear_s])
            )

        # Drivers & Errors
        self.drv_tree.clear()
        for d in snap.outdated_drivers:
            it = QTreeWidgetItem([
                d.severity,
                d.device_class,
                d.device_name,
                d.provider,
                d.version,
                f"{d.driver_date} ({d.age_years:.1f}y)",
            ])
            it.setForeground(0, QColor(_severity_color(d.severity, pal)))
            it.setToolTip(2, f"{d.impact}\n{d.remediation}")
            self.drv_tree.addTopLevelItem(it)
        self.err_tree.clear()
        for e in snap.device_errors:
            self.err_tree.addTopLevelItem(QTreeWidgetItem([e.name, e.pnp_class, str(e.error_code), e.hint]))

        # Encrypted DNS status
        if hasattr(self, "lbl_dns_status"):
            if not snap.dns_adapters:
                self.lbl_dns_status.setText(tr("No active non-virtual network adapters detected."))
            else:
                parts = []
                for a in snap.dns_adapters:
                    srvs = ", ".join(a.ipv4_servers + a.ipv6_servers) or tr("DHCP")
                    enc = tr("DoH ON") if a.doh_enabled else tr("Unencrypted")
                    tag = " [Primary]" if a.is_primary else ""
                    parts.append(f"{a.name}{tag}: {srvs} ({enc})")
                self.lbl_dns_status.setText("\n".join(parts))

        # Storage
        trim_s = tr("Enabled") if snap.trim_enabled is True else (tr("Disabled") if snap.trim_enabled is False else tr("Unknown"))
        self.lbl_trim_status.setText(tr("OS TRIM (DisableDeleteNotify): {status}", status=trim_s))
        self.vol_tree.clear()
        high_disks: list[str] = []
        for v in snap.volumes:
            dl = f"{v.drive_letter}:" if v.drive_letter else "(no letter)"
            ts = tr("Safe to TRIM") if v.trim_safe else v.protected_reason
            used_pct = ((v.size_gb - v.free_gb) / v.size_gb * 100.0) if v.size_gb > 0 else 0.0
            if v.size_gb > 0 and (v.drive_letter or "").upper() != "K" and used_pct >= 80.0:
                high_disks.append(f"{dl} ({used_pct:.0f}% full, {v.free_gb:.1f} GB free)")
            it = QTreeWidgetItem([dl, v.label, v.file_system, f"{v.free_gb:.1f} / {v.size_gb:.1f} GB", v.health_status, ts])
            if not v.trim_safe:
                it.setForeground(5, QColor(_severity_color("WARN", pal)))
            elif used_pct >= 80.0:
                it.setForeground(3, QColor(_severity_color("HIGH", pal)))
            self.vol_tree.addTopLevelItem(it)
        if hasattr(self, "disk_warn_card"):
            if high_disks:
                self.lbl_disk_warn.setText(
                    tr("High disk usage detected (>80%): {drives}. Clean temp files, run SSD TRIM, or loosen up disk space.", drives=", ".join(high_disks))
                )
                self.disk_warn_card.setVisible(True)
            else:
                self.disk_warn_card.setVisible(False)
        rc = snap.reclaim_estimates
        self.lbl_reclaim_est.setText(
            tr(
                "Estimated sizes — User Temp: {t:.2f} GB • Windows Temp: {wt:.2f} GB • Windows Update Cache: {wu:.2f} GB • hiberfil.sys: {h:.2f} GB (reference only)",
                t=rc.user_temp_gb,
                wt=rc.windows_temp_gb,
                wu=rc.windows_update_cache_gb,
                h=rc.hiberfil_gb,
            )
        )

    def _select_unapplied_safe(self) -> None:
        if not self._snapshot:
            return
        for t in self._snapshot.tweaks:
            chk = self._tweak_checks.get(t.id)
            if chk is not None and not t.applied and t.risk == "safe" and t.id != "power_ultimate":
                chk.setChecked(True)

    def _run_preview_and_execute(self, title: str, dry_fn, run_fn) -> None:
        def _on_dry(plan_res: wo.OptimizerActionResult) -> None:
            if not plan_res.planned_actions:
                QMessageBox.information(self, title, tr("Nothing to change (all targets skipped or already empty)."))
                return
            is_admin = bool(self._snapshot.is_admin) if self._snapshot else plan_res.is_admin
            dlg = _PlanPreviewDialog(self, title, plan_res.planned_actions, plan_res.skipped, is_admin)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return

            def _on_exec(res: wo.OptimizerActionResult) -> None:
                msg = tr("Applied: {applied}", applied=len(res.applied))
                if res.applied:
                    msg += "\n• " + "\n• ".join(res.applied[:12])
                if res.skipped:
                    msg += "\n\n" + tr("Skipped:") + "\n• " + "\n• ".join(res.skipped[:8])
                QMessageBox.information(self, title, msg)
                self.refresh()

            def _on_err(exc: Exception) -> None:
                emit_exception(f"{title} failed", exc)
                QMessageBox.warning(self, title, str(exc))

            self.win._run_bg(lambda: run_fn(dlg.elevate_requested), _on_exec, title, on_err=_on_err)

        self.win._run_bg(dry_fn, _on_dry, tr("Preparing preview..."))

    def _preview_and_apply_tweaks(self) -> None:
        ids = [tid for tid, cb in self._tweak_checks.items() if cb.isChecked()]
        if not ids:
            QMessageBox.information(self, tr("Performance && Shell"), tr("Tick at least one tweak to preview."))
            return
        self._run_preview_and_execute(
            tr("Apply Selected Tweaks"),
            lambda: self.service.apply_tweaks(ids, dry_run=True),
            lambda elev: self.service.apply_tweaks(ids, dry_run=False, elevate=elev),
        )

    def _preview_and_apply_dns(self) -> None:
        provider = str(self.cmb_dns_provider.currentData() or "Cloudflare")
        scope = str(self.cmb_dns_scope.currentData() or "Current")
        self._run_preview_and_execute(
            tr("Encrypted DNS ({provider} — {scope})", provider=provider, scope=scope),
            lambda: self.service.set_encrypted_dns(provider, scope, dry_run=True),
            lambda elev: self.service.set_encrypted_dns(provider, scope, dry_run=False, elevate=elev),
        )

    def _quick_clean_temp(self) -> None:
        ids = ["UserTemp", "WindowsTemp"]
        for rid, cb in self._reclaim_checks.items():
            cb.setChecked(rid in ids)
        self._preview_and_reclaim()

    def _quick_loosen_space(self) -> None:
        ids = ["UserTemp", "WindowsTemp", "DeliveryOpt", "WindowsUpdateCache", "DismComponentCleanup"]
        for rid, cb in self._reclaim_checks.items():
            cb.setChecked(rid in ids)
        self._preview_and_reclaim()

    def open_storage_action(self, action: str = "scan") -> None:
        """Jump to the Disks & Space Reclaim tab and optionally start a preview-first action."""
        self.tabs.setCurrentIndex(4)
        if action == "temp":
            self._quick_clean_temp()
        elif action == "trim":
            self._preview_and_trim()
        elif action == "loosen":
            self._quick_loosen_space()
        else:
            self.refresh()

    def _preview_and_trim(self) -> None:
        self._run_preview_and_execute(
            tr("TRIM Safe NTFS Volumes"),
            lambda: self.service.trim_disks(dry_run=True),
            lambda elev: self.service.trim_disks(dry_run=False, elevate=elev),
        )

    def _preview_and_reclaim(self) -> None:
        ids = [rid for rid, cb in self._reclaim_checks.items() if cb.isChecked()]
        if not ids:
            QMessageBox.information(self, tr("Safe Space Reclaim"), tr("Tick at least one cleanup target to preview."))
            return
        self._run_preview_and_execute(
            tr("Safe Space Reclaim"),
            lambda: self.service.reclaim_space(ids, dry_run=True),
            lambda elev: self.service.reclaim_space(ids, dry_run=False, elevate=elev),
        )

    def _preview_and_restore(self) -> None:
        self._run_preview_and_execute(
            tr("Undo / Restore All"),
            lambda: self.service.restore_all(dry_run=True),
            lambda elev: self.service.restore_all(dry_run=False, elevate=elev),
        )

    def _restart_explorer(self) -> None:
        reply = QMessageBox.question(
            self,
            tr("Restart Explorer"),
            tr("Restart Windows Explorer now so shell tweaks take effect immediately?"),
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.win._run_bg(
            self.service.restart_explorer,
            lambda _r: emit("OK", "Restarted explorer.exe"),
            tr("Restarting Explorer..."),
        )

    def _pick_scan_path(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, tr("Select Folder to Scan"), self.edit_scan_path.text())
        if chosen:
            self.edit_scan_path.setText(chosen)

    def _scan_dirs(self) -> None:
        path = self.edit_scan_path.text().strip() or str(Path.home())
        self.btn_scan_dirs.setEnabled(False)

        def _done(res: tuple[str, float, list[wo.DirSizeEntry]]) -> None:
            self.btn_scan_dirs.setEnabled(True)
            _root, _total_gb, entries = res
            self.dir_tree.clear()
            for e in entries:
                it = QTreeWidgetItem([e.name, f"{e.size_gb:.2f} GB", f"{e.percent_of_parent:.1f}%", e.path])
                self.dir_tree.addTopLevelItem(it)

        def _err(exc: Exception) -> None:
            self.btn_scan_dirs.setEnabled(True)
            emit_exception("Directory scan failed", exc)
            QMessageBox.warning(self, tr("Scan Biggest Folders"), str(exc))

        self.win._run_bg(lambda: self.service.scan_dirs(path), _done, tr("Scanning biggest directories..."), on_err=_err)

    def _open_dir_item(self, item: QTreeWidgetItem, _col: int) -> None:
        p = item.text(3)
        if p and Path(p).exists() and hasattr(os, "startfile"):
            os.startfile(p)  # type: ignore[attr-defined]

    def _open_bios_support(self) -> None:
        if self._snapshot and self._snapshot.bios.support_url:
            webbrowser.open(self._snapshot.bios.support_url)

    def _show_bios_guide(self) -> None:
        steps = self._snapshot.bios.checklist if self._snapshot else wo.analyze_bios_risks("", "", "", "", -1).checklist
        QMessageBox.information(self, tr("Safe BIOS Update Guide"), "\n\n".join(steps))

    def _export_report(self) -> None:
        if self._snapshot is None:
            QMessageBox.information(self, tr("Export Report"), tr("Run Scan System first."))
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("Export Optimizer Report"), "OwlManager76-WinOptimizer.txt", "Text Files (*.txt)")
        if not path:
            return
        Path(path).write_text(wo.format_text_report(self._snapshot), encoding="utf-8")
        QMessageBox.information(self, tr("Export Report"), tr("Saved report to {path}", path=path))
