"""Qt side of the interface language: translated combo boxes and Qt's own dialog buttons."""

from __future__ import annotations

from typing import Any, Iterable

from PyQt6.QtCore import QLibraryInfo, Qt, QTranslator
from PyQt6.QtWidgets import QApplication, QComboBox

from .i18n import DEFAULT_LANGUAGE, current_language, tr

_SOURCE_ROLE = Qt.ItemDataRole.UserRole + 76
_qt_translator: QTranslator | None = None


def install_qt_translation(app: QApplication) -> None:
    """Load Qt's own translation so Yes, No, Cancel and file dialogs match the app."""
    global _qt_translator
    if _qt_translator is not None:
        app.removeTranslator(_qt_translator)
        _qt_translator = None
    if current_language() == DEFAULT_LANGUAGE:
        return
    translator = QTranslator(app)
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load(f"qtbase_{current_language()}", folder):
        app.installTranslator(translator)
        _qt_translator = translator


class TrComboBox(QComboBox):
    """Combo box that shows translated choices while code keeps using the English ones.

    currentText(), itemText(), findText() and setCurrentText() all work with the English text.
    The currentTextChanged signal still carries the shown text, so handlers should call currentText().
    """

    def addItem(self, text: str, userData: Any = None) -> None:
        # Category entries look like "Weapons (12)"; only the name is in the catalog.
        name, sep, count = text.partition(" (")
        shown = tr(text)
        if shown == text and sep and count.rstrip(")").isdigit():
            shown = f"{tr(name)}{sep}{count}"
        super().addItem(shown, userData)
        self.setItemData(self.count() - 1, text, _SOURCE_ROLE)

    def addItems(self, texts: Iterable[str | None]) -> None:
        for text in texts:
            self.addItem(text or "")

    def itemText(self, index: int) -> str:
        source = self.itemData(index, _SOURCE_ROLE)
        return source if isinstance(source, str) else super().itemText(index)

    def currentText(self) -> str:
        index = self.currentIndex()
        if self.isEditable() or index < 0:
            return super().currentText()
        return self.itemText(index)

    def findText(self, text: str | None, flags: Qt.MatchFlag = Qt.MatchFlag.MatchExactly) -> int:
        return next((i for i in range(self.count()) if self.itemText(i) == text), -1)

    def setCurrentText(self, text: str | None) -> None:
        if self.isEditable():
            super().setCurrentText(text)
            return
        index = self.findText(text)
        if index >= 0:
            self.setCurrentIndex(index)
