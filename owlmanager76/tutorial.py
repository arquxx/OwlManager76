"""The tutorial: a short broadcast that says what INI tweaks are, what they change and where to start.

It opens by itself on the first start, and later from the Tutorial button at the top of the window.
f76.online/welcome/ tells the same story, so change the two together.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QFont, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .config import prefs_ini_for_custom
from .i18n import N_, tr
from .ini_knowledge import lookup_rule
from .ini_manager import get_ini_value, parse_ini_sections, split_ini_sections_for_targets
from .preset_guide import guide_for
from .tutorial_art import Broadcast, door_pixmap

if TYPE_CHECKING:
    from .qt_gui import OwlManager76Window

PRESET = "featured_all_optimizations"
_WIDTH, _HEIGHT, _ART = 840, 652, 256


@dataclass(frozen=True)
class Fact:
    """One setting of the Featured preset, against the value the game starts with."""

    section: str
    key: str
    label: str
    unit: str  # how to write a value: "{value}°", or "" for a setting that is on or off
    before: str  # what the player notices with the game's default
    after: str  # and with the preset

    def values(self, preset: dict[str, dict[str, str]]) -> tuple[float, float]:
        rule = lookup_rule(self.section, self.key)
        return float(rule.default if rule else 0), float(get_ini_value(preset, self.section, self.key, "0"))

    def show(self, value: float) -> str:
        if not self.unit:
            return tr("On") if value else tr("Off")
        return self.unit.format(value=f"{value:g}")


FACTS = (
    Fact("Display", "fDefaultWorldFOV", N_("Field of view"), "{value}°", N_("The sides of the view are cut off."), N_("You see more on both sides.")),
    Fact(
        "Display", "bVolumetricLightingEnable", N_("Light shafts"), "",
        N_("Sun rays and fog eat your frames."), N_("Those frames are yours again."),
    ),
    Fact(
        "Display", "iShadowMapResolution", N_("Shadow map"), "{value}²",
        N_("Over 4 million shadow pixels to draw."), N_("75% fewer shadow pixels to draw."),
    ),
    Fact(
        "General", "uMainMenuDelayBeforeAllowSkip", N_("Main menu delay"), "{value} s",
        N_("You wait before you can skip to the menu."), N_("You skip to the menu at once."),
    ),
)


def _text(text: str, name: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setObjectName(name)
    return label


class TutorialDialog(QDialog):
    """`mode` holds the picked mode ("easy" or "advanced") and `open_preset` whether to go on to the preset."""

    def __init__(self, window: OwlManager76Window) -> None:
        super().__init__(window)
        self.win = window
        self.mode: str | None = None
        self.open_preset = False
        self._preset = parse_ini_sections(window._presets_dir / f"{PRESET}.ini")
        self._after = False
        self.setWindowTitle(tr("Tutorial"))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.art = Broadcast(_ART)
        lay.addWidget(self.art)
        self.pages = QStackedWidget()
        for build in (self._welcome, self._file, self._before_after, self._first_day):
            self.pages.addWidget(build())
        lay.addWidget(self.pages, 1)
        lay.addLayout(self._buttons())
        for key, step in ((Qt.Key.Key_Left, self.back), (Qt.Key.Key_Right, self.next)):
            QShortcut(QKeySequence(key), self, step)
        self.setFixedSize(_WIDTH, _HEIGHT)
        self._go(0)

    # ── Parts ───────────────────────────────────────────────────────────────

    def _page(self, title: str, text: str) -> tuple[QWidget, QVBoxLayout, QLabel]:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 14, 28, 0)
        lay.setSpacing(4)
        lay.addWidget(_text(title, "sectionTitle"))
        body = _text(text, "tutorialText")
        lay.addWidget(body)
        lay.addSpacing(10)
        return page, lay, body

    def _welcome(self) -> QWidget:
        page, lay, _ = self._page(
            tr("Innocent little file. Terrifying gains."),
            tr("On TV, progress needs a chip in your neck. Ours fits in a text file, and you keep the remote."),
        )
        lay.addWidget(_text(tr("So, who is watching?"), "easyCardHeading"))
        row = QHBoxLayout()
        row.setSpacing(14)
        self.btn_rookie = self._door("rookie", tr("Rookie"), tr("Fresh out of the Vault. Tell me in plain words."), tr("Starts in Easy mode"))
        self.btn_insider = self._door("insider", tr("Insider"), tr("I know the Wasteland. Show me the INI names."), tr("Starts in Advanced mode"))
        self.btn_rookie.clicked.connect(lambda: self._enter("easy"))
        self.btn_insider.clicked.connect(lambda: self._enter("advanced"))
        row.addWidget(self.btn_rookie)
        row.addWidget(self.btn_insider)
        lay.addLayout(row)
        lay.addStretch(1)
        return page

    def _door(self, kind: str, title: str, text: str, mode: str) -> QPushButton:
        door = QPushButton()
        door.setObjectName("tutorialDoor")
        door.setCursor(Qt.CursorShape.PointingHandCursor)
        door.setAutoDefault(False)
        door.setAccessibleName(f"{title}. {text} {mode}")
        door.setFixedHeight(112)
        door.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(door)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(14)
        portrait = QLabel()
        portrait.setPixmap(door_pixmap(kind, 84, self.devicePixelRatioF()))
        row.addWidget(portrait)
        col = QVBoxLayout()
        col.setSpacing(1)
        col.addStretch(1)
        for line, name in ((title, "easyStepTitle"), (text, ""), (mode, "mutedLabel")):
            col.addWidget(_text(line, name))
        col.addStretch(1)
        row.addLayout(col, 1)
        for label in door.findChildren(QLabel):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        return door

    def _file(self) -> QWidget:
        page, lay, self.lbl_file = self._page(tr("Small text files run the show"), "")
        custom, prefs, _kept = split_ini_sections_for_targets(self._preset)
        count = sum(len(values) for part in (custom, prefs) for values in part.values())
        row = QHBoxLayout()
        row.setSpacing(12)
        for number, text in (
            ("2", tr("text files hold the settings.")),
            (str(count), tr("values are set for you by one preset.")),
            ("0", tr("hacks. The game reads these files anyway.")),
        ):
            card, box = self._card()
            box.addWidget(_text(number, "cardValue"))
            box.addWidget(_text(text))
            box.addStretch(1)
            row.addWidget(card, 1)
        lay.addLayout(row)
        lay.addStretch(1)
        return page

    @staticmethod
    def _card() -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("easySetupCard")
        box = QVBoxLayout(card)
        box.setContentsMargins(12, 9, 12, 9)
        box.setSpacing(1)
        return card, box

    def _before_after(self) -> QWidget:
        page, lay, _ = self._page(tr("One valley, two channels"), tr("Change the channel and watch what the file does."))
        row = QHBoxLayout()
        row.setSpacing(0)
        self.btn_before, self.btn_after = QPushButton(tr("Before")), QPushButton(tr("After"))
        group = QButtonGroup(page)
        for button, after in ((self.btn_before, False), (self.btn_after, True)):
            button.setObjectName("tutorialChannel")
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _c=False, a=after: self._tune(a))
            group.addButton(button)
            row.addWidget(button)
        row.addStretch(1)
        # The switch sits next to the title, close to the picture it changes.
        head = QHBoxLayout()
        head.addWidget(lay.itemAt(0).widget(), 1)
        head.addLayout(row)
        lay.insertLayout(0, head)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        self._values: list[QLabel] = []
        self._effects: list[QLabel] = []
        for col, fact in enumerate(FACTS):
            card, box = self._card()
            value, effect = _text("", "cardValue"), _text("")
            effect.setMinimumHeight(effect.fontMetrics().lineSpacing() * 2 + 4)  # both channels take the same room
            effect.setAlignment(Qt.AlignmentFlag.AlignTop)
            self._values.append(value)
            self._effects.append(effect)
            for label in (_text(tr(fact.label), "mutedLabel"), value, effect):
                box.addWidget(label)
            box.addStretch(1)
            grid.addWidget(card, 0, col)
            grid.setColumnStretch(col, 1)
        lay.addLayout(grid)
        lay.addSpacing(4)
        self.lbl_keys = _text("", "supportNote")
        lay.addWidget(self.lbl_keys)
        lay.addWidget(
            _text(tr("A drawing. The values are the game's defaults and the Featured preset. The FPS you gain depends on your PC."), "supportNote")
        )
        lay.addStretch(1)
        return page

    def _first_day(self) -> QWidget:
        page, lay, _ = self._page(tr("Your first day outside"), "")
        lay.itemAt(1).widget().hide()
        lay.setSpacing(8)
        self.lbl_game = self._step(lay, 1, "")
        self.btn_find = QPushButton(tr("Find my game"))
        self.btn_find.setAutoDefault(False)
        self.btn_find.clicked.connect(self._find_game)
        self.lbl_game.parentWidget().layout().addWidget(self.btn_find)
        self._step(lay, 2, tr("Read before you sign. The preset opens as a list, your value next to the new one. Nothing is saved until you press Apply."))
        self._step(lay, 3, tr("Press PLAY and look around. Not for you? Your old settings were backed up first, and Undo puts them back."))
        self.lbl_small_print = _text("", "supportNote")
        lay.addWidget(self.lbl_small_print)
        lay.addStretch(1)
        return page

    def _step(self, lay: QVBoxLayout, number: int, text: str) -> QLabel:
        card = QFrame()
        card.setObjectName("easySetupCard")
        row = QHBoxLayout(card)
        row.setContentsMargins(14, 8, 14, 8)
        row.setSpacing(14)
        row.addWidget(_text(str(number), "cardValue"))
        label = _text(text)
        row.addWidget(label, 1)
        lay.addWidget(card)
        return label

    def _buttons(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(28, 8, 28, 18)
        row.setSpacing(8)
        self.lbl_part = _text("", "supportEyebrow")
        font = self.lbl_part.font()
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1)
        self.lbl_part.setFont(font)
        row.addWidget(self.lbl_part, 1)
        self.btn_skip = QPushButton(tr("Skip the tutorial"))
        self.btn_back = QPushButton(tr("Back"))
        self.btn_close = QPushButton(tr("Look around first"))
        self.btn_next = QPushButton(tr("Next"))
        self.btn_tweaks = QPushButton(tr("Show me the tweaks"))
        for button, step in (
            (self.btn_skip, self.reject),
            (self.btn_back, self.back),
            (self.btn_close, self.accept),
            (self.btn_next, self.next),
            (self.btn_tweaks, self._show_tweaks),
        ):
            button.setAutoDefault(False)
            button.setMinimumSize(QSize(0, 38))
            button.clicked.connect(step)
            row.addWidget(button)
        for button in (self.btn_next, self.btn_tweaks):
            button.setObjectName("btnEasyPrimary")
        return row

    # ── What changes while it runs ──────────────────────────────────────────

    def _enter(self, mode: str) -> None:
        self.mode = mode
        self._go(1)

    def next(self) -> None:
        part = self.pages.currentIndex()
        if part == 2 and not self._after:
            self._tune(True)
        elif 0 < part < self.pages.count() - 1:  # the first part goes on through a door
            self._go(part + 1)

    def back(self) -> None:
        if self.pages.currentIndex():
            self._go(self.pages.currentIndex() - 1)

    def _go(self, part: int) -> None:
        last = part == self.pages.count() - 1
        self._fill_in()
        self.pages.setCurrentIndex(part)
        self.lbl_part.setText(tr("Part {number} of {count}", number=part + 1, count=self.pages.count()).upper() if part else tr("Fan-made. Not affiliated with Bethesda or Amazon."))
        self.btn_skip.setVisible(not last)
        self.btn_back.setVisible(part > 0)
        self.btn_next.setVisible(0 < part and not last)
        self.btn_close.setVisible(last)
        self.btn_tweaks.setVisible(last)
        for button, default in ((self.btn_next, not last and part > 0), (self.btn_tweaks, last)):
            button.setDefault(default)
        focus = self.btn_rookie if part == 0 else self.btn_tweaks if last else self.btn_next
        focus.setFocus()
        self.btn_next.setText(tr("Next"))
        if part == 2:
            self._tune(False)
        else:
            self.art.show_part(part)

    def _tune(self, after: bool) -> None:
        """Switch between the game's defaults and the preset: the picture and the values together."""
        self._after = after
        (self.btn_after if after else self.btn_before).setChecked(True)
        self.art.show_part(2, after)
        self.btn_next.setText(tr("Next") if after else tr("Change the channel"))
        for value, effect, fact in zip(self._values, self._effects, FACTS):
            value.setText(fact.show(fact.values(self._preset)[after]))
            effect.setText(tr(fact.after if after else fact.before))

    def _fill_in(self) -> None:
        """Texts that depend on the door the user took, and on the game that was found."""
        insider = self.mode == "advanced"
        custom = Path(self.win.cfg.ini_path)
        self.lbl_file.setText(
            tr(
                "Yours are {custom} and {prefs}. The Featured preset writes to both, also settings the game's menu never shows. Refined since December 2022.",
                custom=custom.name, prefs=prefs_ini_for_custom(custom).name,
            )
            if insider
            else tr("Fallout 76 keeps its settings in INI files, and its menu shows only some of them. We have refined the rest since December 2022.")
        )
        self.lbl_keys.setVisible(insider)
        self.lbl_keys.setText("  ·  ".join(fact.key for fact in FACTS))
        found = self.game_found()
        self.lbl_game.setText(
            tr("Fallout 76 found: {folder}", folder=self.win.cfg.game_data_dir)
            if found
            else tr("Find your game. OwlManager76 looks for it in Steam and Xbox Game Pass.")
        )
        self.btn_find.setVisible(not found)
        guide = guide_for(PRESET)
        self.lbl_small_print.setText(tr("The small print:") + " " + " ".join(tr(line) for line in guide.know) if guide else "")

    def game_found(self) -> bool:
        folder = self.win.cfg.game_data_dir
        return bool(folder) and (Path(folder) / "SeventySix.esm").is_file()

    def _find_game(self) -> None:
        self.win._auto_detect_installs(auto_save=True)
        self._fill_in()

    def _show_tweaks(self) -> None:
        self.open_preset = True
        self.accept()
