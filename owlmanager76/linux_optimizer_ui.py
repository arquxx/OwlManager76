"""Linux Multi-Distro System & Gaming Optimizer UI for OwlManager76.

Read-only probing and preview/copy-first recommendations across Arch/CachyOS,
Bazzite/Fedora Atomic, SteamOS/Steam Deck, Fedora/Nobara, Ubuntu/Debian/Pop!_OS,
and openSUSE. Covers kernel parameters, sysctl drop-in, sched_ext, power daemons,
I/O schedulers, gaming packages, Proton Experimental/GE recommendations, Gamescope
& Steam Launch Options builder, and DXVK / Linux QoL INI helpers.
"""

from __future__ import annotations

import html
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import linux_optimizer as lo
from .i18n import tr
from .ini_manager import apply_ini_overrides
from .linux_vulkan import (
    LINUX_QOL_INI_OVERRIDES,
    SPLIT_LOCK_CMD,
    SPLIT_LOCK_REVERT,
    generate_dxvk_conf,
    proton_ini_path_from_game_dir,
    write_dxvk_conf,
)
from .logger import emit_exception
from .qt_theme import mono_font
from .theme import ThemePalette, status_colors

if TYPE_CHECKING:
    from .qt_gui import OwlManager76Window

_ON_LINUX = sys.platform.startswith("linux")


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


