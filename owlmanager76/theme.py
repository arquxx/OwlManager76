"""Native Windows theme detection and ttk/Tk theming (System, Light, Dark) with DWM titlebar."""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable

if TYPE_CHECKING:
    import tkinter as tk

THEME_MODES: tuple[str, ...] = ("system", "light", "dark", "mojave", "amoled")
THEME_LABELS: dict[str, str] = {
    "system": "System",
    "light": "Light",
    "dark": "Dark",
    "mojave": "Mojave Amber",
    "amoled": "Dark AMOLED",
}
LABEL_TO_MODE: dict[str, str] = {v: k for k, v in THEME_LABELS.items()}


@dataclass(frozen=True)
class ThemePalette:
    name: str
    is_dark: bool
    ttk_theme: str
    bg: str
    surface: str
    surface_alt: str
    fg: str
    fg_muted: str
    border: str
    accent: str
    accent_fg: str
    select_bg: str
    select_fg: str
    button_bg: str
    button_active: str
    input_bg: str
    tab_bg: str
    header_bg: str
    header_fg: str
    pill_bg: str
    accent_secondary: str
    row_alt: str
    nav_bg: str
    nav_fg: str
    nav_active_bg: str
    nav_active_fg: str
    nav_hover_bg: str
    card_bg: str
    toolbar_bg: str


LIGHT_PALETTE = ThemePalette(
    name="light",
    is_dark=False,
    ttk_theme="vista",
    bg="#f2f2f2",
    surface="#FFFFFF",
    surface_alt="#e9ebee",
    fg="#111111",
    fg_muted="#555555",
    border="#dddddd",
    accent="#775907",
    accent_fg="#FFFFFF",
    select_bg="#f9e18c",
    select_fg="#000000",
    button_bg="#e4e4e4",
    button_active="#d4d4d4",
    input_bg="#FFFFFF",
    tab_bg="#e4e4e4",
    header_bg="#171a1d",
    header_fg="#fefeca",
    pill_bg="#2F353B",
    accent_secondary="#ebc04b",
    row_alt="#f7f7f7",
    nav_bg="#f0f0f0",
    nav_fg="#111111",
    nav_active_bg="#ebc04b",
    nav_active_fg="#000000",
    nav_hover_bg="#d6d6d6",
    card_bg="#FFFFFF",
    toolbar_bg="#e9ebee",
)

# Exact QuickConfiguration2 (#546) dark tokens from src/assets/styles/index.scss & MyThemeProvider.tsx
DARK_PALETTE = ThemePalette(
    name="dark",
    is_dark=True,
    ttk_theme="clam",
    bg="#212529",
    surface="#2F353B",
    surface_alt="#171a1d",
    fg="#FFFFFF",
    fg_muted="#c0c4c8",
    border="#3d444b",
    accent="#ebc04b",
    accent_fg="#000000",
    select_bg="#495057",
    select_fg="#fefa8b",
    button_bg="#343a40",
    button_active="#495057",
    input_bg="#343a40",
    tab_bg="#111313",
    header_bg="#000000",
    header_fg="#fefeca",
    pill_bg="#2F353B",
    accent_secondary="#fed664",
    row_alt="#272c31",
    nav_bg="#000000",
    nav_fg="#fefeca",
    nav_active_bg="#fefa8b",
    nav_active_fg="#000000",
    nav_hover_bg="#2b2e31",
    card_bg="#2F353B",
    toolbar_bg="#171a1d",
)

MOJAVE_AMBER_PALETTE = ThemePalette(
    name="mojave",
    is_dark=True,
    ttk_theme="clam",
    bg="#150E07",
    surface="#1E150B",
    surface_alt="#2B1F11",
    fg="#FFD584",
    fg_muted="#BF9356",
    border="#4F391B",
    accent="#FFC44D",
    accent_fg="#150E07",
    select_bg="#634011",
    select_fg="#FFF7E6",
    button_bg="#291D0F",
    button_active="#3D2B16",
    input_bg="#0F0A05",
    tab_bg="#191108",
    header_bg="#0D0804",
    header_fg="#FFE4A3",
    pill_bg="#2E200F",
    accent_secondary="#FF8C42",
    row_alt="#24190D",
    nav_bg="#0A0603",
    nav_fg="#FFE4A3",
    nav_active_bg="#FFC44D",
    nav_active_fg="#0A0603",
    nav_hover_bg="#2E200F",
    card_bg="#1F160C",
    toolbar_bg="#110B05",
)

