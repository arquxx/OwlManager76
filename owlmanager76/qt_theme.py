"""PyQt6 stylesheet, palette, and font setup for all 5 OwlManager76 themes.

Rules (see design.md): the same vault blue, gold and typeface as the website, flat
surfaces, and one highlight color per theme for the selected item and the main action.
"""

from __future__ import annotations

import sys
from pathlib import Path

from .theme import ThemePalette, resolve_theme, status_colors

DISPLAY_FAMILY = "National Park"


def asset_dir() -> Path:
    root = getattr(sys, "_MEIPASS", None)
    return (Path(root) if root else Path(__file__).resolve().parent.parent) / "assets"


def _font_stacks() -> tuple[str, str, str]:
    """Return (ui_font, display_font, mono_font) stacks tuned for Windows and Linux."""
    if sys.platform == "win32":
        return (
            f"'{DISPLAY_FAMILY}', 'Segoe UI', Arial, sans-serif",
            f"'{DISPLAY_FAMILY}', 'Segoe UI Semibold', 'Segoe UI', Arial, sans-serif",
            "'Cascadia Code', 'Consolas', monospace",
        )
    return (
        f"'{DISPLAY_FAMILY}', 'Inter', 'Noto Sans', 'Ubuntu', 'Cantarell', 'DejaVu Sans', sans-serif",
        f"'{DISPLAY_FAMILY}', 'Inter', 'Noto Sans', 'Ubuntu', 'Cantarell', sans-serif",
        "'JetBrains Mono', 'Noto Sans Mono', 'DejaVu Sans Mono', monospace",
    )


def load_app_fonts() -> None:
    """Register the bundled typeface and make it the default. The stacks above cover a missing file."""
    from PyQt6.QtGui import QFont, QFontDatabase
    from PyQt6.QtWidgets import QApplication

    for path in sorted((asset_dir() / "fonts").glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(path))
    font = QFont()
    font.setFamilies([DISPLAY_FAMILY, "Segoe UI", "Inter", "Noto Sans", "Ubuntu", "Cantarell", "DejaVu Sans"])
    font.setPointSize(10)
    QApplication.setFont(font)


def build_qpalette(pal: ThemePalette):
    """Return a QPalette matching the theme, so unstyled surfaces never show OS colors."""
    from PyQt6.QtGui import QColor, QPalette

    qp = QPalette()
    role = QPalette.ColorRole
    for target, color in (
        (role.Window, pal.bg),
        (role.WindowText, pal.fg),
        (role.Base, pal.surface),
        (role.AlternateBase, pal.row_alt),
        (role.Text, pal.fg),
        (role.PlaceholderText, pal.fg_muted),
        (role.Button, pal.button_bg),
        (role.ButtonText, pal.fg),
        (role.ToolTipBase, pal.header_bg),
        (role.ToolTipText, pal.header_fg),
        (role.Highlight, pal.select_bg),
        (role.HighlightedText, pal.select_fg),
        (role.Link, pal.accent),
    ):
        qp.setColor(target, QColor(color))
    for target in (role.WindowText, role.Text, role.ButtonText):
        qp.setColor(QPalette.ColorGroup.Disabled, target, QColor(pal.fg_muted))
    return qp


def _mix(top: str, base: str, amount: float) -> str:
    """Blend `amount` of `top` over `base`, both #rrggbb."""
    t, b = (tuple(int(c.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4)) for c in (top, base))
    return "#" + "".join(f"{round(x * amount + y * (1 - amount)):02x}" for x, y in zip(t, b))


def _image_rule(selector: str, name: str, extra: str = "") -> str:
    path = asset_dir() / "ui" / f"{name}.png"
    if not path.is_file():
        return ""
    return f'{selector} {{ image: url("{path.as_posix()}"); {extra} }}'


