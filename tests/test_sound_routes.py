"""Which devices the sound keeper connects, and what it does when one disappears."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from owlmanager76.sound_routes import (
    Device,
    SoundSettings,
    assign_cables,
    find_cables,
    load_settings,
    pick_device,
    real_devices,
    remember,
    save_settings,
)

SPEAKERS = Device("spk", "Speakers (Realtek(R) Audio)", is_default=True)
HEADSET = Device("hs", "Headset (Arctis Nova Pro)")
MIXER = Device("vm", "Voicemeeter Input (VB-Audio Voicemeeter VAIO)")
STEAM = Device("steam", "Speakers (Steam Streaming Speakers)")
CABLE_IN = Device("c-in", "CABLE Input (VB-Audio Virtual Cable)")
CABLE_OUT = Device("c-out", "CABLE Output (VB-Audio Virtual Cable)")
CABLE_16 = Device("c16", "CABLE In 16ch (VB-Audio Virtual Cable)")
A_IN = Device("a-in", "CABLE-A Input (VB-Audio Cable A)")
A_OUT = Device("a-out", "CABLE-A Output (VB-Audio Cable A)")
MIC = Device("mic", "Microphone (Arctis Nova Pro)", is_default=True)


class CableTests(unittest.TestCase):
    def test_pairs_both_ends_and_puts_the_plain_cable_first(self) -> None:
        cables = find_cables([A_IN, SPEAKERS, CABLE_16, CABLE_IN], [MIC, A_OUT, CABLE_OUT])
        self.assertEqual([(c.play.id, c.record.id) for c in cables], [("c-in", "c-out"), ("a-in", "a-out")])

    def test_a_cable_with_one_end_missing_is_not_used(self) -> None:
        self.assertEqual(find_cables([CABLE_IN], [MIC]), [])

    def test_cables_are_never_offered_as_real_devices(self) -> None:
        self.assertEqual(real_devices([CABLE_IN, CABLE_16, A_IN, SPEAKERS]), [SPEAKERS])

    def test_one_cable_never_carries_both_sound_and_mic(self) -> None:
        cables = find_cables([CABLE_IN], [CABLE_OUT])
        self.assertEqual(assign_cables(cables, SoundSettings(sound=True, mic=True)), (cables[0], None))
        self.assertEqual(assign_cables(cables, SoundSettings(sound=False, mic=True)), (None, cables[0]))

    def test_with_two_cables_the_mic_keeps_its_own_when_sound_is_off(self) -> None:
        cables = find_cables([CABLE_IN, A_IN], [CABLE_OUT, A_OUT])
        self.assertEqual(assign_cables(cables, SoundSettings(sound=True, mic=True)), (cables[0], cables[1]))
        self.assertEqual(assign_cables(cables, SoundSettings(sound=False, mic=True)), (None, cables[1]))

    def test_without_a_cable_nothing_is_assigned(self) -> None:
        self.assertEqual(assign_cables([], SoundSettings(sound=True, mic=True)), (None, None))


class PickTests(unittest.TestCase):
    def test_wanted_device_wins_while_it_is_there(self) -> None:
        self.assertEqual(pick_device([SPEAKERS, HEADSET], "hs", []), HEADSET)

    def test_unplugged_device_falls_back_to_the_default_and_comes_back(self) -> None:
        self.assertEqual(pick_device([SPEAKERS], "hs", ["hs"]), SPEAKERS)
        self.assertEqual(pick_device([SPEAKERS, HEADSET], "hs", ["spk", "hs"]), HEADSET)

    def test_cable_as_windows_default_uses_the_last_real_device(self) -> None:
        cable = Device("c-in", CABLE_IN.name, is_default=True)
        speakers = Device("spk", SPEAKERS.name)
        self.assertEqual(pick_device([cable, speakers, HEADSET], "", ["gone", "hs"]), HEADSET)
        self.assertEqual(pick_device([cable, speakers, HEADSET], "", []), speakers)

    def test_streaming_devices_are_only_used_when_picked(self) -> None:
        self.assertIsNone(pick_device([STEAM, MIXER, CABLE_IN], "", ["steam"]))
        self.assertEqual(pick_device([MIXER, SPEAKERS], "vm", []), MIXER)
        self.assertEqual(pick_device([STEAM, SPEAKERS], "steam", []), STEAM)

    def test_nothing_left(self) -> None:
        self.assertIsNone(pick_device([CABLE_IN], "hs", ["hs"]))

    def test_recent_list_has_no_repeats_and_a_limit(self) -> None:
        recent: list[str] = []
        for i in [*"abcdefghij", "b"]:
            recent = remember(recent, i)
        self.assertEqual(recent, list("bjihgfed"))


class SettingsTests(unittest.TestCase):
    def test_round_trip_and_damaged_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x" / "sound.json"
            self.assertEqual(load_settings(path), SoundSettings())
            saved = SoundSettings(enabled=True, mic=True, output="{0.0.0}.{żółć}")
            save_settings(saved, path)
            self.assertEqual(load_settings(path), saved)
            path.write_text('{"enabled": "yes", "mic": true, "extra": 1}', encoding="utf-8")
            self.assertEqual(load_settings(path), SoundSettings(mic=True))
            path.write_text("[", encoding="utf-8")
            self.assertEqual(load_settings(path), SoundSettings())


if __name__ == "__main__":
    unittest.main()
