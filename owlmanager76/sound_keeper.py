"""The sound keeper: passes sound between a virtual cable and a real device, and moves it when that changes.

It runs as its own small process with a tray icon (main.py --sound-keeper), so the game keeps its sound
when the main window is closed. The audio goes from QAudioSource to QAudioSink inside Qt. Python only
decides which devices are connected.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QCoreApplication, QLockFile, QObject, QTimer, pyqtSignal
from PyQt6.QtMultimedia import QAudio, QAudioDevice, QAudioFormat, QAudioSink, QAudioSource, QMediaDevices
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

from .logger import emit, emit_exception
from .sound_client import server_name
from .sound_routes import (
    Device,
    SoundSettings,
    assign_cables,
    find_cables,
    load_settings,
    pick_device,
    remember,
    save_settings,
    settings_from,
)

BUFFER_MS = 60
_SETTLE_MS = 300  # Windows reports one plugged device as several changes
_WATCH_MS = 2000
_STALLED_CHECKS = 3
_RETRY_MS = (500, 1000, 2000, 5000, 15000)


def list_devices() -> tuple[list[Device], list[Device]]:
    """Return the outputs and the inputs that are connected now."""

    def convert(found: list[QAudioDevice], default: QAudioDevice) -> list[Device]:
        return [Device(_device_id(d), d.description(), _device_id(d) == _device_id(default)) for d in found]

    return (
        convert(QMediaDevices.audioOutputs(), QMediaDevices.defaultAudioOutput()),
        convert(QMediaDevices.audioInputs(), QMediaDevices.defaultAudioInput()),
    )


def _device_id(device: QAudioDevice) -> str:
    return bytes(device.id()).decode("utf-8", "replace")


def common_format(source: QAudioDevice, sink: QAudioDevice) -> QAudioFormat | None:
    """Return a format both devices accept, or None."""
    plain = QAudioFormat()
    plain.setSampleRate(48000)
    plain.setChannelCount(2)
    plain.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    for fmt in (sink.preferredFormat(), source.preferredFormat(), plain):
        if fmt.isValid() and source.isFormatSupported(fmt) and sink.isFormatSupported(fmt):
            return fmt
    return None


class Route(QObject):
    """One direction of sound: from a recording device to a playback device."""

    failed = pyqtSignal()

    def __init__(self, name: str, parent: QObject) -> None:
        super().__init__(parent)
        self.name = name
        self.pair: tuple[str, str] | None = None
        self.problem = ""
        self._source: QAudioSource | None = None
        self._sink: QAudioSink | None = None
        self._seen = 0
        self._still = 0

    @property
    def running(self) -> bool:
        return self._source is not None and not self.problem

    def connect_devices(self, source: QAudioDevice, sink: QAudioDevice) -> None:
        self.disconnect_devices()
        self.pair = (_device_id(source), _device_id(sink))
        fmt = common_format(source, sink)
        if fmt is None:
            self._fail("format")
            return
        self._sink = QAudioSink(sink, fmt, self)
        self._sink.setBufferSize(fmt.bytesForDuration(BUFFER_MS * 1000))
        self._source = QAudioSource(source, fmt, self)
        self._source.setBufferSize(fmt.bytesForDuration(BUFFER_MS * 1000))
        target = self._sink.start()
        if target is None or self._sink.error() != QAudio.Error.NoError:
            self._fail("output")
            return
        self._source.start(target)
        if self._source.error() != QAudio.Error.NoError:
            self._fail("input")
            return
        for part, label in ((self._sink, "output"), (self._source, "input")):
            part.stateChanged.connect(lambda state, p=part, name=label: self._on_state(p, name, state))
        emit(
            "INFO",
            f"Sound keeper [{self.name}]: {source.description()} -> {sink.description()} "
            f"({fmt.sampleRate()} Hz, {fmt.channelCount()} ch, {fmt.sampleFormat().name})",
        )

    def disconnect_devices(self) -> None:
        source, sink = self._source, self._sink
        self._source = self._sink = None
        self.pair = None
        self.problem = ""
        self._seen = self._still = 0
        for part in (source, sink):
            if part is not None:
                part.blockSignals(True)
                part.stop()
                part.deleteLater()

    def passed_ms(self) -> int:
        """How much sound reached the playback device since it was connected."""
        return self._sink.processedUSecs() // 1000 if self._sink else 0

    def check_progress(self) -> None:
        """Notice a stream that still says it works but no longer moves."""
        if self._source is None or self.problem:
            return
        done = self._source.processedUSecs()
        if done != self._seen:
            self._seen, self._still = done, 0
            return
        self._still += 1
        if self._still >= _STALLED_CHECKS:
            self._fail("stalled")

    def _on_state(self, part: QObject, label: str, state: QAudio.State) -> None:
        if part in (self._source, self._sink) and state == QAudio.State.StoppedState:
            self._fail(label)

    def _fail(self, problem: str) -> None:
        if self._source is not None:
            # A stopped sink drops the device that the source writes into, so the source has to stop at once.
            self._source.blockSignals(True)
            self._source.stop()
        if not self.problem:
            emit("WARN", f"Sound keeper [{self.name}] stopped: {problem}")
            self.problem = problem
            self.failed.emit()


class SoundKeeper(QObject):
    """Connects the cables to real devices and reconnects them when devices come and go."""

    changed = pyqtSignal()
    moved = pyqtSignal(str, str)  # route name and the device it moved to without being asked

    def __init__(self, settings: SoundSettings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.routes = {"sound": Route("sound", self), "mic": Route("mic", self)}
        self.names = {"sound": "", "mic": ""}
        self.missing = {"sound": "", "mic": ""}  # "cable" or "device" when a route can't be made
        self._recent: dict[str, list[str]] = {"sound": [], "mic": []}
        self._attempts = 0
        self._media = QMediaDevices(self)
        self._media.audioOutputsChanged.connect(self._devices_changed)
        self._media.audioInputsChanged.connect(self._devices_changed)
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.timeout.connect(self.connect_routes)
        self._watch = QTimer(self)
        self._watch.setInterval(_WATCH_MS)
        self._watch.timeout.connect(self._check)
        for route in self.routes.values():
            route.failed.connect(self._retry)

    def start(self) -> None:
        self._watch.start()
        self.connect_routes()

    def stop(self) -> None:
        self._watch.stop()
        self._settle.stop()
        for route in self.routes.values():
            route.disconnect_devices()

    def use(self, settings: SoundSettings) -> None:
        self.settings = settings
        self._attempts = 0
        self.connect_routes(asked=True)

    def connect_routes(self, asked: bool = False) -> None:
        outputs, inputs = list_devices()
        sound_cable, mic_cable = assign_cables(find_cables(outputs, inputs), self.settings)
        speaker = pick_device(outputs, self.settings.output, self._recent["sound"])
        mic = pick_device(inputs, self.settings.input, self._recent["mic"])
        self._connect("sound", self.settings.sound, sound_cable and sound_cable.record, speaker, speaker, asked)
        self._connect("mic", self.settings.mic, mic, mic_cable and mic_cable.play, mic, asked)
        self.changed.emit()

    def _connect(
        self, name: str, wanted: bool, source: Device | None, sink: Device | None, real: Device | None, asked: bool
    ) -> None:
        route = self.routes[name]
        self.missing[name] = "" if not wanted or (source and sink) else ("device" if real is None else "cable")
        if not wanted or source is None or sink is None or real is None:
            route.disconnect_devices()
            self.names[name] = ""
            return
        if route.running and route.pair == (source.id, sink.id):
            return
        inputs = {_device_id(d): d for d in QMediaDevices.audioInputs()}
        outputs = {_device_id(d): d for d in QMediaDevices.audioOutputs()}
        if source.id not in inputs or sink.id not in outputs:
            self._retry()
            return
        previous = self.names[name]
        route.connect_devices(inputs[source.id], outputs[sink.id])
        self.names[name] = real.name
        self._recent[name] = remember(self._recent[name], real.id)
        if previous and previous != real.name and not asked and route.running:
            self.moved.emit(name, real.name)

    def _devices_changed(self) -> None:
        self._attempts = 0
        self._settle.start(_SETTLE_MS)

    def _retry(self) -> None:
        delay = _RETRY_MS[min(self._attempts, len(_RETRY_MS) - 1)]
        self._attempts += 1
        if not self._settle.isActive():
            self._settle.start(delay)
        self.changed.emit()

    def _check(self) -> None:
        for route in self.routes.values():
            route.check_progress()

    def status(self) -> dict[str, Any]:
        return {
            "pid": os.getpid(),
            "settings": asdict(self.settings),
            "routes": {
                name: {
                    "running": route.running,
                    "device": self.names[name],
                    "missing": self.missing[name],
                    "problem": route.problem,
                    "passed_ms": route.passed_ms(),
                }
                for name, route in self.routes.items()
            },
        }


class KeeperServer(QObject):
    """Answers the app's commands, one line of JSON each."""

    quit_asked = pyqtSignal()

    def __init__(self, keeper: SoundKeeper, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._keeper = keeper
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._accept)

    def listen(self) -> bool:
        QLocalServer.removeServer(server_name())
        return self._server.listen(server_name())

    def _accept(self) -> None:
        while (socket := self._server.nextPendingConnection()) is not None:
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(socket.deleteLater)
            if socket.canReadLine():
                self._read(socket)

    def _read(self, socket: QLocalSocket) -> None:
        while socket.canReadLine():
            try:
                message = json.loads(bytes(socket.readLine()))
            except ValueError:
                message = None
            answer = self._answer(message if isinstance(message, dict) else {})
            socket.write(json.dumps(answer).encode("utf-8") + b"\n")
            socket.flush()

    def _answer(self, message: dict[str, Any]) -> dict[str, Any]:
        command = message.get("cmd")
        if command == "set":
            settings = settings_from(message.get("settings"))
            self._keeper.use(settings)
            _save(settings)
        elif command == "quit":
            QTimer.singleShot(50, self.quit_asked.emit)
        return self._keeper.status()


