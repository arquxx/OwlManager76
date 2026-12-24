"""Check the sound keeper on Windows with real virtual audio devices.

    python scripts/verify_sound_keeper.py [--exe path\\to\\OwlManager76.exe] [--out folder]

It needs VB-CABLE and one more playback device, whose name is given with --device. That device is switched
off and on again while a tone plays, the way a headset disconnects. Run it as administrator, on a test
machine only: .github/workflows/sound-keeper.yml sets one up.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("OWLMANAGER_HOME", tempfile.mkdtemp(prefix="owl_sound_"))  # before the app's modules read it

from PyQt6.QtCore import QBuffer, QByteArray, QCoreApplication, QIODevice  # noqa: E402
from PyQt6.QtMultimedia import QAudioFormat, QAudioSink, QAudioSource, QMediaDevices  # noqa: E402

from owlmanager76 import sound_client, sound_keeper, sound_routes  # noqa: E402

steps: list[dict[str, Any]] = []


def step(name: str, ok: bool, **details: Any) -> bool:
    steps.append({"step": name, "ok": ok, **details})
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {details or ''}", flush=True)
    return ok


def set_connected(device_id: str, on: bool) -> None:
    """Switch a device off or on like "Disable" in the Windows sound settings.

    Programs that play on it get the same error as when it is unplugged. Windows has no documented call for this.
    """
    import uuid

    ole32 = ctypes.OleDLL("ole32")
    ole32.CoInitializeEx(None, 0x2)
    clsid, iid = (
        (ctypes.c_char * 16).from_buffer_copy(uuid.UUID(text).bytes_le)
        for text in ("870af99c-171d-4f9e-af0d-e63df40c2bc9", "f8679f50-850a-41cf-9c72-430f290290c8")
    )
    policy = ctypes.c_void_p()
    ole32.CoCreateInstance(clsid, None, 0x17, iid, ctypes.byref(policy))
    methods = ctypes.cast(policy, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    set_endpoint_visibility = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int)(methods[14])
    set_endpoint_visibility(policy, device_id, int(on))


def spin(seconds: float) -> None:
    app = QCoreApplication.instance()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def tone(fmt: QAudioFormat, seconds: float) -> QByteArray:
    pack = {QAudioFormat.SampleFormat.Int16: ("h", 12000), QAudioFormat.SampleFormat.Float: ("f", 0.36)}
    code, peak = pack[fmt.sampleFormat()]
    rate, channels = fmt.sampleRate(), fmt.channelCount()
    frames = (peak * math.sin(2 * math.pi * 440 * i / rate) for i in range(int(rate * seconds)))
    whole = code == "h"
    return QByteArray(b"".join(struct.pack(f"<{channels}{code}", *[int(v) if whole else v] * channels) for v in frames))


def loudest(fmt: QAudioFormat, raw: bytes) -> float:
    if fmt.sampleFormat() == QAudioFormat.SampleFormat.Int16:
        return max(map(abs, struct.unpack(f"<{len(raw) // 2}h", raw)), default=0) / 32768
    return max(map(abs, struct.unpack(f"<{len(raw) // 4}f", raw)), default=0.0)


class TonePlayer:
    """Plays a long tone into the cable, the way the game would."""

    def __init__(self, device: Any) -> None:
        fmt = device.preferredFormat()
        self._data = QBuffer()
        self._data.setData(tone(fmt, 90))
        self._data.open(QIODevice.OpenModeFlag.ReadOnly)
        self.sink = QAudioSink(device, fmt)
        self.sink.start(self._data)


def describe_devices() -> None:
    for kind, found in (("out", QMediaDevices.audioOutputs()), ("in", QMediaDevices.audioInputs())):
        for d in found:
            f = d.preferredFormat()
            print(f"  {kind}: {d.description()}  {f.sampleRate()} Hz {f.channelCount()} ch {f.sampleFormat().name}", flush=True)


def wait_for(check: Any, seconds: float) -> tuple[bool, float, dict[str, Any] | None]:
    start = time.monotonic()
    status = None
    while time.monotonic() - start < seconds:
        status = sound_client.request("status")
        if status and check(status["routes"]["sound"]):
            return True, round(time.monotonic() - start, 1), status["routes"]["sound"]
        spin(0.2)
    return False, seconds, status and status["routes"]["sound"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", type=Path, help="Check this packaged app instead of the source")
    ap.add_argument("--device", default="Voicemeeter Input", help="Start of the playback device's name that stands in for a headset")
    ap.add_argument("--probe", action="store_true", help="Only check that sound can be recorded from the cable")
    ap.add_argument("--out", type=Path, default=ROOT / "sound-result")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    app = QCoreApplication(sys.argv)  # noqa: F841

    describe_devices()
    outputs, inputs = sound_keeper.list_devices()
    cables = sound_routes.find_cables(outputs, inputs)
    headset = next((d for d in outputs if d.name.startswith(args.device)), None)
    if not step("Virtual cable and stand-in headset found", bool(cables and headset), cables=[c.key for c in cables]):
        return finish(args.out)
    play_end = next(d for d in QMediaDevices.audioOutputs() if d.description() == cables[0].play.name)
    record_end = next(d for d in QMediaDevices.audioInputs() if d.description() == cables[0].record.name)

    player = TonePlayer(play_end)
    fmt = record_end.preferredFormat()
    recorder = QAudioSource(record_end, fmt)
    heard = recorder.start()
    spin(2)
    level = loudest(fmt, bytes(heard.readAll())) if heard else 0.0
    print(f"  recorder: {recorder.error().name}, {recorder.state().name}; player: {player.sink.error().name}", flush=True)
    recorder.stop()
    if not step("The cable carries the tone", level > 0.2, level=round(level, 2)) or args.probe:
        return finish(args.out)

    command = [str(args.exe)] if args.exe else [sys.executable, str(ROOT / "main.py")]
    errors = (args.out / "keeper-errors.txt").open("wb")
    keepers: list[subprocess.Popen[bytes]] = []
    sound_client.start_keeper = lambda: keepers.append(subprocess.Popen(
        [*command, sound_client.KEEPER_FLAG], stdout=errors, stderr=errors, env={**os.environ, "PYTHONFAULTHANDLER": "1"}
    ))
    settings = sound_routes.SoundSettings(enabled=True, sound=True, output=headset.id)
    began = time.monotonic()
    sound_client.apply_settings(settings)
    ok, seconds, route = wait_for(lambda r: r["running"] and r["passed_ms"] > 200, 30)
    step("Keeper plays on the headset", ok and route["device"] == headset.name, seconds=round(time.monotonic() - began, 1), route=route)
    before = route["passed_ms"] if route else 0
    spin(5)
    after = (sound_client.request("status") or {}).get("routes", {}).get("sound", {}).get("passed_ms", 0)
    step("Sound keeps passing without gaps", 4500 <= after - before <= 5800, passed_ms=after - before)

    set_connected(headset.id, False)
    ok, seconds, route = wait_for(lambda r: r["device"] != headset.name, 15)
    step("Keeper notices that the headset is gone", ok, seconds=seconds, route=route)
    step("The game's own device is still there and playing", player.sink.error().value == 0, state=player.sink.state().name)
    set_connected(headset.id, True)
    ok, seconds, route = wait_for(lambda r: r["running"] and r["device"] == headset.name and r["passed_ms"] > 200, 20)
    step("Sound comes back on the headset by itself", ok, seconds=seconds, route=route)

    step("Keeper never crashed", all(k.poll() is None for k in keepers), exit_codes=[k.poll() for k in keepers])
    step("Keeper closes when asked", sound_client.stop_keeper(10) and sound_client.request("status") is None)
    sound_client.set_autostart(True)
    on = sound_client.autostart_enabled()
    sound_client.set_autostart(False)
    step("Start with Windows can be switched on and off", on and not sound_client.autostart_enabled())
    return finish(args.out)


def finish(out: Path) -> int:
    errors = out / "keeper-errors.txt"
    if errors.is_file():
        print(errors.read_text(encoding="utf-8", errors="replace")[-4000:])
    (out / "steps.json").write_text(json.dumps(steps, indent=2), encoding="utf-8")
    from owlmanager76.logger import LOG_FILE

    if LOG_FILE.is_file():
        (out / "owlmanager76.log").write_bytes(LOG_FILE.read_bytes())
        print(LOG_FILE.read_text(encoding="utf-8", errors="replace")[-6000:])
    return 0 if all(s["ok"] for s in steps) else 1


if __name__ == "__main__":
    raise SystemExit(main())