def mono_font(size: int):
    from PyQt6.QtGui import QFont

    font = QFont()
    font.setFamilies(["Cascadia Code", "Consolas", "JetBrains Mono", "Noto Sans Mono", "DejaVu Sans Mono"])
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(size)
    return font


def build_qss(mode: str) -> tuple[str, ThemePalette]:
    """Return (qss_stylesheet, resolved_palette) adhering to Qt QSS box-model invariants."""
    pal = resolve_theme(mode)
    sc = status_colors(pal)
    d = pal.is_dark
    ui_font, display_font, mono_font = _font_stacks()

    picked_bg = _mix(pal.accent, pal.card_bg, 0.12)
    line_strong = _mix(pal.fg, pal.card_bg, 0.34)
    chevron = _image_rule("QComboBox::down-arrow", "chevron-light" if d else "chevron-dark", "width: 12px; height: 12px;")
    ink = "light" if d else "dark"
    spin_arrows = _image_rule("QSpinBox::up-arrow", f"chevron-up-{ink}", "width: 9px; height: 9px;") + _image_rule(
        "QSpinBox::down-arrow", f"chevron-{ink}", "width: 9px; height: 9px;"
    )
    tick_ink = "tick-dark" if d else "tick-light"
    tick = _image_rule(
        "QCheckBox::indicator:checked, QTreeWidget::indicator:checked, QListView::indicator:checked", tick_ink
    )

    qss = f"""
    QMainWindow, QDialog, QWidget#centralRoot {{
        background-color: {pal.bg};
        color: {pal.fg};
        font-family: {ui_font};
        font-size: 10pt;
    }}
    QWidget {{
        color: {pal.fg};
    }}
    QScrollArea, QScrollArea > QWidget > QWidget {{
        background: transparent;
        border: none;
    }}

    /* Navigation rail */
    QFrame#sidebar {{
        background-color: {pal.nav_bg};
        border: none;
        
    }}
    QLabel#sbBrand {{
        color: {pal.nav_fg};
        font-family: {display_font};
        font-size: 13pt;
        font-weight: 800;
    }}
    QLabel#sbVersion {{
        color: {_mix(pal.nav_fg, pal.nav_bg, 0.66)};
    }}
    QPushButton#navToggle {{
        background-color: transparent;
        color: {pal.nav_fg};
        border: none;
        padding: 4px;
        font-size: 13pt;
    }}
    QPushButton#navToggle:hover {{
        background-color: {pal.nav_hover_bg};
    }}
    QLabel#sbGroupLabel {{
        color: {_mix(pal.nav_fg, pal.nav_bg, 0.66)};
        font-size: 8.5pt;
        padding: 14px 16px 4px 16px;
    }}
    QPushButton#navBtn, QPushButton#navBtnActive, QPushButton#navBtnEasy, QPushButton#navBtnEasyActive {{
        background-color: transparent;
        color: {pal.nav_fg};
        border: none;
        border-radius: 6px;
        margin: 1px 10px;
        padding: 7px 10px;
        text-align: left;
        font-family: {display_font};
        font-size: 11pt;
        font-weight: 700;
    }}
    QPushButton#navBtnEasy, QPushButton#navBtnEasyActive {{
        margin: 3px 10px;
        padding: 11px 12px;
        font-size: 13pt;
    }}
    QPushButton#navBtn:hover, QPushButton#navBtnEasy:hover {{
        background-color: {pal.nav_hover_bg};
    }}
    QPushButton#navBtnActive, QPushButton#navBtnEasyActive {{
        background-color: {pal.nav_active_bg};
        color: {pal.nav_active_fg};
    }}
    QPushButton#navBtn:focus, QPushButton#navBtnEasy:focus {{
        border: 1px solid {pal.accent};
    }}

    /* Header and status bar */
    QFrame#headerBar {{
        background-color: {pal.toolbar_bg};
        border-bottom: 1px solid {pal.border};
    }}
    QFrame#statusBarFrame {{
        background-color: {pal.toolbar_bg};
        border-top: 1px solid {pal.border};
    }}
    QLabel#headerProfile {{
        font-weight: 700;
    }}
    QPushButton#modeBtnActive, QPushButton#modeBtnInactive {{
        background-color: transparent;
        color: {pal.fg};
        border: 1px solid {line_strong};
        border-radius: 6px;
        padding: 6px 16px;
        font-weight: 600;
    }}
    QPushButton#modeBtnInactive:hover {{
        background-color: {pal.button_active};
    }}
    QPushButton#modeBtnActive {{
        background-color: {pal.nav_active_bg};
        color: {pal.nav_active_fg};
        border: 1px solid {pal.nav_active_bg};
    }}
    QFrame#updateBanner {{
        background-color: {picked_bg};
        border-bottom: 1px solid {pal.accent};
    }}
    QLabel#updateBannerLabel {{
        font-weight: 600;
    }}

    /* Text roles */
    QLabel#sectionTitle {{
        color: {pal.fg};
        font-family: {display_font};
        font-size: 20pt;
        font-weight: 800;
    }}
    QLabel#easyHeroTitle {{
        color: {pal.fg};
        font-family: {display_font};
        font-size: 31pt;
        font-weight: 800;
    }}
    QLabel#easyHeroSub {{
        color: {pal.fg};
        font-size: 12pt;
    }}
    QLabel#bannerSub {{
        color: {pal.fg};
    }}
    QLabel#mutedLabel, QLabel#cardHeading {{
        color: {pal.fg_muted};
    }}
    QLabel#cardValue, QLabel#factOk, QLabel#factWarn, QLabel#easyStepTitle {{
        color: {pal.fg};
        font-family: {display_font};
        font-size: 14pt;
        font-weight: 800;
    }}
    QLabel#cardValue {{
        font-size: 21pt;
        color: {pal.accent};
    }}
    QLabel#factWarn {{
        color: {sc["WARN"]};
    }}
    QLabel#easyModTitle, QLabel#easyCardHeading {{
        color: {pal.fg};
        font-size: 10.5pt;
        font-weight: 700;
    }}
    QLabel#pillMuted, QLabel#pillAccent, QLabel#easyBadgeCount {{
        color: {pal.fg_muted};
    }}
    QLabel#pillAccent, QLabel#easyFeaturedBadge, QLabel#easyPrimaryBadge {{
        color: {pal.accent};
        font-weight: 700;
    }}
    QLabel#easyFraudBadge {{
        color: {sc["ERROR"]};
        font-weight: 700;
        border: 1px solid {sc["ERROR"]};
        border-radius: 4px;
        padding: 1px 6px;
    }}
    QLabel#easyPresetBadge {{
        color: {sc["OK"]};
        font-weight: 700;
        border: 1px solid {sc["OK"]};
        border-radius: 4px;
        padding: 1px 6px;
    }}
    QLabel#easyThumb {{
        background-color: {pal.toolbar_bg};
        border: 1px solid {pal.border};
        border-radius: 6px;
    }}
    QLabel#previewMetricPill {{
        color: {pal.fg};
        font-family: {mono_font};
        font-size: 9pt;
        padding: 2px 10px 2px 0px;
    }}
    QLabel#dirtyBadge {{
        color: {sc["WARN"]};
        font-weight: 700;
    }}
    QLabel#syncedBadge {{
        color: {sc["OK"]};
        font-weight: 600;
    }}

    /* Surfaces */
    QFrame#cardPanel, QFrame#advKpiCard, QFrame#easyHeroCard, QFrame#easyReadinessStrip,
    QFrame#easyStepCard, QFrame#easySetupCard, QFrame#easyModCard, QFrame#easyModCardSelected,
    QFrame#easyModCardFlagged, QFrame#easyToggleCard, QFrame#easyToggleCardOn, QFrame#easyPresetCard, QFrame#easyFeaturedPresetCard {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-radius: 6px;
    }}
    QFrame#easyModCardFlagged {{
        border: 1px solid {sc["ERROR"]};
        background-color: {_mix(sc["ERROR"], pal.card_bg, 0.08)};
    }}
    QFrame#easyHeroCard {{
        background-color: transparent;
        border: none;
    }}
    QFrame#easyModCard:hover, QFrame#easyPresetCard:hover {{
        border-color: {line_strong};
    }}
    QFrame#easyModCardSelected, QFrame#easyFeaturedPresetCard {{
        background-color: {picked_bg};
        border: 1px solid {pal.accent};
    }}
    QFrame#stickyActionBar, QFrame#saveBar, QFrame#checkSelectionBar, QFrame#primaryPicksBar, QFrame#xscalStatusBar, QFrame#vitalActionsBar {{
        background-color: {pal.toolbar_bg};
        border: 1px solid {pal.border};
        border-radius: 6px;
    }}
    QGroupBox {{
        background-color: {pal.card_bg};
        border: 1px solid {pal.border};
        border-radius: 6px;
        margin-top: 26px;
        padding: 14px 12px 12px 12px;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 0px;
        padding: 2px 0px 6px 0px;
        color: {pal.fg};
    }}

    /* Tabs */
    QTabWidget::pane {{
        background-color: transparent;
        border: none;
        border-top: 1px solid {pal.border};
    }}
    QTabBar {{
        background-color: transparent;
    }}
    QTabBar::tab {{
        background-color: transparent;
        color: {pal.fg_muted};
        border: none;
        border-bottom: 3px solid transparent;
        padding: 8px 2px;
        margin-right: 22px;
        font-size: 10pt;
        font-weight: 600;
    }}
    QTabBar::tab:hover {{
        color: {pal.fg};
    }}
    QTabBar::tab:selected {{
        color: {pal.fg};
        border-bottom: 3px solid {pal.accent};
    }}

    /* Buttons */
    QPushButton {{
        background-color: {pal.button_bg};
        color: {pal.fg};
        border: 1px solid {pal.border};
        border-radius: 6px;
        padding: 6px 13px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        background-color: {pal.button_active};
    }}
    QPushButton:focus {{
        border: 1px solid {pal.accent};
    }}
    QPushButton:disabled {{
        color: {pal.fg_muted};
        background-color: transparent;
    }}
    QPushButton#btnAccent, QPushButton#btnEasyPrimary, QPushButton#btnEasyPlay, QPushButton#btnBigSaveDirty {{
        background-color: {pal.accent};
        color: {pal.accent_fg};
        border: 1px solid {pal.accent};
        font-weight: 700;
    }}
    QPushButton#btnAccent:hover, QPushButton#btnEasyPrimary:hover, QPushButton#btnEasyPlay:hover,
    QPushButton#btnBigSaveDirty:hover {{
        background-color: {_mix(pal.fg, pal.accent, 0.18)};
    }}
    QPushButton#btnAccent:focus, QPushButton#btnEasyPrimary:focus, QPushButton#btnEasyPlay:focus,
    QPushButton#btnBigSaveDirty:focus {{
        border: 2px solid {pal.fg};
    }}
    QPushButton#btnAccent:disabled, QPushButton#btnEasyPrimary:disabled {{
        background-color: transparent;
        color: {pal.fg_muted};
        border: 1px solid {pal.border};
    }}
    QPushButton#btnEasyPrimary, QPushButton#btnBigSave, QPushButton#btnBigSaveDirty {{
        padding: 9px 18px;
        font-size: 10.5pt;
    }}
    QPushButton#btnEasyPlay, QPushButton#btnLaunch {{
        padding: 11px 26px;
        font-family: {display_font};
        font-size: 13pt;
        font-weight: 700;
    }}
    QPushButton#btnHeroLine {{
        background-color: transparent;
        color: {pal.fg};
        border: 2px solid {pal.fg};
        padding: 10px 20px;
        font-size: 11.5pt;
        font-weight: 700;
    }}
    QPushButton#btnHeroLine:hover {{
        background-color: {pal.fg};
        color: {pal.bg};
    }}
    QPushButton#btnHeroLine:focus {{
        border: 2px solid {pal.accent};
    }}
    QPushButton#btnLaunch {{
        background-color: transparent;
        color: {pal.nav_fg};
        border: 1px solid {pal.nav_active_bg};
        padding: 9px 12px;
    }}
    QPushButton#btnLaunch:hover {{
        background-color: {pal.nav_active_bg};
        color: {pal.nav_active_fg};
    }}
    QLabel#supportEyebrow {{
        color: {pal.fg_muted};
        font-size: 8.5pt;
        font-weight: 700;
    }}
    QLabel#supportName {{
        color: {pal.fg};
        font-family: {display_font};
        font-size: 14pt;
        font-weight: 800;
    }}
    QLabel#supportNote {{
        color: {pal.fg_muted};
        font-size: 8.5pt;
    }}
    QFrame#supportRule {{
        background-color: #d9e1ec;
        border: none;
    }}
    /* Donation cards are white in every theme, like the payment pages they lead to. */
    QFrame#supportPaper {{
        background-color: #ffffff;
        border: 1px solid #d9e1ec;
        border-radius: 10px;
    }}
    QFrame#supportPaper QLabel {{
        background: transparent;
        color: #0a2142;
    }}
    QFrame#supportPaper QLabel#supportLink, QFrame#supportPaper QLabel#supportPaperText {{
        color: #4d5f78;
    }}
    QLabel#supportLink {{
        font-size: 8.5pt;
    }}
    QLabel#supportPaperTitle {{
        font-size: 10.5pt;
        font-weight: 700;
    }}
    QPushButton#supportBrandBtn {{
        color: #ffffff;
        border: none;
        border-radius: 6px;
        padding: 9px 14px;
        font-weight: 700;
    }}
    QPushButton#supportBrandBtn:focus {{
        border: 2px solid {pal.accent};
    }}
    QPushButton#supportPaperBtn {{
        background-color: #ffffff;
        color: #0a2142;
        border: 1px solid #0a2142;
        border-radius: 6px;
        padding: 7px 14px;
        font-weight: 700;
    }}
    QPushButton#supportPaperBtn:hover {{
        background-color: #0a2142;
        color: #ffffff;
    }}
    QPushButton#btnSupport {{
        background-color: transparent;
        border: 1px solid {pal.accent};
        padding: 6px 14px;
        font-weight: 700;
    }}
    QPushButton#btnSupport:hover {{
        background-color: {picked_bg};
    }}
    QPushButton#btnSupport:focus {{
        border: 2px solid {pal.accent};
        padding: 5px 13px;
    }}
    QPushButton#btnTutorial {{
        background-color: transparent;
        border: 1px solid transparent;
        padding: 6px 10px;
        font-weight: 700;
    }}
    QPushButton#btnTutorial:hover {{
        background-color: {picked_bg};
    }}
    QPushButton#btnTutorial:focus {{
        border: 1px solid {pal.accent};
    }}

    /* Tutorial */
    QLabel#tutorialText {{
        color: {pal.fg};
        font-size: 11.5pt;
    }}
    QPushButton#tutorialDoor {{
        background-color: {pal.card_bg};
        border: 2px solid {pal.border};
        border-radius: 10px;
        padding: 0px;
    }}
    QPushButton#tutorialDoor:hover, QPushButton#tutorialDoor:focus {{
        background-color: {picked_bg};
        border: 2px solid {pal.accent};
    }}
    QPushButton#tutorialChannel {{
        background-color: {pal.card_bg};
        border: 1px solid {line_strong};
        border-radius: 0px;
        padding: 7px 24px;
        font-size: 10.5pt;
        font-weight: 700;
    }}
    QPushButton#tutorialChannel:checked {{
        background-color: {pal.accent};
        color: {pal.accent_fg};
        border: 1px solid {pal.accent};
    }}
    QPushButton#tutorialChannel:focus {{
        border: 2px solid {pal.fg};
    }}
    QPushButton#btnDanger {{
        background-color: transparent;
        color: {sc["ERROR"]};
        border: 1px solid {sc["ERROR"]};
    }}
    QPushButton#btnDanger:hover {{
        background-color: {_mix(sc["ERROR"], pal.card_bg, 0.2)};
    }}

    QPushButton#btnDangerSoft, QPushButton#btnHealthOk, QPushButton#btnHealthWarn, QPushButton#btnXboxCopy {{
        background-color: transparent;
        border: 1px solid {line_strong};
    }}
    QPushButton#btnDangerSoft:hover, QPushButton#btnHealthOk:hover, QPushButton#btnXboxCopy:hover {{
        background-color: {pal.button_active};
    }}
    QPushButton#btnHealthOk {{
        color: {sc["OK"]};
    }}
    QPushButton#btnDangerSoft, QPushButton#btnHealthWarn {{
        color: {sc["ERROR"]};
    }}
    QPushButton#btnHealthWarn {{
        border: 1px solid {sc["ERROR"]};
    }}
    QPushButton#btnHealthWarn:hover {{
        background-color: {_mix(sc["ERROR"], pal.card_bg, 0.2)};
    }}

    /* Choices: exactly one highlighted at a time */
    QPushButton#lensBtn, QPushButton#easyPickBtn, QPushButton#targetInactive, QPushButton#previewSceneBtn,
    QPushButton#pipboySwatchBtn, QPushButton#easyTogglePillOff {{
        background-color: transparent;
        color: {pal.fg};
        border: 1px solid {line_strong};
        border-radius: 6px;
        padding: 5px 12px;
        font-weight: 600;
    }}
    QPushButton#lensBtn:hover, QPushButton#easyPickBtn:hover, QPushButton#targetInactive:hover,
    QPushButton#previewSceneBtn:hover, QPushButton#pipboySwatchBtn:hover, QPushButton#easyTogglePillOff:hover {{
        background-color: {pal.button_active};
    }}
    QPushButton#lensBtnActive, QPushButton#easyPickBtnActive, QPushButton#targetActive,
    QPushButton#previewSceneBtnActive, QPushButton#previewSceneBtn:checked, QPushButton#pipboySwatchBtnActive,
    QPushButton#easyTogglePillOn {{
        background-color: {pal.accent};
        color: {pal.accent_fg};
        border: 1px solid {pal.accent};
        border-radius: 6px;
        padding: 5px 12px;
        font-weight: 700;
    }}

    QPushButton#lensBtn, QPushButton#lensBtnActive {{
        padding: 5px 9px;
    }}

    /* Fields */
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
        background-color: {pal.input_bg};
        color: {pal.fg};
        border: 1px solid {line_strong if not d else pal.border};
        border-radius: 6px;
        padding: 4px 8px;
        min-height: 24px;
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
        border: 1px solid {pal.accent};
    }}
    QComboBox::drop-down {{
        subcontrol-origin: padding;
        subcontrol-position: center right;
        width: 26px;
        border: none;
    }}
    {chevron}
    QSpinBox::up-button, QSpinBox::down-button {{
        background: transparent;
        border: none;
        width: 20px;
    }}
    {spin_arrows}
    QComboBox QAbstractItemView {{
        background-color: {pal.surface};
        color: {pal.fg};
        selection-background-color: {pal.select_bg};
        selection-color: {pal.select_fg};
        border: 1px solid {pal.border};
    }}
    QCheckBox {{
        spacing: 8px;
    }}
    QCheckBox::indicator, QTreeWidget::indicator, QListView::indicator {{
        width: 14px;
        height: 14px;
        border-radius: 3px;
        border: 1px solid {line_strong};
        background: {pal.input_bg};
    }}
    QCheckBox::indicator:checked, QTreeWidget::indicator:checked, QListView::indicator:checked {{
        background: {pal.accent};
        border: 1px solid {pal.accent};
    }}
    {tick}
    QRadioButton::indicator {{
        width: 12px;
        height: 12px;
        border-radius: 7px;
        border: 1px solid {line_strong};
        background: {pal.input_bg};
    }}
    QRadioButton::indicator:checked {{
        width: 6px;
        height: 6px;
        border: 4px solid {pal.accent};
    }}
    QSlider::groove:horizontal {{
        background: {line_strong};
        height: 4px;
        border-radius: 2px;
    }}
    QSlider::sub-page:horizontal {{
        background: {pal.accent};
        border-radius: 2px;
    }}
    QSlider::handle:horizontal {{
        background: {pal.accent};
        width: 16px;
        height: 16px;
        margin: -6px 0;
        border-radius: 8px;
    }}
    QSlider::handle:horizontal:focus {{
        border: 2px solid {pal.fg};
        width: 12px;
        height: 12px;
    }}

    /* Tables, lists, and text */
    QTreeWidget, QTableWidget, QListWidget, QTextEdit, QPlainTextEdit {{
        background-color: {pal.surface};
        color: {pal.fg};
        border: 1px solid {pal.border};
        border-radius: 6px;
        selection-background-color: {pal.select_bg};
        selection-color: {pal.select_fg};
        alternate-background-color: {pal.row_alt};
    }}
    QTreeWidget::item {{
        padding: 3px 0px;
    }}
    QHeaderView::section {{
        background-color: {pal.surface_alt};
        color: {pal.fg_muted};
        border: none;
        border-bottom: 1px solid {pal.border};
        padding: 7px 8px;
        font-weight: 600;
    }}
    QHeaderView::section:hover {{
        color: {pal.fg};
    }}
    QPlainTextEdit#liveDiffBox {{
        background-color: {pal.input_bg};
        font-family: {mono_font};
        font-size: 9pt;
        padding: 6px;
    }}
    QProgressBar {{
        background-color: {pal.input_bg};
        border: 1px solid {pal.border};
        border-radius: 6px;
        text-align: center;
        min-height: 16px;
    }}
    QProgressBar::chunk {{
        background-color: {pal.accent};
        border-radius: 3px;
    }}
    QSplitter::handle {{
        background-color: transparent;
        width: 6px;
        height: 6px;
    }}
    QSplitter::handle:hover {{
        background-color: {pal.accent};
    }}
    QScrollBar:vertical {{
        border: none;
        background: transparent;
        width: 11px;
    }}
    QScrollBar:horizontal {{
        border: none;
        background: transparent;
        height: 11px;
    }}
    QScrollBar::handle {{
        background: {line_strong};
        border-radius: 6px;
        margin: 1px;
    }}
    QScrollBar::handle:vertical {{
        min-height: 28px;
    }}
    QScrollBar::handle:horizontal {{
        min-width: 28px;
    }}
    QScrollBar::handle:hover {{
        background: {pal.fg_muted};
    }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
        background: transparent;
        border: none;
        width: 0px;
        height: 0px;
    }}
    QToolTip {{
        background-color: {pal.header_bg};
        color: {pal.header_fg};
        border: 1px solid {pal.border};
        padding: 5px 8px;
    }}

    /* Live preview */
    QFrame#livePreviewFrame {{
        background-color: {pal.toolbar_bg};
        border: 1px solid {pal.border};
        border-radius: 6px;
    }}
    QWidget#previewToolbar, QWidget#previewTelemetryBar {{
        background-color: transparent;
    }}
    """
    return qss, pal
