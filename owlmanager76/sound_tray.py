"""The sound keeper's tray icon: shows where the game's sound goes and lets the player change it."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PyQt6.QtCore import QObject
from PyQt6.QtGui import QAction, QActionGroup, QIcon
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from .config import load_config
from .i18n import set_language, tr
from .logger import emit_exception
from .sound_client import set_autostart
from .sound_keeper import SoundKeeper, list_devices
from .sound_routes import Device, SoundSettings, real_devices, save_settings

_ICON = Path(__file__).resolve().parent.parent / "assets" / "owlmanager76.ico"


def route_line(name: str, device: str, missing: str, problem: str) -> str:
    """One line that says where a direction of sound goes now, or what it waits for."""
    sound = name == "sound"
    if missing == "cable":
        return tr("Game sound: no free virtual cable") if sound else tr("Microphone: no free virtual cable")
    if missing == "device":
        return tr("Game sound: waiting for speakers or headphones") if sound else tr("Microphone: waiting for a microphone")
    if problem == "input":  # Windows counts recording from a cable as using the microphone
        blocked = tr("Windows doesn't let apps use the microphone. Turn on Microphone access.")
        return tr("Game sound: {device}", device=blocked) if sound else tr("Microphone: {device}", device=blocked)
    if problem:
        return tr("Game sound: connecting again...") if sound else tr("Microphone: connecting again...")
    if not device:
        return tr("Game sound: off") if sound else tr("Microphone: off")
    return tr("Game sound: {device}", device=device) if sound else tr("Microphone: {device}", device=device)


def turn_off_warning() -> str:
    return tr(
        "If Fallout 76 still uses the virtual cable, it will be silent. Set it back to Default in the Windows volume mixer."
    )


class SoundTray(QObject):
    def __init__(self, keeper: SoundKeeper) -> None:
        super().__init__(keeper)
        set_language(load_config().language)
        self._keeper = keeper
        self._icon = QSystemTrayIcon(QIcon(str(_ICON)), self)
        self._menu = QMenu()
        self._menu.aboutToShow.connect(self._fill)
        self._icon.setContextMenu(self._menu)
        keeper.changed.connect(self._refresh)
        keeper.moved.connect(self._announce)
        self._fill()
        self._refresh()

    def show(self) -> None:
        self._icon.show()

    def _lines(self) -> list[str]:
        settings = self._keeper.settings
        routes = self._keeper.status()["routes"]
        return [
            route_line(name, r["device"], r["missing"], r["problem"])
            for name, r in routes.items()
            if getattr(settings, name)
        ]

    def _refresh(self) -> None:
        self._icon.setToolTip("\n".join(["OwlManager76", *self._lines()])[:127])  # Windows cuts longer tips

    def _announce(self, name: str, device: str) -> None:
        self._icon.showMessage("OwlManager76", route_line(name, device, "", ""), self._icon.icon(), 4000)

    def _fill(self) -> None:
        self._menu.clear()
        settings = self._keeper.settings
        outputs, inputs = list_devices()
        if settings.sound:
            self._add_choices(tr("Game sound plays on"), outputs, settings.output, "output")
        if settings.mic:
            self._add_choices(tr("Microphone"), inputs, settings.input, "input")
        self._menu.addSeparator()
        self._menu.addAction(tr("Turn off"), self._turn_off)

    def _add_choices(self, title: str, devices: list[Device], chosen: str, field: str) -> None:
        submenu = self._menu.addMenu(title)
        group = QActionGroup(submenu)
        for device_id, label in [("", tr("Automatic")), *((d.id, d.name) for d in real_devices(devices))]:
            action = QAction(label.replace("&", "&&"), submenu, checkable=True)
            action.setChecked(device_id == chosen)
            action.triggered.connect(lambda _on, value=device_id: self._choose(field, value))
            group.addAction(action)
            submenu.addAction(action)

    def _choose(self, field: str, device_id: str) -> None:
        settings = replace(self._keeper.settings, **{field: device_id})
        self._keeper.use(settings)
        self._save(settings)

    def _turn_off(self) -> None:
        box = QMessageBox(QMessageBox.Icon.Question, "OwlManager76", tr("Stop keeping the game's sound?"))
        box.setInformativeText(turn_off_warning())
        off = box.addButton(tr("Turn off"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() != off:
            return
        self._save(replace(self._keeper.settings, enabled=False))
        try:
            set_autostart(False)
        except OSError:
            pass  # already logged
        QApplication.quit()

    @staticmethod
    def _save(settings: SoundSettings) -> None:
        try:
            save_settings(settings)
        except OSError as exc:
            emit_exception("Could not save the sound keeper settings", exc)
