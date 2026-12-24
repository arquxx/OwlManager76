"""The window that shows what a preset does and changes, before anything is saved."""

from __future__ import annotations

import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from .config import prefs_ini_for_custom
from .i18n import tr
from .ini_explanations import KIND_HINTS, NO_EFFECT_LABEL, SOURCES, full_text, source_label
from .ini_manager import parse_ini_sections, split_ini_sections_for_targets
from .preset_guide import PresetChange, guide_for, preset_changes
from .theme import status_colors

if TYPE_CHECKING:
    from .qt_gui import OwlManager76Window

Sections = dict[str, dict[str, str]]


def preset_title(preset_path: Path) -> str:
    guide = guide_for(preset_path.stem)
    if guide:
        return tr(guide.title)
    return preset_path.stem.replace("owlyyy_", "").replace("_", " ").title()


class PresetDialog(QDialog):
    """Accepted when the user chose to apply. `writes` then holds what to save in each file."""

    def __init__(self, window: OwlManager76Window, preset_path: Path, sections: Sections) -> None:
        super().__init__(window)
        self.win = window
        self.title = preset_title(preset_path)
        self._sections = sections
        self._custom = Path(window.cfg.ini_path)
        self._prefs = prefs_ini_for_custom(self._custom)
        self._route = split_ini_sections_for_targets(sections, source_name=preset_path.name, preserve_resolution=True)
        self.writes: list[tuple[Path, Sections]] = []
        self._changes: list[PresetChange] = []

        self.setWindowTitle(tr("Preset: {name}", name=self.title))
        self.resize(980, min(780, window.height()))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        head = QLabel(self.title)
        head.setObjectName("easyCardHeading")
        lay.addWidget(head)
        guide = guide_for(preset_path.stem)
        if guide:
            lay.addWidget(self._text(tr(guide.summary)))
            lay.addWidget(self._text(tr("Good for: {who}", who=tr(guide.good_for)), "mutedLabel"))
            cards = QHBoxLayout()
            cards.setSpacing(12)
            cards.addWidget(self._card(tr("What it does"), guide.effects), 1)
            cards.addWidget(self._card(tr("Before you apply"), guide.know), 1)
            lay.addLayout(cards)

        self.lbl_counts = self._text("", "mutedLabel")
        lay.addWidget(self.lbl_counts)

        tools = QHBoxLayout()
        self.show_combo = QComboBox()
        self.show_combo.addItems(
            [tr("Settings that will change"), tr("Settings with a warning"), tr("Settings without a source"), tr("Every setting in the preset")]
        )
        self.show_combo.currentIndexChanged.connect(lambda _i: self._render())
        tools.addWidget(self.show_combo)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search settings..."))
        self.search.textChanged.connect(lambda _t: self._render())
        tools.addWidget(self.search, 1)
        self.target_combo = QComboBox()
        self.target_combo.addItem(tr("Save each setting to the right file (recommended)"))
        active = window._active_tweaks_ini_path()
        self.target_combo.addItem(tr("Save everything to {name}", name=active.name))
        self.target_combo.currentIndexChanged.connect(lambda _i: self._load())
        self.target_combo.setVisible(not window._is_easy())
        tools.addWidget(self.target_combo)
        lay.addLayout(tools)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("What it does"), tr("Setting"), tr("Now"), tr("New"), tr("Source")])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, width in ((1, 200), (2, 115), (3, 90), (4, 185)):
            self.tree.setColumnWidth(col, width)
        self.tree.currentItemChanged.connect(lambda item, _old: self._show_detail(item))
        lay.addWidget(self.tree, 1)

        detail = QFrame()
        detail.setObjectName("easySetupCard")
        row = QHBoxLayout(detail)
        row.setContentsMargins(14, 10, 14, 10)
        self.lbl_detail = self._text("")
        self.lbl_detail.setMinimumHeight(58)
        self.lbl_detail.setAlignment(Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.lbl_detail, 1)
        self.btn_source = QPushButton(tr("Open the source"))
        self.btn_source.clicked.connect(self._open_source)
        row.addWidget(self.btn_source, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(detail)

        self.lbl_next = self._text("")
        lay.addWidget(self.lbl_next)
        foot = QHBoxLayout()
        foot.addStretch(1)
        cancel = QPushButton(tr("Cancel"))
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        self.btn_apply = QPushButton()
        self.btn_apply.setObjectName("btnEasyPrimary")
        self.btn_apply.setDefault(True)
        self.btn_apply.clicked.connect(self.accept)
        foot.addWidget(self.btn_apply)
        lay.addLayout(foot)

        self._load()

    def _text(self, text: str, name: str = "") -> QLabel:
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        if name:
            label.setObjectName(name)
        return label

    def _card(self, title: str, lines: tuple[str, ...]) -> QFrame:
        card = QFrame()
        card.setObjectName("easySetupCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(3)
        lay.addWidget(self._text(title, "easyCardHeading"))
        for line in lines:
            lay.addWidget(self._text("•  " + tr(line)))
        lay.addStretch(1)
        return card

    # ── What the preset changes ─────────────────────────────────────────────

    def _load(self) -> None:
        """Work out which file gets which setting and compare it with what is there now."""
        custom, prefs, skipped = self._route
        if self.target_combo.currentIndex() == 1:
            self.writes, skipped = [(self.win._active_tweaks_ini_path(), self._sections)], []
        else:
            self.writes = [(path, part) for path, part in ((self._custom, custom), (self._prefs, prefs)) if part]
        self._changes = [
            change for path, part in self.writes for change in preset_changes(part, parse_ini_sections(path))
        ]
        changing = [c for c in self._changes if c.changes]
        explained = sum(c.explanation is not None for c in changing)
        counts = tr(
            "{changing} of {total} settings will change. {explained} of them are explained with a source. For the other {rest} we found none.",
            changing=len(changing), total=len(self._changes), explained=explained, rest=len(changing) - explained,
        )
        if not changing:
            counts = tr("All {total} settings already have these values.", total=len(self._changes))
        if skipped:
            counts += " " + tr("Your screen size and position stay as they are.")
        self.lbl_counts.setText(counts)
        self.btn_apply.setEnabled(bool(changing))
        if changing:
            self.btn_apply.setText(tr("Apply {count} {count|change|changes}", count=len(changing)))
            self.lbl_next.setText(
                tr("What to do: close Fallout 76, then press Apply. A backup is made first, and you can undo it right after.")
            )
        else:
            self.btn_apply.setText(tr("Nothing to apply"))
            self.lbl_next.setText(tr("You don't need to do anything. This preset is already in place."))
            self.show_combo.setCurrentIndex(3)
        self._render()

    def _visible(self) -> list[PresetChange]:
        mode = self.show_combo.currentIndex()
        rows = self._changes
        if mode == 0:
            rows = [c for c in rows if c.changes]
        elif mode == 1:
            rows = [c for c in rows if c.explanation and c.explanation.caution]
        elif mode == 2:
            rows = [c for c in rows if c.explanation is None]
        words = self.search.text().lower().split()
        return [c for c in rows if all(w in self._haystack(c) for w in words)] if words else rows

    @staticmethod
    def _haystack(change: PresetChange) -> str:
        return f"{change.section} {change.key} {full_text(change.section, change.key)} {source_label(change.section, change.key)}".lower()

    def _render(self) -> None:
        colors = status_colors(self.win.pal)
        self.tree.clear()
        # Warnings first, then what we can explain, then the settings without a source
        order = sorted(
            self._visible(),
            key=lambda c: (c.explanation is None, not (c.explanation and c.explanation.caution), c.section.lower(), c.key.lower()),
        )
        items = []
        for change in order:
            text = full_text(change.section, change.key)
            caution = bool(change.explanation and change.explanation.caution)
            item = QTreeWidgetItem([
                ("⚠ " if caution else "") + text,
                change.key,
                tr("not set") if change.before is None else change.before or tr("empty"),
                change.after or tr("empty"),
                source_label(change.section, change.key),
            ])
            item.setData(0, Qt.ItemDataRole.UserRole, change)
            item.setToolTip(0, text)
            item.setToolTip(1, f"[{change.section}] {change.key}")
            if caution:
                item.setForeground(0, QColor(colors["WARN"]))
            elif change.explanation is None:
                item.setForeground(0, QColor(self.win.pal.fg_muted))
            items.append(item)
        self.tree.addTopLevelItems(items)
        if items:
            self.tree.setCurrentItem(items[0])
        else:
            self._show_detail(None)

    def _show_detail(self, item: QTreeWidgetItem | None) -> None:
        change: PresetChange | None = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        self.btn_source.setVisible(bool(change and change.source))
        if change is None:
            self.lbl_detail.setText(tr("No settings to show here."))
            return
        lines = [f"[{change.section}] {change.key}", full_text(change.section, change.key)]
        if change.explanation and change.source:
            if change.explanation.no_effect:
                lines[1] += f" {tr(NO_EFFECT_LABEL)}."
            if change.explanation.caution:
                lines.append("⚠ " + tr(change.explanation.caution))
            names = [change.source.title]
            extra = change.explanation.caution_source
            if extra and extra != change.explanation.source:
                names.append(SOURCES[extra].title)
            lines.append(tr("Source: {name}", name=", ".join(names)) + ". " + tr(KIND_HINTS[change.source.kind]))
        self.lbl_detail.setText("\n".join(lines))

    def _open_source(self) -> None:
        item = self.tree.currentItem()
        change: PresetChange | None = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if change and change.source:
            webbrowser.open(change.source.url)
