"""PyQt6 QSS stylesheet generator for all 5 OwlManager76 themes (zero unsupported QSS props)."""

from __future__ import annotations

import sys
from .theme import ThemePalette, resolve_theme, status_colors


def _font_stacks() -> tuple[str, str, str]:
    """Return (ui_font, display_font, mono_font) stacks tuned for Windows and Linux."""
    if sys.platform == "win32":
        return (
            "'Segoe UI', 'Inter', Arial, sans-serif",
            "'Segoe UI Semibold', 'Segoe UI', Arial, sans-serif",
            "'Cascadia Code', 'Consolas', monospace",
        )
    return (
        "'Inter', 'Noto Sans', 'Ubuntu', 'Cantarell', 'DejaVu Sans', sans-serif",
        "'Inter', 'Noto Sans', 'Ubuntu', 'Cantarell', sans-serif",
        "'JetBrains Mono', 'Noto Sans Mono', 'DejaVu Sans Mono', monospace",
    )


def build_qss(mode: str) -> tuple[str, ThemePalette]:
    """Return (qss_stylesheet, resolved_palette) adhering to Qt QSS box-model invariants."""
    pal = resolve_theme(mode)
    sc = status_colors(pal)
    d = pal.is_dark
    ui_font, display_font, mono_font = _font_stacks()

    # Theme-harmonized Easy Mode gradient tokens (adapted for all 5 themes)
    if pal.name == "mojave":
        hero_bg = "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #3B230B, stop:0.55 #2A1908, stop:1 #1A1107)"
        hero_border = "#FFC44D"
        hero_title_fg = "#FFF3D1"
        hero_sub_fg = "#E6BD73"
        nav_active_bg = "qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #45290C, stop:1 #2A1908)"
        card_blue = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2B1F11, stop:1 #1B130A)"
        card_amber = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3A250C, stop:1 #1B130A)"
        card_violet = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #321E12, stop:1 #1B130A)"
        card_cyan = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2B2412, stop:1 #1A1309)"
        card_emerald = "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #2D260F, stop:1 #1B150A)"
        card_feat = "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #4A2D0B, stop:0.6 #2C1B08, stop:1 #1C1309)"
    elif pal.name == "amoled":
        hero_bg = "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #082F49, stop:0.55 #0A1929, stop:1 #052E16)"
        hero_border = "#38BDF8"
        hero_title_fg = "#F8FAFC"
        hero_sub_fg = "#BAE6FD"
        nav_active_bg = "qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0C2538, stop:1 #070B12)"
        card_blue = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0B192C, stop:1 #070A0F)"
        card_amber = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1F1507, stop:1 #070A0F)"
        card_violet = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #17102B, stop:1 #070A0F)"
        card_cyan = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #082F49, stop:1 #070A0F)"
        card_emerald = "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #06281E, stop:1 #070B0E)"
        card_feat = "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #2B1A06, stop:0.6 #140D05, stop:1 #08090C)"
    else:
        hero_bg = (
            "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #064E3B, stop:0.55 #0F766E, stop:1 #1E3A8A)"
            if d
            else "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #D1FAE5, stop:0.55 #CCFBF1, stop:1 #DBEAFE)"
        )
        hero_border = "#10B981"
        hero_title_fg = "#FFFFFF" if d else "#064E3B"
        hero_sub_fg = "#CCFBF1" if d else "#115E59"
        nav_active_bg = pal.surface_alt if d else "#E6E8EC"
        card_blue = (
            "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #172554, stop:1 #1E293B)"
            if d
            else "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #EFF6FF, stop:1 #FFFFFF)"
        )
        card_amber = (
            "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #451A03, stop:1 #1F1B18)"
            if d
            else "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFBEB, stop:1 #FFFFFF)"
        )
        card_violet = (
            "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2E1065, stop:1 #1E1B2E)"
            if d
            else "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F5F3FF, stop:1 #FFFFFF)"
        )
        card_cyan = (
            "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #083344, stop:1 #1E293B)"
            if d
            else "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ECFEFF, stop:1 #FFFFFF)"
        )
        card_emerald = (
            "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #064E3B, stop:1 #0F292A)"
            if d
            else "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ECFDF5, stop:1 #FFFFFF)"
        )
        card_feat = (
            "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #451A03, stop:0.6 #291808, stop:1 #1C1917)"
            if d
            else "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #FEF3C7, stop:0.6 #FFFBEB, stop:1 #FFFFFF)"
        )

    adv_kpi_accents = ("#38BDF8", "#10B981", "#F59E0B", "#A855F7")
    if pal.name == "mojave":
        adv_kpi_accents = ("#FFC44D", "#8CE99A", "#FF8C42", "#D9A05B")

    qss = f"""
    QMainWindow, QDialog, QWidget#centralRoot {{
        background-color: {pal.bg};
        color: {pal.fg};
        font-family: {ui_font};
        font-size: 9pt;
    }}
    QWidget {{
        color: {pal.fg};
    }}
    QFrame#sidebar {{
        background-color: {pal.nav_bg};
        border-right: 1px solid {pal.border};
    }}
    QFrame#sbDivider, QFrame#headerStripe, QFrame#sectionRule {{
        background-color: {pal.accent};
        border: none;
    }}
    QLabel#sbGroupLabel {{
        color: {pal.fg_muted};
        font-size: 7.5pt;
        font-weight: 800;
        padding: 10px 14px 3px 14px;
        letter-spacing: 1px;
    }}
    QFrame#headerBar {{
        background-color: {pal.header_bg};
        border-bottom: 1px solid {pal.border};
    }}
    QFrame#statusBarFrame {{
        background-color: {pal.toolbar_bg};
        border-top: 1px solid {pal.border};
    }}
    QFrame#stickyActionBar {{
        background-color: {pal.surface_alt};
        border: 1px solid {pal.border};
        border-radius: 10px;
    }}
    QFrame#cardPanel {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-radius: 8px;
    }}
    QFrame#cardPanel:hover {{
        border: 1px solid {pal.accent};
    }}
    QFrame#advKpiCard_0 {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-top: 3px solid {adv_kpi_accents[0]};
        border-radius: 8px;
    }}
    QFrame#advKpiCard_1 {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-top: 3px solid {adv_kpi_accents[1]};
        border-radius: 8px;
    }}
    QFrame#advKpiCard_2 {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-top: 3px solid {adv_kpi_accents[2]};
        border-radius: 8px;
    }}
    QFrame#advKpiCard_3 {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-top: 3px solid {adv_kpi_accents[3]};
        border-radius: 8px;
    }}
    QFrame#advKpiCard_0:hover, QFrame#advKpiCard_1:hover, QFrame#advKpiCard_2:hover, QFrame#advKpiCard_3:hover {{
        border: 1px solid {pal.accent};
    }}
    QFrame#saveBar {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-radius: 8px;
    }}
    QLabel#brandTitle {{
        color: {pal.accent};
        font-family: {display_font};
        font-size: 13.5pt;
        font-weight: 900;
    }}
    QLabel#sbBrand {{
        color: {pal.accent};
        font-family: {display_font};
        font-size: 10.5pt;
        font-weight: 900;
    }}
    QLabel#sectionTitle {{
        color: {pal.accent};
        font-family: {display_font};
        font-size: 12pt;
        font-weight: 800;
    }}
    QLabel#mutedLabel {{
        color: {pal.fg_muted};
    }}
    QLabel#pillMuted {{
        background-color: {pal.pill_bg};
        color: {pal.header_fg};
        border: 1px solid {pal.border};
        border-radius: 9px;
        padding: 3px 10px;
        font-size: 8.5pt;
        font-weight: 600;
    }}
    QLabel#pillAccent {{
        background-color: {pal.accent};
        color: {pal.accent_fg};
        border-radius: 9px;
        padding: 3px 10px;
        font-size: 8.5pt;
        font-weight: 800;
    }}
    QLabel#easyStatusChipOk {{
        background-color: {"#064E3B" if d else "#D1FAE5"};
        color: {"#6EE7B7" if d else "#065F46"};
        border: 1px solid #10B981;
        border-radius: 10px;
        padding: 4px 12px;
        font-size: 8.5pt;
        font-weight: 700;
    }}
    QLabel#easyStatusChipWarn {{
        background-color: {"#451A03" if d else "#FEF3C7"};
        color: {"#FCD34D" if d else "#92400E"};
        border: 1px solid #F59E0B;
        border-radius: 10px;
        padding: 4px 12px;
        font-size: 8.5pt;
        font-weight: 700;
    }}
    QLabel#cardHeading {{
        color: {pal.fg_muted};
        font-size: 8pt;
        font-weight: 800;
    }}
    QLabel#cardValue {{
        color: {pal.fg};
        font-family: {display_font};
        font-size: 16pt;
        font-weight: 800;
    }}
    QFrame#easyReadinessStrip {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-radius: 10px;
    }}
    QTabWidget::pane {{
        background-color: transparent;
        border: 1px solid {pal.border};
        border-radius: 8px;
        top: -1px;
    }}
    QTabBar::tab {{
        background-color: {pal.surface_alt};
        color: {pal.fg_muted};
        border: 1px solid {pal.border};
        border-bottom: none;
        border-top-left-radius: 6px;
        border-top-right-radius: 6px;
        padding: 7px 16px;
        margin-right: 4px;
        font-weight: 700;
        font-size: 9pt;
    }}
    QTabBar::tab:hover {{
        color: {pal.fg};
        background-color: {pal.button_active};
    }}
    QTabBar::tab:selected {{
        background-color: {pal.card_bg};
        color: {pal.accent if d else pal.fg};
        border-top: 2px solid {pal.accent};
    }}
    QTabWidget#easySubTabs::pane {{
        background-color: transparent;
        border: none;
    }}
    QTabWidget#easySubTabs QTabBar::tab {{
        background-color: {pal.surface_alt};
        color: {pal.fg_muted};
        border: 1px solid {pal.border};
        border-radius: 10px;
        padding: 8px 18px;
        margin-right: 8px;
        font-size: 9.5pt;
        font-weight: 800;
    }}
    QTabWidget#easySubTabs QTabBar::tab:hover {{
        border: 1px solid #10B981;
        color: {pal.fg};
    }}
    QTabWidget#easySubTabs QTabBar::tab:selected {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10B981, stop:1 #14B8A6);
        color: #042F2E;
        border: none;
    }}
    QPushButton {{
        background-color: {pal.button_bg};
        color: {pal.fg};
        border: 1px solid {pal.border};
        border-radius: 6px;
        padding: 5px 12px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        background-color: {pal.button_active};
        border: 1px solid {pal.accent};
    }}
    QPushButton:disabled {{
        color: {pal.fg_muted};
        background-color: {pal.bg};
    }}
    QPushButton#btnAccent {{
        background-color: {pal.accent};
        color: {pal.accent_fg};
        border: 1px solid {pal.accent};
        font-weight: 700;
    }}
    QPushButton#btnAccent:hover {{
        background-color: {pal.accent_secondary};
    }}
    QPushButton#btnBigSave {{
        background-color: {pal.button_bg};
        color: {pal.fg};
        border: 1px solid {pal.border};
        border-radius: 6px;
        padding: 9px 22px;
        font-size: 10.5pt;
        font-weight: 700;
    }}
    QPushButton#btnBigSaveDirty {{
        background-color: {pal.accent};
        color: {pal.accent_fg};
        border: 1px solid {pal.accent};
        border-radius: 6px;
        padding: 9px 22px;
        font-size: 10.5pt;
        font-weight: 800;
    }}
    QPushButton#btnBigSaveDirty:hover {{
        background-color: {pal.accent_secondary};
    }}
    QPushButton#btnDanger {{
        background-color: {pal.button_bg};
        color: {sc['ERROR']};
        border: 1px solid {sc['ERROR']};
    }}
    QPushButton#btnDanger:hover {{
        background-color: {sc['ERROR']};
        color: #FFFFFF;
    }}
    QPushButton#navBtn {{
        background-color: transparent;
        color: {pal.nav_fg};
        border: none;
        border-left: 3px solid transparent;
        border-radius: 0px;
        padding: 8px 12px;
        text-align: left;
        font-size: 9pt;
        font-weight: 600;
    }}
    QPushButton#navBtn:hover {{
        background-color: {pal.nav_hover_bg};
        color: {"#FFFFFF" if d else pal.fg};
    }}
    QPushButton#navBtnActive {{
        background: {nav_active_bg};
        color: {pal.accent if d else pal.fg};
        border: none;
        border-left: 3px solid {pal.accent};
        border-radius: 0px;
        padding: 8px 12px;
        text-align: left;
        font-size: 9pt;
        font-weight: 800;
    }}
    QPushButton#lensBtn {{
        background-color: {pal.button_bg};
        color: {pal.fg_muted};
        border: 1px solid {pal.border};
        border-radius: 4px;
        padding: 4px 10px;
        font-weight: 600;
    }}
    QPushButton#lensBtnActive {{
        background-color: {pal.accent};
        color: {pal.accent_fg};
        border: 1px solid {pal.accent};
        border-radius: 4px;
        padding: 4px 10px;
        font-weight: 700;
    }}
    QPushButton#targetCustomActive {{
        background-color: {pal.accent};
        color: {pal.accent_fg};
        border: none;
        border-radius: 5px;
        padding: 6px 14px;
        font-weight: 800;
    }}
    QPushButton#targetPrefsActive {{
        background-color: #38BDF8;
        color: #000000;
        border: none;
        border-radius: 5px;
        padding: 6px 14px;
        font-weight: 800;
    }}
    QPushButton#targetInactive {{
        background-color: {pal.button_bg};
        color: {pal.fg_muted};
        border: 1px solid {pal.border};
        border-radius: 5px;
        padding: 6px 14px;
        font-weight: 600;
    }}
    QPushButton#modeBtnActive {{
        background-color: {pal.accent};
        color: {pal.accent_fg};
        border: none;
        border-radius: 4px;
        padding: 4px 11px;
        font-weight: 800;
    }}
    QPushButton#modeBtnInactive {{
        background-color: {pal.pill_bg};
        color: {pal.header_fg};
        border: none;
        border-radius: 4px;
        padding: 4px 11px;
        font-weight: 600;
    }}
    QPushButton#modeBtnEasyActive {{
        background-color: #10B981;
        color: #042F2E;
        border: none;
        border-radius: 10px;
        padding: 5px 14px;
        font-weight: 800;
    }}
    QLabel#modeBadgeEasy {{
        background-color: #10B981;
        color: #042F2E;
        border-radius: 10px;
        padding: 4px 12px;
        font-size: 8.5pt;
        font-weight: 800;
    }}
    QLabel#modeBadgeAdv {{
        background-color: {pal.accent};
        color: {pal.accent_fg};
        border-radius: 4px;
        padding: 4px 10px;
        font-size: 8.5pt;
        font-weight: 800;
    }}
    QPushButton#navBtnEasy {{
        background-color: {pal.nav_bg};
        color: {pal.nav_fg};
        border: none;
        border-radius: 8px;
        margin: 3px 10px;
        padding: 13px 16px;
        min-height: 22px;
        text-align: left;
        font-size: 10.5pt;
        font-weight: 700;
    }}
    QPushButton#navBtnEasy:hover {{
        background-color: {pal.nav_hover_bg};
        color: #FFFFFF;
    }}
    QPushButton#navBtnEasyActive {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10B981, stop:1 #06B6D4);
        color: #042F2E;
        border: none;
        border-radius: 10px;
        margin: 3px 10px;
        padding: 13px 16px;
        min-height: 22px;
        text-align: left;
        font-size: 10.5pt;
        font-weight: 800;
    }}
    QPushButton#navBtnEasyActive_home {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10B981, stop:1 #14B8A6);
        color: #042F2E;
        border: none;
        border-radius: 10px;
        margin: 3px 10px;
        padding: 13px 16px;
        min-height: 22px;
        text-align: left;
        font-size: 10.5pt;
        font-weight: 900;
    }}
    QPushButton#navBtnEasyActive_browse {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3B82F6, stop:1 #6366F1);
        color: #FFFFFF;
        border: none;
        border-radius: 10px;
        margin: 3px 10px;
        padding: 13px 16px;
        min-height: 22px;
        text-align: left;
        font-size: 10.5pt;
        font-weight: 900;
    }}
    QPushButton#navBtnEasyActive_ini {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #06B6D4, stop:1 #14B8A6);
        color: #042F2E;
        border: none;
        border-radius: 10px;
        margin: 3px 10px;
        padding: 13px 16px;
        min-height: 22px;
        text-align: left;
        font-size: 10.5pt;
        font-weight: 900;
    }}
    QPushButton#navBtnEasyActive_tweaks {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #F59E0B, stop:1 #F97316);
        color: #1C1917;
        border: none;
        border-radius: 10px;
        margin: 3px 10px;
        padding: 13px 16px;
        min-height: 22px;
        text-align: left;
        font-size: 10.5pt;
        font-weight: 900;
    }}
    QPushButton#navBtnEasyActive_settings {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8B5CF6, stop:1 #EC4899);
        color: #FFFFFF;
        border: none;
        border-radius: 10px;
        margin: 3px 10px;
        padding: 13px 16px;
        min-height: 22px;
        text-align: left;
        font-size: 10.5pt;
        font-weight: 900;
    }}
    QPushButton#btnLaunchEasy {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10B981, stop:1 #06B6D4);
        color: #042F2E;
        border: none;
        border-radius: 10px;
        padding: 12px 16px;
        font-size: 10.5pt;
        font-weight: 900;
    }}
    QPushButton#btnLaunchEasy:hover {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #34D399, stop:1 #22D3EE);
    }}
    QPushButton#btnEasyPlay {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #FBBF24, stop:1 #F97316);
        color: #1C1917;
        border: none;
        border-radius: 10px;
        padding: 12px 24px;
        font-size: 11pt;
        font-weight: 900;
    }}
    QPushButton#btnEasyPlay:hover {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #FCD34D, stop:1 #FB923C);
    }}
    QPushButton#btnEasyPrimary {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10B981, stop:1 #14B8A6);
        color: #042F2E;
        border: none;
        border-radius: 10px;
        padding: 10px 20px;
        font-size: 10.5pt;
        font-weight: 800;
    }}
    QPushButton#btnEasyPrimary:hover {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #34D399, stop:1 #2DD4BF);
    }}
    QPushButton#btnEasyBlue {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3B82F6, stop:1 #6366F1);
        color: #FFFFFF;
        border: none;
        border-radius: 10px;
        padding: 10px 18px;
        font-size: 10pt;
        font-weight: 800;
    }}
    QPushButton#btnEasyBlue:hover {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #60A5FA, stop:1 #818CF8);
    }}
    QPushButton#btnEasyAmber {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #F59E0B, stop:1 #F97316);
        color: #1C1917;
        border: none;
        border-radius: 10px;
        padding: 10px 18px;
        font-size: 10pt;
        font-weight: 800;
    }}
    QPushButton#btnEasyAmber:hover {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #FBBF24, stop:1 #FB923C);
    }}
    QPushButton#btnEasyViolet {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8B5CF6, stop:1 #EC4899);
        color: #FFFFFF;
        border: none;
        border-radius: 10px;
        padding: 10px 18px;
        font-size: 10pt;
        font-weight: 800;
    }}
    QPushButton#btnEasyViolet:hover {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #A78BFA, stop:1 #F472B6);
    }}
    QPushButton#btnEasyCyan {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #06B6D4, stop:1 #14B8A6);
        color: #042F2E;
        border: none;
        border-radius: 10px;
        padding: 10px 18px;
        font-size: 10pt;
        font-weight: 800;
    }}
    QPushButton#btnEasyCyan:hover {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #22D3EE, stop:1 #2DD4BF);
    }}
    QPushButton#btnDangerSoft {{
        background-color: {pal.surface_alt};
        color: {sc["ERROR"]};
        border: 1px solid {sc["ERROR"]};
        border-radius: 6px;
        padding: 5px 12px;
        font-weight: 700;
    }}
    QPushButton#btnDangerSoft:hover {{
        background-color: {sc["ERROR"]};
        color: #FFFFFF;
    }}
    QPushButton#btnXboxCopy {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #107C10, stop:1 #16A34A);
        color: #FFFFFF;
        border: none;
        border-radius: 7px;
        padding: 6px 14px;
        font-weight: 800;
    }}
    QPushButton#btnXboxCopy:hover {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #15803D, stop:1 #22C55E);
    }}
    QPushButton#btnHealthOk {{
        background-color: {pal.surface_alt};
        color: {sc["OK"]};
        border: 1px solid {sc["OK"]};
        border-radius: 7px;
        padding: 5px 12px;
        font-weight: 700;
    }}
    QPushButton#btnHealthWarn {{
        background-color: {pal.surface_alt};
        color: {sc["ERROR"]};
        border: 1px solid {sc["ERROR"]};
        border-radius: 7px;
        padding: 5px 12px;
        font-weight: 800;
    }}
    QPushButton#btnHealthWarn:hover {{
        background-color: {sc["ERROR"]};
        color: #FFFFFF;
    }}
    QFrame#easyHeroCard {{
        background: {hero_bg};
        border: 1px solid {hero_border};
        border-left: 5px solid {hero_border};
        border-radius: 14px;
    }}
    QFrame#easyStepCard {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-radius: 14px;
    }}
    QFrame#easyStepCard:hover {{
        border: 1px solid #10B981;
    }}
    QFrame#easyStepCard_mods {{
        background: {card_blue};
        border: 1px solid #3B82F6;
        border-top: 5px solid #3B82F6;
        border-radius: 14px;
    }}
    QFrame#easyStepCard_mods:hover {{
        border: 2px solid #60A5FA;
        border-top: 5px solid #60A5FA;
    }}
    QFrame#easyStepCard_look {{
        background: {card_amber};
        border: 1px solid #F59E0B;
        border-top: 5px solid #F59E0B;
        border-radius: 14px;
    }}
    QFrame#easyStepCard_look:hover {{
        border: 2px solid #FBBF24;
        border-top: 5px solid #FBBF24;
    }}
    QFrame#easyStepCard_setup {{
        background: {card_violet};
        border: 1px solid #8B5CF6;
        border-top: 5px solid #8B5CF6;
        border-radius: 14px;
    }}
    QFrame#easyStepCard_setup:hover {{
        border: 2px solid #A78BFA;
        border-top: 5px solid #A78BFA;
    }}
    QFrame#easyStepCard_order {{
        background: {card_cyan};
        border: 1px solid #06B6D4;
        border-top: 5px solid #06B6D4;
        border-radius: 14px;
    }}
    QFrame#easyStepCard_order:hover {{
        border: 2px solid #22D3EE;
        border-top: 5px solid #22D3EE;
    }}
    QFrame#easySetupFolder {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-left: 5px solid #F59E0B;
        border-radius: 12px;
    }}
    QFrame#easySetupTheme {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-left: 5px solid #EC4899;
        border-radius: 12px;
    }}
    QFrame#easySetupIcon {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-left: 5px solid #6366F1;
        border-radius: 12px;
    }}
    QFrame#easySetupUpdates {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-left: 5px solid #14B8A6;
        border-radius: 12px;
    }}
    QFrame#easyCtaBanner {{
        background-color: {pal.surface_alt};
        border: 1px solid {pal.border};
        border-radius: 12px;
    }}
    QLabel#easyHeroTitle {{
        color: {hero_title_fg};
        font-family: {display_font};
        font-size: 17pt;
        font-weight: 900;
    }}
    QLabel#easyHeroSub {{
        color: {hero_sub_fg};
        font-size: 10pt;
        font-weight: 600;
    }}
    QLabel#easyStepNum {{
        background-color: #10B981;
        color: #042F2E;
        border-radius: 12px;
        padding: 3px 10px;
        font-size: 10.5pt;
        font-weight: 900;
    }}
    QLabel#easyStepTitle {{
        color: {pal.fg};
        font-size: 12pt;
        font-weight: 800;
    }}
    QLabel#easyCardHeading {{
        color: #10B981;
        font-size: 9.5pt;
        font-weight: 900;
    }}
    QFrame#easyModCard {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-left: 4px solid #3B82F6;
        border-radius: 12px;
    }}
    QFrame#easyModCard:hover {{
        border: 1px solid #60A5FA;
        border-left: 4px solid #60A5FA;
    }}
    QFrame#easyModCard_feat {{
        background: {card_feat};
        border: 1px solid #F59E0B;
        border-left: 4px solid #F59E0B;
        border-radius: 12px;
    }}
    QFrame#easyModCard_feat:hover {{
        border: 1px solid #FBBF24;
        border-left: 4px solid #FBBF24;
    }}
    QFrame#easyModCard_ui {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-left: 4px solid #10B981;
        border-radius: 12px;
    }}
    QFrame#easyModCard_visuals {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-left: 4px solid #38BDF8;
        border-radius: 12px;
    }}
    QFrame#easyModCard_gameplay {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-left: 4px solid #A855F7;
        border-radius: 12px;
    }}
    QFrame#easyModCard_speed {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-left: 4px solid #F97316;
        border-radius: 12px;
    }}
    QFrame#easyModCardSelected {{
        background: {card_emerald};
        border: 2px solid #10B981;
        border-left: 5px solid #34D399;
        border-radius: 12px;
    }}
    QFrame#easyToggleCard {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-radius: 12px;
    }}
    QFrame#easyToggleCard:hover {{
        border: 1px solid #14B8A6;
    }}
    QFrame#easyToggleCardOn {{
        background: {card_emerald};
        border: 2px solid #10B981;
        border-radius: 12px;
    }}
    QFrame#easyPresetCard {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-top: 4px solid #38BDF8;
        border-radius: 14px;
    }}
    QFrame#easyPresetCard:hover {{
        border: 2px solid #38BDF8;
        border-top: 4px solid #38BDF8;
    }}
    QFrame#easyPresetCard_perf {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-top: 4px solid #F97316;
        border-radius: 14px;
    }}
    QFrame#easyPresetCard_perf:hover {{
        border: 2px solid #F97316;
        border-top: 4px solid #F97316;
    }}
    QFrame#easyPresetCard_full {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-top: 4px solid #EAB308;
        border-radius: 14px;
    }}
    QFrame#easyPresetCard_cam {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-top: 4px solid #A855F7;
        border-radius: 14px;
    }}
    QFrame#easyPresetCard_vis {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-top: 4px solid #38BDF8;
        border-radius: 14px;
    }}
    QFrame#easyPresetCard_prefs {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-top: 4px solid #10B981;
        border-radius: 14px;
    }}
    QFrame#easyFeaturedPresetCard {{
        background: {card_feat};
        border: 2px solid #F59E0B;
        border-top: 5px solid #FBBF24;
        border-radius: 14px;
    }}
    QFrame#easyFeaturedPresetCard:hover {{
        border: 2px solid #FCD34D;
        border-top: 5px solid #FCD34D;
    }}
    QLabel#easyFeaturedBadge {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #FBBF24, stop:1 #F97316);
        color: #1C1917;
        border-radius: 8px;
        padding: 2px 9px;
        font-size: 8pt;
        font-weight: 900;
    }}
    QLabel#easyPrimaryBadge {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10B981, stop:1 #06B6D4);
        color: #042F2E;
        border-radius: 8px;
        padding: 2px 9px;
        font-size: 8pt;
        font-weight: 900;
    }}
    QFrame#primaryPicksBar {{
        background: {card_feat};
        border: 1px solid #F59E0B;
        border-left: 5px solid #FBBF24;
        border-radius: 10px;
    }}
    QFrame#xscalStatusBar {{
        background-color: {pal.toolbar_bg};
        border: 1px solid {pal.border};
        border-left: 4px solid #06B6D4;
        border-radius: 6px;
    }}
    QLabel#easyModTitle {{
        color: {pal.fg};
        font-size: 10.5pt;
        font-weight: 800;
    }}
    QLabel#easyBadgeCount {{
        background-color: {pal.surface_alt};
        color: {pal.accent if pal.is_dark else pal.fg};
        border-radius: 8px;
        padding: 3px 8px;
        font-size: 8.5pt;
        font-weight: 700;
    }}
    QPushButton#easyPickBtn {{
        background-color: {pal.surface_alt};
        color: {pal.fg};
        border: 1px solid {pal.border};
        border-radius: 10px;
        padding: 8px 12px;
        font-size: 9.5pt;
        font-weight: 700;
    }}
    QPushButton#easyPickBtn:hover {{
        border: 1px solid #10B981;
    }}
    QPushButton#easyPickBtnActive {{
        background-color: #10B981;
        color: #042F2E;
        border: 2px solid #10B981;
        border-radius: 10px;
        padding: 8px 12px;
        font-size: 9.5pt;
        font-weight: 800;
    }}
    QPushButton#easyTogglePillOff {{
        background-color: {pal.surface_alt};
        color: {pal.fg_muted};
        border: 1px solid {pal.border};
        border-radius: 12px;
        padding: 5px 14px;
        font-size: 9pt;
        font-weight: 800;
    }}
    QPushButton#easyTogglePillOn {{
        background-color: #10B981;
        color: #042F2E;
        border: none;
        border-radius: 12px;
        padding: 5px 14px;
        font-size: 9pt;
        font-weight: 800;
    }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
        background-color: {pal.input_bg};
        color: {pal.fg};
        border: 1px solid {pal.border};
        border-radius: 6px;
        padding: 4px 8px;
        min-height: 24px;
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
        border: 1px solid {pal.accent};
    }}
    QComboBox QAbstractItemView {{
        background-color: {pal.surface};
        color: {pal.fg};
        selection-background-color: {pal.select_bg};
        selection-color: {pal.select_fg};
        border: 1px solid {pal.border};
    }}
    QTreeWidget, QTableWidget, QListWidget, QTextEdit, QPlainTextEdit {{
        background-color: {pal.surface};
        color: {pal.fg};
        border: 1px solid {pal.border};
        border-radius: 5px;
        selection-background-color: {pal.select_bg};
        selection-color: {pal.select_fg};
        alternate-background-color: {pal.row_alt};
    }}
    QTreeWidget::item {{
        padding: 4px 4px;
        min-height: 24px;
    }}
    QTreeWidget::item:hover {{
        background-color: {pal.nav_hover_bg};
    }}
    QTreeWidget::item:selected {{
        background-color: {pal.select_bg};
        color: {pal.select_fg};
    }}
    QTreeWidget::indicator {{
        width: 16px;
        height: 16px;
        border-radius: 3px;
        border: 1px solid {pal.fg_muted};
        background-color: {pal.input_bg};
    }}
    QTreeWidget::indicator:hover {{
        border: 1px solid {pal.accent};
    }}
    QTreeWidget::indicator:checked {{
        background-color: {pal.accent};
        border: 1px solid {pal.accent};
    }}
    QTreeWidget::indicator:selected {{
        border: 1px solid {pal.select_fg};
    }}
    QHeaderView::section {{
        background-color: {pal.surface_alt};
        color: {pal.accent if pal.is_dark else pal.fg};
        border: none;
        border-right: 1px solid {pal.border};
        border-bottom: 1px solid {pal.border};
        padding: 6px 8px;
        font-weight: 700;
    }}
    QHeaderView::section:hover {{
        background-color: {pal.button_active};
    }}
    QProgressBar {{
        background-color: {pal.surface};
        border: 1px solid {pal.border};
        border-radius: 4px;
        text-align: center;
        color: {pal.fg};
        min-height: 16px;
    }}
    QProgressBar::chunk {{
        background-color: {pal.accent};
        border-radius: 3px;
    }}
    QSplitter::handle {{
        background-color: {pal.border};
        width: 6px;
        height: 6px;
        margin: 2px;
    }}
    QSplitter::handle:hover {{
        background-color: {pal.accent};
    }}
    QScrollArea {{
        background: transparent;
        border: none;
    }}
    QScrollBar:vertical {{
        border: none;
        background: {pal.bg};
        width: 9px;
        border-radius: 4px;
    }}
    QScrollBar::handle:vertical {{
        background: {pal.button_active};
        min-height: 24px;
        border-radius: 4px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {pal.accent};
    }}
    QScrollBar:horizontal {{
        border: none;
        background: {pal.bg};
        height: 9px;
        border-radius: 4px;
    }}
    QScrollBar::handle:horizontal {{
        background: {pal.button_active};
        min-width: 24px;
        border-radius: 4px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background: {pal.accent};
    }}
    QGroupBox {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-radius: 8px;
        margin-top: 10px;
        padding: 12px 10px 10px 10px;
        font-weight: 700;
        color: {pal.accent};
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 10px;
        padding: 0 4px;
    }}
    QSlider::groove:horizontal {{
        background: {pal.border};
        height: 6px;
        border-radius: 3px;
    }}
    QSlider::sub-page:horizontal {{
        background: {pal.accent};
        border-radius: 3px;
    }}
    QSlider::handle:horizontal {{
        background: {pal.accent};
        width: 14px;
        height: 14px;
        margin: -4px 0;
        border-radius: 7px;
    }}
    QCheckBox::indicator {{
        width: 16px;
        height: 16px;
        border-radius: 3px;
        border: 1px solid {pal.border};
        background: {pal.input_bg};
    }}
    QCheckBox::indicator:checked {{
        background: {pal.accent};
        border: 1px solid {pal.accent};
    }}
    QToolTip {{
        background-color: {pal.header_bg};
        color: {pal.header_fg};
        border: 1px solid {pal.accent};
        border-radius: 6px;
        padding: 6px 10px;
        font-family: {mono_font};
        font-size: 8.5pt;
    }}
    QFrame#livePreviewFrame {{
        background-color: {pal.header_bg};
        border: 1px solid {pal.border};
        border-top: 3px solid {pal.accent};
        border-radius: 10px;
    }}
    QWidget#previewToolbar, QWidget#previewTelemetryBar {{
        background-color: {pal.toolbar_bg};
    }}
    QLabel#previewMetricPill {{
        background-color: {pal.surface_alt};
        color: {pal.fg};
        border: 1px solid {pal.border};
        border-radius: 6px;
        padding: 3px 9px;
        font-family: {mono_font};
        font-size: 8.2pt;
        font-weight: 700;
    }}
    QPlainTextEdit#liveDiffBox {{
        background-color: {pal.header_bg};
        color: {pal.header_fg};
        border: 1px solid {pal.border};
        border-radius: 6px;
        font-family: {mono_font};
        font-size: 8.5pt;
        padding: 6px;
    }}
    QPushButton#pipboySwatchBtn {{
        background-color: {pal.surface_alt};
        color: {pal.fg};
        border: 1px solid {pal.border};
        border-radius: 8px;
        padding: 6px 12px;
        font-size: 9pt;
        font-weight: 700;
    }}
    QPushButton#pipboySwatchBtn:hover {{
        border: 1px solid {pal.accent};
    }}
    QPushButton#pipboySwatchBtnActive {{
        background-color: {pal.accent};
        color: {pal.accent_fg};
        border: 2px solid {pal.accent};
        border-radius: 8px;
        padding: 6px 12px;
        font-size: 9pt;
        font-weight: 800;
    }}
    QPushButton#previewSceneBtn {{
        background-color: {pal.surface_alt};
        color: {pal.fg};
        border: 1px solid {pal.border};
        border-radius: 6px;
        padding: 4px 10px;
        font-size: 8.5pt;
        font-weight: 700;
    }}
    QPushButton#previewSceneBtn:hover {{
        border: 1px solid {pal.accent};
    }}
    QPushButton#previewSceneBtnActive {{
        background-color: {pal.accent};
        color: {pal.accent_fg};
        border: 1px solid {pal.accent};
        border-radius: 6px;
        padding: 4px 10px;
        font-size: 8.5pt;
        font-weight: 800;
    }}
    QLabel#dirtyBadge {{
        background-color: {sc["WARN"]};
        color: #111111;
        border-radius: 6px;
        padding: 3px 9px;
        font-size: 8.5pt;
        font-weight: 800;
    }}
    QFrame#checkSelectionBar {{
        background-color: {pal.toolbar_bg};
        border: 1px solid {pal.border};
        border-radius: 6px;
    }}
    QFrame#updateBanner {{
        background-color: {pal.toolbar_bg};
        border-bottom: 2px solid {pal.accent};
    }}
    QLabel#updateBannerLabel {{
        color: {pal.fg};
        font-weight: 700;
        font-size: 9.5pt;
    }}
    QLabel#syncedBadge {{
        background-color: {pal.surface_alt};
        color: {sc["OK"]};
        border: 1px solid {sc["OK"]};
        border-radius: 6px;
        padding: 2px 9px;
        font-size: 8.5pt;
        font-weight: 700;
    }}
    """
    return qss, pal
