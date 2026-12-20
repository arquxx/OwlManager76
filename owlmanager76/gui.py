"""Tkinter desktop GUI for OwlManager76."""

from __future__ import annotations

import os
import sys
import threading
import tkinter as tk
import uuid
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any, Callable

from . import __version__
from .archive_extract import install_mod_archive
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
    save_config,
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
from .profile_icons import TEMPLATE_SPECS, import_custom_icon, load_profile_icon
from .paths import open_path_cross_platform
from .splash import StartupSplash
from .ini_manager import (
    BASIC_TWEAKS,
    apply_ini_overrides,
    find_unlisted_archives,
    get_ini_value,
    is_file_readonly,
    parse_ini_sections,
    read_archive_list,
    remove_game_archives,
    remove_missing_archives,
    set_file_readonly,
    write_archive_list,
)
from .ini_knowledge import INI_RULES, evaluate_ini_status, lookup_rule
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
    list_mod_files,
    parse_mod_input,
    stream_download,
    validate_user,
)
from .theme import LABEL_TO_MODE, THEME_LABELS, THEME_MODES, ThemePalette, apply_theme, status_colors, tier_colors


CHECK_ON = "☑"
CHECK_OFF = "☐"


def _format_bytes(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


class OwlManager76App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"OwlManager76 v{__version__} — Fallout 76 Mod & BA2 Manager")
        self.root.geometry("1220x740")
        self.root.minsize(920, 600)
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "owlmanager76.ico"
        if icon_path.is_file():
            try:
                self.root.iconbitmap(default=str(icon_path))
            except tk.TclError:
                pass

        self.cfg: AppConfig = load_config()
        self._nexus_files: list[ModFileInfo] = []
        self._current_mod: tuple[str, int] | None = None
        self._load_order: list[str] = []
        self._browse_items: dict[str, ModSummary] = {}
        self._browse_raw_items: list[ModSummary] = []
        self._checked_browse_ids: set[int] = set()
        self._checked_file_ids: set[int] = set()
        self._browse_offset: int = 0
        self._browse_total: int = 0
        self._categories_loaded: bool = False
        self._browse_sort_dir: str = "DESC"
        self._active_palette: ThemePalette | None = None
        self._tweaks_target: str = "custom"  # "custom" | "prefs"
        self._order_dirty: bool = False
        self._tk_icon_refs: dict[str, Any] = {}

        self.status_var = tk.StringVar(value="Ready.")
        self.edition_badge_var = tk.StringVar(value=self._edition_label(self.cfg.game_edition))
        self.mods_pill_var = tk.StringVar(value="0 BA2s")
        self.theme_var = tk.StringVar(value=THEME_LABELS.get((self.cfg.theme or "system").lower(), "System"))
        self._active_lens: str = "all"
        self._lens_buttons: dict[str, ttk.Button] = {}
        self._section_rules: list[tk.Frame] = []
        self._tweak_vars: list[tuple[str, str, str, tk.BooleanVar, tk.StringVar]] = []
        self._build_ui()
        self._install_log_and_exception_hooks()
        self._apply_current_theme()
        self._set_status("Ready.", "ok")
        emit("INFO", f"OwlManager76 v{__version__} started | edition={self._edition_label(self.cfg.game_edition)} | log={LOG_FILE}")
        emit("INFO", f"Data dir: {self.cfg.game_data_dir or '(not set)'} | INI: {self.cfg.ini_path}")
        self._refresh_load_order()
        self._refresh_ini_tweaks()
        self._refresh_ba2_list()
        self._run_browse(reset_page=True, fetch_categories=True)
        self._refresh_home_cards()

    @staticmethod
    def _edition_label(edition: str) -> str:
        return EDITION_LABELS.get((edition or "").lower(), "Steam")

    def _install_log_and_exception_hooks(self) -> None:
        def ui_sink(level: str, line: str) -> None:
            self.root.after(0, lambda lv=level, ln=line: self._append_log_line(lv, ln))

        set_ui_sink(ui_sink)

        def on_tk_exc(exc_type: type[BaseException], exc_val: BaseException, exc_tb: Any) -> None:
            emit_exception("UI callback error", exc_val)
            self.status_var.set(f"Error: {exc_val}")
            messagebox.showerror("OwlManager76 Error", str(exc_val))

        self.root.report_callback_exception = on_tk_exc  # type: ignore[method-assign]
        sys.excepthook = lambda t, v, tb: emit_exception("Unhandled exception", v)

    def _set_status(self, text: str, level: str = "info") -> None:
        self.status_var.set(text)
        if not hasattr(self, "status_dot") or self._active_palette is None:
            return
        sc = status_colors(self._active_palette)
        color = {
            "ok": sc["OK"],
            "busy": self._active_palette.accent,
            "warn": sc["WARN"],
            "error": sc["ERROR"],
        }.get(level, self._active_palette.fg_muted)
        self.status_dot.configure(fg=color)

    def _run_bg(self, fn: Callable[[], Any], on_ok: Callable[[Any], None], label: str) -> None:
        self._set_status(label, "busy")
        self.root.configure(cursor="watch")
        emit("INFO", label)

        def worker() -> None:
            try:
                result = fn()
            except Exception as exc:
                emit_exception(label, exc)
                self.root.after(0, lambda e=exc: self._on_bg_error(e))
            else:
                self.root.after(0, lambda r=result: (self.root.configure(cursor=""), self._set_status("Ready.", "ok"), on_ok(r)))

        threading.Thread(target=worker, daemon=True).start()

    def _on_bg_error(self, exc: Exception) -> None:
        self.root.configure(cursor="")
        self._set_status(f"Error: {exc}", "error")
        messagebox.showerror("OwlManager76 Error", f"{exc}\n\nDetails logged to Activity Log &:\n{LOG_FILE}")

    def _build_section_header(self, parent: ttk.Frame, title: str, subtitle: str) -> None:
        hdr = ttk.Frame(parent)
        hdr.pack(fill=tk.X, pady=(0, 8))
        row = ttk.Frame(hdr)
        row.pack(fill=tk.X)
        ttk.Label(row, text=title, style="SectionTitle.TLabel").pack(side=tk.LEFT)
        ttk.Label(row, text=f"   {subtitle}", style="SectionSub.TLabel").pack(side=tk.LEFT, pady=(3, 0))
        rule = tk.Frame(hdr, height=2)
        rule.pack(fill=tk.X, pady=(4, 0))
        self._section_rules.append(rule)

    def _build_ui(self) -> None:
        # ── Quick Configuration (#546) Shell: Collapsible Left Sidebar + Fluid Workspace ──
        self._nav_collapsed = False
        self._active_view = "home"
        self._nav_defs: list[tuple[str, str, str]] = [
            ("home", "⌂", "HOME"),
            ("browse", "⌕", "BROWSE MODS"),
            ("nexus", "⬇", "DOWNLOADER"),
            ("ini", "≡", "LOAD ORDER"),
            ("tweaks", "⊞", "INI TWEAKS"),
            ("ba2", "◫", "BA2 STUDIO"),
            ("linux", "◈", "LINUX / VULKAN"),
            ("settings", "⚙", "SETTINGS"),
            ("log", "▤", "ACTIVITY LOG"),
        ]
        self._nav_buttons: dict[str, tuple[tk.Frame, tk.Label, tk.Label]] = {}
        self._home_cards: list[tuple[tk.Frame, tk.Label, tk.Label, tk.Label]] = []
        self._views: dict[str, ttk.Frame] = {}

        self.shell = tk.Frame(self.root)
        self.shell.pack(fill=tk.BOTH, expand=True)

        # Left vertical navigation rail (220px expanded / 56px collapsed)
        self.sidebar = tk.Frame(self.shell, width=220)
        self.sidebar.pack(side=tk.LEFT, fill=tk.Y)
        self.sidebar.pack_propagate(False)

        self.sb_top = tk.Frame(self.sidebar, padx=8, pady=10)
        self.sb_top.pack(fill=tk.X)
        self.sb_toggle_btn = tk.Label(self.sb_top, text="☰", font=("Segoe UI Bold", 13), padx=8, pady=2, cursor="hand2")
        self.sb_toggle_btn.pack(side=tk.LEFT)
        self.sb_toggle_btn.bind("<Button-1>", lambda _e: self._toggle_sidebar())
        self.sb_brand = tk.Label(self.sb_top, text="OWLMANAGER76", font=("Segoe UI Black", 11))
        self.sb_brand.pack(side=tk.LEFT, padx=(6, 0))

        self.sb_divider = tk.Frame(self.sidebar, height=2)
        self.sb_divider.pack(fill=tk.X, pady=(0, 6))

        self.sb_nav_wrap = tk.Frame(self.sidebar)
        self.sb_nav_wrap.pack(fill=tk.BOTH, expand=True)
        for key, icon, label in self._nav_defs:
            row = tk.Frame(self.sb_nav_wrap, height=38, cursor="hand2")
            row.pack(fill=tk.X, pady=1)
            row.pack_propagate(False)
            ic_lbl = tk.Label(row, text=icon, font=("Segoe UI", 12), width=3, anchor="center", cursor="hand2")
            ic_lbl.pack(side=tk.LEFT, padx=(6, 2))
            tx_lbl = tk.Label(row, text=label, font=("Segoe UI Semibold", 10), anchor="w", cursor="hand2")
            tx_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(2, 8))
            for w in (row, ic_lbl, tx_lbl):
                w.bind("<Button-1>", lambda _e, k=key: self._select_view(k))
                w.bind("<Enter>", lambda _e, k=key: self._on_nav_hover(k, True))
                w.bind("<Leave>", lambda _e, k=key: self._on_nav_hover(k, False))
            self._nav_buttons[key] = (row, ic_lbl, tx_lbl)

        # Bottom-pinned profile switcher & PLAY button inside sidebar
        self.sb_footer = tk.Frame(self.sidebar, padx=8, pady=10)
        self.sb_footer.pack(fill=tk.X, side=tk.BOTTOM)
        self.sb_ver_lbl = tk.Label(self.sb_footer, text=f"v{__version__}  •  QC2 DESIGN", font=("Segoe UI Semibold", 8))
        self.sb_ver_lbl.pack(anchor="w", pady=(0, 6))
        sb_prof_row = tk.Frame(self.sb_footer)
        sb_prof_row.pack(fill=tk.X, pady=(0, 6))
        self.sb_prof_icon_lbl = tk.Label(sb_prof_row, bd=0, cursor="hand2")
        self.sb_prof_icon_lbl.pack(side=tk.LEFT, padx=(0, 8))
        self.sb_prof_icon_lbl.bind("<Button-1>", lambda _e: self._select_view("settings"))
        self._sb_prof_row = sb_prof_row
        self.profile_var = tk.StringVar()
        self.profile_combo = ttk.Combobox(sb_prof_row, textvariable=self.profile_var, state="readonly", width=13)
        self.profile_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.profile_combo.bind("<<ComboboxSelected>>", self._on_header_profile_changed)
        self.sb_launch_btn = ttk.Button(self.sb_footer, text="▶  LAUNCH GAME", style="Accent.TButton", command=self._launch_active_game)
        self.sb_launch_btn.pack(fill=tk.X)

        # Right side: compact header bar + 2px gold stripe + view container + status bar
        self.right_col = tk.Frame(self.shell)
        self.right_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.header_bar = tk.Frame(self.right_col, padx=16, pady=9)
        self.header_bar.pack(fill=tk.X)
        left_hdr = tk.Frame(self.header_bar)
        left_hdr.pack(side=tk.LEFT, fill=tk.Y)
        title_row = tk.Frame(left_hdr)
        title_row.pack(anchor="w")
        self.hdr_title = tk.Label(title_row, text="OWLMANAGER76", font=("Segoe UI Black", 14))
        self.hdr_title.pack(side=tk.LEFT)
        self.hdr_ver = tk.Label(title_row, text=f"v{__version__}", font=("Segoe UI Semibold", 8), padx=6, pady=1)
        self.hdr_ver.pack(side=tk.LEFT, padx=(8, 0), pady=(2, 0))
        self.hdr_sub = tk.Label(
            left_hdr,
            text="Fallout 76 Quick Config Shell  •  Nexus Downloader  •  BA2 & INI Suite",
            font=("Segoe UI", 9),
        )
        self.hdr_sub.pack(anchor="w")

        right_hdr = tk.Frame(self.header_bar)
        right_hdr.pack(side=tk.RIGHT)
        self.hdr_prof_icon_lbl = tk.Label(right_hdr, bd=0, cursor="hand2")
        self.hdr_prof_icon_lbl.pack(side=tk.LEFT, padx=(0, 8))
        self.hdr_prof_icon_lbl.bind("<Button-1>", lambda _e: self._select_view("settings"))
        self.hdr_pill_mods = tk.Label(right_hdr, textvariable=self.mods_pill_var, font=("Segoe UI Semibold", 9), padx=10, pady=4)
        self.hdr_pill_mods.pack(side=tk.LEFT, padx=(0, 6))
        self.hdr_pill_ed = tk.Label(right_hdr, textvariable=self.edition_badge_var, font=("Segoe UI Semibold", 9), padx=10, pady=4)
        self.hdr_pill_ed.pack(side=tk.LEFT)
        self._hdr_containers = (self.header_bar, left_hdr, title_row, right_hdr)
        self.header_stripe = tk.Frame(self.right_col, height=2)
        self.header_stripe.pack(fill=tk.X)

        self.view_host = ttk.Frame(self.right_col)
        self.view_host.pack(fill=tk.BOTH, expand=True)

        self.tab_home = ttk.Frame(self.view_host, padding=16)
        self.tab_browse = ttk.Frame(self.view_host, padding=12)
        self.tab_nexus = ttk.Frame(self.view_host, padding=12)
        self.tab_ini = ttk.Frame(self.view_host, padding=12)
        self.tab_tweaks = ttk.Frame(self.view_host, padding=12)
        self.tab_ba2 = ttk.Frame(self.view_host, padding=12)
        self.tab_linux = ttk.Frame(self.view_host, padding=12)
        self.tab_settings = ttk.Frame(self.view_host, padding=12)
        self.tab_log = ttk.Frame(self.view_host, padding=12)

        self._views = {
            "home": self.tab_home,
            "browse": self.tab_browse,
            "nexus": self.tab_nexus,
            "ini": self.tab_ini,
            "tweaks": self.tab_tweaks,
            "ba2": self.tab_ba2,
            "linux": self.tab_linux,
            "settings": self.tab_settings,
            "log": self.tab_log,
        }

        self._build_home_tab()
        self._build_browse_tab()
        self._build_nexus_tab()
        self._build_ini_tab()
        self._build_tweaks_tab()
        self._build_ba2_tab()
        self._build_linux_tab()
        self._build_settings_tab()
        self._build_log_tab()
        self._refresh_profile_selectors()
        self._select_view("home")

        status_bar = ttk.Frame(self.right_col, padding=(12, 4, 12, 7))
        status_bar.pack(fill=tk.X)
        self.status_dot = tk.Label(status_bar, text="●", font=("Segoe UI", 10))
        self.status_dot.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Label(status_bar, textvariable=self.status_var, anchor="w").pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(status_bar, textvariable=self.edition_badge_var, style="Muted.TLabel").pack(side=tk.LEFT, padx=(8, 10))
        ttk.Label(status_bar, text="Theme:", style="Muted.TLabel").pack(side=tk.LEFT, padx=(4, 4))
        theme_quick = ttk.Combobox(
            status_bar,
            textvariable=self.theme_var,
            values=[THEME_LABELS[m] for m in THEME_MODES],
            state="readonly",
            width=13,
        )
        theme_quick.pack(side=tk.LEFT)
        theme_quick.bind("<<ComboboxSelected>>", self._on_theme_changed)

    def _toggle_sidebar(self) -> None:
        self._nav_collapsed = not self._nav_collapsed
        self.sidebar.configure(width=56 if self._nav_collapsed else 220)
        if self._nav_collapsed:
            self.sb_brand.pack_forget()
            self.sb_footer.pack_forget()
            for _row, _ic, tx in self._nav_buttons.values():
                tx.pack_forget()
        else:
            self.sb_brand.pack(side=tk.LEFT, padx=(6, 0))
            self.sb_footer.pack(fill=tk.X, side=tk.BOTTOM)
            for _row, _ic, tx in self._nav_buttons.values():
                tx.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(2, 8))

    def _select_view(self, key: str) -> None:
        if key not in self._views:
            return
        self._active_view = key
        for v in self._views.values():
            v.pack_forget()
        self._views[key].pack(fill=tk.BOTH, expand=True)
        self._refresh_nav_styles()
        if key == "home":
            self._refresh_home_cards()

    def _on_nav_hover(self, key: str, entering: bool) -> None:
        if self._active_palette is None or key == self._active_view:
            return
        pal = self._active_palette
        bg = pal.nav_hover_bg if entering else pal.nav_bg
        fg = "#FFFFFF" if (entering and pal.is_dark) else pal.nav_fg
        row, ic, tx = self._nav_buttons[key]
        row.configure(bg=bg)
        ic.configure(bg=bg, fg=fg)
        tx.configure(bg=bg, fg=fg)

    def _refresh_nav_styles(self) -> None:
        if self._active_palette is None:
            return
        pal = self._active_palette
        for key, (row, ic, tx) in self._nav_buttons.items():
            is_act = key == self._active_view
            bg = pal.nav_active_bg if is_act else pal.nav_bg
            fg = pal.nav_active_fg if is_act else pal.nav_fg
            row.configure(bg=bg)
            ic.configure(bg=bg, fg=fg)
            tx.configure(bg=bg, fg=fg, font=("Segoe UI Bold", 10) if is_act else ("Segoe UI Semibold", 10))

    def _build_home_tab(self) -> None:
        self._build_section_header(
            self.tab_home,
            "WELCOME TO OWLMANAGER76",
            "Quick Configuration (#546) shell • Live health snapshot • One-click workflows",
        )
        grid = ttk.Frame(self.tab_home)
        grid.pack(fill=tk.X, pady=(6, 12))
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        self.home_prof_val = tk.StringVar(value="—")
        self.home_prof_sub = tk.StringVar(value="—")
        self.home_mods_val = tk.StringVar(value="—")
        self.home_mods_sub = tk.StringVar(value="—")
        self.home_ini_val = tk.StringVar(value="—")
        self.home_ini_sub = tk.StringVar(value="—")
        self.home_ba2_val = tk.StringVar(value="—")
        self.home_ba2_sub = tk.StringVar(value="—")

        specs = [
            (0, 0, "ACTIVE PROFILE", self.home_prof_val, self.home_prof_sub),
            (0, 1, "LOAD ORDER HEALTH", self.home_mods_val, self.home_mods_sub),
            (1, 0, "INI HEALTH AUDIT", self.home_ini_val, self.home_ini_sub),
            (1, 1, "DATA ARCHIVES", self.home_ba2_val, self.home_ba2_sub),
        ]
        for r, c, heading, v_main, v_sub in specs:
            card = tk.Frame(grid, padx=16, pady=14, highlightthickness=1)
            card.grid(row=r, column=c, sticky="nsew", padx=6, pady=6)
            h_lbl = tk.Label(card, text=heading, font=("Segoe UI Semibold", 9), anchor="w")
            h_lbl.pack(anchor="w")
            m_lbl = tk.Label(card, textvariable=v_main, font=("Segoe UI Black", 18), anchor="w")
            m_lbl.pack(anchor="w", pady=(4, 2))
            s_lbl = tk.Label(card, textvariable=v_sub, font=("Segoe UI", 9), anchor="w", wraplength=390, justify="left")
            s_lbl.pack(anchor="w")
            self._home_cards.append((card, h_lbl, m_lbl, s_lbl))

        actions = ttk.LabelFrame(self.tab_home, text="Quick Actions", padding=12)
        actions.pack(fill=tk.X, padx=6, pady=(4, 0))
        ttk.Button(actions, text="★  Browse Rising Stars", style="Accent.TButton", command=lambda: (self._select_view("browse"), self._apply_lens("rising"))).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(actions, text="⊞  Inspect INI Tweaks", command=lambda: self._select_view("tweaks")).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(actions, text="≡  Manage Load Order", command=lambda: self._select_view("ini")).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(actions, text="◫  BA2 Studio", command=lambda: self._select_view("ba2")).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(actions, text="◈  Linux / Vulkan", command=lambda: self._select_view("linux")).pack(side=tk.LEFT)

    def _refresh_home_cards(self) -> None:
        if not hasattr(self, "home_prof_val"):
            return
        prof = self.cfg.active_profile()
        ed_lbl = self._edition_label(self.cfg.game_edition)
        data_dir = Path(self.cfg.game_data_dir)
        has_esm = (data_dir / "SeventySix.esm").is_file()
        self.home_prof_val.set(prof.name if prof else ed_lbl)
        self.home_prof_sub.set(f"{ed_lbl}  •  SeventySix.esm: {'Found' if has_esm else 'Missing'}\n{data_dir}")

        present = {p.name.lower() for p in list_ba2_files(data_dir)} if data_dir.is_dir() else set()
        missing = sum(1 for x in self._load_order if present and x.lower() not in present)
        self.home_mods_val.set(f"{len(self._load_order)} Active BA2s")
        self.home_mods_sub.set(f"{missing} missing from Data/" if missing else "All enabled archives present in Data/")

        counts = {"OPTIMAL": 0, "DEFAULT": 0, "WARN": 0, "RISK": 0}
        secs = getattr(self, "_cached_ini_sections", {})
        for sec, kv in secs.items():
            for k, v in kv.items():
                st, _, _ = evaluate_ini_status(sec, k, v)
                if st in counts:
                    counts[st] += 1
        self.home_ini_val.set(f"{counts['OPTIMAL']} Optimal")
        self.home_ini_sub.set(f"WARN: {counts['WARN']}  •  RISK: {counts['RISK']}  •  DEFAULT: {counts['DEFAULT']}  ({len(INI_RULES)} rules)")

        ba2_count = len(present)
        self.home_ba2_val.set(f"{ba2_count} Files in Data/")
        self.home_ba2_sub.set(f"INI: {Path(self.cfg.ini_path).name}")

    def _apply_current_theme(self) -> None:
        self._active_palette = apply_theme(
            self.root,
            self.cfg.theme,
            listboxes=(self.order_listbox, self.ba2_listbox),
            texts=(self.ba2_detail, self.log_text),
        )
        self._apply_semantic_colors()

    def _on_theme_changed(self, _event: Any = None) -> None:
        raw_label = self.theme_var.get().strip()
        chosen = LABEL_TO_MODE.get(raw_label, raw_label.lower())
        if chosen not in THEME_MODES:
            chosen = "system"
        self.cfg.theme = chosen
        self._active_palette = apply_theme(
            self.root,
            chosen,
            listboxes=(self.order_listbox, self.ba2_listbox),
            texts=(self.ba2_detail, self.log_text),
        )
        self._apply_semantic_colors()
        save_config(self.cfg)
        self._set_status(f"Theme switched to {THEME_LABELS[chosen]}.", "ok")

    def _apply_semantic_colors(self) -> None:
        if self._active_palette is None:
            return
        pal = self._active_palette
        for box in getattr(self, "_hdr_containers", ()):
            box.configure(bg=pal.header_bg)
        if hasattr(self, "hdr_title"):
            self.hdr_title.configure(bg=pal.header_bg, fg=pal.accent)
            self.hdr_sub.configure(bg=pal.header_bg, fg=pal.header_fg if not pal.is_dark else pal.fg_muted)
            self.hdr_ver.configure(bg=pal.pill_bg, fg=pal.accent_secondary)
            self.hdr_pill_mods.configure(bg=pal.pill_bg, fg=pal.header_fg)
            self.hdr_pill_ed.configure(bg=pal.accent, fg=pal.accent_fg)
            self.hdr_prof_icon_lbl.configure(bg=pal.header_bg)
            self.header_stripe.configure(bg=pal.accent)
        if hasattr(self, "status_dot"):
            self.status_dot.configure(bg=pal.bg, fg=status_colors(pal)["OK"])
        for rule in self._section_rules:
            rule.configure(bg=pal.accent)
        self._update_lens_styles()
        if hasattr(self, "sidebar"):
            for w in (self.sidebar, self.sb_top, self.sb_nav_wrap, self.sb_footer, self._sb_prof_row, self.sb_prof_icon_lbl, self.sb_brand, self.sb_toggle_btn, self.sb_ver_lbl):
                w.configure(bg=pal.nav_bg)
            self.sb_brand.configure(fg=pal.accent)
            self.sb_toggle_btn.configure(fg=pal.nav_fg)
            self.sb_ver_lbl.configure(fg=pal.fg_muted)
            self.sb_divider.configure(bg=pal.accent)
            self.shell.configure(bg=pal.bg)
            self.right_col.configure(bg=pal.bg)
            self._refresh_nav_styles()
        self._refresh_target_ini_badges()
        self._refresh_active_profile_icons()
        for card, h_lbl, m_lbl, s_lbl in getattr(self, "_home_cards", ()):
            card.configure(bg=pal.card_bg, highlightbackground=pal.border)
            h_lbl.configure(bg=pal.card_bg, fg=pal.accent)
            m_lbl.configure(bg=pal.card_bg, fg=pal.fg)
            s_lbl.configure(bg=pal.card_bg, fg=pal.fg_muted)
        if hasattr(self, "browse_tree"):
            for tier_name, color in tier_colors(pal).items():
                self.browse_tree.tag_configure(f"tier_{tier_name}", foreground=color)
        sc = status_colors(pal)
        if hasattr(self, "nexus_tree"):
            for cat in ("MAIN", "UPDATE", "OPTIONAL", "OLD_VERSION"):
                self.nexus_tree.tag_configure(f"cat_{cat}", foreground=sc[cat])
        if hasattr(self, "log_text"):
            for lvl in ("DEBUG", "INFO", "OK", "WARN", "ERROR"):
                self.log_text.tag_configure(f"lvl_{lvl}", foreground=sc[lvl])
        if hasattr(self, "ba2_detail"):
            for sev in ("ERROR", "WARN", "INFO"):
                self.ba2_detail.tag_configure(f"sev_{sev}", foreground=sc[sev])
        if hasattr(self, "tweaks_tree"):
            self.tweaks_tree.tag_configure("st_OPTIMAL", foreground=sc["OK"])
            self.tweaks_tree.tag_configure("st_DEFAULT", foreground=sc["MAIN"])
            self.tweaks_tree.tag_configure("st_WARN", foreground=sc["WARN"])
            self.tweaks_tree.tag_configure("st_RISK", foreground=sc["ERROR"])
            self.tweaks_tree.tag_configure("st_CUSTOM", foreground=pal.fg_muted)
            self.tweaks_tree.tag_configure("st_SEC", foreground=pal.accent)
        self._color_missing_load_order_items()

    def _update_lens_styles(self) -> None:
        for key, btn in self._lens_buttons.items():
            btn.configure(style="LensActive.TButton" if key == self._active_lens else "Lens.TButton")
        if self._active_palette is None or not hasattr(self, "browse_tree"):
            return
        for tier_name, color in tier_colors(self._active_palette).items():
            self.browse_tree.tag_configure(f"tier_{tier_name}", foreground=color)

    # ── Tab 0: Browse Mods (GraphQL v2) ─────────────────────────────────────

    _UPDATED_CHOICES: dict[str, int] = {
        "Any time": 0,
        "Last 7 days": 7,
        "Last 30 days": 30,
        "Last 90 days": 90,
        "Last year": 365,
    }

    _COL_TO_SORT: dict[str, str] = {
        "name": "Name (A-Z)",
        "endorsements": "Most Endorsed",
        "rate": "Endorsements / Month",
        "ratio": "Endorsement Ratio %",
        "downloads": "Most Downloaded",
        "size": "Largest Size",
        "updated": "Recently Updated",
    }

    def _build_browse_tab(self) -> None:
        self._build_section_header(
            self.tab_browse,
            "DISCOVER MODS",
            "Live Nexus GraphQL v2 • Velocity & ratio lenses • Obsolete/2y+ filtered by default",
        )
        row1 = ttk.Frame(self.tab_browse)
        row1.pack(fill=tk.X, pady=(0, 4))

        ttk.Label(row1, text="Search:").pack(side=tk.LEFT)
        self.browse_query_var = tk.StringVar()
        q_entry = ttk.Entry(row1, textvariable=self.browse_query_var, width=28)
        q_entry.pack(side=tk.LEFT, padx=(4, 6), fill=tk.X, expand=True)
        q_entry.bind("<Return>", lambda _e: self._run_browse(reset_page=True))

        self.browse_desc_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(row1, text="In desc", variable=self.browse_desc_var).pack(side=tk.LEFT, padx=(0, 8))

        ttk.Label(row1, text="Author:").pack(side=tk.LEFT)
        self.browse_author_var = tk.StringVar()
        a_entry = ttk.Entry(row1, textvariable=self.browse_author_var, width=14)
        a_entry.pack(side=tk.LEFT, padx=(4, 8))
        a_entry.bind("<Return>", lambda _e: self._run_browse(reset_page=True))

        ttk.Label(row1, text="Category:").pack(side=tk.LEFT)
        self.browse_category_var = tk.StringVar(value="All Categories")
        self.browse_category_combo = ttk.Combobox(
            row1,
            textvariable=self.browse_category_var,
            values=["All Categories"],
            state="readonly",
            width=24,
        )
        self.browse_category_combo.pack(side=tk.LEFT, padx=(4, 8))
        self.browse_category_combo.bind("<<ComboboxSelected>>", lambda _e: self._run_browse(reset_page=True))

        ttk.Label(row1, text="Sort:").pack(side=tk.LEFT)
        self.browse_sort_var = tk.StringVar(value="Most Endorsed")
        sort_combo = ttk.Combobox(
            row1,
            textvariable=self.browse_sort_var,
            values=list(SORT_OPTIONS.keys()) + list(LOCAL_SORT_OPTIONS),
            state="readonly",
            width=20,
        )
        sort_combo.pack(side=tk.LEFT, padx=(4, 4))
        sort_combo.bind("<<ComboboxSelected>>", self._on_sort_combo_change)

        self.btn_sort_dir = ttk.Button(row1, text="DESC", width=5, command=self._toggle_sort_dir)
        self.btn_sort_dir.pack(side=tk.LEFT)

        row2 = ttk.Frame(self.tab_browse)
        row2.pack(fill=tk.X, pady=(0, 6))

        ttk.Label(row2, text="Min Endorse:").pack(side=tk.LEFT)
        self.browse_min_end_var = tk.StringVar(value="0")
        ttk.Entry(row2, textvariable=self.browse_min_end_var, width=7).pack(side=tk.LEFT, padx=(4, 8))

        ttk.Label(row2, text="Min DLs:").pack(side=tk.LEFT)
        self.browse_min_dl_var = tk.StringVar(value="0")
        ttk.Entry(row2, textvariable=self.browse_min_dl_var, width=8).pack(side=tk.LEFT, padx=(4, 8))

        ttk.Label(row2, text="Updated:").pack(side=tk.LEFT)
        self.browse_updated_var = tk.StringVar(value="Any time")
        upd_combo = ttk.Combobox(
            row2,
            textvariable=self.browse_updated_var,
            values=list(self._UPDATED_CHOICES.keys()),
            state="readonly",
            width=13,
        )
        upd_combo.pack(side=tk.LEFT, padx=(4, 8))
        upd_combo.bind("<<ComboboxSelected>>", lambda _e: self._run_browse(reset_page=True))

        self.browse_hide_adult_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            row2,
            text="Hide Adult",
            variable=self.browse_hide_adult_var,
            command=lambda: self._run_browse(reset_page=True),
        ).pack(side=tk.LEFT, padx=(0, 6))

        self.browse_direct_only_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            row2,
            text="Direct DL only",
            variable=self.browse_direct_only_var,
            command=lambda: self._run_browse(reset_page=True),
        ).pack(side=tk.LEFT, padx=(0, 6))

        self.browse_hide_obsolete_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            row2,
            text="Hide Obsolete / 2y+",
            variable=self.browse_hide_obsolete_var,
            command=lambda: self._run_browse(reset_page=True),
        ).pack(side=tk.LEFT, padx=(0, 10))

        ttk.Button(row2, text="Reset", command=self._reset_browse_filters).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(row2, text="Search", command=lambda: self._run_browse(reset_page=True)).pack(side=tk.RIGHT)

        row3 = ttk.Frame(self.tab_browse)
        row3.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(row3, text="Lens:", style="Muted.TLabel").pack(side=tk.LEFT, padx=(0, 4))
        for lens_key, lens_label in (
            ("all", "All"),
            ("rising", "Rising Stars"),
            ("gems", "Hidden Gems"),
            ("active_giants", "Active Giants"),
            ("classics", "Classics"),
        ):
            btn = ttk.Button(
                row3,
                text=lens_label,
                style="LensActive.TButton" if lens_key == self._active_lens else "Lens.TButton",
                command=lambda k=lens_key: self._apply_lens(k),
            )
            btn.pack(side=tk.LEFT, padx=2)
            self._lens_buttons[lens_key] = btn

        ttk.Label(row3, text="Tier:").pack(side=tk.LEFT, padx=(14, 4))
        self.browse_tier_var = tk.StringVar(value="All Tiers")
        tier_combo = ttk.Combobox(
            row3,
            textvariable=self.browse_tier_var,
            values=list(TIER_OPTIONS),
            state="readonly",
            width=14,
        )
        tier_combo.pack(side=tk.LEFT)
        tier_combo.bind("<<ComboboxSelected>>", lambda _e: self._render_browse_rows())

        tree_frame = ttk.Frame(self.tab_browse)
        tree_frame.pack(fill=tk.BOTH, expand=True)

        cols = ("check", "mod_id", "tier", "name", "category", "author", "endorsements", "rate", "ratio", "downloads", "updated")
        self.browse_tree = ttk.Treeview(tree_frame, columns=cols, show="headings", height=13)
        headers = [
            ("check", "✓", 32, "center"),
            ("mod_id", "ID", 50, "e"),
            ("tier", "Standing", 96, "center"),
            ("name", "Name", 224, "w"),
            ("category", "Category", 126, "w"),
            ("author", "Author", 94, "w"),
            ("endorsements", "Endorse", 62, "e"),
            ("rate", "End/Mo", 58, "e"),
            ("ratio", "End%", 52, "e"),
            ("downloads", "Downloads", 72, "e"),
            ("updated", "Updated", 78, "center"),
        ]
        self._browse_header_labels: dict[str, str] = {}
        for col, label, width, anchor in headers:
            self._browse_header_labels[col] = label
            if col == "check":
                self.browse_tree.heading(col, text=label, command=self._toggle_all_browse_checks)
            elif col in self._COL_TO_SORT:
                self.browse_tree.heading(col, text=label, command=lambda c=col: self._sort_by_column(c))
            else:
                self.browse_tree.heading(col, text=label)
            self.browse_tree.column(col, width=width, anchor=anchor)

        yscroll = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.browse_tree.yview)
        self.browse_tree.configure(yscrollcommand=yscroll.set)
        self.browse_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        yscroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.browse_tree.bind("<<TreeviewSelect>>", self._on_browse_select)
        self.browse_tree.bind("<Button-1>", self._on_browse_click)
        self.browse_tree.bind("<space>", self._on_browse_space)
        self.browse_tree.bind("<Return>", lambda _e: self._load_selected_into_downloader())
        self.browse_tree.bind("<Double-1>", lambda _e: self._load_selected_into_downloader())

        preview = ttk.LabelFrame(self.tab_browse, text="Mod Summary", padding=6)
        preview.pack(fill=tk.X, pady=(6, 4))
        self.browse_summary_var = tk.StringVar(value="Select a mod to view its summary. Double-click to load files in Nexus Downloader.")
        ttk.Label(preview, textvariable=self.browse_summary_var, wraplength=960, justify="left").pack(anchor="w")

        footer = ttk.Frame(self.tab_browse)
        footer.pack(fill=tk.X)

        self.btn_prev_page = ttk.Button(footer, text="< Prev", command=lambda: self._change_page(-1))
        self.btn_prev_page.pack(side=tk.LEFT)
        self.browse_page_var = tk.StringVar(value="Page 1 / 1 (0 mods)")
        ttk.Label(footer, textvariable=self.browse_page_var, width=28, anchor="center").pack(side=tk.LEFT, padx=6)
        self.btn_next_page = ttk.Button(footer, text="Next >", command=lambda: self._change_page(1))
        self.btn_next_page.pack(side=tk.LEFT)

        ttk.Label(footer, text="Per page:").pack(side=tk.LEFT, padx=(12, 4))
        self.browse_page_size_var = tk.StringVar(value="30")
        ps_combo = ttk.Combobox(footer, textvariable=self.browse_page_size_var, values=["20", "30", "50", "80"], state="readonly", width=4)
        ps_combo.pack(side=tk.LEFT)
        ps_combo.bind("<<ComboboxSelected>>", lambda _e: self._run_browse(reset_page=True))

        self.btn_dl_checked_browse = ttk.Button(
            footer,
            text="Download Checked (0)",
            command=self._download_checked_browse_mods,
        )
        self.btn_dl_checked_browse.pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(footer, text="Clear", width=5, command=self._clear_browse_checks).pack(side=tk.RIGHT, padx=(2, 0))
        ttk.Button(footer, text="All", width=4, command=self._check_all_visible_browse).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(footer, text="Load Files -> Downloader", command=self._load_selected_into_downloader).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(footer, text="Open on Nexus", command=self._open_selected_on_nexus).pack(side=tk.RIGHT)

    def _on_sort_combo_change(self, _event: Any = None) -> None:
        chosen = self.browse_sort_var.get()
        if chosen in LOCAL_SORT_OPTIONS:
            self._browse_sort_dir = "DESC"
            self.btn_sort_dir.configure(text=self._browse_sort_dir)
            self._render_browse_rows()
            return
        _, default_dir = SORT_OPTIONS.get(chosen, ("endorsements", "DESC"))
        self._browse_sort_dir = default_dir
        self.btn_sort_dir.configure(text=self._browse_sort_dir)
        self._run_browse(reset_page=True)

    def _toggle_sort_dir(self) -> None:
        self._browse_sort_dir = "ASC" if self._browse_sort_dir == "DESC" else "DESC"
        self.btn_sort_dir.configure(text=self._browse_sort_dir)
        if self.browse_sort_var.get() in LOCAL_SORT_OPTIONS:
            self._render_browse_rows()
        else:
            self._run_browse(reset_page=True)

    def _sort_by_column(self, col: str) -> None:
        sort_label = self._COL_TO_SORT.get(col)
        if not sort_label:
            return
        if self.browse_sort_var.get() == sort_label:
            self._browse_sort_dir = "ASC" if self._browse_sort_dir == "DESC" else "DESC"
        else:
            self.browse_sort_var.set(sort_label)
            self._browse_sort_dir = "DESC" if sort_label in LOCAL_SORT_OPTIONS else SORT_OPTIONS[sort_label][1]
        self.btn_sort_dir.configure(text=self._browse_sort_dir)
        if sort_label in LOCAL_SORT_OPTIONS:
            self._render_browse_rows()
        else:
            self._run_browse(reset_page=True)

    def _apply_lens(self, lens: str) -> None:
        """One-click discovery presets separating classics from fast-rising active mods."""
        self._active_lens = lens
        self._update_lens_styles()
        self._browse_sort_dir = "DESC"
        self.btn_sort_dir.configure(text="DESC")
        if lens == "all":
            self.browse_updated_var.set("Any time")
            self.browse_min_end_var.set("0")
            self.browse_tier_var.set("All Tiers")
            self.browse_sort_var.set("Most Endorsed")
            self.browse_hide_obsolete_var.set(True)
            self.browse_page_size_var.set("30")
        elif lens == "rising":
            self.browse_updated_var.set("Last 90 days")
            self.browse_min_end_var.set("15")
            self.browse_tier_var.set("Rising Star")
            self.browse_sort_var.set("Momentum (Rising)")
            self.browse_hide_obsolete_var.set(True)
            self.browse_page_size_var.set("80")
        elif lens == "gems":
            self.browse_updated_var.set("Last year")
            self.browse_min_end_var.set("15")
            self.browse_tier_var.set("Hidden Gem")
            self.browse_sort_var.set("Endorsement Ratio %")
            self.browse_hide_obsolete_var.set(True)
            self.browse_page_size_var.set("80")
        elif lens == "active_giants":
            self.browse_updated_var.set("Last year")
            self.browse_min_end_var.set("1000")
            self.browse_tier_var.set("Active Giant")
            self.browse_sort_var.set("Most Endorsed")
            self.browse_hide_obsolete_var.set(True)
            self.browse_page_size_var.set("50")
        elif lens == "classics":
            self.browse_updated_var.set("Any time")
            self.browse_min_end_var.set("1000")
            self.browse_tier_var.set("Classic Giant")
            self.browse_sort_var.set("Most Endorsed")
            self.browse_hide_obsolete_var.set(False)
            self.browse_page_size_var.set("50")
        self._run_browse(reset_page=True)

    def _reset_browse_filters(self) -> None:
        self.browse_query_var.set("")
        self.browse_desc_var.set(False)
        self.browse_author_var.set("")
        self.browse_category_var.set("All Categories")
        self.browse_tier_var.set("All Tiers")
        self.browse_sort_var.set("Most Endorsed")
        self._browse_sort_dir = "DESC"
        self.btn_sort_dir.configure(text="DESC")
        self.browse_min_end_var.set("0")
        self.browse_min_dl_var.set("0")
        self.browse_updated_var.set("Any time")
        self.browse_hide_adult_var.set(True)
        self.browse_hide_obsolete_var.set(True)
        self.browse_direct_only_var.set(False)
        self._run_browse(reset_page=True)

    def _parse_int_field(self, raw: str) -> int:
        cleaned = raw.strip().replace(",", "")
        if not cleaned:
            return 0
        try:
            return max(0, int(cleaned))
        except ValueError:
            return 0

    def _change_page(self, delta: int) -> None:
        page_size = self._parse_int_field(self.browse_page_size_var.get()) or 30
        new_offset = self._browse_offset + delta * page_size
        if new_offset < 0 or new_offset >= max(1, self._browse_total):
            return
        self._browse_offset = new_offset
        self._run_browse(reset_page=False)

    def _run_browse(self, reset_page: bool = False, fetch_categories: bool = False) -> None:
        if reset_page:
            self._browse_offset = 0

        page_size = self._parse_int_field(self.browse_page_size_var.get()) or 30
        cat_raw = self.browse_category_var.get()
        category = cat_raw.split(" (", 1)[0].strip() if cat_raw else "All Categories"
        min_end = self._parse_int_field(self.browse_min_end_var.get())
        min_dl = self._parse_int_field(self.browse_min_dl_var.get())
        upd_days = self._UPDATED_CHOICES.get(self.browse_updated_var.get(), 0)
        want_cats = fetch_categories or not self._categories_loaded

        server_sort = self.browse_sort_var.get()
        if server_sort in LOCAL_SORT_OPTIONS:
            # Fetch a broad recent/popular pool to rank locally by momentum/rate/ratio
            server_sort = "Recently Updated" if upd_days > 0 else "Most Endorsed"

        kwargs: dict[str, Any] = {
            "game": self.cfg.game_domain,
            "query": self.browse_query_var.get(),
            "search_description": self.browse_desc_var.get(),
            "author": self.browse_author_var.get(),
            "category": category,
            "min_endorsements": min_end,
            "min_downloads": min_dl,
            "updated_within_days": upd_days,
            "hide_adult": self.browse_hide_adult_var.get(),
            "hide_obsolete": self.browse_hide_obsolete_var.get(),
            "direct_download_only": self.browse_direct_only_var.get(),
            "sort_label": server_sort,
            "sort_direction": self._browse_sort_dir if self.browse_sort_var.get() not in LOCAL_SORT_OPTIONS else "DESC",
            "offset": self._browse_offset,
            "count": page_size,
            "include_categories": want_cats,
            "api_key": self.cfg.effective_api_key(),
        }

        def on_ok(res: BrowseResult) -> None:
            self._browse_total = res.total_count
            self._browse_raw_items = res.items
            if res.categories:
                self._categories_loaded = True
                sorted_cats = sorted(res.categories.items(), key=lambda kv: kv[1], reverse=True)
                values = ["All Categories"] + [f"{k} ({v})" for k, v in sorted_cats]
                self.browse_category_combo.configure(values=values)

            shown = self._render_browse_rows()
            total_pages = max(1, (res.total_count + page_size - 1) // page_size)
            cur_page = (self._browse_offset // page_size) + 1
            self.browse_page_var.set(f"Page {cur_page} / {total_pages} ({res.total_count:,} mods)")
            self.btn_prev_page.configure(state=tk.NORMAL if cur_page > 1 else tk.DISABLED)
            self.btn_next_page.configure(state=tk.NORMAL if cur_page < total_pages else tk.DISABLED)
            self.status_var.set(f"Browse: showing {shown} / {len(res.items)} fetched (of {res.total_count:,} {self.cfg.game_domain} mods).")

        self._run_bg(lambda: browse_mods(**kwargs), on_ok, "Browsing Nexus Mods...")

    def _render_browse_rows(self) -> int:
        tier_filter = self.browse_tier_var.get()
        rows = [m for m in self._browse_raw_items if tier_filter == "All Tiers" or m.tier == tier_filter]

        sort_label = self.browse_sort_var.get()
        reverse = self._browse_sort_dir != "ASC"
        if sort_label == "Momentum (Rising)":
            rows.sort(key=lambda m: m.momentum_score, reverse=reverse)
        elif sort_label == "Endorsements / Month":
            rows.sort(key=lambda m: m.endorse_per_month, reverse=reverse)
        elif sort_label == "Endorsement Ratio %":
            rows.sort(key=lambda m: m.endorse_ratio_pct, reverse=reverse)

        self._browse_items.clear()
        for item in self.browse_tree.get_children():
            self.browse_tree.delete(item)
        for m in rows:
            iid = str(m.mod_id)
            self._browse_items[iid] = m
            mark = CHECK_ON if m.mod_id in self._checked_browse_ids else CHECK_OFF
            self.browse_tree.insert(
                "",
                tk.END,
                iid=iid,
                values=(
                    mark,
                    m.mod_id,
                    m.tier,
                    m.name,
                    m.category,
                    m.author,
                    f"{m.endorsements:,}",
                    m.display_rate,
                    m.display_ratio,
                    f"{m.downloads:,}",
                    m.updated_date,
                ),
                tags=(f"tier_{m.tier}",),
            )
        self._update_browse_check_button()
        self._update_sort_arrows()
        return len(rows)

    def _update_sort_arrows(self) -> None:
        if not hasattr(self, "_browse_header_labels"):
            return
        active_sort = self.browse_sort_var.get()
        arrow = " ▼" if self._browse_sort_dir != "ASC" else " ▲"
        for col, base in self._browse_header_labels.items():
            if col not in self._COL_TO_SORT:
                continue
            text = f"{base}{arrow}" if self._COL_TO_SORT[col] == active_sort else base
            self.browse_tree.heading(col, text=text)

    def _update_browse_check_button(self) -> None:
        if hasattr(self, "btn_dl_checked_browse"):
            self.btn_dl_checked_browse.configure(text=f"Download Checked ({len(self._checked_browse_ids)})")

    def _set_browse_row_check(self, iid: str, checked: bool) -> None:
        try:
            mod_id = int(iid)
        except ValueError:
            return
        if checked:
            self._checked_browse_ids.add(mod_id)
        else:
            self._checked_browse_ids.discard(mod_id)
        if self.browse_tree.exists(iid):
            vals = list(self.browse_tree.item(iid, "values"))
            if vals:
                vals[0] = CHECK_ON if checked else CHECK_OFF
                self.browse_tree.item(iid, values=vals)

    def _on_browse_click(self, event: tk.Event[Any]) -> str | None:
        if self.browse_tree.identify_region(event.x, event.y) != "cell":
            return None
        if self.browse_tree.identify_column(event.x) != "#1":
            return None
        iid = self.browse_tree.identify_row(event.y)
        if not iid:
            return None
        mod_id = int(iid)
        self._set_browse_row_check(iid, mod_id not in self._checked_browse_ids)
        self._update_browse_check_button()
        return "break"

    def _on_browse_space(self, _event: tk.Event[Any]) -> str | None:
        sel = self.browse_tree.selection()
        if not sel:
            return None
        for iid in sel:
            mod_id = int(iid)
            self._set_browse_row_check(iid, mod_id not in self._checked_browse_ids)
        self._update_browse_check_button()
        return "break"

    def _check_all_visible_browse(self) -> None:
        for iid in self.browse_tree.get_children():
            self._set_browse_row_check(iid, True)
        self._update_browse_check_button()

    def _clear_browse_checks(self) -> None:
        self._checked_browse_ids.clear()
        for iid in self.browse_tree.get_children():
            self._set_browse_row_check(iid, False)
        self._update_browse_check_button()

    def _toggle_all_browse_checks(self) -> None:
        children = self.browse_tree.get_children()
        if not children:
            return
        all_checked = all(int(iid) in self._checked_browse_ids for iid in children)
        for iid in children:
            self._set_browse_row_check(iid, not all_checked)
        self._update_browse_check_button()

    def _download_checked_browse_mods(self) -> None:
        if not self._checked_browse_ids:
            messagebox.showinfo("No Mods Checked", "Check one or more mods (click the ✓ column or press Space).")
            return
        mod_ids = sorted(self._checked_browse_ids)
        game = self.cfg.game_domain
        key = self.cfg.effective_api_key()
        downloads_dir = Path(self.cfg.downloads_dir)
        data_dir = Path(self.cfg.game_data_dir)
        ini_path = Path(self.cfg.ini_path)
        auto_install = self.auto_install_var.get()
        self.dl_progress["value"] = 0

        def task() -> tuple[list[str], list[str], list[str]]:
            saved_names: list[str] = []
            installed_all: list[str] = []
            errors: list[str] = []
            total = len(mod_ids)
            for idx, mid in enumerate(mod_ids, start=1):
                self.root.after(0, lambda i=idx, t=total, m=mid: self.status_var.set(f"[{i}/{t}] Resolving latest MAIN file for mod #{m}..."))
                try:
                    files = list_mod_files(key, mid, game)
                    if not files:
                        errors.append(f"#{mid}: no files found")
                        continue
                    main_files = [f for f in files if f.category_name.upper() == "MAIN"]
                    chosen = max(main_files or files, key=lambda f: f.uploaded_timestamp)

                    def prog(done: int, sz: int, i: int = idx, t: int = total, m: int = mid) -> None:
                        pct = (done * 100.0 / sz) if sz > 0 else 0.0
                        overall = ((i - 1) + (pct / 100.0)) * 100.0 / t
                        self.root.after(
                            0,
                            lambda ov=overall, ii=i, tt=t, mm=m, d=done: (
                                self.dl_progress.configure(value=ov),
                                self.status_var.set(f"[{ii}/{tt}] Downloading #{mm}: {_format_bytes(d)}"),
                            ),
                        )

                    url = get_download_url(key, mid, chosen.file_id, game)
                    saved = stream_download(url, downloads_dir, f"{game}_{mid}_{chosen.file_id}.zip", progress_cb=prog)
                    saved_names.append(saved.name)
                    if auto_install and data_dir.is_dir():
                        installed_all.extend(install_mod_archive(saved, data_dir))
                except Exception as exc:
                    errors.append(f"#{mid}: {exc}")

            if auto_install and installed_all:
                current = read_archive_list(ini_path)
                existing_low = {x.lower() for x in current}
                updated = list(current)
                for name in installed_all:
                    if name.lower() not in existing_low:
                        updated.append(name)
                        existing_low.add(name.lower())
                write_archive_list(ini_path, updated, make_backup=True)

            return saved_names, installed_all, errors

        def on_ok(res: tuple[list[str], list[str], list[str]]) -> None:
            saved_names, installed_all, errors = res
            self.dl_progress["value"] = 100
            if installed_all:
                self._refresh_load_order()
                self._refresh_ba2_list()
            lines = [f"Downloaded {len(saved_names)} / {len(mod_ids)} mod(s)."]
            if installed_all:
                lines.append(f"Installed & enabled ({len(installed_all)}): {', '.join(installed_all[:12])}")
            if errors:
                lines.append("Errors:\n" + "\n".join(errors[:8]))
            else:
                self._clear_browse_checks()
            self.status_var.set(f"Batch complete: {len(saved_names)}/{len(mod_ids)} downloaded.")
            messagebox.showinfo("Batch Download Complete", "\n".join(lines))

        self._run_bg(task, on_ok, f"Starting batch download of {len(mod_ids)} mod(s)...")

    def _selected_browse_mod(self) -> ModSummary | None:
        sel = self.browse_tree.selection()
        if not sel:
            return None
        return self._browse_items.get(sel[0])

    def _on_browse_select(self, _event: Any = None) -> None:
        m = self._selected_browse_mod()
        if m is None:
            return
        text = m.summary if m.summary else "(No summary provided)"
        prefix = f"⚠ OBSOLETE: {m.obsolete_reason}\n" if m.obsolete_reason else ""
        self.browse_summary_var.set(
            f"{prefix}[{m.tier}] {m.name} v{m.version} by {m.author}  •  "
            f"{m.display_rate} endorse  •  {m.display_ratio} ratio  •  "
            f"age {m.age_days}d  •  updated {m.days_since_update}d ago  •  "
            f"score {m.momentum_score:.1f}\n{text}"
        )

    def _load_selected_into_downloader(self) -> None:
        m = self._selected_browse_mod()
        if m is None:
            messagebox.showinfo("Select Mod", "Select a mod row first.")
            return
        self.mod_input_var.set(str(m.mod_id))
        self._select_view("nexus")
        self._fetch_mod_files()

    def _open_selected_on_nexus(self) -> None:
        m = self._selected_browse_mod()
        if m is None:
            messagebox.showinfo("Select Mod", "Select a mod row first.")
            return
        webbrowser.open(f"https://www.nexusmods.com/{self.cfg.game_domain}/mods/{m.mod_id}")

    # ── Tab 1: Nexus Downloader ─────────────────────────────────────────────

    def _build_nexus_tab(self) -> None:
        self._build_section_header(
            self.tab_nexus,
            "NEXUS DOWNLOADER",
            "Direct Premium CDN streaming • Batch checkboxes • Auto-extract & INI registration",
        )
        top = ttk.Frame(self.tab_nexus)
        top.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(top, text="Mod ID or Nexus URL:").pack(side=tk.LEFT)
        self.mod_input_var = tk.StringVar()
        entry = ttk.Entry(top, textvariable=self.mod_input_var, width=48)
        entry.pack(side=tk.LEFT, padx=6, fill=tk.X, expand=True)
        entry.bind("<Return>", lambda _e: self._fetch_mod_files())

        ttk.Button(top, text="Fetch Files", command=self._fetch_mod_files).pack(side=tk.LEFT, padx=2)
        ttk.Button(top, text="Validate API", command=self._validate_api).pack(side=tk.LEFT, padx=2)

        cols = ("check", "file_id", "category", "name", "version", "size")
        self.nexus_tree = ttk.Treeview(self.tab_nexus, columns=cols, show="headings", height=16)
        self.nexus_tree.heading("check", text="✓", command=self._toggle_all_file_checks)
        self.nexus_tree.heading("file_id", text="File ID")
        self.nexus_tree.heading("category", text="Category")
        self.nexus_tree.heading("name", text="Name")
        self.nexus_tree.heading("version", text="Version")
        self.nexus_tree.heading("size", text="Size")
        self.nexus_tree.column("check", width=34, anchor="center")
        self.nexus_tree.column("file_id", width=80, anchor="e")
        self.nexus_tree.column("category", width=100, anchor="center")
        self.nexus_tree.column("name", width=430, anchor="w")
        self.nexus_tree.column("version", width=100, anchor="center")
        self.nexus_tree.column("size", width=90, anchor="e")
        self.nexus_tree.pack(fill=tk.BOTH, expand=True)
        self.nexus_tree.bind("<Button-1>", self._on_file_click)
        self.nexus_tree.bind("<space>", self._on_file_space)

        bottom = ttk.Frame(self.tab_nexus)
        bottom.pack(fill=tk.X, pady=(8, 0))

        self.auto_install_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            bottom,
            text="Auto-extract .ba2 to Data & enable in Fallout76Custom.ini",
            variable=self.auto_install_var,
        ).pack(side=tk.LEFT)

        self.dl_progress = ttk.Progressbar(bottom, mode="determinate", length=180)
        self.dl_progress.pack(side=tk.LEFT, padx=10)

        self.btn_dl_checked_files = ttk.Button(bottom, text="Download Checked (0)", command=self._download_selected)
        self.btn_dl_checked_files.pack(side=tk.RIGHT)
        ttk.Button(bottom, text="Clear", width=5, command=self._clear_file_checks).pack(side=tk.RIGHT, padx=(2, 4))
        ttk.Button(bottom, text="All", width=4, command=self._check_all_files).pack(side=tk.RIGHT)

    def _validate_api(self) -> None:
        key = self.cfg.effective_api_key()
        self._run_bg(
            lambda: validate_user(key),
            lambda u: (
                self.status_var.set(
                    f"Authenticated: {u.get('name')} | Premium: {bool(u.get('is_premium'))}"
                ),
                messagebox.showinfo(
                    "Nexus API Validated",
                    f"User: {u.get('name')}\nPremium: {bool(u.get('is_premium'))}\nSupporter: {bool(u.get('is_supporter'))}",
                ),
            ),
            "Validating Nexus Mods API key...",
        )

    def _fetch_mod_files(self) -> None:
        try:
            game, mod_id = parse_mod_input(self.mod_input_var.get(), self.cfg.game_domain)
        except ValueError as exc:
            messagebox.showwarning("Invalid Mod Input", str(exc))
            return

        key = self.cfg.effective_api_key()
        self._current_mod = (game, mod_id)

        def on_ok(files: list[ModFileInfo]) -> None:
            self._nexus_files = files
            self._checked_file_ids.clear()
            for item in self.nexus_tree.get_children():
                self.nexus_tree.delete(item)
            for f in files:
                cat_up = f.category_name.upper()
                tag = f"cat_{cat_up}" if cat_up in ("MAIN", "UPDATE", "OPTIONAL", "OLD_VERSION") else "cat_OPTIONAL"
                self.nexus_tree.insert(
                    "",
                    tk.END,
                    iid=str(f.file_id),
                    values=(CHECK_OFF, f.file_id, f.category_name, f.name, f.version, f.display_size),
                    tags=(tag,),
                )
            self._update_file_check_button()
            emit("OK", f"Loaded {len(files)} file(s) for {game} mod #{mod_id}.")
            self.status_var.set(f"Loaded {len(files)} file(s) for {game} mod #{mod_id}.")

        self._run_bg(lambda: list_mod_files(key, mod_id, game), on_ok, f"Fetching files for mod #{mod_id}...")

    def _update_file_check_button(self) -> None:
        if hasattr(self, "btn_dl_checked_files"):
            self.btn_dl_checked_files.configure(text=f"Download Checked ({len(self._checked_file_ids)})")

    def _set_file_row_check(self, iid: str, checked: bool) -> None:
        try:
            fid = int(iid)
        except ValueError:
            return
        if checked:
            self._checked_file_ids.add(fid)
        else:
            self._checked_file_ids.discard(fid)
        if self.nexus_tree.exists(iid):
            vals = list(self.nexus_tree.item(iid, "values"))
            if vals:
                vals[0] = CHECK_ON if checked else CHECK_OFF
                self.nexus_tree.item(iid, values=vals)

    def _on_file_click(self, event: tk.Event[Any]) -> str | None:
        if self.nexus_tree.identify_region(event.x, event.y) != "cell":
            return None
        if self.nexus_tree.identify_column(event.x) != "#1":
            return None
        iid = self.nexus_tree.identify_row(event.y)
        if not iid:
            return None
        self._set_file_row_check(iid, int(iid) not in self._checked_file_ids)
        self._update_file_check_button()
        return "break"

    def _on_file_space(self, _event: tk.Event[Any]) -> str | None:
        sel = self.nexus_tree.selection()
        if not sel:
            return None
        for iid in sel:
            self._set_file_row_check(iid, int(iid) not in self._checked_file_ids)
        self._update_file_check_button()
        return "break"

    def _check_all_files(self) -> None:
        for iid in self.nexus_tree.get_children():
            self._set_file_row_check(iid, True)
        self._update_file_check_button()

    def _clear_file_checks(self) -> None:
        self._checked_file_ids.clear()
        for iid in self.nexus_tree.get_children():
            self._set_file_row_check(iid, False)
        self._update_file_check_button()

    def _toggle_all_file_checks(self) -> None:
        children = self.nexus_tree.get_children()
        if not children:
            return
        all_checked = all(int(iid) in self._checked_file_ids for iid in children)
        for iid in children:
            self._set_file_row_check(iid, not all_checked)
        self._update_file_check_button()

    def _download_selected(self) -> None:
        if self._current_mod is None:
            messagebox.showinfo("No Mod Loaded", "Fetch a mod first.")
            return
        if self._checked_file_ids:
            file_ids = sorted(self._checked_file_ids)
        else:
            sel = self.nexus_tree.selection()
            if not sel:
                messagebox.showinfo("No File Checked", "Check one or more files (click ✓ or press Space), or select a row.")
                return
            file_ids = [int(sel[0])]

        game, mod_id = self._current_mod
        key = self.cfg.effective_api_key()
        downloads_dir = Path(self.cfg.downloads_dir)
        data_dir = Path(self.cfg.game_data_dir)
        ini_path = Path(self.cfg.ini_path)
        auto_install = self.auto_install_var.get()
        self.dl_progress["value"] = 0

        def task() -> tuple[list[str], list[str], list[str]]:
            saved_names: list[str] = []
            installed_all: list[str] = []
            errors: list[str] = []
            total = len(file_ids)
            for idx, fid in enumerate(file_ids, start=1):
                try:
                    def on_progress(done: int, sz: int, i: int = idx, t: int = total, f: int = fid) -> None:
                        pct = (done * 100.0 / sz) if sz > 0 else 0.0
                        overall = ((i - 1) + (pct / 100.0)) * 100.0 / t
                        self.root.after(
                            0,
                            lambda ov=overall, d=done, s=sz, ii=i, tt=t, ff=f: (
                                self.dl_progress.configure(value=ov),
                                self.status_var.set(
                                    f"[{ii}/{tt}] File #{ff}: {_format_bytes(d)}"
                                    + (f" / {_format_bytes(s)}" if s > 0 else "")
                                ),
                            ),
                        )

                    url = get_download_url(key, mod_id, fid, game)
                    saved = stream_download(url, downloads_dir, f"{game}_{mod_id}_{fid}.zip", progress_cb=on_progress)
                    saved_names.append(saved.name)
                    if auto_install and data_dir.is_dir():
                        installed_all.extend(install_mod_archive(saved, data_dir))
                except Exception as exc:
                    errors.append(f"file #{fid}: {exc}")

            if auto_install and installed_all:
                current = read_archive_list(ini_path)
                existing_low = {x.lower() for x in current}
                updated = list(current)
                for name in installed_all:
                    if name.lower() not in existing_low:
                        updated.append(name)
                        existing_low.add(name.lower())
                write_archive_list(ini_path, updated, make_backup=True)

            return saved_names, installed_all, errors

        def on_ok(res: tuple[list[str], list[str], list[str]]) -> None:
            saved_names, installed_all, errors = res
            self.dl_progress["value"] = 100
            if installed_all:
                self._refresh_load_order()
                self._refresh_ba2_list()
            lines = [f"Downloaded {len(saved_names)} / {len(file_ids)} file(s)."]
            if installed_all:
                lines.append(f"Installed & enabled: {', '.join(installed_all)}")
            if errors:
                lines.append("Errors:\n" + "\n".join(errors[:8]))
            else:
                self._clear_file_checks()
            self.status_var.set(f"Done: {len(saved_names)}/{len(file_ids)} file(s) downloaded.")
            messagebox.showinfo("Download Complete", "\n".join(lines))

        self._run_bg(task, on_ok, f"Starting Premium download for {len(file_ids)} file(s)...")

    # ── Tab 2: Load Order & INI ─────────────────────────────────────────────

    def _build_ini_tab(self) -> None:
        self._build_section_header(
            self.tab_ini,
            "LOAD ORDER & ARCHIVES",
            "Comment-preserving sResourceIndexFileList • Red entries are missing from Data/",
        )
        info = ttk.Label(
            self.tab_ini,
            text="Active sResourceIndexFileList • Filter below, or use Alt+Up / Alt+Down to reorder, Delete to remove:",
        )
        info.pack(anchor="w", pady=(0, 4))

        filter_row = ttk.Frame(self.tab_ini)
        filter_row.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(filter_row, text="Filter:", style="Muted.TLabel").pack(side=tk.LEFT)
        self.order_filter_var = tk.StringVar()
        f_entry = ttk.Entry(filter_row, textvariable=self.order_filter_var, width=32)
        f_entry.pack(side=tk.LEFT, padx=(6, 6))
        f_entry.bind("<KeyRelease>", lambda _e: self._render_load_order_listbox())
        ttk.Button(filter_row, text="Clear", width=6, command=lambda: (self.order_filter_var.set(""), self._render_load_order_listbox())).pack(side=tk.LEFT)

        body = ttk.Frame(self.tab_ini)
        body.pack(fill=tk.BOTH, expand=True)

        self.order_listbox = tk.Listbox(body, selectmode=tk.SINGLE, font=("Consolas", 10))
        self.order_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.order_listbox.bind("<Alt-Up>", lambda _e: (self._move_order(-1), "break")[1])
        self.order_listbox.bind("<Alt-Down>", lambda _e: (self._move_order(1), "break")[1])
        self.order_listbox.bind("<Delete>", lambda _e: self._remove_order())

        btns = ttk.Frame(body, padding=(8, 0, 0, 0))
        btns.pack(side=tk.LEFT, fill=tk.Y)
        ttk.Button(btns, text="Move Up", command=lambda: self._move_order(-1)).pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Move Down", command=lambda: self._move_order(1)).pack(fill=tk.X, pady=2)
        ttk.Separator(btns, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=6)
        ttk.Button(btns, text="Add BA2 from Data...", command=self._add_ba2_to_order).pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Add Unlisted BA2s", command=self._add_unlisted_ba2s).pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Remove Selected", command=self._remove_order).pack(fill=tk.X, pady=2)
        ttk.Separator(btns, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=6)
        ttk.Button(btns, text="Clean Missing", command=self._clean_missing_ba2s).pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Strip Vanilla", command=self._strip_vanilla_ba2s).pack(fill=tk.X, pady=2)
        ttk.Separator(btns, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=6)
        self.btn_ro_toggle = ttk.Button(btns, text="Lock INI (RO)", command=self._toggle_ini_readonly)
        self.btn_ro_toggle.pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Reload INI", command=self._refresh_load_order).pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Open INI File", command=self._open_ini_file).pack(fill=tk.X, pady=2)

        # Big indicative Save bar at bottom of Load Order tab
        save_bar = tk.Frame(self.tab_ini, padx=12, pady=10, highlightthickness=1)
        save_bar.pack(fill=tk.X, pady=(10, 0))
        self.order_target_badge = tk.Label(save_bar, text="● CUSTOM", font=("Segoe UI Black", 10), padx=10, pady=4)
        self.order_target_badge.pack(side=tk.LEFT, padx=(0, 10))
        self.order_dirty_var = tk.StringVar(value="All changes saved")
        self.order_dirty_lbl = tk.Label(save_bar, textvariable=self.order_dirty_var, font=("Segoe UI Semibold", 10))
        self.order_dirty_lbl.pack(side=tk.LEFT)
        self.btn_big_save_order = tk.Button(
            save_bar,
            text="💾  SAVE LOAD ORDER → CUSTOM.INI",
            font=("Segoe UI Bold", 11),
            padx=20,
            pady=7,
            relief="flat",
            cursor="hand2",
            command=self._save_load_order,
        )
        self.btn_big_save_order.pack(side=tk.RIGHT)
        self._order_save_bar = save_bar
        self._update_order_save_bar()

    def _set_order_dirty(self, dirty: bool) -> None:
        self._order_dirty = dirty
        self._update_order_save_bar()

    def _update_order_save_bar(self) -> None:
        if not hasattr(self, "btn_big_save_order"):
            return
        ini_name = Path(self.cfg.ini_path).name
        pal = self._active_palette
        if pal is None:
            return
        is_ro = is_file_readonly(Path(self.cfg.ini_path))
        ro_note = "  [LOCKED RO]" if is_ro else ""
        self._order_save_bar.configure(bg=pal.card_bg, highlightbackground=pal.border)
        self.order_target_badge.configure(
            text=f"● CUSTOM ({ini_name}){ro_note}",
            bg=pal.accent,
            fg=pal.accent_fg,
        )
        if self._order_dirty:
            self.order_dirty_var.set("● UNSAVED CHANGES — click Save to write with backup")
            self.order_dirty_lbl.configure(bg=pal.card_bg, fg=status_colors(pal)["WARN"])
            self.btn_big_save_order.configure(
                text=f"💾  SAVE {len(self._load_order)} BA2s → {ini_name}",
                bg=pal.accent,
                fg=pal.accent_fg,
                activebackground=pal.accent_secondary,
            )
        else:
            self.order_dirty_var.set("✓ Synced with disk")
            self.order_dirty_lbl.configure(bg=pal.card_bg, fg=status_colors(pal)["OK"])
            self.btn_big_save_order.configure(
                text=f"💾  SAVE → {ini_name}",
                bg=pal.button_bg,
                fg=pal.fg,
                activebackground=pal.accent,
            )

    def _update_ro_button(self) -> None:
        if not hasattr(self, "btn_ro_toggle"):
            return
        ini_path = Path(self.cfg.ini_path)
        ro = is_file_readonly(ini_path)
        self.btn_ro_toggle.configure(text="Unlock INI (RO)" if ro else "Lock INI (RO)")

    def _toggle_ini_readonly(self) -> None:
        ini_path = Path(self.cfg.ini_path)
        if not ini_path.is_file():
            messagebox.showwarning("Missing File", f"INI file not found:\n{ini_path}")
            return
        new_ro = not is_file_readonly(ini_path)
        set_file_readonly(ini_path, new_ro)
        self._update_ro_button()
        emit("OK", f"{ini_path.name} set to {'READ-ONLY' if new_ro else 'WRITABLE'}.")
        self._set_status(f"{ini_path.name} is now {'read-only (auto-bypass on Save)' if new_ro else 'writable'}.", "ok")

    def _add_unlisted_ba2s(self) -> None:
        unlisted = find_unlisted_archives(Path(self.cfg.game_data_dir), self._load_order)
        if not unlisted:
            messagebox.showinfo("All Listed", "No unlisted non-vanilla .ba2 files found in Data/.")
            return
        for name in unlisted:
            self._load_order.append(name)
            self.order_listbox.insert(tk.END, name)
        self._color_missing_load_order_items()
        emit("OK", f"Added {len(unlisted)} unlisted BA2(s): {', '.join(unlisted[:10])}")
        self._set_status(f"Added {len(unlisted)} unlisted BA2(s) — click Save INI to persist.", "ok")

    def _clean_missing_ba2s(self) -> None:
        kept, removed = remove_missing_archives(Path(self.cfg.game_data_dir), self._load_order)
        if not removed:
            messagebox.showinfo("Clean", "No missing .ba2 entries found in load order.")
            return
        if not messagebox.askyesno(
            "Remove Missing Entries?",
            f"Remove {len(removed)} missing BA2 entry(s) from the list?\n\n" + "\n".join(removed[:15]) + "\n\n(Nothing is saved until you click Save INI.)",
        ):
            return
        self._load_order = kept
        self.order_listbox.delete(0, tk.END)
        for name in self._load_order:
            self.order_listbox.insert(tk.END, name)
        missing = self._color_missing_load_order_items()
        self.mods_pill_var.set(f"{len(self._load_order)} BA2s" + (f" ({missing}!)" if missing else ""))
        emit("WARN", f"Removed {len(removed)} missing entry(s) from pending load order: {', '.join(removed[:10])}")
        self._set_status(f"Removed {len(removed)} missing entry(s) — click Save INI to persist.", "warn")

    def _strip_vanilla_ba2s(self) -> None:
        kept, removed = remove_game_archives(self._load_order)
        if not removed:
            messagebox.showinfo("Clean", "No vanilla 'SeventySix - *' archives found in load order.")
            return
        self._load_order = kept
        self.order_listbox.delete(0, tk.END)
        for name in self._load_order:
            self.order_listbox.insert(tk.END, name)
        self._color_missing_load_order_items()
        emit("OK", f"Stripped {len(removed)} vanilla archive(s): {', '.join(removed)}")
        self._set_status(f"Stripped {len(removed)} vanilla archive(s) — click Save INI to persist.", "ok")

    def _render_load_order_listbox(self) -> int:
        flt = self.order_filter_var.get().strip().lower() if hasattr(self, "order_filter_var") else ""
        self.order_listbox.delete(0, tk.END)
        shown = [n for n in self._load_order if not flt or flt in n.lower()]
        for name in shown:
            self.order_listbox.insert(tk.END, name)
        return self._color_missing_load_order_items()

    def _refresh_load_order(self) -> None:
        ini_path = Path(self.cfg.ini_path)
        self._load_order = read_archive_list(ini_path)
        missing = self._render_load_order_listbox()
        self._update_ro_button()
        self._set_order_dirty(False)
        self.mods_pill_var.set(f"{len(self._load_order)} BA2s" + (f" ({missing}!)" if missing else ""))
        if missing:
            emit("WARN", f"{missing} enabled BA2 file(s) in {ini_path.name} are missing from Data/.")
            self._set_status(f"Loaded {len(self._load_order)} active BA2 entries ({missing} missing from Data!).", "warn")
        else:
            self._set_status(f"Loaded {len(self._load_order)} active BA2 entries from {ini_path.name}.", "ok")

    def _color_missing_load_order_items(self) -> int:
        if not hasattr(self, "order_listbox") or self._active_palette is None:
            return 0
        data_dir = Path(self.cfg.game_data_dir)
        present = {p.name.lower() for p in list_ba2_files(data_dir)} if data_dir.is_dir() else set()
        sc = status_colors(self._active_palette)
        missing = 0
        for idx, name in enumerate(self._load_order):
            if present and name.lower() not in present:
                self.order_listbox.itemconfig(idx, fg=sc["MISSING"])
                missing += 1
            else:
                self.order_listbox.itemconfig(idx, fg=self._active_palette.fg)
        return missing

    def _move_order(self, delta: int) -> None:
        sel = self.order_listbox.curselection()
        if not sel:
            return
        idx = int(sel[0])
        new_idx = idx + delta
        if not (0 <= new_idx < len(self._load_order)):
            return
        self._load_order[idx], self._load_order[new_idx] = self._load_order[new_idx], self._load_order[idx]
        self.order_listbox.delete(0, tk.END)
        for name in self._load_order:
            self.order_listbox.insert(tk.END, name)
        self.order_listbox.selection_set(new_idx)
        self._set_order_dirty(True)

    def _add_ba2_to_order(self) -> None:
        initial = self.cfg.game_data_dir if Path(self.cfg.game_data_dir).is_dir() else str(Path.home())
        picked = filedialog.askopenfilenames(
            title="Select BA2 file(s) to enable",
            initialdir=initial,
            filetypes=[("Bethesda BA2", "*.ba2"), ("All files", "*.*")],
        )
        existing_low = {x.lower() for x in self._load_order}
        for p in picked:
            name = Path(p).name
            if name.lower() not in existing_low:
                self._load_order.append(name)
                self.order_listbox.insert(tk.END, name)
                existing_low.add(name.lower())

    def _remove_order(self) -> None:
        sel = self.order_listbox.curselection()
        if not sel:
            return
        idx = int(sel[0])
        del self._load_order[idx]
        self.order_listbox.delete(idx)
        self._set_order_dirty(True)

    def _save_load_order(self) -> None:
        ini_path = Path(self.cfg.ini_path)
        try:
            backup = write_archive_list(ini_path, self._load_order, make_backup=True)
        except Exception as exc:
            messagebox.showerror("Save Failed", str(exc))
            return
        msg = f"Saved {len(self._load_order)} BA2 entries to {ini_path}."
        if backup:
            msg += f"\nBackup: {backup.name}"
        self._set_order_dirty(False)
        self.status_var.set(f"Saved INI ({len(self._load_order)} active BA2s).")
        messagebox.showinfo("INI Saved", msg)

    def _open_ini_file(self) -> None:
        ini_path = Path(self.cfg.ini_path)
        if not ini_path.is_file():
            messagebox.showwarning("Missing File", f"INI file not found:\n{ini_path}")
            return
        open_path_cross_platform(ini_path)

    # ── Tab 2b: INI Tweaks & Presets ────────────────────────────────────────

    def _build_tweaks_tab(self) -> None:
        self._build_section_header(
            self.tab_tweaks,
            "INI TWEAKS & PRESETS",
            "Distinctive CUSTOM / PREFS target switcher • Alphabetical A–Z • 103-rule audit",
        )
        # Row 0: Distinctive CUSTOM vs PREFS target file indicator bar
        target_bar = ttk.Frame(self.tab_tweaks)
        target_bar.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(target_bar, text="Target INI:", style="Muted.TLabel").pack(side=tk.LEFT, padx=(0, 6))
        self.btn_target_custom = tk.Button(
            target_bar,
            text="●  CUSTOM",
            font=("Segoe UI Bold", 10),
            padx=14,
            pady=4,
            relief="flat",
            cursor="hand2",
            command=lambda: self._switch_tweaks_target("custom"),
        )
        self.btn_target_custom.pack(side=tk.LEFT, padx=(0, 6))
        self.btn_target_prefs = tk.Button(
            target_bar,
            text="●  PREFS",
            font=("Segoe UI Bold", 10),
            padx=14,
            pady=4,
            relief="flat",
            cursor="hand2",
            command=lambda: self._switch_tweaks_target("prefs"),
        )
        self.btn_target_prefs.pack(side=tk.LEFT, padx=(0, 12))
        self.var_target_ini_label = tk.StringVar(value="")
        ttk.Label(target_bar, textvariable=self.var_target_ini_label, font=("Consolas", 9)).pack(side=tk.LEFT)
        self.btn_twk_ro = tk.Label(target_bar, text="WRITABLE", font=("Segoe UI Semibold", 8), padx=8, pady=3)
        self.btn_twk_ro.pack(side=tk.RIGHT)

        # Row 1: Built-in presets & Import / Export
        row1 = ttk.Frame(self.tab_tweaks)
        row1.pack(fill=tk.X, pady=(0, 5))
        ttk.Label(row1, text="Preset:").pack(side=tk.LEFT)
        self._presets_dir = Path(__file__).resolve().parent.parent / "presets"
        preset_names = sorted(p.name for p in self._presets_dir.glob("*.ini")) if self._presets_dir.is_dir() else []
        self.var_builtin_preset = tk.StringVar(value=preset_names[0] if preset_names else "")
        preset_combo = ttk.Combobox(row1, textvariable=self.var_builtin_preset, values=preset_names, state="readonly", width=30)
        preset_combo.pack(side=tk.LEFT, padx=(6, 4))
        ttk.Button(row1, text="Apply Preset", style="Accent.TButton", command=self._apply_builtin_preset).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(row1, text="Presets Dir", command=self._open_presets_folder).pack(side=tk.LEFT)

        ttk.Button(row1, text="Reload", command=self._refresh_ini_tweaks).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(row1, text="Export (.ini)...", command=self._export_ini_tweaks).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(row1, text="Import (.ini)...", command=self._load_ini_preset).pack(side=tk.RIGHT)

        # Row 2: Alphabetical Category filter, search, Force Show All, Expand/Collapse
        row2 = ttk.Frame(self.tab_tweaks)
        row2.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(row2, text="Filter:").pack(side=tk.LEFT)
        self.var_tweak_filter = tk.StringVar()
        f_entry = ttk.Entry(row2, textvariable=self.var_tweak_filter, width=22)
        f_entry.pack(side=tk.LEFT, padx=(4, 8))
        f_entry.bind("<KeyRelease>", lambda _e: self._render_ini_tweaks_tree())

        ttk.Label(row2, text="Category (A–Z):").pack(side=tk.LEFT)
        self.var_tweak_cat = tk.StringVar(value="All Categories")
        self.tweak_cat_combo = ttk.Combobox(row2, textvariable=self.var_tweak_cat, values=["All Categories"], state="readonly", width=22)
        self.tweak_cat_combo.pack(side=tk.LEFT, padx=(4, 10))
        self.tweak_cat_combo.bind("<<ComboboxSelected>>", lambda _e: self._render_ini_tweaks_tree())

        ttk.Label(row2, text="Status:").pack(side=tk.LEFT)
        self.var_tweak_status = tk.StringVar(value="All")
        st_combo = ttk.Combobox(
            row2,
            textvariable=self.var_tweak_status,
            values=["All", "DESCRIBED", "RISK", "WARN", "DEFAULT", "OPTIMAL", "CUSTOM"],
            state="readonly",
            width=12,
        )
        st_combo.pack(side=tk.LEFT, padx=(4, 10))
        st_combo.bind("<<ComboboxSelected>>", lambda _e: self._render_ini_tweaks_tree())

        self.var_tweak_show_all = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            row2,
            text="Force Show All Keys",
            variable=self.var_tweak_show_all,
            command=self._render_ini_tweaks_tree,
        ).pack(side=tk.LEFT, padx=(0, 8))

        ttk.Button(row2, text="Collapse All", command=lambda: self._set_tweaks_expanded(False)).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(row2, text="Expand All", command=lambda: self._set_tweaks_expanded(True)).pack(side=tk.RIGHT)

        # Alphabetical Section -> Key Treeview
        tree_frame = ttk.Frame(self.tab_tweaks)
        tree_frame.pack(fill=tk.BOTH, expand=True)

        self.tweaks_tree = ttk.Treeview(tree_frame, columns=("value", "status", "recommended", "note"), show="tree headings", height=16)
        self.tweaks_tree.heading("#0", text="Section / Key (A–Z)")
        self.tweaks_tree.heading("value", text="Current")
        self.tweaks_tree.heading("status", text="Status")
        self.tweaks_tree.heading("recommended", text="Recommended")
        self.tweaks_tree.heading("note", text="Description")
        self.tweaks_tree.column("#0", width=255, anchor="w")
        self.tweaks_tree.column("value", width=110, anchor="w")
        self.tweaks_tree.column("status", width=80, anchor="center")
        self.tweaks_tree.column("recommended", width=120, anchor="center")
        self.tweaks_tree.column("note", width=360, anchor="w")

        yscroll = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tweaks_tree.yview)
        self.tweaks_tree.configure(yscrollcommand=yscroll.set)
        self.tweaks_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        yscroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.tweaks_tree.bind("<Double-1>", lambda _e: self._edit_selected_ini_key())
        self.tweaks_tree.bind("<Return>", lambda _e: self._edit_selected_ini_key())

        footer = ttk.Frame(self.tab_tweaks)
        footer.pack(fill=tk.X, pady=(6, 0))
        self.var_tweak_count = tk.StringVar(value="0 keys across 0 sections")
        ttk.Label(footer, textvariable=self.var_tweak_count, style="Muted.TLabel").pack(side=tk.LEFT)
        ttk.Button(footer, text="Edit Value", style="Accent.TButton", command=self._edit_selected_ini_key).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(footer, text="+ Add Key...", command=self._add_custom_ini_key).pack(side=tk.RIGHT)

        self._tweak_tree_meta: dict[str, tuple[str, str, str]] = {}
        self._cached_ini_sections: dict[str, dict[str, str]] = {}

    def _apply_builtin_preset(self) -> None:
        name = self.var_builtin_preset.get().strip()
        if not name:
            messagebox.showinfo("No Preset", "No built-in presets found in presets/.")
            return
        self._merge_ini_preset_file(self._presets_dir / name)

    def _open_presets_folder(self) -> None:
        self._presets_dir.mkdir(parents=True, exist_ok=True)
        open_path_cross_platform(self._presets_dir)

    def _active_tweaks_ini_path(self) -> Path:
        custom_p = Path(self.cfg.ini_path)
        if self._tweaks_target == "prefs":
            name = custom_p.name
            if "custom" in name.lower():
                prefs_name = name.replace("Custom", "Prefs").replace("custom", "Prefs")
                return custom_p.with_name(prefs_name)
            return custom_p.with_name("Fallout76Prefs.ini")
        return custom_p

    def _switch_tweaks_target(self, target: str) -> None:
        self._tweaks_target = "prefs" if target == "prefs" else "custom"
        self._refresh_target_ini_badges()
        self._refresh_ini_tweaks()

    def _refresh_target_ini_badges(self) -> None:
        if not hasattr(self, "btn_target_custom") or self._active_palette is None:
            return
        pal = self._active_palette
        sc = status_colors(pal)
        target_p = self._active_tweaks_ini_path()
        ro = is_file_readonly(target_p)
        is_custom = self._tweaks_target == "custom"
        self.btn_target_custom.configure(
            text=f"●  CUSTOM ({Path(self.cfg.ini_path).name})",
            bg=pal.accent if is_custom else pal.button_bg,
            fg=pal.accent_fg if is_custom else pal.fg_muted,
        )
        prefs_name = Path(self.cfg.ini_path).name.replace("Custom", "Prefs").replace("custom", "Prefs")
        self.btn_target_prefs.configure(
            text=f"●  PREFS ({prefs_name})",
            bg="#38BDF8" if not is_custom else pal.button_bg,
            fg="#000000" if not is_custom else pal.fg_muted,
        )
        self.var_target_ini_label.set(f"Editing: {target_p}" + ("" if target_p.is_file() else "  [will create]"))
        self.btn_twk_ro.configure(
            text="🔒 READ-ONLY (auto-bypass)" if ro else "✓ WRITABLE",
            bg=sc["WARN"] if ro else pal.pill_bg,
            fg="#000000" if ro else sc["OK"],
        )
        self._update_order_save_bar()

    def _refresh_ini_tweaks(self) -> None:
        ini_path = self._active_tweaks_ini_path()
        self._refresh_target_ini_badges()
        self._cached_ini_sections = parse_ini_sections(ini_path)
        if hasattr(self, "tweak_cat_combo"):
            sec_names = sorted(self._cached_ini_sections.keys(), key=str.lower)
            cur = self.var_tweak_cat.get()
            self.tweak_cat_combo.configure(values=["All Categories"] + sec_names)
            if cur != "All Categories" and cur not in sec_names:
                self.var_tweak_cat.set("All Categories")
        self._render_ini_tweaks_tree()

    def _render_ini_tweaks_tree(self) -> None:
        if not hasattr(self, "tweaks_tree"):
            return
        for item in self.tweaks_tree.get_children():
            self.tweaks_tree.delete(item)
        self._tweak_tree_meta.clear()

        basic_map: dict[tuple[str, str], tuple[str, str]] = {
            (s.lower(), k.lower()): (lbl, default) for s, k, lbl, default in BASIC_TWEAKS
        }
        sections = self._cached_ini_sections
        show_all = self.var_tweak_show_all.get()
        flt = self.var_tweak_filter.get().strip().lower()
        cat_filter = self.var_tweak_cat.get()
        st_filter = self.var_tweak_status.get() if hasattr(self, "var_tweak_status") else "All"

        flt_tokens = [tok for tok in flt.split() if tok]

        def _matches_filter(sec: str, key: str, val: str, st: str, rec: str, default_val: str, desc: str) -> bool:
            if st_filter == "DESCRIBED":
                if not desc:
                    return False
            elif st_filter != "All" and st != st_filter:
                return False
            if not flt_tokens:
                return True
            haystack = f"{sec} {key} {val} {st} {rec} {default_val} {desc}".lower()
            return all(tok in haystack for tok in flt_tokens)

        # Build normalized alphabetical section -> sorted key list of (key, val, status, rec, desc)
        grouped: dict[str, list[tuple[str, str, str, str, str]]] = {}
        status_counts: dict[str, int] = {"OPTIMAL": 0, "DEFAULT": 0, "WARN": 0, "RISK": 0, "CUSTOM": 0}
        if show_all:
            for sec_name in sorted(sections.keys(), key=str.lower):
                if cat_filter != "All Categories" and sec_name.lower() != cat_filter.lower():
                    continue
                kv = sections[sec_name]
                rows: list[tuple[str, str, str, str, str]] = []
                for k in sorted(kv.keys(), key=str.lower):
                    v = kv[k]
                    st, rec, desc = evaluate_ini_status(sec_name, k, v)
                    rule = lookup_rule(sec_name, k)
                    def_val = rule.default if rule is not None else ""
                    if not desc:
                        desc = basic_map.get((sec_name.lower(), k.lower()), ("", ""))[0]
                    display_desc = f"{desc}  (def: {def_val})" if desc and def_val else desc
                    if not _matches_filter(sec_name, k, v, st, rec, def_val, display_desc):
                        continue
                    status_counts[st] = status_counts.get(st, 0) + 1
                    rows.append((k, v, st, rec, display_desc))
                if rows:
                    grouped[sec_name] = rows
        else:
            for sec, k, lbl, default in sorted(BASIC_TWEAKS, key=lambda t: (t[0].lower(), t[1].lower())):
                if cat_filter != "All Categories" and sec.lower() != cat_filter.lower():
                    continue
                cur = get_ini_value(sections, sec, k, default="__MISSING__")
                val = cur if cur != "__MISSING__" else default
                st, rec, desc = evaluate_ini_status(sec, k, val)
                rule = lookup_rule(sec, k)
                def_val = rule.default if rule is not None else default
                if not desc:
                    desc = lbl
                display_desc = f"{desc}  (def: {def_val})" if def_val else desc
                if cur == "__MISSING__":
                    display_desc = f"{display_desc} [not yet set]"
                if not _matches_filter(sec, k, val, st, rec, def_val, display_desc):
                    continue
                status_counts[st] = status_counts.get(st, 0) + 1
                grouped.setdefault(sec, []).append((k, val, st, rec, display_desc))

        total_keys = 0
        auto_expand = bool(flt) or cat_filter != "All Categories" or st_filter != "All" or not show_all or len(grouped) <= 12
        for sec_name in sorted(grouped.keys(), key=str.lower):
            rows = grouped[sec_name]
            sec_iid = f"sec::{sec_name}"
            self.tweaks_tree.insert("", tk.END, iid=sec_iid, text=f"[{sec_name}]  ({len(rows)})", values=("", "", "", ""), open=auto_expand, tags=("st_SEC",))
            for k, v, st, rec, desc in rows:
                item_iid = f"kv::{sec_name}::{k}"
                self.tweaks_tree.insert(sec_iid, tk.END, iid=item_iid, text=k, values=(v, st, rec, desc), tags=(f"st_{st}",))
                self._tweak_tree_meta[item_iid] = (sec_name, k, v)
                total_keys += 1

        self.var_tweak_count.set(
            f"{total_keys} keys / {len(grouped)} sections  •  "
            f"OPTIMAL: {status_counts['OPTIMAL']}  |  DEFAULT: {status_counts['DEFAULT']}  |  "
            f"WARN: {status_counts['WARN']}  |  RISK: {status_counts['RISK']}  "
            f"(kb: {len(INI_RULES)} rules)"
        )

    def _set_tweaks_expanded(self, expanded: bool) -> None:
        if not hasattr(self, "tweaks_tree"):
            return
        for sec_iid in self.tweaks_tree.get_children():
            self.tweaks_tree.item(sec_iid, open=expanded)

    def _edit_selected_ini_key(self) -> None:
        sel = self.tweaks_tree.selection()
        if not sel:
            return
        iid = sel[0]
        if iid.startswith("sec::"):
            self.tweaks_tree.item(iid, open=not self.tweaks_tree.item(iid, "open"))
            return
        meta = self._tweak_tree_meta.get(iid)
        if not meta:
            return
        sec, key, cur_val = meta
        new_val = simpledialog.askstring(
            "Edit INI Value",
            f"[{sec}]\n{key} =",
            initialvalue=cur_val,
            parent=self.root,
        )
        if new_val is None:
            return
        ini_path = self._active_tweaks_ini_path()
        try:
            backup, changed = apply_ini_overrides(ini_path, {sec: {key: new_val.strip()}}, make_backup=True)
        except Exception as exc:
            emit_exception("Edit INI key", exc)
            messagebox.showerror("INI Error", str(exc))
            return
        emit("OK", f"Set [{sec}] {key}={new_val.strip()} in {ini_path.name}" + (f" (backup: {backup.name})" if backup else ""))
        self._set_status(f"Saved [{sec}] {key}={new_val.strip()} ({changed} change).", "ok")
        self._refresh_ini_tweaks()
        if sec.lower() == "archive":
            self._refresh_load_order()

    def _add_custom_ini_key(self) -> None:
        sec = simpledialog.askstring("Add INI Key", "Section name (without brackets, e.g. Display):", parent=self.root)
        if not sec or not sec.strip():
            return
        key = simpledialog.askstring("Add INI Key", f"[{sec.strip()}] Key name:", parent=self.root)
        if not key or not key.strip():
            return
        val = simpledialog.askstring("Add INI Key", f"[{sec.strip()}] {key.strip()} =", initialvalue="", parent=self.root)
        if val is None:
            return
        ini_path = self._active_tweaks_ini_path()
        try:
            backup, _ = apply_ini_overrides(ini_path, {sec.strip(): {key.strip(): val.strip()}}, make_backup=True)
        except Exception as exc:
            emit_exception("Add INI key", exc)
            messagebox.showerror("INI Error", str(exc))
            return
        emit("OK", f"Added [{sec.strip()}] {key.strip()}={val.strip()}" + (f" (backup: {backup.name})" if backup else ""))
        self._refresh_ini_tweaks()

    def _export_ini_tweaks(self) -> None:
        if not self._tweak_tree_meta:
            messagebox.showinfo("Nothing to Export", "No keys are currently shown to export.")
            return
        out_path = filedialog.asksaveasfilename(
            title="Export INI Preset",
            initialdir=str(self._presets_dir) if self._presets_dir.is_dir() else str(Path.home()),
            initialfile="custom_preset.ini",
            defaultextension=".ini",
            filetypes=[("INI files", "*.ini"), ("All files", "*.*")],
        )
        if not out_path:
            return
        banned = {"archive", "bethesda.net", "foworlds", "audiomenu", "voice"}
        grouped: dict[str, list[tuple[str, str]]] = {}
        skipped = 0
        for sec, key, val in self._tweak_tree_meta.values():
            if sec.lower() in banned:
                skipped += 1
                continue
            grouped.setdefault(sec, []).append((key, val))

        lines = [
            "; Exported by OwlManager76",
            "; Personal/account/load-order sections (Archive, Bethesda.net, FOWorlds, AudioMenu, Voice) excluded",
            "",
        ]
        count = 0
        for sec in sorted(grouped.keys(), key=str.lower):
            lines.append(f"[{sec}]")
            for k, v in sorted(grouped[sec], key=lambda kv: kv[0].lower()):
                lines.append(f"{k}={v}")
                count += 1
            lines.append("")
        Path(out_path).write_text("\r\n".join(lines), encoding="utf-8")
        emit("OK", f"Exported {count} key(s) to {out_path}" + (f" (skipped {skipped} protected)" if skipped else ""))
        messagebox.showinfo(
            "Export Complete",
            f"Exported {count} key(s) across {len(grouped)} section(s) to:\n{out_path}"
            + (f"\n(Skipped {skipped} protected account/archive key(s).)" if skipped else ""),
        )

    def _load_ini_preset(self) -> None:
        picked = filedialog.askopenfilename(
            title="Import / Merge INI preset file",
            initialdir=str(self._presets_dir) if self._presets_dir.is_dir() else str(Path.home()),
            filetypes=[("INI files", "*.ini;*.txt"), ("All files", "*.*")],
        )
        if not picked:
            return
        self._merge_ini_preset_file(Path(picked))

    def _merge_ini_preset_file(self, preset_path: Path) -> None:
        if not preset_path.is_file():
            messagebox.showwarning("Missing Preset", f"Preset file not found:\n{preset_path}")
            return
        preset_sections = parse_ini_sections(preset_path)
        if not preset_sections:
            messagebox.showwarning("Empty Preset", f"No active INI key=value entries found in:\n{preset_path.name}")
            return
        total_keys = sum(len(kv) for kv in preset_sections.values())
        if not messagebox.askyesno(
            "Apply Preset INI?",
            f"Merge {total_keys} setting(s) across {len(preset_sections)} section(s) from:\n{preset_path.name}\n\nInto:\n{self.cfg.ini_path}\n(A timestamped backup will be created first.)",
        ):
            return
        ini_path = Path(self.cfg.ini_path)
        try:
            backup, changed = apply_ini_overrides(ini_path, preset_sections, make_backup=True)
        except Exception as exc:
            emit_exception("Merge INI preset", exc)
            messagebox.showerror("Preset Merge Error", str(exc))
            return
        emit("OK", f"Merged preset {preset_path.name} ({changed} change(s))" + (f", backup={backup.name}" if backup else ""))
        self._refresh_load_order()
        self._refresh_ini_tweaks()
        messagebox.showinfo("Preset Merged", f"Merged {changed} change(s) from {preset_path.name}." + (f"\nBackup: {backup.name}" if backup else ""))

    # ── Tab 3: BA2 Inspector & Studio ───────────────────────────────────────

    def _build_ba2_tab(self) -> None:
        self._build_section_header(
            self.tab_ba2,
            "BA2 INSPECTOR & STUDIO",
            "Powered by local ba2_engine.py • Inspect, audit, extract, or launch full BA2 Studio",
        )
        top = ttk.Frame(self.tab_ba2)
        top.pack(fill=tk.X, pady=(0, 6))
        ttk.Button(top, text="Refresh Data/*.ba2", command=self._refresh_ba2_list).pack(side=tk.LEFT, padx=2)
        ttk.Button(top, text="Inspect", command=self._inspect_selected_ba2).pack(side=tk.LEFT, padx=2)
        ttk.Button(top, text="Audit (FO76)", command=self._audit_selected_ba2).pack(side=tk.LEFT, padx=2)
        ttk.Button(top, text="Extract...", command=self._extract_selected_ba2).pack(side=tk.LEFT, padx=2)
        ttk.Button(top, text="Open in BA2 Studio", command=self._open_in_studio).pack(side=tk.RIGHT, padx=2)

        pane = ttk.PanedWindow(self.tab_ba2, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True)

        self.ba2_listbox = tk.Listbox(pane, width=38, font=("Consolas", 9))
        pane.add(self.ba2_listbox, weight=1)

        self.ba2_detail = tk.Text(pane, wrap=tk.NONE, font=("Consolas", 9))
        pane.add(self.ba2_detail, weight=2)

        self._ba2_paths: list[Path] = []

    def _refresh_ba2_list(self) -> None:
        self._ba2_paths = list_ba2_files(Path(self.cfg.game_data_dir))
        self.ba2_listbox.delete(0, tk.END)
        for p in self._ba2_paths:
            self.ba2_listbox.insert(tk.END, p.name)

    def _selected_ba2_path(self) -> Path | None:
        sel = self.ba2_listbox.curselection()
        if not sel:
            messagebox.showinfo("Select BA2", "Select a .ba2 archive from the left list.")
            return None
        return self._ba2_paths[int(sel[0])]

    def _set_detail_text(self, text: str) -> None:
        self.ba2_detail.delete("1.0", tk.END)
        self.ba2_detail.insert("1.0", text)

    def _inspect_selected_ba2(self) -> None:
        ba2 = self._selected_ba2_path()
        if ba2 is None:
            return
        tool_dir = Path(self.cfg.ba2_tool_dir)

        def on_ok(info: dict[str, Any]) -> None:
            lines = [
                f"Archive: {info['name']}",
                f"Format:  {info['format']}  |  Version: {info['version']}  |  Files: {info['count']}",
                "-" * 72,
            ]
            for e in info["entries"][:400]:
                flag = "Z" if e["compressed"] else " "
                lines.append(f"[{flag}] {_format_bytes(e['size']):>10}  {e['path']}")
            if info["count"] > 400:
                lines.append(f"... ({info['count'] - 400} more entries truncated)")
            self._set_detail_text("\n".join(lines))
            self.status_var.set(f"Inspected {info['name']} ({info['count']} entries).")

        self._run_bg(lambda: inspect_ba2(tool_dir, ba2), on_ok, f"Inspecting {ba2.name}...")

    def _audit_selected_ba2(self) -> None:
        ba2 = self._selected_ba2_path()
        if ba2 is None:
            return
        tool_dir = Path(self.cfg.ba2_tool_dir)

        def on_ok(res: dict[str, Any]) -> None:
            status = "PASS" if res["passed"] else "ISSUES FOUND"
            self.ba2_detail.delete("1.0", tk.END)
            self.ba2_detail.insert(tk.END, f"FO76 Audit: {ba2.name} — {status}\n")
            self.ba2_detail.insert(tk.END, f"Errors: {res['errors']}  |  Warnings: {res['warnings']}  |  Info: {res['info']}\n")
            self.ba2_detail.insert(tk.END, "-" * 72 + "\n")
            if not res["findings"]:
                self.ba2_detail.insert(tk.END, "No issues reported.\n", "sev_INFO")
            for f in res["findings"]:
                sev = str(f["severity"]).upper()
                tag = f"sev_{sev}" if sev in ("ERROR", "WARN", "INFO") else "sev_INFO"
                self.ba2_detail.insert(tk.END, f"[{sev}] {f['message']}\n", tag)
            emit("OK" if res["passed"] else "WARN", f"Audit {ba2.name}: {status} (err={res['errors']}, warn={res['warnings']})")
            self.status_var.set(f"Audit complete for {ba2.name}: {status}.")

        self._run_bg(lambda: audit_ba2(tool_dir, ba2), on_ok, f"Auditing {ba2.name}...")

    def _extract_selected_ba2(self) -> None:
        ba2 = self._selected_ba2_path()
        if ba2 is None:
            return
        dest = filedialog.askdirectory(title=f"Extract {ba2.name} to folder...")
        if not dest:
            return
        tool_dir = Path(self.cfg.ba2_tool_dir)

        def on_ok(res: tuple[int, list[str]]) -> None:
            count, errs = res
            summary = f"Extracted {count} file(s) from {ba2.name} to {dest}."
            if errs:
                summary += f"\nErrors ({len(errs)}):\n" + "\n".join(errs[:10])
            self._set_detail_text(summary)
            self.status_var.set(f"Extracted {count} file(s) from {ba2.name}.")

        self._run_bg(lambda: extract_ba2(tool_dir, ba2, Path(dest)), on_ok, f"Extracting {ba2.name}...")

    def _open_in_studio(self) -> None:
        tool_dir = Path(self.cfg.ba2_tool_dir)
        sel = self.ba2_listbox.curselection()
        ba2 = self._ba2_paths[int(sel[0])] if sel else None
        try:
            launch_ba2_studio(tool_dir, ba2)
            self.status_var.set("Launched BA2 Studio.")
        except Exception as exc:
            messagebox.showerror("Launch Failed", str(exc))

    # ── Tab 4b: Linux / Proton / Vulkan (DXVK) ──────────────────────────────

    def _build_linux_tab(self) -> None:
        self._build_section_header(
            self.tab_linux,
            "LINUX PROTON / VULKAN",
            "DXVK frame pacing (dxvk.conf) • Launch options • Split-lock fix • Linux QoL INI preset",
        )
        ctrl = ttk.Frame(self.tab_linux)
        ctrl.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(ctrl, text="DXVK Max FPS:").pack(side=tk.LEFT)
        self.var_dxvk_fps = tk.StringVar(value="120")
        fps_combo = ttk.Combobox(ctrl, textvariable=self.var_dxvk_fps, values=["40", "45", "60", "90", "120", "144", "165", "0"], width=6)
        fps_combo.pack(side=tk.LEFT, padx=(6, 12))
        fps_combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_dxvk_preview())
        fps_combo.bind("<KeyRelease>", lambda _e: self._refresh_dxvk_preview())

        ttk.Label(ctrl, text="Frame Latency:").pack(side=tk.LEFT)
        self.var_dxvk_latency = tk.StringVar(value="1")
        lat_combo = ttk.Combobox(ctrl, textvariable=self.var_dxvk_latency, values=["1", "2", "3"], state="readonly", width=4)
        lat_combo.pack(side=tk.LEFT, padx=(6, 12))
        lat_combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_dxvk_preview())

        ttk.Button(ctrl, text="Write dxvk.conf", style="Accent.TButton", command=self._write_dxvk_file).pack(side=tk.RIGHT)
        ttk.Button(ctrl, text="Apply Linux QoL INI", command=self._apply_linux_qol_ini).pack(side=tk.RIGHT, padx=(0, 6))

        preview_frame = ttk.LabelFrame(self.tab_linux, text="dxvk.conf Preview (placed next to Fallout76.exe)", padding=6)
        preview_frame.pack(fill=tk.X, pady=(0, 8))
        self.dxvk_preview = tk.Text(preview_frame, height=8, font=("Consolas", 9))
        self.dxvk_preview.pack(fill=tk.X)
        self._refresh_dxvk_preview()

        cmds = ttk.LabelFrame(self.tab_linux, text="Copy-Paste Proton / Linux Helpers", padding=8)
        cmds.pack(fill=tk.X, pady=(0, 8))
        for label, value in (
            ("Steam Desktop Launch Options:", PROTON_LAUNCH_DESKTOP),
            ("Steam Deck Launch Options:", PROTON_LAUNCH_DECK),
            ("Split-Lock Fix (Arch/CachyOS):", SPLIT_LOCK_CMD),
            ("Split-Lock Revert:", SPLIT_LOCK_REVERT),
        ):
            r = ttk.Frame(cmds)
            r.pack(fill=tk.X, pady=3)
            ttk.Label(r, text=label, width=30).pack(side=tk.LEFT)
            e = ttk.Entry(r, font=("Consolas", 9))
            e.insert(0, value)
            e.configure(state="readonly")
            e.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 6))
            ttk.Button(r, text="Copy", width=6, command=lambda v=value: self._copy_text(v)).pack(side=tk.RIGHT)

        compat_btn = ttk.Frame(self.tab_linux)
        compat_btn.pack(anchor="w")
        ttk.Button(compat_btn, text="Resolve Proton compatdata INI path", command=self._show_proton_ini_hint).pack(side=tk.LEFT)

    def _copy_text(self, value: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        self._set_status("Copied Linux/Vulkan snippet to clipboard.", "ok")

    def _refresh_dxvk_preview(self) -> None:
        if not hasattr(self, "dxvk_preview"):
            return
        fps = self._parse_int_field(self.var_dxvk_fps.get())
        lat = self._parse_int_field(self.var_dxvk_latency.get()) or 1
        self.dxvk_preview.configure(state=tk.NORMAL)
        self.dxvk_preview.delete("1.0", tk.END)
        self.dxvk_preview.insert("1.0", generate_dxvk_conf(max_fps=fps, max_frame_latency=lat))
        self.dxvk_preview.configure(state=tk.DISABLED)

    def _write_dxvk_file(self) -> None:
        fps = self._parse_int_field(self.var_dxvk_fps.get())
        lat = self._parse_int_field(self.var_dxvk_latency.get()) or 1
        data_dir = Path(self.cfg.game_data_dir)
        try:
            out = write_dxvk_conf(data_dir, max_fps=fps, max_frame_latency=lat)
        except Exception as exc:
            emit_exception("Write dxvk.conf", exc)
            messagebox.showerror("dxvk.conf Error", str(exc))
            return
        emit("OK", f"Wrote {out} (max_fps={fps}, latency={lat})")
        self._set_status(f"Wrote {out.name} next to Fallout76.exe.", "ok")
        messagebox.showinfo("DXVK Config Written", f"Saved:\n{out}")

    def _apply_linux_qol_ini(self) -> None:
        ini_path = Path(self.cfg.ini_path)
        if not messagebox.askyesno(
            "Apply Linux QoL INI Tweaks?",
            f"Merge multithreaded & VSync-off tweaks into:\n{ini_path}\n(A timestamped backup will be created first.)",
        ):
            return
        try:
            backup, changed = apply_ini_overrides(ini_path, LINUX_QOL_INI_OVERRIDES, make_backup=True)
        except Exception as exc:
            emit_exception("Apply Linux QoL INI", exc)
            messagebox.showerror("INI Error", str(exc))
            return
        self._refresh_ini_tweaks()
        emit("OK", f"Applied Linux QoL INI preset ({changed} change(s))" + (f", backup={backup.name}" if backup else ""))
        messagebox.showinfo("Linux QoL Applied", f"Updated {changed} setting(s) in {ini_path.name}.")

    def _show_proton_ini_hint(self) -> None:
        is_pts = self.cfg.game_edition == "pts"
        p = proton_ini_path_from_game_dir(Path(self.cfg.game_data_dir), is_pts=is_pts)
        if p is None:
            messagebox.showinfo("Proton Path", "Set a valid .../steamapps/common/Fallout76/Data path first.")
            return
        self._copy_text(str(p))
        messagebox.showinfo("Proton Compatdata INI Path", f"Expected Proton INI path (copied to clipboard):\n\n{p}")

    # ── Profile Helpers ─────────────────────────────────────────────────────

    def _refresh_profile_selectors(self) -> None:
        names = [p.name for p in self.cfg.profiles]
        active = self.cfg.active_profile()
        if hasattr(self, "profile_combo"):
            self.profile_combo.configure(values=names)
            if active is not None:
                self.profile_var.set(active.name)
        if hasattr(self, "profiles_listbox"):
            self.profiles_listbox.delete(0, tk.END)
            for p in self.cfg.profiles:
                mark = "★ " if active and p.id == active.id else "  "
                self.profiles_listbox.insert(tk.END, f"{mark}{p.name}  [{self._edition_label(p.edition)}]  {p.game_data_dir}")

    def _activate_profile(self, prof: GameProfile) -> None:
        self.cfg.active_profile_id = prof.id
        self.cfg.sync_from_active_profile()
        save_config(self.cfg)
        self.var_data_dir.set(self.cfg.game_data_dir)
        self.var_ini_path.set(self.cfg.ini_path)
        self.var_edition.set(self._edition_label(self.cfg.game_edition))
        self.edition_badge_var.set(self._edition_label(self.cfg.game_edition))
        self._refresh_profile_selectors()
        self._refresh_load_order()
        self._refresh_ini_tweaks()
        self._refresh_ba2_list()
        emit("OK", f"Switched profile -> {prof.name} [{self._edition_label(prof.edition)}]")
        self._set_status(f"Active profile: {prof.name}", "ok")

    def _on_header_profile_changed(self, _event: Any = None) -> None:
        chosen = self.profile_var.get()
        for p in self.cfg.profiles:
            if p.name == chosen:
                self._activate_profile(p)
                return

    def _add_profile_dialog(self) -> None:
        name = simpledialog.askstring("New Profile", "Profile name (e.g. 'Xbox Game Pass', 'Linux Vulkan'):", parent=self.root)
        if not name or not name.strip():
            return
        ed = detect_edition_for_path(self.var_data_dir.get())
        new_p = GameProfile(
            id=uuid.uuid4().hex[:8],
            name=name.strip(),
            edition=ed,
            game_data_dir=self.var_data_dir.get().strip(),
            ini_path=self.var_ini_path.get().strip(),
            launch_url=default_launch_url(ed),
        )
        self.cfg.profiles.append(new_p)
        self._activate_profile(new_p)

    def _activate_selected_profile(self) -> None:
        sel = self.profiles_listbox.curselection()
        if not sel:
            return
        self._activate_profile(self.cfg.profiles[int(sel[0])])

    def _delete_selected_profile(self) -> None:
        sel = self.profiles_listbox.curselection()
        if not sel or len(self.cfg.profiles) <= 1:
            messagebox.showinfo("Cannot Delete", "Keep at least one profile.")
            return
        idx = int(sel[0])
        removed = self.cfg.profiles.pop(idx)
        if self.cfg.active_profile_id == removed.id:
            self._activate_profile(self.cfg.profiles[0])
        else:
            save_config(self.cfg)
            self._refresh_profile_selectors()

    def _launch_active_game(self) -> None:
        prof = self.cfg.active_profile()
        url = prof.launch_url if prof else default_launch_url(self.cfg.game_edition)
        if url:
            emit("INFO", f"Launching game via URL: {url}")
            webbrowser.open(url)
            self._set_status(f"Launching {self._edition_label(self.cfg.game_edition)}...", "ok")
            return
        exe = Path(self.cfg.game_data_dir).parent / "Fallout76.exe"
        if exe.is_file():
            emit("INFO", f"Launching executable: {exe}")
            open_path_cross_platform(exe)
            return
        messagebox.showinfo("Launch Not Configured", "No launch URL or Fallout76.exe found for this profile (Game Pass can be launched from the Xbox app).")

    # ── Tab 5: Settings ─────────────────────────────────────────────────────

    def _build_settings_tab(self) -> None:
        self._build_section_header(
            self.tab_settings,
            "SETTINGS & EDITIONS",
            "Steam & Xbox/Game Pass detection • Themes • Environment API key status",
        )
        form = ttk.Frame(self.tab_settings)
        form.pack(fill=tk.X, anchor="n")

        self.var_data_dir = tk.StringVar(value=self.cfg.game_data_dir)
        self.var_ini_path = tk.StringVar(value=self.cfg.ini_path)
        self.var_dl_dir = tk.StringVar(value=self.cfg.downloads_dir)
        self.var_ba2_dir = tk.StringVar(value=self.cfg.ba2_tool_dir)
        self.var_api_key = tk.StringVar(value=self.cfg.nexus_api_key)
        self.var_edition = tk.StringVar(value=self._edition_label(self.cfg.game_edition))

        rows = [
            ("Fallout 76 Data Dir:", self.var_data_dir, False, "dir"),
            ("Custom INI Path:", self.var_ini_path, False, "file"),
            ("Downloads Dir:", self.var_dl_dir, False, "dir"),
            ("BA2 Engine / Studio Dir:", self.var_ba2_dir, False, "dir"),
            ("Nexus API Key (fallback):", self.var_api_key, True, ""),
        ]
        for idx, (label, var, masked, mode) in enumerate(rows):
            ttk.Label(form, text=label).grid(row=idx, column=0, sticky="w", pady=6, padx=(0, 8))
            ttk.Entry(form, textvariable=var, width=64, show="*" if masked else "").grid(
                row=idx, column=1, sticky="ew", pady=6
            )
            if mode == "dir":
                ttk.Button(form, text="Browse...", command=lambda v=var: self._pick_dir(v)).grid(
                    row=idx, column=2, padx=(6, 0)
                )
            elif mode == "file":
                ttk.Button(form, text="Browse...", command=lambda v=var: self._pick_file(v)).grid(
                    row=idx, column=2, padx=(6, 0)
                )
        ttk.Label(form, text="Game Edition:").grid(row=len(rows), column=0, sticky="w", pady=6, padx=(0, 8))
        ed_frame = ttk.Frame(form)
        ed_frame.grid(row=len(rows), column=1, sticky="w", pady=6)
        ed_combo = ttk.Combobox(ed_frame, textvariable=self.var_edition, values=list(EDITION_LABELS.values()), state="readonly", width=22)
        ed_combo.pack(side=tk.LEFT)
        ed_combo.bind("<<ComboboxSelected>>", self._on_edition_changed)
        ttk.Button(ed_frame, text="Auto-Detect Installs", command=self._auto_detect_installs).pack(side=tk.LEFT, padx=(8, 0))

        ttk.Label(form, text="Appearance / Theme:").grid(row=len(rows) + 1, column=0, sticky="w", pady=6, padx=(0, 8))
        settings_theme = ttk.Combobox(
            form,
            textvariable=self.theme_var,
            values=[THEME_LABELS[m] for m in THEME_MODES],
            state="readonly",
            width=18,
        )
        settings_theme.grid(row=len(rows) + 1, column=1, sticky="w", pady=6)
        settings_theme.bind("<<ComboboxSelected>>", self._on_theme_changed)
        form.columnconfigure(1, weight=1)

        env_state = "SET (takes precedence)" if os.getenv("NEXUS_API_KEY") else "not set"
        ttk.Label(
            self.tab_settings,
            text=f"Tip: Prefer NEXUS_API_KEY env var (currently {env_state}). Steam uses Fallout76Custom.ini; Game Pass uses Project76Custom.ini.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(10, 6))

        btn_row = ttk.Frame(self.tab_settings)
        btn_row.pack(anchor="w")
        ttk.Button(btn_row, text="Save Settings", style="Accent.TButton", command=self._save_settings).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btn_row, text="Validate API Key", command=self._validate_api).pack(side=tk.LEFT)

        pf = ttk.LabelFrame(self.tab_settings, text="Game Platform Profiles & Custom Icons", padding=8)
        pf.pack(fill=tk.BOTH, expand=True, pady=(12, 0))
        top_pf = ttk.Frame(pf)
        top_pf.pack(fill=tk.BOTH, expand=True)
        self.profiles_listbox = tk.Listbox(top_pf, height=4, font=("Consolas", 9))
        self.profiles_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        pb = ttk.Frame(top_pf, padding=(8, 0, 0, 0))
        pb.pack(side=tk.LEFT, fill=tk.Y)
        ttk.Button(pb, text="Set Active", command=self._activate_selected_profile).pack(fill=tk.X, pady=2)
        ttk.Button(pb, text="New Profile...", command=self._add_profile_dialog).pack(fill=tk.X, pady=2)
        ttk.Button(pb, text="Delete Profile", command=self._delete_selected_profile).pack(fill=tk.X, pady=2)

        icon_bar = ttk.Frame(pf, padding=(0, 8, 0, 0))
        icon_bar.pack(fill=tk.X)
        ttk.Label(icon_bar, text="Profile Icon Template:").pack(side=tk.LEFT, padx=(0, 6))
        for tpl_id, tpl_label in TEMPLATE_SPECS:
            ttk.Button(
                icon_bar,
                text=tpl_label,
                command=lambda t=tpl_id: self._set_profile_icon(f"template:{t}"),
            ).pack(side=tk.LEFT, padx=2)
        ttk.Button(
            icon_bar,
            text="Import Graphic...",
            style="Accent.TButton",
            command=self._import_profile_graphic,
        ).pack(side=tk.RIGHT)

    def _refresh_active_profile_icons(self) -> None:
        prof = self.cfg.active_profile()
        spec = prof.icon if prof else "template:owl"
        try:
            from PIL import ImageTk  # type: ignore[import-not-found]

            if hasattr(self, "sb_prof_icon_lbl"):
                im_sb = load_profile_icon(spec, size=34)
                ph_sb = ImageTk.PhotoImage(im_sb)
                self._tk_icon_refs["sb"] = ph_sb
                self.sb_prof_icon_lbl.configure(image=ph_sb)
            if hasattr(self, "hdr_prof_icon_lbl"):
                im_hd = load_profile_icon(spec, size=36)
                ph_hd = ImageTk.PhotoImage(im_hd)
                self._tk_icon_refs["hdr"] = ph_hd
                self.hdr_prof_icon_lbl.configure(image=ph_hd)
        except Exception:
            pass

    def _set_profile_icon(self, icon_spec: str) -> None:
        prof = self.cfg.active_profile()
        if prof is None:
            return
        prof.icon = icon_spec
        save_config(self.cfg)
        self._refresh_active_profile_icons()
        emit("OK", f"Updated icon for profile '{prof.name}' -> {icon_spec}")
        self._set_status(f"Profile icon updated for {prof.name}.", "ok")

    def _import_profile_graphic(self) -> None:
        prof = self.cfg.active_profile()
        if prof is None:
            return
        picked = filedialog.askopenfilename(
            title="Select custom profile icon graphic",
            filetypes=[("Images", "*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.ico"), ("All files", "*.*")],
        )
        if not picked:
            return
        try:
            saved_path = import_custom_icon(Path(picked), prof.id)
        except Exception as exc:
            emit_exception("Import profile icon", exc)
            messagebox.showerror("Icon Import Error", str(exc))
            return
        self._set_profile_icon(saved_path)

    def _on_edition_changed(self, _event: Any = None) -> None:
        label = self.var_edition.get()
        ed = next((k for k, v in EDITION_LABELS.items() if v == label), "steam")
        self.var_ini_path.set(str(default_ini_for_edition(ed)))
        self.edition_badge_var.set(self._edition_label(ed))

    def _auto_detect_installs(self) -> None:
        installs = discover_installs()
        if not installs:
            messagebox.showinfo("No Installs Found", "No Steam or Xbox/Game Pass Fallout 76 Data folders found.")
            return
        lines = [
            f"{i + 1}. [{self._edition_label(x['edition'])}] {x['data_dir']} (SeventySix.esm: {'Yes' if x['has_esm'] == '1' else 'No'})"
            for i, x in enumerate(installs)
        ]
        chosen = installs[0]
        self.var_data_dir.set(chosen["data_dir"])
        self.var_ini_path.set(chosen["ini_path"])
        self.var_edition.set(self._edition_label(chosen["edition"]))
        self.edition_badge_var.set(self._edition_label(chosen["edition"]))
        emit("OK", f"Detected {len(installs)} install(s); selected {self._edition_label(chosen['edition'])}: {chosen['data_dir']}")
        messagebox.showinfo("Installs Detected", "Found:\n" + "\n".join(lines) + "\n\nPopulated #1 — click Save Settings to persist.")

    # ── Tab 5: Activity Log ─────────────────────────────────────────────────

    def _build_log_tab(self) -> None:
        self._build_section_header(
            self.tab_log,
            "ACTIVITY LOG",
            "Live color-coded event stream & rotating diagnostics log",
        )
        top = ttk.Frame(self.tab_log)
        top.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(top, text=f"Log file: {LOG_FILE}", style="Muted.TLabel").pack(side=tk.LEFT)
        ttk.Button(top, text="Open Log File", command=self._open_log_file).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(top, text="Copy All", command=self._copy_log).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(top, text="Clear", command=self._clear_log).pack(side=tk.RIGHT)

        frame = ttk.Frame(self.tab_log)
        frame.pack(fill=tk.BOTH, expand=True)
        self.log_text = tk.Text(frame, wrap=tk.WORD, font=("Consolas", 9), state=tk.DISABLED)
        yscroll = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=yscroll.set)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        yscroll.pack(side=tk.RIGHT, fill=tk.Y)

    def _append_log_line(self, level: str, line: str) -> None:
        if not hasattr(self, "log_text"):
            return
        tag = f"lvl_{level}" if level in ("DEBUG", "INFO", "OK", "WARN", "ERROR") else "lvl_INFO"
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, line + "\n", tag)
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _clear_log(self) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _copy_log(self) -> None:
        content = self.log_text.get("1.0", tk.END).strip()
        self.root.clipboard_clear()
        self.root.clipboard_append(content)
        self.status_var.set("Copied Activity Log to clipboard.")

    def _open_log_file(self) -> None:
        if not LOG_FILE.is_file():
            messagebox.showinfo("No Log File", f"Log file not created yet:\n{LOG_FILE}")
            return
        open_path_cross_platform(LOG_FILE)

    def _pick_dir(self, var: tk.StringVar) -> None:
        chosen = filedialog.askdirectory(initialdir=var.get() or str(Path.home()))
        if chosen:
            var.set(chosen)

    def _pick_file(self, var: tk.StringVar) -> None:
        chosen = filedialog.askopenfilename(initialdir=str(Path(var.get()).parent) if var.get() else str(Path.home()))
        if chosen:
            var.set(chosen)

    def _save_settings(self) -> None:
        self.cfg.game_data_dir = self.var_data_dir.get().strip()
        self.cfg.ini_path = self.var_ini_path.get().strip()
        self.cfg.downloads_dir = self.var_dl_dir.get().strip()
        self.cfg.ba2_tool_dir = self.var_ba2_dir.get().strip()
        self.cfg.nexus_api_key = self.var_api_key.get().strip()
        ed = "gamepass" if self.var_edition.get() == "Game Pass" else detect_edition_for_path(self.cfg.game_data_dir)
        self.cfg.game_edition = ed
        self.edition_badge_var.set(self._edition_label(ed))
        raw_label = self.theme_var.get().strip()
        self.cfg.theme = LABEL_TO_MODE.get(raw_label, raw_label.lower()) if raw_label else "system"
        if self.cfg.theme not in THEME_MODES:
            self.cfg.theme = "system"
        save_config(self.cfg)
        self._apply_current_theme()
        self._refresh_load_order()
        self._refresh_ini_tweaks()
        self._refresh_ba2_list()
        emit("OK", f"Settings saved | edition={self._edition_label(ed)} | ini={self.cfg.ini_path}")
        self.status_var.set("Settings saved.")
        messagebox.showinfo("Settings Saved", "OwlManager76 settings saved.")


def run_gui() -> None:
    root = tk.Tk()
    root.withdraw()
    cfg_hint = load_config()
    splash = StartupSplash(root, theme_mode=cfg_hint.theme)
    try:
        splash.update("Loading multi-platform profiles & UI...", 35)
        app = OwlManager76App(root)
        splash.update("Applying native theme & DWM titlebar...", 75)
        app._apply_current_theme()
        splash.update("Ready!", 100)
    finally:
        root.after(280, splash.close)
        root.after(220, root.deiconify)
    root.mainloop()
