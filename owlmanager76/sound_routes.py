"""Which device the game's sound and microphone go through. No audio code here, only the choices.

The game keeps the sound device it started with. When that device disconnects, the game stays silent
until it is restarted. A virtual cable never disconnects, so the game can use the cable while the sound
keeper (sound_keeper.py) passes the sound between the cable and whichever real device is there.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .paths import get_config_dir

SETTINGS_FILE = "sound_keeper.json"
MAX_RECENT = 8

# Never offered as a real device: sending a cable into itself makes a loop.
_CABLE = re.compile(r"vb-audio|voicemeeter|\bcable (?:input|output)\b", re.IGNORECASE)
# Can be picked by hand, but nobody listens to them, so they are never chosen automatically.
_UNATTENDED = re.compile(r"steam streaming|virtual audio driver|virtual mic driver", re.IGNORECASE)
_PLAY_END = re.compile(r"^(cable(?:-[a-d])?) input\b", re.IGNORECASE)
_RECORD_END = re.compile(r"^(cable(?:-[a-d])?) output\b", re.IGNORECASE)


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    is_default: bool = False


@dataclass(frozen=True)
class Cable:
    """A virtual cable: what is played into `play` comes out of `record`."""

    key: str
    play: Device
    record: Device


@dataclass
class SoundSettings:
    enabled: bool = False
    sound: bool = True
    mic: bool = False
    output: str = ""  # device id, empty follows the Windows default
    input: str = ""


def is_cable(name: str) -> bool:
    stand_in = os.environ.get("OWLMANAGER_SOUND_TEST_DEVICE")  # set by scripts/verify_sound_keeper.py
    if stand_in and name.startswith(stand_in):
        return False
    return bool(_CABLE.search(name))


def real_devices(devices: Iterable[Device]) -> list[Device]:
    return [d for d in devices if not is_cable(d.name)]


def find_cables(outputs: Iterable[Device], inputs: Iterable[Device]) -> list[Cable]:
    """Pair both ends of every VB-Audio cable. The plain CABLE comes first, then A, B, C and D."""
    ends = {}
    for device in inputs:
        match = _RECORD_END.match(device.name)
        if match:
            ends.setdefault(match.group(1).upper(), device)
    cables: dict[str, Cable] = {}
    for device in outputs:
        match = _PLAY_END.match(device.name)
        key = match.group(1).upper() if match else ""
        if key in ends:
            cables.setdefault(key, Cable(key, device, ends[key]))
    return [cables[key] for key in sorted(cables)]


def assign_cables(cables: Sequence[Cable], settings: SoundSettings) -> tuple[Cable | None, Cable | None]:
    """Return the cables for the game's sound and for its microphone.

    Each needs its own, or other players would hear the game through the microphone. With two cables the
    choice never changes, because the game has to be told about it once.
    """
    if len(cables) > 1:
        return (cables[0] if settings.sound else None, cables[1] if settings.mic else None)
    only = cables[0] if cables else None
    if settings.sound:
        return only, None
    return None, only if settings.mic else None


def pick_device(devices: Iterable[Device], wanted: str, recent: Sequence[str]) -> Device | None:
    """Choose the wanted device, else the Windows default, else the one used last, else any other."""
    real = real_devices(devices)
    by_id = {d.id: d for d in real}
    if wanted in by_id:
        return by_id[wanted]
    attended = [d for d in real if not _UNATTENDED.search(d.name)]
    default = next((d for d in attended if d.is_default), None)
    if default:
        return default
    ids = {d.id for d in attended}
    last = next((by_id[i] for i in recent if i in ids), None)
    return last or (attended[0] if attended else None)


def remember(recent: Sequence[str], device_id: str) -> list[str]:
    return [device_id, *(i for i in recent if i != device_id)][:MAX_RECENT]


def settings_path() -> Path:
    return get_config_dir() / SETTINGS_FILE


def load_settings(path: Path | None = None) -> SoundSettings:
    """Read the saved choices. A missing or damaged file gives the defaults, which are off."""
    try:
        raw = json.loads((path or settings_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return SoundSettings()
    return settings_from(raw)


def settings_from(raw: object) -> SoundSettings:
    base = SoundSettings()
    if not isinstance(raw, dict):
        return base
    for field in fields(SoundSettings):
        value = raw.get(field.name)
        if isinstance(value, type(getattr(base, field.name))):
            setattr(base, field.name, value)
    return base


def save_settings(settings: SoundSettings, path: Path | None = None) -> None:
    target = path or settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
    os.replace(tmp, target)