def _save(settings: SoundSettings) -> None:
    try:
        save_settings(settings)
    except OSError as exc:
        emit_exception("Could not save the sound keeper settings", exc)


def _keep_audio_steady() -> None:
    """Stop Windows from slowing this process down while the game uses all of the processor."""
    if sys.platform != "win32":
        return

    class PowerThrottling(ctypes.Structure):
        _fields_ = [("version", ctypes.c_ulong), ("control", ctypes.c_ulong), ("state", ctypes.c_ulong)]

    high_priority, power_throttling = 0x80, 4
    execution_speed, ignore_timer_resolution = 0x1, 0x4
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    process = ctypes.c_void_p(kernel32.GetCurrentProcess())
    if not kernel32.SetPriorityClass(process, high_priority):
        emit("WARN", f"Sound keeper: priority not changed (error {ctypes.get_last_error()})")
    for control in (execution_speed | ignore_timer_resolution, execution_speed):  # Windows 10 knows only the second
        info = PowerThrottling(1, control, 0)
        if kernel32.SetProcessInformation(process, power_throttling, ctypes.byref(info), ctypes.sizeof(info)):
            return
    emit("DEBUG", "Sound keeper: this Windows version has no power throttling control")


def run_sound_keeper(with_tray: bool = True) -> int:
    """Run until asked to quit. Only one keeper runs at a time, because two would play everything twice."""
    from PyQt6.QtWidgets import QApplication

    app: QCoreApplication = QApplication(sys.argv) if with_tray else QCoreApplication(sys.argv)
    lock = QLockFile(str(Path(tempfile.gettempdir()) / f"{server_name()}.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(3000):
        emit("INFO", "The sound keeper is already running.")
        return 0
    settings = load_settings()
    if not settings.enabled:
        return 0
    _keep_audio_steady()
    keeper = SoundKeeper(settings)
    server = KeeperServer(keeper)
    if not server.listen():
        emit("ERROR", "The sound keeper could not open its connection to the app.")
        return 1
    server.quit_asked.connect(app.quit)
    if with_tray:
        from .sound_tray import SoundTray

        app.setQuitOnLastWindowClosed(False)
        tray = SoundTray(keeper)
        tray.show()
    keeper.start()
    try:
        return app.exec()
    finally:
        keeper.stop()
        lock.unlock()