class LinuxOptimizerPage(QWidget):
    """First-class multi-distro Linux optimization, kernel/sysctl, Gamescope & Proton module."""

    def __init__(self, window: OwlManager76Window) -> None:
        super().__init__()
        self.win = window
        self._snapshot: lo.LinuxSnapshot | None = None
        self._scanning = False
        self._has_scanned = False
        self._pal: ThemePalette | None = None
        self._last_sysctl_apply = ""
        self._last_sysctl_revert = ""
        self._last_missing_pkg_cmd = ""
        self._selected_rec: lo.LinuxRecommendation | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)
        window._section_header(
            lay,
            tr("Linux System Optimizer"),
            tr("Multi-distro read-only audit with copy-first kernel, sysctl, Gamescope, Proton, and DXVK recommendations."),
        )
        self._body = window._page_body

        # Top bar
        top_bar = QFrame()
        top_bar.setObjectName("primaryPicksBar")
        tb = QHBoxLayout(top_bar)
        tb.setContentsMargins(12, 8, 12, 8)
        tb.setSpacing(8)

        self.btn_scan = QPushButton(tr("Scan Linux System"))
        self.btn_scan.setObjectName("btnAccent")
        self.btn_scan.clicked.connect(self.refresh)
        tb.addWidget(self.btn_scan)

        tb.addWidget(QLabel(tr("Distro Profile:")))
        self.cmb_distro = QComboBox()
        for did, label in lo.DISTRO_CHOICE_ORDER:
            self.cmb_distro.addItem(label, did)
        if not _ON_LINUX:
            idx = self.cmb_distro.findData("cachyos")
            if idx >= 0:
                self.cmb_distro.setCurrentIndex(idx)
        self.cmb_distro.currentIndexChanged.connect(lambda _i: self.refresh())
        tb.addWidget(self.cmb_distro)

        self.btn_export = QPushButton(tr("Export Report"))
        self.btn_export.clicked.connect(self._export_report)
        tb.addWidget(self.btn_export)

        tb.addStretch(1)
        self.lbl_state = _muted(tr("Not scanned yet"))
        tb.addWidget(self.lbl_state)
        self._body.addWidget(top_bar)

        # Findings summary banner
        self._findings_card = self._make_card(
            tr("Prioritized Recommendations"),
            tr("Click Scan Linux System to inspect distro packages, kernel flags, sysctl values, sched_ext, and Proton."),
        )
        self._findings_lay = QVBoxLayout()
        self._findings_lay.setSpacing(4)
        self._findings_card.addLayout(self._findings_lay)

        # 5 sub-tabs
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_overview_tab(), tr("Overview && Distro"))
        self.tabs.addTab(self._build_kernel_tab(), tr("Kernel && Sysctl"))
        self.tabs.addTab(self._build_proton_gamescope_tab(), tr("Proton && Gamescope"))
        self.tabs.addTab(self._build_dxvk_tab(), tr("DXVK && Game INI"))
        self.tabs.addTab(self._build_recs_tab(), tr("Recommendations"))
        self._body.addWidget(self.tabs, 1)

        # Populate Launch Options preview immediately
        self._apply_launch_preset("gamescope_vrr" if _ON_LINUX else "desktop_balanced")
        self._refresh_dxvk()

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

    def _copy_text(self, text: str, msg: str = "") -> None:
        if not text:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        self.win._set_status(msg or tr("Copied."), "ok")

    # ── Tab 1: Overview & Distro ────────────────────────────────────────────

    def _build_overview_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(10)

        info_l = self._tab_card(lay, tr("System && Distribution Summary"))
        self.lbl_distro_summary = QLabel(tr("Scan to detect OS, kernel, GPU, Vulkan ICDs, ZRAM, and power daemons."))
        self.lbl_distro_summary.setWordWrap(True)
        info_l.addWidget(self.lbl_distro_summary)
        self.lbl_distro_note = _muted("")
        info_l.addWidget(self.lbl_distro_note)

        pkg_l = self._tab_card(
            lay,
            tr("Gaming && Diagnostic Packages"),
            tr("Native package hints adapt automatically to the selected distro profile (never uses dnf/apt on immutable or Arch systems)."),
        )
        self.pkg_tree = QTreeWidget()
        self.pkg_tree.setColumnCount(4)
        self.pkg_tree.setHeaderLabels([tr("Tool"), tr("Status"), tr("Package / Source"), tr("Purpose")])
        self.pkg_tree.setRootIsDecorated(False)
        self.pkg_tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.pkg_tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.pkg_tree.setColumnWidth(0, 140)
        self.pkg_tree.setColumnWidth(1, 95)
        self.pkg_tree.setColumnWidth(2, 240)
        self.pkg_tree.setMinimumHeight(210)
        pkg_l.addWidget(self.pkg_tree)

        prow = QHBoxLayout()
        self.btn_copy_pkgs = QPushButton(tr("Copy Missing Packages Install Command"))
        self.btn_copy_pkgs.setObjectName("btnAccent")
        self.btn_copy_pkgs.clicked.connect(lambda: self._copy_text(self._last_missing_pkg_cmd, tr("Install command copied.")))
        prow.addWidget(self.btn_copy_pkgs)
        prow.addStretch(1)
        pkg_l.addLayout(prow)

        lay.addStretch(1)
        return w

    # ── Tab 2: Kernel & Sysctl ──────────────────────────────────────────────

    def _build_kernel_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(10)

        k_l = self._tab_card(lay, tr("Kernel Boot Parameters (/proc/cmdline)"))
        self.txt_cmdline = QLineEdit()
        self.txt_cmdline.setReadOnly(True)
        self.txt_cmdline.setFont(mono_font(9))
        self.txt_cmdline.setPlaceholderText(tr("Scan on Linux to inspect active /proc/cmdline parameters."))
        k_l.addWidget(self.txt_cmdline)

        self.kparam_tree = QTreeWidget()
        self.kparam_tree.setColumnCount(5)
        self.kparam_tree.setHeaderLabels([tr("Parameter"), tr("Current"), tr("Recommended"), tr("Risk"), tr("Reason")])
        self.kparam_tree.setRootIsDecorated(False)
        self.kparam_tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.kparam_tree.header().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.kparam_tree.setColumnWidth(0, 175)
        self.kparam_tree.setColumnWidth(1, 120)
        self.kparam_tree.setColumnWidth(2, 130)
        self.kparam_tree.setColumnWidth(3, 80)
        self.kparam_tree.setMinimumHeight(140)
        k_l.addWidget(self.kparam_tree)

        scx_l = self._tab_card(lay, tr("sched_ext BPF Scheduler && I/O Schedulers"))
        self.lbl_scx = _muted(tr("Scan to inspect sched_ext status and block device I/O schedulers."))
        scx_l.addWidget(self.lbl_scx)
        scx_row = QHBoxLayout()
        for label, cmd in (
            (tr("Copy scx_lavd gaming"), "scxctl start -s lavd -m gaming"),
            (tr("Copy scx_bpfland auto"), "scxctl start -s bpfland -m auto"),
            (tr("Copy scxctl stop"), "scxctl stop"),
        ):
            b = QPushButton(label)
            b.clicked.connect(lambda _c=False, v=cmd: self._copy_text(v))
            scx_row.addWidget(b)
        scx_row.addStretch(1)
        scx_l.addLayout(scx_row)

        sys_l = self._tab_card(
            lay,
            tr("Sysctl Tuning Drop-in"),
            tr("Review /etc/sysctl.d/99-owlmanager76-gaming.conf. Commands are copy-first and never executed automatically."),
        )
        self.sysctl_tree = QTreeWidget()
        self.sysctl_tree.setColumnCount(5)
        self.sysctl_tree.setHeaderLabels([tr("Key"), tr("Current"), tr("Recommended"), tr("Status"), tr("Reason")])
        self.sysctl_tree.setRootIsDecorated(False)
        self.sysctl_tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.sysctl_tree.header().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.sysctl_tree.setColumnWidth(0, 225)
        self.sysctl_tree.setColumnWidth(1, 120)
        self.sysctl_tree.setColumnWidth(2, 120)
        self.sysctl_tree.setColumnWidth(3, 80)
        self.sysctl_tree.setMinimumHeight(165)
        sys_l.addWidget(self.sysctl_tree)

        self.txt_sysctl_dropin = QPlainTextEdit()
        self.txt_sysctl_dropin.setReadOnly(True)
        self.txt_sysctl_dropin.setFont(mono_font(9))
        self.txt_sysctl_dropin.setMaximumHeight(160)
        sys_l.addWidget(self.txt_sysctl_dropin)

        srow = QHBoxLayout()
        b_sa = QPushButton(tr("Copy Apply Command"))
        b_sa.setObjectName("btnAccent")
        b_sa.clicked.connect(lambda: self._copy_text(self._last_sysctl_apply, tr("Sysctl apply command copied.")))
        srow.addWidget(b_sa)
        b_sr = QPushButton(tr("Copy Revert Command"))
        b_sr.clicked.connect(lambda: self._copy_text(self._last_sysctl_revert, tr("Sysctl revert command copied.")))
        srow.addWidget(b_sr)
        srow.addStretch(1)
        sys_l.addLayout(srow)

        lay.addStretch(1)
        return w

    # ── Tab 3: Proton & Gamescope ───────────────────────────────────────────

    def _build_proton_gamescope_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(10)

        p_l = self._tab_card(lay, tr("Proton Version Recommendation && Installed Runners"))
        self.lbl_proton_head = QLabel(tr("Scan to discover Steam Proton builds and compatibilitytools.d runners."))
        self.lbl_proton_head.setWordWrap(True)
        p_l.addWidget(self.lbl_proton_head)
        self.lbl_proton_detail = _muted("")
        p_l.addWidget(self.lbl_proton_detail)

        self.proton_tree = QTreeWidget()
        self.proton_tree.setColumnCount(4)
        self.proton_tree.setHeaderLabels([tr("Runner"), tr("Type"), tr("Status"), tr("Path")])
        self.proton_tree.setRootIsDecorated(False)
        self.proton_tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.proton_tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.proton_tree.setColumnWidth(0, 210)
        self.proton_tree.setColumnWidth(1, 110)
        self.proton_tree.setColumnWidth(2, 120)
        self.proton_tree.setMinimumHeight(130)
        p_l.addWidget(self.proton_tree)

        gs_l = self._tab_card(
            lay,
            tr("Gamescope && Steam Launch Options Builder"),
            tr("Uses --mangoapp inside Gamescope automatically when both are checked so MangoHud is never wrapped twice."),
        )
        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel(tr("Preset:")))
        self.cmb_preset = QComboBox()
        for key, label in (
            ("desktop_balanced", tr("Desktop Balanced")),
            ("gamescope_vrr", tr("Gamescope VRR (1080p 120Hz)")),
            ("steam_deck", tr("Steam Deck (45 FPS)")),
            ("cachyos_gaming", tr("CachyOS Gaming (144Hz)")),
            ("hybrid_nvidia", tr("Hybrid Laptop — NVIDIA Offload")),
            ("hybrid_amd", tr("Hybrid Laptop — AMD Offload")),
        ):
            self.cmb_preset.addItem(label, key)
        self.cmb_preset.currentIndexChanged.connect(
            lambda _i: self._apply_launch_preset(str(self.cmb_preset.currentData() or "desktop_balanced"))
        )
        preset_row.addWidget(self.cmb_preset)
        preset_row.addStretch(1)
        gs_l.addLayout(preset_row)

        opts1 = QHBoxLayout()
        self.chk_gamescope = QCheckBox(tr("Gamescope"))
        self.chk_gs_fs = QCheckBox(tr("Fullscreen (-f)"))
        self.chk_gs_vrr = QCheckBox(tr("Adaptive Sync (VRR)"))
        self.chk_gs_hdr = QCheckBox(tr("HDR"))
        self.chk_gs_grab = QCheckBox(tr("Force Grab Cursor"))
        for cb in (self.chk_gamescope, self.chk_gs_fs, self.chk_gs_vrr, self.chk_gs_hdr, self.chk_gs_grab):
            cb.toggled.connect(self._refresh_launch_options)
            opts1.addWidget(cb)
        opts1.addStretch(1)
        gs_l.addLayout(opts1)

        dim_row = QHBoxLayout()
        dim_row.addWidget(QLabel(tr("Width:")))
        self.spin_gs_w = QSpinBox()
        self.spin_gs_w.setRange(640, 7680)
        self.spin_gs_w.setValue(1920)
        self.spin_gs_w.valueChanged.connect(self._refresh_launch_options)
        dim_row.addWidget(self.spin_gs_w)
        dim_row.addWidget(QLabel(tr("Height:")))
        self.spin_gs_h = QSpinBox()
        self.spin_gs_h.setRange(480, 4320)
        self.spin_gs_h.setValue(1080)
        self.spin_gs_h.valueChanged.connect(self._refresh_launch_options)
        dim_row.addWidget(self.spin_gs_h)
        dim_row.addWidget(QLabel(tr("Hz:")))
        self.spin_gs_hz = QSpinBox()
        self.spin_gs_hz.setRange(30, 360)
        self.spin_gs_hz.setValue(120)
        self.spin_gs_hz.valueChanged.connect(self._refresh_launch_options)
        dim_row.addWidget(self.spin_gs_hz)
        dim_row.addWidget(QLabel(tr("FPS Cap:")))
        self.spin_max_fps = QSpinBox()
        self.spin_max_fps.setRange(0, 360)
        self.spin_max_fps.setValue(120)
        self.spin_max_fps.valueChanged.connect(self._refresh_launch_options)
        dim_row.addWidget(self.spin_max_fps)
        dim_row.addStretch(1)
        gs_l.addLayout(dim_row)

        opts2 = QHBoxLayout()
        self.chk_gamemode = QCheckBox(tr("GameMode"))
        self.chk_mangohud = QCheckBox(tr("MangoHud"))
        self.chk_game_perf = QCheckBox(tr("game-performance (CachyOS)"))
        self.chk_ntsync = QCheckBox(tr("PROTON_USE_NTSYNC=1"))
        self.chk_shader10g = QCheckBox(tr("10 GB Shader Cache"))
        for cb in (self.chk_gamemode, self.chk_mangohud, self.chk_game_perf, self.chk_ntsync, self.chk_shader10g):
            cb.toggled.connect(self._refresh_launch_options)
            opts2.addWidget(cb)
        opts2.addStretch(1)
        gs_l.addLayout(opts2)

        gpu_row = QHBoxLayout()
        gpu_row.addWidget(QLabel(tr("Hybrid GPU Offload:")))
        self.cmb_hybrid = QComboBox()
        self.cmb_hybrid.addItem(tr("None"), "none")
        self.cmb_hybrid.addItem("NVIDIA PRIME", "nvidia")
        self.cmb_hybrid.addItem("AMD DRI_PRIME", "amd")
        self.cmb_hybrid.currentIndexChanged.connect(self._refresh_launch_options)
        gpu_row.addWidget(self.cmb_hybrid)
        gpu_row.addStretch(1)
        gs_l.addLayout(gpu_row)

        self.txt_launch_opts = QPlainTextEdit()
        self.txt_launch_opts.setReadOnly(True)
        self.txt_launch_opts.setFont(mono_font(9))
        self.txt_launch_opts.setMaximumHeight(82)
        gs_l.addWidget(self.txt_launch_opts)

        lbtn_row = QHBoxLayout()
        b_copy_lo = QPushButton(tr("Copy Launch Options"))
        b_copy_lo.setObjectName("btnAccent")
        b_copy_lo.clicked.connect(lambda: self._copy_text(self.txt_launch_opts.toPlainText().strip(), tr("Steam launch options copied.")))
        lbtn_row.addWidget(b_copy_lo)
        self.btn_write_wrapper = QPushButton(tr("Write ~/.local/bin/f76-steam-launch"))
        self.btn_write_wrapper.setEnabled(_ON_LINUX)
        if not _ON_LINUX:
            self.btn_write_wrapper.setToolTip(tr("Available when running on Linux."))
        self.btn_write_wrapper.clicked.connect(self._write_wrapper)
        lbtn_row.addWidget(self.btn_write_wrapper)
        lbtn_row.addStretch(1)
        gs_l.addLayout(lbtn_row)

        lay.addStretch(1)
        return w

    # ── Tab 4: DXVK & Game INI ──────────────────────────────────────────────

    def _build_dxvk_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(10)

        dx_l = self._tab_card(lay, tr("DXVK Configuration & Linux QoL INI"))
        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel(tr("DXVK Max FPS:")))
        self.dxvk_fps = QComboBox()
        self.dxvk_fps.setEditable(True)
        self.dxvk_fps.addItems(["40", "45", "60", "90", "120", "144", "165", "0"])
        self.dxvk_fps.setCurrentText("120")
        self.dxvk_fps.currentTextChanged.connect(self._refresh_dxvk)
        ctrl.addWidget(self.dxvk_fps)
        ctrl.addWidget(QLabel(tr("Frame Latency:")))
        self.dxvk_lat = QComboBox()
        self.dxvk_lat.addItems(["1", "2", "3"])
        self.dxvk_lat.currentTextChanged.connect(self._refresh_dxvk)
        ctrl.addWidget(self.dxvk_lat)
        ctrl.addStretch(1)
        b_qol = QPushButton(tr("Apply Linux QoL INI"))
        b_qol.clicked.connect(self._apply_linux_qol)
        ctrl.addWidget(b_qol)
        b_wr = QPushButton(tr("Write dxvk.conf"))
        b_wr.setObjectName("btnAccent")
        b_wr.clicked.connect(self._write_dxvk)
        ctrl.addWidget(b_wr)
        dx_l.addLayout(ctrl)

        self.dxvk_view = QPlainTextEdit()
        self.dxvk_view.setReadOnly(True)
        self.dxvk_view.setFont(mono_font(9))
        self.dxvk_view.setMaximumHeight(160)
        dx_l.addWidget(self.dxvk_view)

        b_p = QPushButton(tr("Copy Proton compatdata INI path"))
        b_p.clicked.connect(self._copy_proton_path)
        dx_l.addWidget(b_p, alignment=Qt.AlignmentFlag.AlignLeft)

        cmds = QGroupBox(tr("Optional Split-Lock Mitigation Snippets (Security Trade-off)"))
        cl = QFormLayout(cmds)
        for lbl, val in (
            (tr("Split-Lock Fix:"), SPLIT_LOCK_CMD),
            (tr("Split-Lock Revert:"), SPLIT_LOCK_REVERT),
        ):
            r = QHBoxLayout()
            e = QLineEdit(val)
            e.setReadOnly(True)
            e.setFont(mono_font(9))
            r.addWidget(e, 1)
            cp = QPushButton(tr("Copy"))
            cp.clicked.connect(lambda _c=False, v=val: self._copy_text(v))
            r.addWidget(cp)
            cl.addRow(lbl, r)
        lay.addWidget(cmds)
        lay.addStretch(1)
        return w

    # ── Tab 5: Recommendations ──────────────────────────────────────────────

    def _build_recs_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(10)

        self.rec_tree = QTreeWidget()
        self.rec_tree.setColumnCount(6)
        self.rec_tree.setHeaderLabels([tr("Severity"), tr("Category"), tr("Item"), tr("Current"), tr("Recommended"), tr("Risk")])
        self.rec_tree.setRootIsDecorated(False)
        self.rec_tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.rec_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.rec_tree.setColumnWidth(0, 85)
        self.rec_tree.setColumnWidth(1, 100)
        self.rec_tree.setColumnWidth(3, 150)
        self.rec_tree.setColumnWidth(4, 175)
        self.rec_tree.setColumnWidth(5, 80)
        self.rec_tree.currentItemChanged.connect(self._on_rec_selected)
        lay.addWidget(self.rec_tree, 1)

        det_l = self._tab_card(lay, tr("Selected Recommendation Details"))
        self.lbl_rec_reason = _muted(tr("Select a row above to inspect rationale, apply, verify, and revert commands."))
        det_l.addWidget(self.lbl_rec_reason)
        self.txt_rec_apply = QPlainTextEdit()
        self.txt_rec_apply.setReadOnly(True)
        self.txt_rec_apply.setFont(mono_font(9))
        self.txt_rec_apply.setMaximumHeight(92)
        det_l.addWidget(self.txt_rec_apply)

        rbtns = QHBoxLayout()
        for label, attr in (
            (tr("Copy Apply"), "apply_cmd"),
            (tr("Copy Verify"), "verify_cmd"),
            (tr("Copy Revert"), "revert_cmd"),
        ):
            b = QPushButton(label)
            b.clicked.connect(lambda _c=False, a=attr: self._copy_selected_rec(a))
            rbtns.addWidget(b)
        rbtns.addStretch(1)
        det_l.addLayout(rbtns)
        return w

    # ── Palette & lifecycle ─────────────────────────────────────────────────

    def set_palette(self, pal: ThemePalette) -> None:
        self._pal = pal
        if self._snapshot is not None:
            self._apply_snapshot(self._snapshot)

    def refresh_if_needed(self) -> None:
        if not self._has_scanned:
            self.refresh()

    def refresh(self) -> None:
        if self._scanning:
            return
        self._scanning = True
        self.btn_scan.setEnabled(False)
        self.lbl_state.setText(tr("Scanning Linux system..."))
        override = str(self.cmb_distro.currentData() or "auto")

        def _work() -> lo.LinuxSnapshot:
            return lo.probe_linux_system(distro_override=override)

        def _done(snap: lo.LinuxSnapshot) -> None:
            if getattr(self.win, "_quitting", False):
                return
            try:
                self._scanning = False
                self._has_scanned = True
                self.btn_scan.setEnabled(True)
                self._snapshot = snap
                self._apply_snapshot(snap)
            except RuntimeError:
                return

        def _err(exc: Exception) -> None:
            if getattr(self.win, "_quitting", False):
                return
            try:
                self._scanning = False
                self.btn_scan.setEnabled(True)
                self.lbl_state.setText(tr("Scan failed"))
            except RuntimeError:
                pass
            emit_exception("LinuxOptimizer scan failed", exc)

        self.win._run_bg(_work, _done, tr("Scanning Linux distro, kernel & Proton..."), on_err=_err)

    def _apply_snapshot(self, snap: lo.LinuxSnapshot) -> None:
        pal = self._pal or getattr(self.win, "pal", None)
        mode_tag = tr("Immutable") if snap.distro.is_immutable else tr("Mutable")
        if snap.is_linux:
            self.lbl_state.setText(f"{snap.distro.name} ({mode_tag}) • {snap.kernel_release}")
        else:
            self.lbl_state.setText(tr("Preview Mode: {name} ({mode})", name=snap.distro.name, mode=mode_tag))

        # Banner top 5 findings
        while self._findings_lay.count():
            it = self._findings_lay.takeAt(0)
            if it and it.widget():
                it.widget().deleteLater()
        for r in snap.recommendations[:5]:
            lbl = QLabel(
                f"<b>[{html.escape(r.severity)}] {html.escape(r.category)}:</b> "
                f"{html.escape(r.title)} — {html.escape(r.recommended)}"
            )
            lbl.setWordWrap(True)
            lbl.setStyleSheet(f"color: {_severity_color(r.severity, pal)};")
            lbl.setToolTip(r.reason)
            self._findings_lay.addWidget(lbl)

        # Overview
        gpus = html.escape(", ".join(snap.gpu_vendors) or "n/a")
        icds = html.escape(", ".join(snap.vulkan_icds[:4]) or "n/a")
        pds = html.escape(", ".join(snap.active_power_daemons) or tr("None detected"))
        self.lbl_distro_summary.setText(
            f"<b>{html.escape(snap.pretty_name or snap.distro.name)}</b> • "
            f"{tr('Profile')}: {html.escape(snap.distro.id)} ({html.escape(mode_tag)}) • "
            f"{tr('Package Manager')}: {html.escape(snap.distro.package_manager)}<br>"
            f"{tr('Kernel')}: {html.escape(snap.kernel_release)} ({html.escape(snap.kernel_variant)}) • "
            f"sched_ext: {tr('Yes') if snap.kernel_supports_scx else tr('No')} • "
            f"NTSYNC: {tr('Yes') if snap.has_ntsync else tr('No')}<br>"
            f"GPU: {gpus} • Vulkan ICDs: {icds} • RAM: {snap.ram_gb} GiB • "
            f"ZRAM: {tr('Active') if snap.zram_active else tr('Inactive')} • "
            f"{tr('Power daemons')}: {pds}"
        )
        self.lbl_distro_note.setText(snap.distro.notes)

        self.pkg_tree.clear()
        for p in snap.packages:
            st = tr("Installed") if p.installed else tr("Missing")
            it = QTreeWidgetItem([p.label, st, p.package_name, p.required_for])
            it.setForeground(1, QColor(_severity_color("OK" if p.installed else "WARN", pal)))
            it.setToolTip(2, p.install_hint)
            self.pkg_tree.addTopLevelItem(it)
        self._last_missing_pkg_cmd = lo.build_missing_packages_command(snap.distro, snap.packages)

        # Kernel & Sysctl
        self.txt_cmdline.setText(snap.cmdline_raw)
        self.kparam_tree.clear()
        for kp in snap.kernel_params:
            it = QTreeWidgetItem([kp.param, kp.current_value, kp.recommended, kp.risk, kp.reason])
            it.setForeground(0, QColor(_severity_color(kp.status, pal)))
            self.kparam_tree.addTopLevelItem(it)

        io_str = ", ".join(f"{dev}={sched}" + (" (HDD)" if rot else "") for dev, sched, rot in snap.io_schedulers) or "n/a"
        self.lbl_scx.setText(
            f"sched_ext: {snap.sched_ext_state or tr('inactive')} ({snap.sched_ext_ops or 'none'}) • "
            f"{tr('I/O Schedulers')}: {io_str}"
        )

        self.sysctl_tree.clear()
        for s in snap.sysctls:
            it = QTreeWidgetItem([s.key, s.current, s.recommended, s.status, s.reason])
            it.setForeground(3, QColor(_severity_color(s.status, pal)))
            self.sysctl_tree.addTopLevelItem(it)
        dropin, apply_cmd, revert_cmd = lo.generate_sysctl_dropin(snap)
        self.txt_sysctl_dropin.setPlainText(dropin)
        self._last_sysctl_apply = apply_cmd
        self._last_sysctl_revert = revert_cmd

        # Proton
        pr = snap.proton_recommendation
        self.lbl_proton_head.setText(f"<b>[{html.escape(pr.severity)}]</b> {html.escape(pr.headline)}")
        self.lbl_proton_head.setStyleSheet(f"color: {_severity_color(pr.severity, pal)};")
        self.lbl_proton_detail.setText(pr.rationale + "\n" + " | ".join(pr.alternatives))
        self.proton_tree.clear()
        for p in snap.proton_installs:
            tag = tr("Recommended") if p.is_recommended else tr("Installed")
            it = QTreeWidgetItem([p.name, p.kind, tag, p.path])
            if p.is_recommended:
                it.setForeground(2, QColor(_severity_color("OK", pal)))
            self.proton_tree.addTopLevelItem(it)

        # Recommendations
        self.rec_tree.clear()
        self._selected_rec = None
        for r in snap.recommendations:
            it = QTreeWidgetItem([r.severity, r.category, r.title, r.current, r.recommended, r.risk])
            it.setForeground(0, QColor(_severity_color(r.severity, pal)))
            it.setData(0, Qt.ItemDataRole.UserRole, r)
            self.rec_tree.addTopLevelItem(it)
        if self.rec_tree.topLevelItemCount() > 0:
            self.rec_tree.setCurrentItem(self.rec_tree.topLevelItem(0))

    # ── Gamescope & Launch Options ──────────────────────────────────────────

    def _apply_launch_preset(self, preset_key: str) -> None:
        cfg = lo.LAUNCH_PRESETS.get(preset_key, lo.LAUNCH_PRESETS["desktop_balanced"])
        widgets = (
            self.chk_gamescope,
            self.chk_gs_fs,
            self.chk_gs_vrr,
            self.chk_gs_hdr,
            self.chk_gs_grab,
            self.spin_gs_w,
            self.spin_gs_h,
            self.spin_gs_hz,
            self.spin_max_fps,
            self.chk_gamemode,
            self.chk_mangohud,
            self.chk_game_perf,
            self.chk_ntsync,
            self.chk_shader10g,
            self.cmb_hybrid,
        )
        for wg in widgets:
            wg.blockSignals(True)
        try:
            self.chk_gamescope.setChecked(cfg.use_gamescope)
            self.chk_gs_fs.setChecked(cfg.fullscreen)
            self.chk_gs_vrr.setChecked(cfg.adaptive_sync)
            self.chk_gs_hdr.setChecked(cfg.hdr)
            self.chk_gs_grab.setChecked(cfg.force_grab_cursor)
            self.spin_gs_w.setValue(cfg.width)
            self.spin_gs_h.setValue(cfg.height)
            self.spin_gs_hz.setValue(cfg.refresh_hz)
            self.spin_max_fps.setValue(cfg.max_fps)
            self.chk_gamemode.setChecked(cfg.use_gamemode)
            self.chk_mangohud.setChecked(cfg.use_mangohud)
            self.chk_game_perf.setChecked(cfg.use_game_performance)
            self.chk_ntsync.setChecked(cfg.use_ntsync)
            self.chk_shader10g.setChecked(cfg.shader_cache_10gb)
            hidx = self.cmb_hybrid.findData(cfg.hybrid_gpu)
            if hidx >= 0:
                self.cmb_hybrid.setCurrentIndex(hidx)
        finally:
            for wg in widgets:
                wg.blockSignals(False)
        self._refresh_launch_options()

    def _current_launch_config(self) -> lo.LaunchOptionsConfig:
        return lo.LaunchOptionsConfig(
            preset=str(self.cmb_preset.currentData() or "custom"),
            use_gamescope=self.chk_gamescope.isChecked(),
            width=self.spin_gs_w.value(),
            height=self.spin_gs_h.value(),
            refresh_hz=self.spin_gs_hz.value(),
            fullscreen=self.chk_gs_fs.isChecked(),
            adaptive_sync=self.chk_gs_vrr.isChecked(),
            hdr=self.chk_gs_hdr.isChecked(),
            force_grab_cursor=self.chk_gs_grab.isChecked(),
            use_gamemode=self.chk_gamemode.isChecked(),
            use_mangohud=self.chk_mangohud.isChecked(),
            use_game_performance=self.chk_game_perf.isChecked(),
            use_ntsync=self.chk_ntsync.isChecked(),
            max_fps=self.spin_max_fps.value(),
            hybrid_gpu=str(self.cmb_hybrid.currentData() or "none"),
            shader_cache_10gb=self.chk_shader10g.isChecked(),
        )

    def _refresh_launch_options(self) -> None:
        self.txt_launch_opts.setPlainText(lo.build_steam_launch_options(self._current_launch_config()))

    def _write_wrapper(self) -> None:
        try:
            out = lo.write_steam_launch_wrapper(self._current_launch_config())
        except Exception as exc:
            QMessageBox.critical(self, tr("Error"), str(exc))
            return
        QMessageBox.information(
            self,
            tr("Saved"),
            tr("Wrote launch wrapper:\n{out}\n\nSet Steam Launch Options to:\n\"{out}\" %command%", out=out),
        )

    # ── DXVK / INI callbacks ────────────────────────────────────────────────

    def _refresh_dxvk(self) -> None:
        try:
            fps = max(0, int(self.dxvk_fps.currentText().strip() or "120"))
        except ValueError:
            fps = 120
        try:
            lat = max(1, min(4, int(self.dxvk_lat.currentText().strip() or "1")))
        except ValueError:
            lat = 1
        self.dxvk_view.setPlainText(generate_dxvk_conf(fps, lat))

    def _write_dxvk(self) -> None:
        raw_dir = (self.win.cfg.game_data_dir or "").strip()
        if not raw_dir:
            QMessageBox.warning(self, tr("Missing Game Folder"), tr("Set your Fallout 76 Data folder in Settings first."))
            return
        try:
            fps = max(0, int(self.dxvk_fps.currentText().strip() or "120"))
        except ValueError:
            fps = 120
        try:
            lat = max(1, min(4, int(self.dxvk_lat.currentText().strip() or "1")))
        except ValueError:
            lat = 1
        try:
            out = write_dxvk_conf(Path(raw_dir), fps, lat)
        except Exception as exc:
            QMessageBox.critical(self, tr("Error"), str(exc))
            return
        QMessageBox.information(self, tr("Saved"), tr("Wrote {out}", out=out))

    def _apply_linux_qol(self) -> None:
        if not self.win._game_closed():
            return
        raw_ini = (self.win.cfg.ini_path or "").strip()
        if not raw_ini:
            QMessageBox.warning(self, tr("Missing INI File"), tr("Set your Fallout76Custom.ini path in Settings first."))
            return
        p = Path(raw_ini)
        try:
            _bak, chg = apply_ini_overrides(p, LINUX_QOL_INI_OVERRIDES, make_backup=True)
        except Exception as exc:
            emit_exception("Failed to apply Linux QoL INI overrides", exc)
            QMessageBox.critical(self, tr("Error"), str(exc))
            return
        if chg:
            self.win._note_tweaks_applied()
        self.win._refresh_ini_tweaks()
        QMessageBox.information(self, tr("Linux QoL Applied"), tr("Updated {chg} setting(s) in {name}.", chg=chg, name=p.name))

    def _copy_proton_path(self) -> None:
        raw_dir = (self.win.cfg.game_data_dir or "").strip()
        if not raw_dir:
            QMessageBox.information(self, tr("Proton INI Path"), tr("Set your Fallout 76 Data folder in Settings first."))
            return
        p = proton_ini_path_from_game_dir(Path(raw_dir), is_pts=self.win.cfg.game_edition == "pts")
        if p is None:
            QMessageBox.information(
                self,
                tr("Proton INI Path"),
                tr("Could not derive Proton compatdata path from:\n{path}", path=raw_dir),
            )
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(str(p))
        QMessageBox.information(self, tr("Proton INI Path"), tr("Copied:\n{p}", p=p))

    # ── Recommendations & Report ────────────────────────────────────────────

    def _on_rec_selected(self, cur: QTreeWidgetItem | None, _prev: QTreeWidgetItem | None) -> None:
        if cur is None:
            self._selected_rec = None
            return
        rec = cur.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(rec, lo.LinuxRecommendation):
            self._selected_rec = rec
            self.lbl_rec_reason.setText(f"{rec.title} — {rec.reason}")
            self.txt_rec_apply.setPlainText(rec.apply_cmd)

    def _copy_selected_rec(self, attr: str) -> None:
        if self._selected_rec is None:
            return
        self._copy_text(getattr(self._selected_rec, attr, ""))

    def _export_report(self) -> None:
        try:
            if self._snapshot is None:
                self._snapshot = lo.probe_linux_system(distro_override=str(self.cmb_distro.currentData() or "auto"))
            report_text = lo.format_linux_report(self._snapshot)
        except Exception as exc:
            emit_exception("Failed to build Linux optimizer report", exc)
            QMessageBox.critical(self, tr("Error"), str(exc))
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("Export Report"), "owlmanager76-linux-report.txt", "Text (*.txt)")
        if not path:
            return
        try:
            Path(path).write_text(report_text, encoding="utf-8")
            self.win._set_status(tr("Saved"), "ok")
        except OSError as exc:
            QMessageBox.critical(self, tr("Error"), str(exc))
