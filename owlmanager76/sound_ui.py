"""The Sound window: keeps the game's sound and microphone connected, and adds 3D sound for headphones."""

from __future__ import annotations

import math
import struct
import webbrowser
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import QBuffer, QIODevice, Qt, QTimer
from PyQt6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import sound_client
from .hrtf import HRTF_DLL, HRTF_PAGE, hrtf_status, install_hrtf, remove_hrtf
from .i18n import tr
from .logger import emit_exception
from .qt_gui import _make_scroll
from .sound_keeper import list_devices
from .sound_routes import Device, SoundSettings, assign_cables, find_cables, load_settings, real_devices, settings_from
from .sound_tray import route_line, turn_off_warning
from .theme import status_colors

if TYPE_CHECKING:
    from .qt_gui import OwlManager76Window

CABLE_PAGE = "https://vb-audio.com/Cable/"
_VOLUME_MIXER = "ms-settings:apps-volume"
_MIC_PRIVACY = "ms-settings:privacy-microphone"


class SoundDialog(QDialog):
    def __init__(self, window: OwlManager76Window) -> None:
        super().__init__(window)
        self.win = window
        self._filling = False
        self._test: tuple[QAudioSink, QBuffer] | None = None
        self.settings = load_settings()
        self.setWindowTitle(tr("Sound"))
        self.resize(840, min(760, window.height()))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)
        body = QWidget()
        cards = QVBoxLayout(body)
        cards.setContentsMargins(0, 0, 0, 0)
        cards.setSpacing(12)
        cards.addWidget(self._keeper_card())
        cards.addWidget(self._hrtf_card())
        cards.addStretch(1)
        lay.addWidget(_make_scroll(body), 1)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)

        self._media = QMediaDevices(self)
        self._media.audioOutputsChanged.connect(self.refresh)
        self._media.audioInputsChanged.connect(self.refresh)
        self._poll = QTimer(self)
        self._poll.setInterval(1000)
        self._poll.timeout.connect(self._show_status)
        self._poll.start()
        self.finished.connect(lambda _r: self._poll.stop())
        self.refresh()
        self._show_hrtf()

    # ── Layout ──────────────────────────────────────────────────────────────

    @staticmethod
    def _text(text: str = "", name: str = "") -> QLabel:
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        if name:
            label.setObjectName(name)
        return label

    def _card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("easySetupCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        lay.addWidget(self._text(title, "easyCardHeading"))
        return card, lay

    @staticmethod
    def _button(text: str, action: object, name: str = "easyPickBtn") -> QPushButton:
        button = QPushButton(text)
        button.setObjectName(name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _checked=False: action())
        return button

    def _keeper_card(self) -> QWidget:
        card, lay = self._card(tr("Keep sound and microphone when a device disconnects"))
        lay.addWidget(self._text(tr(
            "Fallout 76 stays on the sound device it started with. If that device disconnects, the game is silent until you restart it. "
            "Here the game gets a virtual device that never disconnects, and the app passes the sound to the real one you pick."
        )))

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        self.lbl_cable = self._text()
        grid.addWidget(self._text(tr("1. Virtual device")), 0, 0)
        grid.addWidget(self.lbl_cable, 0, 1)
        grid.addWidget(self._button(tr("Get VB-CABLE"), lambda: webbrowser.open(CABLE_PAGE)), 0, 2)

        self.chk_sound = QCheckBox(tr("2. Game sound plays on"))
        self.chk_mic = QCheckBox(tr("3. Microphone"))
        self.cmb_output, self.cmb_input = QComboBox(), QComboBox()
        self.btn_test = self._button(tr("Play a test sound"), self._play_test)
        self.btn_privacy = self._button(tr("Microphone access"), lambda: webbrowser.open(_MIC_PRIVACY))
        self.btn_privacy.setToolTip(tr("Windows must let desktop apps use the microphone, for game sound too."))
        for line, box, combo, button in (
            (1, self.chk_sound, self.cmb_output, self.btn_test),
            (2, self.chk_mic, self.cmb_input, self.btn_privacy),
        ):
            box.toggled.connect(lambda _on: self._changed())
            combo.currentIndexChanged.connect(lambda _i: self._changed())
            combo.setMinimumContentsLength(24)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            grid.addWidget(box, line, 0)
            grid.addWidget(combo, line, 1)
            grid.addWidget(button, line, 2)

        grid.addWidget(self._text(tr("4. Tell the game")), 3, 0)
        grid.addWidget(self._button(tr("Open volume mixer"), lambda: webbrowser.open(_VOLUME_MIXER)), 3, 2)
        lay.addLayout(grid)
        self.lbl_game = self._text()
        lay.addWidget(self.lbl_game)

        self.lbl_status = self._text("", "easyCardHeading")
        lay.addWidget(self.lbl_status)
        row = QHBoxLayout()
        self.chk_autostart = QCheckBox(tr("Start with Windows (recommended)"))
        self.chk_autostart.setToolTip(tr("Without this the game is silent after you restart the PC, until you turn it on here."))
        self.chk_autostart.setChecked(sound_client.autostart_enabled() if self.settings.enabled else True)
        self.chk_autostart.toggled.connect(self._autostart_changed)
        row.addWidget(self.chk_autostart)
        row.addStretch(1)
        self.btn_power = self._button("", self._toggle, "btnEasyPrimary")
        row.addWidget(self.btn_power)
        lay.addLayout(row)
        lay.addWidget(self._text(tr(
            "Works from the tray, also with this app closed. Windows shows a microphone icon meanwhile. Nothing is recorded or sent. "
            "VB-CABLE is donationware by VB-Audio, www.vb-cable.com. All participations are welcome."
        ), "mutedLabel"))
        return card

    def _hrtf_card(self) -> QWidget:
        card, lay = self._card(tr("3D sound in stereo headphones (HRTF)"))
        lay.addWidget(self._text(tr(
            "A free add-on by kosumosu that lets you hear which direction a sound comes from. "
            "Turn off other surround sound first, such as Windows Sonic or Dolby Atmos."
        )))
        warning = self._text("⚠ " + self._ban_warning())
        warning.setStyleSheet(f"color: {status_colors(self.win.pal)['WARN']};")
        lay.addWidget(warning)
        self.lbl_hrtf = self._text("", "mutedLabel")
        lay.addWidget(self.lbl_hrtf)
        row = QHBoxLayout()
        row.addWidget(self._button(tr("Download page"), lambda: webbrowser.open(HRTF_PAGE)))
        row.addWidget(self._button(tr("Install from a file..."), self._install_hrtf))
        self.btn_hrtf_remove = self._button(tr("Remove"), self._remove_hrtf)
        row.addWidget(self.btn_hrtf_remove)
        row.addStretch(1)
        lay.addLayout(row)
        return card

    @staticmethod
    def _ban_warning() -> str:
        return tr(
            "Use it at your own risk. Bethesda doesn't support mods in Fallout 76. "
            "We know of no ban for this add-on, but can't rule one out."
        )

    # ── Keeping the sound ───────────────────────────────────────────────────

    def refresh(self) -> None:
        """Show the devices that are connected now, without losing a choice that is unplugged."""
        outputs, inputs = list_devices()
        self._cables = find_cables(outputs, inputs)
        self._filling = True
        self.chk_sound.setChecked(self.settings.sound)
        self.chk_mic.setChecked(self.settings.mic)
        self._fill(self.cmb_output, outputs, self.settings.output)
        self._fill(self.cmb_input, inputs, self.settings.input)
        self._filling = False
        self._explain()
        self._show_status()

    @staticmethod
    def _fill(combo: QComboBox, devices: list[Device], chosen: str) -> None:
        combo.clear()
        combo.addItem(tr("Automatic"), "")
        for device in real_devices(devices):
            combo.addItem(device.name, device.id)
        if chosen and combo.findData(chosen) < 0:
            combo.addItem(tr("Your device (not connected)"), chosen)
        combo.setCurrentIndex(max(0, combo.findData(chosen)))

    def _explain(self) -> None:
        sound, mic = assign_cables(self._cables, self.settings)
        short = self.settings.sound and self.settings.mic and mic is None
        if not self._cables:
            text = tr("Not found. Install VB-CABLE, then restart the PC.")
        elif short:
            text = tr("Sound and microphone each need their own cable. Add VB-CABLE A+B from the same page, or untick one.")
        else:
            text = tr("Found: {names}", names=", ".join(c.key for c in self._cables))
        self.lbl_cable.setText(text)
        picks = []
        if sound:
            picks.append(tr("output: {name}", name=sound.play.name))
        if mic:
            picks.append(tr("input: {name}", name=mic.record.name))
        if picks:
            self.lbl_game.setText(tr(
                "Start Fallout 76 once. In the volume mixer pick for the game {picks}. Then restart the game. You do this only once.",
                picks=", ".join(picks),
            ))
        else:
            self.lbl_game.setText(tr("The device names to pick appear here once a virtual device is found."))
        self.cmb_output.setEnabled(self.settings.sound)
        self.cmb_input.setEnabled(self.settings.mic)

    def _show_status(self) -> None:
        answer = sound_client.request("status") if self.settings.enabled else None
        if answer is not None:
            # The tray menu can change the choices too.
            current = settings_from(answer.get("settings"))
            if current != self.settings and current.enabled:
                self.settings = current
                self.refresh()
                return
        elif self.settings.enabled and not load_settings().enabled:
            self.settings = load_settings()  # turned off from the tray
        on = self.settings.enabled
        self.btn_power.setText(tr("Turn off") if on else tr("Turn on"))
        self.btn_power.setEnabled(on or (bool(self._cables) and (self.settings.sound or self.settings.mic)))
        running = answer is not None and answer["routes"]["sound"]["running"]
        self.btn_test.setEnabled(bool(running))
        if not on:
            self.lbl_status.setText(tr("Turned off"))
        elif answer is None:
            self.lbl_status.setText(tr("Starting..."))
        else:
            self.lbl_status.setText("\n".join(
                route_line(name, r["device"], r["missing"], r["problem"])
                for name, r in answer["routes"].items()
                if getattr(self.settings, name)
            ))

    def _changed(self) -> None:
        if self._filling:
            return
        self._apply(replace(
            self.settings,
            sound=self.chk_sound.isChecked(),
            mic=self.chk_mic.isChecked(),
            output=self.cmb_output.currentData() or "",
            input=self.cmb_input.currentData() or "",
        ))

    def _apply(self, settings: SoundSettings) -> bool:
        try:
            sound_client.apply_settings(settings)
        except OSError as exc:
            emit_exception("Could not change the sound settings", exc)
            QMessageBox.warning(self, tr("Sound"), tr("Could not save the sound settings: {exc}", exc=exc))
            return False
        self.settings = settings
        self._explain()
        self._show_status()
        return True

    def _toggle(self) -> None:
        turning_on = not self.settings.enabled
        if not self._apply(replace(self.settings, enabled=turning_on)):
            return
        self._set_autostart(turning_on and self.chk_autostart.isChecked())
        if not turning_on:
            QMessageBox.information(self, tr("Sound"), turn_off_warning())

    def _autostart_changed(self, on: bool) -> None:
        if self.settings.enabled:
            self._set_autostart(on)

    def _set_autostart(self, on: bool) -> None:
        try:
            sound_client.set_autostart(on)
        except OSError as exc:
            QMessageBox.warning(self, tr("Sound"), tr("Windows did not save the autostart choice: {exc}", exc=exc))

    def _play_test(self) -> None:
        """Play two notes into the cable, so they take the same way as the game's sound."""
        cable, _mic = assign_cables(self._cables, self.settings)
        device = next(
            (d for d in QMediaDevices.audioOutputs() if cable and bytes(d.id()).decode("utf-8", "replace") == cable.play.id), None
        )
        if device is None:
            return
        fmt = QAudioFormat()
        fmt.setSampleRate(48000)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        data = QBuffer(self)
        data.setData(_two_notes(48000))
        data.open(QIODevice.OpenModeFlag.ReadOnly)
        sink = QAudioSink(device, fmt, self)
        self._test = (sink, data)
        sink.start(data)

    # ── 3D sound ────────────────────────────────────────────────────────────

    def _data_dir(self) -> Path:
        return Path(self.win.cfg.game_data_dir)

    def _show_hrtf(self) -> None:
        status = hrtf_status(self._data_dir())
        if status.working:
            text = tr("Installed")
        elif status.dll and not status.fits:
            text = tr("The installed {name} is a 32-bit file, so the game can't use it. Remove it.", name=HRTF_DLL)
        elif status.dll:
            text = tr("The hrtf folder is missing next to {name}. Install the add-on again.", name=HRTF_DLL)
        else:
            text = tr("Not installed")
        self.lbl_hrtf.setText(text)
        self.btn_hrtf_remove.setVisible(status.dll or status.data_files > 0)

    def _install_hrtf(self) -> None:
        if not self._data_dir().is_dir():
            QMessageBox.information(self, tr("Sound"), tr("Set the game folder in Setup first."))
            return
        name, _kind = QFileDialog.getOpenFileName(
            self, tr("Pick the downloaded file"), self.win.cfg.downloads_dir, tr("Archives") + " (*.zip *.7z *.rar)"
        )
        if not name:
            return
        box = QMessageBox(QMessageBox.Icon.Warning, tr("Sound"), tr("Install 3D sound?"), parent=self)
        box.setInformativeText(self._ban_warning())
        install = box.addButton(tr("Install"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() == install:
            self._change_hrtf(lambda: install_hrtf(Path(name), self._data_dir()))

    def _remove_hrtf(self) -> None:
        self._change_hrtf(lambda: remove_hrtf(self._data_dir()))

    def _change_hrtf(self, change: object) -> None:
        try:
            change()
        except (RuntimeError, OSError) as exc:
            QMessageBox.warning(self, tr("Sound"), str(exc))
        self._show_hrtf()


def _two_notes(rate: int) -> bytes:
    out = bytearray()
    for pitch in (523.25, 783.99):
        length = int(rate * 0.45)
        for i in range(length):
            value = int(9000 * math.sin(2 * math.pi * pitch * i / rate) * (1 - i / length))
            out += struct.pack("<hh", value, value)
    return bytes(out)
