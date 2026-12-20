"""PyQt6 desktop UI for OwlManager76 v2.1.0.

Combines:
- Quick Configuration (#546) collapsible sidebar + Home dashboard (ADVANCED mode)
- Dramatic newcomer-friendly EASY mode (4-item sidebar, step-by-step Start, zero-jargon Get Mods / Game Look / Setup)
- Real column sorting across INI Tweaks, Browse Mods, and Downloader
- Ctrl+A + Delete key clearing on INI Tweaks (with backup & comment preservation)
- Distinctive CUSTOM (Gold) / PREFS (Cyan) target switcher & big indicative Save bar
- Profile icon templates + custom graphic import
- 150ms debounced search, QThread workers, dynamic QHeaderView, QSplitter, 5 QSS themes
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import sys
import threading
import uuid
import webbrowser
from pathlib import Path
from typing import Any, Callable

from PIL import Image
from PyQt6.QtCore import QEvent, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QImage,
    QKeySequence,
    QPixmap,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplashScreen,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .archive_extract import (
    BACKUP_MANIFEST_NAME,
    ArchivePlan,
    _atomic_copy,
    _unique_backup_stamp,
    inspect_mod_archive,
    install_mod_archive_detailed,
)
from .ba2_bridge import audit_ba2, extract_ba2, inspect_ba2, launch_ba2_studio, list_ba2_files
from .config import (
    EDITION_LABELS,
    AppConfig,
    GameProfile,
    default_ini_for_edition,
    default_launch_url,
    detect_edition_for_path,
    discover_installs,
    load_config,
    prefs_ini_for_custom,
    save_config,
)
from .ini_knowledge import INI_RULES, evaluate_ini_status, lookup_rule
from .live_preview import (
    PIPBOY_COLOR_PRESETS,
    SCENE_CHOICES,
    Fallout76LivePreviewWidget,
    VisualPreviewState,
    compute_pending_diff,
    compute_visual_metrics,
)
from .ini_manager import (
    BASIC_TWEAKS,
    apply_ini_overrides,
    find_unlisted_archives,
    get_ini_value,
    is_file_readonly,
    load_ini_document,
    parse_ini_sections,
    read_archive_list,
    remove_game_archives,
    remove_missing_archives,
    save_ini_document,
    set_file_readonly,
    write_archive_list,
)
from .linux_vulkan import (
    LINUX_QOL_INI_OVERRIDES,
    PROTON_LAUNCH_DECK,
    PROTON_LAUNCH_DESKTOP,
    SPLIT_LOCK_CMD,
    SPLIT_LOCK_REVERT,
    generate_dxvk_conf,
    proton_ini_path_from_game_dir,
    write_dxvk_conf,
)
from .logger import LOG_FILE, emit, emit_exception, set_ui_sink
from .nexus_api import (
    LOCAL_SORT_OPTIONS,
    SORT_OPTIONS,
    TIER_OPTIONS,
    BrowseResult,
    ModFileInfo,
    ModSummary,
    browse_mods,
    get_download_url,
    get_featured_mods,
    list_mod_files,
    parse_mod_input,
    stream_download,
    validate_user,
)
from .profile_icons import TEMPLATE_SPECS, import_custom_icon, load_profile_icon
from .easy_icons import category_icon_key, render_easy_icon, render_theme_swatch
from .paths import get_log_dir, get_update_backups_dir, open_path_cross_platform
from .qt_theme import build_qss
from .qt_workers import BackgroundRunner
from .theme import LABEL_TO_MODE, THEME_LABELS, THEME_MODES, ThemePalette, resolve_theme, status_colors, tier_colors
from .updater import (
    DEFAULT_UPDATE_ENDPOINTS,
    UpdateCheckResult,
    UpdateManifest,
    apply_update,
    check_for_updates,
    download_update,
    launch_detached_helper,
    list_backups,
    probe_update_endpoints,
    restart_application,
    rollback_from_backup,
)


class SortableTreeItem(QTreeWidgetItem):
    """QTreeWidgetItem supporting numeric/custom sort keys via Qt.UserRole."""

    def __lt__(self, other: QTreeWidgetItem) -> bool:
        tree = self.treeWidget()
        col = tree.sortColumn() if tree else 0
        lhs = self.data(col, Qt.ItemDataRole.UserRole)
        rhs = other.data(col, Qt.ItemDataRole.UserRole)
        if lhs is not None and rhs is not None:
            try:
                return lhs < rhs
            except TypeError:
                pass
        return self.text(col).lower() < other.text(col).lower()


def _pil_to_qpixmap(img: Image.Image) -> QPixmap:
    rgba = img.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    qimg = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(qimg.copy())


def _easy_qpix(name: str, size: int = 40) -> QPixmap:
    return _pil_to_qpixmap(render_easy_icon(name, size=size))


def _easy_qicon(name: str, size: int = 28) -> QIcon:
    return QIcon(_easy_qpix(name, size=size))


def _format_bytes(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


def _make_scroll(content: QWidget) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidget(content)
    return scroll


def _apply_dwm_dark(win: QWidget, is_dark: bool) -> None:
    if sys.platform != "win32":
        return
    try:
        hwnd = int(win.winId())
        val = ctypes.c_int(1 if is_dark else 0)
        res = ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
        if res != 0:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


def _resource_root() -> Path:
    """Return bundled PyInstaller _MEIPASS root when frozen, else repository root."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent.parent


