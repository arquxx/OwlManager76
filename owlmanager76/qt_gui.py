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

import contextlib
import ctypes
import datetime as _dt
import json
import os
import re
import shutil
import sys
import threading
import uuid
import webbrowser
from functools import partial
from pathlib import Path
from typing import Any, Callable

from PIL import Image
from PyQt6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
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
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLayout,
    QLayoutItem,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QSystemTrayIcon,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import VERSION_NAME, __version__, display_version
from .game_guard import GameRunningError, ensure_game_closed, is_game_running
from .i18n import DEFAULT_LANGUAGE, LANGUAGE_LABELS, N_, current_language, set_language, tr
from .archive_extract import (
    BACKUP_MANIFEST_NAME,
    ArchivePlan,
    InstallResult,
    XScalStatus,
    _atomic_copy,
    _resolve_target_path,
    _unique_backup_stamp,
    decode_text_preview,
    detect_xscal_status,
    extract_archive_member_bytes,
    inspect_mod_archive,
    install_mod_archive_detailed,
    relocate_misplaced_xscal_dlls,
    resolve_xscal_dirs,
    toggle_xscal_plugin,
)
from .diff_editor import FileDiffMergeDialog
from .error_window import show_task_error
from .ba2_bridge import audit_ba2, extract_ba2, inspect_ba2, launch_ba2_studio, list_ba2_files
from .config import (
    EDITION_LABELS,
    AppConfig,
    GameProfile,
    clamp_browse_page_size,
    default_ini_for_edition,
    default_launch_url,
    detect_edition_for_path,
    discover_installs,
    load_config,
    prefs_ini_for_custom,
    save_config,
)
from .ini_explanations import NO_SOURCE_TEXT, explain, full_text, source_for, source_label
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
    count_load_order_states,
    find_unlisted_archives,
    get_ini_value,
    is_disabled_archive,
    is_file_readonly,
    list_load_order_snapshots,
    load_ini_document,
    load_load_order_snapshot,
    merge_installed_archives,
    parse_ini_sections,
    read_archive_list,
    remove_game_archives,
    remove_missing_archives,
    save_ini_document,
    save_load_order_snapshot,
    set_archive_enabled,
    set_file_readonly,
    split_ini_sections_for_targets,
    strip_archive_prefix,
    toggle_all_archives,
    write_archive_list,
)
from .logger import LOG_FILE, emit, emit_exception, get_recent_log_lines, log_startup_diagnostics, set_ui_sink
from .manual_download import ManualNexusDownloadDialog
from .nexus_api import (
    LOCAL_SORT_OPTIONS,
    MAX_BROWSE_COUNT,
    SORT_OPTIONS,
    TIER_OPTIONS,
    BrowseResult,
    CollectionBrowseResult,
    CollectionSummary,
    ModFileInfo,
    ModSummary,
    browse_collections,
    browse_mods,
    get_collection_mods,
    get_download_url,
    get_featured_mods,
    get_primary_mods,
    list_mod_files,
    parse_mod_input,
    sort_mods,
    sorts_descending,
    stream_download,
    validate_user,
)
from .chat_widget import FloatingChatWidget
from .crash_guard_ui import CrashGuardPage
from .external_tools_ui import ExternalToolsPage
from .gallery_ui import GalleryPage
from .linux_optimizer_ui import LinuxOptimizerPage
from .performance_ui import PerformancePage
from .system_tools import (
    DiskUsageAlert,
    SensorSnapshot,
    check_disk_usage_alerts,
    format_sensor_line,
    free_ram,
    is_autostart_enabled,
    is_process_elevated,
    probe_system_sensors,
    relaunch_as_admin,
    run_async,
    safe_open_url,
    set_autostart,
)
from .win_optimizer_ui import WindowsOptimizerPage
from .preset_dialog import PresetDialog, preset_title
from .preset_guide import guide_for
from .profile_icons import TEMPLATE_SPECS, import_custom_icon, load_profile_icon
from .easy_icons import category_icon_key, render_easy_icon, render_theme_swatch
from .mod_db import (
    InstalledScanMatch,
    ModMatchCandidate,
    get_embedded_mod_db,
    live_lookup_file_on_nexus,
)
from .mod_state import (
    CopyItem,
    InstanceCopyPlan,
    InstanceCopyResult,
    InstalledModRecord,
    ModIssue,
    build_instance_copy_plan,
    build_instance_import_plan,
    execute_instance_copy,
    find_mod_record_for_target,
    find_xbox_target,
    fix_broken_mod_issue,
    is_exported_instance_dir,
    link_existing_mods_to_registry,
    load_mod_registry,
    record_mod_install,
    scan_broken_mods,
)
from .mod_updates import ModUpdate, ModUpdateReport, check_mod_updates
from .mod_updates_ui import UpdatesDialog
from .paths import (
    get_downloads_dir,
    get_load_orders_dir,
    get_log_dir,
    get_mod_registry_file,
    get_update_backups_dir,
    open_path_cross_platform,
)
from .qt_i18n import TrComboBox, install_qt_translation
from .qt_theme import DISPLAY_FAMILY, build_qpalette, build_qss, mono_font
from .scenery import SceneBanner, SceneTile, View, owl_pixmap
from .support import should_ask
from .support_ui import SupportDialog
from .tutorial import TutorialDialog
from .win_elevate import ElevationCancelled
from .qt_workers import BackgroundRunner, TaskGroup
from .thumb_cache import cached_thumb, fetch_thumb, prune_thumb_cache
from .theme import LABEL_TO_MODE, THEME_LABELS, THEME_MODES, ThemePalette, resolve_theme, status_colors, tier_colors
from .updater import (
    DEFAULT_UPDATE_ENDPOINTS,
    UpdateCheckResult,
    UpdateManifest,
    apply_update,
    is_windows_app,
    prepare_windows_rollback,
    check_for_updates,
    download_update,
    launch_detached_helper,
    list_backups,
    probe_update_endpoints,
    restart_application,
    rollback_from_backup,
)


class SortableTreeItem(QTreeWidgetItem):
    """QTreeWidgetItem supporting numeric/custom sort keys and checkbox state sorting."""

    def __lt__(self, other: QTreeWidgetItem) -> bool:
        tree = self.treeWidget()
        col = tree.sortColumn() if tree else 0
        if (self.flags() & Qt.ItemFlag.ItemIsUserCheckable) and not self.text(col) and not other.text(col):
            return (self.checkState(col) == Qt.CheckState.Checked) < (other.checkState(col) == Qt.CheckState.Checked)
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


_ICON_PIXMAP_CACHE: dict[tuple[str, int, str], QPixmap] = {}


def _icon_pixmap(name: str, size: int, color: str) -> QPixmap:
    """Render (and cache) a one-color icon at twice its size, so it stays sharp on scaled displays."""
    key = (name, size, color)
    cached = _ICON_PIXMAP_CACHE.get(key)
    if cached is not None:
        return cached
    pix = _pil_to_qpixmap(render_easy_icon(name, size=size * 2, color=color))
    pix.setDevicePixelRatio(2.0)
    if len(_ICON_PIXMAP_CACHE) >= 512:
        _ICON_PIXMAP_CACHE.pop(next(iter(_ICON_PIXMAP_CACHE)))
    _ICON_PIXMAP_CACHE[key] = pix
    return pix


def _decode_thumb_image(path: Path, size: int, dpr: float) -> QImage:
    """Decode and center-crop a thumbnail into a thread-safe QImage off the UI thread."""
    img = QImage(str(path))
    if img.isNull():
        return QImage()
    target = max(1, int(size * max(1.0, dpr)))
    scaled = img.scaled(
        target,
        target,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = max(0, (scaled.width() - target) // 2)
    y = max(0, (scaled.height() - target) // 2)
    return scaled.copy(x, y, target, target)


_SHORT_CATEGORIES = {
    "User Interface": N_("UI & Map"),
    "Models and Textures": N_("Visuals"),
    "Gameplay Effects and Changes": N_("Gameplay"),
    "Performance": N_("Speed"),
}


_BROWSE_PAGE_SIZES = (20, 40, 80, 120, 200)

# Browse columns that sort the whole result list. The other columns only arrange the page on screen,
# because Nexus Mods cannot sort by them.
_BROWSE_COLUMN_SORTS = {
    3: "Name (A-Z)",
    7: "Most Endorsed",
    8: "Endorsements / Month",
    9: "Endorsement Ratio %",
    10: "Recently Updated",
    11: "Most Downloaded",
}


# One camera framing per page, in the order the pages are built.
_BANNER_VIEWS = (
    View(focal=1.9, center=0.72, horizon=0.56),
    View(focal=2.3, center=0.66, horizon=0.5),
    View(focal=1.7, center=0.8, horizon=0.58),
    View(focal=2.1, center=0.76, horizon=0.53),
    View(focal=2.6, center=0.6, horizon=0.46),
)


def _format_bytes(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


class _FlowLayout(QLayout):
    """Lay buttons out left to right and wrap to a new row when the width runs out."""

    def __init__(self, spacing: int = 6) -> None:
        super().__init__()
        self._items: list[QLayoutItem] = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), move=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, move=True)

    def _arrange(self, rect: QRect, move: bool) -> int:
        x, y, row_h = rect.x(), rect.y(), 0
        for item in self._items:
            if item.isEmpty():
                continue
            hint = item.sizeHint()
            if x > rect.x() and x + hint.width() > rect.right() + 1:
                x, y, row_h = rect.x(), y + row_h + self.spacing(), 0
            if move:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self.spacing()
            row_h = max(row_h, hint.height())
        return y + row_h - rect.y()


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

    def __init__(self, app: QApplication, on_step: Callable[[str, int], None] | None = None) -> None:
        """`on_step(message, percent)` is told what is being prepared, for the loading screen."""
        super().__init__()
        self._app = app
        self._step = on_step or (lambda _message, _percent: None)
        self.cfg: AppConfig = load_config()
        self.runner = BackgroundRunner()
        self.pal: ThemePalette = resolve_theme(self.cfg.theme)

        self._presets_dir = _resource_root() / "presets"
        self._nav_collapsed = False
        self._narrow = False
        self._banners: list[SceneBanner] = []
        self._language_combos: list[QComboBox] = []
        self._active_view = "home"
        self._active_lens = "all"
        self._tweaks_target = "custom"
        self._order_dirty = False
        self._load_order: list[str] = []
        self._xscal_status: XScalStatus | None = None
        self._mod_issues: list[ModIssue] = []
        self._cached_ini_sections: dict[str, dict[str, str]] = {}
        self._browse_raw_items: list[ModSummary] = []
        self._browse_items: dict[int, ModSummary] = {}
        self._browse_collection_items: dict[int, CollectionSummary] = {}
        self._active_collection: CollectionSummary | None = None
        self._active_collection_mods: list[ModSummary] = []
        self._checked_browse_ids: set[int] = set()
        self._checked_file_ids: set[int] = set()
        self._browse_offset = 0
        self._browse_total = 0
        self._browse_req_seq = 0
        self._browse_loading = False
        self._browse_shown_offset = 0  # offset of the page on screen, to return to when loading fails
        self._browse_reversed = False  # the chosen sort order is turned around
        self._browse_page_col: int | None = None  # column that arranges only the page on screen
        self._browse_page_col_desc = False
        self._browse_ranked: tuple[str, BrowseResult] | None = None  # results that are sorted or filtered here
        self._categories_loaded = False
        self._current_mod: tuple[str, int] | None = None
        self._ba2_paths: list[Path] = []
        self._updating_checks = False
        self._latest_update: UpdateManifest | None = None
        self._mod_update_report: ModUpdateReport | None = None
        self._update_cancel_event: threading.Event | None = None
        self._easy_initial_state: dict[str, Any] = {}
        self._easy_card_toggle_map: dict[int, tuple[int, QFrame, QPushButton, str]] = {}
        self._bg_busy_count = 0
        self._view_jobs = TaskGroup(self, limit=3)
        self._home_scan_seq = 0
        self._backups_scan_seq = 0
        self._easy_cards_gen = 0
        self._easy_cards_pending: list[ModSummary] = []
        self._easy_cards_idx = 0
        self._easy_cards_timer = QTimer(self)
        self._easy_cards_timer.setSingleShot(True)
        self._easy_cards_timer.timeout.connect(self._render_next_easy_mod_chunk)
        self._thumb_jobs = TaskGroup(self, limit=4)
        self._thumb_labels: dict[tuple[int, str], list[QLabel]] = {}
        self._thumb_inflight: set[tuple[int, str]] = set()
        self._thumb_pixmap_cache: dict[tuple[int, str, int, int], QPixmap] = {}
        self._thumb_prune_counter = 0
        self._log_entries: list[tuple[str, str]] = []
        self._game_running = False
        self._first_start = False  # the tutorial opens first, and the other questions wait for it

        self.setWindowTitle(tr("OwlManager76 v{app_version} — Fallout 76 Mod & BA2 Manager", app_version=VERSION_NAME))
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

        self._quitting = False
        self._tray: QSystemTrayIcon | None = None
        self._chat_widget: FloatingChatWidget | None = None
        self._sensor_polling = False
        self._build_ui()
        self._step(tr("Applying the theme..."), 65)
        self._apply_theme(self.cfg.theme)
        self._wire_log_sink()
        log_startup_diagnostics(self.cfg, version=__version__)
        self._step(tr("Reading your mods and INI files..."), 85)
        self._apply_ui_mode(self.cfg.ui_mode or "advanced", save=False)
        self._refresh_profile_selectors()
        self._refresh_load_order()
        self._refresh_ini_tweaks()
        self._refresh_ba2_list()
        self._refresh_home_cards()
        self._run_browse(reset_page=True, fetch_categories=True)
        self._game_timer = QTimer(self)
        self._game_timer.timeout.connect(self._watch_game)
        self._game_timer.start(3000)
        self._init_tray()
        self._sensor_timer = QTimer(self)
        self._sensor_timer.timeout.connect(self._poll_sensors)
        self._sensor_timer.start(max(3, int(self.cfg.sensor_poll_seconds or 10)) * 1000)
        self._sensor_init_timer = QTimer(self)
        self._sensor_init_timer.setSingleShot(True)
        self._sensor_init_timer.timeout.connect(self._poll_sensors)
        self._sensor_init_timer.start(1200)
        self._setup_prompt_timer = QTimer(self)
        self._setup_prompt_timer.setSingleShot(True)
        self._setup_prompt_timer.timeout.connect(self._maybe_prompt_system_setup)
        self._disk_check_timer = QTimer(self)
        self._disk_check_timer.setSingleShot(True)
        self._disk_check_timer.timeout.connect(self._check_disk_health_async)
        self._disk_check_timer.start(2400)
        if not self.cfg.update_consent_asked:
            QTimer.singleShot(600, self._maybe_prompt_startup_update_consent)
        elif self.cfg.auto_check_updates:
            QTimer.singleShot(2500, lambda: self._check_for_updates(silent=True))
        elif (
            (not self.cfg.system_setup_prompt_asked or (sys.platform == "win32" and not self.cfg.admin_prompt_asked))
            and "--minimized" not in sys.argv
        ):
            self._setup_prompt_timer.start(1400)
        if self.cfg.auto_check_mod_updates:
            QTimer.singleShot(4000, self._auto_check_mod_updates)
        if self.cfg.auto_check_tool_updates:
            QTimer.singleShot(5500, self._auto_check_tool_updates)

        emit("OK", f"OwlManager76 v{__version__} UI initialized cleanly (mode={self.cfg.ui_mode}).")

    # ── Logging & Status ────────────────────────────────────────────────────

    def _wire_log_sink(self) -> None:
        self.log_signal.connect(self._append_log_line)
        set_ui_sink(lambda lvl, line: self.log_signal.emit(lvl, line), replay=True)

    def _log_line_matches_filter(self, level: str, line: str) -> bool:
        if hasattr(self, "log_level_combo"):
            flt = self.log_level_combo.currentText()
            rank = {"DEBUG": 10, "INFO": 20, "OK": 20, "WARN": 30, "ERROR": 40}
            cur_r = rank.get(level.upper(), 20)
            if flt == "INFO+" and cur_r < 20:
                return False
            if flt == "WARN+" and cur_r < 30:
                return False
            if flt == "ERROR Only" and cur_r < 40:
                return False
        if hasattr(self, "log_search"):
            q = self.log_search.text().strip().lower()
            if q and q not in line.lower():
                return False
        return True

    def _render_log_view_line(self, level: str, line: str) -> None:
        sc = status_colors(self.pal)
        color = sc.get(level, self.pal.fg_muted if level == "DEBUG" else self.pal.fg)
        safe = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.log_view.appendHtml(f'<span style="color:{color};">{safe}</span>')

    def _rerender_log_view(self) -> None:
        if not hasattr(self, "log_view"):
            return
        self.log_view.clear()
        for lvl, line in self._log_entries:
            if self._log_line_matches_filter(lvl, line):
                self._render_log_view_line(lvl, line)

    def _append_log_line(self, level: str, line: str) -> None:
        self._log_entries.append((level, line))
        if len(self._log_entries) > 2000:
            self._log_entries = self._log_entries[-1500:]
        if not hasattr(self, "log_view"):
            return
        if self._log_line_matches_filter(level, line):
            self._render_log_view_line(level, line)

    def _set_status(self, text: str, level: str = "info") -> None:
        self.status_lbl.setText(text)
        sc = status_colors(self.pal)
        dot_color = {"ok": sc["OK"], "busy": self.pal.accent, "warn": sc["WARN"], "error": sc["ERROR"]}.get(
            level, self.pal.fg_muted
        )
        self.status_dot.setStyleSheet(f"color: {dot_color}; font-size: 11pt;")

    def _run_bg(
        self,
        fn: Callable[..., Any],
        on_ok: Callable[[Any], None],
        label: str,
        with_progress: bool = False,
        on_err: Callable[[Exception], None] | None = None,
    ) -> None:
        import time as _time

        t0 = _time.monotonic()
        self._set_status(label, "busy")
        self._bg_busy_count += 1
        if self._bg_busy_count == 1:
            self.setCursor(Qt.CursorShape.BusyCursor)
        emit("INFO", f"[Task Start] {label}")

        def _release_cursor() -> None:
            self._bg_busy_count = max(0, self._bg_busy_count - 1)
            if self._bg_busy_count == 0:
                self.unsetCursor()

        def _ok(res: Any) -> None:
            elapsed = _time.monotonic() - t0
            _release_cursor()
            if self._quitting:
                return
            self._set_status(tr("Ready."), "ok")
            emit("DEBUG", f"[Task Done] {label} ({elapsed:.2f}s)")
            on_ok(res)

        def _err(exc: Exception) -> None:
            elapsed = _time.monotonic() - t0
            _release_cursor()
            if self._quitting:
                return
            refused = isinstance(exc, (GameRunningError, ElevationCancelled))
            if refused:
                emit("WARN", f"[Task Refused] {label}: {type(exc).__name__}")
            else:
                emit_exception(f"[Task Failed after {elapsed:.2f}s] {label}", exc)
            self._set_status(tr("Error: {exc}", exc=exc), "error")
            if on_err is not None:
                try:
                    on_err(exc)
                except Exception as cb_exc:
                    emit_exception(f"on_err handler failed for '{label}'", cb_exc)
            if refused:
                self._show_refusal(exc)
                return
            show_task_error(self, label, exc)

        on_prog = (lambda p, m: (self.dl_progress.setValue(p), self._set_status(m, "busy"))) if with_progress else None
        self.runner.start(fn, _ok, _err, on_progress=on_prog)

    # ── Running game ────────────────────────────────────────────────────────

    def _watch_game(self) -> None:
        running = is_game_running()
        if running == self._game_running:
            return
        self._game_running = running
        emit("INFO", f"Fallout 76 {'started' if running else 'closed'}")
        self.game_banner.setVisible(running)
        self.performance_page.game_changed(running)
        if running and self.cfg.chat_auto_show_in_game and not self._quitting:
            cw = self._ensure_chat_widget()
            cw.set_ini_path(Path(self.cfg.ini_path) if self.cfg.ini_path else None)
            cw.set_in_game_mode(True)
            cw.show()
            if not cw.is_click_through():
                cw.raise_()
        elif self._chat_widget is not None:
            self._chat_widget.set_in_game_mode(False)

    def _game_closed(self) -> bool:
        """Call before a change to game files. Tells the user to close the game when it is running."""
        try:
            ensure_game_closed()
        except GameRunningError as exc:
            self._show_refusal(exc)
            return False
        return True

    def _show_refusal(self, exc: Exception) -> None:
        self._set_status(tr("Nothing was changed."), "warn")
        title = tr("Fallout 76 is running") if isinstance(exc, GameRunningError) else tr("Nothing was changed")
        QMessageBox.information(self, title, str(exc))

    def _edition_label(self, edition: str) -> str:
        return EDITION_LABELS.get((edition or "").lower(), "Steam")

    def _paint_icon(self, widget: QLabel | QPushButton, name: str, size: int, role: str = "accent") -> None:
        """Set a theme-colored icon and remember it, so a theme change can recolor it."""
        widget.setProperty("iconSpec", [name, size, role])
        color = {
            "accent": self.pal.accent,
            "on_accent": self.pal.accent_fg,
            "nav": self.pal.nav_fg,
            "nav_active": self.pal.nav_active_fg,
        }[role]
        rendered = [name, size, color]
        if widget.property("_iconRendered") == rendered:
            return
        widget.setProperty("_iconRendered", rendered)
        if isinstance(widget, QLabel):
            widget.setPixmap(_icon_pixmap(name, size, color))
            return
        widget.setIcon(QIcon(_icon_pixmap(name, size, color)) if name else QIcon())
        widget.setIconSize(QSize(size, size))

    def _repaint_icons(self) -> None:
        for kind in (QLabel, QPushButton):
            for widget in self.findChildren(kind):
                spec = widget.property("iconSpec")
                if spec:
                    self._paint_icon(widget, *spec)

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
        self.btn_sb_toggle.setObjectName("navToggle")
        self.btn_sb_toggle.setFixedWidth(36)
        self.btn_sb_toggle.setToolTip(tr("Collapse / expand navigation rail"))
        self.btn_sb_toggle.clicked.connect(self._toggle_sidebar)
        top_lay.addWidget(self.btn_sb_toggle)
        self.lbl_sb_brand = QLabel("OWLMANAGER76")
        self.lbl_sb_brand.setObjectName("sbBrand")
        top_lay.addWidget(self.lbl_sb_brand, 1)
        sb_lay.addWidget(sb_top)

        self._nav_defs = [
            ("home", "home", tr("HOME"), tr("START"), False, tr("Workbench")),
            ("browse", "mods", tr("BROWSE MODS"), tr("GET MODS"), False, tr("Workbench")),
            ("gallery", "look", tr("PHOTO GALLERY"), tr("GALLERY"), False, tr("Workbench")),
            ("nexus", "download", tr("DOWNLOADER"), tr("DOWNLOADER"), True, tr("Workbench")),
            ("ini", "order", tr("LOAD ORDER"), tr("MY MODS"), False, tr("Workbench")),
            ("tweaks", "look", tr("INI TWEAKS"), tr("GAME LOOK"), False, tr("Workbench")),
            ("performance", "rocket", tr("PERFORMANCE"), tr("PERFORMANCE"), False, tr("Tools")),
            ("win_optimizer", "look", tr("SYSTEM OPTIMIZER"), tr("OPTIMIZER"), False, tr("Tools")),
            ("crash_guard", "shield", tr("CRASH GUARD"), tr("CRASH GUARD"), False, tr("Tools")),
            ("tools", "wrench", tr("COMPANION TOOLS"), tr("TOOLS"), False, tr("Tools")),
            ("ba2", "archive", "BA2 STUDIO", "BA2 STUDIO", True, tr("Tools")),
            ("linux", "monitor", tr("LINUX OPTIMIZER"), tr("LINUX"), sys.platform == "win32", tr("Tools")),
            ("settings", "gear", tr("SETTINGS"), tr("SETUP"), False, tr("System")),
            ("log", "log", tr("ACTIVITY LOG"), tr("ACTIVITY LOG"), True, tr("System")),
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
            btn = QPushButton(f"  {adv_label}")
            btn.setObjectName("navBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, k=key: self._select_view(k))
            btn.setToolTip(self._nav_tip(adv_label))
            sb_lay.addWidget(btn)
            self._nav_btns[key] = (btn, icon, adv_label, easy_label, adv_only)

        sb_lay.addStretch(1)

        self.sb_footer = QWidget()
        f_lay = QVBoxLayout(self.sb_footer)
        f_lay.setContentsMargins(10, 10, 10, 12)
        f_lay.setSpacing(6)
        self.lbl_sb_ver = QLabel(tr("Version {app_version}", app_version=VERSION_NAME))
        self.lbl_sb_ver.setObjectName("sbVersion")
        f_lay.addWidget(self.lbl_sb_ver)

        prof_row = QHBoxLayout()
        prof_row.setSpacing(8)
        self.sb_prof_icon = QLabel()
        self.sb_prof_icon.setFixedSize(36, 36)
        self.sb_prof_icon.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sb_prof_icon.setToolTip(tr("Active profile icon (change in Settings)"))
        prof_row.addWidget(self.sb_prof_icon)
        self.sb_profile_combo = QComboBox()
        self.sb_profile_combo.currentIndexChanged.connect(self._on_profile_combo_changed)
        prof_row.addWidget(self.sb_profile_combo, 1)
        f_lay.addLayout(prof_row)

        self.btn_launch = QPushButton(tr("PLAY"))
        self.btn_launch.setObjectName("btnLaunch")
        self.btn_launch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_launch.setToolTip(tr("Launch active Fallout 76 profile"))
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
        h_lay.setContentsMargins(20, 9, 20, 9)
        h_lay.setSpacing(10)
        self.hdr_prof_icon = QLabel()
        self.hdr_prof_icon.setFixedSize(28, 28)
        self.hdr_prof_icon.setScaledContents(True)
        h_lay.addWidget(self.hdr_prof_icon)
        self.hdr_profile_lbl = QLabel("")
        self.hdr_profile_lbl.setObjectName("headerProfile")
        h_lay.addWidget(self.hdr_profile_lbl)
        self.pill_ed = QLabel("Steam")
        self.pill_ed.setObjectName("pillMuted")
        h_lay.addWidget(self.pill_ed)
        self.pill_mods = QLabel(tr("0 BA2s"))
        self.pill_mods.setObjectName("pillMuted")
        h_lay.addWidget(self.pill_mods)
        h_lay.addStretch(1)
        self.btn_update_pill = QPushButton(tr("Update available"))
        self.btn_update_pill.setObjectName("btnAccent")
        self.btn_update_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update_pill.setVisible(False)
        self.btn_update_pill.clicked.connect(lambda: self._show_update_dialog(self._latest_update) if self._latest_update else None)
        h_lay.addWidget(self.btn_update_pill)

        self.btn_tutorial = QPushButton(tr("Tutorial"))
        self.btn_tutorial.setObjectName("btnTutorial")
        self.btn_tutorial.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tutorial.setToolTip(tr("What the tweaks do and where to start, in four short parts"))
        self.btn_tutorial.clicked.connect(self.show_tutorial)
        h_lay.addWidget(self.btn_tutorial)

        self.btn_support = QPushButton(tr("Donate"))
        self.btn_support.setObjectName("btnSupport")
        self.btn_support.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_support.setToolTip(tr("Support the development of OwlManager76"))
        self._paint_icon(self.btn_support, "heart", 16)
        self.btn_support.clicked.connect(lambda: self._show_support_dialog())
        h_lay.addWidget(self.btn_support)

        # Easy / Advanced segmented switch
        mode_row = QHBoxLayout()
        mode_row.setSpacing(0)
        self.btn_mode_easy = QPushButton(tr("Easy"))
        self.btn_mode_easy.setToolTip(tr("Presets, sliders and switches"))
        self.btn_mode_easy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mode_easy.clicked.connect(lambda: self._apply_ui_mode("easy"))
        mode_row.addWidget(self.btn_mode_easy)
        self.btn_mode_adv = QPushButton(tr("Advanced"))
        self.btn_mode_adv.setToolTip(tr("Every INI setting, BA2 Studio, Linux tools and the activity log"))
        self.btn_mode_adv.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mode_adv.clicked.connect(lambda: self._apply_ui_mode("advanced"))
        mode_row.addWidget(self.btn_mode_adv)
        h_lay.addLayout(mode_row)
        r_lay.addWidget(hdr)

        self.update_banner = QFrame()
        self.update_banner.setObjectName("updateBanner")
        self.update_banner.setVisible(False)
        ub_lay = QHBoxLayout(self.update_banner)
        ub_lay.setContentsMargins(12, 6, 12, 6)
        ub_lay.setSpacing(8)
        self.lbl_update_banner = QLabel("")
        self.lbl_update_banner.setObjectName("updateBannerLabel")
        self.lbl_update_banner.setWordWrap(True)
        ub_lay.addWidget(self.lbl_update_banner, 1)
        self.btn_banner_view = QPushButton(tr("View && Update"))
        self.btn_banner_view.setObjectName("btnEasyPrimary")
        self.btn_banner_view.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_banner_view.clicked.connect(
            lambda: self._show_update_dialog(self._latest_update) if self._latest_update else None
        )
        ub_lay.addWidget(self.btn_banner_view)
        self.btn_banner_later = QPushButton(tr("Remind Later"))
        self.btn_banner_later.clicked.connect(lambda: self.update_banner.setVisible(False))
        ub_lay.addWidget(self.btn_banner_later)
        self.btn_banner_skip = QPushButton(tr("Skip Version"))
        self.btn_banner_skip.clicked.connect(self._skip_latest_update)
        ub_lay.addWidget(self.btn_banner_skip)
        r_lay.addWidget(self.update_banner)

        self.mod_update_banner = QFrame()
        self.mod_update_banner.setObjectName("updateBanner")
        self.mod_update_banner.setVisible(False)
        mb_lay = QHBoxLayout(self.mod_update_banner)
        mb_lay.setContentsMargins(12, 6, 12, 6)
        mb_lay.setSpacing(8)
        self.lbl_mod_update_banner = QLabel("")
        self.lbl_mod_update_banner.setObjectName("updateBannerLabel")
        self.lbl_mod_update_banner.setWordWrap(True)
        mb_lay.addWidget(self.lbl_mod_update_banner, 1)
        b_mod_upd_view = QPushButton(tr("See updates"))
        b_mod_upd_view.setObjectName("btnEasyPrimary")
        b_mod_upd_view.setCursor(Qt.CursorShape.PointingHandCursor)
        b_mod_upd_view.clicked.connect(lambda: self._show_updates_dialog())
        mb_lay.addWidget(b_mod_upd_view)
        b_mod_upd_later = QPushButton(tr("Remind Later"))
        b_mod_upd_later.clicked.connect(lambda: self.mod_update_banner.setVisible(False))
        mb_lay.addWidget(b_mod_upd_later)
        r_lay.addWidget(self.mod_update_banner)

        self.game_banner = QFrame()
        self.game_banner.setObjectName("updateBanner")
        self.game_banner.setVisible(False)
        gb_lay = QHBoxLayout(self.game_banner)
        gb_lay.setContentsMargins(12, 6, 12, 6)
        lbl_game = QLabel(tr("Fallout 76 is running. Saving, installing and restoring files wait until you close it."))
        lbl_game.setObjectName("updateBannerLabel")
        lbl_game.setWordWrap(True)
        gb_lay.addWidget(lbl_game, 1)
        r_lay.addWidget(self.game_banner)

        # >80% Disk Health warning banner
        self.disk_alert_banner = QFrame()
        self.disk_alert_banner.setObjectName("updateBanner")
        self.disk_alert_banner.setVisible(False)
        da_lay = QHBoxLayout(self.disk_alert_banner)
        da_lay.setContentsMargins(12, 7, 12, 7)
        self.lbl_disk_alert = QLabel("")
        self.lbl_disk_alert.setWordWrap(True)
        da_lay.addWidget(self.lbl_disk_alert, 1)
        btn_da_temp = QPushButton(tr("Clean Temp"))
        btn_da_temp.clicked.connect(lambda: self._open_disk_remediation("temp"))
        da_lay.addWidget(btn_da_temp)
        btn_da_trim = QPushButton(tr("Trim SSDs"))
        btn_da_trim.clicked.connect(lambda: self._open_disk_remediation("trim"))
        da_lay.addWidget(btn_da_trim)
        btn_da_loosen = QPushButton(tr("Loosen Up Disk Space"))
        btn_da_loosen.clicked.connect(lambda: self._open_disk_remediation("loosen"))
        da_lay.addWidget(btn_da_loosen)
        btn_da_hide = QPushButton("✕")
        btn_da_hide.setFixedSize(26, 26)
        btn_da_hide.clicked.connect(lambda: self.disk_alert_banner.setVisible(False))
        da_lay.addWidget(btn_da_hide)
        r_lay.addWidget(self.disk_alert_banner)

        self.stack = QStackedWidget()
        r_lay.addWidget(self.stack, 1)

        self._views: dict[str, QWidget] = {}
        self._step(tr("Preparing the pages..."), 30)
        self._build_home_view()
        self._build_browse_view()
        self._build_gallery_view()
        self._build_nexus_view()
        self._build_load_order_view()
        self._step(tr("Preparing the game settings..."), 45)
        self._build_ini_tweaks_view()
        self._build_performance_view()
        self._build_win_optimizer_view()
        self._build_crash_guard_view()
        self._build_tools_view()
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
        self.status_lbl = QLabel(tr("Ready."))
        st_lay.addWidget(self.status_lbl, 1)

        self.btn_sensors = QPushButton(tr("Sensors: --"))
        self.btn_sensors.setToolTip(tr("Live CPU / RAM / GPU sensors (click to log current snapshot)"))
        self.btn_sensors.clicked.connect(self._log_sensors_now)
        st_lay.addWidget(self.btn_sensors)

        self.btn_free_ram = QPushButton(tr("Free RAM"))
        self.btn_free_ram.setToolTip(tr("Trim idle memory working sets / run garbage collection"))
        self.btn_free_ram.clicked.connect(self._free_ram_async)
        st_lay.addWidget(self.btn_free_ram)

        self.btn_chat_toggle = QPushButton(f"🦉 {tr('Owl Chat')}")
        self.btn_chat_toggle.setToolTip(tr("Toggle floating E2E encrypted Owl Chat widget"))
        self.btn_chat_toggle.clicked.connect(self._toggle_floating_chat)
        st_lay.addWidget(self.btn_chat_toggle)

        elevated = is_process_elevated()
        self.btn_elevate = QPushButton(tr("Admin") if elevated else tr("Elevate"))
        self.btn_elevate.setEnabled(not elevated and sys.platform == "win32")
        self.btn_elevate.setToolTip(
            tr("Running with Administrator privileges")
            if elevated
            else tr("Relaunch OwlManager76 as Administrator (Windows UAC)")
        )
        self.btn_elevate.clicked.connect(self._offer_elevate_relaunch)
        st_lay.addWidget(self.btn_elevate)

        st_lay.addWidget(QLabel(tr("Language:")))
        st_lay.addWidget(self._make_language_combo())
        st_lay.addSpacing(8)
        st_lay.addWidget(QLabel(tr("Theme:")))
        self.theme_combo = TrComboBox()
        self.theme_combo.addItems([THEME_LABELS[m] for m in THEME_MODES])
        self.theme_combo.setCurrentText(THEME_LABELS.get((self.cfg.theme or "system").lower(), "System"))
        self.theme_combo.currentTextChanged.connect(lambda _t: self._on_theme_changed(self.theme_combo.currentText()))
        st_lay.addWidget(self.theme_combo)
        r_lay.addWidget(st_bar)

        outer.addWidget(right, 1)
        self._select_view("home")
        central.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        central.setFocus()

    def _section_header(self, lay: QVBoxLayout, title: str, subtitle: str) -> tuple[QLabel, QLabel]:
        """Add a strip of the valley with the page title on its sky. Each page looks at another part."""
        view = _BANNER_VIEWS[len(self._banners) % len(_BANNER_VIEWS)]
        banner = SceneBanner(self.pal, view, 96, fade=0.72)
        self._banners.append(banner)
        col = QVBoxLayout(banner)
        col.setContentsMargins(20, 0, 20, 0)
        col.setSpacing(0)
        col.addStretch(1)
        t = QLabel(title)
        t.setObjectName("sectionTitle")
        col.addWidget(t)
        s = QLabel(subtitle)
        s.setObjectName("bannerSub")
        col.addWidget(s)
        col.addStretch(1)
        # Let the strip reach the window edges although the page has margins.
        m = lay.contentsMargins()
        lay.setContentsMargins(0, 0, 0, m.bottom())
        lay.addWidget(banner)
        body = QVBoxLayout()
        body.setContentsMargins(m.left(), 6, m.right(), 0)
        body.setSpacing(lay.spacing())
        lay.addLayout(body, 1)
        self._page_body = body
        return t, s

    def _is_easy(self) -> bool:
        return (self.cfg.ui_mode or "advanced").lower() == "easy"

    @staticmethod
    def _nav_tip(label: str) -> str:
        # Polish does not capitalize every word of a title.
        return label.title() if current_language() == DEFAULT_LANGUAGE else label

    def _refresh_nav_styles(self) -> None:
        is_easy = self._is_easy()
        for k, (btn, icon, adv_label, easy_label, _adv) in self._nav_btns.items():
            label = easy_label if is_easy else adv_label
            active = k == self._active_view
            self._paint_icon(btn, icon, 22 if is_easy else 18, "nav_active" if active else "nav")
            txt = "" if self._nav_collapsed else f"  {label}"
            if btn.text() != txt:
                btn.setText(txt)
            obj_name = ("navBtnEasy" if is_easy else "navBtn") + ("Active" if active else "")
            tip = self._nav_tip(label)
            if btn.toolTip() != tip:
                btn.setToolTip(tip)
            if btn.objectName() != obj_name:
                btn.setObjectName(obj_name)
                btn.style().unpolish(btn)
                btn.style().polish(btn)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._reflow_grids()
        for banner in self._banners:
            banner.setFixedHeight(max(64, min(104, 104 - (860 - self.height()) // 4)))
        # A shorter preview leaves room for the presets in a short window
        preview_h = max(132, min(238, 238 - (860 - self.height()) // 2))
        self.lbl_preview_title.setVisible(self.width() >= 1040)
        if self.live_preview.minimumHeight() != preview_h:
            self.live_preview.setMinimumHeight(preview_h)
            self.easy_preview_splitter.setSizes([preview_h + 70, self.height()])

    def _reflow_grids(self) -> None:
        """Use fewer card columns when the window is too narrow for the full layout."""
        narrow = self.width() - self.sidebar.width() < 900
        if narrow == self._narrow:
            return
        self._narrow = narrow
        self.order_tree.setColumnHidden(4, narrow)
        self._browse_foot.setDirection(
            QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight
        )
        self._render_easy_mod_cards()
        for idx, tile in enumerate(self._tiles):
            self._tile_grid.addWidget(tile, idx // (2 if narrow else 4), idx % (2 if narrow else 4))

        cols = 2 if narrow else 3
        for idx, card in enumerate(self._preset_cards):
            self._preset_grid.addWidget(card, idx // cols, idx % cols)
        self._preset_grid.setColumnStretch(2, 0 if narrow else 1)

        c_game, c_theme, c_upd, c_icon, c_bak = self._setup_cards
        spots = (
            ((c_game, 0, 0, 2), (c_theme, 1, 0, 2), (c_upd, 2, 0, 2), (c_icon, 3, 0, 2), (c_bak, 4, 0, 2))
            if narrow
            else ((c_game, 0, 0, 1), (c_theme, 0, 1, 1), (c_upd, 1, 0, 1), (c_icon, 1, 1, 1), (c_bak, 2, 0, 2))
        )
        for card, row, col, span in spots:
            self._setup_grid.addWidget(card, row, col, 1, span)

    def _toggle_sidebar(self) -> None:
        self._nav_collapsed = not self._nav_collapsed
        self.sidebar.setFixedWidth(58 if self._nav_collapsed else 220)
        self._reflow_grids()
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
        elif key == "performance":
            self.performance_page.refresh()
        elif key == "win_optimizer":
            self.win_optimizer_page.refresh_if_needed()
        elif key == "crash_guard":
            self.crash_guard_page.refresh_if_needed()
        elif key == "tools":
            self.tools_page.on_view_opened()
        elif key == "gallery":
            self.gallery_page.refresh_if_needed()
        elif key == "linux":
            self.linux_optimizer_page.refresh_if_needed()

    def _update_mods_pill(self) -> None:
        if not hasattr(self, "pill_mods"):
            return
        data_dir = Path(self.cfg.game_data_dir)
        enabled, disabled, missing = count_load_order_states(self._load_order, data_dir)
        if self._is_easy():
            lbl = tr("{enabled} Active", enabled=enabled) + (tr(" / {disabled} Off", disabled=disabled) if disabled else "")
            self.pill_mods.setText(lbl)
            self.pill_mods.setToolTip(
                tr("{enabled} enabled, {disabled} disabled (*), {missing} missing from Data/", enabled=enabled, disabled=disabled, missing=missing)
            )
        else:
            extra = []
            if disabled:
                extra.append(tr("{disabled} off", disabled=disabled))
            if missing:
                extra.append(tr("{missing} missing", missing=missing))
            suf = f" ({', '.join(extra)})" if extra else ""
            self.pill_mods.setText(tr("{enabled}/{count} BA2s{suf}", enabled=enabled, count=len(self._load_order), suf=suf))
            self.pill_mods.setToolTip(tr("Active/total sResourceIndexFileList archives in Custom INI (* = disabled)"))

    def _update_browse_dl_btn(self) -> None:
        cnt = len(self._checked_browse_ids)
        if hasattr(self, "btn_dl_checked_browse"):
            verb = tr("Install checked") if self._is_easy() else tr("Download checked")
            self.btn_dl_checked_browse.setText(f"{verb} ({cnt})")
        if hasattr(self, "easy_btn_install"):
            self.easy_btn_install.setText(tr("  Install selected ({cnt})", cnt=cnt) if cnt else tr("  Install selected"))
            self.easy_btn_install.setEnabled(cnt > 0)
        if hasattr(self, "easy_sel_lbl"):
            self.easy_sel_lbl.setText(tr("Selected: {cnt} mod", cnt=cnt) if cnt == 1 else tr("Selected: {cnt} mods", cnt=cnt))
        if hasattr(self, "easy_btn_clear_sel"):
            self.easy_btn_clear_sel.setVisible(cnt > 0)

    def _apply_ui_mode(self, mode: str, save: bool = True) -> None:
        m = "easy" if (mode or "").lower() == "easy" else "advanced"
        self.cfg.ui_mode = m
        is_easy = m == "easy"

        # Header mode buttons, badge & subtitle
        self.btn_mode_easy.setObjectName("modeBtnActive" if is_easy else "modeBtnInactive")
        self.btn_mode_adv.setObjectName("modeBtnActive" if not is_easy else "modeBtnInactive")
        for b in (self.btn_mode_easy, self.btn_mode_adv):
            b.style().unpolish(b)
            b.style().polish(b)

        # Sidebar: 4 big friendly items in Easy vs grouped industrial rail in Advanced
        for gl in getattr(self, "_sb_group_labels", []):
            gl.setVisible(not is_easy and not self._nav_collapsed)
        for key, (btn, _i, _al, _el, adv_only) in self._nav_btns.items():
            btn.setVisible(not (is_easy and adv_only))
        if is_easy and self._active_view in ("nexus", "ba2", "linux", "log"):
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
            self._browse_title_lbl.setText(tr("Get mods") if is_easy else tr("Browse mods"))
            self._browse_sub_lbl.setText(
                tr("Add the mods you want, then choose Install selected.")
                if is_easy
                else tr("Search Nexus Mods. Click a column to sort it, then tick the mods to download.")
            )
        if hasattr(self, "browse_adv_bar"):
            self.browse_adv_bar.setVisible(not is_easy)
        if hasattr(self, "browse_author"):
            self.browse_author.setVisible(not is_easy)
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
                tr("Tick the checkbox next to any mod you want, then click Install Checked.")
                if is_easy
                else tr("Select a mod to inspect its summary. Double-click to open files in Downloader.")
            )
        self._update_browse_dl_btn()
        if save:
            # The two modes use different filters, so the list has to be searched again
            self._run_browse(reset_page=True)

        if hasattr(self, "_order_title_lbl"):
            self._order_title_lbl.setText(tr("My mods") if is_easy else tr("Load order"))
            self._order_sub_lbl.setText(
                tr("Untick a mod to turn it off. Nothing is written until you save.")
                if is_easy
                else tr("Space toggles the selected mods, Alt+Up and Alt+Down move them. Nothing is written until you save.")
            )

        # INI TWEAKS / GAME LOOK simplification
        if hasattr(self, "_tweaks_title_lbl"):
            self._tweaks_title_lbl.setText(tr("Game look") if is_easy else tr("INI tweaks"))
            self._tweaks_sub_lbl.setText(
                tr("Pick a preset or change single settings. A backup is made before each save.")
                if is_easy
                else tr("Every setting with its recommended value. Ctrl+A selects all, Delete clears.")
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
                tr("Easy mode is on.") if is_easy else tr("Advanced mode is on."),
                "ok",
            )

    def _apply_theme(self, mode: str) -> None:
        qss, pal = build_qss(mode)
        self.pal = pal
        self._app.setPalette(build_qpalette(pal))
        self._app.setStyleSheet(qss)
        _apply_dwm_dark(self, pal.is_dark)
        self._repaint_icons()
        for scene in (self.easy_hero, *self._banners, *self._tiles, self.performance_page, self.win_optimizer_page, self.crash_guard_page, self.tools_page, self.linux_optimizer_page, self.gallery_page):
            scene.set_palette(pal)
        if self._chat_widget is not None:
            self._chat_widget.set_palette(pal)
        for preview in (self.live_preview, self.adv_live_preview):
            preview.set_backdrop(pal.nav_bg, pal.card_bg if pal.is_dark else pal.nav_hover_bg)
        self._refresh_nav_styles()
        self._refresh_profile_icons()
        self._color_ini_tree()
        self._render_load_order_list()
        self._refresh_xscal_panel()
        self._rerender_log_view()
        if self._browse_raw_items:
            self._render_browse_rows()
        self._refresh_target_ini_badges()
        self._update_order_save_bar()
        self._set_status(tr("Ready."), "ok")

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

    def _make_language_combo(self) -> QComboBox:
        combo = QComboBox()
        for code, label in LANGUAGE_LABELS.items():
            combo.addItem(label, code)
        combo.setCurrentIndex(max(0, combo.findData(current_language())))
        combo.activated.connect(lambda _i: self._change_language(str(combo.currentData())))
        self._language_combos.append(combo)
        return combo

    def _has_unsaved_changes(self) -> bool:
        return self._order_dirty or any(self._build_staged_easy_overrides())

    def _change_language(self, code: str) -> None:
        """Save the language and rebuild the window in it, so no text is left in the old one."""
        if code == current_language() or code not in LANGUAGE_LABELS:
            return
        if self._has_unsaved_changes() and QMessageBox.question(
            self,
            tr("Change Language"),
            tr("You have unsaved changes. Changing the language now discards them. Continue?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            self._show_current_language()
            return
        previous = (self.cfg.language, self.cfg.language_asked)
        self.cfg.language, self.cfg.language_asked = code, True
        try:
            save_config(self.cfg)
        except Exception as exc:
            self.cfg.language, self.cfg.language_asked = previous
            self._show_current_language()
            QMessageBox.critical(self, tr("Save Failed"), tr("Could not write config:\n{exc}", exc=exc))
            return
        if self.runner.busy:
            QMessageBox.information(
                self,
                tr("Change Language"),
                tr("A task is still running. The new language is used the next time you start OwlManager76."),
            )
            return
        set_language(code)
        install_qt_translation(self._app)
        window = OwlManager76Window(self._app)
        keep_main_window(window)
        window.setGeometry(self.geometry())
        window._select_view(self._active_view)
        if self.isMaximized():
            window.showMaximized()
        elif self.isVisible():
            window.show()
        self.close()
        self.deleteLater()

    def _show_current_language(self) -> None:
        for combo in self._language_combos:
            combo.setCurrentIndex(max(0, combo.findData(current_language())))

    # ── View: HOME / START (EASY step-by-step vs ADVANCED dashboard) ────────

    def _build_home_view(self) -> None:
        self.home_mode_stack = QStackedWidget()

        # Index 0: EASY newcomer Start view (plain, simple, icon-driven)
        easy_page = QWidget()
        outer = QVBoxLayout(easy_page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.easy_hero = SceneBanner(self.pal, View(focal=1.02, center=0.56, horizon=0.68), 312)
        hl = QVBoxLayout(self.easy_hero)
        hl.setContentsMargins(28, 22, 28, 0)
        hl.setSpacing(2)
        self.easy_home_title = QLabel(tr("Ready to play Fallout 76"))
        self.easy_home_title.setObjectName("easyHeroTitle")
        hl.addWidget(self.easy_home_title)
        self.easy_home_status = QLabel(tr("Checking your game..."))
        self.easy_home_status.setObjectName("easyHeroSub")
        hl.addWidget(self.easy_home_status)
        self._easy_game_found = False
        hero_btns = QHBoxLayout()
        hero_btns.setContentsMargins(0, 14, 0, 0)
        hero_btns.setSpacing(12)
        self.btn_easy_play = QPushButton(tr("PLAY"))
        self.btn_easy_play.setObjectName("btnEasyPlay")
        self.btn_easy_play.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_easy_play.clicked.connect(self._easy_home_action)
        hero_btns.addWidget(self.btn_easy_play)
        b_quick_opt = QPushButton(tr("Optimize the game"))
        b_quick_opt.setObjectName("btnHeroLine")
        b_quick_opt.setCursor(Qt.CursorShape.PointingHandCursor)
        b_quick_opt.setToolTip(tr("Shows what the recommended preset changes. Nothing is saved until you press Apply there."))
        b_quick_opt.clicked.connect(self._apply_recommended_easy_preset)
        hero_btns.addWidget(b_quick_opt)
        hero_btns.addStretch(1)
        hl.addLayout(hero_btns)
        hl.addStretch(1)
        outer.addWidget(self.easy_hero)

        below = QWidget()
        elay = QVBoxLayout(below)
        elay.setContentsMargins(28, 20, 28, 24)
        elay.setSpacing(18)
        outer.addWidget(below, 1)

        ready_strip = QFrame()
        ready_strip.setObjectName("easyReadinessStrip")
        rsl = QHBoxLayout(ready_strip)
        rsl.setContentsMargins(20, 14, 20, 14)
        rsl.setSpacing(24)
        self.easy_chip_game = QLabel(tr("Checking..."))
        self.easy_chip_prof = QLabel("—")
        self.easy_chip_mods = QLabel("0")
        self.easy_chip_bak = QLabel(tr("Before every save"))
        for heading, value in (
            (tr("Game folder"), self.easy_chip_game),
            (tr("Profile"), self.easy_chip_prof),
            (tr("Mods enabled"), self.easy_chip_mods),
            (tr("Backups"), self.easy_chip_bak),
        ):
            cell = QVBoxLayout()
            cell.setSpacing(2)
            head_lbl = QLabel(heading)
            head_lbl.setObjectName("mutedLabel")
            cell.addWidget(head_lbl)
            value.setObjectName("factOk")
            cell.addWidget(value)
            rsl.addLayout(cell, 1)
        elay.addWidget(ready_strip)

        self._tile_grid = QGridLayout()
        self._tile_grid.setSpacing(14)
        self._tiles: list[SceneTile] = []
        for col, (title, desc, view_key) in enumerate((
            (tr("Get mods"), tr("Maps, menus, visuals and more."), "browse"),
            (tr("My mods"), tr("Turn mods on or off and set their order."), "ini"),
            (tr("Game look"), tr("Presets, field of view and effects."), "tweaks"),
            (tr("Setup"), tr("Game folder, theme, icon and backups."), "settings"),
        )):
            tile = SceneTile(self.pal, view_key, title, desc, DISPLAY_FAMILY)
            tile.clicked.connect(lambda _c=False, k=view_key: self._select_view(k))
            self._tiles.append(tile)
            self._tile_grid.addWidget(tile, 0, col)
        elay.addLayout(self._tile_grid)
        elay.addStretch(1)
        self.home_mode_stack.addWidget(_make_scroll(easy_page))

        # Index 1: ADVANCED QC2 industrial dashboard
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)
        self._section_header(lay, tr("Overview"), tr("Your active profile, mods and settings."))
        lay = self._page_body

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
            (0, 0, tr("Active profile"), self.home_prof_val, self.home_prof_sub),
            (0, 1, tr("Load order"), self.home_mods_val, self.home_mods_sub),
            (1, 0, tr("INI settings"), self.home_ini_val, self.home_ini_sub),
            (1, 1, tr("Data folder"), self.home_ba2_val, self.home_ba2_sub),
        ]
        for r, c, head, v_lbl, s_lbl in cards:
            card = QFrame()
            card.setObjectName("advKpiCard")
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
            cl.addStretch(1)
            grid.addWidget(card, r, c)
        lay.addLayout(grid)

        qa = QGroupBox(tr("Go to"))
        q_lay = QHBoxLayout(qa)
        for text, accent, fn in (
            (tr("Browse rising mods"), True, lambda: (self._select_view("browse"), self._apply_lens("rising"))),
            (tr("INI tweaks"), False, lambda: self._select_view("tweaks")),
            (tr("Load order"), False, lambda: self._select_view("ini")),
            (tr("Downloader"), False, lambda: self._select_view("nexus")),
            (tr("Settings"), False, lambda: self._select_view("settings")),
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

    def _easy_home_action(self) -> None:
        if self._easy_game_found:
            self._launch_active_game()
        else:
            self._auto_detect_installs(auto_save=True)

    def _refresh_home_cards(self) -> None:
        if not hasattr(self, "home_prof_val"):
            return
        prof = self.cfg.active_profile()
        ed_lbl = self._edition_label(self.cfg.game_edition)
        data_dir = Path(self.cfg.game_data_dir)
        ini_name = Path(self.cfg.ini_path).name
        order_snapshot = list(self._load_order)
        cached_xst = self._xscal_status

        self.home_prof_val.setText(prof.name if prof else ed_lbl)
        self.home_ba2_sub.setText(tr("Load order saved in {name}", name=ini_name))
        if hasattr(self, "easy_home_status"):
            self.easy_chip_prof.setText(prof.name if prof else ed_lbl)
            self.hdr_profile_lbl.setText(prof.name if prof else ed_lbl)
            self.pill_ed.setVisible(bool(prof) and prof.name != ed_lbl)

        counts = {"OPTIMAL": 0, "WARN": 0, "RISK": 0, "DEFAULT": 0}
        for sec, kv in self._cached_ini_sections.items():
            for k, v in kv.items():
                st, _, _ = evaluate_ini_status(sec, k, v)
                if st in counts:
                    counts[st] += 1
        self.home_ini_val.setText(tr("{optimal} at recommended values", optimal=counts['OPTIMAL']))
        self.home_ini_sub.setText(tr("Warnings: {warn}. Risks: {risk}. Game defaults: {default}. Checked against {count} rules.", warn=counts['WARN'], risk=counts['RISK'], default=counts['DEFAULT'], count=len(INI_RULES)))

        self._home_scan_seq += 1
        seq = self._home_scan_seq

        def _probe(_cancel: threading.Event) -> tuple[bool, int, int, int, int, XScalStatus | None]:
            has_esm = (data_dir / "SeventySix.esm").is_file()
            is_dir = data_dir.is_dir()
            ba2_cnt = len({p.name.lower() for p in list_ba2_files(data_dir)}) if is_dir else 0
            en_c, dis_c, mis_c = count_load_order_states(order_snapshot, data_dir)
            xst = cached_xst or (detect_xscal_status(data_dir) if is_dir else None)
            return has_esm, ba2_cnt, en_c, dis_c, mis_c, xst

        def _apply(res: tuple[bool, int, int, int, int, XScalStatus | None]) -> None:
            if seq != self._home_scan_seq or self._quitting:
                return
            has_esm, ba2_cnt, enabled_cnt, disabled_cnt, missing, xst = res
            self.home_prof_sub.setText(
                tr("{ed_lbl}, game found\n{data_dir}", ed_lbl=ed_lbl, data_dir=data_dir)
                if has_esm
                else tr("{ed_lbl}, game not found\n{data_dir}", ed_lbl=ed_lbl, data_dir=data_dir)
            )
            xscal_txt = ""
            if xst is not None:
                on_p = sum(1 for p in xst.plugins if p.enabled)
                xscal_txt = (tr(". xScal: installed") if xst.core_installed else tr(". xScal: not installed")) + (
                    tr(" ({on_p}/{count} plugins)", on_p=on_p, count=len(xst.plugins)) if xst.plugins else ""
                )
            self.home_mods_val.setText(
                tr("{enabled_cnt} of {count} mods active", enabled_cnt=enabled_cnt, count=len(order_snapshot))
            )
            self.home_mods_sub.setText(
                tr("{disabled_cnt} disabled, {missing} missing from the Data folder{xscal_txt}", disabled_cnt=disabled_cnt, missing=missing, xscal_txt=xscal_txt)
                if (disabled_cnt or missing)
                else tr("Every enabled archive is in the Data folder{xscal_txt}", xscal_txt=xscal_txt)
            )
            self.home_ba2_val.setText(tr("{count} BA2 files", count=ba2_cnt))

            if hasattr(self, "easy_home_status"):
                self._easy_game_found = has_esm
                self.easy_hero.set_worried(not has_esm)
                self.easy_home_title.setText(tr("Ready to play Fallout 76") if has_esm else tr("Find your Fallout 76 folder"))
                self.easy_home_status.setText(
                    tr("Your game was found and your files are backed up before every save.")
                    if has_esm
                    else tr("OwlManager76 needs the game's Data folder before it can add mods.")
                )
                self.btn_easy_play.setText(tr("PLAY") if has_esm else tr("FIND MY GAME"))
                self.easy_chip_game.setText(tr("Found") if has_esm else tr("Not found"))
                chip_obj = "factOk" if has_esm else "factWarn"
                if self.easy_chip_game.objectName() != chip_obj:
                    self.easy_chip_game.setObjectName(chip_obj)
                    self.easy_chip_game.style().unpolish(self.easy_chip_game)
                    self.easy_chip_game.style().polish(self.easy_chip_game)
                self.easy_chip_mods.setText(f"{enabled_cnt}" + (tr(" ({missing} missing)", missing=missing) if missing else ""))

        self._view_jobs.start(_probe, _apply)

    # ── View: BROWSE MODS ───────────────────────────────────────────────────

    def _build_browse_view(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        self._browse_title_lbl, self._browse_sub_lbl = self._section_header(
            lay, tr("Browse mods"), tr("Search Nexus Mods. Click a column to sort it, then tick the mods to download.")
        )
        lay = self._page_body

        row1 = QHBoxLayout()
        self.browse_query = QLineEdit()
        self.browse_query.setPlaceholderText(tr("Search name, author, mod ID or Nexus link"))
        self.browse_query.setClearButtonEnabled(True)
        self.browse_query.returnPressed.connect(lambda: self._run_browse(reset_page=True))
        self.browse_query.setMinimumWidth(130)
        row1.addWidget(self.browse_query, 1)

        self.browse_author = QLineEdit()
        self.browse_author.setPlaceholderText(tr("Author / uploader..."))
        self.browse_author.setClearButtonEnabled(True)
        self.browse_author.setFixedWidth(120)
        self.browse_author.returnPressed.connect(lambda: self._run_browse(reset_page=True))
        row1.addWidget(self.browse_author)

        self.browse_cat = TrComboBox()
        self.browse_cat.addItem("All Categories")
        self.browse_cat.addItem("★ Featured")
        self.browse_cat.addItem("★ Collections")
        self.browse_cat.setMinimumWidth(130)
        self.browse_cat.currentIndexChanged.connect(self._on_browse_cat_combo_changed)
        row1.addWidget(self.browse_cat)

        self.browse_sort = TrComboBox()
        self.browse_sort.setMinimumWidth(125)
        self.browse_sort.addItems(list(SORT_OPTIONS.keys()) + list(LOCAL_SORT_OPTIONS))
        self.browse_sort.currentTextChanged.connect(
            lambda _t: self._on_browse_sort_changed(self.browse_sort.currentText())
        )
        row1.addWidget(self.browse_sort)

        self.btn_sort_dir = QPushButton("↓")
        self.btn_sort_dir.setFixedWidth(34)
        self.btn_sort_dir.clicked.connect(self._reverse_browse_sort)
        row1.addWidget(self.btn_sort_dir)

        btn_search = QPushButton(tr("Search"))
        btn_search.setObjectName("btnAccent")
        btn_search.clicked.connect(lambda: self._run_browse(reset_page=True))
        row1.addWidget(btn_search)

        self.btn_browse_reset = QPushButton(tr("Reset"))
        self.btn_browse_reset.setToolTip(tr("Clear search text and reset category/filters"))
        self.btn_browse_reset.clicked.connect(lambda: self._reset_browse_filters(keep_query=False))
        row1.addWidget(self.btn_browse_reset)
        lay.addLayout(row1)

        # Advanced filters bar (hidden in Easy mode)
        self.browse_adv_bar = QWidget()
        adv = QHBoxLayout(self.browse_adv_bar)
        adv.setContentsMargins(0, 0, 0, 0)
        self.chk_desc = QCheckBox(tr("Descriptions"))
        self.chk_desc.setToolTip(tr("Search mod descriptions as well as names"))
        adv.addWidget(self.chk_desc)
        adv.addWidget(QLabel(tr("Endorsed:")))
        self.browse_min_end = QLineEdit("0")
        self.browse_min_end.setFixedWidth(48)
        self.browse_min_end.setToolTip(tr("Only show mods with at least this many endorsements"))
        adv.addWidget(self.browse_min_end)
        adv.addWidget(QLabel(tr("Updated:")))
        self.browse_updated = TrComboBox()
        self.browse_updated.addItems(["Any time", "Last 7 days", "Last 30 days", "Last 90 days", "Last year"])
        self.browse_updated.currentIndexChanged.connect(lambda _i: self._run_browse(reset_page=True))
        adv.addWidget(self.browse_updated)
        self.browse_tier = TrComboBox()
        self.browse_tier.addItems(list(TIER_OPTIONS))
        self.browse_tier.currentIndexChanged.connect(lambda _i: self._run_browse(reset_page=True))
        adv.addWidget(self.browse_tier)
        self.chk_hide_adult = QCheckBox(tr("Hide adult"))
        self.chk_hide_adult.setChecked(False)
        self.chk_hide_adult.stateChanged.connect(lambda: self._run_browse(reset_page=True))
        adv.addWidget(self.chk_hide_adult)
        self.chk_hide_obs = QCheckBox(tr("Hide obsolete"))
        self.chk_hide_obs.setChecked(False)
        self.chk_hide_obs.stateChanged.connect(lambda: self._run_browse(reset_page=True))
        adv.addWidget(self.chk_hide_obs)
        self.chk_hide_managers = QCheckBox(tr("Hide mod managers"))
        self.chk_hide_managers.setToolTip(tr("Hide other mod managers that conflict with OwlManager76 (enabled by default)"))
        self.chk_hide_managers.setChecked(True)
        self.chk_hide_managers.stateChanged.connect(lambda: self._run_browse(reset_page=True))
        adv.addWidget(self.chk_hide_managers)
        adv.addStretch(1)
        lay.addWidget(self.browse_adv_bar)

        # Lens row (hidden in Easy mode)
        self.browse_lens_bar = QWidget()
        lens_row = QHBoxLayout(self.browse_lens_bar)
        lens_row.setContentsMargins(0, 0, 0, 0)
        self._lens_btns: dict[str, QPushButton] = {}
        for k, lbl in (("all", tr("All")), ("featured", tr("Featured")), ("collections", tr("Collections")), ("rising", tr("Rising")), ("gems", tr("Hidden gems")), ("active_giants", tr("Active giants")), ("classics", tr("Classics"))):
            b = QPushButton(lbl)
            b.setObjectName("lensBtnActive" if k == self._active_lens else "lensBtn")
            b.clicked.connect(lambda _c=False, lk=k: self._apply_lens(lk))
            lens_row.addWidget(b)
            self._lens_btns[k] = b
        lens_row.addStretch(1)
        btn_all = QPushButton(tr("Tick all"))
        btn_all.clicked.connect(self._check_all_browse)
        lens_row.addWidget(btn_all)
        btn_clr = QPushButton(tr("Clear"))
        btn_clr.clicked.connect(self._clear_browse_checks)
        lens_row.addWidget(btn_clr)
        lay.addWidget(self.browse_lens_bar)

        # Primary recommended mods bar (xScal #4183 + BetterFishing #3231)
        self.primary_picks_bar = QFrame()
        self.primary_picks_bar.setObjectName("primaryPicksBar")
        pp_lay = QHBoxLayout(self.primary_picks_bar)
        pp_lay.setContentsMargins(12, 8, 12, 8)
        pp_lay.setSpacing(12)
        pp_hdr = QLabel(tr("Recommended"))
        pp_hdr.setObjectName("easyModTitle")
        pp_lay.addWidget(pp_hdr)
        self._primary_pick_widgets: dict[int, tuple[QLabel, QPushButton]] = {}
        for pm in get_primary_mods():
            chip = QFrame()
            chip_l = QHBoxLayout(chip)
            chip_l.setContentsMargins(0, 0, 0, 0)
            chip_l.setSpacing(6)
            short_title = pm.name.split(" - ", 1)[0]
            lbl_n = QLabel(f"<b>{short_title}</b> (#{pm.mod_id})")
            lbl_n.setToolTip(tr(pm.summary))
            chip_l.addWidget(lbl_n)
            lbl_st = QLabel(tr("Not installed"))
            lbl_st.setObjectName("easyBadgeCount")
            chip_l.addWidget(lbl_st)
            btn_p = QPushButton(tr("Install"))
            btn_p.setObjectName("easyPickBtn")
            btn_p.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_p.setToolTip(tr("Install {name} (#{mod_id}) from Nexus Mods", name=pm.name, mod_id=pm.mod_id))
            btn_p.clicked.connect(lambda _c=False, mid=pm.mod_id: self._run_batch_download([mid], None))
            chip_l.addWidget(btn_p)
            pp_lay.addWidget(chip)
            self._primary_pick_widgets[pm.mod_id] = (lbl_st, btn_p)
        pp_lay.addStretch(1)
        lay.addWidget(self.primary_picks_bar)

        # Active collection banner (visible only while inspecting a collection's mod list)
        self._collection_bar = QFrame()
        self._collection_bar.setObjectName("primaryPicksBar")
        col_bl = QHBoxLayout(self._collection_bar)
        col_bl.setContentsMargins(12, 6, 12, 6)
        col_bl.setSpacing(10)
        self._collection_back_btn = QPushButton(tr("← Back to Collections"))
        self._collection_back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._collection_back_btn.clicked.connect(self._exit_collection_view)
        col_bl.addWidget(self._collection_back_btn)
        self._collection_bar_lbl = QLabel("")
        self._collection_bar_lbl.setObjectName("easyModTitle")
        col_bl.addWidget(self._collection_bar_lbl, 1)
        self._collection_bar.setVisible(False)
        lay.addWidget(self._collection_bar)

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
        for ck, clbl in (
            ("all", tr("All")),
            ("featured", tr("Featured")),
            ("collections", tr("Collections")),
            ("User Interface", tr("UI && Map")),
            ("Models and Textures", tr("Visuals")),
            ("Gameplay Effects and Changes", tr("Gameplay")),
            ("Performance", tr("Speed")),
        ):
            cb = QPushButton(clbl)
            cb.setObjectName("easyPickBtnActive" if ck == "all" else "easyPickBtn")
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.clicked.connect(lambda _c=False, cat_k=ck: self._select_easy_category(cat_k))
            cat_strip.addWidget(cb)
            self._easy_cat_btns[ck] = cb
        cat_strip.addStretch(1)
        self.easy_sel_lbl = QLabel(tr("Selected: 0 mods"))
        self.easy_sel_lbl.setObjectName("easyBadgeCount")
        cat_strip.addWidget(self.easy_sel_lbl)
        self.easy_btn_clear_sel = QPushButton(tr("Clear Selection"))
        self.easy_btn_clear_sel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.easy_btn_clear_sel.setVisible(False)
        self.easy_btn_clear_sel.clicked.connect(self._clear_browse_checks)
        cat_strip.addWidget(self.easy_btn_clear_sel)
        emo_lay.addLayout(cat_strip)

        easy_mods_wrap = QWidget()
        self._easy_mods_wrap = easy_mods_wrap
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
        self.browse_tree.setColumnCount(12)
        self._browse_titles = ["✓", "ID", tr("Standing"), tr("Name"), tr("Presets"), tr("Category"), tr("Author"), tr("Endorse"), tr("End/Mo"), tr("End%"), tr("Updated"), tr("Downloads")]
        self.browse_tree.setHeaderLabels(self._browse_titles)
        for col in range(self.browse_tree.columnCount()):
            self.browse_tree.headerItem().setToolTip(
                col,
                tr("Click to sort all results. Click again to reverse.")
                if col in _BROWSE_COLUMN_SORTS
                else tr("Click to arrange this page. Click again to reverse."),
            )
        self._install_multi_check_tree(
            self.browse_tree,
            self._sync_browse_checks_from_tree,
            resize_check_col=True,
            stretch_cols=(3,),
        )
        # The rows are sorted before they are added, so the tree itself must not sort them again
        for col, width in ((1, 58), (2, 104), (4, 68), (5, 120), (6, 104), (7, 88), (8, 80), (9, 70), (10, 96), (11, 104)):
            self.browse_tree.setColumnWidth(col, width)
        self.browse_tree.header().setSectionsClickable(True)
        self.browse_tree.header().sectionClicked.connect(self._on_browse_header_clicked)
        self.browse_tree.itemChanged.connect(self._on_browse_item_changed)
        self.browse_tree.itemSelectionChanged.connect(self._on_browse_select)
        self.browse_tree.itemDoubleClicked.connect(lambda _it, _c: self._load_selected_into_downloader())
        am_lay.addWidget(self.browse_tree, 1)

        self.browse_summary = QLabel(tr("Select a mod to inspect its summary. Double-click to open files in Downloader."))
        self.browse_summary.setWordWrap(True)
        self.browse_summary.setObjectName("mutedLabel")
        am_lay.addWidget(self.browse_summary)
        self.browse_mode_stack.addWidget(adv_mods_wrap)

        # Two halves side by side, or one above the other in a narrow window
        self._browse_foot = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        foot = QHBoxLayout()
        self.btn_prev = QPushButton(tr("< Prev"))
        self.btn_prev.clicked.connect(lambda: self._change_page(-1))
        foot.addWidget(self.btn_prev)
        self.lbl_page = QLabel(tr("Page 1 / 1"))
        foot.addWidget(self.lbl_page)
        self.btn_next = QPushButton(tr("Next >"))
        self.btn_next.clicked.connect(lambda: self._change_page(1))
        foot.addWidget(self.btn_next)
        foot.addSpacing(8)
        foot.addWidget(QLabel(tr("Per page:")))
        self.browse_page_size = QComboBox()
        self.browse_page_size.setEditable(True)
        self.browse_page_size.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.browse_page_size.setCompleter(None)  # completion would turn a typed 12 into 120
        self.browse_page_size.addItems([str(n) for n in _BROWSE_PAGE_SIZES])
        self.browse_page_size.setEditText(str(self.cfg.browse_page_size))
        self.browse_page_size.setFixedWidth(74)
        self.browse_page_size.setToolTip(tr("Mods per page. Pick a number or type your own, from 5 to 200."))
        self.browse_page_size.activated.connect(lambda _i: self._on_browse_page_size_changed())
        self.browse_page_size.lineEdit().editingFinished.connect(self._on_browse_page_size_changed)
        foot.addWidget(self.browse_page_size)
        self.btn_browse_keys = QPushButton(tr("Shortcuts"))
        self.btn_browse_keys.clicked.connect(self._show_browse_shortcuts)
        foot.addWidget(self.btn_browse_keys)
        foot.addStretch(1)
        self._browse_foot.addLayout(foot, 1)
        foot = QHBoxLayout()
        foot.addStretch(1)
        self.btn_browse_open = QPushButton(tr("Open on Nexus"))
        self.btn_browse_open.clicked.connect(self._open_selected_on_nexus)
        foot.addWidget(self.btn_browse_open)
        self.btn_browse_load = QPushButton(tr("Open in Downloader"))
        self.btn_browse_load.clicked.connect(self._load_selected_into_downloader)
        foot.addWidget(self.btn_browse_load)
        self.easy_btn_install = QPushButton(tr("  Install selected"))
        self._paint_icon(self.easy_btn_install, "check", 16, "on_accent")
        self.easy_btn_install.setObjectName("btnEasyPrimary")
        self.easy_btn_install.setCursor(Qt.CursorShape.PointingHandCursor)
        self.easy_btn_install.clicked.connect(self._download_checked_browse)
        foot.addWidget(self.easy_btn_install)
        self.btn_dl_checked_browse = QPushButton(tr("Download Checked (0)"))
        self.btn_dl_checked_browse.setObjectName("btnAccent")
        self.btn_dl_checked_browse.clicked.connect(self._download_checked_browse)
        foot.addWidget(self.btn_dl_checked_browse)
        self._browse_foot.addLayout(foot)
        lay.addLayout(self._browse_foot)

        self._install_browse_shortcuts(page)
        self._update_browse_sort_marks()
        self._views["browse"] = page
        self.stack.addWidget(page)

    def _on_browse_cat_combo_changed(self, _idx: int) -> None:
        raw = self.browse_cat.currentText()
        cat = raw.split(" (", 1)[0].strip() if raw else "All Categories"
        if cat != "★ Collections":
            self._clear_active_collection()
        if cat == "★ Featured":
            self._sync_easy_cat_pill("featured")
        elif cat == "★ Collections":
            self._sync_easy_cat_pill("collections")
        elif cat == "All Categories":
            self._sync_easy_cat_pill("all")
        else:
            self._sync_easy_cat_pill(cat)
        self._run_browse(reset_page=True)

    def _on_browse_sort_changed(self, _chosen: str) -> None:
        self._browse_reversed = False
        self._browse_page_col = None
        self._run_browse(reset_page=True)

    def _reverse_browse_sort(self) -> None:
        if self._browse_page_col is not None:
            self._browse_page_col_desc = not self._browse_page_col_desc
            self._render_browse_rows()
            return
        self._browse_reversed = not self._browse_reversed
        self._run_browse(reset_page=True)

    def _browse_sort_descending(self) -> bool:
        return sorts_descending(self.browse_sort.currentText()) != self._browse_reversed

    def _on_browse_header_clicked(self, col: int) -> None:
        label = _BROWSE_COLUMN_SORTS.get(col)
        if label is None:
            if self._browse_page_col == col:
                self._browse_page_col_desc = not self._browse_page_col_desc
            else:
                self._browse_page_col = col
                self._browse_page_col_desc = col == 0  # ticked mods first
            self._render_browse_rows()
            self._set_status(tr("This column arranges only the page on screen."), "ok")
        elif self._browse_page_col is None and self.browse_sort.currentText() == label:
            self._reverse_browse_sort()
        elif self.browse_sort.currentText() == label:
            self._on_browse_sort_changed(label)
        else:
            self.browse_sort.setCurrentText(label)

    def _update_browse_sort_marks(self) -> None:
        """Show the sort order in use on the table header and the direction button."""
        if self._browse_page_col is not None:
            col: int | None = self._browse_page_col
            descending = self._browse_page_col_desc
        else:
            label = self.browse_sort.currentText()
            col = next((c for c, name in _BROWSE_COLUMN_SORTS.items() if name == label), None)
            descending = self._browse_sort_descending()
        # The arrow is part of the title, so it always points the same way as the one on the button
        arrow = "↓" if descending else "↑"
        titles = self.browse_tree.headerItem()
        for i, title in enumerate(self._browse_titles):
            titles.setText(i, f"{title} {arrow}" if i == col else title)
        self.btn_sort_dir.setText(arrow)
        self.btn_sort_dir.setToolTip(
            tr("Highest or newest first. Click to reverse.") if descending else tr("Lowest or oldest first. Click to reverse.")
        )

    def _on_browse_page_size_changed(self) -> None:
        text = self.browse_page_size.currentText().strip()
        size = clamp_browse_page_size(int(text)) if text.isdigit() else self.cfg.browse_page_size
        self.browse_page_size.setEditText(str(size))
        if size == self.cfg.browse_page_size:
            return
        self.cfg.browse_page_size = size
        try:
            save_config(self.cfg)
        except OSError as exc:
            emit("WARN", f"Could not save the number of mods per page: {exc}")
        # Stay on the page that holds the first mod now on screen
        self._browse_offset = self._browse_offset // size * size
        self._run_browse()

    # Shortcuts of the mod browser: (keys, description, method, works in Easy mode)
    _BROWSE_SHORTCUTS: tuple[tuple[tuple[str, ...], str, str, bool], ...] = (
        (("Ctrl+F", "/"), N_("Go to the search box"), "_focus_browse_search", True),
        (("Alt+Left",), N_("Previous page"), "_browse_prev_page", True),
        (("Alt+Right",), N_("Next page"), "_browse_next_page", True),
        (("F5",), N_("Load the list again"), "_reload_browse", True),
        (("Ctrl+Return", "Ctrl+Enter"), N_("Download the ticked mods"), "_download_checked_browse", True),
        (("Ctrl+O",), N_("Open the selected mod on Nexus Mods"), "_open_selected_on_nexus", False),
        (("F1",), N_("Show this list"), "_show_browse_shortcuts", True),
    )

    def _install_browse_shortcuts(self, page: QWidget) -> None:
        """Bind the keys to the page, so they only work while the mod browser is open."""
        for keys, _text, method, in_easy in self._BROWSE_SHORTCUTS:
            for key in keys:
                sc = QShortcut(QKeySequence(key), page)
                sc.setAutoRepeat(False)
                sc.activated.connect(
                    lambda m=method, easy=in_easy: getattr(self, m)() if easy or not self._is_easy() else None
                )
        for key in ("Escape", "Down"):
            sc = QShortcut(QKeySequence(key), self.browse_query)
            sc.setContext(Qt.ShortcutContext.WidgetShortcut)
            sc.activated.connect(self._focus_browse_list)
        for key in ("Return", "Enter"):
            sc = QShortcut(QKeySequence(key), self.browse_tree)
            sc.setContext(Qt.ShortcutContext.WidgetShortcut)
            sc.activated.connect(self._load_selected_into_downloader)
        for button, key in ((self.btn_prev, "Alt+Left"), (self.btn_next, "Alt+Right"), (self.btn_browse_open, "Ctrl+O"),
                            (self.btn_browse_keys, "F1"), (self.easy_btn_install, "Ctrl+Return"),
                            (self.btn_dl_checked_browse, "Ctrl+Return")):
            button.setToolTip(self._key_label(key))

    @staticmethod
    def _key_label(key: str) -> str:
        """Name a shortcut the way keyboards do: Enter where Qt says Return, arrows for directions."""
        text = QKeySequence(key).toString(QKeySequence.SequenceFormat.NativeText)
        if key.startswith("Alt+"):
            return "Alt+" + {"Left": "←", "Right": "→"}[key.removeprefix("Alt+")]
        return "+".join([*text.split("+")[:-1], "Enter"]) if key.endswith("Return") else text

    def _focus_browse_search(self) -> None:
        self.browse_query.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.browse_query.selectAll()

    def _focus_browse_list(self) -> None:
        if self._is_easy():
            first = next(iter(self._easy_card_toggle_map.values()), None)
            if first is not None:
                first[2].setFocus(Qt.FocusReason.ShortcutFocusReason)
            return
        self.browse_tree.setFocus(Qt.FocusReason.ShortcutFocusReason)
        if self._selected_browse_mod() is None and self.browse_tree.topLevelItemCount():
            self.browse_tree.setCurrentItem(self.browse_tree.topLevelItem(0))

    def _browse_prev_page(self) -> None:
        self._change_page(-1)

    def _browse_next_page(self) -> None:
        self._change_page(1)

    def _reload_browse(self) -> None:
        self._browse_ranked = None
        self._run_browse()

    def _show_browse_shortcuts(self) -> None:
        easy = self._is_easy()

        rows = [
            # The two Enter keys are one shortcut to the reader
            (tr(" or ").join(self._key_label(k) for k in keys if k != "Ctrl+Enter"), tr(text))
            for keys, text, _method, in_easy in self._BROWSE_SHORTCUTS
            if in_easy or not easy
        ]
        rows.insert(1, (self._key_label("Escape"), tr("Go from the search box to the list")))
        if easy:
            rows.insert(2, (self._key_label("Space"), tr("Add or remove the mod in focus")))
        else:
            rows[2:2] = [
                (self._key_label("Space"), tr("Tick or untick the selected mods")),
                (self._key_label("Ctrl+A"), tr("Select every mod on the page")),
                (self._key_label("Return"), tr("Open the selected mod in Downloader")),
            ]
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Keyboard shortcuts"))
        form = QFormLayout(dlg)
        form.setContentsMargins(20, 18, 20, 18)
        form.setHorizontalSpacing(24)
        form.setVerticalSpacing(10)
        for keys_text, text in rows:
            form.addRow(QLabel(f"<b>{keys_text}</b>"), QLabel(text))
        close = QPushButton(tr("Close"))
        close.clicked.connect(dlg.accept)
        form.addRow("", close)
        dlg.exec()

    def _select_easy_category(self, cat_key: str) -> None:
        self._sync_easy_cat_pill(cat_key)
        self.browse_cat.blockSignals(True)
        if cat_key == "featured":
            idx = self.browse_cat.findText("★ Featured")
            self.browse_cat.setCurrentIndex(idx if idx >= 0 else 1)
        elif cat_key == "collections":
            idx = self.browse_cat.findText("★ Collections")
            self.browse_cat.setCurrentIndex(idx if idx >= 0 else 2)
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
        if cat_key != "collections":
            self._clear_active_collection()
        self._run_browse(reset_page=True)

    def _clear_active_collection(self) -> None:
        self._active_collection = None
        self._active_collection_mods = []
        if hasattr(self, "_collection_bar"):
            self._collection_bar.setVisible(False)

    def _exit_collection_view(self) -> None:
        self._clear_active_collection()
        self._run_browse(reset_page=True)

    def _open_collection(self, col: CollectionSummary) -> None:
        self._active_collection = col
        self._browse_req_seq += 1
        req_id = self._browse_req_seq
        self._browse_loading = True
        self._browse_collection_items.clear()
        self._browse_raw_items = []
        self._collection_bar_lbl.setText(
            tr(
                "{name} by {author} — loading {count} mods...",
                name=col.name,
                author=col.author or "Nexus",
                count=col.mod_count,
            )
        )
        self._collection_bar.setVisible(True)
        self._render_easy_mod_cards(show_loading=True)

        def _done(mods: list[ModSummary]) -> None:
            if req_id != self._browse_req_seq or self._active_collection is not col:
                return
            self._browse_loading = False
            self._active_collection_mods = mods
            self._collection_bar_lbl.setText(
                tr(
                    "{name} by {author} ({count} mods)",
                    name=col.name,
                    author=col.author or "Nexus",
                    count=len(mods),
                )
            )
            self._run_browse(reset_page=True)

        def _failed(_exc: Exception) -> None:
            if req_id != self._browse_req_seq:
                return
            self._browse_loading = False
            self._clear_active_collection()
            self._run_browse(reset_page=False)

        self._run_bg(
            lambda: get_collection_mods(
                col.slug,
                revision=col.revision_number or None,
                game=self.cfg.game_domain,
                view_adult=not self.chk_hide_adult.isChecked(),
                api_key=self.cfg.effective_api_key(),
            ),
            _done,
            tr("Loading collection {name}...", name=col.name),
            on_err=_failed,
        )

    def _apply_lens(self, lens: str) -> None:
        self._active_lens = lens
        for k, b in self._lens_btns.items():
            b.setObjectName("lensBtnActive" if k == lens else "lensBtn")
            b.style().unpolish(b)
            b.style().polish(b)
        if lens == "featured":
            self._select_easy_category("featured")
            return
        if lens == "collections":
            self._select_easy_category("collections")
            return
        # Change every filter first and search once at the end
        filters = (self.browse_cat, self.browse_updated, self.browse_tier, self.browse_sort, self.chk_hide_obs)
        for widget in filters:
            widget.blockSignals(True)
        self._browse_reversed = False
        self._browse_page_col = None
        if self.browse_cat.currentText() in ("★ Featured", "★ Collections"):
            self.browse_cat.setCurrentIndex(0)
            self._clear_active_collection()
            self._sync_easy_cat_pill("all")
        if lens == "all":
            self.browse_updated.setCurrentText("Any time")
            self.browse_min_end.setText("0")
            self.browse_tier.setCurrentText("All Tiers")
            self.browse_sort.setCurrentText("Most Endorsed")
            self.chk_hide_obs.setChecked(False)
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
        for widget in filters:
            widget.blockSignals(False)
        self._run_browse(reset_page=True)

    def _sync_easy_cat_pill(self, cat_key: str) -> None:
        for k, b in getattr(self, "_easy_cat_btns", {}).items():
            obj_name = "easyPickBtnActive" if k == cat_key else "easyPickBtn"
            if b.objectName() != obj_name:
                b.setObjectName(obj_name)
                b.style().unpolish(b)
                b.style().polish(b)

    def _reset_browse_filters(self, keep_query: bool = False) -> None:
        if not keep_query:
            self.browse_query.clear()
        self.browse_author.clear()
        self.browse_cat.blockSignals(True)
        self.browse_cat.setCurrentIndex(0)
        self.browse_cat.blockSignals(False)
        self._sync_easy_cat_pill("all")
        self.browse_tier.blockSignals(True)
        self.browse_tier.setCurrentText("All Tiers")
        self.browse_tier.blockSignals(False)
        self.browse_updated.blockSignals(True)
        self.browse_updated.setCurrentText("Any time")
        self.browse_updated.blockSignals(False)
        self.browse_min_end.setText("0")
        self._run_browse(reset_page=True)

    def _run_browse(self, reset_page: bool = False, fetch_categories: bool = False) -> None:
        if reset_page:
            self._browse_offset = 0
        is_easy = self._is_easy()
        q_text = self.browse_query.text().strip()
        a_text = "" if is_easy else self.browse_author.text().strip()

        upd_map = {"Any time": 0, "Last 7 days": 7, "Last 30 days": 30, "Last 90 days": 90, "Last year": 365}
        upd_days = 0 if is_easy else upd_map.get(self.browse_updated.currentText(), 0)
        cat_raw = self.browse_cat.currentText()
        cat = cat_raw.split(" (", 1)[0].strip() if cat_raw else "All Categories"
        sort_l = self.browse_sort.currentText()

        # Auto-exit ★ Featured when the user searches so Nexus GraphQL covers all mods
        if cat == "★ Featured" and (q_text or a_text):
            self.browse_cat.blockSignals(True)
            self.browse_cat.setCurrentIndex(0)
            self.browse_cat.blockSignals(False)
            self._sync_easy_cat_pill("all")
            cat = "All Categories"

        if cat == "★ Featured":
            self._clear_active_collection()
            self._browse_collection_items.clear()
            self._browse_loading = False
            self._browse_req_seq += 1  # a search still under way must not replace this list
            feat = get_featured_mods()
            if sort_l == "Name (A-Z)" or self._browse_reversed:  # otherwise keep the hand-picked order
                feat = sort_mods(feat, sort_l, self._browse_sort_descending())
            self._browse_shown_offset = 0
            self._browse_raw_items = feat
            self._browse_total = len(feat)
            self._render_browse_rows()
            self.lbl_page.setText(tr("Featured ({count} curated picks)", count=len(feat)))
            self.btn_prev.setEnabled(False)
            self.btn_next.setEnabled(False)
            self._set_status(tr("Showing {count} Featured mod(s).", count=len(feat)), "ok")
            return

        if self._active_collection is not None:
            self._browse_collection_items.clear()
            self._browse_loading = False
            mods = list(self._active_collection_mods)
            if q_text:
                low_q = q_text.casefold()
                mods = [
                    m for m in mods
                    if low_q in m.name.casefold() or low_q in m.author.casefold() or low_q in m.summary.casefold()
                ]
            if self.chk_hide_adult.isChecked():
                mods = [m for m in mods if not m.adult_content]
            if not is_easy and self.chk_hide_obs.isChecked():
                mods = [m for m in mods if not m.obsolete_reason]
            mods = sort_mods(mods, sort_l, self._browse_sort_descending())
            self._browse_shown_offset = 0
            self._browse_raw_items = mods
            self._browse_total = len(mods)
            self._render_browse_rows()
            self.lbl_page.setText(
                tr("Collection: {name} ({count} mods)", name=self._active_collection.name, count=len(mods))
            )
            self.btn_prev.setEnabled(False)
            self.btn_next.setEnabled(False)
            self._set_status(
                tr("Showing {count} mod(s) in {name}.", count=len(mods), name=self._active_collection.name), "ok"
            )
            return

        if cat == "★ Collections":
            self._browse_req_seq += 1
            req_id = self._browse_req_seq
            self._browse_loading = True
            self._cancel_thumb_jobs()
            page_size = self.cfg.browse_page_size
            col_sort_l = "Most Endorsed" if sort_l in LOCAL_SORT_OPTIONS else sort_l
            col_dir = None if sort_l in LOCAL_SORT_OPTIONS else ("DESC" if self._browse_sort_descending() else "ASC")
            self.lbl_page.setText(tr("Loading..."))
            self.btn_prev.setEnabled(False)
            self.btn_next.setEnabled(False)
            if reset_page or not self._browse_raw_items:
                self._render_easy_mod_cards(show_loading=True)

            def _cols_done(res: CollectionBrowseResult) -> None:
                if req_id != self._browse_req_seq:
                    return
                self._browse_loading = False
                self._browse_collection_items.clear()
                pseudo_items: list[ModSummary] = []
                for c in res.items:
                    key_id = -abs(c.collection_id) if c.collection_id else -(len(self._browse_collection_items) + 1)
                    self._browse_collection_items[key_id] = c
                    pseudo_items.append(
                        ModSummary(
                            mod_id=key_id,
                            name=c.name,
                            author=c.author,
                            version=f"r{c.revision_number}" if c.revision_number else "",
                            category=c.category or "Collection",
                            downloads=c.downloads,
                            endorsements=c.endorsements,
                            file_size_kb=c.file_size_kb,
                            created_at="",
                            updated_at=c.updated_at,
                            adult_content=c.adult_content,
                            summary=c.summary,
                            tier="Collection",
                            thumbnail_url=c.thumbnail_url,
                        )
                    )
                self._browse_shown_offset = self._browse_offset
                self._browse_raw_items = pseudo_items
                self._browse_total = res.total_count
                self._render_browse_rows()
                pages = max(1, (res.total_count + page_size - 1) // page_size)
                cur_p = (self._browse_offset // page_size) + 1
                self.lbl_page.setText(
                    tr("Page {cur_p} / {pages} ({total_count:,} collections)", cur_p=cur_p, pages=pages, total_count=res.total_count)
                )
                self.btn_prev.setEnabled(cur_p > 1)
                self.btn_next.setEnabled(cur_p < pages)
                self._set_status(tr("Showing {count} collection(s).", count=len(pseudo_items)), "ok")

            def _cols_failed(_exc: Exception) -> None:
                if req_id != self._browse_req_seq:
                    return
                self._browse_loading = False
                self._browse_offset = self._browse_shown_offset
                self._render_easy_mod_cards()

            self._run_bg(
                lambda: browse_collections(
                    game=self.cfg.game_domain,
                    query=q_text,
                    hide_adult=self.chk_hide_adult.isChecked(),
                    sort_label=col_sort_l,
                    sort_direction=col_dir,
                    offset=self._browse_offset,
                    count=page_size,
                    api_key=self.cfg.effective_api_key(),
                ),
                _cols_done,
                tr("Fetching Nexus Mods collections..."),
                on_err=_cols_failed,
            )
            return

        self._browse_collection_items.clear()
        server_sort = ("Recently Updated" if upd_days > 0 else "Most Endorsed") if sort_l in LOCAL_SORT_OPTIONS else sort_l
        if is_easy:
            min_end = 0
            search_desc = False
            hide_obs = False
        else:
            try:
                min_end = max(0, int(self.browse_min_end.text().strip() or "0"))
            except ValueError:
                min_end = 0
            search_desc = self.chk_desc.isChecked()
            hide_obs = self.chk_hide_obs.isChecked()

        # Nexus Mods knows neither these sorts nor the standing, so load a longer list and page through it here
        tier_flt = "All Tiers" if is_easy else self.browse_tier.currentText()
        ranked = sort_l in LOCAL_SORT_OPTIONS or tier_flt != "All Tiers"
        page_size = self.cfg.browse_page_size
        kwargs = {
            "game": self.cfg.game_domain,
            "query": q_text,
            "search_description": search_desc,
            "author": a_text,
            "category": cat,
            "min_endorsements": min_end,
            "updated_within_days": upd_days,
            "hide_adult": self.chk_hide_adult.isChecked(),
            "hide_obsolete": hide_obs,
            "hide_mod_managers": True if is_easy else self.chk_hide_managers.isChecked(),
            "sort_label": server_sort,
            "sort_direction": None
            if sort_l in LOCAL_SORT_OPTIONS
            else ("DESC" if self._browse_sort_descending() else "ASC"),
            "offset": 0 if ranked else self._browse_offset,
            "count": MAX_BROWSE_COUNT if ranked else page_size,
            "include_categories": fetch_categories or not self._categories_loaded,
            "api_key": self.cfg.effective_api_key(),
        }
        ranked_key = repr([v for k, v in kwargs.items() if k not in ("include_categories", "api_key")])

        self._browse_req_seq += 1
        req_id = self._browse_req_seq
        self._browse_loading = True
        self._cancel_thumb_jobs()
        if ranked and self._browse_ranked is not None and self._browse_ranked[0] == ranked_key:
            pass
        else:
            self.lbl_page.setText(tr("Loading..."))
            self.btn_prev.setEnabled(False)
            self.btn_next.setEnabled(False)
            if reset_page or not self._browse_raw_items:
                self._render_easy_mod_cards(show_loading=True)

        def _done(res: BrowseResult) -> None:
            if req_id != self._browse_req_seq:
                return
            self._browse_loading = False
            items, total = res.items, res.total_count
            if ranked:
                self._browse_ranked = (ranked_key, res)
                items = [m for m in items if tier_flt in ("All Tiers", m.tier)]
                if sort_l in LOCAL_SORT_OPTIONS:
                    items = sort_mods(items, sort_l, self._browse_sort_descending())
                total = len(items)
            if self._browse_offset >= total:
                self._browse_offset = max(0, (total - 1) // page_size * page_size)
            if ranked:
                items = items[self._browse_offset : self._browse_offset + page_size]
            self._browse_shown_offset = self._browse_offset
            self._browse_total = total
            self._browse_raw_items = items
            if res.categories:
                self._categories_loaded = True
                self.browse_cat.blockSignals(True)
                cur = self.browse_cat.currentText()
                self.browse_cat.clear()
                self.browse_cat.addItem("All Categories")
                self.browse_cat.addItem("★ Featured")
                self.browse_cat.addItem("★ Collections")
                for k, v in sorted(res.categories.items(), key=lambda kv: kv[1], reverse=True):
                    self.browse_cat.addItem(f"{k} ({v})")
                idx = self.browse_cat.findText(cur)
                if idx >= 0:
                    self.browse_cat.setCurrentIndex(idx)
                self.browse_cat.blockSignals(False)
            self._render_browse_rows()
            pages = max(1, (total + page_size - 1) // page_size)
            cur_p = (self._browse_offset // page_size) + 1
            self.lbl_page.setText(tr("Page {cur_p} / {pages} ({total_count:,} mods)", cur_p=cur_p, pages=pages, total_count=total))
            if ranked and res.total_count > MAX_BROWSE_COUNT:
                self._set_status(
                    tr("Compared the first {count} of {total:,} mods. Narrow the filters to compare them all.", count=MAX_BROWSE_COUNT, total=res.total_count),
                    "ok",
                )
            self.btn_prev.setEnabled(cur_p > 1)
            self.btn_next.setEnabled(cur_p < pages)
            if total == 0:
                extra = tr(' in "{cat}"', cat=cat) if cat != "All Categories" else ""
                hint = tr(' for "{q_text}"', q_text=q_text) if q_text else ""
                self.browse_summary.setText(
                    tr("No mods found{hint}{extra}. Click Reset or switch to All Categories to broaden your search.", hint=hint, extra=extra)
                )

        def _failed(_exc: Exception) -> None:
            if req_id != self._browse_req_seq:
                return
            self._browse_loading = False
            self._browse_offset = self._browse_shown_offset
            self._render_easy_mod_cards()

        if ranked and self._browse_ranked is not None and self._browse_ranked[0] == ranked_key:
            _done(self._browse_ranked[1])
            return
        self._run_bg(lambda: browse_mods(**kwargs), _done, tr("Browsing Nexus Mods..."), on_err=_failed)

    def _render_browse_rows(self) -> None:
        rows = list(self._browse_raw_items)
        page_keys: dict[int, Callable[[ModSummary], Any]] = {
            0: lambda m: m.mod_id in self._checked_browse_ids,
            1: lambda m: m.mod_id,
            2: lambda m: tr("Fraudulent") if m.flagged_reason else (tr("Recommended") if m.is_primary else tr(m.tier)),
            4: lambda m: m.has_presets,
            5: lambda m: tr(m.category).casefold(),
            6: lambda m: m.author.casefold(),
        }
        if self._browse_page_col is not None:
            rows.sort(key=page_keys[self._browse_page_col], reverse=self._browse_page_col_desc)
        self._update_browse_sort_marks()
        selected = self._selected_browse_mod()
        selected_id = selected.mod_id if selected else None
        selected_item: QTreeWidgetItem | None = None

        self._updating_checks = True
        self.browse_tree.setUpdatesEnabled(False)
        try:
            self.browse_tree.clear()
            self._browse_items.clear()
            tc = tier_colors(self.pal)
            sc = status_colors(self.pal)

            for m in rows:
                self._browse_items[m.mod_id] = m
                col_obj = self._browse_collection_items.get(m.mod_id)
                if col_obj is not None:
                    adult_mark = " (18+)" if col_obj.adult_content else ""
                    it = SortableTreeItem([
                        "", col_obj.slug, tr("Collection") + adult_mark, col_obj.name,
                        tr("{count} mods", count=col_obj.mod_count), tr(col_obj.category), col_obj.author,
                        f"{col_obj.endorsements:,}", "", "", col_obj.updated_date,
                        f"{col_obj.downloads:,}" if col_obj.downloads else "",
                    ])
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                    it.setData(1, Qt.ItemDataRole.UserRole, m.mod_id)
                    it.setForeground(2, QColor(self.pal.accent))
                    if col_obj.summary:
                        it.setToolTip(3, col_obj.summary)
                    self.browse_tree.addTopLevelItem(it)
                    if m.mod_id == selected_id:
                        selected_item = it
                    continue
                if m.flagged_reason:
                    standing_txt = tr("⚠ Fraudulent")
                    col_hex = sc["ERROR"]
                else:
                    standing_txt = tr("Recommended") if m.is_primary else tr(m.tier)
                    col_hex = tc.get("Primary", self.pal.accent) if m.is_primary else tc.get(m.tier, self.pal.fg)
                presets_txt = tr("Yes") if m.has_presets else tr("No")
                it = SortableTreeItem([
                    "", str(m.mod_id), standing_txt, m.name, presets_txt, tr(m.category), m.author,
                    f"{m.endorsements:,}", m.display_rate, m.display_ratio, m.updated_date,
                    f"{m.downloads:,}" if m.downloads else "",
                ])
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(0, Qt.CheckState.Checked if m.mod_id in self._checked_browse_ids else Qt.CheckState.Unchecked)
                it.setData(1, Qt.ItemDataRole.UserRole, m.mod_id)
                it.setData(4, Qt.ItemDataRole.UserRole, 1 if m.has_presets else 0)
                it.setForeground(2, QColor(col_hex))
                if m.has_presets:
                    it.setForeground(4, QColor(sc["OK"]))
                if m.flagged_reason:
                    it.setForeground(3, QColor(sc["ERROR"]))
                    it.setToolTip(3, tr(m.flagged_reason))
                elif m.summary:
                    it.setToolTip(3, tr(m.summary))
                self.browse_tree.addTopLevelItem(it)
                if m.mod_id == selected_id:
                    selected_item = it
        finally:
            self.browse_tree.setUpdatesEnabled(True)
            self._updating_checks = False
        if selected_item is None and self.browse_tree.hasFocus():
            selected_item = self.browse_tree.topLevelItem(0)  # keep the keyboard working on a new page
        if selected_item is not None:
            self.browse_tree.setCurrentItem(selected_item)
        self._easy_browse_rows = rows
        self._render_easy_mod_cards()
        self._update_browse_dl_btn()

    def _easy_mod_card_obj(self, m: ModSummary) -> str:
        return "easyModCardFlagged" if m.flagged_reason else "easyModCard"

    def _cancel_thumb_jobs(self) -> None:
        self._thumb_jobs.cancel()
        self._thumb_labels.clear()
        self._thumb_inflight.clear()

    def _cache_thumb_pixmap(self, cache_key: tuple[int, str, int, int], pix: QPixmap) -> None:
        if cache_key in self._thumb_pixmap_cache:
            self._thumb_pixmap_cache.pop(cache_key)
        elif len(self._thumb_pixmap_cache) >= 256:
            self._thumb_pixmap_cache.pop(next(iter(self._thumb_pixmap_cache)))
        self._thumb_pixmap_cache[cache_key] = pix

    def _set_mod_thumb(self, lbl: QLabel, m: ModSummary, size: int = 56) -> None:
        lbl.setObjectName("easyThumb")
        lbl.setFixedSize(size, size)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._paint_icon(lbl, category_icon_key(m.category), 28)
        url = (m.thumbnail_url or "").strip()
        if not url:
            return
        dpr = max(1.0, float(self.devicePixelRatioF()))
        dpr_key = int(round(dpr * 100))
        cache_key = (m.mod_id, url, size, dpr_key)
        cached_pix = self._thumb_pixmap_cache.get(cache_key)
        if cached_pix is not None:
            self._thumb_pixmap_cache[cache_key] = self._thumb_pixmap_cache.pop(cache_key)
            lbl.setPixmap(cached_pix)
            return

        req_key = (m.mod_id, url)
        self._thumb_labels.setdefault(req_key, []).append(lbl)
        if req_key in self._thumb_inflight:
            return
        self._thumb_inflight.add(req_key)
        game = self.cfg.game_domain
        mod_id = m.mod_id
        self._thumb_prune_counter += 1
        should_prune = self._thumb_prune_counter % 40 == 0

        def _fetch(_cancel: threading.Event) -> QImage | None:
            path = cached_thumb(mod_id, game, url)
            if path is None:
                path = fetch_thumb(mod_id, url, game=game)
                if should_prune:
                    prune_thumb_cache()
            if path is None:
                return None
            img = _decode_thumb_image(path, size, dpr)
            return None if img.isNull() else img

        def _done(img: QImage | None) -> None:
            self._thumb_inflight.discard(req_key)
            targets = self._thumb_labels.pop(req_key, [])
            if img is None or img.isNull() or self._quitting:
                return
            pix = QPixmap.fromImage(img)
            pix.setDevicePixelRatio(dpr)
            self._cache_thumb_pixmap(cache_key, pix)
            for target_lbl in targets:
                try:
                    target_lbl.setPixmap(pix)
                except RuntimeError:
                    pass

        def _err(_exc: Exception) -> None:
            self._thumb_inflight.discard(req_key)
            self._thumb_labels.pop(req_key, None)

        self._thumb_jobs.start(_fetch, _done, on_err=_err)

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
        btn.setText(tr(" Added") if checked else tr("Add"))
        self._paint_icon(btn, "check" if checked else "", 14, "on_accent")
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

    def _render_easy_mod_cards(self, show_loading: bool = False) -> None:
        if not hasattr(self, "easy_mods_grid") or not self._is_easy():
            return
        self._easy_cards_gen += 1
        self._easy_cards_timer.stop()
        self._easy_cards_pending = []
        self._easy_cards_idx = 0
        self._easy_card_toggle_map.clear()
        self._cancel_thumb_jobs()

        host = getattr(self, "_easy_mods_wrap", None)
        if host is not None:
            host.setUpdatesEnabled(False)
        try:
            while self.easy_mods_grid.count():
                item = self.easy_mods_grid.takeAt(0)
                w = item.widget() if item else None
                if w:
                    w.hide()
                    w.deleteLater()
            rows: list[ModSummary] = getattr(self, "_easy_browse_rows", [])
            if show_loading or (not rows and getattr(self, "_browse_loading", False)):
                loading = QLabel(tr("Searching Nexus Mods..."))
                loading.setObjectName("mutedLabel")
                loading.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self.easy_mods_grid.addWidget(loading, 0, 0, 1, 2)
                return
            if not rows:
                wrap = QWidget()
                wl = QVBoxLayout(wrap)
                wl.setContentsMargins(20, 28, 20, 28)
                wl.setSpacing(10)
                q_txt = self.browse_query.text().strip()
                cat_raw = self.browse_cat.currentText()
                cat = cat_raw.split(" (", 1)[0].strip() if cat_raw else "All Categories"
                msg = tr('No mods found for "{q_txt}"', q_txt=q_txt) if q_txt else tr("No mods matched the current filters")
                if cat and cat != "All Categories":
                    msg += tr(' (in category "{cat}")', cat=cat)
                owl = QLabel()
                owl.setPixmap(owl_pixmap(self.pal, 130, self.devicePixelRatioF()))
                wl.addWidget(owl, alignment=Qt.AlignmentFlag.AlignCenter)
                empty = QLabel(msg + ".")
                empty.setObjectName("mutedLabel")
                empty.setWordWrap(True)
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                wl.addWidget(empty)
                keep_q = bool(q_txt and cat != "All Categories")
                btn_reset = QPushButton(tr("Search All Categories / Reset Filters"))
                btn_reset.setObjectName("btnEasyPrimary")
                btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_reset.clicked.connect(lambda _c=False, kq=keep_q: self._reset_browse_filters(keep_query=kq))
                wl.addWidget(btn_reset, alignment=Qt.AlignmentFlag.AlignCenter)
                self.easy_mods_grid.addWidget(wrap, 0, 0, 1, 2)
                return
            self._easy_cards_pending = list(rows)
            self._easy_cards_idx = 0
            self.easy_mods_grid.setColumnStretch(0, 1)
            self.easy_mods_grid.setColumnStretch(1, 0 if self._narrow else 1)
        finally:
            if host is not None:
                host.setUpdatesEnabled(True)
        self._render_next_easy_mod_chunk()

    def _render_next_easy_mod_chunk(self) -> None:
        if self._quitting or not self._is_easy():
            return
        rows = self._easy_cards_pending
        start = self._easy_cards_idx
        if start >= len(rows):
            return
        end = min(start + 12, len(rows))
        cols = 1 if self._narrow else 2
        host = getattr(self, "_easy_mods_wrap", None)
        if host is not None:
            host.setUpdatesEnabled(False)
        try:
            for idx in range(start, end):
                m = rows[idx]
                col_obj = self._browse_collection_items.get(m.mod_id)
                if col_obj is not None:
                    card = QFrame()
                    card.setObjectName("easyModCard")
                    card.setCursor(Qt.CursorShape.PointingHandCursor)
                    full_tip = f"{col_obj.name} by {col_obj.author} ({col_obj.mod_count} mods)\n{col_obj.summary}".strip()
                    card.setToolTip(full_tip)
                    cl = QHBoxLayout(card)
                    cl.setContentsMargins(14, 12, 14, 12)
                    cl.setSpacing(12)
                    ico = QLabel()
                    self._set_mod_thumb(ico, m, 56)
                    cl.addWidget(ico, alignment=Qt.AlignmentFlag.AlignTop)
                    info = QVBoxLayout()
                    info.setSpacing(3)
                    title = QLabel(col_obj.name[:54] + ("…" if len(col_obj.name) > 54 else ""))
                    title.setObjectName("easyModTitle")
                    title.setWordWrap(True)
                    info.addWidget(title)
                    short_sum = (col_obj.summary or col_obj.category or "").strip().replace("\n", " ")
                    if len(short_sum) > 120:
                        short_sum = short_sum[:117].rstrip() + "…"
                    desc = QLabel(short_sum)
                    desc.setObjectName("mutedLabel")
                    desc.setWordWrap(True)
                    info.addWidget(desc)
                    meta = QHBoxLayout()
                    meta.setSpacing(8)
                    cb = QLabel(tr("Collection"))
                    cb.setObjectName("easyPrimaryBadge")
                    meta.addWidget(cb)
                    mc = QLabel(tr("{count} mods", count=col_obj.mod_count))
                    mc.setObjectName("easyBadgeCount")
                    meta.addWidget(mc)
                    if col_obj.adult_content:
                        ab = QLabel(tr("Adult"))
                        ab.setObjectName("easyFraudBadge")
                        meta.addWidget(ab)
                    star_lbl = QLabel(tr("{endorsements:,} endorsements", endorsements=col_obj.endorsements))
                    star_lbl.setObjectName("easyBadgeCount")
                    meta.addWidget(star_lbl)
                    meta.addStretch(1)
                    info.addLayout(meta)
                    cl.addLayout(info, 1)
                    btn_open = QPushButton(tr("Open"))
                    btn_open.setObjectName("easyTogglePillOff")
                    btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_open.setMinimumWidth(112)
                    btn_open.clicked.connect(lambda _c=False, co=col_obj: self._open_collection(co))
                    cl.addWidget(btn_open, alignment=Qt.AlignmentFlag.AlignVCenter)
                    self.easy_mods_grid.addWidget(card, idx // cols, idx % cols)
                    continue
                checked = m.mod_id in self._checked_browse_ids
                base_obj = self._easy_mod_card_obj(m)
                card = QFrame()
                card.setObjectName("easyModCardSelected" if checked else base_obj)
                card.setCursor(Qt.CursorShape.PointingHandCursor)
                full_tip = tr("{name} v{version} by {author} (#{mod_id})\n{summary}", name=m.name, version=m.version, author=m.author, mod_id=m.mod_id, summary=tr((m.summary or '').strip()))
                card.setToolTip(full_tip.strip())
                cl = QHBoxLayout(card)
                cl.setContentsMargins(14, 12, 14, 12)
                cl.setSpacing(12)

                ico = QLabel()
                self._set_mod_thumb(ico, m, 56)
                cl.addWidget(ico, alignment=Qt.AlignmentFlag.AlignTop)

                info = QVBoxLayout()
                info.setSpacing(3)
                title = QLabel(m.name[:54] + ("…" if len(m.name) > 54 else ""))
                title.setObjectName("easyModTitle")
                title.setWordWrap(True)
                title.setToolTip(full_tip.strip())
                info.addWidget(title)
                short_sum = tr((m.summary or m.category or "").strip()).replace("\n", " ")
                if len(short_sum) > 120:
                    short_sum = short_sum[:117].rstrip() + "…"
                desc = QLabel(short_sum)
                desc.setObjectName("mutedLabel")
                desc.setWordWrap(True)
                info.addWidget(desc)
                meta = QHBoxLayout()
                meta.setSpacing(8)
                cat_badge = QLabel(tr(_SHORT_CATEGORIES.get(m.category, m.category or "Mod")))
                cat_badge.setObjectName("easyBadgeCount")
                meta.addWidget(cat_badge)
                if m.flagged_reason:
                    bad_b = QLabel(tr("⚠ Fraudulent"))
                    bad_b.setObjectName("easyFraudBadge")
                    bad_b.setToolTip(tr(m.flagged_reason))
                    meta.addWidget(bad_b)
                elif m.is_primary:
                    pb = QLabel(tr("Recommended"))
                    pb.setObjectName("easyPrimaryBadge")
                    meta.addWidget(pb)
                elif m.tier == "Featured":
                    fb = QLabel(tr("Featured"))
                    fb.setObjectName("easyFeaturedBadge")
                    meta.addWidget(fb)
                preset_b = QLabel(tr("Presets: Yes") if m.has_presets else tr("Presets: No"))
                preset_b.setObjectName("easyPresetBadge" if m.has_presets else "easyBadgeCount")
                meta.addWidget(preset_b)
                star_lbl = QLabel(tr("{endorsements:,} endorsements", endorsements=m.endorsements))
                star_lbl.setObjectName("easyBadgeCount")
                meta.addWidget(star_lbl)
                meta.addStretch(1)
                info.addLayout(meta)
                cl.addLayout(info, 1)

                btn = QPushButton(tr(" Added") if checked else tr("Add"))
                self._paint_icon(btn, "check" if checked else "", 14, "on_accent")
                btn.setObjectName("easyTogglePillOn" if checked else "easyTogglePillOff")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setMinimumWidth(112)
                btn.clicked.connect(lambda _c=False, mid=m.mod_id, cd=card, b=btn, bo=base_obj: self._toggle_easy_mod_card(mid, cd, b, bo))
                cl.addWidget(btn, alignment=Qt.AlignmentFlag.AlignVCenter)
                card.installEventFilter(self)
                self._easy_card_toggle_map[id(card)] = (m.mod_id, card, btn, base_obj)
                self.easy_mods_grid.addWidget(card, idx // cols, idx % cols)
            self._easy_cards_idx = end
        finally:
            if host is not None:
                host.setUpdatesEnabled(True)
        if self._easy_cards_idx < len(rows):
            self._easy_cards_timer.start(0)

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
        hdr.setMinimumSectionSize(38)
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        if resize_check_col:
            hdr_lbl = tree.headerItem().text(check_col).strip() if tree.headerItem() else ""
            if hdr_lbl in ("✓", ""):
                hdr.setSectionResizeMode(check_col, QHeaderView.ResizeMode.Fixed)
                tree.setColumnWidth(check_col, 42)
            else:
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
        col_obj = self._browse_collection_items.get(m.mod_id)
        if col_obj is not None:
            adult_txt = tr("  •  Adult") if col_obj.adult_content else ""
            self.browse_summary.setText(
                tr(
                    "[Collection] {name} by {author}  •  {count} mods{adult}  •  Double-click to open mod list\n{summary}",
                    name=col_obj.name,
                    author=col_obj.author or "Nexus",
                    count=col_obj.mod_count,
                    adult=adult_txt,
                    summary=col_obj.summary,
                )
            )
            return
        if self._is_easy():
            self.browse_summary.setText(f"{m.name}  ({tr(m.category)})\n{tr(m.summary)}")
            return
        flags: list[str] = []
        if m.flagged_reason:
            flags.append(tr("⚠ FRAUDULENT: {reason}", reason=tr(m.flagged_reason)))
        if m.obsolete_reason:
            flags.append(tr("⚠ OBSOLETE: {obsolete_reason}", obsolete_reason=tr(m.obsolete_reason)))
        prefix = ("  |  ".join(flags) + "  |  ") if flags else ""
        preset_txt = tr("Presets: Yes") if m.has_presets else tr("Presets: No")
        self.browse_summary.setText(
            tr(
                "{prefix}[{tier}] {name} v{version} by {author}  •  {presets}  •  "
                "{display_rate}  •  {display_ratio}  •  upd {days_since_update}d ago  •  score {momentum_score:.1f}\n{summary}",
                prefix=prefix, tier=tr(m.tier), name=m.name, version=m.version, author=m.author, presets=preset_txt, display_rate=m.display_rate, display_ratio=m.display_ratio, days_since_update=m.days_since_update, momentum_score=m.momentum_score, summary=tr(m.summary),
            )
        )

    def _change_page(self, delta: int) -> None:
        if self.browse_cat.currentText() == "★ Featured" or self._active_collection is not None:  # always one page
            return
        nxt = self._browse_offset + delta * self.cfg.browse_page_size
        if 0 <= nxt < max(1, self._browse_total):
            self._browse_offset = nxt
            self._run_browse(reset_page=False)

    def _load_selected_into_downloader(self) -> None:
        m = self._selected_browse_mod()
        if m is None:
            return
        col_obj = self._browse_collection_items.get(m.mod_id)
        if col_obj is not None:
            self._open_collection(col_obj)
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
        return tr("Mod #{mod_id}", mod_id=mod_id)

    def _nexus_files_url(self, mod_id: int, game: str | None = None, file_id: int | None = None) -> str:
        gm = game or self.cfg.game_domain or "fallout76"
        base = f"https://www.nexusmods.com/{gm}/mods/{mod_id}?tab=files"
        if file_id and int(file_id) > 0:
            return f"{base}&file_id={int(file_id)}"
        return base

    def _install_manual_archive_for_mod(
        self,
        archive_path: Path,
        mod_id: int,
        game: str | None = None,
    ) -> tuple[bool, str]:
        """Inspect, prompt for variant/config if needed, install, register INI & mod_registry for a manual download."""
        gm = game or self.cfg.game_domain or "fallout76"
        data_dir = Path(self.cfg.game_data_dir)
        ini_path = Path(self.cfg.ini_path)
        if not data_dir.is_dir():
            return False, tr("Game Data folder is not configured in Setup.")

        emit("INFO", f"Manual download install starting: {archive_path} (mod #{mod_id})")
        plan = inspect_mod_archive(archive_path, game_data_dir=data_dir)
        if plan.needs_choice or plan.existing_config_conflicts:
            picked_pair = self._show_archive_choice_dialog(plan, data_dir)
            if not picked_pair:
                return False, tr("Skipped in file picker.")
            picked, cfg_policy = picked_pair
            ir = install_mod_archive_detailed(
                archive_path,
                data_dir,
                selected_rel_paths=picked,
                config_policy=cfg_policy,
            )
        else:
            ir = install_mod_archive_detailed(archive_path, data_dir)

        if ir.installed_ba2s:
            cur = read_archive_list(ini_path)
            merged = merge_installed_archives(cur, ir.installed_ba2s)
            bak = write_archive_list(ini_path, merged, make_backup=True)
            emit(
                "OK",
                f"Registered {len(ir.installed_ba2s)} BA2(s) in {ini_path.name}"
                + (f" (backup: {bak.name})" if bak else ""),
            )

        try:
            record_mod_install(
                data_dir,
                ir,
                display_name=(self._mod_display_name(mod_id) if mod_id > 0 else archive_path.stem),
                archive_name=archive_path.name,
                archive_path=archive_path,
                archive_kept=True,
                nexus_mod_id=mod_id,
                nexus_file_id=0,
                game_domain=gm,
            )
        except Exception as rec_exc:
            emit("WARN", f"Could not record install metadata for {archive_path.name}: {rec_exc}")

        self._refresh_load_order()
        self._refresh_ba2_list()
        self._refresh_backups_view()
        self._refresh_home_cards()

        parts: list[str] = []
        if ir.installed_ba2s:
            parts.append(f"{len(ir.installed_ba2s)} BA2")
        extra_cnt = (
            len(ir.installed_strings)
            + len(ir.installed_dlls)
            + len(ir.installed_xscal_plugins)
            + len(ir.installed_configs)
            + len(ir.installed_data_files)
        )
        if extra_cnt:
            parts.append(tr("{extra_cnt} file(s)", extra_cnt=extra_cnt))
        if ir.backed_up_files:
            parts.append(tr("{count} backup(s)", count=len(ir.backed_up_files)))
        summary = ", ".join(parts) if parts else archive_path.name
        return True, f"{archive_path.name} ({summary})"

    def _prompt_open_mods_in_browser(
        self,
        mod_ids: list[int],
        game: str | None = None,
        *,
        file_id_map: dict[int, int] | None = None,
        reason_banner: str = "",
        auto_open_browser: bool = False,
    ) -> bool:
        """Open Nexus Files tab(s) AND wait/watch Downloads folders to auto-install completed archives."""
        if not mod_ids:
            return False
        gm = game or self.cfg.game_domain or "fallout76"
        fmap = file_id_map or {}
        mods_spec = [
            (mid, self._mod_display_name(mid), self._nexus_files_url(mid, gm, file_id=fmap.get(mid)))
            for mid in mod_ids
        ]
        watch_dirs = [get_downloads_dir(), Path(self.cfg.downloads_dir)]

        def _goto_key() -> None:
            if self._is_easy():
                self._apply_ui_mode("advanced")
            self._select_view("settings")
            if hasattr(self, "set_key"):
                self.set_key.setFocus()

        emit("INFO", f"Starting manual Nexus download continuity flow for {len(mods_spec)} mod(s): {mod_ids}")
        dlg = ManualNexusDownloadDialog(
            self,
            mods=mods_spec,
            watch_dirs=watch_dirs,
            pal=self.pal,
            install_callback=lambda arch, mid: self._install_manual_archive_for_mod(arch, mid, game=gm),
            open_settings_callback=_goto_key,
            auto_open_browser=auto_open_browser,
            reason_banner=reason_banner,
        )
        dlg.exec()
        if dlg.installed_count > 0:
            self._clear_browse_checks()
            self._set_status(tr("Installed {installed_count} manually downloaded mod(s).", installed_count=dlg.installed_count), "ok")
        return dlg.installed_count > 0 or dlg._browser_opened

    def _download_checked_browse(self) -> None:
        if not self._checked_browse_ids:
            msg = tr("Choose Add on one or more mods first.") if self._is_easy() else tr("Check one or more mods in the ✓ column first.")
            QMessageBox.information(self, tr("No Mods Selected"), msg)
            return
        mod_ids = sorted(self._checked_browse_ids)
        flagged = [self._browse_items[mid] for mid in mod_ids if mid in self._browse_items and self._browse_items[mid].flagged_reason]
        if flagged:
            names = "\n".join(f"• {m.name} (#{m.mod_id}) — {tr(m.flagged_reason)}" for m in flagged)
            ans = QMessageBox.warning(
                self,
                tr("Flagged Fraudulent Mod Warning"),
                tr("One or more selected mods are flagged as fraudulent by OwlManager76:\n\n{names}\n\nContinue downloading anyway?", names=names),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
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
        self._section_header(lay, tr("Downloader"), tr("Enter a mod ID or link, then choose which of its files to download."))
        lay = self._page_body

        top = QHBoxLayout()
        self.nexus_input = QLineEdit()
        self.nexus_input.setPlaceholderText(tr("Enter Fallout 76 Nexus mod ID or URL..."))
        self.nexus_input.returnPressed.connect(self._fetch_mod_files)
        top.addWidget(self.nexus_input, 1)
        b_fetch = QPushButton(tr("Fetch Files"))
        b_fetch.setObjectName("btnAccent")
        b_fetch.clicked.connect(self._fetch_mod_files)
        top.addWidget(b_fetch)
        b_val = QPushButton(tr("Validate API"))
        b_val.clicked.connect(self._validate_api)
        top.addWidget(b_val)
        lay.addLayout(top)

        sel_bar = QFrame()
        sel_bar.setObjectName("checkSelectionBar")
        sbl = QHBoxLayout(sel_bar)
        sbl.setContentsMargins(8, 5, 8, 5)
        sbl.setSpacing(6)
        sbl.addWidget(QLabel(tr("Tick:")))
        b_nx_all = QPushButton(tr("All"))
        b_nx_all.clicked.connect(lambda: self._set_tree_checks(self.nexus_tree, lambda _it: True, self._sync_nexus_selection_ui, visible_only=True))
        b_nx_main = QPushButton(tr("Main"))
        b_nx_main.clicked.connect(lambda: self._set_tree_checks(self.nexus_tree, lambda it: it.text(2).strip().upper() == "MAIN", self._sync_nexus_selection_ui, visible_only=True))
        b_nx_opt = QPushButton(tr("Optional"))
        b_nx_opt.clicked.connect(lambda: self._set_tree_checks(self.nexus_tree, lambda it: it.text(2).strip().upper() == "OPTIONAL", self._sync_nexus_selection_ui, visible_only=True))
        b_nx_hl = QPushButton(tr("Highlighted"))
        b_nx_hl.setToolTip(tr("Check all highlighted rows (tip: press Space to toggle highlighted rows)"))
        b_nx_hl.clicked.connect(lambda: self._set_tree_checks(self.nexus_tree, lambda it: it.isSelected(), self._sync_nexus_selection_ui, visible_only=True, additive=True))
        b_nx_clr = QPushButton(tr("Clear"))
        b_nx_clr.clicked.connect(lambda: self._set_tree_checks(self.nexus_tree, lambda _it: False, self._sync_nexus_selection_ui, visible_only=False))
        for b in (b_nx_all, b_nx_main, b_nx_opt, b_nx_hl, b_nx_clr):
            sbl.addWidget(b)
        self.nexus_filter = QLineEdit()
        self.nexus_filter.setPlaceholderText(tr("Filter files..."))
        self.nexus_filter.setMinimumWidth(120)
        self.nexus_filter.textChanged.connect(lambda: self._nexus_filter_timer.start(150))
        sbl.addWidget(self.nexus_filter, 1)
        self.lbl_nexus_sel = QLabel(tr("Selected: 0 file(s), 0 B"))
        self.lbl_nexus_sel.setObjectName("previewMetricPill")
        sbl.addWidget(self.lbl_nexus_sel)
        lay.addWidget(sel_bar)

        self.nexus_tree = QTreeWidget()
        self.nexus_tree.setColumnCount(6)
        self.nexus_tree.setHeaderLabels(["✓", tr("File ID"), tr("Category"), tr("Name"), tr("Version"), tr("Size")])
        self.nexus_tree.setSortingEnabled(True)
        self._install_multi_check_tree(
            self.nexus_tree,
            self._sync_nexus_selection_ui,
            resize_check_col=True,
            stretch_cols=(3,),
        )
        self.nexus_tree.itemChanged.connect(self._on_file_item_changed)
        self.nexus_tree.setToolTip(tr("Ctrl/Shift+click to highlight multiple rows • Space toggles all highlighted checkboxes"))
        lay.addWidget(self.nexus_tree, 1)

        bot = QHBoxLayout()
        self.chk_auto_install = QCheckBox(tr("Install and enable after download"))
        self.chk_auto_install.setChecked(True)
        bot.addWidget(self.chk_auto_install)
        self.chk_auto_install.setToolTip(tr("Puts .ba2, .strings and .dll files in place and adds the mod to Custom.ini"))
        bot.addStretch(1)
        self.dl_progress = QProgressBar()
        self.dl_progress.setFixedWidth(210)
        bot.addWidget(self.dl_progress)
        self.btn_dl_files = QPushButton(tr("Download Checked (0)"))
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
                self, tr("Nexus API Validated"),
                tr("User: {name}\nPremium: {premium}\nSupporter: {supporter}", name=u.get('name'), premium=tr("yes") if u.get('is_premium') else tr("no"), supporter=tr("yes") if u.get('is_supporter') else tr("no")),
            ),
            tr("Validating Nexus Mods API key..."),
        )

    def _fetch_mod_files(self) -> None:
        try:
            game, mod_id = parse_mod_input(self.nexus_input.text(), self.cfg.game_domain)
        except ValueError as exc:
            QMessageBox.warning(self, tr("Invalid Input"), str(exc))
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

        self._run_bg(lambda: list_mod_files(key, mod_id, game), _done, tr("Fetching files for mod #{mod_id}...", mod_id=mod_id))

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
            self.lbl_nexus_sel.setText(tr("Selected: {cnt} file(s), {sz_str}", cnt=cnt, sz_str=sz_str))
        if hasattr(self, "btn_dl_files"):
            self.btn_dl_files.setText(tr("Download Checked ({cnt} • {sz_str})", cnt=cnt, sz_str=sz_str) if cnt else tr("Download Checked (0)"))

    def _on_file_item_changed(self, item: QTreeWidgetItem, col: int) -> None:
        if self._updating_checks or col != 0:
            return
        self._sync_nexus_selection_ui()

    def _download_selected_files(self) -> None:
        if self._current_mod is None:
            QMessageBox.information(self, tr("No Mod Loaded"), tr("Fetch a mod first."))
            return
        if self._checked_file_ids:
            fids = sorted(self._checked_file_ids)
        else:
            sel = self.nexus_tree.selectedItems()
            if not sel:
                QMessageBox.information(self, tr("No File Selected"), tr("Check one or more files or highlight rows."))
                return
            fids = sorted({
                int(it.data(1, Qt.ItemDataRole.UserRole))
                for it in sel
                if it.data(1, Qt.ItemDataRole.UserRole) is not None
            })
            if not fids:
                QMessageBox.information(self, tr("No File Selected"), tr("Check one or more files or highlight rows."))
                return
        self._run_batch_download(mod_ids=[self._current_mod[1]], file_ids=fids, game=self._current_mod[0])

    def _show_archive_choice_dialog(self, plan: ArchivePlan, data_dir: Path) -> tuple[set[str], str] | None:
        """Prompt user to pick variant folders/files and config conflict policy for a mod archive."""
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Choose Files to Install — {name}", name=plan.archive_path.name))
        dlg.resize(920, 580)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)

        head = QLabel(
            tr(
                "<b>{name}</b> contains {count} installable file(s) "
                "across {count2} folder(s)/variant(s).",
                name=plan.archive_path.name, count=len(plan.entries), count2=len(plan.variants),
            )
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
        vrow.addWidget(QLabel(tr("Quick Select:")))
        b_rec = QPushButton(tr("Recommended"))
        b_all = QPushButton(tr("All"))
        b_none = QPushButton(tr("None"))
        b_ba2 = QPushButton(tr("BA2s Only"))
        b_cfg = QPushButton(tr("Configs Only"))
        b_hl = QPushButton(tr("Check Highlighted"))
        for b in (b_rec, b_all, b_none, b_ba2, b_cfg, b_hl):
            vrow.addWidget(b)
        vrow.addStretch(1)
        qvl.addLayout(vrow)

        frow = QHBoxLayout()
        variant_btns: list[tuple[str, QPushButton]] = []
        variant_combo: QComboBox | None = None
        if len(plan.variants) > 6:
            frow.addWidget(QLabel(tr("Variant:")))
            variant_combo = TrComboBox()
            variant_combo.addItem("Pick variant folder...")
            for vg in plan.variants:
                variant_combo.addItem(vg)
            frow.addWidget(variant_combo)
        elif len(plan.variants) > 1:
            for vg in plan.variants:
                vb = QPushButton(vg)
                vb.setToolTip(tr("Select files in '{vg}' (+ shared root companions)", vg=vg))
                frow.addWidget(vb)
                variant_btns.append((vg, vb))
        filt = QLineEdit()
        filt.setPlaceholderText(tr("Filter archive files (path, variant, destination)..."))
        frow.addWidget(filt, 1)
        qvl.addLayout(frow)
        lay.addWidget(qframe)

        tree = QTreeWidget()
        tree.setHeaderLabels([tr("File (in archive)"), tr("Variant / Folder"), tr("Destination in Game"), tr("Status"), tr("Size")])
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
                st_txt = tr("Config exists!")
                st_col = sc.get("WARN", "#f59e0b")
            elif entry.exists_on_disk:
                st_txt = tr("Exists (backup)")
                st_col = sc.get("INFO", "#7dd3fc")
            else:
                st_txt = tr("New")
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

        b_sel = QPushButton(tr("Install Selected"))
        b_sel.setObjectName("btnAccent")
        lbl_hint = QLabel(tr("Tip: Ctrl/Shift+click to highlight multiple rows, then press Space to toggle all highlighted."))
        lbl_hint.setObjectName("mutedLabel")
        merged_paths: set[str] = set()

        def _update_btn() -> None:
            picked = [e for e, it in items if it.checkState(0) == Qt.CheckState.Checked]
            hidden_picked = sum(1 for _e, it in items if it.isHidden() and it.checkState(0) == Qt.CheckState.Checked)
            cnt = len(picked)
            tot_b = sum(e.size_bytes for e in picked)
            if cnt > 0:
                hid_sfx = tr(", {hidden_picked} hidden", hidden_picked=hidden_picked) if hidden_picked else ""
                b_sel.setText(tr("Install Selected ({cnt} file(s){hid_sfx} • {size})", cnt=cnt, hid_sfx=hid_sfx, size=_format_bytes(tot_b)))
                b_sel.setEnabled(True)
            elif merged_paths:
                b_sel.setText(tr("Done ({count} merged)", count=len(merged_paths)))
                b_sel.setEnabled(True)
            else:
                b_sel.setText(tr("Install Selected (0)"))
                b_sel.setEnabled(False)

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
        if variant_combo is not None:
            def _on_vcombo(idx_v: int) -> None:
                if idx_v <= 0:
                    return
                tv = variant_combo.itemText(idx_v)
                self._set_tree_checks(
                    tree,
                    lambda it, target=tv: by_item[id(it)].variant_group in (target, "(root)"),
                    _update_btn,
                    visible_only=True,
                )
            variant_combo.currentIndexChanged.connect(_on_vcombo)

        # Config conflict policy selector + Diff & Merge button
        prow = QHBoxLayout()
        prow.addWidget(QLabel(tr("If mod config already exists:")))
        policy_combo = TrComboBox()
        policy_combo.addItem("Keep existing config (backup + save new as .new)", "keep_existing")
        policy_combo.addItem("Backup existing config & replace with archive file", "backup_and_replace")
        default_policy = "keep_existing" if plan.existing_config_conflicts else "backup_and_replace"
        idx = policy_combo.findData(default_policy)
        if idx >= 0:
            policy_combo.setCurrentIndex(idx)
        prow.addWidget(policy_combo, 1)
        b_diff_cfg = QPushButton(tr("Show Diff && Merge..."))
        b_diff_cfg.setEnabled(bool(plan.existing_config_conflicts or any(e.exists_on_disk for e in plan.entries)))
        prow.addWidget(b_diff_cfg)
        lay.addLayout(prow)

        def _open_archive_entry_diff() -> None:
            target_pair: tuple[Any, QTreeWidgetItem] | None = None
            sel_items = tree.selectedItems()
            if sel_items and id(sel_items[0]) in by_item:
                e_sel = by_item[id(sel_items[0])]
                target_pair = (e_sel, sel_items[0])
            if target_pair is None:
                for e_cand, it_cand in items:
                    if e_cand.exists_on_disk and e_cand.is_config:
                        target_pair = (e_cand, it_cand)
                        break
            if target_pair is None:
                for e_cand, it_cand in items:
                    if e_cand.exists_on_disk:
                        target_pair = (e_cand, it_cand)
                        break
            if target_pair is None:
                QMessageBox.information(dlg, tr("No Conflict Selected"), tr("Select an existing file row to compare & merge."))
                return
            entry_obj, row_it = target_pair
            dst = _resolve_target_path(entry_obj.target_kind, entry_obj.target_rel, data_dir, data_dir.parent)
            try:
                inc_text = decode_text_preview(extract_archive_member_bytes(plan.archive_path, entry_obj.rel_path))
                cur_text = decode_text_preview(dst.read_bytes()) if dst.is_file() else ""
            except Exception as exc:
                QMessageBox.warning(dlg, tr("Cannot Diff File"), str(exc))
                return
            diff_dlg = FileDiffMergeDialog(
                dlg,
                left_path=dst,
                right_path=None,
                left_text=cur_text,
                right_text=inc_text,
                left_label=tr("Installed ({name}) — Writable", name=dst.name),
                right_label=tr("Incoming ({name}:{rel_path}) — Writable", name=plan.archive_path.name, rel_path=entry_obj.rel_path),
                pal=self.pal,
                game_root=data_dir.parent,
                allow_browse=False,
            )
            if diff_dlg.exec() == QDialog.DialogCode.Accepted:
                merged_paths.add(entry_obj.rel_path)
                prev = self._updating_checks
                self._updating_checks = True
                tree.blockSignals(True)
                try:
                    row_it.setText(3, tr("✓ Merged (saved)"))
                    row_it.setForeground(3, QColor(sc.get("OK", "#4ade80")))
                    row_it.setCheckState(0, Qt.CheckState.Unchecked)
                finally:
                    tree.blockSignals(False)
                    self._updating_checks = prev
                _update_btn()
                if not any(it.checkState(0) == Qt.CheckState.Checked for _e, it in items):
                    b_sel.setText(tr("Done (Merged)"))
                    b_sel.setEnabled(True)

        b_diff_cfg.clicked.connect(_open_archive_entry_diff)

        choice: dict[str, tuple[set[str], str] | None] = {"result": None}
        brow = QHBoxLayout()
        brow.addStretch(1)
        b_skip = QPushButton(tr("Skip Archive"))
        b_skip.clicked.connect(dlg.reject)
        brow.addWidget(b_skip)
        b_auto = QPushButton(tr("Install All"))

        def _do_all() -> None:
            choice["result"] = ({e.rel_path for e in plan.entries if e.rel_path not in merged_paths}, str(policy_combo.currentData()))
            dlg.accept()

        b_auto.clicked.connect(_do_all)
        brow.addWidget(b_auto)

        def _do_sel() -> None:
            picked = {e.rel_path for e, it in items if it.checkState(0) == Qt.CheckState.Checked}
            if not picked and not merged_paths:
                QMessageBox.information(dlg, tr("Nothing Selected"), tr("Check at least one file or click Skip Archive."))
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
        dlg.setWindowTitle(tr("Choose Files to Download — Nexus Mod #{mod_id}", mod_id=mod_id))
        dlg.resize(860, 500)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)

        head = QLabel(
            tr(
                "<b>Mod #{mod_id}</b> has {count} available file(s) "
                "(MAIN, OPTIONAL, UPDATE, etc.). Check all files to download:",
                mod_id=mod_id, count=len(show_list),
            )
        )
        head.setWordWrap(True)
        lay.addWidget(head)

        qframe = QFrame()
        qframe.setObjectName("checkSelectionBar")
        qrow = QHBoxLayout(qframe)
        qrow.setContentsMargins(8, 5, 8, 5)
        qrow.setSpacing(6)
        b_latest = QPushButton(tr("Latest Main"))
        b_all_main = QPushButton(tr("All Main"))
        b_all_opt = QPushButton(tr("All Optional"))
        b_hl = QPushButton(tr("Check Highlighted"))
        b_all = QPushButton(tr("All"))
        b_none = QPushButton(tr("None"))
        for b in (b_latest, b_all_main, b_all_opt, b_hl, b_all, b_none):
            qrow.addWidget(b)
        filt = QLineEdit()
        filt.setPlaceholderText(tr("Filter files..."))
        qrow.addWidget(filt, 1)
        lay.addWidget(qframe)

        tree = QTreeWidget()
        tree.setHeaderLabels([tr("Category"), tr("File Name"), tr("Version"), tr("Size"), tr("Uploaded")])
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

        b_go = QPushButton(tr("Download Selected"))
        b_go.setObjectName("btnAccent")
        lbl_hint = QLabel(tr("Tip: Ctrl/Shift+click to highlight multiple rows, then press Space to toggle all highlighted."))
        lbl_hint.setObjectName("mutedLabel")

        def _update_btn() -> None:
            picked = [f for f, it in items if it.checkState(0) == Qt.CheckState.Checked]
            hidden_picked = sum(1 for _f, it in items if it.isHidden() and it.checkState(0) == Qt.CheckState.Checked)
            cnt = len(picked)
            tot_kb = sum(int(f.size_kb or 0) for f in picked)
            sz_str = _format_bytes(tot_kb * 1024) if tot_kb > 0 else "0 B"
            hid_sfx = tr(", {hidden_picked} hidden", hidden_picked=hidden_picked) if hidden_picked else ""
            b_go.setText(tr("Download Selected ({cnt}{hid_sfx} • {sz_str})", cnt=cnt, hid_sfx=hid_sfx, sz_str=sz_str) if cnt else tr("Download Selected (0)"))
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
        b_skip = QPushButton(tr("Skip Mod"))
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
        if self.chk_auto_install.isChecked() and not self._game_closed():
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
                report(int((idx - 1) * 100 / tot), tr("Checking files for mod #{mid} ({idx}/{tot})...", mid=mid, idx=idx, tot=tot))
                try:
                    flist = list_mod_files(key, mid, gm)
                    if not flist:
                        errs.append(tr("#{mid}: no files", mid=mid))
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
                msg = tr("No files selected to download.")
                if pre_errors:
                    msg += tr("\n\nErrors:\n") + "\n".join(pre_errors[:8])
                QMessageBox.information(self, tr("Download Cancelled"), msg)
                return
            self._download_selected_pairs(pairs, gm, key, pre_errors=pre_errors)

        self._run_bg(_fetch_lists, _lists_done, tr("Fetching mod file lists..."), with_progress=True)

    def _ask_keep_mod_archive(self, archive_paths: list[Path]) -> bool:
        """Apply archive_keep_policy ('ask' | 'keep' | 'delete') to Nexus-downloaded archives."""
        existing = [p for p in archive_paths if p and p.is_file()]
        if not existing:
            return False
        policy = (self.cfg.archive_keep_policy or "ask").lower()
        if policy == "keep":
            return True
        if policy == "delete":
            for p in existing:
                try:
                    p.unlink(missing_ok=True)
                except OSError as exc:
                    emit("WARN", f"Could not delete archive {p.name}: {exc}")
            return False

        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Keep Downloaded Mod Archive(s)?"))
        dlg.resize(500, 210)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(10)
        names_preview = ", ".join(p.name for p in existing[:3])
        if len(existing) > 3:
            names_preview += tr(" (+{value} more)", value=len(existing) - 3)
        tot_b = sum(p.stat().st_size for p in existing if p.is_file())
        lbl = QLabel(
            tr(
                "Installed <b>{count}</b> archive(s) ({size}):<br>"
                "<code>{names_preview}</code><br><br>"
                "Keep the downloaded archive(s) for offline reinstalls, or delete them to save disk space?",
                count=len(existing), size=_format_bytes(tot_b), names_preview=names_preview,
            )
        )
        lbl.setWordWrap(True)
        lay.addWidget(lbl)
        chk_rem = QCheckBox(tr("Remember my choice (changeable anytime in Settings)"))
        lay.addWidget(chk_rem)
        brow = QHBoxLayout()
        brow.addStretch(1)
        b_del = QPushButton(tr("Delete After Install"))
        b_del.setObjectName("btnDangerSoft")
        b_keep = QPushButton(tr("Keep Archive(s)"))
        b_keep.setObjectName("btnAccent")
        choice = {"keep": True}

        def _pick(keep: bool) -> None:
            choice["keep"] = keep
            if chk_rem.isChecked():
                self.cfg.archive_keep_policy = "keep" if keep else "delete"
                if hasattr(self, "set_archive_keep"):
                    idx = self.set_archive_keep.findData(self.cfg.archive_keep_policy)
                    if idx >= 0:
                        self.set_archive_keep.setCurrentIndex(idx)
                try:
                    save_config(self.cfg)
                except Exception as exc:
                    emit("WARN", f"Could not save archive_keep_policy: {exc}")
            dlg.accept()

        b_del.clicked.connect(lambda: _pick(False))
        b_keep.clicked.connect(lambda: _pick(True))
        brow.addWidget(b_del)
        brow.addWidget(b_keep)
        lay.addLayout(brow)
        dlg.exec()

        if not choice["keep"]:
            for p in existing:
                try:
                    p.unlink(missing_ok=True)
                except OSError as exc:
                    emit("WARN", f"Could not delete archive {p.name}: {exc}")
        return choice["keep"]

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
        if auto_inst and not self._game_closed():
            return
        self.dl_progress.setValue(0)

        def _work(report: Callable[[int, str], None]) -> tuple[list[str], list[str], list[str], list[str], list[str], list[str], list[str], list[tuple[Path, ArchivePlan, int, int]], list[tuple[Path, int, int, InstallResult]], list[tuple[int, int]]]:
            saved_names: list[str] = []
            installed_ba2s: list[str] = []
            installed_extra: list[str] = []
            backed_up_all: list[str] = []
            kept_configs_all: list[str] = []
            sidecar_all: list[str] = []
            errors: list[str] = list(pre_errors or [])
            pending_choices: list[tuple[Path, ArchivePlan, int, int]] = []
            installed_events: list[tuple[Path, int, int, InstallResult]] = []
            manual_fallback_pairs: list[tuple[int, int]] = []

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
                            pending_choices.append((saved, plan, mid, fid))
                        else:
                            res = install_mod_archive_detailed(saved, data_dir)
                            installed_events.append((saved, mid, fid, res))
                            installed_ba2s.extend(res.installed_ba2s)
                            installed_extra.extend(
                                res.installed_strings + res.installed_dlls + res.installed_xscal_plugins + res.installed_configs + res.installed_data_files
                            )
                            backed_up_all.extend(res.backed_up_files)
                            kept_configs_all.extend(res.kept_existing_configs)
                            sidecar_all.extend(res.sidecar_configs)
                            if res.backed_up_files:
                                emit("INFO", f"Backed up {len(res.backed_up_files)} existing file(s) before installing {saved.name}")
                except Exception as exc:
                    err_low = str(exc).lower()
                    if "403" in err_low or "premium" in err_low:
                        emit("WARN", f"Direct API link unavailable for #{mid}/file {fid} (non-Premium); queuing manual browser continuity.")
                        manual_fallback_pairs.append((mid, fid))
                    else:
                        emit_exception(f"Download/install failed for #{mid}/file {fid}", exc)
                        errors.append(tr("#{mid}/file {fid}: {exc}", mid=mid, fid=fid, exc=exc))

            if auto_inst and installed_ba2s:
                try:
                    cur = read_archive_list(ini_path)
                    merged = merge_installed_archives(cur, installed_ba2s)
                    write_archive_list(ini_path, merged, make_backup=True)
                except Exception as exc:
                    emit_exception(f"Failed updating Custom INI ({ini_path.name})", exc)
                    errors.append(tr("Failed updating Custom INI ({name}): {exc}", name=ini_path.name, exc=exc))
            return saved_names, installed_ba2s, installed_extra, backed_up_all, kept_configs_all, sidecar_all, errors, pending_choices, installed_events, manual_fallback_pairs

        def _done(res: tuple[list[str], list[str], list[str], list[str], list[str], list[str], list[str], list[tuple[Path, ArchivePlan, int, int]], list[tuple[Path, int, int, InstallResult]], list[tuple[int, int]]]) -> None:
            saved_names, installed, installed_extra, backed_up_all, kept_configs_all, sidecar_all, errors, pending_choices, installed_events, manual_fallback_pairs = res
            self.dl_progress.setValue(100)

            if manual_fallback_pairs and not saved_names and not errors:
                mids = list(dict.fromkeys(mid for mid, _fid in manual_fallback_pairs))
                fmap = {mid: fid for mid, fid in manual_fallback_pairs}
                self._prompt_open_mods_in_browser(
                    mids,
                    game=gm,
                    file_id_map=fmap,
                    reason_banner=tr("Your Nexus API key is on a Free account (direct CDN links require Premium). Download via browser below — OwlManager76 will automatically detect and install!"),
                )
                return

            newly_added_ba2s: list[str] = []
            for saved_path, plan, mid, fid in pending_choices:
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
                    installed_events.append((saved_path, mid, fid, ir))
                    installed.extend(ir.installed_ba2s)
                    newly_added_ba2s.extend(ir.installed_ba2s)
                    installed_extra.extend(
                        ir.installed_strings + ir.installed_dlls + ir.installed_xscal_plugins + ir.installed_configs + ir.installed_data_files
                    )
                    backed_up_all.extend(ir.backed_up_files)
                    kept_configs_all.extend(ir.kept_existing_configs)
                    sidecar_all.extend(ir.sidecar_configs)
                except Exception as exc:
                    errors.append(f"{saved_path.name}: {exc}")

            if newly_added_ba2s:
                try:
                    cur = read_archive_list(ini_path)
                    merged = merge_installed_archives(cur, newly_added_ba2s)
                    write_archive_list(ini_path, merged, make_backup=True)
                except Exception as exc:
                    errors.append(tr("Failed updating Custom INI ({name}): {exc}", name=ini_path.name, exc=exc))

            kept_flag = True
            if installed_events:
                kept_flag = self._ask_keep_mod_archive([ev[0] for ev in installed_events])
                for saved_path, mid, fid, ir in installed_events:
                    try:
                        record_mod_install(
                            data_dir,
                            ir,
                            display_name=self._mod_display_name(mid),
                            archive_name=saved_path.name,
                            archive_path=saved_path if kept_flag else None,
                            archive_kept=kept_flag,
                            nexus_mod_id=mid,
                            nexus_file_id=fid,
                            game_domain=gm,
                        )
                    except Exception as exc:
                        emit("WARN", f"Could not record install metadata for {saved_path.name}: {exc}")

            if installed or installed_extra or backed_up_all or kept_configs_all:
                self._refresh_load_order()
                self._refresh_ba2_list()
                self._refresh_backups_view()
            lines = [tr("Downloaded {count} archive(s).", count=len(saved_names))]
            if installed:
                lines.append(tr("Installed & enabled BA2s: {installed}", installed=', '.join(installed[:12])))
            if installed_extra:
                lines.append(tr("Installed folders/files: {installed_extra}", installed_extra=', '.join(installed_extra[:12])) + (tr(" (+{value} more)", value=len(installed_extra) - 12) if len(installed_extra) > 12 else ""))
            if kept_configs_all:
                lines.append(tr("Kept existing config(s): {kept_configs_all}", kept_configs_all=', '.join(kept_configs_all[:8])))
            if sidecar_all:
                lines.append(tr("Saved incoming config copy as: {sidecar_all}", sidecar_all=', '.join(sidecar_all[:8])))
            if backed_up_all:
                lines.append(tr("Backed up {count} existing file(s) to _OwlManager76_Backups/.", count=len(backed_up_all)))
            if installed_events:
                lines.append(tr("Archive(s): kept in Downloads.") if kept_flag else tr("Archive(s): deleted after install."))
            if errors:
                lines.append(tr("Errors:\n") + "\n".join(errors[:8]))
            else:
                self._clear_browse_checks()
            QMessageBox.information(self, tr("Download Complete"), "\n".join(lines))

        self._run_bg(_work, _done, tr("Starting Premium download..."), with_progress=True)

    # ── View: LOAD ORDER & xScal PLUGINS ────────────────────────────────────

    def _refresh_primary_picks_bar(self) -> None:
        if not hasattr(self, "_primary_pick_widgets"):
            return
        data_dir = Path(self.cfg.game_data_dir)
        xst = self._xscal_status or (detect_xscal_status(data_dir) if data_dir.is_dir() else None)
        xscal_ok = bool(xst and xst.core_installed)
        bf_installed = any(
            "betterfishing" in strip_archive_prefix(x).lower() for x in self._load_order
        )
        if not bf_installed and data_dir.is_dir():
            try:
                bf_installed = any("betterfishing" in p.name.lower() for p in data_dir.glob("*.ba2"))
            except OSError:
                pass
        status_map = {4183: xscal_ok, 3231: bf_installed}
        for mid, (lbl_st, btn_p) in self._primary_pick_widgets.items():
            is_inst = status_map.get(mid, False)
            lbl_st.setText(tr("Installed") if is_inst else tr("Not installed"))
            btn_p.setText(tr("Reinstall") if is_inst else tr("Install"))

    def _build_load_order_view(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        self._order_title_lbl, self._order_sub_lbl = self._section_header(
            lay,
            tr("Load order"),
            tr("Untick a mod to turn it off. Alt+Up and Alt+Down move it. Nothing is written until you save."),
        )
        lay = self._page_body

        self.order_splitter = QSplitter(Qt.Orientation.Vertical)
        self.order_splitter.setChildrenCollapsible(False)

        # ── Top Pane: BA2 Mod List & Load Order ─────────────────────────────
        top_pane = QWidget()
        t_lay = QVBoxLayout(top_pane)
        t_lay.setContentsMargins(0, 0, 0, 4)
        t_lay.setSpacing(6)

        # Vital Actions strip: icon + clear label for every high-priority workflow
        vital_bar = QFrame()
        vital_bar.setObjectName("vitalActionsBar")
        v_flow = _FlowLayout(spacing=8)
        vital_bar_lay = QHBoxLayout(vital_bar)
        vital_bar_lay.setContentsMargins(10, 7, 10, 7)
        vital_bar_lay.setSpacing(8)
        v_flow_wrap = QWidget()
        v_flow_wrap.setLayout(v_flow)

        self.btn_vital_refresh = QPushButton(tr(" Refresh / Reload"))
        self._paint_icon(self.btn_vital_refresh, "refresh", 16, "accent")
        self.btn_vital_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_vital_refresh.setToolTip(tr("Re-read INIs, BA2 mods, xScal plugins and health status from disk"))
        self.btn_vital_refresh.clicked.connect(self._refresh_load_order)
        v_flow.addWidget(self.btn_vital_refresh)

        self.btn_health_check = QPushButton(tr("Verify Health: Mods Healthy"))
        self._paint_icon(self.btn_health_check, "shield", 16, "accent")
        self.btn_health_check.setObjectName("btnHealthOk")
        self.btn_health_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_health_check.setToolTip(tr("Scan mod structure, configs, missing/corrupt BA2s, placements & xScal issues"))
        self.btn_health_check.clicked.connect(self._show_broken_mods_dialog)
        v_flow.addWidget(self.btn_health_check)

        self.btn_attempt_fix = QPushButton(tr(" Attempt to Fix"))
        self._paint_icon(self.btn_attempt_fix, "wrench", 16, "accent")
        self.btn_attempt_fix.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_attempt_fix.setToolTip(tr("Verify health and automatically apply all safe repairs (with backups)"))
        self.btn_attempt_fix.clicked.connect(self._attempt_fix_all_safe)
        v_flow.addWidget(self.btn_attempt_fix)

        self.btn_import_instance = QPushButton(tr(" Import Instance..."))
        self._paint_icon(self.btn_import_instance, "import", 16, "accent")
        self.btn_import_instance.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_import_instance.setToolTip(tr("Restore an exported OwlManager76 instance folder into your active game (with backup)"))
        self.btn_import_instance.clicked.connect(self._show_import_instance_dialog)
        v_flow.addWidget(self.btn_import_instance)

        self.btn_save_instance = QPushButton(tr(" Export Instance..."))
        self._paint_icon(self.btn_save_instance, "export", 16, "accent")
        self.btn_save_instance.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_instance.setToolTip(tr("Copy INIs, load order, installed mods, xScal & tracked configs into a saved folder"))
        self.btn_save_instance.clicked.connect(lambda: self._show_copy_instance_dialog("folder"))
        v_flow.addWidget(self.btn_save_instance)

        vital_bar_lay.addWidget(v_flow_wrap, 1)
        t_lay.addWidget(vital_bar)

        bar = QFrame()
        bar.setObjectName("checkSelectionBar")
        frow = QHBoxLayout(bar)
        frow.setContentsMargins(8, 6, 8, 6)
        frow.setSpacing(6)
        self.order_filter = QLineEdit()
        self.order_filter.setPlaceholderText(tr("Filter mods..."))
        self.order_filter.textChanged.connect(lambda: self._order_filter_timer.start(150))
        frow.addWidget(self.order_filter, 1)
        self.order_state_filter = TrComboBox()
        self.order_state_filter.addItems(["All", "Active Only", "Disabled (*) Only", "Missing Only"])
        self.order_state_filter.currentTextChanged.connect(lambda _t: self._render_load_order_list())
        frow.addWidget(self.order_state_filter)
        b_clr = QPushButton(tr("Clear"))
        b_clr.clicked.connect(lambda: (self.order_filter.setText(""), self.order_state_filter.setCurrentIndex(0)))
        frow.addWidget(b_clr)
        self.lbl_order_summary = QLabel(tr("0 active"))
        self.lbl_order_summary.setObjectName("easyBadgeCount")
        frow.addWidget(self.lbl_order_summary)
        actions = _FlowLayout()
        self.btn_enable_all_mods = QPushButton(tr("Enable All"))
        self.btn_enable_all_mods.clicked.connect(self._enable_all_mods)
        actions.addWidget(self.btn_enable_all_mods)
        self.btn_toggle_sel_mods = QPushButton(tr("Toggle Selected"))
        self.btn_toggle_sel_mods.clicked.connect(self._toggle_selected_order_checks)
        actions.addWidget(self.btn_toggle_sel_mods)
        self.btn_disable_all_mods = QPushButton(tr("Disable All Mods"))
        self.btn_disable_all_mods.setObjectName("btnDangerSoft")
        self.btn_disable_all_mods.setToolTip(tr("Prefix '*' on all mods (saves an automatic recovery snapshot first)"))
        self.btn_disable_all_mods.clicked.connect(self._disable_all_mods)
        actions.addWidget(self.btn_disable_all_mods)

        self.btn_copy_xbox = QPushButton(tr("Copy to Xbox / Game Pass"))
        self.btn_copy_xbox.setObjectName("btnXboxCopy")
        self.btn_copy_xbox.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_xbox.setToolTip(tr("Inspect & copy load order, translated Project76 INIs, mods, xScal & configs to Xbox/Game Pass"))
        self.btn_copy_xbox.clicked.connect(lambda: self._show_copy_instance_dialog("xbox"))
        actions.addWidget(self.btn_copy_xbox)
        _db_meta = get_embedded_mod_db().meta()
        _db_cnt = _db_meta.get("mod_count", "0")
        self.btn_identify_mods = QPushButton(tr("Identify && link mods..."))
        self.btn_identify_mods.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_identify_mods.setToolTip(
            tr("Auto-identify pre-existing BA2 & xScal mods using the embedded offline Fallout 76 database ({db_cnt} Nexus mods)", db_cnt=_db_cnt)
            if _db_cnt != "0"
            else tr("Identify & link pre-existing BA2 & xScal mods to Nexus mod pages")
        )
        self.btn_identify_mods.clicked.connect(self._show_identify_mods_dialog)
        actions.addWidget(self.btn_identify_mods)
        self.btn_mod_updates = QPushButton(tr("Check mod updates..."))
        self.btn_mod_updates.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mod_updates.setToolTip(tr("Compare your installed mods with the newest files on Nexus Mods"))
        self.btn_mod_updates.clicked.connect(lambda: self._show_updates_dialog(check=True))
        actions.addWidget(self.btn_mod_updates)
        self.btn_gdrive_placeholder = QPushButton(tr("Google Drive (coming soon)"))
        self.btn_gdrive_placeholder.setToolTip(tr("Placeholder — direct Google Drive cloud sync is not implemented yet"))
        self.btn_gdrive_placeholder.clicked.connect(
            lambda: QMessageBox.information(
                self,
                tr("Google Drive Sync (Coming Soon)"),
                tr("Direct Google Drive sync is a planned placeholder and is not implemented yet.\n\n"
                "Tip: Use 'Export Instance...' and select a local Google Drive folder in the meantime."),
            )
        )
        actions.addWidget(self.btn_gdrive_placeholder)
        t_lay.addWidget(bar)
        t_lay.addLayout(actions)

        body = QHBoxLayout()
        body.setSpacing(8)
        self.order_tree = QTreeWidget()
        self.order_tree.setColumnCount(7)
        self.order_tree.setHeaderLabels([tr("Enabled"), "#", tr("Mod Archive (.ba2)"), tr("Status"), tr("INI Entry"), tr("Size"), tr("Nexus Mod")])
        self.order_tree.setFont(mono_font(10))
        self.order_tree.setSortingEnabled(False)
        self._install_multi_check_tree(
            self.order_tree,
            self._sync_order_checks_from_tree,
            resize_check_col=True,
            stretch_cols=(2, 6),
        )
        self.order_tree.setColumnWidth(1, 44)
        self.order_tree.itemChanged.connect(self._on_order_item_changed)
        body.addWidget(self.order_tree, 1)

        QShortcut(QKeySequence("Delete"), self.order_tree, self._remove_selected_order)
        QShortcut(QKeySequence("Alt+Up"), self.order_tree, lambda: self._move_order(-1))
        QShortcut(QKeySequence("Alt+Down"), self.order_tree, lambda: self._move_order(1))

        btns_wrap = QWidget()
        btns = QVBoxLayout(btns_wrap)
        btns.setContentsMargins(0, 0, 0, 0)
        btns.setSpacing(4)
        for label, fn in (
            (tr("Move Up"), lambda: self._move_order(-1)),
            (tr("Move Down"), lambda: self._move_order(1)),
            (tr("Move Top"), lambda: self._move_order_edge(True)),
            (tr("Move Bottom"), lambda: self._move_order_edge(False)),
            (tr("Install Archive..."), self._install_local_archives_dialog),
            (tr("Reinstall Mod..."), self._reinstall_selected_ba2_mod),
            (tr("Link to Nexus..."), self._link_selected_ba2_mod),
            (tr("Open on Nexus"), self._open_selected_ba2_on_nexus),
            (tr("Add BA2..."), self._add_ba2_dialog),
            (tr("Add Unlisted"), self._add_unlisted_ba2s),
            (tr("Save Load Order..."), self._save_load_order_snapshot_dialog),
            (tr("Restore Load Order..."), self._restore_load_order_dialog),
            (tr("Diff / Merge Files..."), self._open_file_diff_dialog),
            (tr("Remove Selected"), self._remove_selected_order),
            (tr("Clean Missing"), self._clean_missing_ba2s),
            (tr("Strip Vanilla"), self._strip_vanilla_ba2s),
            (tr("Reload"), self._refresh_load_order),
            (tr("Open INI"), lambda: self._open_path(Path(self.cfg.ini_path))),
        ):
            b = QPushButton(label)
            if label == tr("Save Load Order..."):
                b.setObjectName("btnAccent")
            b.clicked.connect(fn)
            btns.addWidget(b)
        self.btn_ro_toggle = QPushButton(tr("Lock INI (RO)"))
        self.btn_ro_toggle.clicked.connect(self._toggle_ini_ro)
        btns.addWidget(self.btn_ro_toggle)
        btns.addStretch(1)
        btns_scroll = _make_scroll(btns_wrap)
        btns_scroll.setFixedWidth(max(180, btns_wrap.sizeHint().width() + 14))
        body.addWidget(btns_scroll)
        t_lay.addLayout(body, 1)
        self.order_splitter.addWidget(top_pane)

        # ── Bottom Pane: xScal Framework & Plugins ──────────────────────────
        bot_pane = QWidget()
        b_lay = QVBoxLayout(bot_pane)
        b_lay.setContentsMargins(0, 6, 0, 0)
        b_lay.setSpacing(6)

        xbar = QFrame()
        xbar.setObjectName("xscalStatusBar")
        xl = QHBoxLayout(xbar)
        xl.setContentsMargins(10, 6, 10, 6)
        xl.setSpacing(8)
        xl_title = QLabel(tr("xScal plugins"))
        xl_title.setObjectName("easyModTitle")
        xl.addWidget(xl_title)
        self.lbl_xscal_status = QLabel(tr("Checking xScal..."))
        self.lbl_xscal_status.setWordWrap(False)
        xl.addWidget(self.lbl_xscal_status, 1)
        self.btn_get_xscal = QPushButton(tr("Install xScal"))
        self.btn_get_xscal.setObjectName("btnAccent")
        self.btn_get_xscal.clicked.connect(lambda: self._run_batch_download([4183], None))
        xl.addWidget(self.btn_get_xscal)
        self.btn_fix_misplaced_xscal = QPushButton(tr("Fix Misplaced DLLs"))
        self.btn_fix_misplaced_xscal.setObjectName("btnAccent")
        self.btn_fix_misplaced_xscal.setVisible(False)
        self.btn_fix_misplaced_xscal.clicked.connect(self._fix_misplaced_xscal_dlls)
        xl.addWidget(self.btn_fix_misplaced_xscal)
        b_lay.addWidget(xbar)
        xacts = _FlowLayout()
        b_xinst = QPushButton(tr("Install..."))
        b_xinst.clicked.connect(self._install_local_archives_dialog)
        xacts.addWidget(b_xinst)
        b_xre = QPushButton(tr("Reinstall..."))
        b_xre.clicked.connect(self._reinstall_selected_xscal_plugin)
        xacts.addWidget(b_xre)
        b_xlink = QPushButton(tr("Link / Nexus"))
        b_xlink.setToolTip(tr("Open linked Nexus page or pick a Nexus mod for the selected xScal plugin"))
        b_xlink.clicked.connect(self._open_selected_xscal_on_nexus)
        xacts.addWidget(b_xlink)
        b_xon = QPushButton(tr("Enable All"))
        b_xon.clicked.connect(lambda: self._set_all_xscal_plugins(True))
        xacts.addWidget(b_xon)
        b_xoff = QPushButton(tr("Disable All"))
        b_xoff.clicked.connect(lambda: self._set_all_xscal_plugins(False))
        xacts.addWidget(b_xoff)
        b_xdir = QPushButton(tr("Open Folder"))
        b_xdir.clicked.connect(self._open_xscal_plugins_folder)
        xacts.addWidget(b_xdir)
        b_xref = QPushButton(tr("Refresh"))
        b_xref.clicked.connect(self._refresh_xscal_panel)
        xacts.addWidget(b_xref)
        b_lay.addLayout(xacts)

        self.xscal_tree = QTreeWidget()
        self.xscal_tree.setColumnCount(7)
        self.xscal_tree.setHeaderLabels([tr("Enabled"), tr("Plugin (.dll)"), tr("Status"), tr("Signature"), tr("Configs"), tr("Size"), tr("Nexus Mod")])
        self.xscal_tree.setFont(mono_font(9))
        self._install_multi_check_tree(
            self.xscal_tree,
            self._sync_xscal_checks_from_tree,
            resize_check_col=True,
            stretch_cols=(1, 4),
        )
        self.xscal_tree.itemChanged.connect(self._on_xscal_item_changed)
        b_lay.addWidget(self.xscal_tree, 1)
        self.order_splitter.addWidget(bot_pane)
        self.order_splitter.setStretchFactor(0, 3)
        self.order_splitter.setStretchFactor(1, 1)
        self.order_splitter.setSizes([400, 200])
        lay.addWidget(self.order_splitter, 1)

        # Big indicative Save Bar
        save_bar = QFrame()
        save_bar.setObjectName("saveBar")
        s_lay = QHBoxLayout(save_bar)
        s_lay.setContentsMargins(14, 10, 14, 10)
        self.order_target_pill = QLabel("Fallout76Custom.ini")
        self.order_target_pill.setObjectName("pillAccent")
        s_lay.addWidget(self.order_target_pill)
        self.order_dirty_lbl = QLabel(tr("Saved"))
        s_lay.addWidget(self.order_dirty_lbl, 1)
        self.btn_big_save_order = QPushButton(tr("Save to Fallout76Custom.ini"))
        self.btn_big_save_order.setObjectName("btnBigSave")
        self.btn_big_save_order.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_big_save_order.clicked.connect(self._save_load_order)
        s_lay.addWidget(self.btn_big_save_order)
        lay.addWidget(save_bar)

        self._views["ini"] = page
        self.stack.addWidget(page)

    def _refresh_load_order(self) -> None:
        self._load_order = read_archive_list(Path(self.cfg.ini_path))
        self._forget_installed_mod_updates()
        self._render_load_order_list()
        self._refresh_xscal_panel()
        self._refresh_broken_mods_badge()
        self._set_order_dirty(False)
        ro = is_file_readonly(Path(self.cfg.ini_path))
        self.btn_ro_toggle.setText(tr("Unlock INI (RO)") if ro else tr("Lock INI (RO)"))

    def _resolve_row_nexus_info(
        self,
        target_name: str,
        file_size: int,
        target_kind: str,
        records: list[InstalledModRecord],
        data_dir: Path,
    ) -> tuple[int, str, str, str]:
        """Return (mod_id, display_text, tooltip, state) for My Mods / xScal Nexus Mod column."""
        rec = find_mod_record_for_target(records, target_name, data_dir if data_dir.is_dir() else None)
        if rec is not None and rec.nexus_mod_id > 0:
            short = rec.display_name if len(rec.display_name) <= 28 else rec.display_name[:25].rstrip() + "…"
            upd = self._mod_update_for(rec.nexus_mod_id)
            if upd is not None:
                return (
                    rec.nexus_mod_id,
                    f"↑ {short} (#{rec.nexus_mod_id})",
                    tr("Newer version on Nexus Mods: {version}", version=upd.newest.version or upd.newest.name),
                    "matched",
                )
            return (
                rec.nexus_mod_id,
                f"✓ {short} (#{rec.nexus_mod_id})",
                tr("Linked: {display_name} (Nexus #{nexus_mod_id})\nhttps://www.nexusmods.com/{value}/mods/{nexus_mod_id}", display_name=rec.display_name, nexus_mod_id=rec.nexus_mod_id, value=rec.game_domain or 'fallout76'),
                "linked",
            )
        cands = get_embedded_mod_db().match_file(target_name, file_size, target_kind)
        if cands:
            top = cands[0]
            short = top.name if len(top.name) <= 28 else top.name[:25].rstrip() + "…"
            return (
                top.mod_id,
                f"⚡ {short} (#{top.mod_id})",
                tr(
                    "Auto-matched ({match_kind}, {confidence}%): {name} by {author}\n"
                    "Click 'Identify & link mods...' to save link into mod_registry.json.",
                    match_kind=tr(top.match_kind), confidence=top.confidence, name=top.name, author=top.author,
                ),
                "matched",
            )
        return (0, tr("— Unlinked"), tr("No Nexus match in embedded DB. Use 'Identify & link mods...' or 'Link to Nexus...'."), "unlinked")

    def _render_load_order_list(self) -> None:
        if not hasattr(self, "order_tree"):
            return
        flt = self.order_filter.text().strip().lower()
        state_flt = self.order_state_filter.currentText() if hasattr(self, "order_state_filter") else "All"
        data_dir = Path(self.cfg.game_data_dir)
        disk_sizes: dict[str, int] = {}
        if data_dir.is_dir():
            for p in list_ba2_files(data_dir):
                try:
                    disk_sizes[p.name.lower()] = p.stat().st_size
                except OSError:
                    disk_sizes[p.name.lower()] = 0
        has_disk_ba2s = bool(disk_sizes)
        sc = status_colors(self.pal)
        records = load_mod_registry()
        enabled_cnt = 0
        disabled_cnt = 0
        missing_cnt = 0

        prev = self._updating_checks
        self._updating_checks = True
        self.order_tree.blockSignals(True)
        try:
            self.order_tree.clear()
            for idx, entry in enumerate(self._load_order):
                base = strip_archive_prefix(entry)
                if not base:
                    continue
                is_dis = is_disabled_archive(entry)
                is_miss = has_disk_ba2s and base.lower() not in disk_sizes
                if is_dis:
                    disabled_cnt += 1
                else:
                    enabled_cnt += 1
                if is_miss:
                    missing_cnt += 1

                if state_flt == "Active Only" and is_dis:
                    continue
                if state_flt == "Disabled (*) Only" and not is_dis:
                    continue
                if state_flt == "Missing Only" and not is_miss:
                    continue
                if flt and flt not in entry.lower() and flt not in base.lower():
                    continue

                if is_miss:
                    st_txt = tr("✗ Missing")
                    st_col = sc["MISSING"]
                elif is_dis:
                    st_txt = tr("⊘ Disabled (*)")
                    st_col = sc["WARN"]
                else:
                    st_txt = tr("✓ Active")
                    st_col = sc["OK"]

                raw_sz = disk_sizes.get(base.lower(), 0)
                sz_str = _format_bytes(raw_sz) if base.lower() in disk_sizes else "—"
                nx_id, nx_txt, nx_tip, nx_state = self._resolve_row_nexus_info(base, raw_sz, "ba2", records, data_dir)
                it = QTreeWidgetItem(["", str(idx + 1), base, st_txt, entry, sz_str, nx_txt])
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(0, Qt.CheckState.Unchecked if is_dis else Qt.CheckState.Checked)
                it.setData(1, Qt.ItemDataRole.UserRole, idx)
                it.setData(2, Qt.ItemDataRole.UserRole, base)
                it.setData(6, Qt.ItemDataRole.UserRole, nx_id)
                it.setToolTip(6, nx_tip)
                it.setForeground(3, QColor(st_col))
                it.setForeground(
                    6,
                    QColor(sc["OK"] if nx_state == "linked" else (self.pal.accent if nx_state == "matched" else self.pal.fg_muted)),
                )
                if is_miss:
                    it.setForeground(2, QColor(sc["MISSING"]))
                    it.setToolTip(2, tr("Missing from Data/ directory!"))
                elif is_dis:
                    it.setForeground(2, QColor(self.pal.fg_muted))
                    it.setForeground(4, QColor(sc["WARN"]))
                    fnt = it.font(2)
                    fnt.setItalic(True)
                    it.setFont(2, fnt)
                self.order_tree.addTopLevelItem(it)
        finally:
            self.order_tree.blockSignals(False)
            self._updating_checks = prev

        if hasattr(self, "lbl_order_summary"):
            self.lbl_order_summary.setText(
                tr("{enabled_cnt} active, {disabled_cnt} off, {missing_cnt} missing", enabled_cnt=enabled_cnt, disabled_cnt=disabled_cnt, missing_cnt=missing_cnt)
            )
        self._update_mods_pill()
        self._refresh_primary_picks_bar()
        self._update_order_save_bar()

    def _on_order_item_changed(self, item: QTreeWidgetItem, col: int) -> None:
        if self._updating_checks or col != 0:
            return
        idx = item.data(1, Qt.ItemDataRole.UserRole)
        if idx is None or not (0 <= int(idx) < len(self._load_order)):
            return
        idx_i = int(idx)
        enabled = item.checkState(0) == Qt.CheckState.Checked
        updated = set_archive_enabled(self._load_order[idx_i], enabled)
        if updated != self._load_order[idx_i]:
            self._load_order[idx_i] = updated
            # Update row cells in-place (never clear QTreeWidget inside its own itemChanged slot!)
            base = strip_archive_prefix(updated)
            data_dir = Path(self.cfg.game_data_dir)
            present = {p.name.lower() for p in list_ba2_files(data_dir)} if data_dir.is_dir() else set()
            is_miss = bool(present and base.lower() not in present)
            sc = status_colors(self.pal)
            prev = self._updating_checks
            self._updating_checks = True
            self.order_tree.blockSignals(True)
            try:
                item.setText(4, updated)
                fnt = item.font(2)
                fnt.setItalic(not enabled and not is_miss)
                item.setFont(2, fnt)
                if is_miss:
                    item.setText(3, tr("✗ Missing"))
                    item.setForeground(3, QColor(sc["MISSING"]))
                    item.setForeground(2, QColor(sc["MISSING"]))
                    item.setForeground(4, QColor(self.pal.fg))
                elif not enabled:
                    item.setText(3, tr("⊘ Disabled (*)"))
                    item.setForeground(3, QColor(sc["WARN"]))
                    item.setForeground(2, QColor(self.pal.fg_muted))
                    item.setForeground(4, QColor(sc["WARN"]))
                else:
                    item.setText(3, tr("✓ Active"))
                    item.setForeground(3, QColor(sc["OK"]))
                    item.setForeground(2, QColor(self.pal.fg))
                    item.setForeground(4, QColor(self.pal.fg))
            finally:
                self.order_tree.blockSignals(False)
                self._updating_checks = prev
            en, dis, miss = count_load_order_states(self._load_order, data_dir)
            if hasattr(self, "lbl_order_summary"):
                self.lbl_order_summary.setText(tr("{en} active, {dis} off, {miss} missing", en=en, dis=dis, miss=miss))
            self._update_mods_pill()
            self._refresh_primary_picks_bar()
            self._set_order_dirty(True)

    def _sync_order_checks_from_tree(self) -> None:
        changed = False
        for i in range(self.order_tree.topLevelItemCount()):
            it = self.order_tree.topLevelItem(i)
            if not it:
                continue
            idx = it.data(1, Qt.ItemDataRole.UserRole)
            if idx is None or not (0 <= int(idx) < len(self._load_order)):
                continue
            idx_i = int(idx)
            enabled = it.checkState(0) == Qt.CheckState.Checked
            updated = set_archive_enabled(self._load_order[idx_i], enabled)
            if updated != self._load_order[idx_i]:
                self._load_order[idx_i] = updated
                changed = True
        if changed:
            self._render_load_order_list()
            self._set_order_dirty(True)

    def _toggle_selected_order_checks(self) -> None:
        sel = [it for it in self.order_tree.selectedItems() if not it.isHidden()]
        if not sel:
            return
        all_checked = all(it.checkState(0) == Qt.CheckState.Checked for it in sel)
        target_enabled = not all_checked
        changed = False
        for it in sel:
            idx = it.data(1, Qt.ItemDataRole.UserRole)
            if idx is None or not (0 <= int(idx) < len(self._load_order)):
                continue
            idx_i = int(idx)
            updated = set_archive_enabled(self._load_order[idx_i], target_enabled)
            if updated != self._load_order[idx_i]:
                self._load_order[idx_i] = updated
                changed = True
        if changed:
            self._render_load_order_list()
            self._set_order_dirty(True)

    def _current_xscal_plugin_states(self) -> dict[str, bool]:
        data_dir = Path(self.cfg.game_data_dir)
        if not data_dir.is_dir():
            return {}
        xst = detect_xscal_status(data_dir)
        return {p.name: p.enabled for p in xst.plugins}

    def _apply_xscal_plugin_states(self, states: dict[str, bool]) -> tuple[int, list[str]]:
        if not states:
            return 0, []
        data_dir = Path(self.cfg.game_data_dir)
        if not data_dir.is_dir():
            return 0, []
        wanted = {k.lower(): bool(v) for k, v in states.items()}
        xst = detect_xscal_status(data_dir)
        changed = 0
        errs: list[str] = []
        for plug in xst.plugins:
            target = wanted.get(plug.name.lower())
            if target is None or target == plug.enabled:
                continue
            try:
                toggle_xscal_plugin(plug.path, target)
                changed += 1
            except Exception as exc:
                errs.append(f"{plug.name}: {exc}")
        return changed, errs

    def _enable_all_mods(self) -> None:
        updated = toggle_all_archives(self._load_order, True)
        if updated != self._load_order:
            self._load_order = updated
            self._render_load_order_list()
            self._set_order_dirty(True)
            self._set_status(tr("Enabled all {count} mod archive(s). Click Save to write INI.", count=len(self._load_order)), "ok")

    def _disable_all_mods(self) -> None:
        if not self._load_order:
            self._set_status(tr("No mod archives in load order."), "warn")
            return
        any_enabled = any(not is_disabled_archive(x) for x in self._load_order)
        snap_note = ""
        if any_enabled:
            stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            snap_path = get_load_orders_dir() / f"auto_before_disable_all_{stamp}.json"
            try:
                save_load_order_snapshot(
                    snap_path,
                    self._load_order,
                    name=f"Auto backup before Disable All ({stamp})",
                    xscal_plugins=self._current_xscal_plugin_states(),
                )
                snap_note = tr(" (recovery snapshot saved: {name})", name=snap_path.name)
            except OSError as exc:
                emit("WARN", f"Could not save auto-snapshot before Disable All: {exc}")
        self._load_order = toggle_all_archives(self._load_order, False)
        self._render_load_order_list()
        self._set_order_dirty(True)
        self._set_status(tr("Disabled all {count} mod(s) with '*' prefix{snap_note}. Click Save to apply.", count=len(self._load_order), snap_note=snap_note), "warn")

    def _refresh_xscal_panel(self) -> None:
        if not hasattr(self, "xscal_tree"):
            return
        data_dir = Path(self.cfg.game_data_dir)
        sc = status_colors(self.pal)
        if not data_dir.is_dir():
            self._xscal_status = None
            self.lbl_xscal_status.setText(tr("Set your Fallout 76 Data folder in Setup to detect xScal plugins."))
            self.btn_get_xscal.setVisible(True)
            self.btn_fix_misplaced_xscal.setVisible(False)
            self.xscal_tree.clear()
            self._refresh_primary_picks_bar()
            self._refresh_broken_mods_badge()
            return

        xst = detect_xscal_status(data_dir)
        self._xscal_status = xst
        on_cnt = sum(1 for p in xst.plugins if p.enabled)
        addr_txt = tr("{count} AddressLib", count=len(xst.address_library_files)) if xst.address_library_files else tr("No AddressLib")
        if xst.core_installed:
            status_txt = tr("Core Detected (dxgi.dll). {addr_txt}. {on_cnt} of {count} plugins enabled", addr_txt=addr_txt, on_cnt=on_cnt, count=len(xst.plugins))
            self.lbl_xscal_status.setStyleSheet(f"color: {sc['OK']}; font-weight: 700;")
        else:
            status_txt = tr("Core Not Found (dxgi.dll missing). {count} plugins in Data/XSCAL/Plugins/", count=len(xst.plugins))
            self.lbl_xscal_status.setStyleSheet(f"color: {sc['WARN']}; font-weight: 700;")
        if xst.misplaced_dlls:
            status_txt += tr(". {count} DLLs in the wrong folder", count=len(xst.misplaced_dlls))
        self.lbl_xscal_status.setText(status_txt)
        self.btn_get_xscal.setVisible(not xst.core_installed)
        self.btn_fix_misplaced_xscal.setVisible(bool(xst.misplaced_dlls))
        self.btn_fix_misplaced_xscal.setText(tr("Fix {count} Misplaced DLL(s)", count=len(xst.misplaced_dlls)))

        records = load_mod_registry()
        prev = self._updating_checks
        self._updating_checks = True
        self.xscal_tree.blockSignals(True)
        try:
            self.xscal_tree.clear()
            for plug in xst.plugins:
                st_txt = tr("✓ Enabled") if plug.enabled else tr("⊘ Disabled")
                sig_txt = tr("✓ .sig") if plug.has_sig else "—"
                cfg_txt = ", ".join(plug.config_files) if plug.config_files else "—"
                nx_id, nx_txt, nx_tip, nx_state = self._resolve_row_nexus_info(
                    plug.rel_path, plug.size_bytes, "xscal", records, data_dir
                )
                it = QTreeWidgetItem(["", plug.rel_path, st_txt, sig_txt, cfg_txt, _format_bytes(plug.size_bytes), nx_txt])
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(0, Qt.CheckState.Checked if plug.enabled else Qt.CheckState.Unchecked)
                it.setData(1, Qt.ItemDataRole.UserRole, str(plug.path))
                it.setData(6, Qt.ItemDataRole.UserRole, nx_id)
                it.setToolTip(6, nx_tip)
                it.setForeground(2, QColor(sc["OK"] if plug.enabled else sc["WARN"]))
                it.setForeground(
                    6,
                    QColor(sc["OK"] if nx_state == "linked" else (self.pal.accent if nx_state == "matched" else self.pal.fg_muted)),
                )
                if not plug.enabled:
                    it.setForeground(1, QColor(self.pal.fg_muted))
                    fnt = it.font(1)
                    fnt.setItalic(True)
                    it.setFont(1, fnt)
                self.xscal_tree.addTopLevelItem(it)
        finally:
            self.xscal_tree.blockSignals(False)
            self._updating_checks = prev
        self._refresh_primary_picks_bar()
        self._refresh_broken_mods_badge()

    def _on_xscal_item_changed(self, item: QTreeWidgetItem, col: int) -> None:
        if self._updating_checks or col != 0:
            return
        raw_path = item.data(1, Qt.ItemDataRole.UserRole)
        if not raw_path:
            return
        enabled = item.checkState(0) == Qt.CheckState.Checked
        sc = status_colors(self.pal)
        prev = self._updating_checks
        self._updating_checks = True
        self.xscal_tree.blockSignals(True)
        try:
            new_path = toggle_xscal_plugin(Path(str(raw_path)), enabled)
            item.setData(1, Qt.ItemDataRole.UserRole, str(new_path))
            item.setText(2, tr("✓ Enabled") if enabled else tr("⊘ Disabled"))
            item.setForeground(2, QColor(sc["OK"] if enabled else sc["WARN"]))
            item.setForeground(1, QColor(self.pal.fg if enabled else self.pal.fg_muted))
            fnt = item.font(1)
            fnt.setItalic(not enabled)
            item.setFont(1, fnt)
            self._set_status(tr("xScal plugin enabled: {value}", value=item.text(1)) if enabled else tr("xScal plugin disabled: {value}", value=item.text(1)), "ok")
        except Exception as exc:
            emit_exception(f"xScal toggle failed for {raw_path}", exc)
            item.setCheckState(0, Qt.CheckState.Unchecked if enabled else Qt.CheckState.Checked)
            QMessageBox.warning(self, tr("xScal Toggle Failed"), str(exc))
        finally:
            self.xscal_tree.blockSignals(False)
            self._updating_checks = prev
        data_dir = Path(self.cfg.game_data_dir)
        if data_dir.is_dir():
            xst = detect_xscal_status(data_dir)
            self._xscal_status = xst
            on_cnt = sum(1 for p in xst.plugins if p.enabled)
            addr_txt = tr("{count} AddressLib", count=len(xst.address_library_files)) if xst.address_library_files else tr("No AddressLib")
            if xst.core_installed:
                status_txt = tr("Core Detected (dxgi.dll). {addr_txt}. {on_cnt} of {count} plugins enabled", addr_txt=addr_txt, on_cnt=on_cnt, count=len(xst.plugins))
                self.lbl_xscal_status.setStyleSheet(f"color: {sc['OK']}; font-weight: 700;")
            else:
                status_txt = tr("Core Not Found (dxgi.dll missing). {count} plugins in Data/XSCAL/Plugins/", count=len(xst.plugins))
                self.lbl_xscal_status.setStyleSheet(f"color: {sc['WARN']}; font-weight: 700;")
            if xst.misplaced_dlls:
                status_txt += tr(". {count} DLLs in the wrong folder", count=len(xst.misplaced_dlls))
            self.lbl_xscal_status.setText(status_txt)
        self._refresh_primary_picks_bar()
        self._refresh_home_cards()

    def _sync_xscal_checks_from_tree(self) -> None:
        if not self._game_closed():
            return
        errors: list[str] = []
        for i in range(self.xscal_tree.topLevelItemCount()):
            it = self.xscal_tree.topLevelItem(i)
            if not it:
                continue
            raw_path = it.data(1, Qt.ItemDataRole.UserRole)
            if not raw_path:
                continue
            want = it.checkState(0) == Qt.CheckState.Checked
            try:
                toggle_xscal_plugin(Path(str(raw_path)), want)
            except Exception as exc:
                errors.append(f"{it.text(1)}: {exc}")
        if errors:
            QMessageBox.warning(self, tr("xScal Toggle Errors"), "\n".join(errors[:8]))
        self._refresh_xscal_panel()
        self._refresh_home_cards()

    def _set_all_xscal_plugins(self, enabled: bool) -> None:
        if not self._game_closed():
            return
        data_dir = Path(self.cfg.game_data_dir)
        if not data_dir.is_dir():
            return
        xst = detect_xscal_status(data_dir)
        changed = 0
        errors: list[str] = []
        for plug in xst.plugins:
            if plug.enabled == enabled:
                continue
            try:
                toggle_xscal_plugin(plug.path, enabled)
                changed += 1
            except Exception as exc:
                errors.append(f"{plug.name}: {exc}")
        if errors:
            QMessageBox.warning(self, tr("xScal Toggle Errors"), "\n".join(errors[:8]))
        self._refresh_xscal_panel()
        self._refresh_home_cards()
        self._set_status(tr("Enabled {changed} xScal plugin(s).", changed=changed) if enabled else tr("Disabled {changed} xScal plugin(s).", changed=changed), "ok")

    def _fix_misplaced_xscal_dlls(self) -> None:
        if not self._game_closed():
            return
        data_dir = Path(self.cfg.game_data_dir)
        if not data_dir.is_dir():
            return
        try:
            moved = relocate_misplaced_xscal_dlls(data_dir)
        except Exception as exc:
            emit_exception("Relocating misplaced xScal DLLs failed", exc)
            QMessageBox.critical(self, tr("Relocate Failed"), str(exc))
            return
        self._refresh_xscal_panel()
        self._refresh_backups_view()
        if moved:
            QMessageBox.information(
                self,
                tr("xScal Plugins Relocated"),
                tr("Moved {count} file(s) into Data/XSCAL/Plugins/:\n", count=len(moved)) + ", ".join(moved[:12]),
            )

    def _open_xscal_plugins_folder(self) -> None:
        data_dir = Path(self.cfg.game_data_dir)
        if not data_dir.is_dir():
            QMessageBox.warning(self, tr("Game Data Missing"), tr("Configure your Fallout 76 Data folder in Setup first."))
            return
        _, plugins_dir, _ = resolve_xscal_dirs(data_dir)
        plugins_dir.mkdir(parents=True, exist_ok=True)
        self._open_path(plugins_dir)

    def _set_order_dirty(self, dirty: bool) -> None:
        self._order_dirty = dirty
        self._update_order_save_bar()

    def _update_order_save_bar(self) -> None:
        if not hasattr(self, "btn_big_save_order"):
            return
        ini_name = Path(self.cfg.ini_path).name
        ro_tag = " (read-only)" if is_file_readonly(Path(self.cfg.ini_path)) else ""
        enabled_cnt, disabled_cnt, _miss = count_load_order_states(self._load_order)
        self.order_target_pill.setText(f"{ini_name}{ro_tag}")
        sc = status_colors(self.pal)
        if self._order_dirty:
            self.order_dirty_lbl.setText(
                tr("Unsaved changes: {enabled_cnt} active, {disabled_cnt} off. A backup is made when you save.", enabled_cnt=enabled_cnt, disabled_cnt=disabled_cnt)
            )
            self.order_dirty_lbl.setStyleSheet(f"color: {sc['WARN']}; font-weight: 700;")
            self.btn_big_save_order.setText(tr("Save {count} BA2s to {ini_name}", count=len(self._load_order), ini_name=ini_name))
            self.btn_big_save_order.setObjectName("btnBigSaveDirty")
        else:
            self.order_dirty_lbl.setText(
                tr("Saved: {enabled_cnt} active, {disabled_cnt} off", enabled_cnt=enabled_cnt, disabled_cnt=disabled_cnt)
            )
            self.order_dirty_lbl.setStyleSheet(f"color: {sc['OK']}; font-weight: 600;")
            self.btn_big_save_order.setText(tr("Save to {ini_name}", ini_name=ini_name))
            self.btn_big_save_order.setObjectName("btnBigSave")
        self.btn_big_save_order.style().unpolish(self.btn_big_save_order)
        self.btn_big_save_order.style().polish(self.btn_big_save_order)

    def _move_order(self, delta: int) -> None:
        if self.order_filter.text().strip() or (
            hasattr(self, "order_state_filter") and self.order_state_filter.currentText() != "All"
        ):
            self._set_status(tr("Clear filters before reordering mods."), "warn")
            return
        cur = self.order_tree.currentItem()
        if not cur:
            return
        row = self.order_tree.indexOfTopLevelItem(cur)
        nxt = row + delta
        if 0 <= nxt < len(self._load_order):
            self._load_order[row], self._load_order[nxt] = self._load_order[nxt], self._load_order[row]
            self._render_load_order_list()
            target_it = self.order_tree.topLevelItem(nxt)
            if target_it:
                self.order_tree.setCurrentItem(target_it)
                target_it.setSelected(True)
            self._set_order_dirty(True)

    def _move_order_edge(self, to_top: bool) -> None:
        if self.order_filter.text().strip() or (
            hasattr(self, "order_state_filter") and self.order_state_filter.currentText() != "All"
        ):
            self._set_status(tr("Clear filters before reordering mods."), "warn")
            return
        cur = self.order_tree.currentItem()
        if not cur:
            return
        row = self.order_tree.indexOfTopLevelItem(cur)
        if not (0 <= row < len(self._load_order)):
            return
        item = self._load_order.pop(row)
        dst = 0 if to_top else len(self._load_order)
        self._load_order.insert(dst, item)
        self._render_load_order_list()
        target_it = self.order_tree.topLevelItem(dst)
        if target_it:
            self.order_tree.setCurrentItem(target_it)
            target_it.setSelected(True)
        self._set_order_dirty(True)

    def _save_load_order_snapshot_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Save Load Order Snapshot"))
        dlg.resize(480, 210)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(10)

        enabled_cnt, disabled_cnt, _miss = count_load_order_states(self._load_order)
        xstates = self._current_xscal_plugin_states()
        info = QLabel(
            tr(
                "Saving <b>{count}</b> mod archive(s) "
                "({enabled_cnt} active, {disabled_cnt} disabled with '*') "
                "and <b>{count2}</b> xScal plugin state(s).",
                count=len(self._load_order), enabled_cnt=enabled_cnt, disabled_cnt=disabled_cnt, count2=len(xstates),
            )
        )
        info.setWordWrap(True)
        lay.addWidget(info)

        form = QFormLayout()
        default_name = f"LoadOrder {_dt.datetime.now().strftime('%Y-%m-%d %H:%M')}"
        name_edit = QLineEdit(default_name)
        form.addRow(tr("Snapshot Name:"), name_edit)
        lay.addLayout(form)

        brow = QHBoxLayout()
        b_export = QPushButton(tr("Export to File..."))
        brow.addWidget(b_export)
        brow.addStretch(1)
        b_cancel = QPushButton(tr("Cancel"))
        b_cancel.clicked.connect(dlg.reject)
        brow.addWidget(b_cancel)
        b_save = QPushButton(tr("Save Snapshot"))
        b_save.setObjectName("btnAccent")
        brow.addWidget(b_save)
        lay.addLayout(brow)

        def _do_save() -> None:
            raw_name = name_edit.text().strip() or default_name
            slug = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_name).strip("_") or "snapshot"
            stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            dst = get_load_orders_dir() / f"{slug}_{stamp}.json"
            try:
                save_load_order_snapshot(dst, self._load_order, name=raw_name, xscal_plugins=xstates)
            except Exception as exc:
                QMessageBox.critical(dlg, tr("Save Snapshot Failed"), str(exc))
                return
            self._set_status(tr("Saved load order snapshot '{raw_name}' ({name}).", raw_name=raw_name, name=dst.name), "ok")
            dlg.accept()

        def _do_export() -> None:
            raw_name = name_edit.text().strip() or default_name
            out_str, _ = QFileDialog.getSaveFileName(
                dlg,
                tr("Export Load Order"),
                str(Path(self.cfg.downloads_dir) / "load_order.json"),
                tr("JSON Snapshot (*.json);;Text List (*.txt)"),
            )
            if not out_str:
                return
            out_p = Path(out_str)
            try:
                if out_p.suffix.lower() == ".txt":
                    out_p.parent.mkdir(parents=True, exist_ok=True)
                    out_p.write_text("\n".join(self._load_order) + "\n", encoding="utf-8")
                else:
                    save_load_order_snapshot(out_p, self._load_order, name=raw_name, xscal_plugins=xstates)
            except Exception as exc:
                QMessageBox.critical(dlg, tr("Export Failed"), str(exc))
                return
            self._set_status(tr("Exported load order to {name}.", name=out_p.name), "ok")
            dlg.accept()

        b_save.clicked.connect(_do_save)
        b_export.clicked.connect(_do_export)
        dlg.exec()

    def _restore_load_order_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Restore Load Order Snapshot"))
        dlg.resize(780, 480)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)

        head = QLabel(tr("Pick a saved snapshot or INI backup below (or import a .json / .txt / .ini file):"))
        head.setWordWrap(True)
        lay.addWidget(head)

        tree = QTreeWidget()
        tree.setHeaderLabels([tr("Name"), tr("Type"), tr("Date"), tr("Active / Disabled"), tr("xScal Plugins")])
        tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(tree, 1)

        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        preview.setMaximumHeight(130)
        preview.setFont(mono_font(9))
        lay.addWidget(preview)

        records: list[tuple[Path, dict[str, object], str]] = []

        def _reload_list() -> None:
            records.clear()
            tree.clear()
            for p, data in list_load_order_snapshots(get_load_orders_dir()):
                records.append((p, data, tr("Snapshot")))
            ini_dir = Path(self.cfg.ini_path).parent
            ini_name = Path(self.cfg.ini_path).name
            if ini_dir.is_dir():
                for bp in sorted(ini_dir.glob(f"{ini_name}.*.bak"), key=lambda x: x.stat().st_mtime, reverse=True)[:15]:
                    try:
                        data = load_load_order_snapshot(bp)
                        records.append((bp, data, tr("INI Backup")))
                    except Exception:
                        continue
            for p, data, kind in records:
                entries = list(data.get("entries", []))  # type: ignore[arg-type]
                en, dis, _m = count_load_order_states(entries)
                plugs = dict(data.get("xscal_plugins", {}))  # type: ignore[arg-type]
                it = QTreeWidgetItem([
                    str(data.get("name") or p.stem),
                    kind,
                    str(data.get("created_at") or ""),
                    tr("{en} active / {dis} off", en=en, dis=dis),
                    str(len(plugs)) if plugs else "—",
                ])
                it.setData(0, Qt.ItemDataRole.UserRole, (p, data, kind))
                tree.addTopLevelItem(it)
            preview.setPlainText("" if records else tr("No saved snapshots or INI backups found yet."))

        def _on_sel() -> None:
            sel = tree.selectedItems()
            if not sel:
                return
            _p, data, _k = sel[0].data(0, Qt.ItemDataRole.UserRole)
            entries = list(data.get("entries", []))
            preview.setPlainText(",".join(entries) if entries else tr("(empty load order)"))

        tree.itemSelectionChanged.connect(_on_sel)
        _reload_list()

        def _apply_snapshot_data(data: dict[str, object], label: str) -> None:
            if not self._game_closed():
                return
            entries = list(data.get("entries", []))  # type: ignore[arg-type]
            plugs = dict(data.get("xscal_plugins", {}))  # type: ignore[arg-type]
            self._load_order = entries
            self._render_load_order_list()
            p_changed, p_errs = self._apply_xscal_plugin_states(plugs)
            self._refresh_xscal_panel()
            self._set_order_dirty(True)
            extra = tr(" • updated {p_changed} xScal plugin(s)", p_changed=p_changed) if p_changed else ""
            self._set_status(tr("Restored '{label}' ({count} entries){extra}. Click Save to write INI.", label=label, count=len(entries), extra=extra), "ok")
            if p_errs:
                QMessageBox.warning(dlg, tr("xScal Restore Warnings"), "\n".join(p_errs[:8]))
            dlg.accept()

        brow = QHBoxLayout()
        b_imp = QPushButton(tr("Import File..."))
        b_del = QPushButton(tr("Delete Snapshot"))
        b_imp.clicked.connect(lambda: _do_import())
        b_del.clicked.connect(lambda: _do_delete())
        brow.addWidget(b_imp)
        brow.addWidget(b_del)
        brow.addStretch(1)
        b_cancel = QPushButton(tr("Cancel"))
        b_cancel.clicked.connect(dlg.reject)
        brow.addWidget(b_cancel)
        b_restore = QPushButton(tr("Restore Selected"))
        b_restore.setObjectName("btnAccent")
        brow.addWidget(b_restore)
        lay.addLayout(brow)

        def _do_import() -> None:
            f, _ = QFileDialog.getOpenFileName(
                dlg,
                tr("Import Load Order"),
                str(get_load_orders_dir()),
                tr("Load Orders (*.json *.txt *.ini *.bak);;All Files (*)"),
            )
            if not f:
                return
            try:
                data = load_load_order_snapshot(Path(f))
            except Exception as exc:
                QMessageBox.critical(dlg, tr("Import Failed"), str(exc))
                return
            _apply_snapshot_data(data, Path(f).name)

        def _do_delete() -> None:
            sel = tree.selectedItems()
            if not sel:
                return
            p, data, kind = sel[0].data(0, Qt.ItemDataRole.UserRole)
            if kind != "Snapshot":
                QMessageBox.information(dlg, tr("Protected Backup"), tr("INI .bak files are managed in Settings → Backups."))
                return
            if QMessageBox.question(dlg, tr("Delete Snapshot?"), tr("Delete '{name}'?", name=data.get('name'))) == QMessageBox.StandardButton.Yes:
                try:
                    Path(p).unlink()
                except OSError as exc:
                    QMessageBox.warning(dlg, tr("Delete Failed"), str(exc))
                _reload_list()

        def _do_restore() -> None:
            sel = tree.selectedItems()
            if not sel:
                QMessageBox.information(dlg, tr("Select Snapshot"), tr("Choose a snapshot or INI backup to restore."))
                return
            _p, data, _k = sel[0].data(0, Qt.ItemDataRole.UserRole)
            _apply_snapshot_data(data, str(data.get("name") or Path(_p).name))

        b_restore.clicked.connect(_do_restore)
        dlg.exec()

    def _add_ba2_dialog(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, tr("Add BA2"), self.cfg.game_data_dir, tr("Bethesda BA2 (*.ba2)"))
        low = {strip_archive_prefix(x).lower() for x in self._load_order}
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
        if not self._game_closed():
            return
        data_dir = Path(self.cfg.game_data_dir)
        if not data_dir.is_dir():
            QMessageBox.warning(self, tr("Game Data Missing"), tr("Configure your Fallout 76 Data folder in Setup first."))
            return
        files, _ = QFileDialog.getOpenFileNames(
            self,
            tr("Install Mod Archive(s)"),
            self.cfg.downloads_dir,
            tr("Mod Archives (*.zip *.7z *.rar *.ba2);;All Files (*)"),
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
                try:
                    record_mod_install(
                        data_dir,
                        ir,
                        display_name=arch.stem,
                        archive_name=arch.name,
                        archive_path=arch,
                        archive_kept=True,
                        game_domain=self.cfg.game_domain,
                    )
                except Exception as rec_exc:
                    emit("WARN", f"Could not record install metadata for {arch.name}: {rec_exc}")
                installed_ba2s.extend(ir.installed_ba2s)
                installed_extra.extend(
                    ir.installed_strings + ir.installed_dlls + ir.installed_xscal_plugins + ir.installed_configs + ir.installed_data_files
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
                merged = merge_installed_archives(cur, installed_ba2s)
                write_archive_list(ini_path, merged, make_backup=True)
            except Exception as exc:
                errors.append(tr("Failed updating Custom INI ({name}): {exc}", name=ini_path.name, exc=exc))

        if installed_ba2s or installed_extra or backed_up or kept_cfgs:
            self._refresh_load_order()
            self._refresh_ba2_list()
            self._refresh_backups_view()

        lines: list[str] = []
        if installed_ba2s:
            lines.append(tr("Installed & enabled BA2s: {installed_ba2s}", installed_ba2s=', '.join(installed_ba2s[:12])))
        if installed_extra:
            lines.append(tr("Installed folders/files: {installed_extra}", installed_extra=', '.join(installed_extra[:12])) + (tr(" (+{value} more)", value=len(installed_extra) - 12) if len(installed_extra) > 12 else ""))
        if kept_cfgs:
            lines.append(tr("Kept existing config(s): {kept_cfgs}", kept_cfgs=', '.join(kept_cfgs[:8])))
        if sidecars:
            lines.append(tr("Saved incoming config copy as: {sidecars}", sidecars=', '.join(sidecars[:8])))
        if backed_up:
            st_lbl = f" ({', '.join(backup_stamps[:3])})" if backup_stamps else ""
            lines.append(tr("Backed up {count} existing file(s) to _OwlManager76_Backups/{st_lbl}.", count=len(backed_up), st_lbl=st_lbl))
        if errors:
            lines.append(tr("Errors:\n") + "\n".join(errors[:8]))
        if lines:
            QMessageBox.information(self, tr("Archive Install Complete"), "\n".join(lines))

    def _add_unlisted_ba2s(self) -> None:
        unlisted = find_unlisted_archives(Path(self.cfg.game_data_dir), self._load_order)
        if not unlisted:
            QMessageBox.information(self, tr("All Listed"), tr("No unlisted non-vanilla .ba2 files in Data/."))
            return
        self._load_order.extend(unlisted)
        self._render_load_order_list()
        self._set_order_dirty(True)

    def _remove_selected_order(self) -> None:
        sel_idx = {
            int(it.data(1, Qt.ItemDataRole.UserRole))
            for it in self.order_tree.selectedItems()
            if it.data(1, Qt.ItemDataRole.UserRole) is not None
        }
        if not sel_idx:
            return
        self._load_order = [x for i, x in enumerate(self._load_order) if i not in sel_idx]
        self._render_load_order_list()
        self._set_order_dirty(True)

    def _clean_missing_ba2s(self) -> None:
        kept, removed = remove_missing_archives(Path(self.cfg.game_data_dir), self._load_order)
        if not removed:
            QMessageBox.information(self, tr("Clean"), tr("No missing entries."))
            return
        if QMessageBox.question(self, tr("Remove Missing?"), tr("Remove {count} missing BA2(s)?", count=len(removed))) == QMessageBox.StandardButton.Yes:
            self._load_order = kept
            self._render_load_order_list()
            self._set_order_dirty(True)

    def _strip_vanilla_ba2s(self) -> None:
        kept, removed = remove_game_archives(self._load_order)
        if not removed:
            QMessageBox.information(self, tr("Clean"), tr("No vanilla 'SeventySix - *' archives found."))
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
        self.btn_ro_toggle.setText(tr("Unlock INI (RO)") if new_ro else tr("Lock INI (RO)"))
        self._update_order_save_bar()
        self._refresh_target_ini_badges()

    def _save_load_order(self) -> None:
        if not self._game_closed():
            return
        p = Path(self.cfg.ini_path)
        try:
            bak = write_archive_list(p, self._load_order, make_backup=True)
        except Exception as exc:
            QMessageBox.critical(self, tr("Save Failed"), str(exc))
            return
        self._set_order_dirty(False)
        self._refresh_broken_mods_badge()
        emit("OK", f"Saved {len(self._load_order)} BA2s to {p.name}" + (f" (backup: {bak.name})" if bak else ""))
        self._refresh_home_cards()

    # ── Reinstall Mod, Copy Instance (Folder/Xbox) & Broken Mod Diagnostics ──

    def _reinstall_selected_ba2_mod(self) -> None:
        sel = self.order_tree.selectedItems()
        if not sel:
            QMessageBox.information(self, tr("Select Mod"), tr("Select a BA2 mod row in the Load Order list first."))
            return
        base = str(sel[0].data(2, Qt.ItemDataRole.UserRole) or sel[0].text(2)).strip()
        if base:
            self._open_reinstall_mod_dialog(base)

    def _reinstall_selected_xscal_plugin(self) -> None:
        sel = self.xscal_tree.selectedItems()
        if not sel:
            QMessageBox.information(self, tr("Select Plugin"), tr("Select an xScal plugin row first."))
            return
        rel = sel[0].text(1).strip()
        if rel:
            self._open_reinstall_mod_dialog(rel)

    def _open_reinstall_mod_dialog(self, target_name: str) -> None:
        data_dir = Path(self.cfg.game_data_dir)
        recs = load_mod_registry()
        rec = find_mod_record_for_target(recs, target_name, data_dir if data_dir.is_dir() else None)

        guess_mod_id = rec.nexus_mod_id if rec and rec.nexus_mod_id > 0 else 0
        db_match: ModMatchCandidate | None = None
        if not guess_mod_id:
            t_kind = "xscal" if target_name.lower().endswith((".dll", ".dll.disabled")) and "dxgi.dll" not in target_name.lower() else ("dll" if "dxgi.dll" in target_name.lower() else "ba2")
            p_guess = data_dir / strip_archive_prefix(target_name)
            f_sz = p_guess.stat().st_size if p_guess.is_file() else 0
            cands = get_embedded_mod_db().match_file(target_name, f_sz, t_kind)
            if cands:
                db_match = cands[0]
                guess_mod_id = db_match.mod_id

        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Reinstall Mod — {target_name}", target_name=target_name))
        dlg.resize(620, 320)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(10)

        meta_lines = [f"<b>{rec.display_name if rec else (db_match.name if db_match else target_name)}</b>"]
        if rec is not None:
            meta_lines.append(
                tr(
                    "Last installed: {installed_at} • {count} BA2, "
                    "{count2} xScal, {count3} config(s)",
                    installed_at=rec.installed_at, count=len(rec.ba2_files), count2=len(rec.xscal_plugins), count3=len(rec.expected_configs),
                )
            )
            if rec.archive_kept and rec.archive_path and Path(rec.archive_path).is_file():
                meta_lines.append(tr("Kept archive: <code>{archive_path}</code>", archive_path=rec.archive_path))
            else:
                meta_lines.append(tr("No kept local archive found — redownload from Nexus (default) or pick a local file."))
        elif db_match is not None:
            meta_lines.append(
                tr(
                    "Matched via embedded DB ({match_kind}, {confidence}%): "
                    "<b>#{mod_id}</b> by {value} — pre-filled below.",
                    match_kind=tr(db_match.match_kind), confidence=db_match.confidence, mod_id=db_match.mod_id, value=db_match.author or tr('unknown'),
                )
            )
        else:
            meta_lines.append(tr("Not tracked in mod_registry.json yet — enter Nexus Mod ID/URL or pick a local archive."))
        head = QLabel("<br>".join(meta_lines))
        head.setWordWrap(True)
        lay.addWidget(head)

        rb_nexus = QRadioButton(tr("Redownload fresh from Nexus Mods (default)"))
        rb_nexus.setChecked(True)
        lay.addWidget(rb_nexus)
        nexus_row = QHBoxLayout()
        nexus_row.setContentsMargins(22, 0, 0, 0)
        nexus_row.addWidget(QLabel(tr("Mod ID / URL:")))
        edit_mod = QLineEdit(str(guess_mod_id) if guess_mod_id else "")
        edit_mod.setPlaceholderText(tr("e.g. 3231 or https://www.nexusmods.com/fallout76/mods/3231"))
        nexus_row.addWidget(edit_mod, 1)
        lay.addLayout(nexus_row)
        chk_pick_files = QCheckBox(tr("Let me choose file(s) on Nexus (MAIN / OPTIONAL / UPDATE)"))
        chk_pick_files.setChecked(True)
        chk_pick_files.setContentsMargins(22, 0, 0, 0)
        lay.addWidget(chk_pick_files)

        rb_local = QRadioButton(tr("Reinstall from local archive (.zip / .7z / .rar / .ba2)"))
        lay.addWidget(rb_local)
        local_row = QHBoxLayout()
        local_row.setContentsMargins(22, 0, 0, 0)
        kept_path = rec.archive_path if (rec and rec.archive_kept and rec.archive_path and Path(rec.archive_path).is_file()) else ""
        edit_local = QLineEdit(kept_path)
        edit_local.setPlaceholderText(tr("Path to downloaded mod archive..."))
        local_row.addWidget(edit_local, 1)
        b_br = QPushButton(tr("Browse..."))
        b_br.clicked.connect(lambda: self._browse_edit(edit_local, True))
        local_row.addWidget(b_br)
        lay.addLayout(local_row)

        def _sync_radios() -> None:
            is_nx = rb_nexus.isChecked()
            edit_mod.setEnabled(is_nx)
            chk_pick_files.setEnabled(is_nx)
            edit_local.setEnabled(not is_nx)
            b_br.setEnabled(not is_nx)

        rb_nexus.toggled.connect(_sync_radios)
        _sync_radios()

        brow = QHBoxLayout()
        brow.addStretch(1)
        b_cancel = QPushButton(tr("Cancel"))
        b_cancel.clicked.connect(dlg.reject)
        brow.addWidget(b_cancel)
        b_go = QPushButton(tr("Reinstall"))
        b_go.setObjectName("btnAccent")
        brow.addWidget(b_go)
        lay.addLayout(brow)

        def _do_reinstall() -> None:
            if rb_nexus.isChecked():
                raw = edit_mod.text().strip()
                try:
                    game, mid = parse_mod_input(raw, self.cfg.game_domain)
                except ValueError as exc:
                    QMessageBox.warning(dlg, tr("Invalid Mod ID / URL"), str(exc))
                    return
                fids = None
                if not chk_pick_files.isChecked() and rec and rec.nexus_file_id > 0:
                    fids = [rec.nexus_file_id]
                dlg.accept()
                self._run_batch_download([mid], fids, game=game)
                return

            arch_raw = edit_local.text().strip()
            arch = Path(arch_raw)
            if not arch.is_file():
                QMessageBox.warning(dlg, tr("Archive Missing"), tr("Select a valid local mod archive file."))
                return
            if not data_dir.is_dir():
                QMessageBox.warning(dlg, tr("Game Data Missing"), tr("Configure your Fallout 76 Data folder in Setup first."))
                return
            if not self._game_closed():
                return
            dlg.accept()
            try:
                plan = inspect_mod_archive(arch, game_data_dir=data_dir)
                if plan.needs_choice or plan.existing_config_conflicts:
                    picked_pair = self._show_archive_choice_dialog(plan, data_dir)
                    if not picked_pair:
                        return
                    picked, cfg_policy = picked_pair
                    ir = install_mod_archive_detailed(arch, data_dir, selected_rel_paths=picked, config_policy=cfg_policy)
                else:
                    ir = install_mod_archive_detailed(arch, data_dir)
                if ir.installed_ba2s:
                    ini_p = Path(self.cfg.ini_path)
                    merged = merge_installed_archives(read_archive_list(ini_p), ir.installed_ba2s)
                    write_archive_list(ini_p, merged, make_backup=True)
                record_mod_install(
                    data_dir,
                    ir,
                    display_name=(rec.display_name if rec else arch.stem),
                    archive_name=arch.name,
                    archive_path=arch,
                    archive_kept=True,
                    nexus_mod_id=(rec.nexus_mod_id if rec else 0),
                    nexus_file_id=(rec.nexus_file_id if rec else 0),
                    game_domain=self.cfg.game_domain,
                )
                self._refresh_load_order()
                self._refresh_ba2_list()
                self._refresh_backups_view()
                QMessageBox.information(
                    self,
                    tr("Reinstall Complete"),
                    tr("Reinstalled {count} file(s) from {name}.", count=len(ir.all_installed), name=arch.name)
                    + (tr("\nBacked up {count} existing file(s).", count=len(ir.backed_up_files)) if ir.backed_up_files else ""),
                )
            except Exception as exc:
                emit_exception(f"Local reinstall failed for {arch.name}", exc)
                QMessageBox.critical(self, tr("Reinstall Failed"), str(exc))

        b_go.clicked.connect(_do_reinstall)
        dlg.exec()

    def _show_copy_instance_dialog(self, mode: str) -> None:
        """Open the unified 'Check What We Copy' dialog for Folder Instance or Xbox / Game Pass."""
        eff_mode = "xbox" if mode == "xbox" else "folder"
        src_data = Path(self.cfg.game_data_dir)
        src_ini = Path(self.cfg.ini_path)
        if not src_data.is_dir():
            QMessageBox.warning(self, tr("Source Missing"), tr("Configure your active Fallout 76 Data folder in Setup first."))
            return

        if eff_mode == "xbox":
            def_dir, def_ini = find_xbox_target(self.cfg.profiles)
            target_dir_init = def_dir
            target_ini_init = def_ini
        else:
            picked = QFileDialog.getExistingDirectory(
                self,
                tr("Choose Folder to Save Instance"),
                str(Path(self.cfg.downloads_dir)),
            )
            if not picked:
                return
            target_dir_init = picked
            target_ini_init = str(Path(picked) / "inis" / src_ini.name)

        dlg = QDialog(self)
        dlg.setWindowTitle(
            tr("Copy to Xbox / Game Pass — Check What We Copy")
            if eff_mode == "xbox"
            else tr("Save Instance to Folder — Check What We Copy")
        )
        dlg.resize(960, 620)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)

        tgt_card = QFrame()
        tgt_card.setObjectName("checkSelectionBar")
        t_form = QFormLayout(tgt_card)
        t_form.setContentsMargins(10, 8, 10, 8)
        t_form.setSpacing(6)

        edit_dir = QLineEdit(target_dir_init)
        edit_dir.setPlaceholderText(
            tr("e.g. C:\\XboxGames\\Fallout 76\\Content\\Data") if eff_mode == "xbox" else tr("Destination folder")
        )
        d_row = QHBoxLayout()
        d_row.addWidget(edit_dir, 1)
        b_dir = QPushButton(tr("Browse..."))
        b_dir.clicked.connect(lambda: (self._browse_edit(edit_dir, False), _rebuild_plan()))
        d_row.addWidget(b_dir)
        t_form.addRow(tr("Target Xbox Data Dir:") if eff_mode == "xbox" else tr("Destination Folder:"), d_row)

        edit_ini = QLineEdit(target_ini_init)
        i_row = QHBoxLayout()
        i_row.addWidget(edit_ini, 1)
        b_ini = QPushButton(tr("Browse..."))
        b_ini.clicked.connect(lambda: (self._browse_edit(edit_ini, True), _rebuild_plan()))
        i_row.addWidget(b_ini)
        b_rescan = QPushButton(tr("Re-Scan"))
        i_row.addWidget(b_rescan)
        if eff_mode == "xbox":
            t_form.addRow(tr("Target Project76Custom.ini:"), i_row)
        else:
            edit_ini.setVisible(False)
            b_ini.setVisible(False)
            t_form.addRow("", b_rescan)
        lay.addWidget(tgt_card)

        lbl_warn = QLabel("")
        lbl_warn.setWordWrap(True)
        lbl_warn.setObjectName("mutedLabel")
        lay.addWidget(lbl_warn)

        qbar = QFrame()
        qbar.setObjectName("checkSelectionBar")
        qrow = QHBoxLayout(qbar)
        qrow.setContentsMargins(8, 5, 8, 5)
        qrow.setSpacing(6)
        b_all = QPushButton(tr("All"))
        b_none = QPushButton(tr("None"))
        b_inis = QPushButton(tr("INIs"))
        b_ba2 = QPushButton(tr("BA2 Mods"))
        b_xs = QPushButton("xScal")
        b_cfg = QPushButton(tr("Configs && Strings"))
        for b in (b_all, b_none, b_inis, b_ba2, b_xs, b_cfg):
            qrow.addWidget(b)
        qrow.addStretch(1)
        lbl_tot = QLabel(tr("0 file(s)"))
        lbl_tot.setObjectName("easyBadgeCount")
        qrow.addWidget(lbl_tot)
        lay.addWidget(qbar)

        tree = QTreeWidget()
        tree.setColumnCount(6)
        tree.setHeaderLabels([tr("Copy"), tr("Category"), tr("File"), tr("Destination"), tr("Status"), tr("Size")])
        lay.addWidget(tree, 1)

        chk_bak = QCheckBox(tr("Backup existing target files && INIs (.bak / _OwlManager76_Backups/) before overwriting"))
        chk_bak.setChecked(True)
        lay.addWidget(chk_bak)

        state: dict[str, Any] = {"plan": None, "by_item": {}}
        b_copy = QPushButton(tr("Copy Selected"))
        b_copy.setObjectName("btnXboxCopy" if eff_mode == "xbox" else "btnAccent")

        def _update_summary() -> None:
            by_item: dict[int, CopyItem] = state["by_item"]
            picked = [
                by_item[id(tree.topLevelItem(i))]
                for i in range(tree.topLevelItemCount())
                if tree.topLevelItem(i) and tree.topLevelItem(i).checkState(0) == Qt.CheckState.Checked
                and id(tree.topLevelItem(i)) in by_item
            ]
            tot_b = sum(c.size_bytes for c in picked)
            lbl_tot.setText(tr("{count} file(s) • {size}", count=len(picked), size=_format_bytes(tot_b)))
            b_copy.setText(
                tr("Copy Selected ({count} • {size})", count=len(picked), size=_format_bytes(tot_b)) if picked else tr("Copy Selected (0)")
            )
            b_copy.setEnabled(bool(picked))

        self._install_multi_check_tree(tree, _update_summary, resize_check_col=True, stretch_cols=(2, 3))
        tree.itemChanged.connect(lambda _it, col: _update_summary() if col == 0 and not self._updating_checks else None)

        def _rebuild_plan() -> None:
            t_dir_raw = edit_dir.text().strip()
            tree.clear()
            state["by_item"] = {}
            state["plan"] = None
            if not t_dir_raw:
                lbl_warn.setText(tr("No Xbox / Game Pass Data folder auto-detected yet — click Browse... above to pick it."))
                _update_summary()
                return
            t_ini_p = Path(edit_ini.text().strip()) if (eff_mode == "xbox" and edit_ini.text().strip()) else None
            plan = build_instance_copy_plan(
                src_data,
                src_ini,
                self._load_order,
                mode=eff_mode,
                target_dir=Path(t_dir_raw),
                target_ini_path=t_ini_p,
                records=load_mod_registry(),
            )
            state["plan"] = plan
            lbl_warn.setText(" • ".join(plan.warnings) if plan.warnings else tr("Ready: {count} file(s) found to copy.", count=len(plan.items)))
            sc = status_colors(self.pal)
            prev = self._updating_checks
            self._updating_checks = True
            tree.blockSignals(True)
            try:
                for ci in plan.items:
                    st_txt = tr("Overwrite (backup)") if ci.exists_at_dst else tr("New")
                    it = QTreeWidgetItem([
                        "",
                        tr(ci.category),
                        ci.label,
                        str(ci.dst),
                        st_txt,
                        _format_bytes(ci.size_bytes),
                    ])
                    it.setData(1, Qt.ItemDataRole.UserRole, ci.category)
                    it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    it.setCheckState(0, Qt.CheckState.Checked if ci.selected_default else Qt.CheckState.Unchecked)
                    it.setForeground(4, QColor(sc["WARN"] if ci.exists_at_dst else sc["OK"]))
                    if ci.note:
                        it.setToolTip(2, ci.note)
                    tree.addTopLevelItem(it)
                    state["by_item"][id(it)] = ci
            finally:
                tree.blockSignals(False)
                self._updating_checks = prev
            _update_summary()

        b_rescan.clicked.connect(_rebuild_plan)
        b_all.clicked.connect(lambda: self._set_tree_checks(tree, lambda _it: True, _update_summary))
        b_none.clicked.connect(lambda: self._set_tree_checks(tree, lambda _it: False, _update_summary))
        b_inis.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: it.data(1, Qt.ItemDataRole.UserRole) == "INI & Load Order", _update_summary))
        b_ba2.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: it.data(1, Qt.ItemDataRole.UserRole) == "BA2 Mod", _update_summary))
        b_xs.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: it.data(1, Qt.ItemDataRole.UserRole) == "xScal", _update_summary))
        b_cfg.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: it.data(1, Qt.ItemDataRole.UserRole) in ("Config", "Strings & Data"), _update_summary))

        brow = QHBoxLayout()
        brow.addStretch(1)
        b_cancel = QPushButton(tr("Cancel"))
        b_cancel.clicked.connect(dlg.reject)
        brow.addWidget(b_cancel)
        brow.addWidget(b_copy)
        lay.addLayout(brow)

        def _start_copy() -> None:
            plan: InstanceCopyPlan | None = state["plan"]
            if plan is None or not self._game_closed():
                return
            by_item: dict[int, CopyItem] = state["by_item"]
            picked = [
                by_item[id(tree.topLevelItem(i))]
                for i in range(tree.topLevelItemCount())
                if tree.topLevelItem(i) and tree.topLevelItem(i).checkState(0) == Qt.CheckState.Checked
                and id(tree.topLevelItem(i)) in by_item
            ]
            if not picked:
                return
            do_bak = chk_bak.isChecked()
            dlg.accept()

            def _work(report: Callable[[int, str], None]) -> InstanceCopyResult:
                return execute_instance_copy(
                    plan,
                    picked,
                    backup_existing=do_bak,
                    progress_cb=report,
                )

            def _done(res: InstanceCopyResult) -> None:
                lines = [tr("Copied {count} file(s).", count=len(res.copied_files))]
                if res.backed_up_files:
                    lines.append(tr("Backed up {count} existing file(s).", count=len(res.backed_up_files)))
                if res.manifest_path:
                    lines.append(tr("Saved manifest: {manifest_path}", manifest_path=res.manifest_path))
                if res.errors:
                    lines.append(tr("Errors:\n") + "\n".join(res.errors[:10]))
                QMessageBox.information(
                    self,
                    tr("Xbox Copy Complete") if eff_mode == "xbox" else tr("Instance Saved"),
                    "\n".join(lines),
                )
                self._refresh_backups_view()

            self._run_bg(
                _work,
                _done,
                tr("Copying to Xbox / Game Pass...") if eff_mode == "xbox" else tr("Saving instance to folder..."),
                with_progress=True,
            )

        b_copy.clicked.connect(_start_copy)
        _rebuild_plan()
        dlg.exec()

    def _show_import_instance_dialog(self) -> None:
        """Pick an exported OwlManager76 instance folder, preview what gets restored, and import with backup."""
        tgt_data = Path(self.cfg.game_data_dir)
        tgt_ini = Path(self.cfg.ini_path)
        if not tgt_data.is_dir():
            QMessageBox.warning(self, tr("Target Missing"), tr("Configure your active Fallout 76 Data folder in Setup first."))
            return
        picked = QFileDialog.getExistingDirectory(
            self,
            tr("Choose Exported Instance Folder to Import"),
            str(Path(self.cfg.downloads_dir)),
        )
        if not picked:
            return
        inst_dir = Path(picked)
        plan = build_instance_import_plan(inst_dir, tgt_data, tgt_ini)
        if not plan.items:
            msg = "\n".join(plan.warnings) or tr("Nothing to import was found in this folder.")
            QMessageBox.warning(self, tr("Cannot Import Instance"), msg)
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Import Exported Instance — Check What We Restore"))
        dlg.resize(960, 600)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)

        info = QLabel(
            tr(
                "Importing from <b>{src}</b> into <b>{dst}</b> ({count} file(s)).\n"
                "Existing files and INIs will be backed up before overwriting.",
                src=str(inst_dir),
                dst=str(tgt_data),
                count=len(plan.items),
            )
        )
        info.setWordWrap(True)
        lay.addWidget(info)

        if plan.warnings:
            warn_lbl = QLabel(" • ".join(plan.warnings))
            warn_lbl.setWordWrap(True)
            warn_lbl.setObjectName("dirtyBadge")
            lay.addWidget(warn_lbl)

        qbar = QFrame()
        qbar.setObjectName("checkSelectionBar")
        qrow = QHBoxLayout(qbar)
        qrow.setContentsMargins(8, 5, 8, 5)
        qrow.setSpacing(6)
        b_all = QPushButton(tr("All"))
        b_none = QPushButton(tr("None"))
        b_inis = QPushButton(tr("INIs"))
        b_ba2 = QPushButton(tr("BA2 Mods"))
        b_xs = QPushButton("xScal")
        b_cfg = QPushButton(tr("Configs && Strings"))
        for b in (b_all, b_none, b_inis, b_ba2, b_xs, b_cfg):
            qrow.addWidget(b)
        qrow.addStretch(1)
        lbl_tot = QLabel(tr("0 file(s)"))
        lbl_tot.setObjectName("easyBadgeCount")
        qrow.addWidget(lbl_tot)
        lay.addWidget(qbar)

        tree = QTreeWidget()
        tree.setColumnCount(6)
        tree.setHeaderLabels([tr("Import"), tr("Category"), tr("File"), tr("Destination"), tr("Status"), tr("Size")])
        lay.addWidget(tree, 1)

        chk_bak = QCheckBox(tr("Backup existing target files && INIs (.bak / _OwlManager76_Backups/) before overwriting"))
        chk_bak.setChecked(True)
        lay.addWidget(chk_bak)

        by_item: dict[int, CopyItem] = {}
        b_go = QPushButton(tr("Import Selected"))
        b_go.setObjectName("btnAccent")

        def _update_summary() -> None:
            picked_items = [
                by_item[id(tree.topLevelItem(i))]
                for i in range(tree.topLevelItemCount())
                if tree.topLevelItem(i) and tree.topLevelItem(i).checkState(0) == Qt.CheckState.Checked
                and id(tree.topLevelItem(i)) in by_item
            ]
            tot_b = sum(c.size_bytes for c in picked_items)
            lbl_tot.setText(tr("{count} file(s) • {size}", count=len(picked_items), size=_format_bytes(tot_b)))
            b_go.setText(
                tr("Import Selected ({count} • {size})", count=len(picked_items), size=_format_bytes(tot_b)) if picked_items else tr("Import Selected (0)")
            )
            b_go.setEnabled(bool(picked_items))

        self._install_multi_check_tree(tree, _update_summary, resize_check_col=True, stretch_cols=(2, 3))
        tree.itemChanged.connect(lambda _it, col: _update_summary() if col == 0 and not self._updating_checks else None)

        sc = status_colors(self.pal)
        self._updating_checks = True
        tree.blockSignals(True)
        try:
            for ci in plan.items:
                st_txt = tr("Overwrite (backup)") if ci.exists_at_dst else tr("New")
                it = QTreeWidgetItem(["", tr(ci.category), ci.label, str(ci.dst), st_txt, _format_bytes(ci.size_bytes)])
                it.setData(1, Qt.ItemDataRole.UserRole, ci.category)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(0, Qt.CheckState.Checked if ci.selected_default else Qt.CheckState.Unchecked)
                it.setForeground(4, QColor(sc["WARN"] if ci.exists_at_dst else sc["OK"]))
                if ci.note:
                    it.setToolTip(2, ci.note)
                tree.addTopLevelItem(it)
                by_item[id(it)] = ci
        finally:
            tree.blockSignals(False)
            self._updating_checks = False
        _update_summary()

        b_all.clicked.connect(lambda: self._set_tree_checks(tree, lambda _it: True, _update_summary))
        b_none.clicked.connect(lambda: self._set_tree_checks(tree, lambda _it: False, _update_summary))
        b_inis.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: it.data(1, Qt.ItemDataRole.UserRole) == "INI & Load Order", _update_summary))
        b_ba2.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: it.data(1, Qt.ItemDataRole.UserRole) == "BA2 Mod", _update_summary))
        b_xs.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: it.data(1, Qt.ItemDataRole.UserRole) == "xScal", _update_summary))
        b_cfg.clicked.connect(lambda: self._set_tree_checks(tree, lambda it: it.data(1, Qt.ItemDataRole.UserRole) in ("Config", "Strings & Data"), _update_summary))

        brow = QHBoxLayout()
        brow.addStretch(1)
        b_cancel = QPushButton(tr("Cancel"))
        b_cancel.clicked.connect(dlg.reject)
        brow.addWidget(b_cancel)
        brow.addWidget(b_go)
        lay.addLayout(brow)

        def _start_import() -> None:
            if not self._game_closed():
                return
            picked_items = [
                by_item[id(tree.topLevelItem(i))]
                for i in range(tree.topLevelItemCount())
                if tree.topLevelItem(i) and tree.topLevelItem(i).checkState(0) == Qt.CheckState.Checked
                and id(tree.topLevelItem(i)) in by_item
            ]
            if not picked_items:
                return
            do_bak = chk_bak.isChecked()
            dlg.accept()

            def _work(report: Callable[[int, str], None]) -> InstanceCopyResult:
                return execute_instance_copy(plan, picked_items, backup_existing=do_bak, progress_cb=report)

            def _done(res: InstanceCopyResult) -> None:
                lines = [tr("Imported {count} file(s).", count=len(res.copied_files))]
                if res.backed_up_files:
                    lines.append(tr("Backed up {count} existing file(s).", count=len(res.backed_up_files)))
                if res.errors:
                    lines.append(tr("Errors:\n") + "\n".join(res.errors[:10]))
                self._refresh_load_order()
                self._refresh_ini_tweaks()
                self._refresh_backups_view()
                QMessageBox.information(self, tr("Instance Import Complete"), "\n".join(lines))

            self._run_bg(_work, _done, tr("Importing instance..."), with_progress=True)

        b_go.clicked.connect(_start_import)
        dlg.exec()

    def _attempt_fix_all_safe(self) -> None:
        """Verify mod structure & configs health and automatically apply all safe fixes."""
        data_dir = Path(self.cfg.game_data_dir)
        ini_p = Path(self.cfg.ini_path)
        if not data_dir.is_dir():
            QMessageBox.warning(self, tr("Source Missing"), tr("Configure your active Fallout 76 Data folder in Setup first."))
            return
        self._refresh_broken_mods_badge()
        fixable = [i for i in self._mod_issues if i.auto_fixable]
        if not self._mod_issues:
            QMessageBox.information(self, tr("Mods Healthy"), tr("No broken mods, missing configs, or placement issues detected."))
            return
        if not fixable:
            self._show_broken_mods_dialog()
            return
        if not self._game_closed():
            return
        msgs: list[str] = []
        seen_actions: set[str] = set()
        for issue in fixable:
            if issue.fix_action in ("relocate_xscal_dlls", "flatten_data_data", "repair_ini_invalidation") and issue.fix_action in seen_actions:
                continue
            seen_actions.add(issue.fix_action)
            try:
                msgs.append(fix_broken_mod_issue(issue, data_dir, ini_p))
            except Exception as exc:
                msgs.append(tr("FAILED ({title}): {exc}", title=issue.title, exc=exc))
        self._refresh_load_order()
        QMessageBox.information(self, tr("Attempt to Fix Summary"), "\n".join(msgs))

    def _link_selected_ba2_mod(self) -> None:
        sel = self.order_tree.selectedItems()
        if not sel:
            QMessageBox.information(self, tr("Select Mod"), tr("Select a BA2 mod row in the Load Order list first."))
            return
        base = str(sel[0].data(2, Qt.ItemDataRole.UserRole) or sel[0].text(2)).strip()
        if not base:
            return
        data_dir = Path(self.cfg.game_data_dir)
        p = data_dir / base
        f_sz = p.stat().st_size if p.is_file() else 0
        cands = get_embedded_mod_db().match_file(base, f_sz, "ba2")
        picked = self._pick_nexus_mod_for_target(base, cands)
        if picked is None:
            return
        link_existing_mods_to_registry(
            data_dir,
            [{
                "nexus_mod_id": picked.mod_id,
                "display_name": picked.name,
                "target_name": base,
                "target_kind": "ba2",
                "game_domain": self.cfg.game_domain or "fallout76",
                "nexus_file_id": picked.matched_file_id,
            }],
        )
        self._refresh_load_order()
        self._set_status(tr("Linked {base} -> #{mod_id} ({name})", base=base, mod_id=picked.mod_id, name=picked.name), "ok")

    def _open_selected_ba2_on_nexus(self) -> None:
        sel = self.order_tree.selectedItems()
        if not sel:
            QMessageBox.information(self, tr("Select Mod"), tr("Select a BA2 mod row in the Load Order list first."))
            return
        mid = int(sel[0].data(6, Qt.ItemDataRole.UserRole) or 0)
        if mid > 0:
            webbrowser.open(f"https://www.nexusmods.com/{self.cfg.game_domain or 'fallout76'}/mods/{mid}")
        else:
            self._link_selected_ba2_mod()

    def _open_selected_xscal_on_nexus(self) -> None:
        sel = self.xscal_tree.selectedItems()
        if not sel:
            QMessageBox.information(self, tr("Select Plugin"), tr("Select an xScal plugin row first."))
            return
        rel = sel[0].text(1).strip()
        mid = int(sel[0].data(6, Qt.ItemDataRole.UserRole) or 0)
        if mid > 0:
            webbrowser.open(f"https://www.nexusmods.com/{self.cfg.game_domain or 'fallout76'}/mods/{mid}")
            return
        data_dir = Path(self.cfg.game_data_dir)
        raw_p = sel[0].data(1, Qt.ItemDataRole.UserRole)
        p = Path(str(raw_p)) if raw_p else (data_dir / rel)
        f_sz = p.stat().st_size if p.is_file() else 0
        cands = get_embedded_mod_db().match_file(rel, f_sz, "xscal")
        picked = self._pick_nexus_mod_for_target(rel, cands)
        if picked is None:
            return
        link_existing_mods_to_registry(
            data_dir,
            [{
                "nexus_mod_id": picked.mod_id,
                "display_name": picked.name,
                "target_name": rel,
                "target_kind": "xscal",
                "game_domain": self.cfg.game_domain or "fallout76",
                "nexus_file_id": picked.matched_file_id,
            }],
        )
        self._refresh_xscal_panel()
        self._set_status(tr("Linked {rel} -> #{mod_id} ({name})", rel=rel, mod_id=picked.mod_id, name=picked.name), "ok")

    def _pick_nexus_mod_for_target(
        self,
        target_name: str,
        existing_candidates: list[ModMatchCandidate],
    ) -> ModMatchCandidate | None:
        """Dialog to pick an embedded DB candidate, search offline DB, or paste a Nexus ID/URL."""
        db = get_embedded_mod_db()
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Link to Nexus Mod — {target_name}", target_name=target_name))
        dlg.resize(680, 500)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)
        lay.addWidget(QLabel(tr("Pick the Nexus Mods page for <b>{target_name}</b>:", target_name=target_name)))

        tree = QTreeWidget()
        tree.setColumnCount(5)
        tree.setHeaderLabels(["ID", tr("Mod Name"), tr("Author"), tr("Source"), tr("Endorse")])
        tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        tree.setRootIsDecorated(False)
        lay.addWidget(tree, 1)

        cands_map: dict[int, ModMatchCandidate] = {}

        def _populate(items: list[ModMatchCandidate]) -> None:
            tree.clear()
            cands_map.clear()
            for c in items:
                cands_map[c.mod_id] = c
                it = QTreeWidgetItem([
                    str(c.mod_id),
                    c.name,
                    c.author,
                    f"{tr(c.match_kind)} ({c.confidence}%)",
                    f"{c.endorsements:,}",
                ])
                it.setData(0, Qt.ItemDataRole.UserRole, c.mod_id)
                tree.addTopLevelItem(it)
            if tree.topLevelItemCount() > 0:
                tree.setCurrentItem(tree.topLevelItem(0))

        search_row = QHBoxLayout()
        ed_search = QLineEdit()
        ed_search.setPlaceholderText(tr("Offline search (~3,460 Fallout 76 mods) by name, author, or ID..."))
        ed_search.setClearButtonEnabled(True)
        search_row.addWidget(ed_search, 1)
        b_srch = QPushButton(tr("Search DB"))
        search_row.addWidget(b_srch)
        lay.addLayout(search_row)

        def _run_local_search() -> None:
            q = ed_search.text().strip()
            if not q:
                _populate(existing_candidates)
                return
            hits = db.search_mods_local(q, limit=40)
            _populate([
                ModMatchCandidate(
                    mod_id=h.mod_id,
                    name=h.name,
                    author=h.author,
                    category=h.category,
                    endorsements=h.endorsements,
                    downloads=h.downloads,
                    updated_at=h.updated_at,
                    summary=h.summary,
                    match_kind="Local DB",
                    confidence=80,
                    matched_file=target_name,
                )
                for h in hits
            ])

        b_srch.clicked.connect(_run_local_search)
        ed_search.returnPressed.connect(_run_local_search)

        url_row = QHBoxLayout()
        url_row.addWidget(QLabel(tr("Direct ID / URL:")))
        ed_url = QLineEdit()
        ed_url.setPlaceholderText(tr("e.g. 2763 or https://www.nexusmods.com/fallout76/mods/2763"))
        url_row.addWidget(ed_url, 1)
        lay.addLayout(url_row)

        _populate(existing_candidates)

        chosen: list[ModMatchCandidate | None] = [None]

        def _accept() -> None:
            raw_url = ed_url.text().strip()
            if raw_url:
                try:
                    _gm, mid = parse_mod_input(raw_url, self.cfg.game_domain or "fallout76")
                except ValueError as exc:
                    QMessageBox.warning(dlg, tr("Invalid Mod ID / URL"), str(exc))
                    return
                ent = db.get_mod(mid)
                chosen[0] = ModMatchCandidate(
                    mod_id=mid,
                    name=(ent.name if ent else tr("Mod #{mid}", mid=mid)),
                    author=(ent.author if ent else ""),
                    category=(ent.category if ent else ""),
                    endorsements=(ent.endorsements if ent else 0),
                    downloads=(ent.downloads if ent else 0),
                    updated_at=(ent.updated_at if ent else ""),
                    summary=(ent.summary if ent else ""),
                    match_kind=N_("Manual"),
                    confidence=100,
                    matched_file=target_name,
                )
                dlg.accept()
                return
            sel_it = tree.currentItem()
            if sel_it is not None:
                mid = int(sel_it.data(0, Qt.ItemDataRole.UserRole) or 0)
                if mid in cands_map:
                    chosen[0] = cands_map[mid]
                    dlg.accept()
                    return
            QMessageBox.information(dlg, tr("Select Mod"), tr("Select a row from the list or enter a Nexus Mod ID / URL."))

        tree.itemDoubleClicked.connect(lambda _it, _c: _accept())

        brow = QHBoxLayout()
        b_open = QPushButton(tr("Open on Nexus"))
        def _open_cur() -> None:
            raw_url = ed_url.text().strip()
            mid = 0
            if raw_url:
                try:
                    _gm, mid = parse_mod_input(raw_url, self.cfg.game_domain or "fallout76")
                except ValueError:
                    mid = 0
            if not mid and tree.currentItem() is not None:
                mid = int(tree.currentItem().data(0, Qt.ItemDataRole.UserRole) or 0)
            if mid > 0:
                webbrowser.open(f"https://www.nexusmods.com/{self.cfg.game_domain or 'fallout76'}/mods/{mid}")
        b_open.clicked.connect(_open_cur)
        brow.addWidget(b_open)
        brow.addStretch(1)
        b_cancel = QPushButton(tr("Cancel"))
        b_cancel.clicked.connect(dlg.reject)
        brow.addWidget(b_cancel)
        b_ok = QPushButton(tr("Use Selected Mod"))
        b_ok.setObjectName("btnAccent")
        b_ok.clicked.connect(_accept)
        brow.addWidget(b_ok)
        lay.addLayout(brow)

        dlg.exec()
        return chosen[0]

    def _show_identify_mods_dialog(self) -> None:
        """Scan pre-existing BA2/xScal/DLL mods against embedded DB + optional keyless live lookup."""
        data_dir = Path(self.cfg.game_data_dir)
        if not data_dir.is_dir():
            QMessageBox.information(self, tr("Set Game Folder"), tr("Configure your Fallout 76 Data folder in Setup first."))
            return
        db = get_embedded_mod_db()
        meta = db.meta()
        records = load_mod_registry()
        matches = db.scan_installed_mods(data_dir, self._load_order, records, include_unlisted=True)

        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Identify & Link Existing Mods to Nexus"))
        dlg.resize(980, 620)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)

        lbl_head = QLabel()
        lbl_head.setWordWrap(True)
        lay.addWidget(lbl_head)

        tree = QTreeWidget()
        tree.setColumnCount(7)
        tree.setHeaderLabels([tr("Link"), tr("Installed File"), tr("Type"), tr("Match"), tr("Nexus Mod"), tr("Author"), tr("Status")])
        self._install_multi_check_tree(
            tree,
            lambda: None,
            resize_check_col=True,
            stretch_cols=(1, 4),
        )
        lay.addWidget(tree, 1)

        closed_flag = [False]
        dlg.finished.connect(lambda _r: closed_flag.__setitem__(0, True))
        sc = status_colors(self.pal)

        def _update_header() -> None:
            linked_c = sum(1 for m in matches if m.status == "linked")
            matched_c = sum(1 for m in matches if m.status == "matched")
            unmatched_c = sum(1 for m in matches if m.status == "unlinked")
            db_txt = (
                tr(
                    "Embedded DB: <b>{mod_count}</b> Fallout 76 mods, "
                    "<b>{file_count}</b> file fingerprints (100% offline)",
                    mod_count=meta.get('mod_count', '?'), file_count=meta.get('file_count', '?'),
                )
                if db.is_available()
                else tr("Embedded DB not found — use Live Lookup or manual IDs.")
            )
            lbl_head.setText(
                tr(
                    "{db_txt}<br>"
                    "Scanned <b>{count}</b> installed item(s): "
                    "<b>{linked_c}</b> already linked • <b>{matched_c}</b> auto-matched • <b>{unmatched_c}</b> unmatched.",
                    db_txt=db_txt, count=len(matches), linked_c=linked_c, matched_c=matched_c, unmatched_c=unmatched_c,
                )
            )

        def _render_rows(preserve_checks: bool = False) -> None:
            prev_checks: dict[str, bool] = {}
            if preserve_checks:
                for i in range(tree.topLevelItemCount()):
                    it = tree.topLevelItem(i)
                    if it:
                        prev_checks[it.text(1)] = (it.checkState(0) == Qt.CheckState.Checked)
            prev = self._updating_checks
            self._updating_checks = True
            tree.blockSignals(True)
            try:
                tree.clear()
                for idx, m in enumerate(matches):
                    cand = m.selected
                    if m.status == "linked" and cand:
                        match_txt = tr("Linked")
                        st_txt = tr("✓ Saved")
                        st_col = sc["OK"]
                    elif cand:
                        match_txt = f"{tr(cand.match_kind)} ({cand.confidence}%)"
                        st_txt = tr("Ready")
                        st_col = self.pal.accent
                    else:
                        match_txt = tr("No match")
                        st_txt = tr("Unmatched")
                        st_col = self.pal.fg_muted
                    it = QTreeWidgetItem([
                        "",
                        m.target_name,
                        m.target_kind.upper(),
                        match_txt,
                        f"{cand.name} (#{cand.mod_id})" if cand else tr("— Double-click to pick"),
                        cand.author if cand else "—",
                        st_txt,
                    ])
                    it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    want_chk = prev_checks.get(m.target_name, m.checked_default) if preserve_checks else m.checked_default
                    if not cand:
                        want_chk = False
                    it.setCheckState(0, Qt.CheckState.Checked if want_chk else Qt.CheckState.Unchecked)
                    it.setData(1, Qt.ItemDataRole.UserRole, idx)
                    it.setForeground(6, QColor(st_col))
                    tree.addTopLevelItem(it)
            finally:
                tree.blockSignals(False)
                self._updating_checks = prev
            _update_header()

        def _edit_row(item: QTreeWidgetItem | None = None) -> None:
            it = item or tree.currentItem()
            if it is None:
                return
            idx = int(it.data(1, Qt.ItemDataRole.UserRole) or 0)
            if not (0 <= idx < len(matches)):
                return
            m = matches[idx]
            picked = self._pick_nexus_mod_for_target(m.target_name, m.candidates)
            if picked is None:
                return
            m.selected = picked
            if picked not in m.candidates:
                m.candidates.insert(0, picked)
            m.status = "matched"
            m.checked_default = True
            _render_rows(preserve_checks=True)
            # Ensure edited row stays checked
            for i in range(tree.topLevelItemCount()):
                row_it = tree.topLevelItem(i)
                if row_it and row_it.data(1, Qt.ItemDataRole.UserRole) == idx:
                    row_it.setCheckState(0, Qt.CheckState.Checked)
                    break

        tree.itemDoubleClicked.connect(lambda it, _c: _edit_row(it))

        bar = QHBoxLayout()
        b_live = QPushButton(tr("Live Lookup Unmatched (No API Key)"))
        b_pick = QPushButton(tr("Pick / Override Nexus Mod..."))
        b_open = QPushButton(tr("Open Selected on Nexus"))
        b_chk_auto = QPushButton(tr("Check Auto-Matched"))
        b_clr = QPushButton(tr("Clear Checks"))
        bar.addWidget(b_live)
        bar.addWidget(b_pick)
        bar.addWidget(b_open)
        bar.addStretch(1)
        bar.addWidget(b_chk_auto)
        bar.addWidget(b_clr)
        lay.addLayout(bar)

        b_pick.clicked.connect(lambda: _edit_row())
        b_open.clicked.connect(
            lambda: (
                webbrowser.open(
                    f"https://www.nexusmods.com/{self.cfg.game_domain or 'fallout76'}/mods/{matches[int(tree.currentItem().data(1, Qt.ItemDataRole.UserRole))].selected.mod_id}"
                )
                if (
                    tree.currentItem() is not None
                    and matches[int(tree.currentItem().data(1, Qt.ItemDataRole.UserRole))].selected is not None
                )
                else None
            )
        )
        b_chk_auto.clicked.connect(
            lambda: self._set_tree_checks(
                tree,
                lambda it: bool(
                    matches[int(it.data(1, Qt.ItemDataRole.UserRole))].status == "matched"
                    and matches[int(it.data(1, Qt.ItemDataRole.UserRole))].selected is not None
                    and (
                        matches[int(it.data(1, Qt.ItemDataRole.UserRole))].selected.confidence >= 85  # type: ignore[union-attr]
                        or (
                            len(matches[int(it.data(1, Qt.ItemDataRole.UserRole))].candidates) == 1
                            and matches[int(it.data(1, Qt.ItemDataRole.UserRole))].selected.confidence >= 78  # type: ignore[union-attr]
                        )
                    )
                ),
                lambda: None,
            )
        )
        b_clr.clicked.connect(lambda: self._set_tree_checks(tree, lambda _it: False, lambda: None))

        def _do_live_lookup() -> None:
            pending = [(i, m.target_name, m.file_size) for i, m in enumerate(matches) if m.status == "unlinked"]
            if not pending:
                QMessageBox.information(dlg, tr("All Matched"), tr("No unmatched mods remaining."))
                return
            b_live.setEnabled(False)
            b_live.setText(tr("Looking up {count} mod(s)...", count=len(pending)))
            api_k = self.cfg.effective_api_key()

            def _worker() -> dict[int, list[ModMatchCandidate]]:
                found: dict[int, list[ModMatchCandidate]] = {}
                for idx, fname, fsz in pending:
                    hits = live_lookup_file_on_nexus(fname, fsz, api_key=api_k, db=db)
                    if hits:
                        found[idx] = hits
                return found

            def _ok(found: dict[int, list[ModMatchCandidate]]) -> None:
                if closed_flag[0]:
                    return
                b_live.setEnabled(True)
                b_live.setText(tr("Live Lookup Unmatched (No API Key)"))
                for idx, hits in found.items():
                    matches[idx].candidates = hits
                    matches[idx].selected = hits[0]
                    matches[idx].status = "matched"
                    matches[idx].checked_default = hits[0].confidence >= 85
                _render_rows(preserve_checks=True)
                QMessageBox.information(dlg, tr("Live Lookup Complete"), tr("Found Nexus matches for {count}/{count2} unmatched mod(s).", count=len(found), count2=len(pending)))

            def _err(exc: Exception) -> None:
                if closed_flag[0]:
                    return
                b_live.setEnabled(True)
                b_live.setText(tr("Live Lookup Unmatched (No API Key)"))
                QMessageBox.warning(dlg, tr("Live Lookup Failed"), str(exc))

            self.runner.start(_worker, _ok, _err)

        b_live.clicked.connect(_do_live_lookup)

        foot = QHBoxLayout()
        foot.addStretch(1)
        b_cancel = QPushButton(tr("Close"))
        b_cancel.clicked.connect(dlg.reject)
        foot.addWidget(b_cancel)
        b_save = QPushButton(tr("✓ Save Selected Links"))
        b_save.setObjectName("btnEasyPrimary")
        foot.addWidget(b_save)
        lay.addLayout(foot)

        def _save_links() -> None:
            payload: list[dict[str, object]] = []
            for i in range(tree.topLevelItemCount()):
                it = tree.topLevelItem(i)
                if not it or it.checkState(0) != Qt.CheckState.Checked:
                    continue
                idx = int(it.data(1, Qt.ItemDataRole.UserRole) or 0)
                m = matches[idx]
                if m.selected is None or m.selected.mod_id <= 0:
                    continue
                payload.append({
                    "nexus_mod_id": m.selected.mod_id,
                    "display_name": m.selected.name,
                    "target_name": m.target_name,
                    "target_kind": m.target_kind,
                    "game_domain": self.cfg.game_domain or "fallout76",
                    "nexus_file_id": m.selected.matched_file_id,
                })
            if not payload:
                QMessageBox.information(dlg, tr("No Links Checked"), tr("Check at least one matched mod to save."))
                return
            cnt = link_existing_mods_to_registry(data_dir, payload)
            dlg.accept()
            self._refresh_load_order()
            self._refresh_xscal_panel()
            self._refresh_broken_mods_badge()
            QMessageBox.information(
                self,
                tr("Links Saved"),
                tr(
                    "Linked {count} file(s) across {cnt} Nexus mod record(s) in mod_registry.json.\n"
                    "Reinstall and Open on Nexus now work automatically for those mods.",
                    count=len(payload), cnt=cnt,
                ),
            )

        b_save.clicked.connect(_save_links)
        _render_rows(preserve_checks=False)
        dlg.exec()

    def _refresh_broken_mods_badge(self) -> None:
        if not hasattr(self, "btn_health_check"):
            return
        data_dir = Path(self.cfg.game_data_dir)
        ini_p = Path(self.cfg.ini_path)
        if not data_dir.is_dir():
            self._mod_issues = []
            self.btn_health_check.setText(tr(" Verify Health"))
            self.btn_health_check.setObjectName("btnHealthOk")
        else:
            self._mod_issues = scan_broken_mods(data_dir, ini_p, self._load_order, load_mod_registry())
            err_cnt = sum(1 for i in self._mod_issues if i.severity == "ERROR")
            warn_cnt = sum(1 for i in self._mod_issues if i.severity == "WARN")
            if err_cnt > 0:
                self.btn_health_check.setText(tr(" Verify Health: {err_cnt} Broken, {warn_cnt} warnings", err_cnt=err_cnt, warn_cnt=warn_cnt))
                self.btn_health_check.setObjectName("btnHealthWarn")
            elif warn_cnt > 0:
                self.btn_health_check.setText(tr(" Verify Health: {warn_cnt} Warning(s)", warn_cnt=warn_cnt))
                self.btn_health_check.setObjectName("btnHealthWarn")
            else:
                self.btn_health_check.setText(tr(" Verify Health: Mods Healthy"))
                self.btn_health_check.setObjectName("btnHealthOk")
        self.btn_health_check.style().unpolish(self.btn_health_check)
        self.btn_health_check.style().polish(self.btn_health_check)

    def _open_file_diff_dialog(self, left_path: Path | None = None, right_path: Path | None = None, *, remove_right_option: bool = False) -> bool:
        """Open standalone writable side-by-side Qt6 diff & merge editor for any two files."""
        l_path = left_path
        r_path = right_path
        if l_path is None:
            p1, _ = QFileDialog.getOpenFileName(self, tr("Select Left (Target) File"), self.cfg.game_data_dir)
            if not p1:
                return False
            l_path = Path(p1)
        if r_path is None:
            p2, _ = QFileDialog.getOpenFileName(self, tr("Select Right (Compare) File"), str(l_path.parent))
            if not p2:
                return False
            r_path = Path(p2)
        try:
            l_txt = decode_text_preview(l_path.read_bytes()) if l_path.is_file() else ""
            r_txt = decode_text_preview(r_path.read_bytes()) if r_path.is_file() else ""
        except Exception as exc:
            QMessageBox.warning(self, tr("Cannot Diff Files"), str(exc))
            return False
        data_dir = Path(self.cfg.game_data_dir)
        dlg = FileDiffMergeDialog(
            self,
            left_path=l_path,
            right_path=r_path,
            left_text=l_txt,
            right_text=r_txt,
            left_label=tr("Target ({name}) — Writable", name=l_path.name),
            right_label=tr("Compare ({name}) — Writable", name=r_path.name),
            pal=self.pal,
            game_root=data_dir.parent if data_dir.is_dir() else None,
            remove_right_option=remove_right_option,
            allow_browse=True,
        )
        ok = dlg.exec() == QDialog.DialogCode.Accepted
        if ok:
            self._refresh_backups_view()
            self._refresh_broken_mods_badge()
        return ok

    def _show_broken_mods_dialog(self) -> None:
        data_dir = Path(self.cfg.game_data_dir)
        ini_p = Path(self.cfg.ini_path)
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Broken Mod & Placement Diagnostics"))
        dlg.resize(940, 520)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)

        lbl_head = QLabel(tr("Scanning installed mods, placements, configs, xScal core & INI invalidation..."))
        lbl_head.setWordWrap(True)
        lay.addWidget(lbl_head)

        tree = QTreeWidget()
        tree.setColumnCount(5)
        tree.setHeaderLabels([tr("Severity"), tr("Mod / Target"), tr("Issue"), tr("Details"), tr("Action")])
        tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(tree, 1)

        def _populate() -> None:
            self._refresh_broken_mods_badge()
            tree.clear()
            sc = status_colors(self.pal)
            if not self._mod_issues:
                lbl_head.setText(tr("<b>✓ No broken mods, missing configs, or placement issues detected!</b>"))
                return
            err_cnt = sum(1 for i in self._mod_issues if i.severity == "ERROR")
            warn_cnt = sum(1 for i in self._mod_issues if i.severity == "WARN")
            lbl_head.setText(tr("Found <b>{err_cnt}</b> error(s) and <b>{warn_cnt}</b> warning(s):", err_cnt=err_cnt, warn_cnt=warn_cnt))
            for issue in self._mod_issues:
                if issue.auto_fixable:
                    act_lbl = tr("Auto-Fix Safe")
                elif issue.fix_action == "reinstall_mod":
                    act_lbl = tr("Reinstall Mod")
                elif issue.fix_action == "install_xscal":
                    act_lbl = tr("Install xScal")
                else:
                    act_lbl = tr("Review")
                it = QTreeWidgetItem([tr(issue.severity), issue.mod_name, issue.title, issue.detail, act_lbl])
                it.setData(0, Qt.ItemDataRole.UserRole, issue)
                it.setForeground(0, QColor(sc["ERROR"] if issue.severity == "ERROR" else sc["WARN"]))
                tree.addTopLevelItem(it)

        brow = QHBoxLayout()
        b_fix_sel = QPushButton(tr("Auto-Fix Selected"))
        b_fix_all = QPushButton(tr("Auto-Fix All Safe"))
        b_fix_all.setObjectName("btnAccent")
        b_diff_iss = QPushButton(tr("Show Diff && Merge..."))
        b_reinst = QPushButton(tr("Reinstall Selected Mod..."))
        b_xscal = QPushButton(tr("Install xScal (#4183)"))
        b_rescan = QPushButton(tr("Re-Scan"))
        b_close = QPushButton(tr("Close"))
        for b in (b_fix_sel, b_fix_all, b_diff_iss, b_reinst, b_xscal, b_rescan):
            brow.addWidget(b)
        brow.addStretch(1)
        brow.addWidget(b_close)
        lay.addLayout(brow)

        def _fix_selected() -> None:
            sel = tree.selectedItems()
            if not sel or not self._game_closed():
                return
            issue: ModIssue = sel[0].data(0, Qt.ItemDataRole.UserRole)
            if not issue.auto_fixable:
                QMessageBox.information(dlg, tr("Manual / Reinstall"), tr("Use 'Reinstall Selected Mod...' or 'Install xScal (#4183)' for this issue."))
                return
            try:
                msg = fix_broken_mod_issue(issue, data_dir, ini_p)
                QMessageBox.information(dlg, tr("Fixed"), msg)
            except Exception as exc:
                QMessageBox.critical(dlg, tr("Fix Failed"), str(exc))
            self._refresh_load_order()
            _populate()

        def _fix_all_safe() -> None:
            if not self._game_closed():
                return
            fixable = [i for i in self._mod_issues if i.auto_fixable]
            if not fixable:
                QMessageBox.information(dlg, tr("Nothing Auto-Fixable"), tr("No safe auto-fixable issues remain."))
                return
            msgs: list[str] = []
            seen_actions: set[str] = set()
            for issue in fixable:
                # Avoid running relocate_xscal_dlls / flatten_data_data repeatedly
                if issue.fix_action in ("relocate_xscal_dlls", "flatten_data_data", "repair_ini_invalidation") and issue.fix_action in seen_actions:
                    continue
                seen_actions.add(issue.fix_action)
                try:
                    msgs.append(fix_broken_mod_issue(issue, data_dir, ini_p))
                except Exception as exc:
                    msgs.append(tr("FAILED ({title}): {exc}", title=issue.title, exc=exc))
            self._refresh_load_order()
            _populate()
            QMessageBox.information(dlg, tr("Auto-Fix Summary"), "\n".join(msgs))

        def _reinstall_sel() -> None:
            sel = tree.selectedItems()
            if not sel:
                return
            issue: ModIssue = sel[0].data(0, Qt.ItemDataRole.UserRole)
            dlg.accept()
            self._open_reinstall_mod_dialog(issue.mod_name)

        def _diff_selected() -> None:
            sel = tree.selectedItems()
            if not sel:
                self._open_file_diff_dialog()
                _populate()
                return
            issue: ModIssue = sel[0].data(0, Qt.ItemDataRole.UserRole)
            if issue.code == "sidecar_config" and issue.path:
                side_p = Path(issue.path)
                base_name = side_p.name.replace(".new.", ".")
                active_p = side_p.with_name(base_name)
                if self._open_file_diff_dialog(active_p, side_p, remove_right_option=True):
                    self._refresh_load_order()
                    _populate()
                return
            self._open_file_diff_dialog()
            _populate()

        b_fix_sel.clicked.connect(_fix_selected)
        b_fix_all.clicked.connect(_fix_all_safe)
        b_diff_iss.clicked.connect(_diff_selected)
        b_reinst.clicked.connect(_reinstall_sel)
        b_xscal.clicked.connect(lambda: (dlg.accept(), self._run_batch_download([4183], None)))
        b_rescan.clicked.connect(_populate)
        b_close.clicked.connect(dlg.accept)
        _populate()
        dlg.exec()

    # ── View: INI TWEAKS (EASY graphical + ADVANCED sortable tree) ──────────

    def _build_ini_tweaks_view(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        self._tweaks_title_lbl, self._tweaks_sub_lbl = self._section_header(
            lay, tr("INI tweaks"), tr("Every setting with its recommended value. Ctrl+A selects all, Delete clears.")
        )
        lay = self._page_body

        # Distinctive CUSTOM vs PREFS switcher bar (hidden in Easy mode)
        self.tweaks_target_bar = QWidget()
        tbar = QHBoxLayout(self.tweaks_target_bar)
        tbar.setContentsMargins(0, 0, 0, 0)
        tbar.addWidget(QLabel(tr("Target INI:")))
        self.btn_tgt_custom = QPushButton(tr("Custom"))
        self.btn_tgt_custom.clicked.connect(lambda: self._switch_tweaks_target("custom"))
        tbar.addWidget(self.btn_tgt_custom)
        self.btn_tgt_prefs = QPushButton(tr("Prefs"))
        self.btn_tgt_prefs.clicked.connect(lambda: self._switch_tweaks_target("prefs"))
        tbar.addWidget(self.btn_tgt_prefs)
        self.lbl_tgt_path = QLabel("")
        self.lbl_tgt_path.setFont(mono_font(9))
        tbar.addWidget(self.lbl_tgt_path, 1)
        self.lbl_twk_ro = QLabel(tr("Writable"))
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
        self.lbl_preview_title = QLabel(tr("Preview"))
        ptb.addWidget(self.lbl_preview_title)
        self._preview_scene_btns: dict[str, QPushButton] = {}
        for sc_key, sc_lbl in ((k, tr(v)) for k, v in SCENE_CHOICES):
            sb = QPushButton(sc_lbl)
            sb.setObjectName("previewSceneBtnActive" if sc_key == "day" else "previewSceneBtn")
            sb.setCursor(Qt.CursorShape.PointingHandCursor)
            sb.clicked.connect(lambda _c=False, k=sc_key: self._set_preview_scene(k))
            ptb.addWidget(sb)
            self._preview_scene_btns[sc_key] = sb
        ptb.addStretch(1)
        self.btn_compare_vanilla = QPushButton(tr("Compare with vanilla"))
        self.btn_compare_vanilla.setCheckable(True)
        self.btn_compare_vanilla.setObjectName("previewSceneBtn")
        self.btn_compare_vanilla.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_compare_vanilla.toggled.connect(self._toggle_compare_vanilla)
        ptb.addWidget(self.btn_compare_vanilla)

        self.btn_toggle_diff = QPushButton(tr("Show INI changes"))
        self.btn_toggle_diff.setCheckable(True)
        self.btn_toggle_diff.setObjectName("previewSceneBtn")
        self.btn_toggle_diff.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_diff.toggled.connect(self._toggle_live_diff)
        ptb.addWidget(self.btn_toggle_diff)
        lpf_lay.addWidget(prev_tb)

        self.live_preview = Fallout76LivePreviewWidget()
        lpf_lay.addWidget(self.live_preview, 1)

        prev_tel = QWidget()
        prev_tel.setObjectName("previewTelemetryBar")
        ptel = QHBoxLayout(prev_tel)
        ptel.setContentsMargins(10, 5, 10, 6)
        ptel.setSpacing(6)
        self.lbl_prev_fps = QLabel(tr("Est. FPS Headroom: —"))
        self.lbl_prev_fps.setObjectName("previewMetricPill")
        self.lbl_prev_clarity = QLabel(tr("Clarity: —"))
        self.lbl_prev_clarity.setObjectName("previewMetricPill")
        self.lbl_prev_fov = QLabel(tr("FOV: —"))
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

        preset_head = QLabel(tr("Point at a preset to preview it above. Press See changes to read what it does before you apply it."))
        preset_head.setObjectName("mutedLabel")
        elay.addWidget(preset_head)

        pgrid = QGridLayout()
        self._preset_grid = pgrid
        self._preset_cards: list[QFrame] = []
        pgrid.setSpacing(12)
        all_pfs = list(self._presets_dir.glob("*.ini")) if self._presets_dir.is_dir() else []
        self._preset_files = sorted(all_pfs, key=lambda p: (0 if p.stem.lower().startswith("featured") else 1, p.stem.lower()))
        self._preset_hover_cards: dict[int, tuple[str, Path]] = {}
        for idx, pf in enumerate(self._preset_files):
            guide = guide_for(pf.stem)
            is_feat = pf.stem.lower().startswith("featured")
            ico_k = guide.icon if guide else "star"
            label = preset_title(pf)
            caption = tr(guide.summary) if guide else tr("One-click preset")
            card_obj, btn_obj = ("easyFeaturedPresetCard", "btnAccent") if is_feat else ("easyPresetCard", "easyPickBtn")
            pcard = QFrame()
            pcard.setObjectName(card_obj)
            pcard.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
            pcard.installEventFilter(self)
            self._preset_hover_cards[id(pcard)] = (label, pf)
            pcl = QHBoxLayout(pcard)
            pcl.setContentsMargins(14, 11, 14, 11)
            pcl.setSpacing(12)
            pico = QLabel()
            self._paint_icon(pico, ico_k, 28)
            pico.setFixedSize(28, 28)
            pcl.addWidget(pico)
            ptxt = QVBoxLayout()
            ptxt.setSpacing(1)
            plbl = QLabel(tr("{label} (recommended)", label=label) if is_feat else label)
            plbl.setObjectName("easyModTitle")
            ptxt.addWidget(plbl)
            pcap = QLabel(caption)
            pcap.setObjectName("mutedLabel")
            pcap.setWordWrap(True)
            ptxt.addWidget(pcap)
            pcl.addLayout(ptxt, 1)
            pb = QPushButton(tr("See changes"))
            pb.setToolTip(tr("Shows what the preset does. Nothing is saved until you press Apply there."))
            pb.setObjectName(btn_obj)
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.clicked.connect(lambda _c=False, p=pf: self._merge_preset_file(p))
            pcl.addWidget(pb)
            pgrid.addWidget(pcard, idx // 3, idx % 3)
            self._preset_cards.append(pcard)
        for c_i in range(3):
            pgrid.setColumnStretch(c_i, 1)
        elay.addLayout(pgrid)
        elay.addStretch(1)
        self.easy_look_tabs.addTab(_make_scroll(tab_presets), tr("Presets"))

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
        self._paint_icon(dico, "monitor", 28)
        dico.setFixedSize(28, 28)
        d_top.addWidget(dico)
        dtxt = QVBoxLayout()
        dtxt.setSpacing(1)
        dt = QLabel(tr("Display & Resolution"))
        dt.setObjectName("easyModTitle")
        dtxt.addWidget(dt)
        self.easy_prefs_badge = QLabel(tr("Saved automatically with backups"))
        self.easy_prefs_badge.setObjectName("mutedLabel")
        dtxt.addWidget(self.easy_prefs_badge)
        d_top.addLayout(dtxt, 1)
        dcl.addLayout(d_top)

        d_row = QHBoxLayout()
        d_row.setSpacing(8)
        d_row.addWidget(QLabel(tr("Resolution:")))
        self.easy_res_combo = TrComboBox()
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
        self.easy_res_w.setToolTip(tr("iSize W (Prefs INI)"))
        self.easy_res_w.valueChanged.connect(lambda _v: self._update_live_preview())
        self.easy_res_h = QSpinBox()
        self.easy_res_h.setRange(480, 4320)
        self.easy_res_h.setValue(1080)
        self.easy_res_h.setSuffix(" px")
        self.easy_res_h.setToolTip(tr("iSize H (Prefs INI)"))
        self.easy_res_h.valueChanged.connect(lambda _v: self._update_live_preview())
        d_row.addWidget(self.easy_res_w)
        d_row.addWidget(QLabel("×"))
        d_row.addWidget(self.easy_res_h)
        d_row.addStretch(1)
        dcl.addLayout(d_row)

        d_row2 = QHBoxLayout()
        d_row2.setSpacing(8)
        d_row2.addWidget(QLabel(tr("Window Mode:")))
        self.easy_win_mode = TrComboBox()
        self.easy_win_mode.addItems(["Keep Current", "Borderless Fullscreen", "Exclusive Fullscreen", "Windowed"])
        self.easy_win_mode.currentTextChanged.connect(lambda _t: self._update_live_preview())
        d_row2.addWidget(self.easy_win_mode)
        d_row2.addSpacing(12)
        d_row2.addWidget(QLabel(tr("Texture Filtering:")))
        self.easy_aniso_combo = TrComboBox()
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
        self._paint_icon(fico, "eye", 28)
        fico.setFixedSize(28, 28)
        fl.addWidget(fico)
        ftxt = QVBoxLayout()
        ft = QLabel(tr("View Width"))
        ft.setObjectName("easyModTitle")
        ftxt.addWidget(ft)
        fs = QLabel(tr("How wide your camera sees"))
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
        self._paint_icon(sico, "sun", 28)
        sico.setFixedSize(28, 28)
        sl.addWidget(sico)
        stxt = QVBoxLayout()
        st = QLabel(tr("Shadows"))
        st.setObjectName("easyModTitle")
        stxt.addWidget(st)
        ss = QLabel(tr("Lower gives extra speed"))
        ss.setObjectName("mutedLabel")
        stxt.addWidget(ss)
        sl.addLayout(stxt)
        sl.addStretch(1)
        self.easy_shadow_combo = TrComboBox()
        self.easy_shadow_combo.addItems(["Keep Current", "Low (1024 / 20k)", "Balanced (2048 / 60k)", "High (2048 / 90k)", "Ultra (4096 / 120k)"])
        self.easy_shadow_combo.setVisible(False)
        self._shadow_pills: dict[str, QPushButton] = {}
        for short_l, full_l in (
            (tr("Keep"), "Keep Current"),
            (tr("Low"), "Low (1024 / 20k)"),
            (tr("Balanced"), "Balanced (2048 / 60k)"),
            (tr("High"), "High (2048 / 90k)"),
            (tr("Ultra"), "Ultra (4096 / 120k)"),
        ):
            sb = QPushButton(short_l)
            sb.setObjectName("easyPickBtnActive" if short_l == "Keep" else "easyPickBtn")
            sb.setCursor(Qt.CursorShape.PointingHandCursor)
            sb.clicked.connect(lambda _c=False, flv=full_l: self._set_easy_shadow(flv))
            sl.addWidget(sb)
            self._shadow_pills[full_l] = sb
        disp_lay.addWidget(sh_card)
        disp_lay.addStretch(1)
        self.easy_look_tabs.addTab(_make_scroll(tab_display), tr("Display && Quality"))

        # Sub-tab 3: Simple Switches
        tab_switches = QWidget()
        sw_lay = QVBoxLayout(tab_switches)
        sw_lay.setContentsMargins(8, 12, 8, 8)
        sw_lay.setSpacing(12)

        sw_head = QLabel(tr("Choose Save changes when you are done."))
        sw_head.setObjectName("mutedLabel")
        sw_lay.addWidget(sw_head)

        tgrid = QGridLayout()
        tgrid.setSpacing(10)
        self.easy_toggles: dict[str, tuple[str, str, str, str, QCheckBox]] = {}
        self._easy_toggle_cards: dict[str, tuple[QFrame, QPushButton]] = {}
        toggle_defs = [
            ("skip_intro", "film", "General", "sIntroSequence", "", "BGSLogo.bik", tr("Skip Intro"), tr("Jump straight to menu")),
            ("vsync_off", "rocket", "Display", "iPresentInterval", "0", "1", tr("Fast Framerate"), tr("Remove framerate lock")),
            ("vol_off", "sun", "Display", "bVolumetricLightingEnable", "0", "1", tr("No Godrays"), tr("Big GPU FPS boost")),
            ("fog_off", "eye", "Weather", "bFogEnabled", "0", "1", tr("Clear Valley Fog"), tr("Sharper long-range view")),
            ("grass_off", "leaf", "Grass", "bAllowCreateGrass", "0", "1", tr("Less Grass"), tr("Cleaner ground & boost")),
            ("dof_off", "eye", "ImageSpace", "bDoDepthOfField", "0", "1", tr("Sharp Focus"), tr("No distant blur")),
            ("mb_off", "spark", "ImageSpace", "bMBEnable", "0", "1", tr("No Motion Blur"), tr("Crisper turning")),
            ("flare_off", "sun", "ImageSpace", "bLensFlare", "0", "1", tr("No Glare"), tr("Turn off lens flare")),
            ("blood_off", "droplet", "ScreenSplatter", "bBloodSplatterEnabled", "0", "1", tr("Clean Screen"), tr("No screen splatter")),
            ("raw_mouse", "mouse", "Controls", "bMouseAcceleration", "0", "1", tr("Crisp Mouse"), tr("Steady aim feel")),
            ("pa_clean", "shield", "MAIN", "bEnablePowerArmorHUD", "0", "1", tr("Clean PA HUD"), tr("Standard HUD in Power Armor")),
            ("quickboy", "pipboy", "Pipboy", "bQuickboyMode", "1", "0", tr("Quick Pip-Boy"), tr("See-through wrist menu")),
            ("no_scanlines", "monitor", "InterfaceFX", "bEnableScanlinesPipboy", "0", "1", tr("No Scanlines"), tr("Crisp Pip-Boy screen")),
            ("no_flicker", "spark", "Pipboy", "bEnableFlickerPipboy", "0", "1", tr("No Flicker"), tr("Steady Pip-Boy brightness")),
            ("freecam", "camera", "Workshop", "bWorkshopStartInFreeCamera", "1", "0", tr("Free Build Cam"), tr("Easy camp building")),
        ]
        for idx, (tid, ico_k, sec, k, on_v, off_v, title_txt, sub_txt) in enumerate(toggle_defs):
            tcard = QFrame()
            tcard.setObjectName("easyToggleCard")
            tl = QHBoxLayout(tcard)
            tl.setContentsMargins(12, 10, 12, 10)
            tl.setSpacing(10)
            tico = QLabel()
            self._paint_icon(tico, ico_k, 28)
            tico.setFixedSize(28, 28)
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
            pill = QPushButton(tr("OFF"))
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
        self.easy_look_tabs.addTab(_make_scroll(tab_switches), tr("Switches"))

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
        pb_title = QLabel(tr("Pip-Boy & Quick-Boy Color"))
        pb_title.setObjectName("easyModTitle")
        pbl.addWidget(pb_title)
        pb_sub = QLabel(tr("Pick a color preset or drag the sliders. The preview updates as you go."))
        pb_sub.setObjectName("mutedLabel")
        pbl.addWidget(pb_sub)

        sw_row = QHBoxLayout()
        sw_row.setSpacing(8)
        self._pipboy_swatch_btns: list[tuple[tuple[float, float, float], QPushButton]] = []
        for s_name, s_rgb in PIPBOY_COLOR_PRESETS:
            sb = QPushButton(tr(s_name))
            sb.setObjectName("pipboySwatchBtn")
            sb.setCursor(Qt.CursorShape.PointingHandCursor)
            sb.clicked.connect(lambda _c=False, rgb=s_rgb: self._set_pipboy_rgb(rgb))
            sw_row.addWidget(sb)
            self._pipboy_swatch_btns.append((s_rgb, sb))
        sw_row.addStretch(1)
        pbl.addLayout(sw_row)

        self._pipboy_sliders: dict[str, tuple[QSlider, QLabel]] = {}
        for ch_key, ch_lbl, init_val in (("r", tr("Red"), 10), ("g", tr("Green"), 100), ("b", tr("Blue"), 9)):
            crow = QHBoxLayout()
            cl = QLabel(f"{ch_lbl}:")
            cl.setFixedWidth(64)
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
        hud_note = QLabel(tr("Quick-Boy, Clean Power Armor HUD, Scanlines, and Flicker switches are synchronized with the Switches tab."))
        hud_note.setObjectName("mutedLabel")
        hud_note.setWordWrap(True)
        hud_lay.addWidget(hud_note)
        hud_lay.addStretch(1)
        self.easy_look_tabs.addTab(_make_scroll(tab_hud), tr("HUD && Pip-Boy"))

        # Sticky Dirty-Aware Save Bar visible across all Easy Game Look sub-tabs
        save_bar = QFrame()
        save_bar.setObjectName("stickyActionBar")
        save_easy_row = QHBoxLayout(save_bar)
        save_easy_row.setContentsMargins(16, 10, 16, 10)
        self.easy_dirty_badge = QLabel(tr("Synced"))
        self.easy_dirty_badge.setObjectName("syncedBadge")
        save_easy_row.addWidget(self.easy_dirty_badge)
        self.easy_look_targets_lbl = QLabel("")
        self.easy_look_targets_lbl.setObjectName("mutedLabel")
        self.easy_look_targets_lbl.setWordWrap(True)
        save_easy_row.addWidget(self.easy_look_targets_lbl, 1)
        b_reset_easy = QPushButton(tr("Undo changes"))
        b_reset_easy.setCursor(Qt.CursorShape.PointingHandCursor)
        b_reset_easy.clicked.connect(self._sync_easy_tweaks_from_ini)
        save_easy_row.addWidget(b_reset_easy)
        b_apply_easy = QPushButton(tr("  Apply my settings"))
        self._paint_icon(b_apply_easy, "check", 16, "on_accent")
        b_apply_easy.setObjectName("btnEasyPrimary")
        b_apply_easy.setCursor(Qt.CursorShape.PointingHandCursor)
        b_apply_easy.setToolTip(tr("Automatically writes graphics tweaks to Prefs INI and gameplay/mod tweaks to Custom INI (backups created)"))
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
        prow.addWidget(QLabel(tr("Preset:")))
        self.preset_combo = QComboBox()
        for pf in self._preset_files:
            self.preset_combo.addItem(preset_title(pf), pf)
        self.preset_combo.setMinimumWidth(220)
        prow.addWidget(self.preset_combo)
        b_ap = QPushButton(tr("See changes"))
        b_ap.setObjectName("btnAccent")
        b_ap.clicked.connect(lambda: self._merge_preset_file(self.preset_combo.currentData()) if self.preset_combo.count() else None)
        prow.addWidget(b_ap)
        prow.addStretch(1)
        b_imp = QPushButton(tr("Import (.ini)..."))
        b_imp.clicked.connect(self._import_ini_dialog)
        prow.addWidget(b_imp)
        b_exp = QPushButton(tr("Export (.ini)..."))
        b_exp.clicked.connect(self._export_ini_dialog)
        prow.addWidget(b_exp)
        b_rel = QPushButton(tr("Reload"))
        b_rel.clicked.connect(self._refresh_ini_tweaks)
        prow.addWidget(b_rel)
        self.btn_adv_preview = QPushButton(tr("Live Preview"))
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
        self.ini_filter.setPlaceholderText(tr("Multi-word search (section, key, value, default, description)..."))
        self.ini_filter.textChanged.connect(lambda: self._ini_search_timer.start(150))
        frow.addWidget(self.ini_filter, 1)

        self.ini_cat_combo = TrComboBox()
        self.ini_cat_combo.addItem("All Categories")
        self.ini_cat_combo.setMinimumWidth(160)
        self.ini_cat_combo.currentTextChanged.connect(lambda _t: self._render_ini_tweaks_tree())
        frow.addWidget(self.ini_cat_combo)

        self.ini_status_combo = TrComboBox()
        self.ini_status_combo.addItems(["All", "DESCRIBED", "RISK", "WARN", "DEFAULT", "OPTIMAL", "CUSTOM"])
        self.ini_status_combo.currentTextChanged.connect(lambda _t: self._render_ini_tweaks_tree())
        frow.addWidget(self.ini_status_combo)

        self.chk_show_all_ini = QCheckBox(tr("Force Show All"))
        self.chk_show_all_ini.setChecked(True)
        self.chk_show_all_ini.stateChanged.connect(self._render_ini_tweaks_tree)
        frow.addWidget(self.chk_show_all_ini)
        alay.addLayout(frow)

        # Flat sortable QTreeWidget so clicking ANY column sorts cleanly!
        self.ini_tree = QTreeWidget()
        self.ini_tree.setColumnCount(7)
        self.ini_tree.setHeaderLabels([tr("Section"), tr("Key"), tr("Current"), tr("Status"), tr("Recommended"), tr("What it does"), tr("Source")])
        self.ini_tree.setAlternatingRowColors(True)
        self.ini_tree.setRootIsDecorated(False)
        self.ini_tree.setSortingEnabled(True)
        self.ini_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        hdr = self.ini_tree.header()
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        hdr.setStretchLastSection(False)
        self.ini_tree.setColumnWidth(6, 150)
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
        self.lbl_ini_counts = QLabel(tr("0 keys"))
        self.lbl_ini_counts.setObjectName("mutedLabel")
        af.addWidget(self.lbl_ini_counts, 1)
        b_add_k = QPushButton(tr("+ Add Key..."))
        b_add_k.clicked.connect(self._add_ini_key_dialog)
        af.addWidget(b_add_k)
        b_src = QPushButton(tr("Open the source"))
        b_src.setToolTip(tr("Opens the page that explains the selected setting"))
        b_src.clicked.connect(self._open_ini_source)
        af.addWidget(b_src)
        b_del_k = QPushButton(tr("Delete Selected (Del)"))
        b_del_k.setObjectName("btnDanger")
        b_del_k.setToolTip(tr("Clear/remove selected INI key(s) — supports Ctrl+A multi-select"))
        b_del_k.clicked.connect(self._delete_selected_ini_keys)
        af.addWidget(b_del_k)
        b_edit_k = QPushButton(tr("Edit Value"))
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
        self.btn_tgt_custom.setText(tr("Custom ({c_name})", c_name=c_name))
        self.btn_tgt_prefs.setText(tr("Prefs ({p_name})", p_name=p_name))
        self.btn_tgt_custom.setObjectName("targetActive" if is_c else "targetInactive")
        self.btn_tgt_prefs.setObjectName("targetActive" if not is_c else "targetInactive")
        for b in (self.btn_tgt_custom, self.btn_tgt_prefs):
            b.style().unpolish(b)
            b.style().polish(b)
        target_p = self._active_tweaks_ini_path()
        self.lbl_tgt_path.setText(f"  {target_p}" + ("" if target_p.is_file() else "  [new]"))
        ro = is_file_readonly(target_p)
        sc = status_colors(self.pal)
        self.lbl_twk_ro.setText(tr("Read-only (unlocked while saving)") if ro else tr("Writable"))
        self.lbl_twk_ro.setStyleSheet(f"color: {sc['WARN'] if ro else sc['OK']}; font-weight: 700;")

    def _refresh_ini_tweaks(self) -> None:
        self._refresh_target_ini_badges()
        self._cached_ini_sections = parse_ini_sections(self._active_tweaks_ini_path())
        sec_names = sorted(self._cached_ini_sections.keys(), key=str.lower)
        self.ini_cat_combo.blockSignals(True)
        cur = self.ini_cat_combo.currentText()
        self.ini_cat_combo.clear()
        self.ini_cat_combo.addItem("All Categories")
        QComboBox.addItems(self.ini_cat_combo, sec_names)  # section names stay as they are in the file
        idx = self.ini_cat_combo.findText(cur)
        self.ini_cat_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.ini_cat_combo.blockSignals(False)
        self._render_ini_tweaks_tree()
        self._sync_easy_tweaks_from_ini()

    def eventFilter(self, obj, event):
        if event is not None:
            if hasattr(self, "_preset_hover_cards"):
                hit = self._preset_hover_cards.get(id(obj))
                if hit is not None:
                    label, pf = hit
                    if event.type() == QEvent.Type.Enter:
                        self._preview_preset_file(label, pf)
                    elif event.type() == QEvent.Type.Leave:
                        if hasattr(self, "live_preview"):
                            self.live_preview.set_hover_label("")
                        self._update_live_preview()
            if event.type() == QEvent.Type.MouseButtonRelease and hasattr(self, "_easy_card_toggle_map"):
                card_hit = self._easy_card_toggle_map.get(id(obj))
                if card_hit is not None and getattr(event, "button", lambda: None)() == Qt.MouseButton.LeftButton:
                    mid, card, btn, base_obj = card_hit
                    self._toggle_easy_mod_card(mid, card, btn, base_obj)
                    return True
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

    def _capture_easy_ui_state(self) -> dict[str, Any]:
        """Snapshot current Easy Mode Game Look widget states to track only real user edits."""
        snap: dict[str, Any] = {}
        if hasattr(self, "easy_fov_slider"):
            snap["fov"] = int(self.easy_fov_slider.value())
        if hasattr(self, "easy_res_combo"):
            snap["res_combo"] = self.easy_res_combo.currentText()
            snap["res_w"] = int(self.easy_res_w.value())
            snap["res_h"] = int(self.easy_res_h.value())
        if hasattr(self, "easy_win_mode"):
            snap["win_mode"] = self.easy_win_mode.currentText()
        if hasattr(self, "easy_aniso_combo"):
            snap["aniso"] = self.easy_aniso_combo.currentText()
        if hasattr(self, "easy_shadow_combo"):
            snap["shadow"] = self.easy_shadow_combo.currentText()
        if hasattr(self, "easy_toggles"):
            snap["toggles"] = {tid: bool(cb.isChecked()) for tid, (_s, _k, _on, _off, cb) in self.easy_toggles.items()}
        if hasattr(self, "_pipboy_sliders"):
            snap["pipboy"] = tuple(int(self._pipboy_sliders[c][0].value()) for c in ("r", "g", "b"))
        return snap

    def _build_staged_easy_overrides(self) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
        custom_ov: dict[str, dict[str, str]] = {}
        prefs_ov: dict[str, dict[str, str]] = {}
        if not hasattr(self, "easy_toggles"):
            return custom_ov, prefs_ov

        init = self._easy_initial_state or {}
        has_init = bool(init)

        fov_val = int(self.easy_fov_slider.value())
        if not has_init or fov_val != init.get("fov"):
            fov = str(fov_val)
            custom_ov.setdefault("Display", {})["fDefaultWorldFOV"] = fov
            custom_ov.setdefault("Camera", {})["DefaultWorldFOV"] = fov
            custom_ov["Camera"]["fDefault1stPersonFOV"] = fov
            prefs_ov.setdefault("Display", {})["fDefaultWorldFOV"] = fov

        if hasattr(self, "easy_res_combo") and self.easy_res_combo.currentText() != "Keep Current":
            res_changed = (
                not has_init
                or self.easy_res_combo.currentText() != init.get("res_combo")
                or int(self.easy_res_w.value()) != init.get("res_w")
                or int(self.easy_res_h.value()) != init.get("res_h")
            )
            if res_changed:
                prefs_ov.setdefault("Display", {})["iSize W"] = str(self.easy_res_w.value())
                prefs_ov["Display"]["iSize H"] = str(self.easy_res_h.value())
        if hasattr(self, "easy_win_mode"):
            wm = self.easy_win_mode.currentText()
            if wm != "Keep Current" and (not has_init or wm != init.get("win_mode")):
                if wm == "Exclusive Fullscreen":
                    prefs_ov.setdefault("Display", {}).update({"bFull Screen": "1", "bBorderless": "0"})
                elif wm == "Borderless Fullscreen":
                    prefs_ov.setdefault("Display", {}).update({"bFull Screen": "0", "bBorderless": "1"})
                elif wm == "Windowed":
                    prefs_ov.setdefault("Display", {}).update({"bFull Screen": "0", "bBorderless": "0"})
        if hasattr(self, "easy_aniso_combo"):
            aniso_txt = self.easy_aniso_combo.currentText()
            am = {"2×": "2", "4×": "4", "8×": "8", "16×": "16"}.get(aniso_txt)
            if am and (not has_init or aniso_txt != init.get("aniso")):
                prefs_ov.setdefault("Display", {})["iMaxAnisotropy"] = am

        sh = self.easy_shadow_combo.currentText()
        if sh != "Keep Current" and (not has_init or sh != init.get("shadow")):
            if "Low" in sh:
                prefs_ov.setdefault("Display", {}).update({"iShadowMapResolution": "1024", "fShadowDistance": "20000", "fDirShadowDistance": "20000"})
            elif "Balanced" in sh:
                prefs_ov.setdefault("Display", {}).update({"iShadowMapResolution": "2048", "fShadowDistance": "60000", "fDirShadowDistance": "60000"})
            elif "High" in sh:
                prefs_ov.setdefault("Display", {}).update({"iShadowMapResolution": "2048", "fShadowDistance": "90000", "fDirShadowDistance": "90000"})
            elif "Ultra" in sh:
                prefs_ov.setdefault("Display", {}).update({"iShadowMapResolution": "4096", "fShadowDistance": "120000", "fDirShadowDistance": "120000"})

        init_toggles = init.get("toggles", {}) if has_init else {}
        for tid, (sec, k, on_v, off_v, cb) in self.easy_toggles.items():
            cur_chk = bool(cb.isChecked())
            if has_init and cur_chk == bool(init_toggles.get(tid, False)):
                continue
            val = on_v if cur_chk else off_v
            if sec == "Display" and k == "iPresentInterval":
                prefs_ov.setdefault(sec, {})[k] = val
            else:
                custom_ov.setdefault(sec, {})[k] = val

        if hasattr(self, "_pipboy_sliders"):
            cur_pb = tuple(int(self._pipboy_sliders[c][0].value()) for c in ("r", "g", "b"))
            if not has_init or cur_pb != init.get("pipboy"):
                pb_r, pb_g, pb_b = (v / 100.0 for v in cur_pb)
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
        ov_c, ov_p, _skipped = split_ini_sections_for_targets(
            p_secs, source_name=preset_path.name, preserve_resolution=True
        )
        disk_c = self._merge_sec_dicts(disk_c, ov_c)
        disk_p = self._merge_sec_dicts(disk_p, ov_p)
        st = VisualPreviewState.from_ini_sections(disk_c, disk_p)
        self.live_preview.set_hover_label(tr("PREVIEWING PRESET: {label}", label=label))
        self.live_preview.set_state(st)
        self._paint_preview_metrics(st)

    def _paint_preview_metrics(self, st: VisualPreviewState) -> None:
        if not hasattr(self, "lbl_prev_fps"):
            return
        metrics = compute_visual_metrics(st)
        self.lbl_prev_fps.setText(tr("Est. FPS Headroom: {fps_headroom}/100", fps_headroom=metrics['fps_headroom']))
        self.lbl_prev_clarity.setText(tr("Clarity: {clarity}/100", clarity=metrics['clarity']))
        self.lbl_prev_fov.setText(tr("FOV: {fov}° ({fov_band})", fov=st.fov, fov_band=metrics['fov_band']))
        chips = metrics["chips"]
        self.lbl_prev_chips.setText("  •  ".join(chips[:5]) if chips else tr("Close to vanilla visuals"))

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
                self.easy_dirty_badge.setText(tr("{count} unsaved change(s)", count=len(diffs)))
                self.easy_dirty_badge.setObjectName("dirtyBadge")
            else:
                self.easy_dirty_badge.setText(tr("Synced with disk"))
                self.easy_dirty_badge.setObjectName("syncedBadge")
            self.easy_dirty_badge.style().unpolish(self.easy_dirty_badge)
            self.easy_dirty_badge.style().polish(self.easy_dirty_badge)

        if hasattr(self, "live_diff_box"):
            if diffs:
                lines = [f"[{f}] [{sec}] {k}:  {old}  →  {new}" for f, sec, k, old, new in diffs]
                self.live_diff_box.setPlainText("\n".join(lines))
            else:
                self.live_diff_box.setPlainText(tr("All Easy Mode visual settings match your saved Custom and Prefs INIs on disk."))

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
        pill.setText(tr("ON") if checked else tr("OFF"))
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
            self.easy_prefs_badge.setText(tr("Display & graphics ({name}) — automatic backup before saving", name=prefs_p.name))
        if hasattr(self, "easy_look_targets_lbl"):
            self.easy_look_targets_lbl.setText(
                tr("Smart save ON: automatically updates {name} + {name2} with backups", name=custom_p.name, name2=prefs_p.name)
            )

        # Display / Resolution / Window Mode / Anisotropy come from Prefs INI
        if hasattr(self, "easy_res_w"):
            w_s = get_ini_value(prefs_secs, "Display", "iSize W", "")
            h_s = get_ini_value(prefs_secs, "Display", "iSize H", "")
            self.easy_res_w.blockSignals(True)
            self.easy_res_h.blockSignals(True)
            self.easy_res_combo.blockSignals(True)
            try:
                wi, hi = int(float(w_s)), int(float(h_s))
                self.easy_res_w.setValue(max(640, min(7680, wi)))
                self.easy_res_h.setValue(max(480, min(4320, hi)))
                match_idx = next(
                    (i for i, (_l, rw, rh) in enumerate(self._res_presets) if rw == wi and rh == hi),
                    len(self._res_presets) - 1,
                )
                self.easy_res_combo.setCurrentIndex(match_idx)
            except (TypeError, ValueError):
                self.easy_res_combo.setCurrentIndex(0)
            finally:
                self.easy_res_w.blockSignals(False)
                self.easy_res_h.blockSignals(False)
                self.easy_res_combo.blockSignals(False)

            fs = get_ini_value(prefs_secs, "Display", "bFull Screen", "")
            bl = get_ini_value(prefs_secs, "Display", "bBorderless", "")
            self.easy_win_mode.blockSignals(True)
            if fs == "1":
                self.easy_win_mode.setCurrentText("Exclusive Fullscreen")
            elif bl == "1":
                self.easy_win_mode.setCurrentText("Borderless Fullscreen")
            elif fs == "0" and bl == "0":
                self.easy_win_mode.setCurrentText("Windowed")
            else:
                self.easy_win_mode.setCurrentText("Keep Current")
            self.easy_win_mode.blockSignals(False)

            aniso = get_ini_value(prefs_secs, "Display", "iMaxAnisotropy", "")
            aniso_map = {"2": "2×", "4": "4×", "8": "8×", "16": "16×"}
            self.easy_aniso_combo.blockSignals(True)
            self.easy_aniso_combo.setCurrentText(aniso_map.get(aniso, "Keep Current"))
            self.easy_aniso_combo.blockSignals(False)

        fov = (
            get_ini_value(custom_secs, "Display", "fDefaultWorldFOV", "")
            or get_ini_value(custom_secs, "Camera", "DefaultWorldFOV", "")
            or get_ini_value(prefs_secs, "Display", "fDefaultWorldFOV", "95")
        )
        try:
            fov_i = max(70, min(120, int(float(fov))))
            self.easy_fov_slider.blockSignals(True)
            self.easy_fov_slider.setValue(fov_i)
            self.easy_fov_lbl.setText(f"{fov_i}°")
            self.easy_fov_slider.blockSignals(False)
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

        self._easy_initial_state = self._capture_easy_ui_state()
        self._update_live_preview()
        self._update_adv_preview()

    def _apply_recommended_easy_preset(self) -> None:
        feat = self._presets_dir / "featured_all_optimizations.ini"
        if not feat.is_file():
            QMessageBox.warning(self, tr("Preset Missing"), tr("Recommended preset file not found:\n{feat}", feat=feat))
            return
        self._merge_preset_file(feat)

    def _apply_easy_tweaks(self) -> None:
        if not self._game_closed():
            return
        custom_p = Path(self.cfg.ini_path)
        prefs_p = prefs_ini_for_custom(custom_p)
        custom_ov, prefs_ov = self._build_staged_easy_overrides()
        if not custom_ov and not prefs_ov:
            QMessageBox.information(
                self,
                tr("Already Up to Date"),
                tr("No settings were changed since your game configs were loaded."),
            )
            return

        try:
            bak_c, ch_c = apply_ini_overrides(custom_p, custom_ov, make_backup=True) if custom_ov else (None, 0)
            bak_p, ch_p = apply_ini_overrides(prefs_p, prefs_ov, make_backup=True) if prefs_ov else (None, 0)
        except Exception as exc:
            emit_exception("Easy tweaks INI save failed", exc)
            QMessageBox.critical(self, tr("Save Failed"), tr("Could not write INI files:\n{exc}\n\nLog: {LOG_FILE}", exc=exc, LOG_FILE=LOG_FILE))
            return
        total_ch = ch_c + ch_p
        baks = [b.name for b in (bak_c, bak_p) if b]
        emit(
            "OK",
            f"Easy tweaks saved — {custom_p.name}: {ch_c}, {prefs_p.name}: {ch_p}"
            + (f" (backups: {', '.join(baks)})" if baks else ""),
        )
        if total_ch:
            self._note_tweaks_applied()
        self._refresh_ini_tweaks()
        self._refresh_home_cards()
        if self._is_easy():
            msg = tr("Applied {total_ch} setting change(s) to your Fallout 76 config!", total_ch=total_ch)
            if baks:
                msg += tr("\n\nAutomatic backups created:\n• ") + "\n• ".join(baks)
            QMessageBox.information(self, tr("Settings Applied"), msg)
        else:
            QMessageBox.information(
                self,
                tr("Tweaks Saved"),
                tr("Custom ({name}): {ch_c} change(s)\nPrefs ({name2}): {ch_p} change(s)", name=custom_p.name, ch_c=ch_c, name2=prefs_p.name, ch_p=ch_p),
            )

    def _render_ini_tweaks_tree(self) -> None:
        if not hasattr(self, "ini_tree"):
            return
        self.ini_tree.setUpdatesEnabled(False)
        try:
            self.ini_tree.setSortingEnabled(False)
            self.ini_tree.clear()
            tokens = [t for t in self.ini_filter.text().strip().lower().split() if t]
            cat_flt = self.ini_cat_combo.currentText()
            st_flt = self.ini_status_combo.currentText()
            show_all = self.chk_show_all_ini.isChecked()

            sc = status_colors(self.pal)
            st_col = {"OPTIMAL": sc["OK"], "DEFAULT": sc["MAIN"], "WARN": sc["WARN"], "RISK": sc["ERROR"], "CUSTOM": self.pal.fg_muted}
            counts = {"OPTIMAL": 0, "DEFAULT": 0, "WARN": 0, "RISK": 0, "CUSTOM": 0}
            shown = 0

            # No description means no reliable source, and the table says so instead of guessing
            entries: list[tuple[str, str, str, str, str, str, str]] = []
            if show_all:
                for sec_name in sorted(self._cached_ini_sections.keys(), key=str.lower):
                    if cat_flt != "All Categories" and sec_name.lower() != cat_flt.lower():
                        continue
                    for k, v in sorted(self._cached_ini_sections[sec_name].items(), key=lambda kv: kv[0].lower()):
                        st, rec, _desc = evaluate_ini_status(sec_name, k, v)
                        rule = lookup_rule(sec_name, k)
                        def_v = tr(rule.default) if rule else ""
                        desc = full_text(sec_name, k)
                        disp = tr("{desc} (def: {def_v})", desc=desc, def_v=def_v) if def_v else desc
                        entries.append((sec_name, k, v, st, rec, def_v, disp))
            else:
                for sec_name, k, lbl, default in sorted(BASIC_TWEAKS, key=lambda t: (t[0].lower(), t[1].lower())):
                    if cat_flt != "All Categories" and sec_name.lower() != cat_flt.lower():
                        continue
                    cur = get_ini_value(self._cached_ini_sections, sec_name, k, "__MISSING__")
                    val = cur if cur != "__MISSING__" else default
                    st, rec, desc = evaluate_ini_status(sec_name, k, val)
                    desc = tr(desc or lbl)
                    rule = lookup_rule(sec_name, k)
                    def_v = tr(rule.default) if rule else default
                    disp = tr("{value} (def: {def_v})", value=desc or lbl, def_v=def_v) + (tr(" [not set]") if cur == "__MISSING__" else "")
                    entries.append((sec_name, k, val, st, rec, def_v, disp))

            for sec_name, k, v, st, rec, def_v, disp in entries:
                if st_flt == "DESCRIBED":
                    if explain(sec_name, k) is None:
                        continue
                elif st_flt != "All" and st != st_flt:
                    continue
                if tokens:
                    hay = f"{sec_name} {k} {v} {st} {tr(st)} {rec} {tr(rec)} {def_v} {disp} {source_label(sec_name, k)}".lower()
                    if not all(tok in hay for tok in tokens):
                        continue
                counts[st] = counts.get(st, 0) + 1
                entry = explain(sec_name, k)
                it = SortableTreeItem([sec_name, k, v, tr(st), tr(rec), disp, source_label(sec_name, k)])
                it.setToolTip(5, disp + ("\n⚠ " + tr(entry.caution) if entry and entry.caution else ""))
                if entry is None:
                    it.setForeground(5, QColor(self.pal.fg_muted))
                it.setForeground(3, QColor(st_col.get(st, self.pal.fg_muted)))
                it.setForeground(0, QColor(self.pal.accent))
                try:
                    it.setData(2, Qt.ItemDataRole.UserRole, float(v.rstrip("fF")))
                except ValueError:
                    pass
                self.ini_tree.addTopLevelItem(it)
                shown += 1

            self.ini_tree.setSortingEnabled(True)
        finally:
            self.ini_tree.setUpdatesEnabled(True)
        self.lbl_ini_counts.setText(
            tr(
                "{shown} keys  •  OPTIMAL: {optimal}  |  DEFAULT: {default}  |  "
                "WARN: {warn}  |  RISK: {risk}  (kb: {count} rules)",
                shown=shown, optimal=counts['OPTIMAL'], default=counts['DEFAULT'], warn=counts['WARN'], risk=counts['RISK'], count=len(INI_RULES),
            )
        )

    def _color_ini_tree(self) -> None:
        if hasattr(self, "ini_tree"):
            self._render_ini_tweaks_tree()

    def _open_ini_source(self) -> None:
        sel = self.ini_tree.selectedItems()
        if not sel:
            self._set_status(tr("Select a setting first."), "warn")
            return
        source = source_for(sel[0].text(0), sel[0].text(1))
        if source is None:
            self._set_status(tr(NO_SOURCE_TEXT), "warn")
            return
        webbrowser.open(source.url)

    def _edit_selected_ini_key(self) -> None:
        sel = self.ini_tree.selectedItems()
        if not sel:
            return
        if not self._game_closed():
            return
        sec, key, cur = sel[0].text(0), sel[0].text(1), sel[0].text(2)
        new_val, ok = QInputDialog.getText(self, tr("Edit INI Value"), f"[{sec}] {key} =", text=cur)
        if not ok:
            return
        p = self._active_tweaks_ini_path()
        bak, _ = apply_ini_overrides(p, {sec: {key: new_val.strip()}}, make_backup=True)
        emit("OK", f"Set [{sec}] {key}={new_val.strip()} in {p.name}" + (f" (backup: {bak.name})" if bak else ""))
        self._refresh_ini_tweaks()
        if sec.lower() == "archive":
            self._refresh_load_order()

    def _add_ini_key_dialog(self) -> None:
        if not self._game_closed():
            return
        sec, ok1 = QInputDialog.getText(self, tr("Add INI Key"), tr("Section (without brackets):"))
        if not ok1 or not sec.strip():
            return
        key, ok2 = QInputDialog.getText(self, tr("Add INI Key"), tr("[{section}] Key name:", section=sec.strip()))
        if not ok2 or not key.strip():
            return
        val, ok3 = QInputDialog.getText(self, tr("Add INI Key"), f"[{sec.strip()}] {key.strip()} =", text="")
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
        if not self._game_closed():
            return
        pairs = [(it.text(0), it.text(1)) for it in sel]
        p = self._active_tweaks_ini_path()
        ans = QMessageBox.question(
            self,
            tr("Delete INI Key(s)?"),
            tr("Remove {count} selected key(s) from {name}?\n(A timestamped .bak backup is created first.)", count=len(pairs), name=p.name),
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
        picked, _ = QFileDialog.getOpenFileName(self, tr("Import INI Preset"), str(self._presets_dir), tr("INI files (*.ini *.txt)"))
        if picked:
            self._merge_preset_file(Path(picked))

    def _merge_preset_file(self, preset_path: Path) -> None:
        if not self._game_closed():
            return
        if not preset_path.is_file():
            emit("WARN", f"Preset file not found: {preset_path}")
            return
        try:
            sections = parse_ini_sections(preset_path)
        except Exception as exc:
            emit_exception(f"Failed parsing preset {preset_path.name}", exc)
            QMessageBox.critical(self, tr("Invalid Preset"), tr("Could not read {name}:\n{exc}", name=preset_path.name, exc=exc))
            return

        dlg = PresetDialog(self, preset_path, sections)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        originals = {path: path.read_bytes() if path.is_file() else None for path, _part in dlg.writes}
        try:
            changed = 0
            for path, part in dlg.writes:
                bak, count = apply_ini_overrides(path, part, make_backup=True)
                changed += count
                emit("OK", f"Preset {preset_path.name} -> {path.name} ({count} change(s))" + (f", bak={bak.name}" if bak else ""))
        except Exception as exc:
            emit_exception(f"Applying preset {preset_path.name} failed", exc)
            for path, content in originals.items():  # one of the two files may already be saved
                with contextlib.suppress(OSError):
                    self._put_back_file(path, content)
            QMessageBox.critical(self, tr("Preset Failed"), tr("Could not apply {name}:\n{exc}\n\nLog: {LOG_FILE}", name=preset_path.name, exc=exc, LOG_FILE=LOG_FILE))
            return
        self._refresh_after_preset()
        while True:
            if self._ask_keep_preset(dlg.title, changed):
                if changed:
                    self._note_tweaks_applied()
                return
            if self._game_closed():  # the question said to look around in the game first
                break
        try:
            for path, content in originals.items():
                self._put_back_file(path, content)
        except OSError as exc:
            emit_exception(f"Undoing preset {preset_path.name} failed", exc)
            QMessageBox.critical(self, tr("Undo failed"), tr("Could not put your old settings back:\n{exc}\n\nThe backups are listed in Setup.", exc=exc))
            return
        emit("OK", f"Preset {preset_path.name} undone")
        self._refresh_after_preset()
        self._set_status(tr("Your old settings are back."), "ok")

    def _refresh_after_preset(self) -> None:
        self._refresh_ini_tweaks()
        self._refresh_load_order()
        self._refresh_home_cards()

    def _ask_keep_preset(self, title: str, changed: int) -> bool:
        """Say what happened and what to do next. Returns False when the user wants to undo."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(tr("Preset Applied"))
        box.setText(tr("{title} is in place. {count} {count|setting|settings} changed.", title=title, count=changed))
        box.setInformativeText(
            tr("Next: start Fallout 76 and look around. If you prefer how it was, press Undo now, or restore the backup later in Setup.")
        )
        keep = box.addButton(tr("Keep it"), QMessageBox.ButtonRole.AcceptRole)
        undo = box.addButton(tr("Undo"), QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(keep)
        box.exec()
        return box.clickedButton() is not undo

    @staticmethod
    def _put_back_file(path: Path, content: bytes | None) -> None:
        readonly = is_file_readonly(path)
        if readonly:
            set_file_readonly(path, False)
        if content is None:
            path.unlink(missing_ok=True)
            return
        path.write_bytes(content)
        if readonly:
            set_file_readonly(path, True)

    def _export_ini_dialog(self) -> None:
        out_path, _ = QFileDialog.getSaveFileName(self, tr("Export INI Preset"), str(self._presets_dir / "custom_preset.ini"), tr("INI files (*.ini)"))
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

    # ── View: PERFORMANCE ───────────────────────────────────────────────────

    def _build_performance_view(self) -> None:
        self.performance_page = PerformancePage(self)
        self._views["performance"] = _make_scroll(self.performance_page)
        self.stack.addWidget(self._views["performance"])

    def _build_win_optimizer_view(self) -> None:
        self.win_optimizer_page = WindowsOptimizerPage(self)
        self._views["win_optimizer"] = _make_scroll(self.win_optimizer_page)
        self.stack.addWidget(self._views["win_optimizer"])

    # ── View: CRASH GUARD ───────────────────────────────────────────────────

    def _build_crash_guard_view(self) -> None:
        self.crash_guard_page = CrashGuardPage(self)
        self._views["crash_guard"] = _make_scroll(self.crash_guard_page)
        self.stack.addWidget(self._views["crash_guard"])

    # ── View: COMPANION TOOLS ───────────────────────────────────────────────

    def _build_tools_view(self) -> None:
        self.tools_page = ExternalToolsPage(self)
        self._views["tools"] = _make_scroll(self.tools_page)
        self.stack.addWidget(self._views["tools"])

    # ── View: BA2 STUDIO (QSplitter) ────────────────────────────────────────

    def _build_ba2_view(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        self._section_header(lay, tr("BA2 Studio"), tr("Inspect, check and extract the archives in your Data folder."))
        lay = self._page_body

        top = QHBoxLayout()
        for label, fn in (
            (tr("Refresh Data/*.ba2"), self._refresh_ba2_list),
            (tr("Inspect"), self._inspect_ba2),
            (tr("Audit (FO76)"), self._audit_ba2),
            (tr("Extract..."), self._extract_ba2),
        ):
            b = QPushButton(label)
            b.clicked.connect(fn)
            top.addWidget(b)
        top.addStretch(1)
        b_st = QPushButton(tr("Open in BA2 Studio"))
        b_st.setObjectName("btnAccent")
        b_st.clicked.connect(self._launch_ba2_studio)
        top.addWidget(b_st)
        lay.addLayout(top)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.ba2_list = QListWidget()
        self.ba2_list.setFont(mono_font(9))
        split.addWidget(self.ba2_list)
        self.ba2_detail = QPlainTextEdit()
        self.ba2_detail.setReadOnly(True)
        self.ba2_detail.setFont(mono_font(9))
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
                tr("Archive: {name}  |  {format} v{version}  |  {count} files\n", name=info['name'], format=info['format'], version=info['version'], count=info['count'])
                + "-" * 72 + "\n"
                + "\n".join(f"[{'Z' if e['compressed'] else ' '}] {_format_bytes(e['size']):>10}  {e['path']}" for e in info["entries"][:400])
                + (
                    "\n" + tr("...and {count} more. Open in BA2 Studio to see every file.", count=info["count"] - 400)
                    if info["count"] > 400
                    else ""
                )
            ),
            tr("Inspecting {name}...", name=p.name),
        )

    def _audit_ba2(self) -> None:
        p = self._sel_ba2()
        if not p:
            return
        tdir = Path(self.cfg.ba2_tool_dir)
        self._run_bg(
            lambda: audit_ba2(tdir, p),
            lambda res: self.ba2_detail.setPlainText(
                tr(
                    "Audit: {name} — {state}\n"
                    "Errors: {errors} | Warnings: {warnings} | Info: {info}\n",
                    name=p.name, state=tr('PASS') if res['passed'] else tr('ISSUES FOUND'), errors=res['errors'], warnings=res['warnings'], info=res['info'],
                )
                + "-" * 72 + "\n"
                + ("\n".join(f"[{f['severity']}] {f['message']}" for f in res["findings"]) or tr("No issues."))
            ),
            tr("Auditing {name}...", name=p.name),
        )

    def _extract_ba2(self) -> None:
        p = self._sel_ba2()
        if not p:
            return
        dest = QFileDialog.getExistingDirectory(self, tr("Extract {name}", name=p.name))
        if not dest:
            return
        tdir = Path(self.cfg.ba2_tool_dir)
        self._run_bg(
            lambda: extract_ba2(tdir, p, Path(dest)),
            lambda res: self.ba2_detail.setPlainText(
                "\n".join(
                    [
                        tr("Extracted {count} file(s) to {dest}.", count=res[0], dest=dest),
                        tr("Errors: {count}", count=len(res[1])),
                        *res[1][:50],
                    ]
                )
            ),
            tr("Extracting {name}...", name=p.name),
        )

    def _launch_ba2_studio(self) -> None:
        try:
            launch_ba2_studio(Path(self.cfg.ba2_tool_dir), self._sel_ba2())
        except Exception as exc:
            QMessageBox.critical(self, tr("Launch Failed"), str(exc))

    # ── View: LINUX / VULKAN ────────────────────────────────────────────────

    def _build_gallery_view(self) -> None:
        self.gallery_page = GalleryPage(self)
        self._views["gallery"] = self.gallery_page
        self.stack.addWidget(self._views["gallery"])

    def _build_linux_view(self) -> None:
        self.linux_optimizer_page = LinuxOptimizerPage(self)
        self._views["linux"] = _make_scroll(self.linux_optimizer_page)
        self.stack.addWidget(self._views["linux"])

    # ── View: SETUP (EASY) vs SETTINGS & PROFILES (ADVANCED) ────────────────

    def _build_settings_view(self) -> None:
        self.settings_mode_stack = QStackedWidget()

        # Index 0: EASY newcomer Setup page (2-column responsive bento + sticky Save bar)
        easy_setup_shell = QWidget()
        ess_lay = QVBoxLayout(easy_setup_shell)
        ess_lay.setContentsMargins(18, 16, 18, 14)
        ess_lay.setSpacing(12)
        self._section_header(ess_lay, tr("Setup"), tr("Choose your active profile, game folder, colors, and icon."))
        ess_lay = self._page_body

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
        c_game.setObjectName("easySetupCard")
        cgl_outer = QVBoxLayout(c_game)
        cgl_outer.setContentsMargins(18, 16, 18, 16)
        cgl_outer.setSpacing(10)

        prof_row = QHBoxLayout()
        prof_row.setSpacing(8)
        prof_lbl = QLabel(tr("Active profile"))
        prof_lbl.setObjectName("easyCardHeading")
        prof_row.addWidget(prof_lbl)
        self.easy_profile_combo = QComboBox()
        self.easy_profile_combo.setMinimumWidth(190)
        self.easy_profile_combo.currentIndexChanged.connect(self._on_easy_profile_combo_changed)
        prof_row.addWidget(self.easy_profile_combo, 1)
        b_ep_new = QPushButton(tr("+ New"))
        b_ep_new.setCursor(Qt.CursorShape.PointingHandCursor)
        b_ep_new.clicked.connect(self._new_profile_dialog)
        prof_row.addWidget(b_ep_new)
        b_ep_edit = QPushButton(tr("Edit"))
        b_ep_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        b_ep_edit.clicked.connect(self._edit_sel_profile)
        prof_row.addWidget(b_ep_edit)
        cgl_outer.addLayout(prof_row)

        cgl = QHBoxLayout()
        cgl.setSpacing(14)
        g_ico = QLabel()
        self._paint_icon(g_ico, "folder", 28)
        g_ico.setFixedSize(28, 28)
        cgl.addWidget(g_ico, alignment=Qt.AlignmentFlag.AlignTop)
        cgt = QVBoxLayout()
        cgh = QLabel(tr("Game folder"))
        cgh.setObjectName("easyCardHeading")
        cgt.addWidget(cgh)
        self.easy_game_status = QLabel(tr("Checking..."))
        self.easy_game_status.setObjectName("easyStepTitle")
        cgt.addWidget(self.easy_game_status)
        self.easy_game_path = QLabel(self.cfg.game_data_dir)
        self.easy_game_path.setObjectName("mutedLabel")
        self.easy_game_path.setWordWrap(True)
        cgt.addWidget(self.easy_game_path)
        self.easy_custom_ini_lbl = QLabel(tr("Custom INI: {ini_path}", ini_path=self.cfg.ini_path))
        self.easy_custom_ini_lbl.setObjectName("mutedLabel")
        self.easy_custom_ini_lbl.setWordWrap(True)
        cgt.addWidget(self.easy_custom_ini_lbl)
        self.easy_prefs_ini_lbl = QLabel(tr("Prefs INI: {value}", value=prefs_ini_for_custom(Path(self.cfg.ini_path))))
        self.easy_prefs_ini_lbl.setObjectName("mutedLabel")
        self.easy_prefs_ini_lbl.setWordWrap(True)
        cgt.addWidget(self.easy_prefs_ini_lbl)
        cgl.addLayout(cgt, 1)
        b_auto = QPushButton(tr("Auto-Find Game"))
        b_auto.setObjectName("easyPickBtn")
        b_auto.setCursor(Qt.CursorShape.PointingHandCursor)
        b_auto.clicked.connect(lambda: self._auto_detect_installs(auto_save=True))
        cgl.addWidget(b_auto)
        cgl_outer.addLayout(cgl)
        setup_grid.addWidget(c_game, 0, 0)

        # Card 2: Theme visual color swatches (right top)
        c_theme = QFrame()
        c_theme.setObjectName("easySetupCard")
        ctl = QVBoxLayout(c_theme)
        ctl.setContentsMargins(18, 16, 18, 16)
        ctl.setSpacing(10)
        th_top = QHBoxLayout()
        th_top.setSpacing(12)
        t_ico = QLabel()
        self._paint_icon(t_ico, "palette", 28)
        t_ico.setFixedSize(28, 28)
        th_top.addWidget(t_ico)
        cth = QLabel(tr("Theme"))
        cth.setObjectName("easyCardHeading")
        th_top.addWidget(cth, 1)
        self.easy_theme_combo = TrComboBox()
        self.easy_theme_combo.addItems([THEME_LABELS[m] for m in THEME_MODES])
        self.easy_theme_combo.setCurrentText(THEME_LABELS.get((self.cfg.theme or "system").lower(), "System"))
        self.easy_theme_combo.setVisible(False)
        self.easy_theme_combo.currentTextChanged.connect(
            lambda _t: self._on_theme_changed(self.easy_theme_combo.currentText())
        )
        ctl.addLayout(th_top)

        sw_row = QGridLayout()
        sw_row.setSpacing(8)
        self._easy_theme_btns: dict[str, QPushButton] = {}
        cur_t = (self.cfg.theme or "system").lower()
        for t_idx, tm in enumerate(THEME_MODES):
            tb = QPushButton(f"  {tr(THEME_LABELS[tm])}")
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
        c_icon.setObjectName("easySetupCard")
        cil = QVBoxLayout(c_icon)
        cil.setContentsMargins(18, 16, 18, 16)
        cil.setSpacing(10)
        ci_top = QHBoxLayout()
        ci_top.setSpacing(12)
        self.easy_prof_icon = QLabel()
        self.easy_prof_icon.setFixedSize(48, 48)
        ci_top.addWidget(self.easy_prof_icon)
        cih = QLabel(tr("Profile icon"))
        cih.setObjectName("easyCardHeading")
        ci_top.addWidget(cih, 1)
        b_imp_e = QPushButton(tr("Upload Image..."))
        b_imp_e.setCursor(Qt.CursorShape.PointingHandCursor)
        b_imp_e.clicked.connect(self._import_profile_icon)
        ci_top.addWidget(b_imp_e)
        cil.addLayout(ci_top)

        tpl_row = QHBoxLayout()
        tpl_row.setSpacing(8)
        for tpl_id, tpl_label in ((k, tr(v)) for k, v in TEMPLATE_SPECS):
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
        c_upd.setObjectName("easySetupCard")
        cul = QHBoxLayout(c_upd)
        cul.setContentsMargins(18, 16, 18, 16)
        cul.setSpacing(14)
        u_ico = QLabel()
        self._paint_icon(u_ico, "update", 28)
        u_ico.setFixedSize(28, 28)
        cul.addWidget(u_ico)
        cut = QVBoxLayout()
        cuh = QLabel(tr("Updates"))
        cuh.setObjectName("easyCardHeading")
        cut.addWidget(cuh)
        self.easy_upd_status = QLabel(tr("Version v{app_version}", app_version=VERSION_NAME))
        self.easy_upd_status.setObjectName("mutedLabel")
        self.easy_upd_status.setWordWrap(True)
        cut.addWidget(self.easy_upd_status)
        cut.addStretch(1)
        cul.addLayout(cut, 1)
        b_upd_e = QPushButton(tr("Check Now"))
        b_upd_e.setObjectName("easyPickBtn")
        b_upd_e.setCursor(Qt.CursorShape.PointingHandCursor)
        b_upd_e.clicked.connect(lambda: self._check_for_updates(silent=False))
        b_upd_mods = QPushButton(tr("My mods..."))
        b_upd_mods.setObjectName("easyPickBtn")
        b_upd_mods.setCursor(Qt.CursorShape.PointingHandCursor)
        b_upd_mods.setToolTip(tr("Compare your installed mods with the newest files on Nexus Mods"))
        b_upd_mods.clicked.connect(lambda: self._show_updates_dialog(check=True))
        cul.addWidget(b_upd_mods)
        cul.addWidget(b_upd_e)
        setup_grid.addWidget(c_upd, 1, 0)

        # Card 5: Backups & Logs visibility (spans 2 columns)
        c_bak = QFrame()
        c_bak.setObjectName("easySetupCard")
        cbl = QHBoxLayout(c_bak)
        cbl.setContentsMargins(18, 14, 18, 14)
        cbl.setSpacing(14)
        b_ico = QLabel()
        self._paint_icon(b_ico, "shield", 28)
        b_ico.setFixedSize(28, 28)
        cbl.addWidget(b_ico)
        cbt = QVBoxLayout()
        cbh = QLabel(tr("Backups and logs"))
        cbh.setObjectName("easyCardHeading")
        cbt.addWidget(cbh)
        self.easy_backups_lbl = QLabel(tr("Scanning backups..."))
        self.easy_backups_lbl.setObjectName("mutedLabel")
        self.easy_backups_lbl.setWordWrap(True)
        cbt.addWidget(self.easy_backups_lbl)
        cbl.addLayout(cbt, 1)
        b_open_bak = QPushButton(tr("Open Backups"))
        b_open_bak.setObjectName("easyPickBtn")
        b_open_bak.setCursor(Qt.CursorShape.PointingHandCursor)
        b_open_bak.clicked.connect(lambda: self._open_path(Path(self.cfg.game_data_dir).parent / "_OwlManager76_Backups"))
        cbl.addWidget(b_open_bak)
        b_open_logs = QPushButton(tr("Open Logs"))
        b_open_logs.setObjectName("easyPickBtn")
        b_open_logs.setCursor(Qt.CursorShape.PointingHandCursor)
        b_open_logs.clicked.connect(lambda: self._open_path(get_log_dir()))
        cbl.addWidget(b_open_logs)
        b_view_log = QPushButton(tr("View Live Log"))
        b_view_log.setObjectName("easyPickBtn")
        b_view_log.setCursor(Qt.CursorShape.PointingHandCursor)
        b_view_log.clicked.connect(self._show_live_log_dialog)
        cbl.addWidget(b_view_log)
        b_mgr_bak = QPushButton(tr("Manage"))
        b_mgr_bak.setObjectName("easyPickBtn")
        b_mgr_bak.setCursor(Qt.CursorShape.PointingHandCursor)
        b_mgr_bak.clicked.connect(self._jump_to_backups_tab)
        cbl.addWidget(b_mgr_bak)
        setup_grid.addWidget(c_bak, 2, 0, 1, 2)
        self._setup_grid = setup_grid
        self._setup_cards = (c_game, c_theme, c_upd, c_icon, c_bak)

        elay.addStretch(1)
        ess_lay.addWidget(_make_scroll(easy_page), 1)

        # Sticky Save Setup Bar
        esave_bar = QFrame()
        esave_bar.setObjectName("stickyActionBar")
        esave_row = QHBoxLayout(esave_bar)
        esave_row.setContentsMargins(16, 10, 16, 10)
        esave_row.setSpacing(12)
        self.easy_save_status = QLabel(tr("All changes save to your active profile."))
        self.easy_save_status.setObjectName("mutedLabel")
        esave_row.addWidget(self.easy_save_status, 1)
        b_save_setup = QPushButton(tr("  Save Setup"))
        self._paint_icon(b_save_setup, "check", 16, "on_accent")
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
        self._section_header(lay, tr("Settings"), tr("Folders, profiles, appearance, updates and backups."))
        lay = self._page_body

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
        pc_head = QLabel(tr("Game folders and edition"))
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
            (tr("Fallout 76 Data Dir:"), self.set_data, False),
            (tr("Custom INI Path:"), self.set_ini, True),
            (tr("Downloads Dir:"), self.set_dl, False),
            (tr("Own BA2 tools (optional):"), self.set_ba2, False),
        ):
            r = QHBoxLayout()
            r.addWidget(edit, 1)
            br = QPushButton(tr("Browse..."))
            br.clicked.connect(lambda _c=False, e=edit, f=is_file: self._browse_edit(e, f))
            r.addWidget(br)
            form.addRow(lbl, r)
        form.addRow(tr("Nexus API Key (fallback):"), self.set_key)

        self.set_archive_keep = TrComboBox()
        self.set_archive_keep.addItem("Ask every install", "ask")
        self.set_archive_keep.addItem("Always keep downloaded archives", "keep")
        self.set_archive_keep.addItem("Delete archives after install", "delete")
        keep_idx = self.set_archive_keep.findData((self.cfg.archive_keep_policy or "ask").lower())
        if keep_idx >= 0:
            self.set_archive_keep.setCurrentIndex(keep_idx)
        form.addRow(tr("Downloaded Mod Archives:"), self.set_archive_keep)

        self.set_edition = QComboBox()
        ed_vals = [v for k, v in EDITION_LABELS.items() if sys.platform == "win32" or k != "gamepass"]
        self.set_edition.addItems(ed_vals)
        self.set_edition.setCurrentText(self._edition_label(self.cfg.game_edition))
        ed_row = QHBoxLayout()
        ed_row.addWidget(self.set_edition)
        b_det = QPushButton(tr("Auto-Detect Installs"))
        b_det.clicked.connect(self._auto_detect_installs)
        ed_row.addWidget(b_det)
        ed_row.addStretch(1)
        form.addRow(tr("Game Edition:"), ed_row)
        pc_lay.addLayout(form)
        tp_lay.addWidget(paths_card)
        tp_lay.addStretch(1)
        self.adv_settings_tabs.addTab(_make_scroll(t_paths), tr("Paths && Edition"))

        # Sub-tab 2: Profiles & Icons
        t_prof = QWidget()
        tpr_lay = QVBoxLayout(t_prof)
        tpr_lay.setContentsMargins(14, 14, 14, 14)
        tpr_lay.setSpacing(12)

        pg = QGroupBox(tr("Profiles and icons"))
        pl = QVBoxLayout(pg)
        top_p = QHBoxLayout()
        self.profiles_list = QListWidget()
        self.profiles_list.setMinimumHeight(180)
        self.profiles_list.itemDoubleClicked.connect(lambda _it: self._edit_sel_profile())
        top_p.addWidget(self.profiles_list, 1)
        pb = QVBoxLayout()
        for t, fn in (
            (tr("Set Active"), self._activate_sel_profile),
            (tr("New Profile..."), self._new_profile_dialog),
            (tr("Edit Profile..."), self._edit_sel_profile),
            (tr("Save Current As..."), self._save_current_as_profile),
            (tr("Delete"), self._delete_sel_profile),
        ):
            b = QPushButton(t)
            b.clicked.connect(fn)
            pb.addWidget(b)
        pb.addStretch(1)
        top_p.addLayout(pb)
        pl.addLayout(top_p)

        ib = QHBoxLayout()
        ib.addWidget(QLabel(tr("Icon Template:")))
        for tpl_id, tpl_label in ((k, tr(v)) for k, v in TEMPLATE_SPECS):
            b = QPushButton(tpl_label)
            b.clicked.connect(lambda _c=False, t=tpl_id: self._set_profile_icon(f"template:{t}"))
            ib.addWidget(b)
        ib.addStretch(1)
        b_imp = QPushButton(tr("Import Graphic..."))
        b_imp.setObjectName("btnAccent")
        b_imp.clicked.connect(self._import_profile_icon)
        ib.addWidget(b_imp)
        pl.addLayout(ib)
        tpr_lay.addWidget(pg)
        tpr_lay.addStretch(1)
        self.adv_settings_tabs.addTab(_make_scroll(t_prof), tr("Profiles && Icons"))

        # Sub-tab 3: Appearance & Updates
        t_app = QWidget()
        ta_lay = QVBoxLayout(t_app)
        ta_lay.setContentsMargins(14, 14, 14, 14)
        ta_lay.setSpacing(12)

        theme_card = QFrame()
        theme_card.setObjectName("cardPanel")
        tc_lay = QFormLayout(theme_card)
        tc_lay.setContentsMargins(16, 14, 16, 14)
        self.settings_theme_combo = TrComboBox()
        self.settings_theme_combo.addItems([THEME_LABELS[m] for m in THEME_MODES])
        self.settings_theme_combo.setCurrentText(THEME_LABELS.get((self.cfg.theme or "system").lower(), "System"))
        self.settings_theme_combo.currentTextChanged.connect(
            lambda _t: self._on_theme_changed(self.settings_theme_combo.currentText())
        )
        tc_lay.addRow(tr("Active Theme:"), self.settings_theme_combo)
        tc_lay.addRow(tr("Language:"), self._make_language_combo())
        ta_lay.addWidget(theme_card)

        ug = QGroupBox(tr("Auto-Updater (HTTPS: https://f76.online)"))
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
        self.set_upd_hmac.setPlaceholderText(tr("Optional HMAC-SHA256 secret (or OWLMANAGER_UPDATE_SECRET)"))
        uform.addRow(tr("Primary Endpoint (HTTPS):"), self.set_upd_ep1)
        uform.addRow(tr("Secondary Endpoint (optional):"), self.set_upd_ep2)
        uform.addRow(tr("Channel:"), self.set_upd_channel)
        uform.addRow(tr("HMAC Secret (optional):"), self.set_upd_hmac)
        ul.addLayout(uform)

        uchk = QHBoxLayout()
        self.chk_upd_auto = QCheckBox(tr("Auto-check on startup"))
        self.chk_upd_auto.setChecked(self.cfg.auto_check_updates)
        uchk.addWidget(self.chk_upd_auto)
        self.chk_upd_mods = QCheckBox(tr("Check my mods when the app starts"))
        self.chk_upd_mods.setChecked(self.cfg.auto_check_mod_updates)
        uchk.addWidget(self.chk_upd_mods)
        self.chk_upd_sha = QCheckBox(tr("Require SHA-256 verification"))
        self.chk_upd_sha.setChecked(self.cfg.update_sha256_required)
        uchk.addWidget(self.chk_upd_sha)
        uchk.addStretch(1)
        ul.addLayout(uchk)

        sys_chk = QHBoxLayout()
        self.chk_start_os = QCheckBox(tr("Start with OS (minimized)"))
        self.chk_start_os.setChecked(self.cfg.start_with_os or is_autostart_enabled())
        sys_chk.addWidget(self.chk_start_os)
        self.chk_min_tray = QCheckBox(tr("Minimize to system tray on close"))
        self.chk_min_tray.setChecked(self.cfg.minimize_to_tray)
        sys_chk.addWidget(self.chk_min_tray)
        self.chk_auto_elevate = QCheckBox(tr("Offer auto-elevation"))
        self.chk_auto_elevate.setChecked(self.cfg.auto_elevate_prompt)
        sys_chk.addWidget(self.chk_auto_elevate)
        self.chk_always_admin = QCheckBox(tr("Always open as Administrator"))
        self.chk_always_admin.setChecked(self.cfg.always_run_as_admin)
        self.chk_always_admin.setVisible(sys.platform == "win32")
        sys_chk.addWidget(self.chk_always_admin)
        self.chk_log_sensors = QCheckBox(tr("Log system sensors"))
        self.chk_log_sensors.setChecked(self.cfg.log_sensors_enabled)
        sys_chk.addWidget(self.chk_log_sensors)
        sys_chk.addStretch(1)
        ul.addLayout(sys_chk)

        self.upd_adv_status = QLabel(tr("Current version: v{app_version}  •  Ready", app_version=VERSION_NAME))
        self.upd_adv_status.setObjectName("mutedLabel")
        self.upd_adv_status.setWordWrap(True)
        ul.addWidget(self.upd_adv_status)

        ubtn = QHBoxLayout()
        b_ucheck = QPushButton(tr("Check for Updates"))
        b_ucheck.setObjectName("btnAccent")
        b_ucheck.clicked.connect(lambda: self._check_for_updates(silent=False))
        ubtn.addWidget(b_ucheck)
        b_uprobe = QPushButton(tr("Probe 25555 / 25545"))
        b_uprobe.clicked.connect(self._probe_update_servers)
        ubtn.addWidget(b_uprobe)
        b_urb = QPushButton(tr("Rollback Last Update"))
        b_urb.clicked.connect(self._rollback_last_update)
        ubtn.addWidget(b_urb)
        ubtn.addStretch(1)
        ul.addLayout(ubtn)
        ta_lay.addWidget(ug)
        ta_lay.addStretch(1)
        self.adv_settings_tabs.addTab(_make_scroll(t_app), tr("Appearance && Updates"))

        # Sub-tab 4: Backups & Logs (Mod snapshots, disabled folders, INI .bak, app updates)
        t_bak = QWidget()
        tb_lay = QVBoxLayout(t_bak)
        tb_lay.setContentsMargins(14, 14, 14, 14)
        tb_lay.setSpacing(10)

        bk_top = QHBoxLayout()
        bk_top.addWidget(QLabel(tr("Quick Open:")))
        for lbl_b, fn_b in (
            (tr("Mod Backups"), lambda: self._open_path(Path(self.cfg.game_data_dir).parent / "_OwlManager76_Backups")),
            (tr("INI Folder"), lambda: self._open_path(Path(self.cfg.ini_path).parent)),
            (tr("Update Backups"), lambda: self._open_path(get_update_backups_dir())),
            (tr("App Logs"), lambda: self._open_path(get_log_dir())),
        ):
            bb = QPushButton(lbl_b)
            bb.clicked.connect(fn_b)
            bk_top.addWidget(bb)
        bk_top.addStretch(1)
        b_bk_ref = QPushButton(tr("Refresh"))
        b_bk_ref.clicked.connect(self._refresh_backups_view)
        bk_top.addWidget(b_bk_ref)
        tb_lay.addLayout(bk_top)

        self.backups_summary_lbl = QLabel(tr("Scanning backups..."))
        self.backups_summary_lbl.setObjectName("mutedLabel")
        tb_lay.addWidget(self.backups_summary_lbl)

        self.backups_tree = QTreeWidget()
        self.backups_tree.setHeaderLabels([tr("Type"), tr("Name / Timestamp"), tr("Size"), tr("Location")])
        self.backups_tree.setRootIsDecorated(False)
        self.backups_tree.setAlternatingRowColors(True)
        self.backups_tree.setMinimumHeight(220)
        self.backups_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.backups_tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        tb_lay.addWidget(self.backups_tree, 1)

        bk_act = QHBoxLayout()
        bk_act.addStretch(1)
        b_bk_open = QPushButton(tr("Open Selected Folder"))
        b_bk_open.clicked.connect(self._open_selected_backup)
        bk_act.addWidget(b_bk_open)
        b_bk_res = QPushButton(tr("Restore Selected"))
        b_bk_diff = QPushButton(tr("Diff / Merge Files..."))
        b_bk_diff.clicked.connect(lambda: self._open_file_diff_dialog())
        bk_act.addWidget(b_bk_diff)
        b_bk_res.setObjectName("btnAccent")
        b_bk_res.clicked.connect(self._restore_selected_backup)
        bk_act.addWidget(b_bk_res)
        tb_lay.addLayout(bk_act)
        self.adv_settings_tabs.addTab(t_bak, tr("Backups"))

        # Sticky bottom action bar across all Advanced Settings sub-tabs
        adv_save_bar = QFrame()
        adv_save_bar.setObjectName("stickyActionBar")
        srow = QHBoxLayout(adv_save_bar)
        srow.setContentsMargins(14, 9, 14, 9)
        srow.addWidget(QLabel(tr("Changes apply to the active profile.")))
        srow.addStretch(1)
        b_val = QPushButton(tr("Validate API Key"))
        b_val.clicked.connect(self._validate_api)
        srow.addWidget(b_val)
        b_save = QPushButton(tr("Save Settings"))
        b_save.setObjectName("btnAccent")
        b_save.clicked.connect(self._save_settings)
        srow.addWidget(b_save)
        lay.addWidget(adv_save_bar)

        self.settings_mode_stack.addWidget(page)
        self._views["settings"] = self.settings_mode_stack
        self.stack.addWidget(self.settings_mode_stack)

    def _browse_edit(self, edit: QLineEdit, is_file: bool) -> None:
        if is_file:
            p, _ = QFileDialog.getOpenFileName(self, tr("Select File"), edit.text())
        else:
            p = QFileDialog.getExistingDirectory(self, tr("Select Folder"), edit.text())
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
        self._backups_scan_seq += 1
        seq = self._backups_scan_seq
        data_dir = Path(self.cfg.game_data_dir)
        game_root = data_dir.parent
        mod_bak_root = game_root / "_OwlManager76_Backups"
        ini_dir = Path(self.cfg.ini_path).parent
        upd_bak_dir = get_update_backups_dir()

        self.backups_summary_lbl.setText(tr("Scanning..."))
        if hasattr(self, "easy_backups_lbl"):
            self.easy_backups_lbl.setText(tr("Scanning..."))

        def _scan(_cancel: threading.Event) -> tuple[list[tuple[str, str, int, str, str]], int, int, int, int]:
            rows: list[tuple[str, str, int, str, str]] = []
            mod_cnt = ini_cnt = upd_cnt = dis_cnt = 0

            # 1. Mod file overwrite snapshots (_OwlManager76_Backups/<timestamp>/)
            if mod_bak_root.is_dir():
                for snap in sorted((p for p in mod_bak_root.iterdir() if p.is_dir()), reverse=True):
                    if _cancel.is_set():
                        return rows, mod_cnt, dis_cnt, ini_cnt, upd_cnt
                    files = [f for f in snap.rglob("*") if f.is_file() and f.name != BACKUP_MANIFEST_NAME]
                    sz = sum(f.stat().st_size for f in files)
                    label = tr("{name} ({count} file(s))", name=snap.name, count=len(files))
                    mf = snap / BACKUP_MANIFEST_NAME
                    if mf.is_file():
                        try:
                            mdata = json.loads(mf.read_text(encoding="utf-8"))
                            arch_name = str(mdata.get("archive") or "").strip()
                            if arch_name:
                                label = tr("{name} — {arch_name} ({count} file(s))", name=snap.name, arch_name=arch_name, count=len(files))
                        except (OSError, json.JSONDecodeError):
                            pass
                    rows.append(("mod_snap", tr("Mod Files"), sz, label, str(snap)))
                    mod_cnt += 1

            # 2. Disabled folders inside Data/ (e.g. Strings.disabled_20261219)
            if data_dir.is_dir():
                for d in sorted((p for p in data_dir.iterdir() if p.is_dir() and ".disabled" in p.name.lower()), reverse=True):
                    if _cancel.is_set():
                        return rows, mod_cnt, dis_cnt, ini_cnt, upd_cnt
                    files = [f for f in d.rglob("*") if f.is_file()]
                    sz = sum(f.stat().st_size for f in files)
                    rows.append(("disabled_dir", tr("Disabled Folder"), sz, d.name, str(d)))
                    dis_cnt += 1

            # 3. INI backups (*.bak)
            if ini_dir.is_dir():
                for bak in sorted(ini_dir.glob("*.bak"), key=lambda p: p.stat().st_mtime, reverse=True):
                    rows.append(("ini_bak", tr("INI Backup"), bak.stat().st_size, bak.name, str(bak)))
                    ini_cnt += 1

            # 4. App self-update backups (backup_*.zip)
            if upd_bak_dir.is_dir():
                for z in sorted(upd_bak_dir.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
                    rows.append(("app_zip", tr("App Update"), z.stat().st_size, z.name, str(z)))
                    upd_cnt += 1

            return rows, mod_cnt, dis_cnt, ini_cnt, upd_cnt

        def _apply(res: tuple[list[tuple[str, str, int, str, str]], int, int, int, int]) -> None:
            if seq != self._backups_scan_seq or self._quitting:
                return
            rows, mod_cnt, dis_cnt, ini_cnt, upd_cnt = res
            self.backups_tree.setUpdatesEnabled(False)
            try:
                self.backups_tree.clear()
                for kind, kind_lbl, sz, label, path_str in rows:
                    it = QTreeWidgetItem([kind_lbl, label, _format_bytes(sz), path_str])
                    it.setData(0, Qt.ItemDataRole.UserRole, (kind, path_str))
                    self.backups_tree.addTopLevelItem(it)
            finally:
                self.backups_tree.setUpdatesEnabled(True)
            summary = tr(
                "{mod_cnt} mod snapshot(s)  •  {dis_cnt} disabled folder(s)  •  {ini_cnt} INI backup(s)  •  {upd_cnt} app backup(s)",
                mod_cnt=mod_cnt,
                dis_cnt=dis_cnt,
                ini_cnt=ini_cnt,
                upd_cnt=upd_cnt,
            )
            self.backups_summary_lbl.setText(summary)
            if hasattr(self, "easy_backups_lbl"):
                self.easy_backups_lbl.setText(summary)

        self._view_jobs.start(_scan, _apply)

    def _open_selected_backup(self) -> None:
        sel = self.backups_tree.selectedItems()
        if not sel:
            QMessageBox.information(self, tr("No Backup Selected"), tr("Select a backup row first."))
            return
        _kind, path_str = sel[0].data(0, Qt.ItemDataRole.UserRole)
        p = Path(path_str)
        self._open_path(p if p.is_dir() else p.parent)

    def _restore_selected_backup(self) -> None:
        sel = self.backups_tree.selectedItems()
        if not sel:
            QMessageBox.information(self, tr("No Backup Selected"), tr("Select a backup row to restore."))
            return
        kind, path_str = sel[0].data(0, Qt.ItemDataRole.UserRole)
        p = Path(path_str)
        if kind == "app_zip":
            self._rollback_last_update()
            return
        if not self._game_closed():
            return
        try:
            if kind == "mod_snap":
                if not p.is_dir():
                    QMessageBox.warning(self, tr("Missing"), tr("Backup folder not found:\n{p}", p=p))
                    return
                files = [f for f in p.rglob("*") if f.is_file() and f.name != BACKUP_MANIFEST_NAME]
                if QMessageBox.question(
                    self, tr("Restore Mod Backup"),
                    tr("Restore {count} file(s) from {name} back into your Fallout 76 folder?\n\nExisting files will be backed up first.", count=len(files), name=p.name),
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
                extra_msg = tr(" (pre-restore backup: {pre_stamp})", pre_stamp=pre_stamp) if pre_backed else ""
                self._set_status(tr("Restored {restored} file(s) from {name}{extra_msg}.", restored=restored, name=p.name, extra_msg=extra_msg), "ok")
                QMessageBox.information(self, tr("Restore Complete"), tr("Restored {restored} file(s) from {name}{extra_msg}.", restored=restored, name=p.name, extra_msg=extra_msg))
            elif kind == "ini_bak":
                if not p.is_file():
                    QMessageBox.warning(self, tr("Missing"), tr("INI backup not found:\n{p}", p=p))
                    return
                import re as _re
                orig_name = _re.sub(r"\.\d{8}_\d{6}\.bak$", "", p.name, flags=_re.IGNORECASE)
                if orig_name == p.name:
                    orig_name = p.name[:-4] if p.name.lower().endswith(".bak") else p.name
                dst = p.parent / orig_name
                if QMessageBox.question(
                    self, tr("Restore INI Backup"),
                    tr("Restore {name} to {name2}?\n(The current {name2} will be backed up first.)", name=p.name, name2=dst.name),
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
                self._set_status(tr("Restored {name} from {name2}.", name=dst.name, name2=p.name), "ok")
                QMessageBox.information(self, tr("Restore Complete"), tr("Restored {name} from {name2}.", name=dst.name, name2=p.name))
            elif kind == "disabled_dir":
                base_name = p.name.split(".disabled", 1)[0]
                dst = p.parent / base_name
                if dst.exists():
                    QMessageBox.warning(self, tr("Target Exists"), tr("{dst} already exists. Rename or remove it first.", dst=dst))
                    return
                if QMessageBox.question(
                    self, tr("Re-enable Disabled Folder"),
                    tr("Rename {name} back to {base_name}?", name=p.name, base_name=base_name),
                ) != QMessageBox.StandardButton.Yes:
                    return
                p.rename(dst)
                emit("OK", f"Re-enabled folder: {p} -> {dst}")
                self._refresh_backups_view()
                self._set_status(tr("Re-enabled {base_name}.", base_name=base_name), "ok")
                QMessageBox.information(self, tr("Restored"), tr("Renamed {name} -> {base_name}.", name=p.name, base_name=base_name))
        except Exception as exc:
            emit_exception(f"Restore failed ({kind}: {p})", exc)
            QMessageBox.critical(self, tr("Restore Failed"), tr("Could not restore {name}:\n{exc}", name=p.name, exc=exc))

    def _auto_detect_installs(self, auto_save: bool = False) -> None:
        found = discover_installs()
        if not found:
            none_msg = (
                tr("No Steam (registry / libraryfolders.vdf), PTS, or Game Pass (.GamingRoot / XboxGames) Fallout 76 installs found.")
                if sys.platform == "win32"
                else tr("No Steam (native / Flatpak / Snap / libraryfolders.vdf), PTS, or Proton Fallout 76 installs found.")
            )
            QMessageBox.information(self, tr("None Found"), none_msg)
            return

        def _norm_dir(path_str: str) -> str:
            return os.path.normcase(os.path.normpath(path_str.strip())) if path_str.strip() else ""

        def _make_profile_name(item: dict[str, str]) -> str:
            ed = item["edition"]
            drv = Path(item["data_dir"]).drive or ""
            nm = f"{self._edition_label(ed)} ({drv})" if drv else self._edition_label(ed)
            if item.get("has_esm") != "1":
                nm += tr(" [no esm]")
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
                verb = tr("Added & switched to new profile") if created else tr("Switched to existing profile")
                QMessageBox.information(
                    self,
                    tr("Detected"),
                    tr("{verb}: {name}\nData: {data_dir}\nCustom INI: {ini_path}\nPrefs INI: {value}", verb=verb, name=prof.name, data_dir=item['data_dir'], ini_path=item['ini_path'], value=prefs_ini_for_custom(Path(item['ini_path']))),
                )
            else:
                _replace_active(item)
                if not auto_save:
                    QMessageBox.information(
                        self,
                        tr("Detected"),
                        tr(
                            "Found {edition_label} via {source}:\n"
                            "Data: {data_dir}\nINI: {ini_path}",
                            edition_label=self._edition_label(item['edition']), source=item.get('source', ''), data_dir=item['data_dir'], ini_path=item['ini_path'],
                        ),
                    )
            return

        # Multiple installs found (e.g. Steam + PTS + Game Pass Project76) — safe profile actions!
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Detected {count} Fallout 76 Install(s)", count=len(found)))
        dlg.setMinimumWidth(700)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(10)

        head = QLabel(tr("Found {count} Fallout 76 installation(s)", count=len(found)))
        head.setObjectName("sectionTitle")
        lay.addWidget(head)

        scan_desc = (
            tr("Existing profiles are never overwritten unless you explicitly click 'Replace Active Profile'.\n"
            "Scanned Steam registry, libraryfolders.vdf, appmanifest ACF, Xbox .GamingRoot, XboxGames, and My Games (incl. OneDrive).")
            if sys.platform == "win32"
            else tr("Existing profiles are never overwritten unless you explicitly click 'Replace Active Profile'.\n"
            "Scanned native, Flatpak, and Snap Steam libraries (libraryfolders.vdf & appmanifest ACF) and Proton compatdata.")
        )
        sub = QLabel(scan_desc)
        sub.setObjectName("mutedLabel")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        lst = QListWidget()
        for item in found:
            ed = self._edition_label(item["edition"])
            esm = tr("✓ ESM") if item.get("has_esm") == "1" else tr("✗ no esm")
            pref = item.get("ini_prefix", "Fallout76")
            src = item.get("source", "")
            matched = _find_profile_by_dir(item["data_dir"])
            tag = tr("  [Profile: {name}]", name=matched.name) if matched else "  [New]"
            lst.addItem(tr("[{ed}] {esm}  •  {pref}*.ini  •  {src}{tag}\n    {data_dir}", ed=ed, esm=esm, pref=pref, src=src, tag=tag, data_dir=item['data_dir']))
        lst.setCurrentRow(0)
        lay.addWidget(lst)

        btns = QHBoxLayout()
        b_all = QPushButton(tr("Add All as Profiles"))
        b_replace = QPushButton(tr("Replace Active Profile"))
        b_cancel = QPushButton(tr("Cancel"))
        b_add_use = QPushButton(tr("Add as New Profile && Use"))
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
                    tr("Added profile '{name}' ✓", name=prof.name) if created else tr("Switched to profile '{name}' ✓", name=prof.name)
                )
            emit("OK", f"{'Added' if created else 'Activated'} profile '{prof.name}' ({prof.game_data_dir}).")
            dlg.accept()

        def _do_replace() -> None:
            r = max(0, lst.currentRow())
            _replace_active(found[r])
            if hasattr(self, "easy_save_status"):
                self.easy_save_status.setText(tr("Active profile updated ✓"))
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
                self.easy_save_status.setText(tr("Added {added} profile(s) ✓", added=added))
            QMessageBox.information(self, tr("Profiles Updated"), tr("Added {added} new profile(s) from detected installs.", added=added))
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
            self.easy_game_status.setText(tr("Found on {ed_lbl} ✓", ed_lbl=ed_lbl) if has_esm else tr("Needs Setup ({ed_lbl})", ed_lbl=ed_lbl))
            self.easy_game_path.setText(self.cfg.game_data_dir)
        if hasattr(self, "easy_custom_ini_lbl"):
            custom_p = Path(self.cfg.ini_path)
            prefs_p = prefs_ini_for_custom(custom_p)
            self.easy_custom_ini_lbl.setText(tr("Custom INI: {custom_p}", custom_p=custom_p))
            self.easy_prefs_ini_lbl.setText(tr("Prefs INI: {prefs_p}", prefs_p=prefs_p))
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
        if hasattr(self, "crash_guard_page"):
            self.crash_guard_page.on_profile_changed()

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
                self.easy_save_status.setText(tr("Save failed: {exc}", exc=exc))
            QMessageBox.critical(self, tr("Save Failed"), tr("Could not save setup:\n{exc}", exc=exc))
            return
        self._refresh_profile_selectors()
        self._refresh_home_cards()
        msg = tr("Setup saved ({name})", name=prof.name) if prof else tr("Setup saved")
        if hasattr(self, "easy_save_status"):
            self.easy_save_status.setText(msg)
        emit("OK", msg)
        QMessageBox.information(self, tr("Setup Saved"), msg)

    def _activate_sel_profile(self) -> None:
        r = self.profiles_list.currentRow()
        if 0 <= r < len(self.cfg.profiles):
            self._activate_profile(self.cfg.profiles[r])

    def _open_profile_editor(self, existing: GameProfile | None = None, seed: dict[str, str] | None = None) -> GameProfile | None:
        """Full Profile Editor dialog: name, edition, data dir, custom INI path, launch URL, icon."""
        is_new = existing is None
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("New Profile") if is_new else tr("Edit Profile — {name}", name=existing.name))
        dlg.setMinimumWidth(560)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(10)

        head = QLabel(tr("Create Game Profile") if is_new else tr("Edit Profile: {name}", name=existing.name))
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
        ed_name.setPlaceholderText(tr("e.g. Steam Main, Xbox Game Pass, Proton / Deck"))
        form.addRow(tr("Profile Name:"), ed_name)

        cb_ed = QComboBox()
        ed_keys = [k for k in EDITION_LABELS if sys.platform == "win32" or k != "gamepass"]
        for k in ed_keys:
            cb_ed.addItem(EDITION_LABELS[k], k)
        idx = cb_ed.findData(init_ed)
        if idx >= 0:
            cb_ed.setCurrentIndex(idx)
        form.addRow(tr("Game Edition:"), cb_ed)

        ed_data = QLineEdit(init_data)
        r_data = QHBoxLayout()
        r_data.addWidget(ed_data, 1)
        b_data = QPushButton(tr("Browse..."))
        b_data.clicked.connect(lambda: self._browse_edit(ed_data, False))
        r_data.addWidget(b_data)
        form.addRow(tr("Data Folder:"), r_data)

        ed_ini = QLineEdit(init_ini)
        r_ini = QHBoxLayout()
        r_ini.addWidget(ed_ini, 1)
        b_ini = QPushButton(tr("Browse..."))
        b_ini.clicked.connect(lambda: self._browse_edit(ed_ini, True))
        r_ini.addWidget(b_ini)
        form.addRow(tr("Custom INI Path:"), r_ini)

        ed_url = QLineEdit(init_url)
        ed_url.setPlaceholderText("steam://rungameid/1151340 (blank for Game Pass / manual)")
        form.addRow(tr("Launch URL:"), ed_url)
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

        for tpl_id, tpl_label in ((k, tr(v)) for k, v in TEMPLATE_SPECS):
            tb = QPushButton()
            tb.setIcon(QIcon(_pil_to_qpixmap(load_profile_icon(f"template:{tpl_id}", size=28))))
            tb.setIconSize(QSize(28, 28))
            tb.setFixedSize(38, 38)
            tb.setToolTip(tpl_label)
            tb.clicked.connect(lambda _c=False, t=tpl_id: _pick_tpl(f"template:{t}"))
            ic_row.addWidget(tb)
        b_imp = QPushButton(tr("Import..."))
        prof_id_for_icon = existing.id if existing else uuid.uuid4().hex[:8]
        b_imp.clicked.connect(
            lambda: (
                lambda picked: _pick_tpl(import_custom_icon(Path(picked), prof_id_for_icon)) if picked else None
            )(QFileDialog.getOpenFileName(dlg, tr("Import Profile Icon"), "", tr("Images (*.png *.jpg *.jpeg *.webp *.bmp *.ico)"))[0])
        )
        ic_row.addWidget(b_imp)
        ic_row.addStretch(1)
        lay.addLayout(ic_row)

        btns = QHBoxLayout()
        b_cancel = QPushButton(tr("Cancel"))
        b_save = QPushButton(tr("Save Profile"))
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
                QMessageBox.warning(dlg, tr("Name Required"), tr("Enter a profile name before saving."))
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
                QMessageBox.critical(dlg, tr("Save Failed"), tr("Could not save profile:\n{exc}", exc=exc))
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
            "name": tr("{edition_label} Profile", edition_label=self._edition_label(ed)),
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
        picked, _ = QFileDialog.getOpenFileName(self, tr("Import Profile Icon"), "", tr("Images (*.png *.jpg *.jpeg *.webp *.bmp *.ico)"))
        if picked:
            self._set_profile_icon(import_custom_icon(Path(picked), prof.id))

    def _save_settings(self) -> None:
        self.cfg.game_data_dir = self.set_data.text().strip()
        self.cfg.ini_path = self.set_ini.text().strip()
        self.cfg.downloads_dir = self.set_dl.text().strip()
        self.cfg.ba2_tool_dir = self.set_ba2.text().strip()
        self.cfg.nexus_api_key = self.set_key.text().strip()
        if hasattr(self, "set_archive_keep"):
            self.cfg.archive_keep_policy = str(self.set_archive_keep.currentData() or "ask")
        if hasattr(self, "set_upd_ep1"):
            eps = [self.set_upd_ep1.text().strip(), self.set_upd_ep2.text().strip()]
            self.cfg.update_endpoints = [e for e in eps if e] or list(DEFAULT_UPDATE_ENDPOINTS)
            self.cfg.update_channel = self.set_upd_channel.currentText().strip() or "stable"
            self.cfg.update_hmac_secret = self.set_upd_hmac.text().strip()
            self.cfg.auto_check_updates = self.chk_upd_auto.isChecked()
            self.cfg.auto_check_mod_updates = self.chk_upd_mods.isChecked()
            self.cfg.update_consent_asked = True
            self.cfg.update_sha256_required = self.chk_upd_sha.isChecked()
        if hasattr(self, "chk_start_os"):
            want_auto = self.chk_start_os.isChecked()
            self.cfg.start_with_os = want_auto
            self.cfg.minimize_to_tray = self.chk_min_tray.isChecked()
            self.cfg.auto_elevate_prompt = self.chk_auto_elevate.isChecked()
            if hasattr(self, "chk_always_admin"):
                self.cfg.always_run_as_admin = self.chk_always_admin.isChecked()
            self.cfg.log_sensors_enabled = self.chk_log_sensors.isChecked()
            try:
                set_autostart(want_auto)
            except Exception as exc:
                emit_exception("Could not update OS auto-startup setting", exc)
            if hasattr(self, "_tray_autostart_act") and self._tray_autostart_act is not None:
                self._tray_autostart_act.blockSignals(True)
                self._tray_autostart_act.setChecked(want_auto)
                self._tray_autostart_act.blockSignals(False)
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
            QMessageBox.critical(self, tr("Save Failed"), tr("Could not write config:\n{exc}", exc=exc))
            return
        self._refresh_profile_selectors()
        self._refresh_load_order()
        self._refresh_ini_tweaks()
        self._refresh_ba2_list()
        self._refresh_home_cards()
        msg = tr("Settings saved") + (tr(" (active profile: {name}).", name=prof.name) if prof else ".")
        emit("OK", msg)
        QMessageBox.information(self, tr("Saved"), msg)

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
                mark = tr("ONLINE") if r.reachable else tr("OFFLINE")
                lines.append(tr("[{mark}] {endpoint}  ({latency_ms:.0f} ms) — {detail}", mark=mark, endpoint=r.endpoint, latency_ms=r.latency_ms, detail=r.detail))
            summary = "\n".join(lines)
            self._set_updater_status(" | ".join(f"{r.endpoint}: {'OK' if r.reachable else 'OFFLINE'}" for r in results))
            emit("INFO", f"Update endpoint probe:\n{summary}")
            QMessageBox.information(self, tr("Update Endpoint Probe"), summary)

        self._run_bg(lambda: probe_update_endpoints(eps), _done, tr("Probing update endpoints (25555 / 25545)..."))

    def _maybe_prompt_startup_update_consent(self) -> None:
        if self.cfg.update_consent_asked or self._first_start or not self.isVisible():
            return
        self._prompt_startup_update_consent()

    def _prompt_startup_update_consent(self) -> bool:
        if self.cfg.update_consent_asked:
            return self.cfg.auto_check_updates
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("Automatic Update Checks"))
        box.setText(tr("Would you like OwlManager76 to check for updates automatically on startup?"))
        box.setInformativeText(
            tr("When enabled, OwlManager76 asks f76.online for a newer app version and Nexus Mods for "
            "newer versions of your mods each time it starts. Nothing is downloaded or "
            "installed without your confirmation.\n\n"
            "You can change this anytime in Settings → Updates.")
        )
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        btn_yes = box.button(QMessageBox.StandardButton.Yes)
        btn_no = box.button(QMessageBox.StandardButton.No)
        if btn_yes is not None:
            btn_yes.setText(tr("Yes, Check on Startup"))
        if btn_no is not None:
            btn_no.setText(tr("No, Manual Only"))
        res = box.exec()
        enabled = res == QMessageBox.StandardButton.Yes
        self.cfg.update_consent_asked = True
        self.cfg.auto_check_updates = enabled
        self.cfg.auto_check_mod_updates = enabled
        if hasattr(self, "chk_upd_auto"):
            self.chk_upd_auto.setChecked(enabled)
            self.chk_upd_mods.setChecked(enabled)
        save_config(self.cfg)
        emit(
            "INFO",
            f"Startup update checks {'enabled' if enabled else 'disabled (manual only)'} by user.",
        )
        if enabled:
            self._check_for_updates(silent=True)
            QTimer.singleShot(4000, self._auto_check_mod_updates)
        elif (
            (not self.cfg.system_setup_prompt_asked or (sys.platform == "win32" and not self.cfg.admin_prompt_asked))
            and "--minimized" not in sys.argv
        ):
            self._setup_prompt_timer.start(800)
        return enabled

    def _maybe_prompt_always_admin(self) -> None:
        if (
            sys.platform != "win32"
            or self._quitting
            or self.cfg.admin_prompt_asked
            or self._first_start
            or not self.isVisible()
            or QApplication.activeModalWidget() is not None
            or "--minimized" in sys.argv
        ):
            return
        ans = QMessageBox.question(
            self,
            tr("Administrator Rights"),
            tr("Always open OwlManager76 as Administrator?")
            + "\n\n"
            + tr(
                "Running as Administrator avoids repeated UAC prompts for System Optimizer, "
                "Crash Guard, encrypted DNS, and SSD TRIM.\n\nYou can change this anytime in Settings."
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        want_admin = ans == QMessageBox.StandardButton.Yes
        self.cfg.admin_prompt_asked = True
        self.cfg.always_run_as_admin = want_admin
        if hasattr(self, "chk_always_admin"):
            self.chk_always_admin.setChecked(want_admin)
        save_config(self.cfg)
        if want_admin and not is_process_elevated():
            if relaunch_as_admin(extra_args=["--no-elevate"]):
                self._quit_app()

    def _maybe_prompt_system_setup(self) -> None:
        if (
            self._quitting
            or self._first_start
            or not self.isVisible()
            or QApplication.activeModalWidget() is not None
            or "--minimized" in sys.argv
        ):
            return
        if self.cfg.system_setup_prompt_asked:
            self._maybe_prompt_always_admin()
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Welcome to OwlManager76 1.4 — Quick System Setup"))
        dlg.setMinimumWidth(480)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(10)

        intro = QLabel(
            tr(
                "Choose optional automation to keep Fallout 76 smooth and your in-game overlay ready. "
                "No system changes run without your preview and confirmation."
            )
        )
        intro.setWordWrap(True)
        lay.addWidget(intro)

        chk_autostart = QCheckBox(tr("Start OwlManager76 automatically on login (minimized to tray)"))
        chk_autostart.setChecked(self.cfg.start_with_os or is_autostart_enabled())
        lay.addWidget(chk_autostart)

        chk_chat = QCheckBox(tr("Auto-show In-Game Owl Chat overlay when Fallout 76 launches"))
        chk_chat.setChecked(self.cfg.chat_auto_show_in_game)
        lay.addWidget(chk_chat)

        chk_opt = QCheckBox(tr("Open System Optimizer now (Encrypted DNS, Safe Tweaks, Temp Clean && Disk TRIM)"))
        chk_opt.setChecked(True)
        lay.addWidget(chk_opt)

        chk_always_admin: QCheckBox | None = None
        if sys.platform == "win32":
            chk_always_admin = QCheckBox(tr("Always open OwlManager76 as Administrator"))
            chk_always_admin.setChecked(self.cfg.always_run_as_admin)
            lay.addWidget(chk_always_admin)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok_btn = btns.button(QDialogButtonBox.StandardButton.Ok)
        cancel_btn = btns.button(QDialogButtonBox.StandardButton.Cancel)
        if ok_btn is not None:
            ok_btn.setText(tr("Apply Choices"))
        if cancel_btn is not None:
            cancel_btn.setText(tr("Skip for Now"))
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        lay.addWidget(btns)

        accepted = dlg.exec() == QDialog.DialogCode.Accepted
        self.cfg.system_setup_prompt_asked = True
        self.cfg.admin_prompt_asked = True
        if accepted:
            want_auto = chk_autostart.isChecked()
            self.cfg.start_with_os = want_auto
            self.cfg.chat_auto_show_in_game = chk_chat.isChecked()
            self.cfg.auto_optimize_on_startup = chk_opt.isChecked()
            if chk_always_admin is not None:
                self.cfg.always_run_as_admin = chk_always_admin.isChecked()
                if hasattr(self, "chk_always_admin"):
                    self.chk_always_admin.setChecked(self.cfg.always_run_as_admin)
            try:
                set_autostart(want_auto)
            except Exception as exc:
                emit("WARN", f"Could not update auto-startup: {exc}")
            if hasattr(self, "chk_start_os"):
                self.chk_start_os.setChecked(want_auto)
            if hasattr(self, "_tray_autostart_act") and self._tray_autostart_act is not None:
                self._tray_autostart_act.blockSignals(True)
                self._tray_autostart_act.setChecked(want_auto)
                self._tray_autostart_act.blockSignals(False)
            if self._chat_widget is not None:
                self._chat_widget._auto_show_in_game = self.cfg.chat_auto_show_in_game
                self._chat_widget.chk_auto_show.blockSignals(True)
                self._chat_widget.chk_auto_show.setChecked(self.cfg.chat_auto_show_in_game)
                self._chat_widget.chk_auto_show.blockSignals(False)
        save_config(self.cfg)
        if accepted and chk_opt.isChecked():
            target = "win_optimizer" if sys.platform == "win32" else "linux"
            self._select_view(target)

    def _check_disk_health_async(self) -> None:
        if self._quitting:
            return
        threshold = float(self.cfg.disk_alert_threshold_percent or 80)
        extra = [Path(self.cfg.game_data_dir)] if self.cfg.game_data_dir else []

        def _done(alerts: list[DiskUsageAlert]) -> None:
            if self._quitting or not alerts:
                return
            summary = ", ".join(f"{a.drive} {a.used_percent:.0f}% ({a.free_gb:.1f} GB free)" for a in alerts[:4])
            self.lbl_disk_alert.setText(
                tr(
                    "Disk usage over {thr:.0f}%: {drives}. Clean temp files, run SSD TRIM, or loosen up disk space?",
                    thr=threshold,
                    drives=summary,
                )
            )
            self.disk_alert_banner.setVisible(True)
            emit("WARN", f"[Disk Health] Over {threshold:.0f}% usage: {summary}")

        run_async(lambda: check_disk_usage_alerts(threshold, extra), _done, on_err=lambda _e: None)

    def _open_disk_remediation(self, action: str) -> None:
        if sys.platform == "win32":
            self._select_view("win_optimizer")
            self.win_optimizer_page.open_storage_action(action)
        else:
            self._select_view("linux")
            self._set_status(tr("Review Linux storage & cache cleanup commands in Linux Optimizer."), "info")

    # ── Mod updates ─────────────────────────────────────────────────────────

    def _set_auto_check_mod_updates(self, enabled: bool) -> None:
        self.cfg.auto_check_mod_updates = enabled
        if hasattr(self, "chk_upd_mods"):
            self.chk_upd_mods.setChecked(enabled)
        save_config(self.cfg)

    def _auto_check_mod_updates(self) -> None:
        if self.isVisible() and Path(self.cfg.game_data_dir).is_dir():
            self._check_mod_updates(self._update_mod_banner)

    def _auto_check_tool_updates(self) -> None:
        if not self.isVisible() or not self.cfg.auto_check_tool_updates:
            return

        def _done(results: list) -> None:
            upd = [st for st in results if st.update_available and st.remote is not None]
            if upd:
                names = ", ".join(f"{st.spec.name} {st.remote.version_tag}" for st in upd)
                self._set_status(tr("Tool updates available: {names}", names=names))

        self.tools_page.check_all_updates(silent=True, on_done=_done)

    def _check_mod_updates(self, on_done: Callable[[], None]) -> None:
        """Compare the installed mods with Nexus Mods in the background, then call on_done."""
        data_dir = Path(self.cfg.game_data_dir)
        order = list(self._load_order)
        key = self.cfg.effective_api_key()
        skipped = dict(self.cfg.skipped_mod_updates)

        def _work() -> ModUpdateReport:
            return check_mod_updates(
                get_embedded_mod_db(), data_dir, order, load_mod_registry(), api_key=key, skipped=skipped
            )

        def _ok(report: ModUpdateReport) -> None:
            self._mod_update_report = report
            if not self._order_dirty:
                self._render_load_order_list()
            on_done()

        def _err(exc: Exception) -> None:
            emit("WARN", f"Mod update check failed: {exc}")
            self._mod_update_report = ModUpdateReport(errors=[str(exc)])
            on_done()

        self.runner.start(_work, _ok, _err)

    def _update_mod_banner(self) -> None:
        report = self._mod_update_report
        updates = report.updates if report else []
        if updates:
            names = ", ".join(u.name for u in updates[:3]) + ("…" if len(updates) > 3 else "")
            text = tr("New versions for {count} of your mods: {names}", count=len(updates), names=names)
        elif report and report.database and report.database.stale:
            text = tr("A newer mod list is available: {count} new or changed mods.", count=report.database.changed_mods)
        else:
            text = ""
        self.lbl_mod_update_banner.setText(text)
        self.mod_update_banner.setVisible(bool(text))

    def _mod_update_for(self, mod_id: int) -> ModUpdate | None:
        report = self._mod_update_report
        return next((u for u in report.updates if u.mod_id == mod_id), None) if report else None

    def _drop_mod_updates(self, mod_ids: set[int]) -> None:
        if self._mod_update_report is None or not mod_ids:
            return
        self._mod_update_report.updates = [u for u in self._mod_update_report.updates if u.mod_id not in mod_ids]
        if not self.mod_update_banner.isHidden():
            self._update_mod_banner()

    def _forget_installed_mod_updates(self) -> None:
        """Drop the alert for mods that were installed again since the last check."""
        report = self._mod_update_report
        if report is not None and report.updates:
            self._drop_mod_updates(
                {r.nexus_mod_id for r in load_mod_registry() if r.installed_at > report.checked_at}
            )

    def _show_updates_dialog(self, check: bool = False) -> None:
        dlg = UpdatesDialog(self)
        if check and Path(self.cfg.game_data_dir).is_dir():
            dlg.check_mods()
        dlg.exec()

    def _get_mod_updates(self, updates: list[ModUpdate]) -> None:
        """Download and install the chosen updates through the usual Nexus flow."""
        if not updates:
            return
        key = self.cfg.effective_api_key()
        if not key:
            self._prompt_open_mods_in_browser(
                [u.mod_id for u in updates],
                game="fallout76",
                file_id_map={u.mod_id: u.newest.file_id for u in updates if u.exact},
            )
        elif all(u.exact for u in updates):
            self._download_selected_pairs([(u.mod_id, u.newest.file_id) for u in updates], "fallout76", key)
        else:
            self._run_batch_download([u.mod_id for u in updates], None, game="fallout76")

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
        self.btn_update_pill.setText(tr("↑ Update v{version}", version=display_version(manifest.version)))
        self.btn_update_pill.setVisible(True)
        self.lbl_update_banner.setText(
            tr("Update available: OwlManager76 v{version} (installed: v{app_version})", version=display_version(manifest.version), app_version=VERSION_NAME)
        )
        self.btn_banner_skip.setEnabled(not manifest.mandatory)
        self.update_banner.setVisible(True)
        self._set_updater_status(
            tr("Update v{version} available via {endpoint_used} (current v{app_version})", version=display_version(manifest.version), endpoint_used=endpoint_used, app_version=VERSION_NAME)
        )

    def _remind_update_available(self, manifest: UpdateManifest) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(tr("Update Available — OwlManager76 v{version}", version=display_version(manifest.version)))
        box.setText(tr("OwlManager76 v{version} is available (installed: v{app_version}).", version=display_version(manifest.version), app_version=VERSION_NAME))
        summary = (manifest.changelog or "").strip()
        if len(summary) > 220:
            summary = summary[:217].rstrip() + "..."
        info = f"{summary}\n\n" if summary else ""
        info += tr("Would you like to review the changelog and install it now?")
        box.setInformativeText(info)
        btn_view = box.addButton(tr("View && Install"), QMessageBox.ButtonRole.AcceptRole)
        btn_later = box.addButton(tr("Remind Later"), QMessageBox.ButtonRole.RejectRole)
        btn_skip = (
            box.addButton(tr("Skip This Version"), QMessageBox.ButtonRole.DestructiveRole)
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
                # The banner is enough while another window waits for an answer.
                if self.isVisible() and QApplication.activeModalWidget() is None:
                    self._remind_update_available(res.manifest)
            else:
                self._show_update_dialog(res.manifest)
        elif res.manifest:
            self._latest_update = None
            self.btn_update_pill.setVisible(False)
            self.update_banner.setVisible(False)
            msg = tr("Up to date (v{app_version}) — checked via {endpoint_used}", app_version=VERSION_NAME, endpoint_used=res.endpoint_used)
            self._set_updater_status(msg)
            if not silent:
                QMessageBox.information(self, tr("No Updates"), msg)
            elif (
                (not self.cfg.system_setup_prompt_asked or (sys.platform == "win32" and not self.cfg.admin_prompt_asked))
                and "--minimized" not in sys.argv
            ):
                self._setup_prompt_timer.start(600)
        else:
            detail = "\n".join(res.errors[:4]) or tr("No endpoints responded.")
            self._set_updater_status(tr("Update server unreachable (check Activity Log)."))
            if not silent:
                eps_label = ", ".join(endpoints or self._current_update_endpoints())
                QMessageBox.warning(
                    self,
                    tr("Update Check Failed"),
                    tr("Could not reach update servers ({eps_label}):\n\n{detail}", eps_label=eps_label, detail=detail),
                )
            elif (
                (not self.cfg.system_setup_prompt_asked or (sys.platform == "win32" and not self.cfg.admin_prompt_asked))
                and "--minimized" not in sys.argv
            ):
                self._setup_prompt_timer.start(600)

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
            self._run_bg(_work, _done, tr("Checking for OwlManager76 updates..."))

    def _show_update_dialog(self, manifest: UpdateManifest) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("OwlManager76 Update — v{version}", version=display_version(manifest.version)))
        dlg.setMinimumWidth(480)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(10)

        head = QLabel(tr("New version available: v{version}  (installed: v{app_version})", version=display_version(manifest.version), app_version=VERSION_NAME))
        head.setObjectName("sectionTitle")
        lay.addWidget(head)

        meta = QLabel(
            tr(
                "Source: {endpoint_used}  •  Channel: {channel}  •  "
                "Size: {state}\n"
                "SHA-256: {state2}",
                endpoint_used=manifest.endpoint_used, channel=manifest.channel, state=_format_bytes(manifest.size_bytes) if manifest.size_bytes else tr('unknown'), state2=(manifest.sha256[:20] + '...') if manifest.sha256 else tr('none'),
            )
        )
        meta.setObjectName("mutedLabel")
        meta.setWordWrap(True)
        lay.addWidget(meta)

        notes = QPlainTextEdit(manifest.changelog or tr("No release notes provided."))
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
        b_skip = QPushButton(tr("Skip This Version"))
        b_later = QPushButton(tr("Later"))
        b_install = QPushButton(tr("Download && Install"))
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
            b_later.setText(tr("Cancel"))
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
                report(100, tr("Backing up & applying update..."))
                return apply_update(zip_path, app_root=app_root, new_version=manifest.version, current_version=__version__)

            def _ok(res) -> None:
                st_lbl.setText(tr("Updated {files_updated} file(s). Restarting...", files_updated=res.files_updated))
                if res.helper_script:
                    QMessageBox.information(
                        dlg,
                        tr("Update Staged"),
                        tr("OwlManager76 v{applied_version} is staged and ready.\nClick OK to apply and restart.", applied_version=display_version(res.applied_version)),
                    )
                    launch_detached_helper(res.helper_script)
                    dlg.accept()
                    QApplication.quit()
                    return
                ans = QMessageBox.question(
                    dlg,
                    tr("Update Installed"),
                    tr(
                        "OwlManager76 v{applied_version} installed ({files_updated} file(s)).\n"
                        "Backup: {state}\n\nRestart now?",
                        applied_version=display_version(res.applied_version), files_updated=res.files_updated, state=res.backup_path.name if res.backup_path else tr('none'),
                    ),
                )
                dlg.accept()
                if ans == QMessageBox.StandardButton.Yes:
                    restart_application()
                    QApplication.quit()

            def _err(exc: Exception) -> None:
                b_install.setEnabled(True)
                b_later.setText(tr("Close"))
                st_lbl.setText(tr("Failed: {exc}", exc=exc))
                QMessageBox.critical(dlg, tr("Update Failed"), str(exc))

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
            QMessageBox.information(self, tr("No Backups"), tr("No pre-update backup archives found yet."))
            return
        latest = backups[0]
        ans = QMessageBox.question(
            self,
            tr("Rollback Update?"),
            tr("Restore files from {name}?\nOwlManager76 will close and start again.", name=latest.name)
            if is_windows_app()
            else tr("Restore files from {name}?\nYou should restart OwlManager76 afterward.", name=latest.name),
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        app_root = _app_root()
        try:
            if is_windows_app():
                launch_detached_helper(prepare_windows_rollback(latest, app_root))
                QApplication.quit()
                return
            count = rollback_from_backup(latest, app_root)
        except Exception as exc:
            QMessageBox.critical(self, tr("Rollback Failed"), str(exc))
            return
        QMessageBox.information(self, tr("Rollback Complete"), tr("Restored {count} file(s) from {name}.", count=count, name=latest.name))

    # ── View: ACTIVITY LOG ──────────────────────────────────────────────────

    def _show_live_log_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("OwlManager76 Activity Log — {name}", name=LOG_FILE.name))
        dlg.resize(860, 520)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)
        txt = QPlainTextEdit()
        txt.setReadOnly(True)
        txt.setFont(mono_font(9))
        lines = [line for _lvl, line in self._log_entries] or [line for _lvl, line in get_recent_log_lines()]
        txt.setPlainText("\n".join(lines))
        lay.addWidget(txt, 1)
        brow = QHBoxLayout()
        b_cp = QPushButton(tr("Copy All"))
        b_cp.clicked.connect(lambda: QApplication.clipboard().setText(txt.toPlainText()))
        b_op = QPushButton(tr("Open Log File"))
        b_op.clicked.connect(lambda: self._open_path(LOG_FILE))
        b_cl = QPushButton(tr("Close"))
        b_cl.clicked.connect(dlg.accept)
        brow.addWidget(b_cp)
        brow.addWidget(b_op)
        brow.addStretch(1)
        brow.addWidget(b_cl)
        lay.addLayout(brow)
        dlg.exec()

    def _export_log_dialog(self) -> None:
        out_p, _ = QFileDialog.getSaveFileName(
            self,
            tr("Export Activity Log"),
            str(get_downloads_dir() / f"owlmanager76_diag_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.log"),
            tr("Log files (*.log *.txt)"),
        )
        if not out_p:
            return
        try:
            if LOG_FILE.is_file():
                shutil.copy2(LOG_FILE, out_p)
            else:
                Path(out_p).write_text(self.log_view.toPlainText(), encoding="utf-8")
            emit("OK", f"Exported diagnostic log to {out_p}")
            QMessageBox.information(self, tr("Log Exported"), tr("Saved diagnostic log:\n{out_p}", out_p=out_p))
        except Exception as exc:
            emit_exception("Failed exporting diagnostic log", exc)
            QMessageBox.critical(self, tr("Export Failed"), str(exc))

    def _build_log_view(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        self._section_header(lay, tr("Activity log"), tr("Saved to {LOG_FILE}", LOG_FILE=LOG_FILE))
        lay = self._page_body

        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Level:")))
        self.log_level_combo = TrComboBox()
        self.log_level_combo.addItems(["All Levels (DEBUG+)", "INFO+", "WARN+", "ERROR Only"])
        self.log_level_combo.currentTextChanged.connect(lambda _t: self._rerender_log_view())
        top.addWidget(self.log_level_combo)
        self.log_search = QLineEdit()
        self.log_search.setPlaceholderText(tr("Filter log lines (module, mod ID, error, path)..."))
        self.log_search.setClearButtonEnabled(True)
        self.log_search.textChanged.connect(lambda _t: self._rerender_log_view())
        top.addWidget(self.log_search, 1)
        b_clr = QPushButton(tr("Clear"))
        b_clr.clicked.connect(lambda: (self._log_entries.clear(), self.log_view.clear()))
        top.addWidget(b_clr)
        b_cp = QPushButton(tr("Copy All"))
        b_cp.clicked.connect(lambda: QApplication.clipboard().setText(self.log_view.toPlainText()))
        top.addWidget(b_cp)
        b_exp = QPushButton(tr("Export Log..."))
        b_exp.clicked.connect(self._export_log_dialog)
        top.addWidget(b_exp)
        b_op = QPushButton(tr("Open Log File"))
        b_op.clicked.connect(lambda: self._open_path(LOG_FILE))
        top.addWidget(b_op)
        lay.addLayout(top)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFont(mono_font(9))
        lay.addWidget(self.log_view, 1)

        self._views["log"] = page
        self.stack.addWidget(page)

    # ── Tutorial ────────────────────────────────────────────────────────────

    def greet(self) -> None:
        """Called once per start of the app, before the window shows: the tutorial the first time, later maybe a donation."""
        self._first_start = not self.cfg.tutorial_seen
        QTimer.singleShot(300, self.show_tutorial if self._first_start else self.ask_for_support)

    def show_tutorial(self) -> None:
        dlg = TutorialDialog(self)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        # Queued, so that the tutorial is gone before the next window opens.
        dlg.finished.connect(lambda _r: QTimer.singleShot(0, partial(self._tutorial_closed, dlg.mode, dlg.open_preset)))
        dlg.open()

    def _tutorial_closed(self, mode: str | None, open_preset: bool) -> None:
        first, self._first_start = self._first_start, False
        self.cfg.tutorial_seen = True
        try:
            save_config(self.cfg)
            if mode and mode != self.cfg.ui_mode:
                self._apply_ui_mode(mode)
        except OSError as exc:
            emit("WARN", f"Could not save the tutorial settings: {exc}")
        if open_preset:
            self._apply_recommended_easy_preset()
        if first:
            self._maybe_prompt_startup_update_consent()

    # ── Donations ───────────────────────────────────────────────────────────

    def _show_support_dialog(self, asking: bool = False) -> None:
        dlg = SupportDialog(self, asking)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dlg.open()

    def ask_for_support(self) -> None:
        """Called once per start of the app."""
        today = _dt.date.today()
        if not should_ask(self.cfg, today):
            return
        self.cfg.support_tweaks_applied = False
        self.cfg.support_asked_on = today.isoformat()
        self._save_support_state()
        self._show_support_dialog(asking=True)

    def stop_asking_for_support(self) -> None:
        if self.cfg.support_ask:
            self.cfg.support_ask = False
            self._save_support_state()

    def _note_tweaks_applied(self) -> None:
        """Lets the next start ask for a donation."""
        if self.cfg.support_ask and not self.cfg.support_tweaks_applied:
            self.cfg.support_tweaks_applied = True
            self._save_support_state()

    def _save_support_state(self) -> None:
        try:
            save_config(self.cfg)
        except OSError as exc:
            emit("WARN", f"Could not save the donation settings: {exc}")

    def _show_sound_dialog(self) -> None:
        try:
            from .sound_ui import SoundDialog
        except ImportError as exc:  # Qt can't load its sound library, for example on Windows N
            emit_exception("The sound library is missing", exc)
            QMessageBox.warning(self, tr("Sound"), tr("Windows can't load the sound library: {exc}", exc=exc))
            return
        SoundDialog(self).exec()

    def _open_path(self, path: Path) -> None:
        if path.is_file() or path.is_dir():
            open_path_cross_platform(path)
        else:
            QMessageBox.information(self, tr("Missing"), tr("File not found:\n{path}", path=path))

    # ── Tray Icon, Floating Chat, Sensors, RAM Cleaner & Elevation ─────────

    def _init_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        assets = Path(__file__).resolve().parent.parent / "assets"
        icon_file = assets / "owlmanager76.png"
        if not icon_file.is_file():
            icon_file = assets / "owlmanager76.ico"
        icon = QIcon(str(icon_file)) if icon_file.is_file() else self.windowIcon()
        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip(f"OwlManager76 {VERSION_NAME}")
        menu = QMenu(self)
        menu.addAction(tr("Show OwlManager76")).triggered.connect(self._restore_from_tray)
        menu.addAction(tr("Toggle Floating Chat")).triggered.connect(self._toggle_floating_chat)
        menu.addAction(tr("Free RAM Now")).triggered.connect(self._free_ram_async)
        self._tray_sensors_act = menu.addAction(tr("Sensors: --"))
        self._tray_sensors_act.triggered.connect(self._log_sensors_now)
        self._tray_autostart_act = menu.addAction(tr("Run on startup"))
        self._tray_autostart_act.setCheckable(True)
        self._tray_autostart_act.setChecked(self.cfg.start_with_os or is_autostart_enabled())
        self._tray_autostart_act.toggled.connect(self._on_tray_autostart_toggled)
        menu.addSeparator()
        menu.addAction(tr("Quit")).triggered.connect(self._quit_app)
        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: self._restore_from_tray()
            if reason == QSystemTrayIcon.ActivationReason.DoubleClick
            else None
        )
        tray.show()
        self._tray = tray

    def _on_tray_autostart_toggled(self, checked: bool) -> None:
        want = bool(checked)
        try:
            set_autostart(want)
        except Exception as exc:
            if hasattr(self, "_tray_autostart_act") and self._tray_autostart_act is not None:
                self._tray_autostart_act.blockSignals(True)
                self._tray_autostart_act.setChecked(not want)
                self._tray_autostart_act.blockSignals(False)
            emit_exception("Could not update OS auto-startup setting", exc)
            self._set_status(tr("Error: {exc}", exc=exc), "error")
            return
        self.cfg.start_with_os = want
        try:
            save_config(self.cfg)
        except Exception as exc:
            emit_exception("Could not save auto-startup preference", exc)
        if hasattr(self, "chk_start_os"):
            self.chk_start_os.blockSignals(True)
            self.chk_start_os.setChecked(want)
            self.chk_start_os.blockSignals(False)
        self._set_status(
            tr("Run on startup enabled.") if want else tr("Run on startup disabled."),
            "ok",
        )

    def _notify_tray(self, text: str) -> None:
        if self._tray is not None:
            self._tray.showMessage("OwlManager76", text, QSystemTrayIcon.MessageIcon.Information, 3500)

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_app(self) -> None:
        self._quitting = True
        self.close()

    def _ensure_chat_widget(self) -> FloatingChatWidget:
        if self._chat_widget is None:
            def _save_chat(nick: str, room: str, pw: str, ep: str, opacity: int) -> None:
                self.cfg.chat_nickname = nick
                self.cfg.chat_room = room
                self.cfg.chat_passphrase = pw
                self.cfg.chat_endpoint = ep
                self.cfg.chat_opacity = opacity
                try:
                    save_config(self.cfg)
                except Exception:
                    pass

            def _save_ingame(auto_show: bool, auto_fade: bool) -> None:
                self.cfg.chat_auto_show_in_game = auto_show
                self.cfg.chat_auto_fade = auto_fade
                try:
                    save_config(self.cfg)
                except Exception:
                    pass

            self._chat_widget = FloatingChatWidget(
                endpoint=self.cfg.chat_endpoint or "https://f76.online",
                room=self.cfg.chat_room or "appalachia",
                passphrase=self.cfg.chat_passphrase or "",
                nickname=self.cfg.chat_nickname or "",
                opacity=self.cfg.chat_opacity or 92,
                auto_show_in_game=self.cfg.chat_auto_show_in_game,
                auto_fade=self.cfg.chat_auto_fade,
                ini_path=Path(self.cfg.ini_path) if self.cfg.ini_path else None,
                on_settings_changed=_save_chat,
                on_in_game_changed=_save_ingame,
            )
            if hasattr(self, "pal"):
                self._chat_widget.set_palette(self.pal)
        return self._chat_widget

    def _toggle_floating_chat(self) -> None:
        cw = self._ensure_chat_widget()
        if cw.isVisible():
            cw.hide()
        else:
            cw.show()
            cw.raise_()

    def _poll_sensors(self) -> None:
        if self._quitting or self._sensor_polling:
            return
        self._sensor_polling = True

        def _done(snap: SensorSnapshot) -> None:
            self._sensor_polling = False
            line = format_sensor_line(snap)
            if hasattr(self, "btn_sensors"):
                short = f"CPU {snap.cpu_percent:.0f}% • RAM {snap.ram_percent:.0f}%"
                if snap.gpu_temp_c is not None:
                    short += f" • GPU {snap.gpu_temp_c}°C"
                self.btn_sensors.setText(short)
                self.btn_sensors.setToolTip(line)
            if self._tray is not None:
                self._tray.setToolTip(f"OwlManager76 — {short if hasattr(self, 'btn_sensors') else line}")
                if hasattr(self, "_tray_sensors_act"):
                    self._tray_sensors_act.setText(line)
            if self.cfg.log_sensors_enabled or snap.warning:
                emit("WARN" if snap.warning else "INFO", f"[Sensors] {line}")

        def _err(_exc: Exception) -> None:
            self._sensor_polling = False

        run_async(probe_system_sensors, _done, on_err=_err)

    def _log_sensors_now(self) -> None:
        def _done(snap: SensorSnapshot) -> None:
            line = format_sensor_line(snap)
            emit("INFO", f"[Sensors Snapshot] {line}")
            self._set_status(line, "warn" if snap.warning else "ok")

        run_async(probe_system_sensors, _done, on_err=lambda exc: emit_exception("Sensor probe failed", exc))

    def _free_ram_async(self) -> None:
        self.btn_free_ram.setEnabled(False)
        self._set_status(tr("Freeing idle RAM..."), "busy")

        def _done(res) -> None:
            self.btn_free_ram.setEnabled(True)
            msg = tr("RAM freed: {freed} MB ({used}/{total} MB used)", freed=res.freed_mb, used=res.after_used_mb, total=res.total_mb)
            self._set_status(msg, "ok")
            if self._tray is not None and not self.isVisible():
                self._notify_tray(msg)

        def _err(exc: Exception) -> None:
            self.btn_free_ram.setEnabled(True)
            emit_exception("Free RAM failed", exc)
            self._set_status(tr("Error: {exc}", exc=exc), "error")

        run_async(free_ram, _done, on_err=_err)

    def _offer_elevate_relaunch(self) -> None:
        if is_process_elevated():
            return
        ans = QMessageBox.question(
            self,
            tr("Administrator Rights"),
            tr("Relaunch OwlManager76 with Administrator privileges?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if ans == QMessageBox.StandardButton.Yes and relaunch_as_admin():
            self._quit_app()

    def closeEvent(self, event) -> None:
        if not self._quitting and self.cfg.minimize_to_tray and self._tray is not None:
            self.hide()
            self._notify_tray(tr("OwlManager76 is still running in the system tray."))
            event.ignore()
            return
        if hasattr(self, "_sensor_init_timer"):
            self._sensor_init_timer.stop()
        if hasattr(self, "_sensor_timer"):
            self._sensor_timer.stop()
        if hasattr(self, "_setup_prompt_timer"):
            self._setup_prompt_timer.stop()
        if hasattr(self, "_disk_check_timer"):
            self._disk_check_timer.stop()
        if hasattr(self, "_easy_cards_timer"):
            self._easy_cards_timer.stop()
        self._quitting = True
        self._cancel_thumb_jobs()
        if hasattr(self, "_view_jobs"):
            self._view_jobs.cancel()
        if hasattr(self, "gallery_page"):
            self.gallery_page.shutdown()
        if self._chat_widget is not None:
            self._chat_widget.shutdown()
        if self._tray is not None:
            self._tray.hide()
        if hasattr(self, "crash_guard_page"):
            self.crash_guard_page.shutdown()
        from PyQt6.QtCore import QThreadPool

        QThreadPool.globalInstance().waitForDone(500)
        super().closeEvent(event)

    def _launch_active_game(self) -> None:
        if sys.platform == "win32" and self.cfg.crash_guard_watch_on_launch and hasattr(self, "crash_guard_page"):
            self.crash_guard_page.ensure_watch_started()
        prof = self.cfg.active_profile()
        url = prof.launch_url if prof else default_launch_url(self.cfg.game_edition)
        if not url and sys.platform != "win32":
            url = default_launch_url("linux_proton")
        if url:
            safe_open_url(url)
            self._set_status(tr("Launching {edition_label}...", edition_label=self._edition_label(self.cfg.game_edition)), "ok")
            return
        if sys.platform == "win32":
            exe = Path(self.cfg.game_data_dir).parent / "Fallout76.exe"
            if exe.is_file():
                open_path_cross_platform(exe)
                return
            QMessageBox.information(self, tr("Launch"), tr("Launch Game Pass via the Xbox app or set a launch URL in Settings."))
        else:
            QMessageBox.information(self, tr("Launch"), tr("Launch Fallout 76 through Steam (Proton) or set a launch URL in Settings."))


_main_window: OwlManager76Window | None = None


def keep_main_window(window: OwlManager76Window) -> None:
    """Hold the only reference that keeps the current window alive."""
    global _main_window
    _main_window = window