AMOLED_PALETTE = ThemePalette(
    name="amoled",
    is_dark=True,
    ttk_theme="clam",
    bg="#000000",
    surface="#07090D",
    surface_alt="#10141C",
    fg="#F4F6FA",
    fg_muted="#8A94A3",
    border="#222933",
    accent="#38BDF8",
    accent_fg="#000000",
    select_bg="#075985",
    select_fg="#FFFFFF",
    button_bg="#0F131A",
    button_active="#1B222E",
    input_bg="#040507",
    tab_bg="#06080B",
    header_bg="#000000",
    header_fg="#FFFFFF",
    pill_bg="#111827",
    accent_secondary="#34D399",
    row_alt="#0C1016",
    nav_bg="#000000",
    nav_fg="#E5E7EB",
    nav_active_bg="#38BDF8",
    nav_active_fg="#000000",
    nav_hover_bg="#111827",
    card_bg="#0A0D12",
    toolbar_bg="#05070A",
)


def detect_windows_dark_mode() -> bool:
    """Detect OS dark mode on Windows (registry), Linux (KDE/GNOME/GTK), and macOS."""
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return int(val) == 0
        except OSError:
            return False
    if sys.platform == "darwin":
        try:
            import subprocess

            out = subprocess.check_output(
                ["defaults", "read", "-g", "AppleInterfaceStyle"],
                stderr=subprocess.DEVNULL,
                timeout=1.5,
            )
            return b"dark" in out.lower()
        except Exception:
            return False
    # Linux / POSIX: check GTK_THEME, KDE kdeglobals, and GNOME gsettings
    import os
    from pathlib import Path

    gtk_theme = os.getenv("GTK_THEME", "").lower()
    if gtk_theme:
        if "dark" in gtk_theme:
            return True
        if "light" in gtk_theme:
            return False
    xdg_cfg = Path(os.getenv("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    kdeglobals = xdg_cfg / "kdeglobals"
    if kdeglobals.is_file():
        try:
            txt = kdeglobals.read_text(encoding="utf-8", errors="replace")
            for line in txt.splitlines():
                if line.strip().lower().startswith("colorscheme="):
                    return "dark" in line.lower()
        except OSError:
            pass
    try:
        import subprocess

        out = subprocess.check_output(
            ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
            stderr=subprocess.DEVNULL,
            timeout=1.5,
        )
        return b"prefer-dark" in out.lower()
    except Exception:
        return False


def resolve_theme(mode: str) -> ThemePalette:
    normalized = (mode or "system").strip().lower()
    if normalized == "dark":
        return DARK_PALETTE
    if normalized == "light":
        return LIGHT_PALETTE
    if normalized == "mojave":
        return MOJAVE_AMBER_PALETTE
    if normalized == "amoled":
        return AMOLED_PALETTE
    return DARK_PALETTE if detect_windows_dark_mode() else LIGHT_PALETTE


def tier_colors(pal: ThemePalette) -> dict[str, str]:
    """Return readable foreground colors per standing tier for the active theme."""
    if not pal.is_dark:
        return {
            "Primary": "#B45309",
            "Featured": "#9A6700",
            "Active Giant": "#0550AE",
            "Rising Star": "#9A6700",
            "Hidden Gem": "#116329",
            "Classic Giant": "#6E40C9",
            "Active": "#1B1F24",
            "Established": "#4B5563",
            "Stale": "#8C959F",
            "Obsolete": "#CF222E",
            "Niche": "#57606A",
        }
    if pal.name == "mojave":
        return {
            "Primary": "#FFC44D",
            "Featured": "#FFB642",
            "Active Giant": "#FFD97D",
            "Rising Star": "#FF9F1C",
            "Hidden Gem": "#A7F3A0",
            "Classic Giant": "#D9A05B",
            "Active": "#FFE3B3",
            "Established": "#C7A270",
            "Stale": "#7A6245",
            "Obsolete": "#FF6B6B",
            "Niche": "#B88E56",
        }
    if pal.name == "amoled":
        return {
            "Primary": "#FBBF24",
            "Featured": "#38BDF8",
            "Active Giant": "#38BDF8",
            "Rising Star": "#FBBF24",
            "Hidden Gem": "#34D399",
            "Classic Giant": "#C084FC",
            "Active": "#F2F4F8",
            "Established": "#A3B1C2",
            "Stale": "#5C6670",
            "Obsolete": "#F87171",
            "Niche": "#9CA3AF",
        }
    return {
        "Primary": "#FBBF24",
        "Featured": "#F59E0B",
        "Active Giant": "#60A5FA",
        "Rising Star": "#F59E0B",
        "Hidden Gem": "#34D399",
        "Classic Giant": "#C084FC",
        "Active": "#E6EDF3",
        "Established": "#9BA7B4",
        "Stale": "#64748B",
        "Obsolete": "#F85149",
        "Niche": "#94A3B8",
    }


def status_colors(pal: ThemePalette) -> dict[str, str]:
    """Return semantic foreground colors for logs, audit severities, file categories, and missing mods."""
    if not pal.is_dark:
        return {
            "INFO": "#1B1F24",
            "DEBUG": "#6E7781",
            "OK": "#116329",
            "WARN": "#9A6700",
            "ERROR": "#CF222E",
            "MAIN": "#0550AE",
            "UPDATE": "#9A6700",
            "OPTIONAL": "#6E7781",
            "OLD_VERSION": "#8C959F",
            "MISSING": "#CF222E",
        }
    if pal.name == "mojave":
        return {
            "INFO": "#FFE3B3",
            "DEBUG": "#9E7E52",
            "OK": "#8CE99A",
            "WARN": "#FFB642",
            "ERROR": "#FF6B6B",
            "MAIN": "#FFD97D",
            "UPDATE": "#FF9F1C",
            "OPTIONAL": "#B88E56",
            "OLD_VERSION": "#7A6245",
            "MISSING": "#FF6B6B",
        }
    if pal.name == "amoled":
        return {
            "INFO": "#E5E7EB",
            "DEBUG": "#6B7280",
            "OK": "#34D399",
            "WARN": "#FBBF24",
            "ERROR": "#F87171",
            "MAIN": "#38BDF8",
            "UPDATE": "#FBBF24",
            "OPTIONAL": "#9CA3AF",
            "OLD_VERSION": "#5C6670",
            "MISSING": "#F87171",
        }
    return {
        "INFO": "#E6EDF3",
        "DEBUG": "#7D8590",
        "OK": "#3FB950",
        "WARN": "#F59E0B",
        "ERROR": "#F85149",
        "MAIN": "#60A5FA",
        "UPDATE": "#F59E0B",
        "OPTIONAL": "#9BA7B4",
        "OLD_VERSION": "#64748B",
        "MISSING": "#F85149",
    }


def apply_dwm_titlebar(root: tk.Tk, is_dark: bool) -> None:
    """Apply native Windows 10/11 immersive dark/light titlebar via dwmapi."""
    if sys.platform != "win32":
        return
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        if not hwnd:
            hwnd = root.winfo_id()
        value = ctypes.c_int(1 if is_dark else 0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (19 on older Win10 builds)
        dwmapi = ctypes.windll.dwmapi
        res = dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
        if res != 0:
            dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


def apply_theme(
    root: tk.Tk,
    mode: str,
    *,
    listboxes: Iterable[tk.Listbox] = (),
    texts: Iterable[tk.Text] = (),
) -> ThemePalette:
    """Apply native Windows palette to ttk widgets, classic Tk widgets, and window titlebar."""
    from tkinter import ttk

    pal = resolve_theme(mode)
    style = ttk.Style(root)

    available = set(style.theme_names())
    target_theme = pal.ttk_theme if pal.ttk_theme in available else "clam"
    style.theme_use(target_theme)

    root.configure(bg=pal.bg)
    # Style Combobox popdown Listbox globally
    root.option_add("*TCombobox*Listbox.background", pal.input_bg)
    root.option_add("*TCombobox*Listbox.foreground", pal.fg)
    root.option_add("*TCombobox*Listbox.selectBackground", pal.select_bg)
    root.option_add("*TCombobox*Listbox.selectForeground", pal.select_fg)

    if pal.is_dark or target_theme == "clam":
        style.configure(".", background=pal.bg, foreground=pal.fg, fieldbackground=pal.input_bg, bordercolor=pal.border)
        style.configure("TFrame", background=pal.bg)
        style.configure("TPanedwindow", background=pal.bg)
        style.configure("TSeparator", background=pal.border)
        style.configure("TLabelframe", background=pal.bg, bordercolor=pal.border, relief="solid")
        style.configure("TLabelframe.Label", background=pal.bg, foreground=pal.accent)
        style.configure("TLabel", background=pal.bg, foreground=pal.fg, font=("Segoe UI", 9))
        style.configure("Muted.TLabel", background=pal.bg, foreground=pal.fg_muted, font=("Segoe UI", 9))
        style.configure("SectionTitle.TLabel", background=pal.bg, foreground=pal.accent, font=("Segoe UI Semibold", 12))
        style.configure("SectionSub.TLabel", background=pal.bg, foreground=pal.fg_muted, font=("Segoe UI", 9))
        style.configure("TCheckbutton", background=pal.bg, foreground=pal.fg, font=("Segoe UI", 9))
        style.map("TCheckbutton", background=[("active", pal.bg)], foreground=[("disabled", pal.fg_muted)])

        style.configure("TButton", background=pal.button_bg, foreground=pal.fg, bordercolor=pal.border, padding=(9, 4), font=("Segoe UI", 9))
        style.map(
            "TButton",
            background=[("active", pal.button_active), ("pressed", pal.select_bg), ("disabled", pal.bg)],
            foreground=[("disabled", pal.fg_muted)],
        )
        style.configure("Accent.TButton", background=pal.accent, foreground=pal.accent_fg, bordercolor=pal.accent, padding=(12, 4), font=("Segoe UI Semibold", 9))
        style.map(
            "Accent.TButton",
            background=[("active", pal.accent_secondary), ("pressed", pal.select_bg)],
            foreground=[("active", pal.accent_fg), ("pressed", pal.select_fg)],
        )
        style.configure("Lens.TButton", background=pal.button_bg, foreground=pal.fg_muted, bordercolor=pal.border, padding=(9, 3), font=("Segoe UI", 9))
        style.map("Lens.TButton", background=[("active", pal.button_active)], foreground=[("active", pal.fg)])
        style.configure("LensActive.TButton", background=pal.accent, foreground=pal.accent_fg, bordercolor=pal.accent, padding=(9, 3), font=("Segoe UI Semibold", 9))
        style.map("LensActive.TButton", background=[("active", pal.accent_secondary)], foreground=[("active", pal.accent_fg)])

        style.configure("TEntry", fieldbackground=pal.input_bg, foreground=pal.fg, insertcolor=pal.fg, bordercolor=pal.border)
        style.map("TEntry", fieldbackground=[("readonly", pal.surface_alt)], bordercolor=[("focus", pal.accent)])

        style.configure(
            "TCombobox",
            fieldbackground=pal.input_bg,
            background=pal.button_bg,
            foreground=pal.fg,
            arrowcolor=pal.fg,
            bordercolor=pal.border,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", pal.input_bg)],
            foreground=[("readonly", pal.fg)],
            selectbackground=[("readonly", pal.input_bg)],
            selectforeground=[("readonly", pal.fg)],
            bordercolor=[("focus", pal.accent)],
        )

        style.configure("TNotebook", background=pal.bg, bordercolor=pal.border, tabmargins=(4, 4, 4, 0))
        style.configure(
            "TNotebook.Tab",
            background=pal.tab_bg,
            foreground=pal.fg_muted,
            padding=(14, 7),
            bordercolor=pal.border,
            font=("Segoe UI Semibold", 9),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", pal.surface_alt), ("active", pal.button_active)],
            foreground=[("selected", pal.accent if pal.is_dark else pal.fg), ("active", pal.fg)],
        )

        style.configure(
            "Treeview",
            background=pal.surface,
            fieldbackground=pal.surface,
            foreground=pal.fg,
            bordercolor=pal.border,
            rowheight=26,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Treeview.Heading",
            background=pal.surface_alt,
            foreground=pal.accent if pal.is_dark else pal.fg,
            bordercolor=pal.border,
            relief="flat",
            padding=(5, 6),
            font=("Segoe UI Semibold", 9),
        )
        style.map(
            "Treeview",
            background=[("selected", pal.select_bg)],
            foreground=[("selected", pal.select_fg)],
        )
        style.map("Treeview.Heading", background=[("active", pal.button_active)])

        style.configure(
            "TProgressbar",
            background=pal.accent,
            troughcolor=pal.surface,
            bordercolor=pal.border,
        )
        style.configure(
            "Vertical.TScrollbar",
            background=pal.button_bg,
            troughcolor=pal.bg,
            arrowcolor=pal.fg,
            bordercolor=pal.border,
        )
        style.map("Vertical.TScrollbar", background=[("active", pal.button_active)])
    else:
        # Preserve authentic native Windows vista styling in Light mode
        style.configure("Muted.TLabel", foreground=pal.fg_muted, font=("Segoe UI", 9))
        style.configure("SectionTitle.TLabel", foreground=pal.accent, font=("Segoe UI Semibold", 12))
        style.configure("SectionSub.TLabel", foreground=pal.fg_muted, font=("Segoe UI", 9))
        style.configure("Accent.TButton", padding=(12, 4), font=("Segoe UI Semibold", 9))
        style.configure("Lens.TButton", padding=(9, 3), font=("Segoe UI", 9))
        style.configure("LensActive.TButton", padding=(9, 3), font=("Segoe UI Semibold", 9))
        style.configure("Treeview", rowheight=26, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", font=("Segoe UI Semibold", 9))

    # Classic non-ttk Tk widgets need explicit colors
    for lb in listboxes:
        lb.configure(
            bg=pal.surface,
            fg=pal.fg,
            selectbackground=pal.select_bg,
            selectforeground=pal.select_fg,
            highlightthickness=1,
            highlightbackground=pal.border,
            highlightcolor=pal.accent,
            relief="flat",
        )
    for txt in texts:
        txt.configure(
            bg=pal.surface,
            fg=pal.fg,
            insertbackground=pal.fg,
            selectbackground=pal.select_bg,
            selectforeground=pal.select_fg,
            highlightthickness=1,
            highlightbackground=pal.border,
            highlightcolor=pal.accent,
            relief="flat",
        )

    apply_dwm_titlebar(root, pal.is_dark)
    return pal