def _app_root() -> Path:
    """Return writable install directory (executable parent when frozen, else repo root)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


class OwlManager76Window(QMainWindow):
    log_signal = pyqtSignal(str, str)

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self._app = app
        self.cfg: AppConfig = load_config()
        self.runner = BackgroundRunner()
        self.pal: ThemePalette = resolve_theme(self.cfg.theme)

        self._presets_dir = _resource_root() / "presets"
        self._nav_collapsed = False
        self._active_view = "home"
        self._active_lens = "all"
        self._tweaks_target = "custom"
        self._order_dirty = False
        self._load_order: list[str] = []
        self._cached_ini_sections: dict[str, dict[str, str]] = {}
        self._browse_raw_items: list[ModSummary] = []
        self._browse_items: dict[int, ModSummary] = {}
        self._checked_browse_ids: set[int] = set()
        self._checked_file_ids: set[int] = set()
        self._browse_offset = 0
        self._browse_total = 0
        self._categories_loaded = False
        self._current_mod: tuple[str, int] | None = None
        self._ba2_paths: list[Path] = []
        self._updating_checks = False
        self._latest_update: UpdateManifest | None = None
        self._update_cancel_event: threading.Event | None = None

        self.setWindowTitle(f"OwlManager76 v{__version__} — Fallout 76 Mod & BA2 Manager")
        self.resize(1280, 780)
        self.setMinimumSize(940, 620)
        ico = _resource_root() / "assets" / "owlmanager76.ico"
        if ico.is_file():
            self.setWindowIcon(QIcon(str(ico)))

        # Debounce timers (150ms) per PyQt6 standards
        self._ini_search_timer = QTimer(self)
        self._ini_search_timer.setSingleShot(True)
        self._ini_search_timer.timeout.connect(self._render_ini_tweaks_tree)

        self._order_filter_timer = QTimer(self)
        self._order_filter_timer.setSingleShot(True)
        self._order_filter_timer.timeout.connect(self._render_load_order_list)

        self._nexus_filter_timer = QTimer(self)
        self._nexus_filter_timer.setSingleShot(True)
        self._nexus_filter_timer.timeout.connect(self._apply_nexus_filter)

        self._build_ui()
        self._apply_theme(self.cfg.theme)
        self._apply_ui_mode(self.cfg.ui_mode or "advanced", save=False)
        self._wire_log_sink()
        self._refresh_profile_selectors()
        self._refresh_load_order()
        self._refresh_ini_tweaks()
        self._refresh_ba2_list()
        self._refresh_home_cards()
        self._run_browse(reset_page=True, fetch_categories=True)
        if not self.cfg.update_consent_asked:
            QTimer.singleShot(600, self._maybe_prompt_startup_update_consent)
        elif self.cfg.auto_check_updates:
            QTimer.singleShot(2500, lambda: self._check_for_updates(silent=True))

        emit("INFO", f"OwlManager76 v{__version__} (PyQt6) started | mode={self.cfg.ui_mode} | log={LOG_FILE}")

    # ── Logging & Status ────────────────────────────────────────────────────

    def _wire_log_sink(self) -> None:
        self.log_signal.connect(self._append_log_line)
        set_ui_sink(lambda lvl, line: self.log_signal.emit(lvl, line))

    def _append_log_line(self, level: str, line: str) -> None:
        if not hasattr(self, "log_view"):
            return
        sc = status_colors(self.pal)
        color = sc.get(level, self.pal.fg)
        safe = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.log_view.appendHtml(f'<span style="color:{color};">{safe}</span>')

    def _set_status(self, text: str, level: str = "info") -> None:
        self.status_lbl.setText(text)
        sc = status_colors(self.pal)
        dot_color = {"ok": sc["OK"], "busy": self.pal.accent, "warn": sc["WARN"], "error": sc["ERROR"]}.get(
            level, self.pal.fg_muted
        )
        self.status_dot.setStyleSheet(f"color: {dot_color}; font-size: 11pt;")

    def _run_bg(self, fn: Callable[..., Any], on_ok: Callable[[Any], None], label: str, with_progress: bool = False) -> None:
        self._set_status(label, "busy")
        self.setCursor(Qt.CursorShape.WaitCursor)
        emit("INFO", label)

        def _ok(res: Any) -> None:
            self.unsetCursor()
            self._set_status("Ready.", "ok")
            on_ok(res)

        def _err(exc: Exception) -> None:
            self.unsetCursor()
            emit_exception(label, exc)
            self._set_status(f"Error: {exc}", "error")
            QMessageBox.critical(self, "OwlManager76 Error", f"{exc}\n\nLog: {LOG_FILE}")

        on_prog = (lambda p, m: (self.dl_progress.setValue(p), self._set_status(m, "busy"))) if with_progress else None
        self.runner.start(fn, _ok, _err, on_progress=on_prog)

    def _edition_label(self, edition: str) -> str:
        return EDITION_LABELS.get((edition or "").lower(), "Steam")

    # ── Shell & Sidebar ─────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("centralRoot")
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Left collapsible sidebar (Quick Configuration #546 style)
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(220)
        sb_lay = QVBoxLayout(self.sidebar)
        sb_lay.setContentsMargins(0, 0, 0, 0)
        sb_lay.setSpacing(0)

        sb_top = QWidget()
        top_lay = QHBoxLayout(sb_top)
        top_lay.setContentsMargins(10, 10, 10, 10)
        self.btn_sb_toggle = QPushButton("☰")
        self.btn_sb_toggle.setObjectName("navBtn")
        self.btn_sb_toggle.setFixedWidth(36)
        self.btn_sb_toggle.setToolTip("Collapse / expand navigation rail")
        self.btn_sb_toggle.clicked.connect(self._toggle_sidebar)
        top_lay.addWidget(self.btn_sb_toggle)
        self.lbl_sb_brand = QLabel("OWLMANAGER76")
        self.lbl_sb_brand.setObjectName("sbBrand")
        top_lay.addWidget(self.lbl_sb_brand, 1)
        sb_lay.addWidget(sb_top)

        div = QFrame()
        div.setObjectName("sbDivider")
        div.setFixedHeight(2)
        sb_lay.addWidget(div)

        self._nav_defs = [
            ("home", "⌂", "HOME", "START", False, "WORKBENCH"),
            ("browse", "⌕", "BROWSE MODS", "GET MODS", False, "WORKBENCH"),
            ("nexus", "⬇", "DOWNLOADER", "DOWNLOADER", True, "WORKBENCH"),
            ("ini", "≡", "LOAD ORDER", "LOAD ORDER", True, "WORKBENCH"),
            ("tweaks", "⊞", "INI TWEAKS", "GAME LOOK", False, "WORKBENCH"),
            ("ba2", "◫", "BA2 STUDIO", "BA2 STUDIO", True, "TOOLS"),
            ("linux", "◈", "LINUX / VULKAN", "LINUX / VULKAN", True, "TOOLS"),
            ("settings", "⚙", "SETTINGS", "SETUP", False, "SYSTEM"),
            ("log", "▤", "ACTIVITY LOG", "ACTIVITY LOG", True, "SYSTEM"),
        ]
        self._nav_btns: dict[str, tuple[QPushButton, str, str, str, bool]] = {}
        self._sb_group_labels: list[QLabel] = []
        last_group = ""
        for key, icon, adv_label, easy_label, adv_only, group in self._nav_defs:
            if group != last_group:
                gl = QLabel(group)
                gl.setObjectName("sbGroupLabel")
                sb_lay.addWidget(gl)
                self._sb_group_labels.append(gl)
                last_group = group
            btn = QPushButton(f"  {icon}   {adv_label}")
            btn.setObjectName("navBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, k=key: self._select_view(k))
            btn.setToolTip(adv_label.title())
            sb_lay.addWidget(btn)
            self._nav_btns[key] = (btn, icon, adv_label, easy_label, adv_only)

        sb_lay.addStretch(1)

        self.sb_footer = QWidget()
        f_lay = QVBoxLayout(self.sb_footer)
        f_lay.setContentsMargins(10, 10, 10, 12)
        f_lay.setSpacing(6)
        self.lbl_sb_ver = QLabel(f"v{__version__}  •  PYQT6 / QC2")
        self.lbl_sb_ver.setObjectName("mutedLabel")
        f_lay.addWidget(self.lbl_sb_ver)

        prof_row = QHBoxLayout()
        prof_row.setSpacing(8)
        self.sb_prof_icon = QLabel()
        self.sb_prof_icon.setFixedSize(36, 36)
        self.sb_prof_icon.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sb_prof_icon.setToolTip("Active profile icon (change in Settings)")
        prof_row.addWidget(self.sb_prof_icon)
        self.sb_profile_combo = QComboBox()
        self.sb_profile_combo.currentIndexChanged.connect(self._on_profile_combo_changed)
        prof_row.addWidget(self.sb_profile_combo, 1)
        f_lay.addLayout(prof_row)

        self.btn_launch = QPushButton("▶  LAUNCH GAME")
        self.btn_launch.setObjectName("btnAccent")
        self.btn_launch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_launch.setToolTip("Launch active Fallout 76 profile")
        self.btn_launch.clicked.connect(self._launch_active_game)
        f_lay.addWidget(self.btn_launch)
        sb_lay.addWidget(self.sb_footer)

        outer.addWidget(self.sidebar)

        # Right side: Header + Stripe + Stacked Views + Status Bar
        right = QWidget()
        r_lay = QVBoxLayout(right)
        r_lay.setContentsMargins(0, 0, 0, 0)
        r_lay.setSpacing(0)

        hdr = QFrame()
        hdr.setObjectName("headerBar")
        h_lay = QHBoxLayout(hdr)
        h_lay.setContentsMargins(16, 10, 16, 10)
        h_left = QVBoxLayout()
        h_left.setSpacing(1)
        t_row = QHBoxLayout()
        t_row.setSpacing(8)
        lbl_title = QLabel("OWLMANAGER76")
        lbl_title.setObjectName("brandTitle")
        t_row.addWidget(lbl_title)
        lbl_ver = QLabel(f"v{__version__}")
        lbl_ver.setObjectName("pillMuted")
        t_row.addWidget(lbl_ver)
        self.lbl_mode_badge = QLabel("● ADVANCED")
        self.lbl_mode_badge.setObjectName("modeBadgeAdv")
        t_row.addWidget(self.lbl_mode_badge)
        t_row.addStretch(1)
        h_left.addLayout(t_row)
        self.hdr_subtitle = QLabel("Full Workbench — Power-user INI table, BA2 Studio, Linux/Vulkan & Log")
        self.hdr_subtitle.setObjectName("mutedLabel")
        h_left.addWidget(self.hdr_subtitle)
        h_lay.addLayout(h_left, 1)

        # Easy / Advanced segmented switch
        self.btn_mode_easy = QPushButton("EASY")
        self.btn_mode_easy.setToolTip("Simplified graphical sliders, toggles, and presets")
        self.btn_mode_easy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mode_easy.clicked.connect(lambda: self._apply_ui_mode("easy"))
        h_lay.addWidget(self.btn_mode_easy)

        self.btn_mode_adv = QPushButton("ADVANCED")
        self.btn_mode_adv.setToolTip("Full workbench: A–Z INI table, BA2 Studio, Linux/Vulkan, Activity Log")
        self.btn_mode_adv.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mode_adv.clicked.connect(lambda: self._apply_ui_mode("advanced"))
        h_lay.addWidget(self.btn_mode_adv)

        h_lay.addSpacing(10)
        self.hdr_prof_icon = QLabel()
        self.hdr_prof_icon.setFixedSize(36, 36)
        h_lay.addWidget(self.hdr_prof_icon)
        self.pill_mods = QLabel("0 BA2s")
        self.pill_mods.setObjectName("pillMuted")
        h_lay.addWidget(self.pill_mods)
        self.pill_ed = QLabel("Steam")
        self.pill_ed.setObjectName("pillAccent")
        h_lay.addWidget(self.pill_ed)
        self.btn_update_pill = QPushButton("↑ Update")
        self.btn_update_pill.setObjectName("btnEasyPrimary")
        self.btn_update_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update_pill.setVisible(False)
        self.btn_update_pill.clicked.connect(lambda: self._show_update_dialog(self._latest_update) if self._latest_update else None)
        h_lay.addWidget(self.btn_update_pill)
        r_lay.addWidget(hdr)

        stripe = QFrame()
        stripe.setObjectName("headerStripe")
        stripe.setFixedHeight(2)
        r_lay.addWidget(stripe)

        self.update_banner = QFrame()
        self.update_banner.setObjectName("updateBanner")
        self.update_banner.setVisible(False)
        ub_lay = QHBoxLayout(self.update_banner)
        ub_lay.setContentsMargins(12, 6, 12, 6)
        ub_lay.setSpacing(8)
        self.lbl_update_banner = QLabel("")
        self.lbl_update_banner.setObjectName("updateBannerLabel")
        self.lbl_update_banner.setWordWrap(True)
        ub_lay.addWidget(self.lbl_update_banner)
        ub_lay.addStretch(1)
        self.btn_banner_view = QPushButton("View & Update")
        self.btn_banner_view.setObjectName("btnEasyPrimary")
        self.btn_banner_view.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_banner_view.clicked.connect(
            lambda: self._show_update_dialog(self._latest_update) if self._latest_update else None
        )
        ub_lay.addWidget(self.btn_banner_view)
        self.btn_banner_later = QPushButton("Remind Later")
        self.btn_banner_later.clicked.connect(lambda: self.update_banner.setVisible(False))
        ub_lay.addWidget(self.btn_banner_later)
        self.btn_banner_skip = QPushButton("Skip Version")
        self.btn_banner_skip.clicked.connect(self._skip_latest_update)
        ub_lay.addWidget(self.btn_banner_skip)
        r_lay.addWidget(self.update_banner)

        self.stack = QStackedWidget()
        r_lay.addWidget(self.stack, 1)

        self._views: dict[str, QWidget] = {}
        self._build_home_view()
        self._build_browse_view()
        self._build_nexus_view()
        self._build_load_order_view()
        self._build_ini_tweaks_view()
        self._build_ba2_view()
        self._build_linux_view()
        self._build_settings_view()
        self._build_log_view()

        # Bottom Status Bar
        st_bar = QFrame()
        st_bar.setObjectName("statusBarFrame")
        st_lay = QHBoxLayout(st_bar)
        st_lay.setContentsMargins(12, 5, 12, 5)
        self.status_dot = QLabel("●")
        st_lay.addWidget(self.status_dot)
        self.status_lbl = QLabel("Ready.")
        st_lay.addWidget(self.status_lbl, 1)
        st_lay.addWidget(QLabel("Theme:"))
        self.theme_combo = QComboBox()
        self.theme_combo.addItems([THEME_LABELS[m] for m in THEME_MODES])
        self.theme_combo.setCurrentText(THEME_LABELS.get((self.cfg.theme or "system").lower(), "System"))
        self.theme_combo.currentTextChanged.connect(self._on_theme_changed)
        st_lay.addWidget(self.theme_combo)
        r_lay.addWidget(st_bar)

        outer.addWidget(right, 1)
        self._select_view("home")

    def _section_header(self, lay: QVBoxLayout, title: str, subtitle: str) -> tuple[QLabel, QLabel]:
        row = QHBoxLayout()
        t = QLabel(title)
        t.setObjectName("sectionTitle")
        row.addWidget(t)
        s = QLabel(f"   {subtitle}")
        s.setObjectName("mutedLabel")
        row.addWidget(s)
        row.addStretch(1)
        lay.addLayout(row)
        rule = QFrame()
        rule.setObjectName("sectionRule")
        rule.setFixedHeight(2)
        lay.addWidget(rule)
        return t, s

    def _is_easy(self) -> bool:
        return (self.cfg.ui_mode or "advanced").lower() == "easy"

    def _refresh_nav_styles(self) -> None:
        is_easy = self._is_easy()
        easy_icon_map = {"home": "home", "browse": "mods", "tweaks": "look", "settings": "setup"}
        for k, (btn, icon, adv_label, easy_label, _adv) in self._nav_btns.items():
            label = easy_label if is_easy else adv_label
            if is_easy:
                btn.setIcon(_easy_qicon(easy_icon_map.get(k, "mods"), size=26))
                btn.setIconSize(QSize(26, 26))
                btn.setText("" if self._nav_collapsed else f"  {label}")
                btn.setObjectName(f"navBtnEasyActive_{k}" if k == self._active_view else "navBtnEasy")
            else:
                btn.setIcon(QIcon())
                btn.setText(f" {icon}" if self._nav_collapsed else f"  {icon}   {label}")
                btn.setObjectName("navBtnActive" if k == self._active_view else "navBtn")
            btn.setToolTip(label.title())
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _toggle_sidebar(self) -> None:
        self._nav_collapsed = not self._nav_collapsed
        self.sidebar.setFixedWidth(58 if self._nav_collapsed else 220)
        self.lbl_sb_brand.setVisible(not self._nav_collapsed)
        self.sb_footer.setVisible(not self._nav_collapsed)
        for gl in getattr(self, "_sb_group_labels", []):
            gl.setVisible(not self._nav_collapsed and not self._is_easy())
        self._refresh_nav_styles()

    def _select_view(self, key: str) -> None:
        if key not in self._views:
            return
        self._active_view = key
        self.stack.setCurrentWidget(self._views[key])
        self._refresh_nav_styles()
        if key == "home":
            self._refresh_home_cards()
        elif key == "settings":
            self._refresh_backups_view()

    def _update_mods_pill(self) -> None:
        if not hasattr(self, "pill_mods"):
            return
        data_dir = Path(self.cfg.game_data_dir)
        present = {p.name.lower() for p in list_ba2_files(data_dir)} if data_dir.is_dir() else set()
        missing = sum(1 for x in self._load_order if present and x.lower() not in present)
        if self._is_easy():
            cnt = len(self._load_order)
            self.pill_mods.setText(f"{cnt} Mod" + ("" if cnt == 1 else "s"))
            self.pill_mods.setToolTip(f"{cnt} enabled mod archive(s)" + (f" ({missing} missing from Data/)" if missing else ""))
        else:
            self.pill_mods.setText(f"{len(self._load_order)} BA2s" + (f" ({missing}!)" if missing else ""))
            self.pill_mods.setToolTip("Active sResourceIndexFileList archives in Custom INI")

    def _update_browse_dl_btn(self) -> None:
        cnt = len(self._checked_browse_ids)
        if hasattr(self, "btn_dl_checked_browse"):
            verb = "Install Checked" if self._is_easy() else "Download Checked"
            self.btn_dl_checked_browse.setText(f"{verb} ({cnt})")
        if hasattr(self, "easy_btn_install"):
            self.easy_btn_install.setText(f"  Install Selected ({cnt})" if cnt else "  Install Selected")
            self.easy_btn_install.setEnabled(cnt > 0)

    def _apply_ui_mode(self, mode: str, save: bool = True) -> None:
        m = "easy" if (mode or "").lower() == "easy" else "advanced"
        self.cfg.ui_mode = m
        is_easy = m == "easy"

        # Header mode buttons, badge & subtitle
        self.btn_mode_easy.setObjectName("modeBtnEasyActive" if is_easy else "modeBtnInactive")
        self.btn_mode_adv.setObjectName("modeBtnActive" if not is_easy else "modeBtnInactive")
        for b in (self.btn_mode_easy, self.btn_mode_adv):
            b.style().unpolish(b)
            b.style().polish(b)

        if hasattr(self, "lbl_mode_badge"):
            self.lbl_mode_badge.setText("● EASY MODE" if is_easy else "● ADVANCED")
            self.lbl_mode_badge.setObjectName("modeBadgeEasy" if is_easy else "modeBadgeAdv")
            self.lbl_mode_badge.style().unpolish(self.lbl_mode_badge)
            self.lbl_mode_badge.style().polish(self.lbl_mode_badge)
        if hasattr(self, "hdr_subtitle"):
            self.hdr_subtitle.setText(
                "Guided View — Simple, safe controls for newcomers"
                if is_easy
                else "Full Workbench — Power-user INI table, BA2 Studio, Linux/Vulkan & Log"
            )

        # Sidebar: 4 big friendly items in Easy vs grouped industrial rail in Advanced
        for gl in getattr(self, "_sb_group_labels", []):
            gl.setVisible(not is_easy and not self._nav_collapsed)
        for key, (btn, _i, _al, _el, adv_only) in self._nav_btns.items():
            btn.setVisible(not (is_easy and adv_only))
        if hasattr(self, "lbl_sb_ver"):
            self.lbl_sb_ver.setVisible(not is_easy)
        if hasattr(self, "btn_launch"):
            if is_easy:
                self.btn_launch.setIcon(_easy_qicon("play", size=22))
                self.btn_launch.setIconSize(QSize(22, 22))
                self.btn_launch.setText("  PLAY GAME")
                self.btn_launch.setObjectName("btnLaunchEasy")
            else:
                self.btn_launch.setIcon(QIcon())
                self.btn_launch.setText("▶  LAUNCH GAME")
                self.btn_launch.setObjectName("btnAccent")
            self.btn_launch.style().unpolish(self.btn_launch)
            self.btn_launch.style().polish(self.btn_launch)

        if is_easy and self._active_view in ("nexus", "ini", "ba2", "linux", "log"):
            self._select_view("home")
        else:
            self._refresh_nav_styles()

        # HOME / START stack
        if hasattr(self, "home_mode_stack"):
            self.home_mode_stack.setCurrentIndex(0 if is_easy else 1)

        # BROWSE / GET MODS stack & visual cards
        if hasattr(self, "browse_mode_stack"):
            self.browse_mode_stack.setCurrentIndex(0 if is_easy else 1)
            if is_easy:
                self._render_easy_mod_cards()
        if hasattr(self, "_browse_title_lbl"):
            self._browse_title_lbl.setText("GET MODS" if is_easy else "DISCOVER MODS")
            self._browse_sub_lbl.setText(
                "   Pick popular, up-to-date mods, tick the boxes, and click Install Checked"
                if is_easy
                else "   Live Nexus GraphQL v2 • Sortable columns • Velocity & Ratio lenses • Batch checkboxes"
            )
        if hasattr(self, "browse_adv_bar"):
            self.browse_adv_bar.setVisible(not is_easy)
        if hasattr(self, "browse_author"):
            self.browse_author.setVisible(not is_easy)
        if hasattr(self, "browse_sort"):
            self.browse_sort.setVisible(not is_easy)
        if hasattr(self, "browse_lens_bar"):
            self.browse_lens_bar.setVisible(not is_easy)
        if hasattr(self, "btn_browse_open"):
            self.btn_browse_open.setVisible(not is_easy)
        if hasattr(self, "btn_browse_load"):
            self.btn_browse_load.setVisible(not is_easy)
        if hasattr(self, "browse_tree"):
            # Hide technical columns (ID, Standing, Author, End/Mo, End%, Updated) in Easy mode
            for col in (1, 2, 5, 7, 8, 9):
                self.browse_tree.setColumnHidden(col, is_easy)
        if hasattr(self, "easy_btn_install"):
            self.easy_btn_install.setVisible(is_easy)
        if hasattr(self, "btn_dl_checked_browse"):
            self.btn_dl_checked_browse.setVisible(not is_easy)
        if hasattr(self, "browse_summary") and not self._selected_browse_mod():
            self.browse_summary.setText(
                "Tick the checkbox next to any mod you want, then click Install Checked."
                if is_easy
                else "Select a mod to inspect its summary. Double-click to open files in Downloader."
            )
        self._update_browse_dl_btn()

        # INI TWEAKS / GAME LOOK simplification
        if hasattr(self, "_tweaks_title_lbl"):
            self._tweaks_title_lbl.setText("GAME LOOK & FEEL" if is_easy else "INI TWEAKS & PRESETS")
            self._tweaks_sub_lbl.setText(
                "   Safe sliders, one-click presets & simple toggles — automatic backups enabled"
                if is_easy
                else "   CUSTOM / PREFS switcher • Column sorting • Ctrl+A & Delete clearing • Easy / Advanced"
            )
        if hasattr(self, "tweaks_target_bar"):
            self.tweaks_target_bar.setVisible(not is_easy)
        if is_easy and self._tweaks_target != "custom":
            self._tweaks_target = "custom"
            self._refresh_ini_tweaks()
        if hasattr(self, "tweaks_mode_stack"):
            self.tweaks_mode_stack.setCurrentIndex(0 if is_easy else 1)
            if is_easy:
                self._sync_easy_tweaks_from_ini()

        # SETTINGS / SETUP stack
        if hasattr(self, "settings_mode_stack"):
            self.settings_mode_stack.setCurrentIndex(0 if is_easy else 1)

        self._update_mods_pill()
        self._refresh_home_cards()

        if save:
            save_config(self.cfg)
            self._set_status(
                "Easy Mode active — simplified guided view." if is_easy else "Advanced Mode active — full workbench.",
                "ok",
            )

    def _apply_theme(self, mode: str) -> None:
        qss, pal = build_qss(mode)
        self.pal = pal
        self._app.setStyleSheet(qss)
        _apply_dwm_dark(self, pal.is_dark)
        self._refresh_profile_icons()
        self._color_ini_tree()
        self._refresh_target_ini_badges()
        self._update_order_save_bar()
        self._set_status("Ready.", "ok")

    def _on_theme_changed(self, raw_label: str) -> None:
        chosen = LABEL_TO_MODE.get(raw_label.strip(), raw_label.strip().lower())
        if chosen not in THEME_MODES:
            chosen = "system"
        self.cfg.theme = chosen
        save_config(self.cfg)
        self._apply_theme(chosen)
        if hasattr(self, "settings_theme_combo") and self.settings_theme_combo.currentText() != THEME_LABELS[chosen]:
            self.settings_theme_combo.blockSignals(True)
            self.settings_theme_combo.setCurrentText(THEME_LABELS[chosen])
            self.settings_theme_combo.blockSignals(False)
        if self.theme_combo.currentText() != THEME_LABELS[chosen]:
            self.theme_combo.blockSignals(True)
            self.theme_combo.setCurrentText(THEME_LABELS[chosen])
            self.theme_combo.blockSignals(False)
        if hasattr(self, "easy_theme_combo") and self.easy_theme_combo.currentText() != THEME_LABELS[chosen]:
            self.easy_theme_combo.blockSignals(True)
            self.easy_theme_combo.setCurrentText(THEME_LABELS[chosen])
            self.easy_theme_combo.blockSignals(False)
        self._refresh_easy_theme_swatches()

    # ── View: HOME / START (EASY step-by-step vs ADVANCED dashboard) ────────

    def _build_home_view(self) -> None:
        self.home_mode_stack = QStackedWidget()

        # Index 0: EASY newcomer Start view (plain, simple, icon-driven)
        easy_page = QWidget()
        elay = QVBoxLayout(easy_page)
        elay.setContentsMargins(24, 22, 24, 22)
        elay.setSpacing(18)

        hero = QFrame()
        hero.setObjectName("easyHeroCard")
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(22, 20, 22, 20)
        hl.setSpacing(18)
        self.easy_home_icon = QLabel()
        self.easy_home_icon.setFixedSize(64, 64)
        hl.addWidget(self.easy_home_icon)
        ht = QVBoxLayout()
        ht.setSpacing(4)
        hero_title = QLabel("Ready to Play Fallout 76")
        hero_title.setObjectName("easyHeroTitle")
        ht.addWidget(hero_title)
        self.easy_home_status = QLabel("Checking your game...")
        self.easy_home_status.setObjectName("easyHeroSub")
        self.easy_home_status.setWordWrap(True)
        ht.addWidget(self.easy_home_status)
        hl.addLayout(ht, 1)
        b_play = QPushButton("  Play Now")
        b_play.setIcon(_easy_qicon("play", size=22))
        b_play.setIconSize(QSize(22, 22))
        b_play.setObjectName("btnEasyPlay")
        b_play.setCursor(Qt.CursorShape.PointingHandCursor)
        b_play.clicked.connect(self._launch_active_game)
        hl.addWidget(b_play)
        elay.addWidget(hero)

        # Live Readiness Status Strip (Game, Profile, Mods, Backups)
        ready_strip = QFrame()
        ready_strip.setObjectName("easyReadinessStrip")
        rsl = QHBoxLayout(ready_strip)
        rsl.setContentsMargins(14, 10, 14, 10)
        rsl.setSpacing(10)
        rs_lbl = QLabel("READINESS")
        rs_lbl.setObjectName("cardHeading")
        rsl.addWidget(rs_lbl)
        self.easy_chip_game = QLabel("Game: Checking...")
        self.easy_chip_game.setObjectName("easyStatusChipWarn")
        rsl.addWidget(self.easy_chip_game)
        self.easy_chip_prof = QLabel("Profile: —")
        self.easy_chip_prof.setObjectName("easyStatusChipOk")
        rsl.addWidget(self.easy_chip_prof)
        self.easy_chip_mods = QLabel("Mods: 0")
        self.easy_chip_mods.setObjectName("easyStatusChipOk")
        rsl.addWidget(self.easy_chip_mods)
        self.easy_chip_bak = QLabel("✓ Auto-Backups")
        self.easy_chip_bak.setObjectName("easyStatusChipOk")
        rsl.addWidget(self.easy_chip_bak)
        rsl.addStretch(1)
        elay.addWidget(ready_strip)

        steps_grid = QGridLayout()
        steps_grid.setSpacing(16)
        step_defs = [
            ("mods", "Pick Mods", "Tap cards to add popular mods.", "Get Mods →", "easyStepCard_mods", "btnEasyBlue", lambda: self._select_view("browse")),
            ("look", "Game Look", "Simple presets, sliders & switches.", "Customize →", "easyStepCard_look", "btnEasyAmber", lambda: self._select_view("tweaks")),
            ("setup", "Setup", "Game folder, colors & your icon.", "Open Setup →", "easyStepCard_setup", "btnEasyViolet", lambda: self._select_view("settings")),
        ]
        for col, (ico_name, title, desc, btn_lbl, card_obj, btn_obj, fn) in enumerate(step_defs):
            card = QFrame()
            card.setObjectName(card_obj)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(20, 22, 20, 20)
            cl.setSpacing(10)
            ico_lbl = QLabel()
            ico_lbl.setPixmap(_easy_qpix(ico_name, size=60))
            ico_lbl.setFixedSize(60, 60)
            cl.addWidget(ico_lbl, alignment=Qt.AlignmentFlag.AlignHCenter)
            tl = QLabel(title)
            tl.setObjectName("easyStepTitle")
            tl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cl.addWidget(tl)
            dl = QLabel(desc)
            dl.setObjectName("mutedLabel")
            dl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            dl.setWordWrap(True)
            cl.addWidget(dl, 1)
            btn = QPushButton(btn_lbl)
            btn.setObjectName(btn_obj)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(fn)
            cl.addWidget(btn)
            steps_grid.addWidget(card, 0, col)
        elay.addLayout(steps_grid)

        cta = QFrame()
        cta.setObjectName("easyCtaBanner")
        cl = QHBoxLayout(cta)
        cl.setContentsMargins(18, 12, 18, 12)
        cta_ico = QLabel()
        cta_ico.setPixmap(_easy_qpix("gear", size=28))
        cta_ico.setFixedSize(28, 28)
        cl.addWidget(cta_ico)
        cta_txt = QLabel("Need full power-user tools?")
        cta_txt.setObjectName("mutedLabel")
        cl.addWidget(cta_txt, 1)
        b_sw = QPushButton("Advanced Mode →")
        b_sw.setCursor(Qt.CursorShape.PointingHandCursor)
        b_sw.clicked.connect(lambda: self._apply_ui_mode("advanced"))
        cl.addWidget(b_sw)
        elay.addWidget(cta)
        elay.addStretch(1)
        self.home_mode_stack.addWidget(_make_scroll(easy_page))

        # Index 1: ADVANCED QC2 industrial dashboard
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)
        self._section_header(lay, "WELCOME TO OWLMANAGER76", "Quick Configuration (#546) shell • Live profile & INI health")

        grid = QGridLayout()
        grid.setSpacing(12)
        self.home_prof_val = QLabel("—")
        self.home_prof_sub = QLabel("—")
        self.home_mods_val = QLabel("—")
        self.home_mods_sub = QLabel("—")
        self.home_ini_val = QLabel("—")
        self.home_ini_sub = QLabel("—")
        self.home_ba2_val = QLabel("—")
        self.home_ba2_sub = QLabel("—")

        cards = [
            (0, 0, "ACTIVE PROFILE", self.home_prof_val, self.home_prof_sub),
            (0, 1, "LOAD ORDER HEALTH", self.home_mods_val, self.home_mods_sub),
            (1, 0, "INI HEALTH AUDIT", self.home_ini_val, self.home_ini_sub),
            (1, 1, "DATA ARCHIVES", self.home_ba2_val, self.home_ba2_sub),
        ]
        for idx_k, (r, c, head, v_lbl, s_lbl) in enumerate(cards):
            card = QFrame()
            card.setObjectName(f"advKpiCard_{idx_k}")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(16, 14, 16, 14)
            hl = QLabel(head)
            hl.setObjectName("cardHeading")
            v_lbl.setObjectName("cardValue")
            s_lbl.setObjectName("mutedLabel")
            s_lbl.setWordWrap(True)
            cl.addWidget(hl)
            cl.addWidget(v_lbl)
            cl.addWidget(s_lbl)
            grid.addWidget(card, r, c)
        lay.addLayout(grid)

        qa = QGroupBox("Quick Actions")
        q_lay = QHBoxLayout(qa)
        for text, accent, fn in (
            ("★  Browse Rising Stars", True, lambda: (self._select_view("browse"), self._apply_lens("rising"))),
            ("⊞  INI Tweaks", False, lambda: self._select_view("tweaks")),
            ("≡  Load Order", False, lambda: self._select_view("ini")),
            ("⬇  Nexus Downloader", False, lambda: self._select_view("nexus")),
            ("⚙  Switch Mode / Settings", False, lambda: self._select_view("settings")),
        ):
            b = QPushButton(text)
            if accent:
                b.setObjectName("btnAccent")
            b.clicked.connect(fn)
            q_lay.addWidget(b)
        q_lay.addStretch(1)
        lay.addWidget(qa)
        lay.addStretch(1)
        self.home_mode_stack.addWidget(_make_scroll(page))

        self._views["home"] = self.home_mode_stack
        self.stack.addWidget(self.home_mode_stack)

    def _refresh_home_cards(self) -> None:
        if not hasattr(self, "home_prof_val"):
            return
        prof = self.cfg.active_profile()
        ed_lbl = self._edition_label(self.cfg.game_edition)
        data_dir = Path(self.cfg.game_data_dir)
        has_esm = (data_dir / "SeventySix.esm").is_file()
        self.home_prof_val.setText(prof.name if prof else ed_lbl)
        self.home_prof_sub.setText(f"{ed_lbl}  •  SeventySix.esm: {'Found' if has_esm else 'Missing'}\n{data_dir}")

        present = {p.name.lower() for p in list_ba2_files(data_dir)} if data_dir.is_dir() else set()
        missing = sum(1 for x in self._load_order if present and x.lower() not in present)
        self.home_mods_val.setText(f"{len(self._load_order)} Active BA2s")
        self.home_mods_sub.setText(f"{missing} missing from Data/" if missing else "All enabled archives present in Data/")

        counts = {"OPTIMAL": 0, "WARN": 0, "RISK": 0, "DEFAULT": 0}
        for sec, kv in self._cached_ini_sections.items():
            for k, v in kv.items():
                st, _, _ = evaluate_ini_status(sec, k, v)
                if st in counts:
                    counts[st] += 1
        self.home_ini_val.setText(f"{counts['OPTIMAL']} Optimal")
        self.home_ini_sub.setText(f"WARN: {counts['WARN']}  •  RISK: {counts['RISK']}  •  DEFAULT: {counts['DEFAULT']}  ({len(INI_RULES)} rules)")
        self.home_ba2_val.setText(f"{len(present)} Files in Data/")
        self.home_ba2_sub.setText(f"INI: {Path(self.cfg.ini_path).name}")

        if hasattr(self, "easy_home_status"):
            cnt = len(self._load_order)
            game_ok = f"Game ready on {ed_lbl}" if has_esm else f"Game folder needs setup ({ed_lbl})"
            mod_txt = "No mods installed yet" if cnt == 0 else f"{cnt} mod" + ("" if cnt == 1 else "s") + " enabled"
            self.easy_home_status.setText(f"{game_ok}  •  {mod_txt}  •  Automatic backups ON")
        if hasattr(self, "easy_chip_game"):
            self.easy_chip_game.setText("✓ Game Ready" if has_esm else "! Set Game Folder")
            self.easy_chip_game.setObjectName("easyStatusChipOk" if has_esm else "easyStatusChipWarn")
            self.easy_chip_game.style().unpolish(self.easy_chip_game)
            self.easy_chip_game.style().polish(self.easy_chip_game)
        if hasattr(self, "easy_chip_prof"):
            p_name = prof.name if prof else ed_lbl
            self.easy_chip_prof.setText(f"● {p_name}")
        if hasattr(self, "easy_chip_mods"):
            cnt = len(self._load_order)
            self.easy_chip_mods.setText(f"{cnt} Mod" + ("" if cnt == 1 else "s"))

    # ── View: BROWSE MODS ───────────────────────────────────────────────────

    def _build_browse_view(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        self._browse_title_lbl, self._browse_sub_lbl = self._section_header(
            lay, "DISCOVER MODS", "Live Nexus GraphQL v2 • Sortable columns • Velocity & Ratio lenses • Batch checkboxes"
        )

        row1 = QHBoxLayout()
        self.browse_query = QLineEdit()
        self.browse_query.setPlaceholderText("Search mod name (e.g. map, fishing, HUD)...")
        self.browse_query.returnPressed.connect(lambda: self._run_browse(reset_page=True))
        row1.addWidget(self.browse_query, 1)

        self.browse_author = QLineEdit()
        self.browse_author.setPlaceholderText("Author / uploader...")
        self.browse_author.setFixedWidth(150)
        self.browse_author.returnPressed.connect(lambda: self._run_browse(reset_page=True))
        row1.addWidget(self.browse_author)

        self.browse_cat = QComboBox()
        self.browse_cat.addItem("All Categories")
        self.browse_cat.addItem("★ Featured")
        self.browse_cat.setMinimumWidth(190)
        self.browse_cat.currentIndexChanged.connect(lambda _i: self._run_browse(reset_page=True))
        row1.addWidget(self.browse_cat)

        self.browse_sort = QComboBox()
        self.browse_sort.addItems(list(SORT_OPTIONS.keys()) + list(LOCAL_SORT_OPTIONS))
        self.browse_sort.currentTextChanged.connect(self._on_browse_sort_changed)
        row1.addWidget(self.browse_sort)

        btn_search = QPushButton("Search")
        btn_search.setObjectName("btnAccent")
        btn_search.clicked.connect(lambda: self._run_browse(reset_page=True))
        row1.addWidget(btn_search)
        lay.addLayout(row1)

        # Advanced filters bar (hidden in Easy mode)
        self.browse_adv_bar = QWidget()
        adv = QHBoxLayout(self.browse_adv_bar)
        adv.setContentsMargins(0, 0, 0, 0)
        self.chk_desc = QCheckBox("In desc")
        adv.addWidget(self.chk_desc)
        adv.addWidget(QLabel("Min End:"))
        self.browse_min_end = QLineEdit("0")
        self.browse_min_end.setFixedWidth(60)
        adv.addWidget(self.browse_min_end)
        adv.addWidget(QLabel("Updated:"))
        self.browse_updated = QComboBox()
        self.browse_updated.addItems(["Any time", "Last 7 days", "Last 30 days", "Last 90 days", "Last year"])
        self.browse_updated.currentIndexChanged.connect(lambda _i: self._run_browse(reset_page=True))
        adv.addWidget(self.browse_updated)
        adv.addWidget(QLabel("Tier:"))
        self.browse_tier = QComboBox()
        self.browse_tier.addItems(list(TIER_OPTIONS))
        self.browse_tier.currentTextChanged.connect(lambda _t: self._render_browse_rows())
        adv.addWidget(self.browse_tier)
        self.chk_hide_adult = QCheckBox("Hide Adult")
        self.chk_hide_adult.setChecked(True)
        self.chk_hide_adult.stateChanged.connect(lambda: self._run_browse(reset_page=True))
        adv.addWidget(self.chk_hide_adult)
        self.chk_hide_obs = QCheckBox("Hide Obsolete / 2y+")
        self.chk_hide_obs.setChecked(True)
        self.chk_hide_obs.stateChanged.connect(lambda: self._run_browse(reset_page=True))
        adv.addWidget(self.chk_hide_obs)
        adv.addStretch(1)
        lay.addWidget(self.browse_adv_bar)

        # Lens row (hidden in Easy mode)
        self.browse_lens_bar = QWidget()
        lens_row = QHBoxLayout(self.browse_lens_bar)
        lens_row.setContentsMargins(0, 0, 0, 0)
        lens_row.addWidget(QLabel("Lens:"))
        self._lens_btns: dict[str, QPushButton] = {}
        for k, lbl in (("all", "All"), ("featured", "★ Featured"), ("rising", "Rising Stars"), ("gems", "Hidden Gems"), ("active_giants", "Active Giants"), ("classics", "Classics")):
            b = QPushButton(lbl)
            b.setObjectName("lensBtnActive" if k == self._active_lens else "lensBtn")
            b.clicked.connect(lambda _c=False, lk=k: self._apply_lens(lk))
            lens_row.addWidget(b)
            self._lens_btns[k] = b
        lens_row.addStretch(1)
        btn_all = QPushButton("Check All")
        btn_all.clicked.connect(self._check_all_browse)
        lens_row.addWidget(btn_all)
        btn_clr = QPushButton("Clear Checks")
        btn_clr.clicked.connect(self._clear_browse_checks)
        lens_row.addWidget(btn_clr)
        lay.addWidget(self.browse_lens_bar)

        self.browse_mode_stack = QStackedWidget()
        lay.addWidget(self.browse_mode_stack, 1)

        # Index 0: EASY plain visual 2-column Mod Cards grid (+ quick category pills)
        easy_mods_outer = QWidget()
        emo_lay = QVBoxLayout(easy_mods_outer)
        emo_lay.setContentsMargins(0, 2, 0, 0)
        emo_lay.setSpacing(8)

        cat_strip = QHBoxLayout()
        cat_strip.setSpacing(8)
        self._easy_cat_btns: dict[str, QPushButton] = {}
        for ck, clbl, cico in (
            ("featured", "  Featured", "star"),
            ("all", "  All", "mods"),
            ("User Interface", "  UI & Map", "pipboy"),
            ("Models and Textures", "  Visuals", "eye"),
            ("Gameplay Effects and Changes", "  Gameplay", "gamepad"),
            ("Performance", "  Speed", "rocket"),
        ):
            cb = QPushButton(clbl)
            cb.setIcon(_easy_qicon(cico, size=20))
            cb.setIconSize(QSize(20, 20))
            cb.setObjectName("easyPickBtnActive" if ck == "all" else "easyPickBtn")
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.clicked.connect(lambda _c=False, cat_k=ck: self._select_easy_category(cat_k))
            cat_strip.addWidget(cb)
            self._easy_cat_btns[ck] = cb
        cat_strip.addStretch(1)
        emo_lay.addLayout(cat_strip)

        easy_mods_wrap = QWidget()
        em_lay = QVBoxLayout(easy_mods_wrap)
        em_lay.setContentsMargins(0, 4, 0, 4)
        self.easy_mods_grid = QGridLayout()
        self.easy_mods_grid.setSpacing(12)
        em_lay.addLayout(self.easy_mods_grid)
        em_lay.addStretch(1)
        emo_lay.addWidget(_make_scroll(easy_mods_wrap), 1)
        self.browse_mode_stack.addWidget(easy_mods_outer)

        # Index 1: ADVANCED 10-column sortable spreadsheet table
        adv_mods_wrap = QWidget()
        am_lay = QVBoxLayout(adv_mods_wrap)
        am_lay.setContentsMargins(0, 0, 0, 0)
        am_lay.setSpacing(6)

        self.browse_tree = QTreeWidget()
        self.browse_tree.setColumnCount(10)
        self.browse_tree.setHeaderLabels(["✓", "ID", "Standing", "Name", "Category", "Author", "Endorse", "End/Mo", "End%", "Updated"])
        self.browse_tree.setSortingEnabled(True)
        self._install_multi_check_tree(
            self.browse_tree,
            self._sync_browse_checks_from_tree,
            resize_check_col=True,
            stretch_cols=(3,),
        )
        self.browse_tree.itemChanged.connect(self._on_browse_item_changed)
        self.browse_tree.itemSelectionChanged.connect(self._on_browse_select)
        self.browse_tree.itemDoubleClicked.connect(lambda _it, _c: self._load_selected_into_downloader())
        am_lay.addWidget(self.browse_tree, 1)

        self.browse_summary = QLabel("Select a mod to inspect its summary. Double-click to open files in Downloader.")
        self.browse_summary.setWordWrap(True)
        self.browse_summary.setObjectName("mutedLabel")
        am_lay.addWidget(self.browse_summary)
        self.browse_mode_stack.addWidget(adv_mods_wrap)

        foot = QHBoxLayout()
        self.btn_prev = QPushButton("< Prev")
        self.btn_prev.clicked.connect(lambda: self._change_page(-1))
        foot.addWidget(self.btn_prev)
        self.lbl_page = QLabel("Page 1 / 1")
        foot.addWidget(self.lbl_page)
        self.btn_next = QPushButton("Next >")
        self.btn_next.clicked.connect(lambda: self._change_page(1))
        foot.addWidget(self.btn_next)
        foot.addStretch(1)
        self.btn_browse_open = QPushButton("Open on Nexus")
        self.btn_browse_open.clicked.connect(self._open_selected_on_nexus)
        foot.addWidget(self.btn_browse_open)
        self.btn_browse_load = QPushButton("Load Files → Downloader")
        self.btn_browse_load.clicked.connect(self._load_selected_into_downloader)
        foot.addWidget(self.btn_browse_load)
        self.easy_btn_install = QPushButton("  Install Selected")
        self.easy_btn_install.setIcon(_easy_qicon("check", size=20))
        self.easy_btn_install.setIconSize(QSize(20, 20))
        self.easy_btn_install.setObjectName("btnEasyPrimary")
        self.easy_btn_install.setCursor(Qt.CursorShape.PointingHandCursor)
        self.easy_btn_install.clicked.connect(self._download_checked_browse)
        foot.addWidget(self.easy_btn_install)
        self.btn_dl_checked_browse = QPushButton("Download Checked (0)")
        self.btn_dl_checked_browse.setObjectName("btnAccent")
        self.btn_dl_checked_browse.clicked.connect(self._download_checked_browse)
        foot.addWidget(self.btn_dl_checked_browse)
        lay.addLayout(foot)

        self._views["browse"] = page
        self.stack.addWidget(page)

    def _on_browse_sort_changed(self, chosen: str) -> None:
        if chosen in LOCAL_SORT_OPTIONS:
            self._render_browse_rows()
        else:
            self._run_browse(reset_page=True)

    def _select_easy_category(self, cat_key: str) -> None:
        for k, b in getattr(self, "_easy_cat_btns", {}).items():
            b.setObjectName("easyPickBtnActive" if k == cat_key else "easyPickBtn")
            b.style().unpolish(b)
            b.style().polish(b)
        self.browse_cat.blockSignals(True)
        if cat_key == "featured":
            idx = self.browse_cat.findText("★ Featured")
            self.browse_cat.setCurrentIndex(idx if idx >= 0 else 1)
        elif cat_key == "all":
            self.browse_cat.setCurrentIndex(0)
        else:
            found = -1
            for i in range(self.browse_cat.count()):
                if self.browse_cat.itemText(i).split(" (", 1)[0].strip().lower() == cat_key.lower():
                    found = i
                    break
            self.browse_cat.setCurrentIndex(found if found >= 0 else 0)
        self.browse_cat.blockSignals(False)
        self._run_browse(reset_page=True)

    def _apply_lens(self, lens: str) -> None:
        self._active_lens = lens
        for k, b in self._lens_btns.items():
            b.setObjectName("lensBtnActive" if k == lens else "lensBtn")
            b.style().unpolish(b)
            b.style().polish(b)
        if lens == "featured":
            self._select_easy_category("featured")
            return
        if lens == "all":
            self.browse_updated.setCurrentText("Any time")
            self.browse_min_end.setText("0")
            self.browse_tier.setCurrentText("All Tiers")
            self.browse_sort.setCurrentText("Most Endorsed")
            self.chk_hide_obs.setChecked(True)
        elif lens == "rising":
            self.browse_updated.setCurrentText("Last 90 days")
            self.browse_min_end.setText("15")
            self.browse_tier.setCurrentText("Rising Star")
            self.browse_sort.setCurrentText("Momentum (Rising)")
            self.chk_hide_obs.setChecked(True)
        elif lens == "gems":
            self.browse_updated.setCurrentText("Last year")
            self.browse_min_end.setText("15")
            self.browse_tier.setCurrentText("Hidden Gem")
            self.browse_sort.setCurrentText("Endorsement Ratio %")
            self.chk_hide_obs.setChecked(True)
        elif lens == "active_giants":
            self.browse_updated.setCurrentText("Last year")
            self.browse_min_end.setText("1000")
            self.browse_tier.setCurrentText("Active Giant")
            self.browse_sort.setCurrentText("Most Endorsed")
            self.chk_hide_obs.setChecked(True)
        elif lens == "classics":
            self.browse_updated.setCurrentText("Any time")
            self.browse_min_end.setText("1000")
            self.browse_tier.setCurrentText("Classic Giant")
            self.browse_sort.setCurrentText("Most Endorsed")
            self.chk_hide_obs.setChecked(False)
        self._run_browse(reset_page=True)

    def _run_browse(self, reset_page: bool = False, fetch_categories: bool = False) -> None:
        if reset_page:
            self._browse_offset = 0
        upd_map = {"Any time": 0, "Last 7 days": 7, "Last 30 days": 30, "Last 90 days": 90, "Last year": 365}
        upd_days = upd_map.get(self.browse_updated.currentText(), 0)
        cat_raw = self.browse_cat.currentText()
        cat = cat_raw.split(" (", 1)[0].strip() if cat_raw else "All Categories"
        if cat == "★ Featured":
            q = self.browse_query.text().strip().lower()
            feat = [m for m in get_featured_mods() if not q or q in m.name.lower() or q in m.summary.lower() or q in m.category.lower()]
            self._browse_raw_items = feat
            self._browse_total = len(feat)
            self._render_browse_rows()
            self.lbl_page.setText(f"Featured ({len(feat)} curated picks)")
            self.btn_prev.setEnabled(False)
            self.btn_next.setEnabled(False)
            self._set_status(f"Showing {len(feat)} Featured mod(s).", "ok")
            return
        sort_l = self.browse_sort.currentText()
        server_sort = ("Recently Updated" if upd_days > 0 else "Most Endorsed") if sort_l in LOCAL_SORT_OPTIONS else sort_l
        try:
            min_end = max(0, int(self.browse_min_end.text().strip() or "0"))
        except ValueError:
            min_end = 0
        page_size = 80 if sort_l in LOCAL_SORT_OPTIONS else 40
        kwargs = {
            "game": self.cfg.game_domain,
            "query": self.browse_query.text(),
            "search_description": self.chk_desc.isChecked(),
            "author": self.browse_author.text(),
            "category": cat,
            "min_endorsements": min_end,
            "updated_within_days": upd_days,
            "hide_adult": self.chk_hide_adult.isChecked(),
            "hide_obsolete": self.chk_hide_obs.isChecked(),
            "sort_label": server_sort,
            "offset": self._browse_offset,
            "count": page_size,
            "include_categories": fetch_categories or not self._categories_loaded,
            "api_key": self.cfg.effective_api_key(),
        }

        def _done(res: BrowseResult) -> None:
            self._browse_total = res.total_count
            self._browse_raw_items = res.items
            if res.categories:
                self._categories_loaded = True
                self.browse_cat.blockSignals(True)
                cur = self.browse_cat.currentText()
                self.browse_cat.clear()
                self.browse_cat.addItem("All Categories")
                self.browse_cat.addItem("★ Featured")
                for k, v in sorted(res.categories.items(), key=lambda kv: kv[1], reverse=True):
                    self.browse_cat.addItem(f"{k} ({v})")
                idx = self.browse_cat.findText(cur)
                if idx >= 0:
                    self.browse_cat.setCurrentIndex(idx)
                self.browse_cat.blockSignals(False)
            self._render_browse_rows()
            pages = max(1, (res.total_count + page_size - 1) // page_size)
            cur_p = (self._browse_offset // page_size) + 1
            self.lbl_page.setText(f"Page {cur_p} / {pages} ({res.total_count:,} mods)")
            self.btn_prev.setEnabled(cur_p > 1)
            self.btn_next.setEnabled(cur_p < pages)

        self._run_bg(lambda: browse_mods(**kwargs), _done, "Browsing Nexus Mods...")

    def _render_browse_rows(self) -> None:
        tier_flt = self.browse_tier.currentText()
        rows = [m for m in self._browse_raw_items if tier_flt == "All Tiers" or m.tier == tier_flt]
        sort_l = self.browse_sort.currentText()
        if sort_l == "Momentum (Rising)":
            rows.sort(key=lambda m: m.momentum_score, reverse=True)
        elif sort_l == "Endorsements / Month":
            rows.sort(key=lambda m: m.endorse_per_month, reverse=True)
        elif sort_l == "Endorsement Ratio %":
            rows.sort(key=lambda m: m.endorse_ratio_pct, reverse=True)

        self._updating_checks = True
        self.browse_tree.setSortingEnabled(False)
        self.browse_tree.clear()
        self._browse_items.clear()
        tc = tier_colors(self.pal)

        for m in rows:
            self._browse_items[m.mod_id] = m
            it = SortableTreeItem([
                "", str(m.mod_id), m.tier, m.name, m.category, m.author,
                f"{m.endorsements:,}", m.display_rate, m.display_ratio, m.updated_date,
            ])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Checked if m.mod_id in self._checked_browse_ids else Qt.CheckState.Unchecked)
            it.setData(1, Qt.ItemDataRole.UserRole, m.mod_id)
            it.setData(6, Qt.ItemDataRole.UserRole, m.endorsements)
            it.setData(7, Qt.ItemDataRole.UserRole, m.endorse_per_month)
            it.setData(8, Qt.ItemDataRole.UserRole, m.endorse_ratio_pct)
            col_hex = tc.get(m.tier, self.pal.fg)
            it.setForeground(2, QColor(col_hex))
            self.browse_tree.addTopLevelItem(it)

        self.browse_tree.setSortingEnabled(True)
        self._updating_checks = False
        self._easy_browse_rows = rows
        self._render_easy_mod_cards()
        self._update_browse_dl_btn()

    def _easy_mod_card_obj(self, m: ModSummary) -> str:
        if m.tier == "Featured":
            return "easyModCard_feat"
        ik = category_icon_key(m.category)
        return {
            "pipboy": "easyModCard_ui",
            "eye": "easyModCard_visuals",
            "gamepad": "easyModCard_gameplay",
            "rocket": "easyModCard_speed",
        }.get(ik, "easyModCard")

    def _toggle_easy_mod_card(self, mod_id: int, card: QFrame, btn: QPushButton, base_obj: str = "easyModCard") -> None:
        if mod_id in self._checked_browse_ids:
            self._checked_browse_ids.discard(mod_id)
            checked = False
        else:
            self._checked_browse_ids.add(mod_id)
            checked = True
        card.setObjectName("easyModCardSelected" if checked else base_obj)
        card.style().unpolish(card)
        card.style().polish(card)
        btn.setText("  Added" if checked else "+ Add")
        btn.setIcon(_easy_qicon("check", size=18) if checked else QIcon())
        btn.setObjectName("easyTogglePillOn" if checked else "easyTogglePillOff")
        btn.style().unpolish(btn)
        btn.style().polish(btn)
        # Keep Advanced tree checkmarks synced too
        self._updating_checks = True
        for i in range(self.browse_tree.topLevelItemCount()):
            it = self.browse_tree.topLevelItem(i)
            if it and it.data(1, Qt.ItemDataRole.UserRole) == mod_id:
                it.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                break
        self._updating_checks = False
        self._update_browse_dl_btn()

    def _render_easy_mod_cards(self) -> None:
        if not hasattr(self, "easy_mods_grid"):
            return
        while self.easy_mods_grid.count():
            item = self.easy_mods_grid.takeAt(0)
            w = item.widget() if item else None
            if w:
                w.deleteLater()
        rows: list[ModSummary] = getattr(self, "_easy_browse_rows", [])
        if not rows:
            empty = QLabel("Loading mods... or try searching above.")
            empty.setObjectName("mutedLabel")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.easy_mods_grid.addWidget(empty, 0, 0, 1, 2)
            return
        for idx, m in enumerate(rows):
            checked = m.mod_id in self._checked_browse_ids
            base_obj = self._easy_mod_card_obj(m)
            card = QFrame()
            card.setObjectName("easyModCardSelected" if checked else base_obj)
            cl = QHBoxLayout(card)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(12)

            ico = QLabel()
            ico.setPixmap(_easy_qpix(category_icon_key(m.category), size=44))
            ico.setFixedSize(44, 44)
            cl.addWidget(ico, alignment=Qt.AlignmentFlag.AlignTop)

            info = QVBoxLayout()
            info.setSpacing(3)
            title = QLabel(m.name[:44] + ("…" if len(m.name) > 44 else ""))
            title.setObjectName("easyModTitle")
            title.setWordWrap(True)
            info.addWidget(title)
            short_sum = (m.summary or m.category or "").strip().replace("\n", " ")
            if len(short_sum) > 78:
                short_sum = short_sum[:75].rstrip() + "…"
            desc = QLabel(short_sum)
            desc.setObjectName("mutedLabel")
            desc.setWordWrap(True)
            info.addWidget(desc)
            meta = QHBoxLayout()
            meta.setSpacing(8)
            cat_badge = QLabel(m.category or "Mod")
            cat_badge.setObjectName("easyBadgeCount")
            meta.addWidget(cat_badge)
            if m.tier == "Featured":
                fb = QLabel("★ FEATURED")
                fb.setObjectName("easyFeaturedBadge")
                meta.addWidget(fb)
            star_lbl = QLabel(f"★ {m.endorsements:,}")
            star_lbl.setObjectName("easyBadgeCount")
            meta.addWidget(star_lbl)
            meta.addStretch(1)
            info.addLayout(meta)
            cl.addLayout(info, 1)

            btn = QPushButton("  Added" if checked else "+ Add")
            btn.setIcon(_easy_qicon("check", size=18) if checked else QIcon())
            btn.setIconSize(QSize(18, 18))
            btn.setObjectName("easyTogglePillOn" if checked else "easyTogglePillOff")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedWidth(96)
            btn.clicked.connect(lambda _c=False, mid=m.mod_id, cd=card, b=btn, bo=base_obj: self._toggle_easy_mod_card(mid, cd, b, bo))
            cl.addWidget(btn, alignment=Qt.AlignmentFlag.AlignVCenter)
            self.easy_mods_grid.addWidget(card, idx // 2, idx % 2)
        self.easy_mods_grid.setColumnStretch(0, 1)
        self.easy_mods_grid.setColumnStretch(1, 1)

    def _install_multi_check_tree(
        self,
        tree: QTreeWidget,
        on_changed: Callable[[], None],
        resize_check_col: bool = False,
        stretch_cols: tuple[int, ...] = (1,),
        check_col: int = 0,
    ) -> None:
        """Configure ExtendedSelection, interactive headers, Ctrl+A, and Spacebar batch toggling."""
        tree.setAlternatingRowColors(True)
        tree.setRootIsDecorated(False)
        tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        hdr = tree.header()
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        if resize_check_col:
            hdr.setSectionResizeMode(check_col, QHeaderView.ResizeMode.ResizeToContents)
        for col in stretch_cols:
            if 0 <= col < tree.columnCount():
                hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        hdr.setStretchLastSection(False)

        def _toggle_highlighted() -> None:
            sel = [
                it for it in tree.selectedItems()
                if not it.isHidden() and bool(it.flags() & Qt.ItemFlag.ItemIsUserCheckable)
            ]
            if not sel:
                return
            all_checked = all(it.checkState(check_col) == Qt.CheckState.Checked for it in sel)
            target = Qt.CheckState.Unchecked if all_checked else Qt.CheckState.Checked
            prev = self._updating_checks
            self._updating_checks = True
            tree.blockSignals(True)
            try:
                for it in sel:
                    it.setCheckState(check_col, target)
            finally:
                tree.blockSignals(False)
                self._updating_checks = prev
            on_changed()

        def _select_visible() -> None:
            tree.clearSelection()
            for i in range(tree.topLevelItemCount()):
                it = tree.topLevelItem(i)
                if it and not it.isHidden():
                    it.setSelected(True)

        sc_space = QShortcut(QKeySequence(Qt.Key.Key_Space), tree)
        sc_space.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc_space.activated.connect(_toggle_highlighted)
        sc_all = QShortcut(QKeySequence("Ctrl+A"), tree)
        sc_all.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc_all.activated.connect(_select_visible)

    def _set_tree_checks(
        self,
        tree: QTreeWidget,
        predicate: Callable[[QTreeWidgetItem], bool],
        on_changed: Callable[[], None],
        check_col: int = 0,
        visible_only: bool = False,
        additive: bool = False,
    ) -> None:
        """Bulk-set checkboxes cleanly with signals guarded."""
        prev = self._updating_checks
        self._updating_checks = True
        tree.blockSignals(True)
        try:
            for i in range(tree.topLevelItemCount()):
                it = tree.topLevelItem(i)
                if not it or not bool(it.flags() & Qt.ItemFlag.ItemIsUserCheckable):
                    continue
                if visible_only and it.isHidden():
                    continue
                hit = bool(predicate(it))
                if additive:
                    if hit:
                        it.setCheckState(check_col, Qt.CheckState.Checked)
                else:
                    it.setCheckState(check_col, Qt.CheckState.Checked if hit else Qt.CheckState.Unchecked)
        finally:
            tree.blockSignals(False)
            self._updating_checks = prev
        on_changed()

    def _sync_browse_checks_from_tree(self) -> None:
        for i in range(self.browse_tree.topLevelItemCount()):
            it = self.browse_tree.topLevelItem(i)
            if not it:
                continue
            mid = it.data(1, Qt.ItemDataRole.UserRole)
            if mid is None:
                continue
            if it.checkState(0) == Qt.CheckState.Checked:
                self._checked_browse_ids.add(int(mid))
            else:
                self._checked_browse_ids.discard(int(mid))
        self._render_easy_mod_cards()
        self._update_browse_dl_btn()

    def _on_browse_item_changed(self, item: QTreeWidgetItem, col: int) -> None:
        if self._updating_checks or col != 0:
            return
        mid = item.data(1, Qt.ItemDataRole.UserRole)
        if mid is None:
            return
        if item.checkState(0) == Qt.CheckState.Checked:
            self._checked_browse_ids.add(int(mid))
        else:
            self._checked_browse_ids.discard(int(mid))
        self._render_easy_mod_cards()
        self._update_browse_dl_btn()

    def _check_all_browse(self) -> None:
        self._set_tree_checks(
            self.browse_tree,
            lambda _it: True,
            self._sync_browse_checks_from_tree,
            visible_only=True,
            additive=True,
        )

    def _clear_browse_checks(self) -> None:
        self._checked_browse_ids.clear()
        self._set_tree_checks(
            self.browse_tree,
            lambda _it: False,
            self._sync_browse_checks_from_tree,
            visible_only=False,
        )

    def _selected_browse_mod(self) -> ModSummary | None:
        sel = self.browse_tree.selectedItems()
        if not sel:
            return None
        mid = sel[0].data(1, Qt.ItemDataRole.UserRole)
        return self._browse_items.get(int(mid)) if mid is not None else None

    def _on_browse_select(self) -> None:
        m = self._selected_browse_mod()
        if m is None:
            return
        if self._is_easy():
            self.browse_summary.setText(f"{m.name}  ({m.category})\n{m.summary}")
            return
        prefix = f"⚠ OBSOLETE: {m.obsolete_reason}  |  " if m.obsolete_reason else ""
        self.browse_summary.setText(
            f"{prefix}[{m.tier}] {m.name} v{m.version} by {m.author}  •  "
            f"{m.display_rate}  •  {m.display_ratio}  •  upd {m.days_since_update}d ago  •  score {m.momentum_score:.1f}\n{m.summary}"
        )

    def _change_page(self, delta: int) -> None:
        page_size = 80 if self.browse_sort.currentText() in LOCAL_SORT_OPTIONS else 40
        nxt = self._browse_offset + delta * page_size
        if 0 <= nxt < max(1, self._browse_total):
            self._browse_offset = nxt
            self._run_browse(reset_page=False)

    def _load_selected_into_downloader(self) -> None:
        m = self._selected_browse_mod()
        if m is None:
            return
        self.nexus_input.setText(str(m.mod_id))
        self._select_view("nexus")
        self._fetch_mod_files()

    def _open_selected_on_nexus(self) -> None:
        m = self._selected_browse_mod()
        if m:
            webbrowser.open(f"https://www.nexusmods.com/{self.cfg.game_domain}/mods/{m.mod_id}")

    def _mod_display_name(self, mod_id: int) -> str:
        m = self._browse_items.get(mod_id)
        if m:
            return m.name
        for fm in get_featured_mods():
            if fm.mod_id == mod_id:
                return fm.name
        return f"Mod #{mod_id}"

    def _nexus_files_url(self, mod_id: int, game: str | None = None) -> str:
        gm = game or self.cfg.game_domain or "fallout76"
        return f"https://www.nexusmods.com/{gm}/mods/{mod_id}?tab=files"

    def _prompt_open_mods_in_browser(self, mod_ids: list[int], game: str | None = None) -> bool:
        """When no Nexus API key is configured, prompt and open each selected mod's Files tab in the browser."""
        if not mod_ids:
            return False
        gm = game or self.cfg.game_domain or "fallout76"
        urls = [(mid, self._mod_display_name(mid), self._nexus_files_url(mid, gm)) for mid in mod_ids]

        dlg = QDialog(self)
        dlg.setWindowTitle("Open Mods on Nexus (No API Key)")
        dlg.setMinimumWidth(500)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(10)

        head = QLabel(
            f"No Nexus API key set — open {len(urls)} mod page"
            + ("" if len(urls) == 1 else "s")
            + " in your browser?"
        )
        head.setObjectName("sectionTitle")
        head.setWordWrap(True)
        lay.addWidget(head)

        tip_text = (
            "Download each mod's file from the Files tab in your browser. "
            "No Premium API key is needed! If you have a Nexus Premium API key, you can add it in Settings for one-click direct downloads."
        )
        if len(urls) > 8:
            tip_text += f"\n\n⚠ Note: This will open {len(urls)} browser tabs at once."
        tip = QLabel(tip_text)
        tip.setObjectName("mutedLabel")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        preview = QPlainTextEdit("\n".join(f"• {name} (#{mid})\n  {url}" for mid, name, url in urls))
        preview.setReadOnly(True)
        preview.setMaximumHeight(190)
        lay.addWidget(preview)

        btns = QHBoxLayout()
        b_key = QPushButton("Add API Key...")
        b_cancel = QPushButton("Cancel")
        b_open = QPushButton(f"  Open All in Browser ({len(urls)})")
        b_open.setIcon(_easy_qicon("mods", size=18))
        b_open.setIconSize(QSize(18, 18))
        b_open.setObjectName("btnEasyPrimary")
        b_open.setCursor(Qt.CursorShape.PointingHandCursor)
        btns.addWidget(b_key)
        btns.addStretch(1)
        btns.addWidget(b_cancel)
        btns.addWidget(b_open)
        lay.addLayout(btns)

        opened = {"ok": False}

        def _do_open() -> None:
            for _mid, _name, url in urls:
                webbrowser.open_new_tab(url)
            opened["ok"] = True
            emit("OK", f"Opened {len(urls)} Nexus mod page(s) in browser (no API key mode).")
            self._set_status(f"Opened {len(urls)} mod page(s) in your browser.", "ok")
            dlg.accept()

        def _goto_key() -> None:
            dlg.reject()
            if self._is_easy():
                self._apply_ui_mode("advanced")
            self._select_view("settings")
            if hasattr(self, "set_key"):
                self.set_key.setFocus()

        b_open.clicked.connect(_do_open)
        b_cancel.clicked.connect(dlg.reject)
        b_key.clicked.connect(_goto_key)
        dlg.exec()
        return opened["ok"]

    def _download_checked_browse(self) -> None:
        if not self._checked_browse_ids:
            msg = "Tap + Add on one or more mods first." if self._is_easy() else "Check one or more mods in the ✓ column first."
            QMessageBox.information(self, "No Mods Selected", msg)
            return
        mod_ids = sorted(self._checked_browse_ids)
        if not self.cfg.effective_api_key():
            self._prompt_open_mods_in_browser(mod_ids)
            return
        self._run_batch_download(mod_ids=mod_ids, file_ids=None)

    # ── View: NEXUS DOWNLOADER ──────────────────────────────────────────────

    def _build_nexus_view(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        self._section_header(lay, "NEXUS DOWNLOADER", "Direct Premium CDN streaming • Auto-route .ba2 / .strings / .dll")

        top = QHBoxLayout()
        self.nexus_input = QLineEdit()
        self.nexus_input.setPlaceholderText("Enter Fallout 76 Nexus mod ID or URL...")
        self.nexus_input.returnPressed.connect(self._fetch_mod_files)
        top.addWidget(self.nexus_input, 1)
        b_fetch = QPushButton("Fetch Files")
        b_fetch.setObjectName("btnAccent")
        b_fetch.clicked.connect(self._fetch_mod_files)
        top.addWidget(b_fetch)
        b_val = QPushButton("Validate API")
        b_val.clicked.connect(self._validate_api)
        top.addWidget(b_val)
        lay.addLayout(top)

        sel_bar = QFrame()
        sel_bar.setObjectName("checkSelectionBar")
        sbl = QHBoxLayout(sel_bar)
        sbl.setContentsMargins(8, 5, 8, 5)
        sbl.setSpacing(6)
        b_nx_all = QPushButton("Check All")
        b_nx_all.clicked.connect(lambda: self._set_tree_checks(self.nexus_tree, lambda _it: True, self._sync_nexus_selection_ui, visible_only=True))
        b_nx_main = QPushButton("Check Main")
        b_nx_main.clicked.connect(lambda: self._set_tree_checks(self.nexus_tree, lambda it: it.text(2).strip().upper() == "MAIN", self._sync_nexus_selection_ui, visible_only=True))
        b_nx_opt = QPushButton("Check Optional")
        b_nx_opt.clicked.connect(lambda: self._set_tree_checks(self.nexus_tree, lambda it: it.text(2).strip().upper() == "OPTIONAL", self._sync_nexus_selection_ui, visible_only=True))
        b_nx_hl = QPushButton("Check Highlighted")
        b_nx_hl.setToolTip("Check all highlighted rows (tip: press Space to toggle highlighted rows)")
        b_nx_hl.clicked.connect(lambda: self._set_tree_checks(self.nexus_tree, lambda it: it.isSelected(), self._sync_nexus_selection_ui, visible_only=True, additive=True))
        b_nx_clr = QPushButton("Clear")
        b_nx_clr.clicked.connect(lambda: self._set_tree_checks(self.nexus_tree, lambda _it: False, self._sync_nexus_selection_ui, visible_only=False))
        for b in (b_nx_all, b_nx_main, b_nx_opt, b_nx_hl, b_nx_clr):
            sbl.addWidget(b)
        self.nexus_filter = QLineEdit()
        self.nexus_filter.setPlaceholderText("Filter files (name, category, version)...")
        self.nexus_filter.setMinimumWidth(190)
        self.nexus_filter.textChanged.connect(lambda: self._nexus_filter_timer.start(150))
        sbl.addWidget(self.nexus_filter, 1)
        self.lbl_nexus_sel = QLabel("Selected: 0 file(s) • 0 B")
        self.lbl_nexus_sel.setObjectName("previewMetricPill")
        sbl.addWidget(self.lbl_nexus_sel)
        lay.addWidget(sel_bar)

        self.nexus_tree = QTreeWidget()
        self.nexus_tree.setColumnCount(6)
        self.nexus_tree.setHeaderLabels(["✓", "File ID", "Category", "Name", "Version", "Size"])
        self.nexus_tree.setSortingEnabled(True)
        self._install_multi_check_tree(
            self.nexus_tree,
            self._sync_nexus_selection_ui,
            resize_check_col=True,
            stretch_cols=(3,),
        )
        self.nexus_tree.itemChanged.connect(self._on_file_item_changed)
        self.nexus_tree.setToolTip("Ctrl/Shift+click to highlight multiple rows • Space toggles all highlighted checkboxes")
        lay.addWidget(self.nexus_tree, 1)

        bot = QHBoxLayout()
        self.chk_auto_install = QCheckBox("Auto-install .ba2/.strings/.dll & register in Custom.ini")
        self.chk_auto_install.setChecked(True)
        bot.addWidget(self.chk_auto_install)
        self.dl_progress = QProgressBar()
        self.dl_progress.setFixedWidth(210)
        bot.addWidget(self.dl_progress)
        self.btn_dl_files = QPushButton("Download Checked (0)")
        self.btn_dl_files.setObjectName("btnAccent")
        self.btn_dl_files.clicked.connect(self._download_selected_files)
        bot.addWidget(self.btn_dl_files)
        lay.addLayout(bot)

        self._views["nexus"] = page
        self.stack.addWidget(page)

    def _validate_api(self) -> None:
        key = self.cfg.effective_api_key()
        self._run_bg(
            lambda: validate_user(key),
            lambda u: QMessageBox.information(
                self, "Nexus API Validated",
                f"User: {u.get('name')}\nPremium: {bool(u.get('is_premium'))}\nSupporter: {bool(u.get('is_supporter'))}",
            ),
            "Validating Nexus Mods API key...",
        )

    def _fetch_mod_files(self) -> None:
        try:
            game, mod_id = parse_mod_input(self.nexus_input.text(), self.cfg.game_domain)
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid Input", str(exc))
            return
        self._current_mod = (game, mod_id)
        key = self.cfg.effective_api_key()
        if not key:
            self._prompt_open_mods_in_browser([mod_id], game=game)
            return

        def _done(files: list[ModFileInfo]) -> None:
            self._checked_file_ids.clear()
            self._updating_checks = True
            self.nexus_tree.setSortingEnabled(False)
            self.nexus_tree.clear()
            sc = status_colors(self.pal)
            for f in files:
                it = SortableTreeItem(["", str(f.file_id), f.category_name, f.name, f.version, f.display_size])
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(0, Qt.CheckState.Unchecked)
                it.setData(1, Qt.ItemDataRole.UserRole, f.file_id)
                it.setData(5, Qt.ItemDataRole.UserRole, f.size_kb)
                cat_c = sc.get(f.category_name.upper(), self.pal.fg_muted)
                it.setForeground(2, QColor(cat_c))
                self.nexus_tree.addTopLevelItem(it)
            self.nexus_tree.setSortingEnabled(True)
            self._updating_checks = False
            self._apply_nexus_filter()
            self._sync_nexus_selection_ui()
            emit("OK", f"Loaded {len(files)} file(s) for {game} mod #{mod_id}.")

        self._run_bg(lambda: list_mod_files(key, mod_id, game), _done, f"Fetching files for mod #{mod_id}...")

    def _apply_nexus_filter(self) -> None:
        if not hasattr(self, "nexus_tree") or not hasattr(self, "nexus_filter"):
            return
        terms = [t for t in self.nexus_filter.text().strip().lower().split() if t]
        for i in range(self.nexus_tree.topLevelItemCount()):
            it = self.nexus_tree.topLevelItem(i)
            if not it:
                continue
            if not terms:
                it.setHidden(False)
                continue
            hay = " ".join((it.text(1), it.text(2), it.text(3), it.text(4))).lower()
            it.setHidden(not all(t in hay for t in terms))

    def _sync_nexus_selection_ui(self) -> None:
        checked_ids: set[int] = set()
        total_kb = 0
        for i in range(self.nexus_tree.topLevelItemCount()):
            it = self.nexus_tree.topLevelItem(i)
            if not it or it.checkState(0) != Qt.CheckState.Checked:
                continue
            fid = it.data(1, Qt.ItemDataRole.UserRole)
            if fid is not None:
                checked_ids.add(int(fid))
            kb = it.data(5, Qt.ItemDataRole.UserRole)
            if kb:
                try:
                    total_kb += int(kb)
                except (TypeError, ValueError):
                    pass
        self._checked_file_ids = checked_ids
        cnt = len(checked_ids)
        sz_str = _format_bytes(total_kb * 1024) if total_kb > 0 else "0 B"
        if hasattr(self, "lbl_nexus_sel"):
            self.lbl_nexus_sel.setText(f"Selected: {cnt} file(s) • {sz_str}")
        if hasattr(self, "btn_dl_files"):
            self.btn_dl_files.setText(f"Download Checked ({cnt} • {sz_str})" if cnt else "Download Checked (0)")

    def _on_file_item_changed(self, item: QTreeWidgetItem, col: int) -> None:
        if self._updating_checks or col != 0:
            return
        self._sync_nexus_selection_ui()

    def _download_selected_files(self) -> None:
        if self._current_mod is None:
            QMessageBox.information(self, "No Mod Loaded", "Fetch a mod first.")
            return
        if self._checked_file_ids:
            fids = sorted(self._checked_file_ids)
        else:
            sel = self.nexus_tree.selectedItems()
            if not sel:
                QMessageBox.information(self, "No File Selected", "Check one or more files or highlight rows.")
                return
            fids = sorted({
                int(it.data(1, Qt.ItemDataRole.UserRole))
                for it in sel
                if it.data(1, Qt.ItemDataRole.UserRole) is not None
            })
            if not fids:
                QMessageBox.information(self, "No File Selected", "Check one or more files or highlight rows.")
                return
        self._run_batch_download(mod_ids=[self._current_mod[1]], file_ids=fids, game=self._current_mod[0])

    def _show_archive_choice_dialog(self, plan: ArchivePlan, data_dir: Path) -> tuple[set[str], str] | None:
        """Prompt user to pick variant folders/files and config conflict policy for a mod archive."""
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Choose Files to Install — {plan.archive_path.name}")
        dlg.resize(920, 580)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)

        head = QLabel(
            f"<b>{plan.archive_path.name}</b> contains {len(plan.entries)} installable file(s) "
            f"across {len(plan.variants)} folder(s)/variant(s)."
        )
        head.setWordWrap(True)
        lay.addWidget(head)
        if plan.warnings:
            warn_lbl = QLabel(" • ".join(plan.warnings))
            warn_lbl.setObjectName("mutedLabel")
            warn_lbl.setWordWrap(True)
            lay.addWidget(warn_lbl)

        # Quick selector & filter toolbar
        qframe = QFrame()
        qframe.setObjectName("checkSelectionBar")
        qvl = QVBoxLayout(qframe)
        qvl.setContentsMargins(8, 6, 8, 6)
        qvl.setSpacing(5)
        vrow = QHBoxLayout()
        vrow.addWidget(QLabel("Quick Select:"))
        b_rec = QPushButton("Recommended")
        b_all = QPushButton("All")
        b_none = QPushButton("None")
        b_ba2 = QPushButton("BA2s Only")
        b_cfg = QPushButton("Configs Only")
        b_hl = QPushButton("Check Highlighted")
        for b in (b_rec, b_all, b_none, b_ba2, b_cfg, b_hl):
            vrow.addWidget(b)
        vrow.addStretch(1)
        qvl.addLayout(vrow)

        frow = QHBoxLayout()
        variant_btns: list[tuple[str, QPushButton]] = []
        for vg in plan.variants[:6]:
            vb = QPushButton(vg)
            vb.setToolTip(f"Select files in '{vg}' (+ shared root companions)")
            frow.addWidget(vb)
            variant_btns.append((vg, vb))
        filt = QLineEdit()
        filt.setPlaceholderText("Filter archive files (path, variant, destination)...")
        frow.addWidget(filt, 1)
        qvl.addLayout(frow)
        lay.addWidget(qframe)

        tree = QTreeWidget()
        tree.setHeaderLabels(["File (in archive)", "Variant / Folder", "Destination in Game", "Status", "Size"])
        rec_paths = plan.recommended_rel_paths or {e.rel_path for e in plan.entries}
        sc = status_colors(self.pal)
        items: list[tuple[Any, QTreeWidgetItem]] = []
        by_item: dict[int, Any] = {}
        for entry in plan.entries:
            dst_lbl = (
                f"<GameRoot>/{entry.target_rel}"
                if entry.target_kind in ("dll", "config_root")
                else f"Data/{entry.target_rel}"
            )
            if entry.exists_on_disk and entry.is_config:
                st_txt = "Config exists!"
                st_col = sc.get("WARN", "#f59e0b")
            elif entry.exists_on_disk:
                st_txt = "Exists (backup)"
                st_col = sc.get("INFO", "#7dd3fc")
            else:
                st_txt = "New"
                st_col = sc.get("OK", "#4ade80")
            it = QTreeWidgetItem([
                entry.rel_path,
                entry.variant_group,
                dst_lbl,
                st_txt,
                _format_bytes(entry.size_bytes),
            ])
            it.setForeground(3, QColor(st_col))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(
                0,
                Qt.CheckState.Checked if entry.rel_path in rec_paths else Qt.CheckState.Unchecked,
            )
            tree.addTopLevelItem(it)
            items.append((entry, it))
            by_item[id(it)] = entry

        b_sel = QPushButton("Install Selected")
        b_sel.setObjectName("btnAccent")
        lbl_hint = QLabel("Tip: Ctrl/Shift+click to highlight multiple rows, then press Space to toggle all highlighted.")
        lbl_hint.setObjectName("mutedLabel")

        def _update_btn() -> None:
            picked = [e for e, it in items if it.checkState(0) == Qt.CheckState.Checked]
            cnt = len(picked)
            tot_b = sum(e.size_bytes for e in picked)
            b_sel.setText(f"Install Selected ({cnt} file(s) • {_format_bytes(tot_b)})" if cnt else "Install Selected (0)")
            b_sel.setEnabled(cnt > 0)

        self._install_multi_check_tree(tree, _update_btn, resize_check_col=False, stretch_cols=(0, 2))
        tree.itemChanged.connect(lambda _it, col: _update_btn() if col == 0 and not self._updating_checks else None)
        lay.addWidget(tree, 1)
        lay.addWidget(lbl_hint)

        filt_timer = QTimer(dlg)
        filt_timer.setSingleShot(True)

        def _apply_filter() -> None:
            terms = [t for t in filt.text().strip().lower().split() if t]
            for e, it in items:
                if not terms:
                    it.setHidden(False)
                    continue
                hay = f"{e.rel_path} {e.variant_group} {e.target_rel}".lower()
                it.setHidden(not all(t in hay for t in terms))

        filt_timer.timeout.connect(_apply_filter)
        filt.textChanged.connect(lambda: filt_timer.start(150))

        b_rec.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: by_item[id(it)].rel_path in rec_paths, _update_btn, visible_only=True))
        b_all.clicked.connect(lambda: self._set_tree_checks(tree, lambda _it: True, _update_btn, visible_only=True))
        b_none.clicked.connect(lambda: self._set_tree_checks(tree, lambda _it: False, _update_btn, visible_only=False))
        b_ba2.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: by_item[id(it)].rel_path.lower().endswith(".ba2"), _update_btn, visible_only=True))
        b_cfg.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: bool(by_item[id(it)].is_config), _update_btn, visible_only=True))
        b_hl.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: it.isSelected(), _update_btn, visible_only=True, additive=True))
        for vg, vb in variant_btns:
            vb.clicked.connect(
                lambda _c=False, target_vg=vg: self._set_tree_checks(
                    tree,
                    lambda it, tv=target_vg: by_item[id(it)].variant_group in (tv, "(root)"),
                    _update_btn,
                    visible_only=True,
                )
            )

        # Config conflict policy selector
        prow = QHBoxLayout()
        prow.addWidget(QLabel("If mod config already exists:"))
        policy_combo = QComboBox()
        policy_combo.addItem("Keep existing config (backup + save new as .new)", "keep_existing")
        policy_combo.addItem("Backup existing config & replace with archive file", "backup_and_replace")
        default_policy = "keep_existing" if plan.existing_config_conflicts else "backup_and_replace"
        idx = policy_combo.findData(default_policy)
        if idx >= 0:
            policy_combo.setCurrentIndex(idx)
        prow.addWidget(policy_combo, 1)
        lay.addLayout(prow)

        choice: dict[str, tuple[set[str], str] | None] = {"result": None}
        brow = QHBoxLayout()
        brow.addStretch(1)
        b_skip = QPushButton("Skip Archive")
        b_skip.clicked.connect(dlg.reject)
        brow.addWidget(b_skip)
        b_auto = QPushButton("Install All")

        def _do_all() -> None:
            choice["result"] = ({e.rel_path for e in plan.entries}, str(policy_combo.currentData()))
            dlg.accept()

        b_auto.clicked.connect(_do_all)
        brow.addWidget(b_auto)

        def _do_sel() -> None:
            picked = {e.rel_path for e, it in items if it.checkState(0) == Qt.CheckState.Checked}
            if not picked:
                QMessageBox.information(dlg, "Nothing Selected", "Check at least one file or click Skip Archive.")
                return
            choice["result"] = (picked, str(policy_combo.currentData()))
            dlg.accept()

        b_sel.clicked.connect(_do_sel)
        brow.addWidget(b_sel)
        lay.addLayout(brow)
        _update_btn()

        if dlg.exec() == QDialog.DialogCode.Accepted:
            return choice["result"]
        return None

    def _show_nexus_file_choice_dialog(self, mod_id: int, flist: list[ModFileInfo]) -> list[int]:
        """Prompt user to pick MAIN / OPTIONAL / UPDATE files when a Nexus mod has multiple files."""
        import datetime as _dt

        active = [
            f for f in flist
            if f.category_name.upper() not in ("OLD_VERSION", "ARCHIVED", "REMOVED", "DELETED")
        ]
        show_list = active if active else flist
        cat_order = {"MAIN": 0, "UPDATE": 1, "OPTIONAL": 2, "MISCELLANEOUS": 3}
        show_list = sorted(
            show_list,
            key=lambda f: (cat_order.get(f.category_name.upper(), 4), -f.uploaded_timestamp),
        )
        mains = [f for f in show_list if f.category_name.upper() == "MAIN"]
        latest_main_id = max(mains or show_list, key=lambda f: f.uploaded_timestamp).file_id

        dlg = QDialog(self)
        dlg.setWindowTitle(f"Choose Files to Download — Nexus Mod #{mod_id}")
        dlg.resize(860, 500)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)

        head = QLabel(
            f"<b>Mod #{mod_id}</b> has {len(show_list)} available file(s) "
            f"(MAIN, OPTIONAL, UPDATE, etc.). Check all files to download:"
        )
        head.setWordWrap(True)
        lay.addWidget(head)

        qframe = QFrame()
        qframe.setObjectName("checkSelectionBar")
        qrow = QHBoxLayout(qframe)
        qrow.setContentsMargins(8, 5, 8, 5)
        qrow.setSpacing(6)
        b_latest = QPushButton("Latest Main")
        b_all_main = QPushButton("All Main")
        b_all_opt = QPushButton("All Optional")
        b_hl = QPushButton("Check Highlighted")
        b_all = QPushButton("All")
        b_none = QPushButton("None")
        for b in (b_latest, b_all_main, b_all_opt, b_hl, b_all, b_none):
            qrow.addWidget(b)
        filt = QLineEdit()
        filt.setPlaceholderText("Filter files (name, category, version)...")
        qrow.addWidget(filt, 1)
        lay.addWidget(qframe)

        tree = QTreeWidget()
        tree.setHeaderLabels(["Category", "File Name", "Version", "Size", "Uploaded"])
        sc = status_colors(self.pal)
        items: list[tuple[ModFileInfo, QTreeWidgetItem]] = []
        by_item: dict[int, ModFileInfo] = {}
        for f in show_list:
            cat_up = f.category_name.upper() or "FILE"
            up_dt = (
                _dt.datetime.fromtimestamp(f.uploaded_timestamp).strftime("%Y-%m-%d")
                if f.uploaded_timestamp
                else ""
            )
            it = QTreeWidgetItem([cat_up, f.name or f.file_name, f.version, f.display_size, up_dt])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(
                0,
                Qt.CheckState.Checked if f.file_id == latest_main_id else Qt.CheckState.Unchecked,
            )
            col_hex = sc.get(cat_up, sc.get("INFO", "#E6EDF3"))
            it.setForeground(0, QColor(col_hex))
            if f.file_name:
                it.setToolTip(1, f.file_name)
            tree.addTopLevelItem(it)
            items.append((f, it))
            by_item[id(it)] = f

        b_go = QPushButton("Download Selected")
        b_go.setObjectName("btnAccent")
        lbl_hint = QLabel("Tip: Ctrl/Shift+click to highlight multiple rows, then press Space to toggle all highlighted.")
        lbl_hint.setObjectName("mutedLabel")

        def _update_btn() -> None:
            picked = [f for f, it in items if it.checkState(0) == Qt.CheckState.Checked]
            cnt = len(picked)
            tot_kb = sum(int(f.size_kb or 0) for f in picked)
            sz_str = _format_bytes(tot_kb * 1024) if tot_kb > 0 else "0 B"
            b_go.setText(f"Download Selected ({cnt} • {sz_str})" if cnt else "Download Selected (0)")
            b_go.setEnabled(cnt > 0)

        self._install_multi_check_tree(tree, _update_btn, resize_check_col=False, stretch_cols=(1,))
        tree.itemChanged.connect(lambda _it, col: _update_btn() if col == 0 and not self._updating_checks else None)
        lay.addWidget(tree, 1)
        lay.addWidget(lbl_hint)

        filt_timer = QTimer(dlg)
        filt_timer.setSingleShot(True)

        def _apply_filter() -> None:
            terms = [t for t in filt.text().strip().lower().split() if t]
            for f, it in items:
                if not terms:
                    it.setHidden(False)
                    continue
                hay = f"{f.category_name} {f.name} {f.file_name} {f.version}".lower()
                it.setHidden(not all(t in hay for t in terms))

        filt_timer.timeout.connect(_apply_filter)
        filt.textChanged.connect(lambda: filt_timer.start(150))

        b_latest.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: by_item[id(it)].file_id == latest_main_id, _update_btn, visible_only=False))
        b_all_main.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: by_item[id(it)].category_name.upper() == "MAIN", _update_btn, visible_only=True))
        b_all_opt.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: by_item[id(it)].category_name.upper() == "OPTIONAL", _update_btn, visible_only=True))
        b_hl.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: it.isSelected(), _update_btn, visible_only=True, additive=True))
        b_all.clicked.connect(lambda: self._set_tree_checks(tree, lambda _it: True, _update_btn, visible_only=True))
        b_none.clicked.connect(lambda: self._set_tree_checks(tree, lambda _it: False, _update_btn, visible_only=False))

        result: dict[str, list[int]] = {"fids": []}
        brow = QHBoxLayout()
        brow.addStretch(1)
        b_skip = QPushButton("Skip Mod")
        b_skip.clicked.connect(dlg.reject)
        brow.addWidget(b_skip)

        def _accept() -> None:
            result["fids"] = [f.file_id for f, it in items if it.checkState(0) == Qt.CheckState.Checked]
            dlg.accept()

        b_go.clicked.connect(_accept)
        brow.addWidget(b_go)
        lay.addLayout(brow)
        _update_btn()

        if dlg.exec() == QDialog.DialogCode.Accepted:
            return result["fids"]
        return []

    def _run_batch_download(self, mod_ids: list[int], file_ids: list[int] | None, game: str | None = None) -> None:
        gm = game or self.cfg.game_domain
        key = self.cfg.effective_api_key()
        if not key:
            self._prompt_open_mods_in_browser(mod_ids, game=gm)
            return
        self.dl_progress.setValue(0)

        if file_ids is not None:
            pairs = [(mod_ids[0], fid) for fid in file_ids]
            self._download_selected_pairs(pairs, gm, key, pre_errors=[])
            return

        # Stage 1: fetch available MAIN/OPTIONAL/UPDATE files for each mod
        def _fetch_lists(report: Callable[[int, str], None]) -> tuple[list[tuple[int, list[ModFileInfo]]], list[str]]:
            fetched: list[tuple[int, list[ModFileInfo]]] = []
            errs: list[str] = []
            tot = max(1, len(mod_ids))
            for idx, mid in enumerate(mod_ids, start=1):
                report(int((idx - 1) * 100 / tot), f"Checking files for mod #{mid} ({idx}/{tot})...")
                try:
                    flist = list_mod_files(key, mid, gm)
                    if not flist:
                        errs.append(f"#{mid}: no files")
                        continue
                    fetched.append((mid, flist))
                except Exception as exc:
                    errs.append(f"#{mid}: {exc}")
            return fetched, errs

        def _lists_done(res: tuple[list[tuple[int, list[ModFileInfo]]], list[str]]) -> None:
            fetched, pre_errors = res
            pairs: list[tuple[int, int]] = []
            for mid, flist in fetched:
                active = [
                    f for f in flist
                    if f.category_name.upper() not in ("OLD_VERSION", "ARCHIVED", "REMOVED", "DELETED")
                ]
                candidates = active if active else flist
                if len(candidates) <= 1:
                    pairs.append((mid, candidates[0].file_id))
                else:
                    chosen_fids = self._show_nexus_file_choice_dialog(mid, flist)
                    for fid in chosen_fids:
                        pairs.append((mid, fid))

            if not pairs:
                msg = "No files selected to download."
                if pre_errors:
                    msg += "\n\nErrors:\n" + "\n".join(pre_errors[:8])
                QMessageBox.information(self, "Download Cancelled", msg)
                return
            self._download_selected_pairs(pairs, gm, key, pre_errors=pre_errors)

        self._run_bg(_fetch_lists, _lists_done, "Fetching mod file lists...", with_progress=True)

    def _download_selected_pairs(
        self,
        pairs: list[tuple[int, int]],
        gm: str,
        key: str,
        pre_errors: list[str] | None = None,
    ) -> None:
        dl_dir = Path(self.cfg.downloads_dir)
        data_dir = Path(self.cfg.game_data_dir)
        ini_path = Path(self.cfg.ini_path)
        auto_inst = self.chk_auto_install.isChecked()
        self.dl_progress.setValue(0)

        def _work(report: Callable[[int, str], None]) -> tuple[list[str], list[str], list[str], list[str], list[str], list[str], list[str], list[tuple[Path, ArchivePlan]]]:
            saved_names: list[str] = []
            installed_ba2s: list[str] = []
            installed_extra: list[str] = []
            backed_up_all: list[str] = []
            kept_configs_all: list[str] = []
            sidecar_all: list[str] = []
            errors: list[str] = list(pre_errors or [])
            pending_choices: list[tuple[Path, ArchivePlan]] = []

            total = max(1, len(pairs))
            for idx, (mid, fid) in enumerate(pairs, start=1):
                try:
                    url = get_download_url(key, mid, fid, gm)
                    saved = stream_download(
                        url, dl_dir, f"{gm}_{mid}_{fid}.zip",
                        progress_cb=lambda d, s, i=idx, t=total, m=mid: report(
                            int(((i - 1) + (d / s if s > 0 else 0.0)) * 100 / t),
                            f"[{i}/{t}] #{m}: {_format_bytes(d)}" + (f" / {_format_bytes(s)}" if s > 0 else ""),
                        ),
                    )
                    saved_names.append(saved.name)
                    if auto_inst and data_dir.is_dir():
                        plan = inspect_mod_archive(saved, game_data_dir=data_dir)
                        if plan.needs_choice:
                            emit("INFO", f"Queuing variant/config dialog for {saved.name} ({len(plan.entries)} files, {len(plan.variants)} variants)")
                            pending_choices.append((saved, plan))
                        else:
                            res = install_mod_archive_detailed(saved, data_dir)
                            installed_ba2s.extend(res.installed_ba2s)
                            installed_extra.extend(
                                res.installed_strings + res.installed_dlls + res.installed_configs + res.installed_data_files
                            )
                            backed_up_all.extend(res.backed_up_files)
                            kept_configs_all.extend(res.kept_existing_configs)
                            sidecar_all.extend(res.sidecar_configs)
                            if res.backed_up_files:
                                emit("INFO", f"Backed up {len(res.backed_up_files)} existing file(s) before installing {saved.name}")
                except Exception as exc:
                    emit_exception(f"Download/install failed for #{mid}/file {fid}", exc)
                    errors.append(f"#{mid}/file {fid}: {exc}")

            if auto_inst and installed_ba2s:
                try:
                    cur = read_archive_list(ini_path)
                    low = {x.lower() for x in cur}
                    merged = list(cur)
                    for n in installed_ba2s:
                        if n.lower() not in low:
                            merged.append(n)
                            low.add(n.lower())
                    write_archive_list(ini_path, merged, make_backup=True)
                except Exception as exc:
                    errors.append(f"Failed updating Custom INI ({ini_path.name}): {exc}")
            return saved_names, installed_ba2s, installed_extra, backed_up_all, kept_configs_all, sidecar_all, errors, pending_choices

        def _done(res: tuple[list[str], list[str], list[str], list[str], list[str], list[str], list[str], list[tuple[Path, ArchivePlan]]]) -> None:
            saved_names, installed, installed_extra, backed_up_all, kept_configs_all, sidecar_all, errors, pending_choices = res
            self.dl_progress.setValue(100)

            newly_added_ba2s: list[str] = []
            for saved_path, plan in pending_choices:
                picked_pair = self._show_archive_choice_dialog(plan, data_dir)
                if not picked_pair:
                    continue
                picked, cfg_policy = picked_pair
                try:
                    ir = install_mod_archive_detailed(
                        saved_path,
                        data_dir,
                        selected_rel_paths=picked,
                        config_policy=cfg_policy,
                    )
                    installed.extend(ir.installed_ba2s)
                    newly_added_ba2s.extend(ir.installed_ba2s)
                    installed_extra.extend(
                        ir.installed_strings + ir.installed_dlls + ir.installed_configs + ir.installed_data_files
                    )
                    backed_up_all.extend(ir.backed_up_files)
                    kept_configs_all.extend(ir.kept_existing_configs)
                    sidecar_all.extend(ir.sidecar_configs)
                except Exception as exc:
                    errors.append(f"{saved_path.name}: {exc}")

            if newly_added_ba2s:
                try:
                    cur = read_archive_list(ini_path)
                    low = {x.lower() for x in cur}
                    merged = list(cur)
                    for n in newly_added_ba2s:
                        if n.lower() not in low:
                            merged.append(n)
                            low.add(n.lower())
                    write_archive_list(ini_path, merged, make_backup=True)
                except Exception as exc:
                    errors.append(f"Failed updating Custom INI ({ini_path.name}): {exc}")

            if installed or installed_extra or backed_up_all or kept_configs_all:
                self._refresh_load_order()
                self._refresh_ba2_list()
                self._refresh_backups_view()
            lines = [f"Downloaded {len(saved_names)} archive(s)."]
            if installed:
                lines.append(f"Installed & enabled BA2s: {', '.join(installed[:12])}")
            if installed_extra:
                lines.append(f"Installed folders/files: {', '.join(installed_extra[:12])}" + (f" (+{len(installed_extra) - 12} more)" if len(installed_extra) > 12 else ""))
            if kept_configs_all:
                lines.append(f"Kept existing config(s): {', '.join(kept_configs_all[:8])}")
            if sidecar_all:
                lines.append(f"Saved incoming config copy as: {', '.join(sidecar_all[:8])}")
            if backed_up_all:
                lines.append(f"Backed up {len(backed_up_all)} existing file(s) to _OwlManager76_Backups/.")
            if errors:
                lines.append("Errors:\n" + "\n".join(errors[:8]))
            else:
                self._clear_browse_checks()
            QMessageBox.information(self, "Download Complete", "\n".join(lines))

        self._run_bg(_work, _done, "Starting Premium download...", with_progress=True)

    # ── View: LOAD ORDER ────────────────────────────────────────────────────

    def _build_load_order_view(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        self._section_header(lay, "LOAD ORDER & ARCHIVES", "Ctrl+A select all • Delete remove • Alt+Up/Down reorder • Big Save bar below")

        frow = QHBoxLayout()
        self.order_filter = QLineEdit()
        self.order_filter.setPlaceholderText("Filter active BA2s (150ms debounced)...")
        self.order_filter.textChanged.connect(lambda: self._order_filter_timer.start(150))
        frow.addWidget(self.order_filter, 1)
        b_clr = QPushButton("Clear")
        b_clr.clicked.connect(lambda: self.order_filter.setText(""))
        frow.addWidget(b_clr)
        lay.addLayout(frow)

        body = QHBoxLayout()
        self.order_list = QListWidget()
        self.order_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.order_list.setAlternatingRowColors(True)
        self.order_list.setFont(QFont("Consolas", 10))
        body.addWidget(self.order_list, 1)

        # Ctrl+A, Delete, Alt+Up/Down shortcuts
        QShortcut(QKeySequence("Ctrl+A"), self.order_list, self.order_list.selectAll)
        QShortcut(QKeySequence("Delete"), self.order_list, self._remove_selected_order)
        QShortcut(QKeySequence("Alt+Up"), self.order_list, lambda: self._move_order(-1))
        QShortcut(QKeySequence("Alt+Down"), self.order_list, lambda: self._move_order(1))

        btns = QVBoxLayout()
        for label, fn in (
            ("Move Up", lambda: self._move_order(-1)),
            ("Move Down", lambda: self._move_order(1)),
            ("Add BA2...", self._add_ba2_dialog),
            ("Install Archive...", self._install_local_archives_dialog),
            ("Add Unlisted", self._add_unlisted_ba2s),
            ("Remove Selected", self._remove_selected_order),
            ("Clean Missing", self._clean_missing_ba2s),
            ("Strip Vanilla", self._strip_vanilla_ba2s),
            ("Reload", self._refresh_load_order),
            ("Open INI", lambda: self._open_path(Path(self.cfg.ini_path))),
        ):
            b = QPushButton(label)
            b.clicked.connect(fn)
            btns.addWidget(b)
        self.btn_ro_toggle = QPushButton("Lock INI (RO)")
        self.btn_ro_toggle.clicked.connect(self._toggle_ini_ro)
        btns.addWidget(self.btn_ro_toggle)
        btns.addStretch(1)
        body.addLayout(btns)
        lay.addLayout(body, 1)

        # Big indicative Save Bar
        save_bar = QFrame()
        save_bar.setObjectName("saveBar")
        s_lay = QHBoxLayout(save_bar)
        s_lay.setContentsMargins(14, 10, 14, 10)
        self.order_target_pill = QLabel("● CUSTOM")
        self.order_target_pill.setObjectName("pillAccent")
        s_lay.addWidget(self.order_target_pill)
        self.order_dirty_lbl = QLabel("✓ Synced with disk")
        s_lay.addWidget(self.order_dirty_lbl, 1)
        self.btn_big_save_order = QPushButton("💾  SAVE → Fallout76Custom.ini")
        self.btn_big_save_order.setObjectName("btnBigSave")
        self.btn_big_save_order.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_big_save_order.clicked.connect(self._save_load_order)
        s_lay.addWidget(self.btn_big_save_order)
        lay.addWidget(save_bar)

        self._views["ini"] = page
        self.stack.addWidget(page)

    def _refresh_load_order(self) -> None:
        self._load_order = read_archive_list(Path(self.cfg.ini_path))
        self._render_load_order_list()
        self._set_order_dirty(False)
        ro = is_file_readonly(Path(self.cfg.ini_path))
        self.btn_ro_toggle.setText("Unlock INI (RO)" if ro else "Lock INI (RO)")

    def _render_load_order_list(self) -> None:
        flt = self.order_filter.text().strip().lower()
        data_dir = Path(self.cfg.game_data_dir)
        present = {p.name.lower() for p in list_ba2_files(data_dir)} if data_dir.is_dir() else set()
        sc = status_colors(self.pal)
        missing = 0
        self.order_list.clear()
        for name in self._load_order:
            is_miss = bool(present and name.lower() not in present)
            if is_miss:
                missing += 1
            if flt and flt not in name.lower():
                continue
            it = QListWidgetItem(name)
            if is_miss:
                it.setForeground(QColor(sc["MISSING"]))
                it.setToolTip("Missing from Data/ directory!")
            self.order_list.addItem(it)
        self._update_mods_pill()

    def _set_order_dirty(self, dirty: bool) -> None:
        self._order_dirty = dirty
        self._update_order_save_bar()

    def _update_order_save_bar(self) -> None:
        if not hasattr(self, "btn_big_save_order"):
            return
        ini_name = Path(self.cfg.ini_path).name
        ro_tag = " [RO]" if is_file_readonly(Path(self.cfg.ini_path)) else ""
        self.order_target_pill.setText(f"● CUSTOM ({ini_name}){ro_tag}")
        sc = status_colors(self.pal)
        if self._order_dirty:
            self.order_dirty_lbl.setText("● UNSAVED CHANGES — click Save to write with backup")
            self.order_dirty_lbl.setStyleSheet(f"color: {sc['WARN']}; font-weight: 700;")
            self.btn_big_save_order.setText(f"💾  SAVE {len(self._load_order)} BA2s → {ini_name}")
            self.btn_big_save_order.setObjectName("btnBigSaveDirty")
        else:
            self.order_dirty_lbl.setText("✓ Synced with disk")
            self.order_dirty_lbl.setStyleSheet(f"color: {sc['OK']}; font-weight: 600;")
            self.btn_big_save_order.setText(f"💾  SAVE → {ini_name}")
            self.btn_big_save_order.setObjectName("btnBigSave")
        self.btn_big_save_order.style().unpolish(self.btn_big_save_order)
        self.btn_big_save_order.style().polish(self.btn_big_save_order)

    def _move_order(self, delta: int) -> None:
        row = self.order_list.currentRow()
        if row < 0 or self.order_filter.text().strip():
            return
        nxt = row + delta
        if 0 <= nxt < len(self._load_order):
            self._load_order[row], self._load_order[nxt] = self._load_order[nxt], self._load_order[row]
            self._render_load_order_list()
            self.order_list.setCurrentRow(nxt)
            self._set_order_dirty(True)

    def _add_ba2_dialog(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Add BA2", self.cfg.game_data_dir, "Bethesda BA2 (*.ba2)")
        low = {x.lower() for x in self._load_order}
        added = 0
        for f in files:
            name = Path(f).name
            if name.lower() not in low:
                self._load_order.append(name)
                low.add(name.lower())
                added += 1
        if added:
            self._render_load_order_list()
            self._set_order_dirty(True)

    def _install_local_archives_dialog(self) -> None:
        """Install local .zip / .7z / .rar / .ba2 mod archives with normalization, config handling & backups."""
        data_dir = Path(self.cfg.game_data_dir)
        if not data_dir.is_dir():
            QMessageBox.warning(self, "Game Data Missing", "Configure your Fallout 76 Data folder in Setup first.")
            return
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Install Mod Archive(s)",
            self.cfg.downloads_dir,
            "Mod Archives (*.zip *.7z *.rar *.ba2);;All Files (*)",
        )
        if not files:
            return
        ini_path = Path(self.cfg.ini_path)
        installed_ba2s: list[str] = []
        installed_extra: list[str] = []
        backed_up: list[str] = []
        backup_stamps: list[str] = []
        kept_cfgs: list[str] = []
        sidecars: list[str] = []
        errors: list[str] = []
        for f in files:
            arch = Path(f)
            try:
                plan = inspect_mod_archive(arch, game_data_dir=data_dir)
                if plan.needs_choice or plan.existing_config_conflicts:
                    picked_pair = self._show_archive_choice_dialog(plan, data_dir)
                    if not picked_pair:
                        continue
                    picked, cfg_policy = picked_pair
                    ir = install_mod_archive_detailed(
                        arch,
                        data_dir,
                        selected_rel_paths=picked,
                        config_policy=cfg_policy,
                    )
                else:
                    ir = install_mod_archive_detailed(arch, data_dir)
                installed_ba2s.extend(ir.installed_ba2s)
                installed_extra.extend(
                    ir.installed_strings + ir.installed_dlls + ir.installed_configs + ir.installed_data_files
                )
                backed_up.extend(ir.backed_up_files)
                if ir.backup_stamp:
                    backup_stamps.append(ir.backup_stamp)
                kept_cfgs.extend(ir.kept_existing_configs)
                sidecars.extend(ir.sidecar_configs)
            except Exception as exc:
                emit_exception(f"Local archive install failed for {arch.name}", exc)
                errors.append(f"{arch.name}: {exc}")

        if installed_ba2s:
            try:
                cur = read_archive_list(ini_path)
                low = {x.lower() for x in cur}
                merged = list(cur)
                for n in installed_ba2s:
                    if n.lower() not in low:
                        merged.append(n)
                        low.add(n.lower())
                write_archive_list(ini_path, merged, make_backup=True)
            except Exception as exc:
                errors.append(f"Failed updating Custom INI ({ini_path.name}): {exc}")

        if installed_ba2s or installed_extra or backed_up or kept_cfgs:
            self._refresh_load_order()
            self._refresh_ba2_list()
            self._refresh_backups_view()

        lines: list[str] = []
        if installed_ba2s:
            lines.append(f"Installed & enabled BA2s: {', '.join(installed_ba2s[:12])}")
        if installed_extra:
            lines.append(f"Installed folders/files: {', '.join(installed_extra[:12])}" + (f" (+{len(installed_extra) - 12} more)" if len(installed_extra) > 12 else ""))
        if kept_cfgs:
            lines.append(f"Kept existing config(s): {', '.join(kept_cfgs[:8])}")
        if sidecars:
            lines.append(f"Saved incoming config copy as: {', '.join(sidecars[:8])}")
        if backed_up:
            st_lbl = f" ({', '.join(backup_stamps[:3])})" if backup_stamps else ""
            lines.append(f"Backed up {len(backed_up)} existing file(s) to _OwlManager76_Backups/{st_lbl}.")
        if errors:
            lines.append("Errors:\n" + "\n".join(errors[:8]))
        if lines:
            QMessageBox.information(self, "Archive Install Complete", "\n".join(lines))

    def _add_unlisted_ba2s(self) -> None:
        unlisted = find_unlisted_archives(Path(self.cfg.game_data_dir), self._load_order)
        if not unlisted:
            QMessageBox.information(self, "All Listed", "No unlisted non-vanilla .ba2 files in Data/.")
            return
        self._load_order.extend(unlisted)
        self._render_load_order_list()
        self._set_order_dirty(True)

    def _remove_selected_order(self) -> None:
        sel = [it.text() for it in self.order_list.selectedItems()]
        if not sel:
            return
        sel_low = {s.lower() for s in sel}
        self._load_order = [x for x in self._load_order if x.lower() not in sel_low]
        self._render_load_order_list()
        self._set_order_dirty(True)

    def _clean_missing_ba2s(self) -> None:
        kept, removed = remove_missing_archives(Path(self.cfg.game_data_dir), self._load_order)
        if not removed:
            QMessageBox.information(self, "Clean", "No missing entries.")
            return
        if QMessageBox.question(self, "Remove Missing?", f"Remove {len(removed)} missing BA2(s)?") == QMessageBox.StandardButton.Yes:
            self._load_order = kept
            self._render_load_order_list()
            self._set_order_dirty(True)

    def _strip_vanilla_ba2s(self) -> None:
        kept, removed = remove_game_archives(self._load_order)
        if not removed:
            QMessageBox.information(self, "Clean", "No vanilla 'SeventySix - *' archives found.")
            return
        self._load_order = kept
        self._render_load_order_list()
        self._set_order_dirty(True)

    def _toggle_ini_ro(self) -> None:
        p = Path(self.cfg.ini_path)
        if not p.is_file():
            return
        new_ro = not is_file_readonly(p)
        set_file_readonly(p, new_ro)
        self.btn_ro_toggle.setText("Unlock INI (RO)" if new_ro else "Lock INI (RO)")
        self._update_order_save_bar()
        self._refresh_target_ini_badges()

    def _save_load_order(self) -> None:
        p = Path(self.cfg.ini_path)
        try:
            bak = write_archive_list(p, self._load_order, make_backup=True)
        except Exception as exc:
            QMessageBox.critical(self, "Save Failed", str(exc))
            return
        self._set_order_dirty(False)
        emit("OK", f"Saved {len(self._load_order)} BA2s to {p.name}" + (f" (backup: {bak.name})" if bak else ""))
        self._refresh_home_cards()

    # ── View: INI TWEAKS (EASY graphical + ADVANCED sortable tree) ──────────

    def _build_ini_tweaks_view(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        self._tweaks_title_lbl, self._tweaks_sub_lbl = self._section_header(
            lay, "INI TWEAKS & PRESETS", "CUSTOM / PREFS switcher • Column sorting • Ctrl+A & Delete clearing • Easy / Advanced"
        )

        # Distinctive CUSTOM vs PREFS switcher bar (hidden in Easy mode)
        self.tweaks_target_bar = QWidget()
        tbar = QHBoxLayout(self.tweaks_target_bar)
        tbar.setContentsMargins(0, 0, 0, 0)
        tbar.addWidget(QLabel("Target INI:"))
        self.btn_tgt_custom = QPushButton("●  CUSTOM")
        self.btn_tgt_custom.clicked.connect(lambda: self._switch_tweaks_target("custom"))
        tbar.addWidget(self.btn_tgt_custom)
        self.btn_tgt_prefs = QPushButton("●  PREFS")
        self.btn_tgt_prefs.clicked.connect(lambda: self._switch_tweaks_target("prefs"))
        tbar.addWidget(self.btn_tgt_prefs)
        self.lbl_tgt_path = QLabel("")
        self.lbl_tgt_path.setFont(QFont("Consolas", 9))
        tbar.addWidget(self.lbl_tgt_path, 1)
        self.lbl_twk_ro = QLabel("✓ WRITABLE")
        tbar.addWidget(self.lbl_twk_ro)
        lay.addWidget(self.tweaks_target_bar)

        # Stacked EASY (index 0) vs ADVANCED (index 1)
        self.tweaks_mode_stack = QStackedWidget()
        lay.addWidget(self.tweaks_mode_stack, 1)

        # ── EASY graphical icon-driven panel (Live Viewport + 4 sub-tabs + dirty-aware Save bar) ──
        easy_shell = QWidget()
        es_lay = QVBoxLayout(easy_shell)
        es_lay.setContentsMargins(2, 4, 2, 2)
        es_lay.setSpacing(8)

        # Always-visible Real-Time Fallout 76 Viewport Stage
        self.live_preview_frame = QFrame()
        self.live_preview_frame.setObjectName("livePreviewFrame")
        lpf_lay = QVBoxLayout(self.live_preview_frame)
        lpf_lay.setContentsMargins(0, 0, 0, 0)
        lpf_lay.setSpacing(0)

        prev_tb = QWidget()
        prev_tb.setObjectName("previewToolbar")
        ptb = QHBoxLayout(prev_tb)
        ptb.setContentsMargins(10, 6, 10, 6)
        ptb.setSpacing(6)
        ptb.addWidget(QLabel("LIVE VIEW:"))
        self._preview_scene_btns: dict[str, QPushButton] = {}
        for sc_key, sc_lbl in SCENE_CHOICES:
            sb = QPushButton(sc_lbl)
            sb.setObjectName("previewSceneBtnActive" if sc_key == "day" else "previewSceneBtn")
            sb.setCursor(Qt.CursorShape.PointingHandCursor)
            sb.clicked.connect(lambda _c=False, k=sc_key: self._set_preview_scene(k))
            ptb.addWidget(sb)
            self._preview_scene_btns[sc_key] = sb
        ptb.addStretch(1)
        self.btn_compare_vanilla = QPushButton("Compare Vanilla")
        self.btn_compare_vanilla.setCheckable(True)
        self.btn_compare_vanilla.setObjectName("previewSceneBtn")
        self.btn_compare_vanilla.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_compare_vanilla.toggled.connect(self._toggle_compare_vanilla)
        ptb.addWidget(self.btn_compare_vanilla)

        self.btn_toggle_diff = QPushButton("Show INI Diff")
        self.btn_toggle_diff.setCheckable(True)
        self.btn_toggle_diff.setObjectName("previewSceneBtn")
        self.btn_toggle_diff.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_diff.toggled.connect(self._toggle_live_diff)
        ptb.addWidget(self.btn_toggle_diff)
        lpf_lay.addWidget(prev_tb)

        self.live_preview = Fallout76LivePreviewWidget()
        lpf_lay.addWidget(self.live_preview)

        prev_tel = QWidget()
        prev_tel.setObjectName("previewTelemetryBar")
        ptel = QHBoxLayout(prev_tel)
        ptel.setContentsMargins(10, 5, 10, 6)
        ptel.setSpacing(6)
        self.lbl_prev_fps = QLabel("Est. FPS Headroom: —")
        self.lbl_prev_fps.setObjectName("previewMetricPill")
        self.lbl_prev_clarity = QLabel("Clarity: —")
        self.lbl_prev_clarity.setObjectName("previewMetricPill")
        self.lbl_prev_fov = QLabel("FOV: —")
        self.lbl_prev_fov.setObjectName("previewMetricPill")
        self.lbl_prev_chips = QLabel("")
        self.lbl_prev_chips.setObjectName("mutedLabel")
        ptel.addWidget(self.lbl_prev_fps)
        ptel.addWidget(self.lbl_prev_clarity)
        ptel.addWidget(self.lbl_prev_fov)
        ptel.addWidget(self.lbl_prev_chips, 1)
        lpf_lay.addWidget(prev_tel)

        self.live_diff_box = QPlainTextEdit()
        self.live_diff_box.setObjectName("liveDiffBox")
        self.live_diff_box.setReadOnly(True)
        self.live_diff_box.setMaximumHeight(112)
        self.live_diff_box.setVisible(False)
        lpf_lay.addWidget(self.live_diff_box)

        self.easy_look_tabs = QTabWidget()
        self.easy_look_tabs.setObjectName("easySubTabs")

        self.easy_preview_splitter = QSplitter(Qt.Orientation.Vertical)
        self.easy_preview_splitter.setChildrenCollapsible(False)
        self.easy_preview_splitter.addWidget(self.live_preview_frame)
        self.easy_preview_splitter.addWidget(self.easy_look_tabs)
        self.easy_preview_splitter.setStretchFactor(0, 0)
        self.easy_preview_splitter.setStretchFactor(1, 1)
        self.easy_preview_splitter.setSizes([300, 400])
        es_lay.addWidget(self.easy_preview_splitter, 1)

        # Sub-tab 1: Quick Presets (hover previews live in viewport!)
        tab_presets = QWidget()
        elay = QVBoxLayout(tab_presets)
        elay.setContentsMargins(8, 12, 8, 8)
        elay.setSpacing(12)

        preset_head = QLabel("Hover a preset to preview it live above — click to apply")
        preset_head.setObjectName("mutedLabel")
        elay.addWidget(preset_head)

        pgrid = QGridLayout()
        pgrid.setSpacing(12)
        all_pfs = list(self._presets_dir.glob("*.ini")) if self._presets_dir.is_dir() else []
        self._preset_files = sorted(all_pfs, key=lambda p: (0 if p.stem.lower().startswith("featured") else 1, p.stem.lower()))
        self._preset_hover_cards: dict[int, tuple[str, Path]] = {}
        preset_meta = {
            "featured": ("star", "Featured", "All optimizations (0 risk)", "easyFeaturedPresetCard", "btnEasyAmber"),
            "performance": ("rocket", "Max FPS", "Smooth & fast", "easyPresetCard_perf", "easyPickBtn"),
            "full": ("spark", "Full Setup", "Balanced tweaks", "easyPresetCard_full", "easyPickBtn"),
            "camera": ("gamepad", "Wide View", "Crisp controls", "easyPresetCard_cam", "easyPickBtn"),
            "visuals": ("eye", "Clean Look", "Clear screen", "easyPresetCard_vis", "easyPickBtn"),
            "prefs": ("shield", "Safe Defaults", "Gentle QoL", "easyPresetCard_prefs", "easyPickBtn"),
        }
        for idx, pf in enumerate(self._preset_files):
            stem_low = pf.stem.lower()
            is_feat = stem_low.startswith("featured")
            ico_k, label, caption, card_obj, btn_obj = next(
                (v for k, v in preset_meta.items() if k in stem_low),
                ("star", pf.stem.replace("owlyyy_", "").replace("_", " ").title(), "One-click preset", "easyPresetCard", "easyPickBtn"),
            )
            pcard = QFrame()
            pcard.setObjectName(card_obj)
            pcard.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
            pcard.installEventFilter(self)
            self._preset_hover_cards[id(pcard)] = (label, pf)
            pcl = QVBoxLayout(pcard)
            pcl.setContentsMargins(14, 14, 14, 12)
            pcl.setSpacing(6)
            if is_feat:
                fb = QLabel("★ RECOMMENDED")
                fb.setObjectName("easyFeaturedBadge")
                pcl.addWidget(fb, alignment=Qt.AlignmentFlag.AlignHCenter)
            pico = QLabel()
            pico.setPixmap(_easy_qpix(ico_k, size=44 if is_feat else 40))
            pico.setFixedSize(44 if is_feat else 40, 44 if is_feat else 40)
            pcl.addWidget(pico, alignment=Qt.AlignmentFlag.AlignHCenter)
            plbl = QLabel(label)
            plbl.setObjectName("easyModTitle")
            plbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pcl.addWidget(plbl)
            pcap = QLabel(caption)
            pcap.setObjectName("mutedLabel")
            pcap.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pcl.addWidget(pcap)
            pb = QPushButton("Apply Featured" if is_feat else "Apply")
            pb.setObjectName(btn_obj)
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.clicked.connect(lambda _c=False, p=pf: self._merge_preset_file(p))
            pcl.addWidget(pb)
            pgrid.addWidget(pcard, idx // 3, idx % 3)
        for c_i in range(3):
            pgrid.setColumnStretch(c_i, 1)
        elay.addLayout(pgrid)
        elay.addStretch(1)
        self.easy_look_tabs.addTab(_make_scroll(tab_presets), _easy_qicon("star", size=18), "Presets")

        # Sub-tab 2: Display & Quality (Prefs INI + Camera FOV)
        tab_display = QWidget()
        disp_lay = QVBoxLayout(tab_display)
        disp_lay.setContentsMargins(8, 12, 8, 8)
        disp_lay.setSpacing(14)

        # Display & Resolution card (writes directly to Fallout76Prefs.ini / Project76Prefs.ini)
        disp_card = QFrame()
        disp_card.setObjectName("easyStepCard")
        dcl = QVBoxLayout(disp_card)
        dcl.setContentsMargins(16, 14, 16, 14)
        dcl.setSpacing(10)
        d_top = QHBoxLayout()
        d_top.setSpacing(12)
        dico = QLabel()
        dico.setPixmap(_easy_qpix("monitor", size=40))
        dico.setFixedSize(40, 40)
        d_top.addWidget(dico)
        dtxt = QVBoxLayout()
        dtxt.setSpacing(1)
        dt = QLabel("Display & Resolution")
        dt.setObjectName("easyModTitle")
        dtxt.addWidget(dt)
        self.easy_prefs_badge = QLabel("Saved to Prefs INI")
        self.easy_prefs_badge.setObjectName("mutedLabel")
        dtxt.addWidget(self.easy_prefs_badge)
        d_top.addLayout(dtxt, 1)
        dcl.addLayout(d_top)

        d_row = QHBoxLayout()
        d_row.setSpacing(8)
        d_row.addWidget(QLabel("Resolution:"))
        self.easy_res_combo = QComboBox()
        self._res_presets = [
            ("Keep Current", None, None),
            ("1280 × 720 (HD)", 1280, 720),
            ("1600 × 900", 1600, 900),
            ("1920 × 1080 (FHD)", 1920, 1080),
            ("2560 × 1080 (UW)", 2560, 1080),
            ("2560 × 1440 (QHD)", 2560, 1440),
            ("3440 × 1440 (UWQHD)", 3440, 1440),
            ("3840 × 2160 (4K)", 3840, 2160),
            ("Custom", -1, -1),
        ]
        for rlbl, _rw, _rh in self._res_presets:
            self.easy_res_combo.addItem(rlbl)
        self.easy_res_combo.currentIndexChanged.connect(self._on_easy_res_preset_changed)
        d_row.addWidget(self.easy_res_combo)

        self.easy_res_w = QSpinBox()
        self.easy_res_w.setRange(640, 7680)
        self.easy_res_w.setValue(1920)
        self.easy_res_w.setSuffix(" px")
        self.easy_res_w.setToolTip("iSize W (Prefs INI)")
        self.easy_res_w.valueChanged.connect(lambda _v: self._update_live_preview())
        self.easy_res_h = QSpinBox()
        self.easy_res_h.setRange(480, 4320)
        self.easy_res_h.setValue(1080)
        self.easy_res_h.setSuffix(" px")
        self.easy_res_h.setToolTip("iSize H (Prefs INI)")
        self.easy_res_h.valueChanged.connect(lambda _v: self._update_live_preview())
        d_row.addWidget(self.easy_res_w)
        d_row.addWidget(QLabel("×"))
        d_row.addWidget(self.easy_res_h)
        d_row.addStretch(1)
        dcl.addLayout(d_row)

        d_row2 = QHBoxLayout()
        d_row2.setSpacing(8)
        d_row2.addWidget(QLabel("Window Mode:"))
        self.easy_win_mode = QComboBox()
        self.easy_win_mode.addItems(["Keep Current", "Borderless Fullscreen", "Exclusive Fullscreen", "Windowed"])
        self.easy_win_mode.currentTextChanged.connect(lambda _t: self._update_live_preview())
        d_row2.addWidget(self.easy_win_mode)
        d_row2.addSpacing(12)
        d_row2.addWidget(QLabel("Texture Filtering:"))
        self.easy_aniso_combo = QComboBox()
        self.easy_aniso_combo.addItems(["Keep Current", "2×", "4×", "8×", "16×"])
        self.easy_aniso_combo.currentTextChanged.connect(lambda _t: self._update_live_preview())
        d_row2.addWidget(self.easy_aniso_combo)
        d_row2.addStretch(1)
        dcl.addLayout(d_row2)
        disp_lay.addWidget(disp_card)

        # FOV visual card
        fov_card = QFrame()
        fov_card.setObjectName("easyStepCard")
        fl = QHBoxLayout(fov_card)
        fl.setContentsMargins(16, 14, 16, 14)
        fl.setSpacing(14)
        fico = QLabel()
        fico.setPixmap(_easy_qpix("eye", size=40))
        fico.setFixedSize(40, 40)
        fl.addWidget(fico)
        ftxt = QVBoxLayout()
        ft = QLabel("View Width")
        ft.setObjectName("easyModTitle")
        ftxt.addWidget(ft)
        fs = QLabel("How wide your camera sees")
        fs.setObjectName("mutedLabel")
        ftxt.addWidget(fs)
        fl.addLayout(ftxt)
        self.easy_fov_slider = QSlider(Qt.Orientation.Horizontal)
        self.easy_fov_slider.setRange(70, 120)
        self.easy_fov_slider.setValue(95)
        self.easy_fov_lbl = QLabel("95°")
        self.easy_fov_lbl.setObjectName("easyStepTitle")
        self.easy_fov_lbl.setFixedWidth(48)
        self.easy_fov_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.easy_fov_slider.valueChanged.connect(self._on_easy_fov_changed)
        fl.addWidget(self.easy_fov_slider, 1)
        fl.addWidget(self.easy_fov_lbl)
        disp_lay.addWidget(fov_card)

        # Shadow Quality pill selector card
        sh_card = QFrame()
        sh_card.setObjectName("easyStepCard")
        sl = QHBoxLayout(sh_card)
        sl.setContentsMargins(16, 14, 16, 14)
        sl.setSpacing(14)
        sico = QLabel()
        sico.setPixmap(_easy_qpix("sun", size=40))
        sico.setFixedSize(40, 40)
        sl.addWidget(sico)
        stxt = QVBoxLayout()
        st = QLabel("Shadows")
        st.setObjectName("easyModTitle")
        stxt.addWidget(st)
        ss = QLabel("Lower gives extra speed")
        ss.setObjectName("mutedLabel")
        stxt.addWidget(ss)
        sl.addLayout(stxt)
        sl.addStretch(1)
        self.easy_shadow_combo = QComboBox()
        self.easy_shadow_combo.addItems(["Keep Current", "Low (1024 / 20k)", "Balanced (2048 / 60k)", "High (2048 / 90k)", "Ultra (4096 / 120k)"])
        self.easy_shadow_combo.setVisible(False)
        self._shadow_pills: dict[str, QPushButton] = {}
        for short_l, full_l in (
            ("Keep", "Keep Current"),
            ("Low", "Low (1024 / 20k)"),
            ("Balanced", "Balanced (2048 / 60k)"),
            ("High", "High (2048 / 90k)"),
            ("Ultra", "Ultra (4096 / 120k)"),
        ):
            sb = QPushButton(short_l)
            sb.setObjectName("easyPickBtnActive" if short_l == "Keep" else "easyPickBtn")
            sb.setCursor(Qt.CursorShape.PointingHandCursor)
            sb.clicked.connect(lambda _c=False, flv=full_l: self._set_easy_shadow(flv))
            sl.addWidget(sb)
            self._shadow_pills[full_l] = sb
        disp_lay.addWidget(sh_card)
        disp_lay.addStretch(1)
        self.easy_look_tabs.addTab(_make_scroll(tab_display), _easy_qicon("monitor", size=18), "Display & Quality")

        # Sub-tab 3: Simple Switches
        tab_switches = QWidget()
        sw_lay = QVBoxLayout(tab_switches)
        sw_lay.setContentsMargins(8, 12, 8, 8)
        sw_lay.setSpacing(12)

        sw_head = QLabel("Toggle gameplay & visual options — saved automatically with backups")
        sw_head.setObjectName("mutedLabel")
        sw_lay.addWidget(sw_head)

        tgrid = QGridLayout()
        tgrid.setSpacing(10)
        self.easy_toggles: dict[str, tuple[str, str, str, str, QCheckBox]] = {}
        self._easy_toggle_cards: dict[str, tuple[QFrame, QPushButton]] = {}
        toggle_defs = [
            ("skip_intro", "film", "General", "sIntroSequence", "", "BGSLogo.bik", "Skip Intro", "Jump straight to menu"),
            ("vsync_off", "rocket", "Display", "iPresentInterval", "0", "1", "Fast Framerate", "Remove framerate lock"),
            ("vol_off", "sun", "Display", "bVolumetricLightingEnable", "0", "1", "No Godrays", "Big GPU FPS boost"),
            ("fog_off", "eye", "Weather", "bFogEnabled", "0", "1", "Clear Valley Fog", "Sharper long-range view"),
            ("grass_off", "leaf", "Grass", "bAllowCreateGrass", "0", "1", "Less Grass", "Cleaner ground & boost"),
            ("dof_off", "eye", "ImageSpace", "bDoDepthOfField", "0", "1", "Sharp Focus", "No distant blur"),
            ("mb_off", "spark", "ImageSpace", "bMBEnable", "0", "1", "No Motion Blur", "Crisper turning"),
            ("flare_off", "sun", "ImageSpace", "bLensFlare", "0", "1", "No Glare", "Turn off lens flare"),
            ("blood_off", "droplet", "ScreenSplatter", "bBloodSplatterEnabled", "0", "1", "Clean Screen", "No screen splatter"),
            ("raw_mouse", "mouse", "Controls", "bMouseAcceleration", "0", "1", "Crisp Mouse", "Steady aim feel"),
            ("pa_clean", "shield", "MAIN", "bEnablePowerArmorHUD", "0", "1", "Clean PA HUD", "Standard HUD in Power Armor"),
            ("quickboy", "pipboy", "Pipboy", "bQuickboyMode", "1", "0", "Quick Pip-Boy", "See-through wrist menu"),
            ("no_scanlines", "monitor", "InterfaceFX", "bEnableScanlinesPipboy", "0", "1", "No Scanlines", "Crisp Pip-Boy screen"),
            ("no_flicker", "spark", "Pipboy", "bEnableFlickerPipboy", "0", "1", "No Flicker", "Steady Pip-Boy brightness"),
            ("freecam", "camera", "Workshop", "bWorkshopStartInFreeCamera", "1", "0", "Free Build Cam", "Easy camp building"),
        ]
        for idx, (tid, ico_k, sec, k, on_v, off_v, title_txt, sub_txt) in enumerate(toggle_defs):
            tcard = QFrame()
            tcard.setObjectName("easyToggleCard")
            tl = QHBoxLayout(tcard)
            tl.setContentsMargins(12, 10, 12, 10)
            tl.setSpacing(10)
            tico = QLabel()
            tico.setPixmap(_easy_qpix(ico_k, size=36))
            tico.setFixedSize(36, 36)
            tl.addWidget(tico)
            ttxt = QVBoxLayout()
            ttxt.setSpacing(1)
            tn = QLabel(title_txt)
            tn.setObjectName("easyModTitle")
            ttxt.addWidget(tn)
            ts = QLabel(sub_txt)
            ts.setObjectName("mutedLabel")
            ttxt.addWidget(ts)
            tl.addLayout(ttxt, 1)
            cb = QCheckBox()
            cb.setVisible(False)
            pill = QPushButton("OFF")
            pill.setObjectName("easyTogglePillOff")
            pill.setCursor(Qt.CursorShape.PointingHandCursor)
            pill.setFixedWidth(68)
            pill.clicked.connect(lambda _c=False, cbox=cb, t_id=tid: self._flip_easy_toggle(t_id, cbox))
            cb.toggled.connect(lambda state, t_id=tid: self._paint_easy_toggle(t_id, state))
            tl.addWidget(pill)
            tgrid.addWidget(tcard, idx // 2, idx % 2)
            self.easy_toggles[tid] = (sec, k, on_v, off_v, cb)
            self._easy_toggle_cards[tid] = (tcard, pill)
        sw_lay.addLayout(tgrid)
        sw_lay.addStretch(1)
        self.easy_look_tabs.addTab(_make_scroll(tab_switches), _easy_qicon("look", size=18), "Switches")

        # Sub-tab 4: HUD & Pip-Boy Color Studio (live RGB sliders + swatches!)
        tab_hud = QWidget()
        hud_lay = QVBoxLayout(tab_hud)
        hud_lay.setContentsMargins(8, 12, 8, 8)
        hud_lay.setSpacing(12)

        pb_card = QFrame()
        pb_card.setObjectName("easyStepCard")
        pbl = QVBoxLayout(pb_card)
        pbl.setContentsMargins(16, 14, 16, 14)
        pbl.setSpacing(10)
        pb_title = QLabel("Pip-Boy & Quick-Boy Color (Prefs INI)")
        pb_title.setObjectName("easyModTitle")
        pbl.addWidget(pb_title)
        pb_sub = QLabel("Writes [Pipboy] fPipboyEffectColorR/G/B into Prefs INI — updates the live viewport instantly.")
        pb_sub.setObjectName("mutedLabel")
        pbl.addWidget(pb_sub)

        sw_row = QHBoxLayout()
        sw_row.setSpacing(8)
        self._pipboy_swatch_btns: list[tuple[tuple[float, float, float], QPushButton]] = []
        for s_name, s_rgb in PIPBOY_COLOR_PRESETS:
            sb = QPushButton(s_name)
            sb.setObjectName("pipboySwatchBtn")
            sb.setCursor(Qt.CursorShape.PointingHandCursor)
            sb.clicked.connect(lambda _c=False, rgb=s_rgb: self._set_pipboy_rgb(rgb))
            sw_row.addWidget(sb)
            self._pipboy_swatch_btns.append((s_rgb, sb))
        sw_row.addStretch(1)
        pbl.addLayout(sw_row)

        self._pipboy_sliders: dict[str, tuple[QSlider, QLabel]] = {}
        for ch_key, ch_lbl, init_val in (("r", "Red", 10), ("g", "Green", 100), ("b", "Blue", 9)):
            crow = QHBoxLayout()
            cl = QLabel(f"{ch_lbl}:")
            cl.setFixedWidth(48)
            sl_c = QSlider(Qt.Orientation.Horizontal)
            sl_c.setRange(0, 100)
            sl_c.setValue(init_val)
            vl = QLabel(f"{init_val / 100.0:.2f}")
            vl.setFixedWidth(42)
            vl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            sl_c.valueChanged.connect(lambda v, lbl_w=vl: self._on_pipboy_slider_changed(v, lbl_w))
            crow.addWidget(cl)
            crow.addWidget(sl_c, 1)
            crow.addWidget(vl)
            pbl.addLayout(crow)
            self._pipboy_sliders[ch_key] = (sl_c, vl)
        hud_lay.addWidget(pb_card)

        # Quick HUD toggles mirrored withSwitches tab state
        hud_note = QLabel("Quick-Boy, Clean Power Armor HUD, Scanlines, and Flicker switches are synchronized with the Switches tab.")
        hud_note.setObjectName("mutedLabel")
        hud_note.setWordWrap(True)
        hud_lay.addWidget(hud_note)
        hud_lay.addStretch(1)
        self.easy_look_tabs.addTab(_make_scroll(tab_hud), _easy_qicon("pipboy", size=18), "HUD & Pip-Boy")

        # Sticky Dirty-Aware Save Bar visible across all Easy Game Look sub-tabs
        save_bar = QFrame()
        save_bar.setObjectName("stickyActionBar")
        save_easy_row = QHBoxLayout(save_bar)
        save_easy_row.setContentsMargins(16, 10, 16, 10)
        self.easy_dirty_badge = QLabel("✓ Synced")
        self.easy_dirty_badge.setObjectName("syncedBadge")
        save_easy_row.addWidget(self.easy_dirty_badge)
        self.easy_look_targets_lbl = QLabel("")
        self.easy_look_targets_lbl.setObjectName("mutedLabel")
        self.easy_look_targets_lbl.setWordWrap(True)
        save_easy_row.addWidget(self.easy_look_targets_lbl, 1)
        b_reset_easy = QPushButton("Reset to Disk")
        b_reset_easy.setCursor(Qt.CursorShape.PointingHandCursor)
        b_reset_easy.clicked.connect(self._sync_easy_tweaks_from_ini)
        save_easy_row.addWidget(b_reset_easy)
        b_apply_easy = QPushButton("  Save Changes (Custom + Prefs INI)")
        b_apply_easy.setIcon(_easy_qicon("check", size=20))
        b_apply_easy.setIconSize(QSize(20, 20))
        b_apply_easy.setObjectName("btnEasyPrimary")
        b_apply_easy.setCursor(Qt.CursorShape.PointingHandCursor)
        b_apply_easy.clicked.connect(self._apply_easy_tweaks)
        save_easy_row.addWidget(b_apply_easy)
        es_lay.addWidget(save_bar)
        self.tweaks_mode_stack.addWidget(easy_shell)

        # ── ADVANCED sortable flat table (with Ctrl+A + Delete clearing!) ──
        adv = QWidget()
        alay = QVBoxLayout(adv)
        alay.setContentsMargins(0, 0, 0, 0)
        alay.setSpacing(6)

        prow = QHBoxLayout()
        prow.addWidget(QLabel("Preset:"))
        self.preset_combo = QComboBox()
        self.preset_combo.addItems([p.name for p in self._preset_files])
        self.preset_combo.setMinimumWidth(220)
        prow.addWidget(self.preset_combo)
        b_ap = QPushButton("Apply Preset")
        b_ap.setObjectName("btnAccent")
        b_ap.clicked.connect(lambda: self._merge_preset_file(self._presets_dir / self.preset_combo.currentText()) if self.preset_combo.currentText() else None)
        prow.addWidget(b_ap)
        prow.addStretch(1)
        b_imp = QPushButton("Import (.ini)...")
        b_imp.clicked.connect(self._import_ini_dialog)
        prow.addWidget(b_imp)
        b_exp = QPushButton("Export (.ini)...")
        b_exp.clicked.connect(self._export_ini_dialog)
        prow.addWidget(b_exp)
        b_rel = QPushButton("Reload")
        b_rel.clicked.connect(self._refresh_ini_tweaks)
        prow.addWidget(b_rel)
        self.btn_adv_preview = QPushButton("Live Preview")
        self.btn_adv_preview.setCheckable(True)
        self.btn_adv_preview.setObjectName("previewSceneBtn")
        self.btn_adv_preview.toggled.connect(self._toggle_adv_preview)
        prow.addWidget(self.btn_adv_preview)
        alay.addLayout(prow)

        self.adv_live_preview = Fallout76LivePreviewWidget()
        self.adv_live_preview.setMinimumHeight(196)
        self.adv_live_preview.setVisible(False)

        frow = QHBoxLayout()
        self.ini_filter = QLineEdit()
        self.ini_filter.setPlaceholderText("Multi-word search (section, key, value, default, description)...")
        self.ini_filter.textChanged.connect(lambda: self._ini_search_timer.start(150))
        frow.addWidget(self.ini_filter, 1)

        self.ini_cat_combo = QComboBox()
        self.ini_cat_combo.addItem("All Categories")
        self.ini_cat_combo.setMinimumWidth(160)
        self.ini_cat_combo.currentTextChanged.connect(lambda _t: self._render_ini_tweaks_tree())
        frow.addWidget(self.ini_cat_combo)

        self.ini_status_combo = QComboBox()
        self.ini_status_combo.addItems(["All", "DESCRIBED", "RISK", "WARN", "DEFAULT", "OPTIMAL", "CUSTOM"])
        self.ini_status_combo.currentTextChanged.connect(lambda _t: self._render_ini_tweaks_tree())
        frow.addWidget(self.ini_status_combo)

        self.chk_show_all_ini = QCheckBox("Force Show All")
        self.chk_show_all_ini.setChecked(True)
        self.chk_show_all_ini.stateChanged.connect(self._render_ini_tweaks_tree)
        frow.addWidget(self.chk_show_all_ini)
        alay.addLayout(frow)

        # Flat sortable QTreeWidget so clicking ANY column sorts cleanly!
        self.ini_tree = QTreeWidget()
        self.ini_tree.setColumnCount(6)
        self.ini_tree.setHeaderLabels(["Section", "Key", "Current", "Status", "Recommended", "Description"])
        self.ini_tree.setAlternatingRowColors(True)
        self.ini_tree.setRootIsDecorated(False)
        self.ini_tree.setSortingEnabled(True)
        self.ini_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        hdr = self.ini_tree.header()
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        hdr.setStretchLastSection(False)
        self.ini_tree.itemDoubleClicked.connect(lambda _it, _c: self._edit_selected_ini_key())

        self.adv_preview_splitter = QSplitter(Qt.Orientation.Vertical)
        self.adv_preview_splitter.setChildrenCollapsible(False)
        self.adv_preview_splitter.addWidget(self.adv_live_preview)
        self.adv_preview_splitter.addWidget(self.ini_tree)
        self.adv_preview_splitter.setStretchFactor(0, 0)
        self.adv_preview_splitter.setStretchFactor(1, 1)
        self.adv_preview_splitter.setSizes([220, 420])
        alay.addWidget(self.adv_preview_splitter, 1)

        QShortcut(QKeySequence("Ctrl+A"), self.ini_tree, self.ini_tree.selectAll)
        QShortcut(QKeySequence("Delete"), self.ini_tree, self._delete_selected_ini_keys)

        af = QHBoxLayout()
        self.lbl_ini_counts = QLabel("0 keys")
        self.lbl_ini_counts.setObjectName("mutedLabel")
        af.addWidget(self.lbl_ini_counts, 1)
        b_add_k = QPushButton("+ Add Key...")
        b_add_k.clicked.connect(self._add_ini_key_dialog)
        af.addWidget(b_add_k)
        b_del_k = QPushButton("Delete Selected (Del)")
        b_del_k.setObjectName("btnDanger")
        b_del_k.setToolTip("Clear/remove selected INI key(s) — supports Ctrl+A multi-select")
        b_del_k.clicked.connect(self._delete_selected_ini_keys)
        af.addWidget(b_del_k)
        b_edit_k = QPushButton("Edit Value")
        b_edit_k.setObjectName("btnAccent")
        b_edit_k.clicked.connect(self._edit_selected_ini_key)
        af.addWidget(b_edit_k)
        alay.addLayout(af)

        self.tweaks_mode_stack.addWidget(adv)
        self._views["tweaks"] = page
        self.stack.addWidget(page)

    def _active_tweaks_ini_path(self) -> Path:
        custom_p = Path(self.cfg.ini_path)
        if self._tweaks_target == "prefs":
            return prefs_ini_for_custom(custom_p)
        return custom_p

    def _switch_tweaks_target(self, target: str) -> None:
        self._tweaks_target = "prefs" if target == "prefs" else "custom"
        self._refresh_target_ini_badges()
        self._refresh_ini_tweaks()

    def _refresh_target_ini_badges(self) -> None:
        if not hasattr(self, "btn_tgt_custom"):
            return
        is_c = self._tweaks_target == "custom"
        c_name = Path(self.cfg.ini_path).name
        p_name = prefs_ini_for_custom(Path(self.cfg.ini_path)).name
        self.btn_tgt_custom.setText(f"●  CUSTOM ({c_name})")
        self.btn_tgt_prefs.setText(f"●  PREFS ({p_name})")
        self.btn_tgt_custom.setObjectName("targetCustomActive" if is_c else "targetInactive")
        self.btn_tgt_prefs.setObjectName("targetPrefsActive" if not is_c else "targetInactive")
        for b in (self.btn_tgt_custom, self.btn_tgt_prefs):
            b.style().unpolish(b)
            b.style().polish(b)
        target_p = self._active_tweaks_ini_path()
        self.lbl_tgt_path.setText(f"  {target_p}" + ("" if target_p.is_file() else "  [new]"))
        ro = is_file_readonly(target_p)
        sc = status_colors(self.pal)
        self.lbl_twk_ro.setText("🔒 READ-ONLY (auto-bypass)" if ro else "✓ WRITABLE")
        self.lbl_twk_ro.setStyleSheet(f"color: {sc['WARN'] if ro else sc['OK']}; font-weight: 700;")

    def _refresh_ini_tweaks(self) -> None:
        self._refresh_target_ini_badges()
        self._cached_ini_sections = parse_ini_sections(self._active_tweaks_ini_path())
        sec_names = sorted(self._cached_ini_sections.keys(), key=str.lower)
        self.ini_cat_combo.blockSignals(True)
        cur = self.ini_cat_combo.currentText()
        self.ini_cat_combo.clear()
        self.ini_cat_combo.addItem("All Categories")
        self.ini_cat_combo.addItems(sec_names)
        idx = self.ini_cat_combo.findText(cur)
        self.ini_cat_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.ini_cat_combo.blockSignals(False)
        self._render_ini_tweaks_tree()
        self._sync_easy_tweaks_from_ini()

    def eventFilter(self, obj, event):
        if event is not None and hasattr(self, "_preset_hover_cards"):
            hit = self._preset_hover_cards.get(id(obj))
            if hit is not None:
                label, pf = hit
                if event.type() == QEvent.Type.Enter:
                    self._preview_preset_file(label, pf)
                elif event.type() == QEvent.Type.Leave:
                    if hasattr(self, "live_preview"):
                        self.live_preview.set_hover_label("")
                    self._update_live_preview()
        return super().eventFilter(obj, event)

    def _set_preview_scene(self, scene_key: str) -> None:
        if hasattr(self, "live_preview"):
            self.live_preview.set_scene(scene_key)
        if hasattr(self, "adv_live_preview"):
            self.adv_live_preview.set_scene(scene_key)
        for k, btn in getattr(self, "_preview_scene_btns", {}).items():
            btn.setObjectName("previewSceneBtnActive" if k == scene_key else "previewSceneBtn")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _toggle_compare_vanilla(self, enabled: bool) -> None:
        if hasattr(self, "live_preview"):
            self.live_preview.set_compare_split(enabled)
        self.btn_compare_vanilla.setObjectName("previewSceneBtnActive" if enabled else "previewSceneBtn")
        self.btn_compare_vanilla.style().unpolish(self.btn_compare_vanilla)
        self.btn_compare_vanilla.style().polish(self.btn_compare_vanilla)

    def _toggle_live_diff(self, enabled: bool) -> None:
        if hasattr(self, "live_diff_box"):
            self.live_diff_box.setVisible(enabled)
        self.btn_toggle_diff.setObjectName("previewSceneBtnActive" if enabled else "previewSceneBtn")
        self.btn_toggle_diff.style().unpolish(self.btn_toggle_diff)
        self.btn_toggle_diff.style().polish(self.btn_toggle_diff)
        if enabled:
            self._update_live_preview()

    def _toggle_adv_preview(self, enabled: bool) -> None:
        if hasattr(self, "adv_live_preview"):
            self.adv_live_preview.setVisible(enabled)
            if enabled and hasattr(self, "adv_preview_splitter"):
                self.adv_preview_splitter.setSizes([220, 420])
        self.btn_adv_preview.setObjectName("previewSceneBtnActive" if enabled else "previewSceneBtn")
        self.btn_adv_preview.style().unpolish(self.btn_adv_preview)
        self.btn_adv_preview.style().polish(self.btn_adv_preview)
        if enabled:
            self._update_adv_preview()

    def _on_easy_fov_changed(self, value: int) -> None:
        self.easy_fov_lbl.setText(f"{value}°")
        self._update_live_preview()

    def _on_pipboy_slider_changed(self, value: int, lbl_widget: QLabel) -> None:
        lbl_widget.setText(f"{value / 100.0:.2f}")
        self._refresh_pipboy_swatch_styles()
        self._update_live_preview()

    def _set_pipboy_rgb(self, rgb: tuple[float, float, float]) -> None:
        if not hasattr(self, "_pipboy_sliders"):
            return
        for ch_key, val_f in zip(("r", "g", "b"), rgb):
            sl_c, vl = self._pipboy_sliders[ch_key]
            sl_c.blockSignals(True)
            sl_c.setValue(int(round(val_f * 100)))
            vl.setText(f"{val_f:.2f}")
            sl_c.blockSignals(False)
        self._refresh_pipboy_swatch_styles()
        self._update_live_preview()

    def _refresh_pipboy_swatch_styles(self) -> None:
        if not hasattr(self, "_pipboy_swatch_btns") or not hasattr(self, "_pipboy_sliders"):
            return
        cur = tuple(self._pipboy_sliders[k][0].value() / 100.0 for k in ("r", "g", "b"))
        for rgb, btn in self._pipboy_swatch_btns:
            match = all(abs(c - t) <= 0.02 for c, t in zip(cur, rgb))
            btn.setObjectName("pipboySwatchBtnActive" if match else "pipboySwatchBtn")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _build_staged_easy_overrides(self) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
        custom_ov: dict[str, dict[str, str]] = {}
        prefs_ov: dict[str, dict[str, str]] = {}
        if not hasattr(self, "easy_toggles"):
            return custom_ov, prefs_ov

        fov = str(self.easy_fov_slider.value())
        custom_ov.setdefault("Display", {})["fDefaultWorldFOV"] = fov
        custom_ov.setdefault("Camera", {})["DefaultWorldFOV"] = fov
        custom_ov["Camera"]["fDefault1stPersonFOV"] = fov
        prefs_ov.setdefault("Display", {})["fDefaultWorldFOV"] = fov

        if hasattr(self, "easy_res_combo") and self.easy_res_combo.currentText() != "Keep Current":
            prefs_ov.setdefault("Display", {})["iSize W"] = str(self.easy_res_w.value())
            prefs_ov["Display"]["iSize H"] = str(self.easy_res_h.value())
        if hasattr(self, "easy_win_mode"):
            wm = self.easy_win_mode.currentText()
            if wm == "Exclusive Fullscreen":
                prefs_ov.setdefault("Display", {}).update({"bFull Screen": "1", "bBorderless": "0"})
            elif wm == "Borderless Fullscreen":
                prefs_ov.setdefault("Display", {}).update({"bFull Screen": "0", "bBorderless": "1"})
            elif wm == "Windowed":
                prefs_ov.setdefault("Display", {}).update({"bFull Screen": "0", "bBorderless": "0"})
        if hasattr(self, "easy_aniso_combo"):
            am = {"2×": "2", "4×": "4", "8×": "8", "16×": "16"}.get(self.easy_aniso_combo.currentText())
            if am:
                prefs_ov.setdefault("Display", {})["iMaxAnisotropy"] = am

        sh = self.easy_shadow_combo.currentText()
        if "Low" in sh:
            prefs_ov.setdefault("Display", {}).update({"iShadowMapResolution": "1024", "fShadowDistance": "20000", "fDirShadowDistance": "20000"})
        elif "Balanced" in sh:
            prefs_ov.setdefault("Display", {}).update({"iShadowMapResolution": "2048", "fShadowDistance": "60000", "fDirShadowDistance": "60000"})
        elif "High" in sh:
            prefs_ov.setdefault("Display", {}).update({"iShadowMapResolution": "2048", "fShadowDistance": "90000", "fDirShadowDistance": "90000"})
        elif "Ultra" in sh:
            prefs_ov.setdefault("Display", {}).update({"iShadowMapResolution": "4096", "fShadowDistance": "120000", "fDirShadowDistance": "120000"})

        for _tid, (sec, k, on_v, off_v, cb) in self.easy_toggles.items():
            val = on_v if cb.isChecked() else off_v
            if sec == "Display" and k == "iPresentInterval":
                prefs_ov.setdefault(sec, {})[k] = val
            else:
                custom_ov.setdefault(sec, {})[k] = val

        if hasattr(self, "_pipboy_sliders"):
            pb_r = self._pipboy_sliders["r"][0].value() / 100.0
            pb_g = self._pipboy_sliders["g"][0].value() / 100.0
            pb_b = self._pipboy_sliders["b"][0].value() / 100.0
            prefs_ov.setdefault("Pipboy", {})["fPipboyEffectColorR"] = f"{pb_r:.4f}"
            prefs_ov["Pipboy"]["fPipboyEffectColorG"] = f"{pb_g:.4f}"
            prefs_ov["Pipboy"]["fPipboyEffectColorB"] = f"{pb_b:.4f}"

        return custom_ov, prefs_ov

    def _merge_sec_dicts(
        self, base: dict[str, dict[str, str]], overlay: dict[str, dict[str, str]]
    ) -> dict[str, dict[str, str]]:
        merged = {s: dict(kv) for s, kv in base.items()}
        for sec, kv in overlay.items():
            target_s = next((s for s in merged if s.lower() == sec.lower()), sec)
            merged.setdefault(target_s, {})
            for k, v in kv.items():
                target_k = next((ek for ek in merged[target_s] if ek.lower() == k.lower()), k)
                merged[target_s][target_k] = str(v)
        return merged

    def _preview_preset_file(self, label: str, preset_path: Path) -> None:
        if not hasattr(self, "live_preview") or not preset_path.is_file():
            return
        custom_p = Path(self.cfg.ini_path)
        prefs_p = prefs_ini_for_custom(custom_p)
        disk_c = parse_ini_sections(custom_p)
        disk_p = parse_ini_sections(prefs_p)
        p_secs = parse_ini_sections(preset_path)
        if "prefs" in preset_path.stem.lower():
            disk_p = self._merge_sec_dicts(disk_p, p_secs)
        else:
            disk_c = self._merge_sec_dicts(disk_c, p_secs)
        st = VisualPreviewState.from_ini_sections(disk_c, disk_p)
        self.live_preview.set_hover_label(f"PREVIEWING PRESET: {label}")
        self.live_preview.set_state(st)
        self._paint_preview_metrics(st)

    def _paint_preview_metrics(self, st: VisualPreviewState) -> None:
        if not hasattr(self, "lbl_prev_fps"):
            return
        metrics = compute_visual_metrics(st)
        self.lbl_prev_fps.setText(f"Est. FPS Headroom: {metrics['fps_headroom']}/100")
        self.lbl_prev_clarity.setText(f"Clarity: {metrics['clarity']}/100")
        self.lbl_prev_fov.setText(f"FOV: {st.fov}° ({metrics['fov_band']})")
        chips = metrics["chips"]
        self.lbl_prev_chips.setText("  •  ".join(chips[:5]) if chips else "Close to vanilla visuals")

    def _update_live_preview(self) -> None:
        if not hasattr(self, "live_preview"):
            return
        custom_p = Path(self.cfg.ini_path)
        prefs_p = prefs_ini_for_custom(custom_p)
        disk_c = parse_ini_sections(custom_p)
        disk_p = parse_ini_sections(prefs_p)
        ov_c, ov_p = self._build_staged_easy_overrides()
        staged_c = self._merge_sec_dicts(disk_c, ov_c)
        staged_p = self._merge_sec_dicts(disk_p, ov_p)
        st = VisualPreviewState.from_ini_sections(staged_c, staged_p)
        self.live_preview.set_state(st)
        self._paint_preview_metrics(st)

        diffs = compute_pending_diff(disk_c, disk_p, ov_c, ov_p, custom_p.name, prefs_p.name)
        if hasattr(self, "easy_dirty_badge"):
            if diffs:
                self.easy_dirty_badge.setText(f"● {len(diffs)} unsaved change(s)")
                self.easy_dirty_badge.setObjectName("dirtyBadge")
            else:
                self.easy_dirty_badge.setText("✓ Synced with disk")
                self.easy_dirty_badge.setObjectName("syncedBadge")
            self.easy_dirty_badge.style().unpolish(self.easy_dirty_badge)
            self.easy_dirty_badge.style().polish(self.easy_dirty_badge)

        if hasattr(self, "live_diff_box"):
            if diffs:
                lines = [f"[{f}] [{sec}] {k}:  {old}  →  {new}" for f, sec, k, old, new in diffs]
                self.live_diff_box.setPlainText("\n".join(lines))
            else:
                self.live_diff_box.setPlainText("All Easy Mode visual settings match your saved Custom and Prefs INIs on disk.")

    def _update_adv_preview(self) -> None:
        if not hasattr(self, "adv_live_preview") or not self.adv_live_preview.isVisible():
            return
        custom_p = Path(self.cfg.ini_path)
        prefs_p = prefs_ini_for_custom(custom_p)
        st = VisualPreviewState.from_ini_sections(parse_ini_sections(custom_p), parse_ini_sections(prefs_p))
        self.adv_live_preview.set_state(st)

    def _set_easy_shadow(self, full_label: str) -> None:
        self.easy_shadow_combo.setCurrentText(full_label)
        for lbl, btn in getattr(self, "_shadow_pills", {}).items():
            btn.setObjectName("easyPickBtnActive" if lbl == full_label else "easyPickBtn")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._update_live_preview()

    def _flip_easy_toggle(self, tid: str, cb: QCheckBox) -> None:
        cb.setChecked(not cb.isChecked())

    def _paint_easy_toggle(self, tid: str, checked: bool, refresh_preview: bool = True) -> None:
        pair = getattr(self, "_easy_toggle_cards", {}).get(tid)
        if not pair:
            return
        card, pill = pair
        card.setObjectName("easyToggleCardOn" if checked else "easyToggleCard")
        card.style().unpolish(card)
        card.style().polish(card)
        pill.setText("ON" if checked else "OFF")
        pill.setObjectName("easyTogglePillOn" if checked else "easyTogglePillOff")
        pill.style().unpolish(pill)
        pill.style().polish(pill)
        if refresh_preview:
            self._update_live_preview()

    def _on_easy_res_preset_changed(self, idx: int) -> None:
        if not hasattr(self, "_res_presets") or not (0 <= idx < len(self._res_presets)):
            return
        _lbl, rw, rh = self._res_presets[idx]
        if rw and rh and rw > 0 and rh > 0:
            self.easy_res_w.blockSignals(True)
            self.easy_res_h.blockSignals(True)
            self.easy_res_w.setValue(rw)
            self.easy_res_h.setValue(rh)
            self.easy_res_w.blockSignals(False)
            self.easy_res_h.blockSignals(False)
        self._update_live_preview()

    def _sync_easy_tweaks_from_ini(self) -> None:
        if not hasattr(self, "easy_toggles"):
            return
        custom_p = Path(self.cfg.ini_path)
        prefs_p = prefs_ini_for_custom(custom_p)
        custom_secs = parse_ini_sections(custom_p)
        prefs_secs = parse_ini_sections(prefs_p)
        if hasattr(self, "easy_prefs_badge"):
            self.easy_prefs_badge.setText(f"Writes to {prefs_p.name}" + ("" if prefs_p.is_file() else " (new)"))
        if hasattr(self, "easy_look_targets_lbl"):
            self.easy_look_targets_lbl.setText(f"Custom: {custom_p.name}  •  Prefs (display/res): {prefs_p.name}")

        # Display / Resolution / Window Mode / Anisotropy come from Prefs INI
        if hasattr(self, "easy_res_w"):
            w_s = get_ini_value(prefs_secs, "Display", "iSize W", "")
            h_s = get_ini_value(prefs_secs, "Display", "iSize H", "")
            try:
                wi, hi = int(float(w_s)), int(float(h_s))
                self.easy_res_w.setValue(max(640, min(7680, wi)))
                self.easy_res_h.setValue(max(480, min(4320, hi)))
                match_idx = next(
                    (i for i, (_l, rw, rh) in enumerate(self._res_presets) if rw == wi and rh == hi),
                    len(self._res_presets) - 1,
                )
                self.easy_res_combo.blockSignals(True)
                self.easy_res_combo.setCurrentIndex(match_idx)
                self.easy_res_combo.blockSignals(False)
            except (TypeError, ValueError):
                self.easy_res_combo.blockSignals(True)
                self.easy_res_combo.setCurrentIndex(0)
                self.easy_res_combo.blockSignals(False)

            fs = get_ini_value(prefs_secs, "Display", "bFull Screen", "")
            bl = get_ini_value(prefs_secs, "Display", "bBorderless", "")
            if fs == "1":
                self.easy_win_mode.setCurrentText("Exclusive Fullscreen")
            elif bl == "1":
                self.easy_win_mode.setCurrentText("Borderless Fullscreen")
            elif fs == "0" and bl == "0":
                self.easy_win_mode.setCurrentText("Windowed")
            else:
                self.easy_win_mode.setCurrentText("Keep Current")

            aniso = get_ini_value(prefs_secs, "Display", "iMaxAnisotropy", "")
            aniso_map = {"2": "2×", "4": "4×", "8": "8×", "16": "16×"}
            self.easy_aniso_combo.setCurrentText(aniso_map.get(aniso, "Keep Current"))

        fov = (
            get_ini_value(custom_secs, "Display", "fDefaultWorldFOV", "")
            or get_ini_value(custom_secs, "Camera", "DefaultWorldFOV", "")
            or get_ini_value(prefs_secs, "Display", "fDefaultWorldFOV", "95")
        )
        try:
            self.easy_fov_slider.setValue(max(70, min(120, int(float(fov)))))
        except ValueError:
            pass
        for tid, (sec, k, on_v, _off_v, cb) in self.easy_toggles.items():
            # VSync lives in Prefs INI in Fallout 76; fall back across both files
            if sec == "Display" and k == "iPresentInterval":
                cur = get_ini_value(prefs_secs, sec, k, "__MISSING__")
                if cur == "__MISSING__":
                    cur = get_ini_value(custom_secs, sec, k, "__MISSING__")
            else:
                cur = get_ini_value(custom_secs, sec, k, "__MISSING__")
                if cur == "__MISSING__":
                    cur = get_ini_value(prefs_secs, sec, k, "__MISSING__")
            state = cur == on_v
            cb.blockSignals(True)
            cb.setChecked(state)
            cb.blockSignals(False)
            self._paint_easy_toggle(tid, state, refresh_preview=False)

        if hasattr(self, "_pipboy_sliders"):
            for ch_key, ini_k, dflt in (
                ("r", "fPipboyEffectColorR", 0.10),
                ("g", "fPipboyEffectColorG", 1.00),
                ("b", "fPipboyEffectColorB", 0.09),
            ):
                raw_c = get_ini_value(prefs_secs, "Pipboy", ini_k, str(dflt))
                try:
                    vf = max(0.0, min(1.0, float(raw_c.rstrip("fF"))))
                except ValueError:
                    vf = dflt
                sl_c, vl = self._pipboy_sliders[ch_key]
                sl_c.blockSignals(True)
                sl_c.setValue(int(round(vf * 100)))
                vl.setText(f"{vf:.2f}")
                sl_c.blockSignals(False)
            self._refresh_pipboy_swatch_styles()

        self._update_live_preview()
        self._update_adv_preview()

    def _apply_easy_tweaks(self) -> None:
        custom_p = Path(self.cfg.ini_path)
        prefs_p = prefs_ini_for_custom(custom_p)
        custom_ov, prefs_ov = self._build_staged_easy_overrides()

        try:
            bak_c, ch_c = apply_ini_overrides(custom_p, custom_ov, make_backup=True)
            bak_p, ch_p = apply_ini_overrides(prefs_p, prefs_ov, make_backup=True)
        except Exception as exc:
            QMessageBox.critical(self, "Save Failed", f"Could not write INI files:\n{exc}")
            return
        summary = f"Custom ({custom_p.name}): {ch_c} change(s)\nPrefs ({prefs_p.name}): {ch_p} change(s)"
        emit(
            "OK",
            f"Easy tweaks saved — {custom_p.name}: {ch_c}, {prefs_p.name}: {ch_p}"
            + (f" (backups: {', '.join(b.name for b in (bak_c, bak_p) if b)})" if (bak_c or bak_p) else ""),
        )
        self._refresh_ini_tweaks()
        self._refresh_home_cards()
        QMessageBox.information(self, "Tweaks Saved", summary)

    def _render_ini_tweaks_tree(self) -> None:
        if not hasattr(self, "ini_tree"):
            return
        self.ini_tree.setSortingEnabled(False)
        self.ini_tree.clear()
        basic_map = {(s.lower(), k.lower()): (lbl, default) for s, k, lbl, default in BASIC_TWEAKS}
        tokens = [t for t in self.ini_filter.text().strip().lower().split() if t]
        cat_flt = self.ini_cat_combo.currentText()
        st_flt = self.ini_status_combo.currentText()
        show_all = self.chk_show_all_ini.isChecked()

        sc = status_colors(self.pal)
        st_col = {"OPTIMAL": sc["OK"], "DEFAULT": sc["MAIN"], "WARN": sc["WARN"], "RISK": sc["ERROR"], "CUSTOM": self.pal.fg_muted}
        counts = {"OPTIMAL": 0, "DEFAULT": 0, "WARN": 0, "RISK": 0, "CUSTOM": 0}
        shown = 0

        entries: list[tuple[str, str, str, str, str, str, str]] = []
        if show_all:
            for sec_name in sorted(self._cached_ini_sections.keys(), key=str.lower):
                if cat_flt != "All Categories" and sec_name.lower() != cat_flt.lower():
                    continue
                for k, v in sorted(self._cached_ini_sections[sec_name].items(), key=lambda kv: kv[0].lower()):
                    st, rec, desc = evaluate_ini_status(sec_name, k, v)
                    rule = lookup_rule(sec_name, k)
                    def_v = rule.default if rule else ""
                    if not desc:
                        desc = basic_map.get((sec_name.lower(), k.lower()), ("", ""))[0]
                    disp = f"{desc} (def: {def_v})" if desc and def_v else desc
                    entries.append((sec_name, k, v, st, rec, def_v, disp))
        else:
            for sec_name, k, lbl, default in sorted(BASIC_TWEAKS, key=lambda t: (t[0].lower(), t[1].lower())):
                if cat_flt != "All Categories" and sec_name.lower() != cat_flt.lower():
                    continue
                cur = get_ini_value(self._cached_ini_sections, sec_name, k, "__MISSING__")
                val = cur if cur != "__MISSING__" else default
                st, rec, desc = evaluate_ini_status(sec_name, k, val)
                rule = lookup_rule(sec_name, k)
                def_v = rule.default if rule else default
                disp = f"{desc or lbl} (def: {def_v})" + (" [not set]" if cur == "__MISSING__" else "")
                entries.append((sec_name, k, val, st, rec, def_v, disp))

        for sec_name, k, v, st, rec, def_v, disp in entries:
            if st_flt == "DESCRIBED":
                if not disp:
                    continue
            elif st_flt != "All" and st != st_flt:
                continue
            if tokens:
                hay = f"{sec_name} {k} {v} {st} {rec} {def_v} {disp}".lower()
                if not all(tok in hay for tok in tokens):
                    continue
            counts[st] = counts.get(st, 0) + 1
            it = SortableTreeItem([sec_name, k, v, st, rec, disp])
            it.setForeground(3, QColor(st_col.get(st, self.pal.fg_muted)))
            it.setForeground(0, QColor(self.pal.accent))
            try:
                it.setData(2, Qt.ItemDataRole.UserRole, float(v.rstrip("fF")))
            except ValueError:
                pass
            self.ini_tree.addTopLevelItem(it)
            shown += 1

        self.ini_tree.setSortingEnabled(True)
        self.lbl_ini_counts.setText(
            f"{shown} keys  •  OPTIMAL: {counts['OPTIMAL']}  |  DEFAULT: {counts['DEFAULT']}  |  "
            f"WARN: {counts['WARN']}  |  RISK: {counts['RISK']}  (kb: {len(INI_RULES)} rules)"
        )

    def _color_ini_tree(self) -> None:
        if hasattr(self, "ini_tree"):
            self._render_ini_tweaks_tree()

    def _edit_selected_ini_key(self) -> None:
        sel = self.ini_tree.selectedItems()
        if not sel:
            return
        sec, key, cur = sel[0].text(0), sel[0].text(1), sel[0].text(2)
        new_val, ok = QInputDialog.getText(self, "Edit INI Value", f"[{sec}] {key} =", text=cur)
        if not ok:
            return
        p = self._active_tweaks_ini_path()
        bak, _ = apply_ini_overrides(p, {sec: {key: new_val.strip()}}, make_backup=True)
        emit("OK", f"Set [{sec}] {key}={new_val.strip()} in {p.name}" + (f" (backup: {bak.name})" if bak else ""))
        self._refresh_ini_tweaks()
        if sec.lower() == "archive":
            self._refresh_load_order()

    def _add_ini_key_dialog(self) -> None:
        sec, ok1 = QInputDialog.getText(self, "Add INI Key", "Section (without brackets):")
        if not ok1 or not sec.strip():
            return
        key, ok2 = QInputDialog.getText(self, "Add INI Key", f"[{sec.strip()}] Key name:")
        if not ok2 or not key.strip():
            return
        val, ok3 = QInputDialog.getText(self, "Add INI Key", f"[{sec.strip()}] {key.strip()} =", text="")
        if not ok3:
            return
        p = self._active_tweaks_ini_path()
        apply_ini_overrides(p, {sec.strip(): {key.strip(): val.strip()}}, make_backup=True)
        emit("OK", f"Added [{sec.strip()}] {key.strip()}={val.strip()} to {p.name}")
        self._refresh_ini_tweaks()

    def _delete_selected_ini_keys(self) -> None:
        sel = self.ini_tree.selectedItems()
        if not sel:
            return
        pairs = [(it.text(0), it.text(1)) for it in sel]
        p = self._active_tweaks_ini_path()
        ans = QMessageBox.question(
            self,
            "Delete INI Key(s)?",
            f"Remove {len(pairs)} selected key(s) from {p.name}?\n(A timestamped .bak backup is created first.)",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        doc = load_ini_document(p)
        removed = 0
        for sec, key in pairs:
            if doc.delete_key(sec, key):
                removed += 1
        bak = save_ini_document(p, doc, make_backup=True)
        emit("WARN", f"Deleted {removed} key(s) from {p.name}" + (f" (backup: {bak.name})" if bak else ""))
        self._refresh_ini_tweaks()
        self._refresh_load_order()
        self._refresh_home_cards()

    def _import_ini_dialog(self) -> None:
        picked, _ = QFileDialog.getOpenFileName(self, "Import INI Preset", str(self._presets_dir), "INI files (*.ini *.txt)")
        if picked:
            self._merge_preset_file(Path(picked))

    def _merge_preset_file(self, preset_path: Path) -> None:
        if not preset_path.is_file():
            return
        sections = parse_ini_sections(preset_path)
        total = sum(len(kv) for kv in sections.values())
        target = self._active_tweaks_ini_path()
        if QMessageBox.question(
            self, "Apply Preset?",
            f"Merge {total} key(s) across {len(sections)} section(s) from {preset_path.name} into {target.name}?",
        ) != QMessageBox.StandardButton.Yes:
            return
        bak, changed = apply_ini_overrides(target, sections, make_backup=True)
        emit("OK", f"Merged {preset_path.name} -> {target.name} ({changed} change(s))" + (f", bak={bak.name}" if bak else ""))
        self._refresh_ini_tweaks()
        self._refresh_load_order()
        self._refresh_home_cards()

    def _export_ini_dialog(self) -> None:
        out_path, _ = QFileDialog.getSaveFileName(self, "Export INI Preset", str(self._presets_dir / "custom_preset.ini"), "INI files (*.ini)")
        if not out_path:
            return
        banned = {"archive", "bethesda.net", "foworlds", "audiomenu", "voice"}
        grouped: dict[str, list[tuple[str, str]]] = {}
        for i in range(self.ini_tree.topLevelItemCount()):
            it = self.ini_tree.topLevelItem(i)
            if not it:
                continue
            sec, k, v = it.text(0), it.text(1), it.text(2)
            if sec.lower() not in banned:
                grouped.setdefault(sec, []).append((k, v))
        lines = ["; Exported by OwlManager76 (PyQt6)", ""]
        cnt = 0
        for sec in sorted(grouped.keys(), key=str.lower):
            lines.append(f"[{sec}]")
            for k, v in sorted(grouped[sec], key=lambda x: x[0].lower()):
                lines.append(f"{k}={v}")
                cnt += 1
            lines.append("")
        Path(out_path).write_text("\r\n".join(lines), encoding="utf-8")
        emit("OK", f"Exported {cnt} key(s) to {out_path}")

    # ── View: BA2 STUDIO (QSplitter) ────────────────────────────────────────

    def _build_ba2_view(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        self._section_header(lay, "BA2 INSPECTOR & STUDIO", "Powered by local ba2_engine.py • QSplitter layout")

        top = QHBoxLayout()
        for label, fn in (
            ("Refresh Data/*.ba2", self._refresh_ba2_list),
            ("Inspect", self._inspect_ba2),
            ("Audit (FO76)", self._audit_ba2),
            ("Extract...", self._extract_ba2),
        ):
            b = QPushButton(label)
            b.clicked.connect(fn)
            top.addWidget(b)
        top.addStretch(1)
        b_st = QPushButton("Open in BA2 Studio")
        b_st.setObjectName("btnAccent")
        b_st.clicked.connect(self._launch_ba2_studio)
        top.addWidget(b_st)
        lay.addLayout(top)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.ba2_list = QListWidget()
        self.ba2_list.setFont(QFont("Consolas", 9))
        split.addWidget(self.ba2_list)
        self.ba2_detail = QPlainTextEdit()
        self.ba2_detail.setReadOnly(True)
        self.ba2_detail.setFont(QFont("Consolas", 9))
        split.addWidget(self.ba2_detail)
        split.setSizes([320, 720])
        lay.addWidget(split, 1)

        self._views["ba2"] = page
        self.stack.addWidget(page)

    def _refresh_ba2_list(self) -> None:
        self._ba2_paths = list_ba2_files(Path(self.cfg.game_data_dir))
        self.ba2_list.clear()
        for p in self._ba2_paths:
            self.ba2_list.addItem(p.name)

    def _sel_ba2(self) -> Path | None:
        r = self.ba2_list.currentRow()
        return self._ba2_paths[r] if 0 <= r < len(self._ba2_paths) else None

    def _inspect_ba2(self) -> None:
        p = self._sel_ba2()
        if not p:
            return
        tdir = Path(self.cfg.ba2_tool_dir)
        self._run_bg(
            lambda: inspect_ba2(tdir, p),
            lambda info: self.ba2_detail.setPlainText(
                f"Archive: {info['name']}  |  {info['format']} v{info['version']}  |  {info['count']} files\n"
                + "-" * 72 + "\n"
                + "\n".join(f"[{'Z' if e['compressed'] else ' '}] {_format_bytes(e['size']):>10}  {e['path']}" for e in info["entries"][:400])
            ),
            f"Inspecting {p.name}...",
        )

    def _audit_ba2(self) -> None:
        p = self._sel_ba2()
        if not p:
            return
        tdir = Path(self.cfg.ba2_tool_dir)
        self._run_bg(
            lambda: audit_ba2(tdir, p),
            lambda res: self.ba2_detail.setPlainText(
                f"Audit: {p.name} — {'PASS' if res['passed'] else 'ISSUES FOUND'}\n"
                f"Errors: {res['errors']} | Warnings: {res['warnings']} | Info: {res['info']}\n"
                + "-" * 72 + "\n"
                + ("\n".join(f"[{f['severity']}] {f['message']}" for f in res["findings"]) or "No issues.")
            ),
            f"Auditing {p.name}...",
        )

    def _extract_ba2(self) -> None:
        p = self._sel_ba2()
        if not p:
            return
        dest = QFileDialog.getExistingDirectory(self, f"Extract {p.name}")
        if not dest:
            return
        tdir = Path(self.cfg.ba2_tool_dir)
        self._run_bg(
            lambda: extract_ba2(tdir, p, Path(dest)),
            lambda res: self.ba2_detail.setPlainText(f"Extracted {res[0]} file(s) to {dest}.\nErrors: {len(res[1])}"),
            f"Extracting {p.name}...",
        )

    def _launch_ba2_studio(self) -> None:
        try:
            launch_ba2_studio(Path(self.cfg.ba2_tool_dir), self._sel_ba2())
        except Exception as exc:
            QMessageBox.critical(self, "Launch Failed", str(exc))

    # ── View: LINUX / VULKAN ────────────────────────────────────────────────

    def _build_linux_view(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)
        self._section_header(lay, "LINUX PROTON / VULKAN", "DXVK config • Steam launch options • Split-lock fix • Linux QoL INI")

        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("DXVK Max FPS:"))
        self.dxvk_fps = QComboBox()
        self.dxvk_fps.setEditable(True)
        self.dxvk_fps.addItems(["40", "45", "60", "90", "120", "144", "165", "0"])
        self.dxvk_fps.setCurrentText("120")
        self.dxvk_fps.currentTextChanged.connect(self._refresh_dxvk)
        ctrl.addWidget(self.dxvk_fps)
        ctrl.addWidget(QLabel("Frame Latency:"))
        self.dxvk_lat = QComboBox()
        self.dxvk_lat.addItems(["1", "2", "3"])
        self.dxvk_lat.currentTextChanged.connect(self._refresh_dxvk)
        ctrl.addWidget(self.dxvk_lat)
        ctrl.addStretch(1)
        b_qol = QPushButton("Apply Linux QoL INI")
        b_qol.clicked.connect(self._apply_linux_qol)
        ctrl.addWidget(b_qol)
        b_wr = QPushButton("Write dxvk.conf")
        b_wr.setObjectName("btnAccent")
        b_wr.clicked.connect(self._write_dxvk)
        ctrl.addWidget(b_wr)
        lay.addLayout(ctrl)

        self.dxvk_view = QPlainTextEdit()
        self.dxvk_view.setReadOnly(True)
        self.dxvk_view.setFont(QFont("Consolas", 9))
        self.dxvk_view.setMaximumHeight(160)
        lay.addWidget(self.dxvk_view)
        self._refresh_dxvk()

        cmds = QGroupBox("Copy-Paste Proton / Linux Helpers")
        cl = QFormLayout(cmds)
        for lbl, val in (
            ("Desktop Launch:", PROTON_LAUNCH_DESKTOP),
            ("Steam Deck:", PROTON_LAUNCH_DECK),
            ("Split-Lock Fix:", SPLIT_LOCK_CMD),
            ("Split-Lock Revert:", SPLIT_LOCK_REVERT),
        ):
            r = QHBoxLayout()
            e = QLineEdit(val)
            e.setReadOnly(True)
            e.setFont(QFont("Consolas", 9))
            r.addWidget(e, 1)
            cp = QPushButton("Copy")
            cp.clicked.connect(lambda _c=False, v=val: (QApplication.clipboard().setText(v), self._set_status("Copied.", "ok")))
            r.addWidget(cp)
            cl.addRow(lbl, r)
        lay.addWidget(cmds)
        b_p = QPushButton("Copy Proton compatdata INI path")
        b_p.clicked.connect(self._copy_proton_path)
        lay.addWidget(b_p, alignment=Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)
        self._views["linux"] = _make_scroll(page)
        self.stack.addWidget(self._views["linux"])

    def _refresh_dxvk(self) -> None:
        try:
            fps = max(0, int(self.dxvk_fps.currentText().strip() or "120"))
        except ValueError:
            fps = 120
        lat = int(self.dxvk_lat.currentText() or "1")
        self.dxvk_view.setPlainText(generate_dxvk_conf(fps, lat))

    def _write_dxvk(self) -> None:
        try:
            fps = max(0, int(self.dxvk_fps.currentText().strip() or "120"))
            out = write_dxvk_conf(Path(self.cfg.game_data_dir), fps, int(self.dxvk_lat.currentText() or "1"))
        except Exception as exc:
            QMessageBox.critical(self, "Error", str(exc))
            return
        QMessageBox.information(self, "Saved", f"Wrote {out}")

    def _apply_linux_qol(self) -> None:
        p = Path(self.cfg.ini_path)
        bak, chg = apply_ini_overrides(p, LINUX_QOL_INI_OVERRIDES, make_backup=True)
        self._refresh_ini_tweaks()
        QMessageBox.information(self, "Linux QoL Applied", f"Updated {chg} setting(s) in {p.name}.")

    def _copy_proton_path(self) -> None:
        p = proton_ini_path_from_game_dir(Path(self.cfg.game_data_dir), is_pts=self.cfg.game_edition == "pts")
        if p:
            QApplication.clipboard().setText(str(p))
            QMessageBox.information(self, "Proton INI Path", f"Copied:\n{p}")

    # ── View: SETUP (EASY) vs SETTINGS & PROFILES (ADVANCED) ────────────────

    def _build_settings_view(self) -> None:
        self.settings_mode_stack = QStackedWidget()

        # Index 0: EASY newcomer Setup page (2-column responsive bento + sticky Save bar)
        easy_setup_shell = QWidget()
        ess_lay = QVBoxLayout(easy_setup_shell)
        ess_lay.setContentsMargins(18, 16, 18, 14)
        ess_lay.setSpacing(12)

        et = QLabel("Setup")
        et.setObjectName("sectionTitle")
        ess_lay.addWidget(et)
        es = QLabel("Choose your active profile, game folder, colors, and icon.")
        es.setObjectName("mutedLabel")
        ess_lay.addWidget(es)

        easy_page = QWidget()
        elay = QVBoxLayout(easy_page)
        elay.setContentsMargins(0, 4, 4, 4)
        elay.setSpacing(14)

        setup_grid = QGridLayout()
        setup_grid.setSpacing(14)
        setup_grid.setColumnStretch(0, 1)
        setup_grid.setColumnStretch(1, 1)
        elay.addLayout(setup_grid)

        # Card 1: Game Folder & Active Profile (left top)
        c_game = QFrame()
        c_game.setObjectName("easySetupFolder")
        cgl_outer = QVBoxLayout(c_game)
        cgl_outer.setContentsMargins(18, 16, 18, 16)
        cgl_outer.setSpacing(10)

        prof_row = QHBoxLayout()
        prof_row.setSpacing(8)
        prof_lbl = QLabel("ACTIVE PROFILE:")
        prof_lbl.setObjectName("easyCardHeading")
        prof_row.addWidget(prof_lbl)
        self.easy_profile_combo = QComboBox()
        self.easy_profile_combo.setMinimumWidth(190)
        self.easy_profile_combo.currentIndexChanged.connect(self._on_easy_profile_combo_changed)
        prof_row.addWidget(self.easy_profile_combo, 1)
        b_ep_new = QPushButton("+ New")
        b_ep_new.setCursor(Qt.CursorShape.PointingHandCursor)
        b_ep_new.clicked.connect(self._new_profile_dialog)
        prof_row.addWidget(b_ep_new)
        b_ep_edit = QPushButton("Edit")
        b_ep_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        b_ep_edit.clicked.connect(self._edit_sel_profile)
        prof_row.addWidget(b_ep_edit)
        cgl_outer.addLayout(prof_row)

        cgl = QHBoxLayout()
        cgl.setSpacing(14)
        g_ico = QLabel()
        g_ico.setPixmap(_easy_qpix("folder", size=44))
        g_ico.setFixedSize(44, 44)
        cgl.addWidget(g_ico)
        cgt = QVBoxLayout()
        cgh = QLabel("GAME FOLDER")
        cgh.setObjectName("easyCardHeading")
        cgt.addWidget(cgh)
        self.easy_game_status = QLabel("Checking...")
        self.easy_game_status.setObjectName("easyStepTitle")
        cgt.addWidget(self.easy_game_status)
        self.easy_game_path = QLabel(self.cfg.game_data_dir)
        self.easy_game_path.setObjectName("mutedLabel")
        self.easy_game_path.setWordWrap(True)
        cgt.addWidget(self.easy_game_path)
        self.easy_custom_ini_lbl = QLabel(f"Custom INI: {self.cfg.ini_path}")
        self.easy_custom_ini_lbl.setObjectName("mutedLabel")
        self.easy_custom_ini_lbl.setWordWrap(True)
        cgt.addWidget(self.easy_custom_ini_lbl)
        self.easy_prefs_ini_lbl = QLabel(f"Prefs INI: {prefs_ini_for_custom(Path(self.cfg.ini_path))}")
        self.easy_prefs_ini_lbl.setObjectName("mutedLabel")
        self.easy_prefs_ini_lbl.setWordWrap(True)
        cgt.addWidget(self.easy_prefs_ini_lbl)
        cgl.addLayout(cgt, 1)
        b_auto = QPushButton("Auto-Find Game")
        b_auto.setObjectName("easyPickBtn")
        b_auto.setCursor(Qt.CursorShape.PointingHandCursor)
        b_auto.clicked.connect(lambda: self._auto_detect_installs(auto_save=True))
        cgl.addWidget(b_auto)
        cgl_outer.addLayout(cgl)
        setup_grid.addWidget(c_game, 0, 0)

        # Card 2: Theme visual color swatches (right top)
        c_theme = QFrame()
        c_theme.setObjectName("easySetupTheme")
        ctl = QVBoxLayout(c_theme)
        ctl.setContentsMargins(18, 16, 18, 16)
        ctl.setSpacing(10)
        th_top = QHBoxLayout()
        th_top.setSpacing(12)
        t_ico = QLabel()
        t_ico.setPixmap(_easy_qpix("palette", size=40))
        t_ico.setFixedSize(40, 40)
        th_top.addWidget(t_ico)
        cth = QLabel("COLORS & THEME")
        cth.setObjectName("easyCardHeading")
        th_top.addWidget(cth, 1)
        self.easy_theme_combo = QComboBox()
        self.easy_theme_combo.addItems([THEME_LABELS[m] for m in THEME_MODES])
        self.easy_theme_combo.setCurrentText(THEME_LABELS.get((self.cfg.theme or "system").lower(), "System"))
        self.easy_theme_combo.setVisible(False)
        self.easy_theme_combo.currentTextChanged.connect(self._on_theme_changed)
        ctl.addLayout(th_top)

        sw_row = QGridLayout()
        sw_row.setSpacing(8)
        self._easy_theme_btns: dict[str, QPushButton] = {}
        cur_t = (self.cfg.theme or "system").lower()
        for t_idx, tm in enumerate(THEME_MODES):
            tb = QPushButton(f"  {THEME_LABELS[tm]}")
            tb.setIcon(QIcon(_pil_to_qpixmap(render_theme_swatch(tm, size=24))))
            tb.setIconSize(QSize(24, 24))
            tb.setObjectName("easyPickBtnActive" if tm == cur_t else "easyPickBtn")
            tb.setCursor(Qt.CursorShape.PointingHandCursor)
            tb.clicked.connect(lambda _c=False, mode_k=tm: self._on_theme_changed(THEME_LABELS[mode_k]))
            sw_row.addWidget(tb, t_idx // 2, t_idx % 2)
            self._easy_theme_btns[tm] = tb
        ctl.addLayout(sw_row)
        ctl.addStretch(1)
        setup_grid.addWidget(c_theme, 0, 1)

        # Card 3: Profile Icon visual thumbnail picker (right bottom)
        c_icon = QFrame()
        c_icon.setObjectName("easySetupIcon")
        cil = QVBoxLayout(c_icon)
        cil.setContentsMargins(18, 16, 18, 16)
        cil.setSpacing(10)
        ci_top = QHBoxLayout()
        ci_top.setSpacing(12)
        self.easy_prof_icon = QLabel()
        self.easy_prof_icon.setFixedSize(48, 48)
        ci_top.addWidget(self.easy_prof_icon)
        cih = QLabel("YOUR ICON")
        cih.setObjectName("easyCardHeading")
        ci_top.addWidget(cih, 1)
        b_imp_e = QPushButton("Upload Image...")
        b_imp_e.setCursor(Qt.CursorShape.PointingHandCursor)
        b_imp_e.clicked.connect(self._import_profile_icon)
        ci_top.addWidget(b_imp_e)
        cil.addLayout(ci_top)

        tpl_row = QHBoxLayout()
        tpl_row.setSpacing(8)
        for tpl_id, tpl_label in TEMPLATE_SPECS:
            b = QPushButton()
            b.setIcon(QIcon(_pil_to_qpixmap(load_profile_icon(f"template:{tpl_id}", size=40))))
            b.setIconSize(QSize(40, 40))
            b.setFixedSize(54, 54)
            b.setObjectName("easyPickBtn")
            b.setToolTip(tpl_label)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, t=tpl_id: self._set_profile_icon(f"template:{t}"))
            tpl_row.addWidget(b)
        tpl_row.addStretch(1)
        cil.addLayout(tpl_row)
        setup_grid.addWidget(c_icon, 1, 1)

        # Card 4: Software Updates (left bottom)
        c_upd = QFrame()
        c_upd.setObjectName("easySetupUpdates")
        cul = QHBoxLayout(c_upd)
        cul.setContentsMargins(18, 16, 18, 16)
        cul.setSpacing(14)
        u_ico = QLabel()
        u_ico.setPixmap(_easy_qpix("update", size=44))
        u_ico.setFixedSize(44, 44)
        cul.addWidget(u_ico)
        cut = QVBoxLayout()
        cuh = QLabel("UPDATES")
        cuh.setObjectName("easyCardHeading")
        cut.addWidget(cuh)
        self.easy_upd_status = QLabel(f"Version v{__version__}")
        self.easy_upd_status.setObjectName("mutedLabel")
        self.easy_upd_status.setWordWrap(True)
        cut.addWidget(self.easy_upd_status)
        cul.addLayout(cut, 1)
        b_upd_e = QPushButton("Check Now")
        b_upd_e.setObjectName("easyPickBtn")
        b_upd_e.setCursor(Qt.CursorShape.PointingHandCursor)
        b_upd_e.clicked.connect(lambda: self._check_for_updates(silent=False))
        cul.addWidget(b_upd_e)
        setup_grid.addWidget(c_upd, 1, 0)

        # Card 5: Backups & Logs visibility (spans 2 columns)
        c_bak = QFrame()
        c_bak.setObjectName("easySetupUpdates")
        cbl = QHBoxLayout(c_bak)
        cbl.setContentsMargins(18, 14, 18, 14)
        cbl.setSpacing(14)
        b_ico = QLabel()
        b_ico.setPixmap(_easy_qpix("shield", size=40))
        b_ico.setFixedSize(40, 40)
        cbl.addWidget(b_ico)
        cbt = QVBoxLayout()
        cbh = QLabel("BACKUPS & LOGS")
        cbh.setObjectName("easyCardHeading")
        cbt.addWidget(cbh)
        self.easy_backups_lbl = QLabel("Scanning backups...")
        self.easy_backups_lbl.setObjectName("mutedLabel")
        self.easy_backups_lbl.setWordWrap(True)
        cbt.addWidget(self.easy_backups_lbl)
        cbl.addLayout(cbt, 1)
        b_open_bak = QPushButton("Open Backups")
        b_open_bak.setObjectName("easyPickBtn")
        b_open_bak.setCursor(Qt.CursorShape.PointingHandCursor)
        b_open_bak.clicked.connect(lambda: self._open_path(Path(self.cfg.game_data_dir).parent / "_OwlManager76_Backups"))
        cbl.addWidget(b_open_bak)
        b_open_logs = QPushButton("Open Logs")
        b_open_logs.setObjectName("easyPickBtn")
        b_open_logs.setCursor(Qt.CursorShape.PointingHandCursor)
        b_open_logs.clicked.connect(lambda: self._open_path(get_log_dir()))
        cbl.addWidget(b_open_logs)
        b_mgr_bak = QPushButton("Manage →")
        b_mgr_bak.setObjectName("easyPickBtn")
        b_mgr_bak.setCursor(Qt.CursorShape.PointingHandCursor)
        b_mgr_bak.clicked.connect(self._jump_to_backups_tab)
        cbl.addWidget(b_mgr_bak)
        setup_grid.addWidget(c_bak, 2, 0, 1, 2)

        # Switch to Advanced CTA
        cta = QFrame()
        cta.setObjectName("easyCtaBanner")
        ctal = QHBoxLayout(cta)
        ctal.setContentsMargins(18, 12, 18, 12)
        cta_ico = QLabel()
        cta_ico.setPixmap(_easy_qpix("gear", size=26))
        cta_ico.setFixedSize(26, 26)
        ctal.addWidget(cta_ico)
        cta_txt = QLabel("Need full power-user tools?")
        cta_txt.setObjectName("mutedLabel")
        ctal.addWidget(cta_txt, 1)
        b_adv_cta = QPushButton("Advanced Mode →")
        b_adv_cta.setCursor(Qt.CursorShape.PointingHandCursor)
        b_adv_cta.clicked.connect(lambda: self._apply_ui_mode("advanced"))
        ctal.addWidget(b_adv_cta)
        elay.addWidget(cta)
        elay.addStretch(1)
        ess_lay.addWidget(_make_scroll(easy_page), 1)

        # Sticky Save Setup Bar
        esave_bar = QFrame()
        esave_bar.setObjectName("stickyActionBar")
        esave_row = QHBoxLayout(esave_bar)
        esave_row.setContentsMargins(16, 10, 16, 10)
        esave_row.setSpacing(12)
        self.easy_save_status = QLabel("All changes save to your active profile.")
        self.easy_save_status.setObjectName("mutedLabel")
        esave_row.addWidget(self.easy_save_status, 1)
        b_save_setup = QPushButton("  Save Setup")
        b_save_setup.setIcon(_easy_qicon("check", size=20))
        b_save_setup.setIconSize(QSize(20, 20))
        b_save_setup.setObjectName("btnEasyPrimary")
        b_save_setup.setCursor(Qt.CursorShape.PointingHandCursor)
        b_save_setup.clicked.connect(self._save_easy_setup)
        esave_row.addWidget(b_save_setup)
        ess_lay.addWidget(esave_bar)
        self.settings_mode_stack.addWidget(easy_setup_shell)

        # Index 1: ADVANCED full settings & profiles (3 clean sub-tabs + sticky Save bar)
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)
        settings_sub = (
            "Paths • Steam / Game Pass / PTS / Linux • Themes • Profile Icon Templates"
            if sys.platform == "win32"
            else "Paths • Steam / PTS / Proton / Vulkan • Themes • Profile Icon Templates"
        )
        self._section_header(lay, "SETTINGS & PROFILES", settings_sub)

        self.adv_settings_tabs = QTabWidget()
        lay.addWidget(self.adv_settings_tabs, 1)

        # Sub-tab 1: Paths & Edition
        t_paths = QWidget()
        tp_lay = QVBoxLayout(t_paths)
        tp_lay.setContentsMargins(14, 14, 14, 14)
        tp_lay.setSpacing(12)

        paths_card = QFrame()
        paths_card.setObjectName("cardPanel")
        pc_lay = QVBoxLayout(paths_card)
        pc_lay.setContentsMargins(16, 14, 16, 14)
        pc_lay.setSpacing(10)
        pc_head = QLabel("GAME PATHS & EDITION")
        pc_head.setObjectName("cardHeading")
        pc_lay.addWidget(pc_head)

        form = QFormLayout()
        form.setSpacing(10)
        self.set_data = QLineEdit(self.cfg.game_data_dir)
        self.set_ini = QLineEdit(self.cfg.ini_path)
        self.set_dl = QLineEdit(self.cfg.downloads_dir)
        self.set_ba2 = QLineEdit(self.cfg.ba2_tool_dir)
        self.set_key = QLineEdit(self.cfg.nexus_api_key)
        self.set_key.setEchoMode(QLineEdit.EchoMode.Password)

        for lbl, edit, is_file in (
            ("Fallout 76 Data Dir:", self.set_data, False),
            ("Custom INI Path:", self.set_ini, True),
            ("Downloads Dir:", self.set_dl, False),
            ("BA2 Engine / Studio Dir:", self.set_ba2, False),
        ):
            r = QHBoxLayout()
            r.addWidget(edit, 1)
            br = QPushButton("Browse...")
            br.clicked.connect(lambda _c=False, e=edit, f=is_file: self._browse_edit(e, f))
            r.addWidget(br)
            form.addRow(lbl, r)
        form.addRow("Nexus API Key (fallback):", self.set_key)

        self.set_edition = QComboBox()
        ed_vals = [v for k, v in EDITION_LABELS.items() if sys.platform == "win32" or k != "gamepass"]
        self.set_edition.addItems(ed_vals)
        self.set_edition.setCurrentText(self._edition_label(self.cfg.game_edition))
        ed_row = QHBoxLayout()
        ed_row.addWidget(self.set_edition)
        b_det = QPushButton("Auto-Detect Installs")
        b_det.clicked.connect(self._auto_detect_installs)
        ed_row.addWidget(b_det)
        ed_row.addStretch(1)
        form.addRow("Game Edition:", ed_row)
        pc_lay.addLayout(form)
        tp_lay.addWidget(paths_card)
        tp_lay.addStretch(1)
        self.adv_settings_tabs.addTab(_make_scroll(t_paths), "Paths & Edition")

        # Sub-tab 2: Profiles & Icons
        t_prof = QWidget()
        tpr_lay = QVBoxLayout(t_prof)
        tpr_lay.setContentsMargins(14, 14, 14, 14)
        tpr_lay.setSpacing(12)

        pg = QGroupBox("Game Platform Profiles & Icon Templates")
        pl = QVBoxLayout(pg)
        top_p = QHBoxLayout()
        self.profiles_list = QListWidget()
        self.profiles_list.setMinimumHeight(180)
        self.profiles_list.itemDoubleClicked.connect(lambda _it: self._edit_sel_profile())
        top_p.addWidget(self.profiles_list, 1)
        pb = QVBoxLayout()
        for t, fn in (
            ("Set Active", self._activate_sel_profile),
            ("New Profile...", self._new_profile_dialog),
            ("Edit Profile...", self._edit_sel_profile),
            ("Save Current As...", self._save_current_as_profile),
            ("Delete", self._delete_sel_profile),
        ):
            b = QPushButton(t)
            b.clicked.connect(fn)
            pb.addWidget(b)
        pb.addStretch(1)
        top_p.addLayout(pb)
        pl.addLayout(top_p)

        ib = QHBoxLayout()
        ib.addWidget(QLabel("Icon Template:"))
        for tpl_id, tpl_label in TEMPLATE_SPECS:
            b = QPushButton(tpl_label)
            b.clicked.connect(lambda _c=False, t=tpl_id: self._set_profile_icon(f"template:{t}"))
            ib.addWidget(b)
        ib.addStretch(1)
        b_imp = QPushButton("Import Graphic...")
        b_imp.setObjectName("btnAccent")
        b_imp.clicked.connect(self._import_profile_icon)
        ib.addWidget(b_imp)
        pl.addLayout(ib)
        tpr_lay.addWidget(pg)
        tpr_lay.addStretch(1)
        self.adv_settings_tabs.addTab(_make_scroll(t_prof), "Profiles & Icons")

        # Sub-tab 3: Appearance & Updates
        t_app = QWidget()
        ta_lay = QVBoxLayout(t_app)
        ta_lay.setContentsMargins(14, 14, 14, 14)
        ta_lay.setSpacing(12)

        theme_card = QFrame()
        theme_card.setObjectName("cardPanel")
        tc_lay = QFormLayout(theme_card)
        tc_lay.setContentsMargins(16, 14, 16, 14)
        self.settings_theme_combo = QComboBox()
        self.settings_theme_combo.addItems([THEME_LABELS[m] for m in THEME_MODES])
        self.settings_theme_combo.setCurrentText(THEME_LABELS.get((self.cfg.theme or "system").lower(), "System"))
        self.settings_theme_combo.currentTextChanged.connect(self._on_theme_changed)
        tc_lay.addRow("Active Theme:", self.settings_theme_combo)
        ta_lay.addWidget(theme_card)

        ug = QGroupBox("Auto-Updater (HTTPS: https://f76.online)")
        ul = QVBoxLayout(ug)
        uform = QFormLayout()
        eps = list(self.cfg.update_endpoints or DEFAULT_UPDATE_ENDPOINTS)
        ep1 = eps[0] if len(eps) >= 1 else DEFAULT_UPDATE_ENDPOINTS[0]
        ep2 = eps[1] if len(eps) >= 2 else ""
        self.set_upd_ep1 = QLineEdit(ep1)
        self.set_upd_ep2 = QLineEdit(ep2)
        self.set_upd_channel = QComboBox()
        self.set_upd_channel.addItems(["stable", "beta"])
        self.set_upd_channel.setCurrentText((self.cfg.update_channel or "stable").lower())
        self.set_upd_hmac = QLineEdit(self.cfg.update_hmac_secret)
        self.set_upd_hmac.setEchoMode(QLineEdit.EchoMode.Password)
        self.set_upd_hmac.setPlaceholderText("Optional HMAC-SHA256 secret (or OWLMANAGER_UPDATE_SECRET)")
        uform.addRow("Primary Endpoint (HTTPS):", self.set_upd_ep1)
        uform.addRow("Secondary Endpoint (optional):", self.set_upd_ep2)
        uform.addRow("Channel:", self.set_upd_channel)
        uform.addRow("HMAC Secret (optional):", self.set_upd_hmac)
        ul.addLayout(uform)

        uchk = QHBoxLayout()
        self.chk_upd_auto = QCheckBox("Auto-check on startup")
        self.chk_upd_auto.setChecked(self.cfg.auto_check_updates)
        uchk.addWidget(self.chk_upd_auto)
        self.chk_upd_sha = QCheckBox("Require SHA-256 verification")
        self.chk_upd_sha.setChecked(self.cfg.update_sha256_required)
        uchk.addWidget(self.chk_upd_sha)
        uchk.addStretch(1)
        ul.addLayout(uchk)

        self.upd_adv_status = QLabel(f"Current version: v{__version__}  •  Ready")
        self.upd_adv_status.setObjectName("mutedLabel")
        self.upd_adv_status.setWordWrap(True)
        ul.addWidget(self.upd_adv_status)

        ubtn = QHBoxLayout()
        b_ucheck = QPushButton("Check for Updates")
        b_ucheck.setObjectName("btnAccent")
        b_ucheck.clicked.connect(lambda: self._check_for_updates(silent=False))
        ubtn.addWidget(b_ucheck)
        b_uprobe = QPushButton("Probe 25555 / 25545")
        b_uprobe.clicked.connect(self._probe_update_servers)
        ubtn.addWidget(b_uprobe)
        b_urb = QPushButton("Rollback Last Update")
        b_urb.clicked.connect(self._rollback_last_update)
        ubtn.addWidget(b_urb)
        ubtn.addStretch(1)
        ul.addLayout(ubtn)
        ta_lay.addWidget(ug)
        ta_lay.addStretch(1)
        self.adv_settings_tabs.addTab(_make_scroll(t_app), "Appearance & Updates")

        # Sub-tab 4: Backups & Logs (Mod snapshots, disabled folders, INI .bak, app updates)
        t_bak = QWidget()
        tb_lay = QVBoxLayout(t_bak)
        tb_lay.setContentsMargins(14, 14, 14, 14)
        tb_lay.setSpacing(10)

        bk_top = QHBoxLayout()
        bk_top.addWidget(QLabel("Quick Open:"))
        for lbl_b, fn_b in (
            ("Mod Backups", lambda: self._open_path(Path(self.cfg.game_data_dir).parent / "_OwlManager76_Backups")),
            ("INI Folder", lambda: self._open_path(Path(self.cfg.ini_path).parent)),
            ("Update Backups", lambda: self._open_path(get_update_backups_dir())),
            ("App Logs", lambda: self._open_path(get_log_dir())),
        ):
            bb = QPushButton(lbl_b)
            bb.clicked.connect(fn_b)
            bk_top.addWidget(bb)
        bk_top.addStretch(1)
        b_bk_ref = QPushButton("Refresh")
        b_bk_ref.clicked.connect(self._refresh_backups_view)
        bk_top.addWidget(b_bk_ref)
        tb_lay.addLayout(bk_top)

        self.backups_summary_lbl = QLabel("Scanning backups...")
        self.backups_summary_lbl.setObjectName("mutedLabel")
        tb_lay.addWidget(self.backups_summary_lbl)

        self.backups_tree = QTreeWidget()
        self.backups_tree.setHeaderLabels(["Type", "Name / Timestamp", "Size", "Location"])
        self.backups_tree.setRootIsDecorated(False)
        self.backups_tree.setAlternatingRowColors(True)
        self.backups_tree.setMinimumHeight(220)
        self.backups_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.backups_tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        tb_lay.addWidget(self.backups_tree, 1)

        bk_act = QHBoxLayout()
        bk_act.addStretch(1)
        b_bk_open = QPushButton("Open Selected Folder")
        b_bk_open.clicked.connect(self._open_selected_backup)
        bk_act.addWidget(b_bk_open)
        b_bk_res = QPushButton("Restore Selected")
        b_bk_res.setObjectName("btnAccent")
        b_bk_res.clicked.connect(self._restore_selected_backup)
        bk_act.addWidget(b_bk_res)
        tb_lay.addLayout(bk_act)
        self.adv_settings_tabs.addTab(t_bak, "Backups")

        # Sticky bottom action bar across all Advanced Settings sub-tabs
        adv_save_bar = QFrame()
        adv_save_bar.setObjectName("stickyActionBar")
        srow = QHBoxLayout(adv_save_bar)
        srow.setContentsMargins(14, 9, 14, 9)
        srow.addWidget(QLabel("Changes apply to the active profile."))
        srow.addStretch(1)
        b_val = QPushButton("Validate API Key")
        b_val.clicked.connect(self._validate_api)
        srow.addWidget(b_val)
        b_save = QPushButton("Save Settings")
        b_save.setObjectName("btnAccent")
        b_save.clicked.connect(self._save_settings)
        srow.addWidget(b_save)
        lay.addWidget(adv_save_bar)

        self.settings_mode_stack.addWidget(page)
        self._views["settings"] = self.settings_mode_stack
        self.stack.addWidget(self.settings_mode_stack)

    def _browse_edit(self, edit: QLineEdit, is_file: bool) -> None:
        if is_file:
            p, _ = QFileDialog.getOpenFileName(self, "Select File", edit.text())
        else:
            p = QFileDialog.getExistingDirectory(self, "Select Folder", edit.text())
        if p:
            edit.setText(p)

    def _jump_to_backups_tab(self) -> None:
        self._apply_ui_mode("advanced", save=True)
        self._select_view("settings")
        if hasattr(self, "adv_settings_tabs"):
            self.adv_settings_tabs.setCurrentIndex(3)
        self._refresh_backups_view()

    def _refresh_backups_view(self) -> None:
        if not hasattr(self, "backups_tree"):
            return
        self.backups_tree.clear()
        data_dir = Path(self.cfg.game_data_dir)
        game_root = data_dir.parent
        mod_bak_root = game_root / "_OwlManager76_Backups"
        ini_dir = Path(self.cfg.ini_path).parent
        upd_bak_dir = get_update_backups_dir()

        mod_cnt = ini_cnt = upd_cnt = dis_cnt = 0

        # 1. Mod file overwrite snapshots (_OwlManager76_Backups/<timestamp>/)
        if mod_bak_root.is_dir():
            for snap in sorted((p for p in mod_bak_root.iterdir() if p.is_dir()), reverse=True):
                files = [f for f in snap.rglob("*") if f.is_file() and f.name != BACKUP_MANIFEST_NAME]
                sz = sum(f.stat().st_size for f in files)
                label = f"{snap.name} ({len(files)} file(s))"
                mf = snap / BACKUP_MANIFEST_NAME
                if mf.is_file():
                    try:
                        mdata = json.loads(mf.read_text(encoding="utf-8"))
                        arch_name = str(mdata.get("archive") or "").strip()
                        if arch_name:
                            label = f"{snap.name} — {arch_name} ({len(files)} file(s))"
                    except (OSError, json.JSONDecodeError):
                        pass
                it = QTreeWidgetItem(["Mod Files", label, _format_bytes(sz), str(snap)])
                it.setData(0, Qt.ItemDataRole.UserRole, ("mod_snap", str(snap)))
                self.backups_tree.addTopLevelItem(it)
                mod_cnt += 1

        # 2. Disabled folders inside Data/ (e.g. Strings.disabled_20261219)
        if data_dir.is_dir():
            for d in sorted((p for p in data_dir.iterdir() if p.is_dir() and ".disabled" in p.name.lower()), reverse=True):
                files = [f for f in d.rglob("*") if f.is_file()]
                sz = sum(f.stat().st_size for f in files)
                it = QTreeWidgetItem(["Disabled Folder", d.name, _format_bytes(sz), str(d)])
                it.setData(0, Qt.ItemDataRole.UserRole, ("disabled_dir", str(d)))
                self.backups_tree.addTopLevelItem(it)
                dis_cnt += 1

        # 3. INI backups (*.bak)
        if ini_dir.is_dir():
            for bak in sorted(ini_dir.glob("*.bak"), key=lambda p: p.stat().st_mtime, reverse=True):
                sz = bak.stat().st_size
                it = QTreeWidgetItem(["INI Backup", bak.name, _format_bytes(sz), str(bak)])
                it.setData(0, Qt.ItemDataRole.UserRole, ("ini_bak", str(bak)))
                self.backups_tree.addTopLevelItem(it)
                ini_cnt += 1

        # 4. App self-update backups (backup_*.zip)
        if upd_bak_dir.is_dir():
            for z in sorted(upd_bak_dir.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
                sz = z.stat().st_size
                it = QTreeWidgetItem(["App Update", z.name, _format_bytes(sz), str(z)])
                it.setData(0, Qt.ItemDataRole.UserRole, ("app_zip", str(z)))
                self.backups_tree.addTopLevelItem(it)
                upd_cnt += 1

        summary = f"{mod_cnt} mod snapshot(s)  •  {dis_cnt} disabled folder(s)  •  {ini_cnt} INI backup(s)  •  {upd_cnt} app backup(s)"
        self.backups_summary_lbl.setText(summary)
        if hasattr(self, "easy_backups_lbl"):
            self.easy_backups_lbl.setText(summary)

    def _open_selected_backup(self) -> None:
        sel = self.backups_tree.selectedItems()
        if not sel:
            QMessageBox.information(self, "No Backup Selected", "Select a backup row first.")
            return
        _kind, path_str = sel[0].data(0, Qt.ItemDataRole.UserRole)
        p = Path(path_str)
        self._open_path(p if p.is_dir() else p.parent)

    def _restore_selected_backup(self) -> None:
        sel = self.backups_tree.selectedItems()
        if not sel:
            QMessageBox.information(self, "No Backup Selected", "Select a backup row to restore.")
            return
        kind, path_str = sel[0].data(0, Qt.ItemDataRole.UserRole)
        p = Path(path_str)
        if kind == "app_zip":
            self._rollback_last_update()
            return
        try:
            if kind == "mod_snap":
                if not p.is_dir():
                    QMessageBox.warning(self, "Missing", f"Backup folder not found:\n{p}")
                    return
                files = [f for f in p.rglob("*") if f.is_file() and f.name != BACKUP_MANIFEST_NAME]
                if QMessageBox.question(
                    self, "Restore Mod Backup",
                    f"Restore {len(files)} file(s) from {p.name} back into your Fallout 76 folder?\n\nExisting files will be backed up first.",
                ) != QMessageBox.StandardButton.Yes:
                    return
                game_root = Path(self.cfg.game_data_dir).parent
                pre_stamp = _unique_backup_stamp(game_root)
                pre_backed: list[str] = []
                restored_rels: list[str] = []
                restored = 0
                for src in files:
                    rel = src.relative_to(p)
                    dst = game_root / rel
                    if dst.is_file():
                        pre_dst = game_root / "_OwlManager76_Backups" / pre_stamp / rel
                        pre_dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(dst, pre_dst)
                        pre_backed.append(str(rel).replace("\\", "/"))
                    _atomic_copy(src, dst)
                    emit("INFO", f"Restored backup file: {src} -> {dst}")
                    restored_rels.append(str(rel).replace("\\", "/"))
                    restored += 1
                if pre_backed:
                    pre_mf = game_root / "_OwlManager76_Backups" / pre_stamp / BACKUP_MANIFEST_NAME
                    pre_mf.write_text(
                        json.dumps({
                            "timestamp": pre_stamp,
                            "archive": f"pre-restore of {p.name}",
                            "config_policy": "restore_backup",
                            "backed_up": pre_backed,
                            "installed": restored_rels,
                        }, indent=2),
                        encoding="utf-8",
                    )
                self._refresh_load_order()
                self._refresh_ba2_list()
                self._refresh_backups_view()
                extra_msg = f" (pre-restore backup: {pre_stamp})" if pre_backed else ""
                self._set_status(f"Restored {restored} file(s) from {p.name}{extra_msg}.", "ok")
                QMessageBox.information(self, "Restore Complete", f"Restored {restored} file(s) from {p.name}{extra_msg}.")
            elif kind == "ini_bak":
                if not p.is_file():
                    QMessageBox.warning(self, "Missing", f"INI backup not found:\n{p}")
                    return
                import re as _re
                orig_name = _re.sub(r"\.\d{8}_\d{6}\.bak$", "", p.name, flags=_re.IGNORECASE)
                if orig_name == p.name:
                    orig_name = p.name[:-4] if p.name.lower().endswith(".bak") else p.name
                dst = p.parent / orig_name
                if QMessageBox.question(
                    self, "Restore INI Backup",
                    f"Restore {p.name} to {dst.name}?\n(The current {dst.name} will be backed up first.)",
                ) != QMessageBox.StandardButton.Yes:
                    return
                if dst.is_file():
                    import datetime as _dt
                    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                    bak_cur = dst.with_name(f"{dst.name}.{stamp}.bak")
                    shutil.copy2(dst, bak_cur)
                    emit("INFO", f"Backup current INI before restore: {dst} -> {bak_cur}")
                shutil.copy2(p, dst)
                emit("OK", f"Restored INI: {p} -> {dst}")
                self._refresh_ini_tweaks()
                self._refresh_load_order()
                self._refresh_backups_view()
                self._set_status(f"Restored {dst.name} from {p.name}.", "ok")
                QMessageBox.information(self, "Restore Complete", f"Restored {dst.name} from {p.name}.")
            elif kind == "disabled_dir":
                base_name = p.name.split(".disabled", 1)[0]
                dst = p.parent / base_name
                if dst.exists():
                    QMessageBox.warning(self, "Target Exists", f"{dst} already exists. Rename or remove it first.")
                    return
                if QMessageBox.question(
                    self, "Re-enable Disabled Folder",
                    f"Rename {p.name} back to {base_name}?",
                ) != QMessageBox.StandardButton.Yes:
                    return
                p.rename(dst)
                emit("OK", f"Re-enabled folder: {p} -> {dst}")
                self._refresh_backups_view()
                self._set_status(f"Re-enabled {base_name}.", "ok")
                QMessageBox.information(self, "Restored", f"Renamed {p.name} -> {base_name}.")
        except Exception as exc:
            emit_exception(f"Restore failed ({kind}: {p})", exc)
            QMessageBox.critical(self, "Restore Failed", f"Could not restore {p.name}:\n{exc}")

    def _auto_detect_installs(self, auto_save: bool = False) -> None:
        found = discover_installs()
        if not found:
            none_msg = (
                "No Steam (registry / libraryfolders.vdf), PTS, or Game Pass (.GamingRoot / XboxGames) Fallout 76 installs found."
                if sys.platform == "win32"
                else "No Steam (native / Flatpak / Snap / libraryfolders.vdf), PTS, or Proton Fallout 76 installs found."
            )
            QMessageBox.information(self, "None Found", none_msg)
            return

        def _norm_dir(path_str: str) -> str:
            return os.path.normcase(os.path.normpath(path_str.strip())) if path_str.strip() else ""

        def _make_profile_name(item: dict[str, str]) -> str:
            ed = item["edition"]
            drv = Path(item["data_dir"]).drive or ""
            nm = f"{self._edition_label(ed)} ({drv})" if drv else self._edition_label(ed)
            if item.get("has_esm") != "1":
                nm += " [no esm]"
            return nm

        def _find_profile_by_dir(data_dir: str) -> GameProfile | None:
            nd = _norm_dir(data_dir)
            for p in self.cfg.profiles:
                if _norm_dir(p.game_data_dir) == nd:
                    return p
            return None

        def _use_as_new_or_existing(chosen: dict[str, str]) -> tuple[GameProfile, bool]:
            """Activate matching profile if found, else append a new profile (NEVER overwrites another!)."""
            existing = _find_profile_by_dir(chosen["data_dir"])
            if existing is not None:
                self._activate_profile(existing)
                return existing, False
            new_p = GameProfile(
                id=uuid.uuid4().hex[:8],
                name=_make_profile_name(chosen),
                edition=chosen["edition"],
                game_data_dir=chosen["data_dir"],
                ini_path=chosen["ini_path"],
                launch_url=chosen.get("launch_url") or default_launch_url(chosen["edition"]),
            )
            self.cfg.profiles.append(new_p)
            self._activate_profile(new_p)
            return new_p, True

        def _replace_active(chosen: dict[str, str]) -> None:
            self.set_data.setText(chosen["data_dir"])
            self.set_ini.setText(chosen["ini_path"])
            self.set_edition.setCurrentText(self._edition_label(chosen["edition"]))
            if auto_save:
                self._save_settings()

        if len(found) == 1:
            item = found[0]
            active = self.cfg.active_profile()
            cur_norm = _norm_dir(active.game_data_dir) if active else ""
            if _find_profile_by_dir(item["data_dir"]) is not None or (cur_norm and cur_norm != _norm_dir(item["data_dir"])):
                prof, created = _use_as_new_or_existing(item)
                verb = "Added & switched to new profile" if created else "Switched to existing profile"
                QMessageBox.information(
                    self,
                    "Detected",
                    f"{verb}: {prof.name}\nData: {item['data_dir']}\nCustom INI: {item['ini_path']}\nPrefs INI: {prefs_ini_for_custom(Path(item['ini_path']))}",
                )
            else:
                _replace_active(item)
                if not auto_save:
                    QMessageBox.information(
                        self,
                        "Detected",
                        f"Found {self._edition_label(item['edition'])} via {item.get('source', '')}:\n"
                        f"Data: {item['data_dir']}\nINI: {item['ini_path']}",
                    )
            return

        # Multiple installs found (e.g. Steam + PTS + Game Pass Project76) — safe profile actions!
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Detected {len(found)} Fallout 76 Install(s)")
        dlg.setMinimumWidth(700)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(10)

        head = QLabel(f"Found {len(found)} Fallout 76 installation(s)")
        head.setObjectName("sectionTitle")
        lay.addWidget(head)

        scan_desc = (
            "Existing profiles are never overwritten unless you explicitly click 'Replace Active Profile'.\n"
            "Scanned Steam registry, libraryfolders.vdf, appmanifest ACF, Xbox .GamingRoot, XboxGames, and My Games (incl. OneDrive)."
            if sys.platform == "win32"
            else "Existing profiles are never overwritten unless you explicitly click 'Replace Active Profile'.\n"
            "Scanned native, Flatpak, and Snap Steam libraries (libraryfolders.vdf & appmanifest ACF) and Proton compatdata."
        )
        sub = QLabel(scan_desc)
        sub.setObjectName("mutedLabel")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        lst = QListWidget()
        for item in found:
            ed = self._edition_label(item["edition"])
            esm = "✓ ESM" if item.get("has_esm") == "1" else "✗ no esm"
            pref = item.get("ini_prefix", "Fallout76")
            src = item.get("source", "")
            matched = _find_profile_by_dir(item["data_dir"])
            tag = f"  [Profile: {matched.name}]" if matched else "  [New]"
            lst.addItem(f"[{ed}] {esm}  •  {pref}*.ini  •  {src}{tag}\n    {item['data_dir']}")
        lst.setCurrentRow(0)
        lay.addWidget(lst)

        btns = QHBoxLayout()
        b_all = QPushButton("Add All as Profiles")
        b_replace = QPushButton("Replace Active Profile")
        b_cancel = QPushButton("Cancel")
        b_add_use = QPushButton("Add as New Profile & Use")
        b_add_use.setObjectName("btnEasyPrimary")
        b_add_use.setDefault(True)
        btns.addWidget(b_all)
        btns.addWidget(b_replace)
        btns.addStretch(1)
        btns.addWidget(b_cancel)
        btns.addWidget(b_add_use)
        lay.addLayout(btns)

        def _do_add_use() -> None:
            r = max(0, lst.currentRow())
            prof, created = _use_as_new_or_existing(found[r])
            if hasattr(self, "easy_save_status"):
                self.easy_save_status.setText(
                    f"{'Added' if created else 'Switched to'} profile '{prof.name}' ✓"
                )
            emit("OK", f"{'Added' if created else 'Activated'} profile '{prof.name}' ({prof.game_data_dir}).")
            dlg.accept()

        def _do_replace() -> None:
            r = max(0, lst.currentRow())
            _replace_active(found[r])
            if hasattr(self, "easy_save_status"):
                self.easy_save_status.setText("Active profile updated ✓")
            dlg.accept()

        def _add_all() -> None:
            existing_dirs = {_norm_dir(p.game_data_dir) for p in self.cfg.profiles if p.game_data_dir}
            added = 0
            sel_item = found[max(0, lst.currentRow())]
            for item in found:
                norm = _norm_dir(item["data_dir"])
                if norm in existing_dirs:
                    continue
                self.cfg.profiles.append(
                    GameProfile(
                        id=uuid.uuid4().hex[:8],
                        name=_make_profile_name(item),
                        edition=item["edition"],
                        game_data_dir=item["data_dir"],
                        ini_path=item["ini_path"],
                        launch_url=item.get("launch_url") or default_launch_url(item["edition"]),
                    )
                )
                existing_dirs.add(norm)
                added += 1
            save_config(self.cfg)
            target_prof = _find_profile_by_dir(sel_item["data_dir"])
            if target_prof is not None:
                self._activate_profile(target_prof)
            else:
                self._refresh_profile_selectors()
            if hasattr(self, "easy_save_status"):
                self.easy_save_status.setText(f"Added {added} profile(s) ✓")
            QMessageBox.information(self, "Profiles Updated", f"Added {added} new profile(s) from detected installs.")
            dlg.accept()

        lst.itemDoubleClicked.connect(lambda _it: _do_add_use())
        b_add_use.clicked.connect(_do_add_use)
        b_replace.clicked.connect(_do_replace)
        b_all.clicked.connect(_add_all)
        b_cancel.clicked.connect(dlg.reject)
        dlg.exec()

    def _refresh_profile_selectors(self) -> None:
        active = self.cfg.active_profile()
        self.sb_profile_combo.blockSignals(True)
        self.sb_profile_combo.clear()
        for p in self.cfg.profiles:
            self.sb_profile_combo.addItem(p.name, p.id)
        if active:
            idx = self.sb_profile_combo.findData(active.id)
            if idx >= 0:
                self.sb_profile_combo.setCurrentIndex(idx)
        self.sb_profile_combo.blockSignals(False)

        self.profiles_list.clear()
        sel_idx = 0
        for i, p in enumerate(self.cfg.profiles):
            is_act = bool(active and p.id == active.id)
            if is_act:
                sel_idx = i
            mark = "★ " if is_act else "  "
            self.profiles_list.addItem(f"{mark}{p.name}  [{self._edition_label(p.edition)}]  {p.game_data_dir}")
        if self.cfg.profiles:
            self.profiles_list.setCurrentRow(sel_idx)
        self.pill_ed.setText(self._edition_label(self.cfg.game_edition))
        if hasattr(self, "easy_profile_combo"):
            self.easy_profile_combo.blockSignals(True)
            self.easy_profile_combo.clear()
            for p in self.cfg.profiles:
                self.easy_profile_combo.addItem(f"{p.name} [{self._edition_label(p.edition)}]", p.id)
            if active:
                eidx = self.easy_profile_combo.findData(active.id)
                if eidx >= 0:
                    self.easy_profile_combo.setCurrentIndex(eidx)
            self.easy_profile_combo.blockSignals(False)
        if hasattr(self, "easy_game_status"):
            has_esm = (Path(self.cfg.game_data_dir) / "SeventySix.esm").is_file()
            ed_lbl = self._edition_label(self.cfg.game_edition)
            self.easy_game_status.setText(f"Found on {ed_lbl} ✓" if has_esm else f"Needs Setup ({ed_lbl})")
            self.easy_game_path.setText(self.cfg.game_data_dir)
        if hasattr(self, "easy_custom_ini_lbl"):
            custom_p = Path(self.cfg.ini_path)
            prefs_p = prefs_ini_for_custom(custom_p)
            self.easy_custom_ini_lbl.setText(f"Custom INI: {custom_p}")
            self.easy_prefs_ini_lbl.setText(f"Prefs INI: {prefs_p}")
        self._refresh_profile_icons()

    def _refresh_easy_theme_swatches(self) -> None:
        cur = (self.cfg.theme or "system").lower()
        for tm, btn in getattr(self, "_easy_theme_btns", {}).items():
            btn.setObjectName("easyPickBtnActive" if tm == cur else "easyPickBtn")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _refresh_profile_icons(self) -> None:
        prof = self.cfg.active_profile()
        spec = prof.icon if prof else "template:owl"
        pix = _pil_to_qpixmap(load_profile_icon(spec, size=36))
        self.sb_prof_icon.setPixmap(pix)
        self.hdr_prof_icon.setPixmap(pix)
        if hasattr(self, "easy_home_icon"):
            self.easy_home_icon.setPixmap(_pil_to_qpixmap(load_profile_icon(spec, size=64)))
        if hasattr(self, "easy_prof_icon"):
            self.easy_prof_icon.setPixmap(_pil_to_qpixmap(load_profile_icon(spec, size=48)))

    def _activate_profile(self, prof: GameProfile) -> None:
        self.cfg.active_profile_id = prof.id
        self.cfg.sync_from_active_profile()
        save_config(self.cfg)
        self.set_data.setText(self.cfg.game_data_dir)
        self.set_ini.setText(self.cfg.ini_path)
        self.set_edition.setCurrentText(self._edition_label(self.cfg.game_edition))
        self._refresh_profile_selectors()
        self._refresh_load_order()
        self._refresh_ini_tweaks()
        self._refresh_ba2_list()
        self._refresh_home_cards()

    def _on_profile_combo_changed(self, idx: int) -> None:
        pid = self.sb_profile_combo.itemData(idx)
        for p in self.cfg.profiles:
            if p.id == pid:
                self._activate_profile(p)
                return

    def _on_easy_profile_combo_changed(self, idx: int) -> None:
        pid = self.easy_profile_combo.itemData(idx)
        for p in self.cfg.profiles:
            if p.id == pid:
                self._activate_profile(p)
                return

    def _save_easy_setup(self) -> None:
        prof = self.cfg.active_profile()
        try:
            save_config(self.cfg)
        except Exception as exc:
            if hasattr(self, "easy_save_status"):
                self.easy_save_status.setText(f"Save failed: {exc}")
            QMessageBox.critical(self, "Save Failed", f"Could not save setup:\n{exc}")
            return
        self._refresh_profile_selectors()
        self._refresh_home_cards()
        msg = f"Setup saved ✓ ({prof.name})" if prof else "Setup saved ✓"
        if hasattr(self, "easy_save_status"):
            self.easy_save_status.setText(msg)
        emit("OK", msg)
        QMessageBox.information(self, "Setup Saved", msg)

    def _activate_sel_profile(self) -> None:
        r = self.profiles_list.currentRow()
        if 0 <= r < len(self.cfg.profiles):
            self._activate_profile(self.cfg.profiles[r])

    def _open_profile_editor(self, existing: GameProfile | None = None, seed: dict[str, str] | None = None) -> GameProfile | None:
        """Full Profile Editor dialog: name, edition, data dir, custom INI path, launch URL, icon."""
        is_new = existing is None
        dlg = QDialog(self)
        dlg.setWindowTitle("New Profile" if is_new else f"Edit Profile — {existing.name}")
        dlg.setMinimumWidth(560)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(10)

        head = QLabel("Create Game Profile" if is_new else f"Edit Profile: {existing.name}")
        head.setObjectName("sectionTitle")
        lay.addWidget(head)

        form = QFormLayout()
        init_name = existing.name if existing else (seed.get("name", "") if seed else "")
        init_ed = existing.edition if existing else (seed.get("edition", self.cfg.game_edition) if seed else self.cfg.game_edition)
        init_data = existing.game_data_dir if existing else (seed.get("game_data_dir", self.set_data.text().strip()) if seed else self.set_data.text().strip())
        init_ini = existing.ini_path if existing else (seed.get("ini_path", self.set_ini.text().strip()) if seed else self.set_ini.text().strip())
        init_url = existing.launch_url if existing else (seed.get("launch_url", default_launch_url(init_ed)) if seed else default_launch_url(init_ed))
        icon_state = {"spec": existing.icon if existing else (seed.get("icon", "template:owl") if seed else "template:owl")}

        ed_name = QLineEdit(init_name)
        ed_name.setPlaceholderText("e.g. Steam Main, Xbox Game Pass, Proton / Deck")
        form.addRow("Profile Name:", ed_name)

        cb_ed = QComboBox()
        ed_keys = [k for k in EDITION_LABELS if sys.platform == "win32" or k != "gamepass"]
        for k in ed_keys:
            cb_ed.addItem(EDITION_LABELS[k], k)
        idx = cb_ed.findData(init_ed)
        if idx >= 0:
            cb_ed.setCurrentIndex(idx)
        form.addRow("Game Edition:", cb_ed)

        ed_data = QLineEdit(init_data)
        r_data = QHBoxLayout()
        r_data.addWidget(ed_data, 1)
        b_data = QPushButton("Browse...")
        b_data.clicked.connect(lambda: self._browse_edit(ed_data, False))
        r_data.addWidget(b_data)
        form.addRow("Data Folder:", r_data)

        ed_ini = QLineEdit(init_ini)
        r_ini = QHBoxLayout()
        r_ini.addWidget(ed_ini, 1)
        b_ini = QPushButton("Browse...")
        b_ini.clicked.connect(lambda: self._browse_edit(ed_ini, True))
        r_ini.addWidget(b_ini)
        form.addRow("Custom INI Path:", r_ini)

        ed_url = QLineEdit(init_url)
        ed_url.setPlaceholderText("steam://rungameid/1151340 (blank for Game Pass / manual)")
        form.addRow("Launch URL:", ed_url)
        lay.addLayout(form)

        # Auto-adjust INI filename & launch URL when switching edition
        def _on_ed_change(_i: int) -> None:
            ek = str(cb_ed.currentData() or "steam")
            cur_ini = ed_ini.text().strip()
            if not cur_ini or Path(cur_ini).name.lower() in ("fallout76custom.ini", "project76custom.ini"):
                ed_ini.setText(str(default_ini_for_edition(ek)))
            cur_url = ed_url.text().strip()
            if not cur_url or cur_url.startswith("steam://rungameid/"):
                ed_url.setText(default_launch_url(ek))

        cb_ed.currentIndexChanged.connect(_on_ed_change)

        # Icon preview + 6 template thumbnails + import
        ic_row = QHBoxLayout()
        ic_row.setSpacing(6)
        lbl_ic = QLabel()
        lbl_ic.setFixedSize(44, 44)
        lbl_ic.setPixmap(_pil_to_qpixmap(load_profile_icon(icon_state["spec"], size=44)))
        ic_row.addWidget(lbl_ic)

        def _pick_tpl(spec: str) -> None:
            icon_state["spec"] = spec
            lbl_ic.setPixmap(_pil_to_qpixmap(load_profile_icon(spec, size=44)))

        for tpl_id, tpl_label in TEMPLATE_SPECS:
            tb = QPushButton()
            tb.setIcon(QIcon(_pil_to_qpixmap(load_profile_icon(f"template:{tpl_id}", size=28))))
            tb.setIconSize(QSize(28, 28))
            tb.setFixedSize(38, 38)
            tb.setToolTip(tpl_label)
            tb.clicked.connect(lambda _c=False, t=tpl_id: _pick_tpl(f"template:{t}"))
            ic_row.addWidget(tb)
        b_imp = QPushButton("Import...")
        prof_id_for_icon = existing.id if existing else uuid.uuid4().hex[:8]
        b_imp.clicked.connect(
            lambda: (
                lambda picked: _pick_tpl(import_custom_icon(Path(picked), prof_id_for_icon)) if picked else None
            )(QFileDialog.getOpenFileName(dlg, "Import Profile Icon", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.ico)")[0])
        )
        ic_row.addWidget(b_imp)
        ic_row.addStretch(1)
        lay.addLayout(ic_row)

        btns = QHBoxLayout()
        b_cancel = QPushButton("Cancel")
        b_save = QPushButton("Save Profile")
        b_save.setObjectName("btnEasyPrimary")
        b_save.setDefault(True)
        btns.addStretch(1)
        btns.addWidget(b_cancel)
        btns.addWidget(b_save)
        lay.addLayout(btns)

        result: dict[str, GameProfile | None] = {"prof": None}

        def _do_save() -> None:
            nm = ed_name.text().strip()
            if not nm:
                QMessageBox.warning(dlg, "Name Required", "Enter a profile name before saving.")
                ed_name.setFocus()
                return
            ek = str(cb_ed.currentData() or detect_edition_for_path(ed_data.text()))
            data_s = ed_data.text().strip()
            ini_s = ed_ini.text().strip() or str(default_ini_for_edition(ek))
            url_s = ed_url.text().strip()
            prev_active_id = self.cfg.active_profile_id
            prev_fields: dict[str, str] | None = None
            appended = False
            if existing is not None:
                prev_fields = {
                    "name": existing.name,
                    "edition": existing.edition,
                    "game_data_dir": existing.game_data_dir,
                    "ini_path": existing.ini_path,
                    "launch_url": existing.launch_url,
                    "icon": existing.icon,
                }
                existing.name = nm
                existing.edition = ek
                existing.game_data_dir = data_s
                existing.ini_path = ini_s
                existing.launch_url = url_s
                existing.icon = icon_state["spec"]
                result["prof"] = existing
            else:
                new_p = GameProfile(
                    id=prof_id_for_icon,
                    name=nm,
                    edition=ek,
                    game_data_dir=data_s,
                    ini_path=ini_s,
                    launch_url=url_s,
                    icon=icon_state["spec"],
                )
                self.cfg.profiles.append(new_p)
                appended = True
                result["prof"] = new_p
            try:
                self._activate_profile(result["prof"])
            except Exception as exc:
                self.cfg.active_profile_id = prev_active_id
                if appended and result["prof"] in self.cfg.profiles:
                    self.cfg.profiles.remove(result["prof"])
                elif existing is not None and prev_fields is not None:
                    for fk, fv in prev_fields.items():
                        setattr(existing, fk, fv)
                self.cfg.sync_from_active_profile()
                QMessageBox.critical(dlg, "Save Failed", f"Could not save profile:\n{exc}")
                return
            emit("OK", f"Saved profile '{nm}' [{self._edition_label(ek)}].")
            dlg.accept()

        b_save.clicked.connect(_do_save)
        b_cancel.clicked.connect(dlg.reject)
        dlg.exec()
        return result["prof"]

    def _new_profile_dialog(self) -> None:
        self._open_profile_editor(existing=None)

    def _edit_sel_profile(self) -> None:
        r = self.profiles_list.currentRow()
        if 0 <= r < len(self.cfg.profiles):
            self._open_profile_editor(existing=self.cfg.profiles[r])
        else:
            active = self.cfg.active_profile()
            if active:
                self._open_profile_editor(existing=active)

    def _save_current_as_profile(self) -> None:
        lbl = self.set_edition.currentText()
        ed = next((k for k, v in EDITION_LABELS.items() if v == lbl), self.cfg.game_edition)
        active = self.cfg.active_profile()
        seed = {
            "name": f"{self._edition_label(ed)} Profile",
            "edition": ed,
            "game_data_dir": self.set_data.text().strip(),
            "ini_path": self.set_ini.text().strip(),
            "launch_url": default_launch_url(ed),
            "icon": active.icon if active else "template:owl",
        }
        self._open_profile_editor(existing=None, seed=seed)

    def _delete_sel_profile(self) -> None:
        r = self.profiles_list.currentRow()
        if r < 0 or len(self.cfg.profiles) <= 1:
            return
        rem = self.cfg.profiles.pop(r)
        if self.cfg.active_profile_id == rem.id:
            self._activate_profile(self.cfg.profiles[0])
        else:
            save_config(self.cfg)
            self._refresh_profile_selectors()

    def _set_profile_icon(self, spec: str) -> None:
        prof = self.cfg.active_profile()
        if not prof:
            return
        prof.icon = spec
        save_config(self.cfg)
        self._refresh_profile_icons()
        emit("OK", f"Profile icon updated for {prof.name}.")

    def _import_profile_icon(self) -> None:
        prof = self.cfg.active_profile()
        if not prof:
            return
        picked, _ = QFileDialog.getOpenFileName(self, "Import Profile Icon", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.ico)")
        if picked:
            self._set_profile_icon(import_custom_icon(Path(picked), prof.id))

    def _save_settings(self) -> None:
        self.cfg.game_data_dir = self.set_data.text().strip()
        self.cfg.ini_path = self.set_ini.text().strip()
        self.cfg.downloads_dir = self.set_dl.text().strip()
        self.cfg.ba2_tool_dir = self.set_ba2.text().strip()
        self.cfg.nexus_api_key = self.set_key.text().strip()
        if hasattr(self, "set_upd_ep1"):
            eps = [self.set_upd_ep1.text().strip(), self.set_upd_ep2.text().strip()]
            self.cfg.update_endpoints = [e for e in eps if e] or list(DEFAULT_UPDATE_ENDPOINTS)
            self.cfg.update_channel = self.set_upd_channel.currentText().strip() or "stable"
            self.cfg.update_hmac_secret = self.set_upd_hmac.text().strip()
            self.cfg.auto_check_updates = self.chk_upd_auto.isChecked()
            self.cfg.update_consent_asked = True
            self.cfg.update_sha256_required = self.chk_upd_sha.isChecked()
        lbl = self.set_edition.currentText()
        self.cfg.game_edition = next((k for k, v in EDITION_LABELS.items() if v == lbl), "steam")
        prof = self.cfg.active_profile()
        if prof:
            old_ed = prof.edition
            prof.game_data_dir = self.cfg.game_data_dir
            prof.ini_path = self.cfg.ini_path
            prof.edition = self.cfg.game_edition
            if old_ed != prof.edition:
                prof.launch_url = default_launch_url(prof.edition)
        try:
            save_config(self.cfg)
        except Exception as exc:
            QMessageBox.critical(self, "Save Failed", f"Could not write config:\n{exc}")
            return
        self._refresh_profile_selectors()
        self._refresh_load_order()
        self._refresh_ini_tweaks()
        self._refresh_ba2_list()
        self._refresh_home_cards()
        msg = f"Settings saved" + (f" (active profile: {prof.name})." if prof else ".")
        emit("OK", msg)
        QMessageBox.information(self, "Saved", msg)

    # ── Auto-Updater (HTTPS default: https://f76.online) ───────────────────

    def _current_update_endpoints(self) -> list[str]:
        if hasattr(self, "set_upd_ep1"):
            eps = [self.set_upd_ep1.text().strip(), self.set_upd_ep2.text().strip()]
            clean = [e for e in eps if e]
            if clean:
                return clean
        return list(self.cfg.update_endpoints or DEFAULT_UPDATE_ENDPOINTS)

    def _set_updater_status(self, text: str) -> None:
        if hasattr(self, "easy_upd_status"):
            self.easy_upd_status.setText(text)
        if hasattr(self, "upd_adv_status"):
            self.upd_adv_status.setText(text)

    def _probe_update_servers(self) -> None:
        eps = self._current_update_endpoints()

        def _done(results) -> None:
            lines = []
            for r in results:
                mark = "ONLINE" if r.reachable else "OFFLINE"
                lines.append(f"[{mark}] {r.endpoint}  ({r.latency_ms:.0f} ms) — {r.detail}")
            summary = "\n".join(lines)
            self._set_updater_status(" | ".join(f"{r.endpoint}: {'OK' if r.reachable else 'OFFLINE'}" for r in results))
            emit("INFO", f"Update endpoint probe:\n{summary}")
            QMessageBox.information(self, "Update Endpoint Probe", summary)

        self._run_bg(lambda: probe_update_endpoints(eps), _done, "Probing update endpoints (25555 / 25545)...")

    def _maybe_prompt_startup_update_consent(self) -> None:
        if self.cfg.update_consent_asked or not self.isVisible():
            return
        self._prompt_startup_update_consent()

    def _prompt_startup_update_consent(self) -> bool:
        if self.cfg.update_consent_asked:
            return self.cfg.auto_check_updates
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Automatic Update Checks")
        box.setText("Would you like OwlManager76 to check for updates automatically on startup?")
        box.setInformativeText(
            "When enabled, OwlManager76 sends a read-only HTTPS check to f76.online on launch "
            "and reminds you when a newer release is available. Updates are never downloaded or "
            "installed without your confirmation.\n\n"
            "You can change this anytime in Settings → Updates."
        )
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        btn_yes = box.button(QMessageBox.StandardButton.Yes)
        btn_no = box.button(QMessageBox.StandardButton.No)
        if btn_yes is not None:
            btn_yes.setText("Yes, Check on Startup")
        if btn_no is not None:
            btn_no.setText("No, Manual Only")
        res = box.exec()
        enabled = res == QMessageBox.StandardButton.Yes
        self.cfg.update_consent_asked = True
        self.cfg.auto_check_updates = enabled
        if hasattr(self, "chk_upd_auto"):
            self.chk_upd_auto.setChecked(enabled)
        save_config(self.cfg)
        emit(
            "INFO",
            f"Startup update checks {'enabled' if enabled else 'disabled (manual only)'} by user.",
        )
        if enabled:
            self._check_for_updates(silent=True)
        return enabled

    def _skip_latest_update(self) -> None:
        manifest = self._latest_update
        if manifest is None or manifest.mandatory:
            return
        self.cfg.update_skipped_version = manifest.version
        save_config(self.cfg)
        self.btn_update_pill.setVisible(False)
        self.update_banner.setVisible(False)

    def _show_update_available_ui(self, manifest: UpdateManifest, endpoint_used: str) -> None:
        self._latest_update = manifest
        self.btn_update_pill.setText(f"↑ Update v{manifest.version}")
        self.btn_update_pill.setVisible(True)
        self.lbl_update_banner.setText(
            f"Update available: OwlManager76 v{manifest.version} (installed: v{__version__})"
        )
        self.btn_banner_skip.setEnabled(not manifest.mandatory)
        self.update_banner.setVisible(True)
        self._set_updater_status(
            f"Update v{manifest.version} available via {endpoint_used} (current v{__version__})"
        )

    def _remind_update_available(self, manifest: UpdateManifest) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(f"Update Available — OwlManager76 v{manifest.version}")
        box.setText(f"OwlManager76 v{manifest.version} is available (installed: v{__version__}).")
        summary = (manifest.changelog or "").strip()
        if len(summary) > 220:
            summary = summary[:217].rstrip() + "..."
        info = f"{summary}\n\n" if summary else ""
        info += "Would you like to review the changelog and install it now?"
        box.setInformativeText(info)
        btn_view = box.addButton("View & Install", QMessageBox.ButtonRole.AcceptRole)
        btn_later = box.addButton("Remind Later", QMessageBox.ButtonRole.RejectRole)
        btn_skip = (
            box.addButton("Skip This Version", QMessageBox.ButtonRole.DestructiveRole)
            if not manifest.mandatory
            else None
        )
        box.setDefaultButton(btn_later)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_view:
            self._show_update_dialog(manifest)
        elif btn_skip is not None and clicked is btn_skip:
            self._skip_latest_update()

    def _handle_update_check_result(
        self, res: UpdateCheckResult, *, silent: bool, endpoints: list[str] | None = None
    ) -> None:
        if res.update_available and res.manifest:
            self._show_update_available_ui(res.manifest, res.endpoint_used)
            emit("INFO", f"Update available: v{res.manifest.version} via {res.endpoint_used} (current v{__version__})")
            if silent:
                if self.isVisible():
                    self._remind_update_available(res.manifest)
            else:
                self._show_update_dialog(res.manifest)
        elif res.manifest:
            self._latest_update = None
            self.btn_update_pill.setVisible(False)
            self.update_banner.setVisible(False)
            msg = f"Up to date (v{__version__}) — checked via {res.endpoint_used}"
            self._set_updater_status(msg)
            if not silent:
                QMessageBox.information(self, "No Updates", msg)
        else:
            detail = "\n".join(res.errors[:4]) or "No endpoints responded."
            self._set_updater_status("Update server unreachable (check Activity Log).")
            if not silent:
                eps_label = ", ".join(endpoints or self._current_update_endpoints())
                QMessageBox.warning(
                    self,
                    "Update Check Failed",
                    f"Could not reach update servers ({eps_label}):\n\n{detail}",
                )

    def _check_for_updates(self, silent: bool = False) -> None:
        eps = self._current_update_endpoints()
        ch = self.set_upd_channel.currentText() if hasattr(self, "set_upd_channel") else self.cfg.update_channel
        sha_req = self.chk_upd_sha.isChecked() if hasattr(self, "chk_upd_sha") else self.cfg.update_sha256_required
        hmac_sec = self.set_upd_hmac.text().strip() if hasattr(self, "set_upd_hmac") else self.cfg.update_hmac_secret
        skip_v = "" if not silent else self.cfg.update_skipped_version

        def _work() -> UpdateCheckResult:
            return check_for_updates(
                current_version=__version__,
                endpoints=eps,
                channel=ch,
                sha256_required=sha_req,
                hmac_secret=hmac_sec,
                skipped_version=skip_v,
            )

        def _done(res: UpdateCheckResult) -> None:
            self._handle_update_check_result(res, silent=silent, endpoints=eps)

        if silent:
            # Silent startup check: swallow errors cleanly without modal popups or wait cursor
            self.runner.start(
                _work,
                _done,
                lambda exc: emit("DEBUG", f"Silent update check skipped: {exc}"),
            )
        else:
            self._run_bg(_work, _done, "Checking for OwlManager76 updates...")

    def _show_update_dialog(self, manifest: UpdateManifest) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(f"OwlManager76 Update — v{manifest.version}")
        dlg.setMinimumWidth(480)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(10)

        head = QLabel(f"New version available: v{manifest.version}  (installed: v{__version__})")
        head.setObjectName("sectionTitle")
        lay.addWidget(head)

        meta = QLabel(
            f"Source: {manifest.endpoint_used}  •  Channel: {manifest.channel}  •  "
            f"Size: {_format_bytes(manifest.size_bytes) if manifest.size_bytes else 'unknown'}\n"
            f"SHA-256: {(manifest.sha256[:20] + '...') if manifest.sha256 else 'none'}"
        )
        meta.setObjectName("mutedLabel")
        meta.setWordWrap(True)
        lay.addWidget(meta)

        notes = QPlainTextEdit(manifest.changelog or "No release notes provided.")
        notes.setReadOnly(True)
        notes.setMaximumHeight(160)
        lay.addWidget(notes)

        prog = QProgressBar()
        prog.setVisible(False)
        lay.addWidget(prog)
        st_lbl = QLabel("")
        st_lbl.setObjectName("mutedLabel")
        lay.addWidget(st_lbl)

        btns = QHBoxLayout()
        b_skip = QPushButton("Skip This Version")
        b_later = QPushButton("Later")
        b_install = QPushButton("Download & Install")
        b_install.setObjectName("btnEasyPrimary")
        if manifest.mandatory:
            b_skip.setEnabled(False)
        btns.addWidget(b_skip)
        btns.addStretch(1)
        btns.addWidget(b_later)
        btns.addWidget(b_install)
        lay.addLayout(btns)

        cancel_evt = threading.Event()
        self._update_cancel_event = cancel_evt

        def _skip() -> None:
            self.cfg.update_skipped_version = manifest.version
            save_config(self.cfg)
            self.btn_update_pill.setVisible(False)
            self.update_banner.setVisible(False)
            dlg.reject()

        def _cancel_or_close() -> None:
            cancel_evt.set()
            dlg.reject()

        b_skip.clicked.connect(_skip)
        b_later.clicked.connect(_cancel_or_close)

        def _start_install() -> None:
            b_install.setEnabled(False)
            b_skip.setEnabled(False)
            b_later.setText("Cancel")
            prog.setVisible(True)
            prog.setValue(0)
            eps = self._current_update_endpoints()
            app_root = _app_root()

            def _work(report: Callable[[int, str], None]):
                zip_path = download_update(
                    manifest,
                    endpoints=eps,
                    progress_cb=lambda d, t, m: report(int(d * 100 / t) if t > 0 else 0, m),
                    cancel_event=cancel_evt,
                )
                report(100, "Backing up & applying update...")
                return apply_update(zip_path, app_root=app_root, new_version=manifest.version, current_version=__version__)

            def _ok(res) -> None:
                st_lbl.setText(f"Updated {res.files_updated} file(s). Restarting...")
                if res.helper_script:
                    QMessageBox.information(
                        dlg,
                        "Update Staged",
                        f"OwlManager76 v{res.applied_version} is staged and ready.\nClick OK to apply and restart.",
                    )
                    launch_detached_helper(res.helper_script)
                    dlg.accept()
                    QApplication.quit()
                    return
                ans = QMessageBox.question(
                    dlg,
                    "Update Installed",
                    f"OwlManager76 v{res.applied_version} installed ({res.files_updated} file(s)).\n"
                    f"Backup: {res.backup_path.name if res.backup_path else 'none'}\n\nRestart now?",
                )
                dlg.accept()
                if ans == QMessageBox.StandardButton.Yes:
                    restart_application()
                    QApplication.quit()

            def _err(exc: Exception) -> None:
                b_install.setEnabled(True)
                b_later.setText("Close")
                st_lbl.setText(f"Failed: {exc}")
                QMessageBox.critical(dlg, "Update Failed", str(exc))

            self.runner.start(
                _work,
                _ok,
                _err,
                on_progress=lambda p, m: (prog.setValue(p), st_lbl.setText(m)),
            )

        b_install.clicked.connect(_start_install)
        dlg.exec()

    def _rollback_last_update(self) -> None:
        backups = list_backups()
        if not backups:
            QMessageBox.information(self, "No Backups", "No pre-update backup archives found yet.")
            return
        latest = backups[0]
        ans = QMessageBox.question(
            self,
            "Rollback Update?",
            f"Restore files from {latest.name}?\nYou should restart OwlManager76 afterward.",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        app_root = _app_root()
        try:
            count = rollback_from_backup(latest, app_root)
        except Exception as exc:
            QMessageBox.critical(self, "Rollback Failed", str(exc))
            return
        QMessageBox.information(self, "Rollback Complete", f"Restored {count} file(s) from {latest.name}.")

    # ── View: ACTIVITY LOG ──────────────────────────────────────────────────

    def _build_log_view(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        self._section_header(lay, "ACTIVITY LOG", f"Live color-coded diagnostics  •  {LOG_FILE}")

        top = QHBoxLayout()
        top.addStretch(1)
        b_clr = QPushButton("Clear")
        b_clr.clicked.connect(lambda: self.log_view.clear())
        top.addWidget(b_clr)
        b_cp = QPushButton("Copy All")
        b_cp.clicked.connect(lambda: QApplication.clipboard().setText(self.log_view.toPlainText()))
        top.addWidget(b_cp)
        b_op = QPushButton("Open Log File")
        b_op.clicked.connect(lambda: self._open_path(LOG_FILE))
        top.addWidget(b_op)
        lay.addLayout(top)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFont(QFont("Consolas", 9))
        lay.addWidget(self.log_view, 1)

        self._views["log"] = page
        self.stack.addWidget(page)

    def _open_path(self, path: Path) -> None:
        if path.is_file() or path.is_dir():
            open_path_cross_platform(path)
        else:
            QMessageBox.information(self, "Missing", f"File not found:\n{path}")

    def _launch_active_game(self) -> None:
        prof = self.cfg.active_profile()
        url = prof.launch_url if prof else default_launch_url(self.cfg.game_edition)
        if not url and sys.platform != "win32":
            url = default_launch_url("linux_proton")
        if url:
            webbrowser.open(url)
            self._set_status(f"Launching {self._edition_label(self.cfg.game_edition)}...", "ok")
            return
        if sys.platform == "win32":
            exe = Path(self.cfg.game_data_dir).parent / "Fallout76.exe"
            if exe.is_file():
                open_path_cross_platform(exe)
                return
            QMessageBox.information(self, "Launch", "Launch Game Pass via the Xbox app or set a launch URL in Settings.")
        else:
            QMessageBox.information(self, "Launch", "Launch Fallout 76 through Steam (Proton) or set a launch URL in Settings.")


def run_qt_gui() -> None:
    app = QApplication(sys.argv)
    cfg = load_config()
    qss, pal = build_qss(cfg.theme)
    app.setStyleSheet(qss)

    splash_pix = _pil_to_qpixmap(load_profile_icon("template:owl", size=96))
    canvas = QPixmap(460, 210)
    canvas.fill(QColor(pal.header_bg))
    splash = QSplashScreen(canvas)
    splash.showMessage(
        f"OWLMANAGER76  v{__version__}  (PyQt6)\nEasy / Advanced Suite  •  Loading...",
        Qt.AlignmentFlag.AlignCenter,
        QColor(pal.accent),
    )
    splash.show()
    app.processEvents()

    win = OwlManager76Window(app)
    win.show()
    splash.finish(win)
    sys.exit(app.exec())
