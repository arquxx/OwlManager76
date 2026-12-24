"""The driver profile for Fallout 76, tested against a stand-in for the NVIDIA driver."""

from __future__ import annotations

import ctypes
import hashlib
import io
import os
import sys
import tempfile
import unittest
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

from owlmanager76 import game_guard, nvidia_profile as nv
from owlmanager76.game_guard import GameRunningError
from owlmanager76.nvidia_profile import ANISO_LEVEL, ANISO_MODE, FPS_CAP, VSYNC, DriverProfile, NvidiaError, SettingValue
from owlmanager76.win_elevate import ElevationCancelled

OTHER = 0x1057EB71  # power management mode, a setting the app never touches
EXE = "Fallout76.exe"
_ANY = ctypes.c_void_p


class FakeDriver:
    """Answers the driver functions read_profile() calls, with the real structures and versions."""

    def __init__(self, *, found_by: str = "exe", settings=(), apps=((EXE, ""),), init: int = 0) -> None:
        self.found_by, self.settings, self.apps, self.init = found_by, list(settings), list(apps), init
        self.closed: list[str] = []
        self.versions: set[int] = set()
        kinds = {
            0x0150E828: ((), self._initialize),
            0xD22BDD7E: ((), lambda: self._close("api")),
            0x0694D52E: ((_ANY,), self._create),
            0xDAD9CFF8: ((_ANY,), lambda _s: self._close("session")),
            0x375DBD6B: ((_ANY,), lambda s: 0 if s == 77 else -1),
            0xEEE566B2: ((_ANY, _ANY, _ANY, _ANY), self._by_app),
            0x7E4A9A0B: ((_ANY, _ANY, _ANY), self._by_name),
            0x61CD6FD6: ((_ANY, _ANY, _ANY), self._info),
            0x7FA2173A: ((_ANY, _ANY, ctypes.c_uint32, _ANY, _ANY), self._enum_apps),
            0xAE3039DA: ((_ANY, _ANY, ctypes.c_uint32, _ANY, _ANY), self._enum_settings),
        }
        self._keep = {key: ctypes.CFUNCTYPE(ctypes.c_int, *args)(call) for key, (args, call) in kinds.items()}
        self.nvapi_QueryInterface = ctypes.CFUNCTYPE(_ANY, ctypes.c_uint32)(
            lambda key: ctypes.cast(self._keep[key], _ANY).value if key in self._keep else None
        )

    def _initialize(self) -> int:
        return self.init

    def _close(self, what: str) -> int:
        self.closed.append(what)
        return 0

    @staticmethod
    def _create(out) -> int:
        ctypes.cast(out, ctypes.POINTER(_ANY))[0] = 77
        return 0

    def _by_app(self, _session, name, out, app) -> int:
        self.versions.add(ctypes.cast(app, ctypes.POINTER(ctypes.c_uint32))[0])
        assert nv._text(ctypes.cast(name, ctypes.POINTER(nv._Text))[0]) == EXE
        if self.found_by != "exe":
            return nv._EXECUTABLE_NOT_FOUND
        ctypes.cast(out, ctypes.POINTER(_ANY))[0] = 88
        return 0

    def _by_name(self, _session, name, out) -> int:
        assert nv._text(ctypes.cast(name, ctypes.POINTER(nv._Text))[0]) == "Fallout 76"
        if self.found_by != "name":
            return nv._PROFILE_NOT_FOUND
        ctypes.cast(out, ctypes.POINTER(_ANY))[0] = 88
        return 0

    def _info(self, _session, profile, info) -> int:
        row = ctypes.cast(info, ctypes.POINTER(nv._Profile))[0]
        self.versions.add(row.version)
        row.name = nv._wide("Fallout 76")
        return 0 if profile == 88 else -1

    def _fill(self, rows, start, count, target, struct, write) -> int:
        amount = ctypes.cast(count, ctypes.POINTER(ctypes.c_uint32))
        part = rows[start : start + amount[0]]
        if not part:
            return nv._END_ENUMERATION
        out = ctypes.cast(target, ctypes.POINTER(struct))
        for i, row in enumerate(part):
            self.versions.add(out[i].version)
            write(out[i], row)
        amount[0] = len(part)
        return 0

    def _enum_apps(self, _session, _profile, start, count, target) -> int:
        def write(out, row):
            out.name, out.file_in_folder = nv._wide(row[0]), nv._wide(row[1])

        return self._fill(self.apps, start, count, target, nv._Application, write)

    def _enum_settings(self, _session, _profile, start, count, target) -> int:
        def write(out, row):
            out.id, out.type, out.location, out.is_default, raw = row
            out.name = nv._wide(f"Setting {out.id:X}")
            ctypes.memmove(out.current, raw, len(raw))

        return self._fill(self.settings, start, count, target, nv._Setting, write)


def dword(key: int, value: int, *, location: int = 0, default: bool = False):
    return key, 0, location, int(default), value.to_bytes(4, "little")


class ReadTests(unittest.TestCase):
    def test_reads_only_what_the_profile_holds_itself(self) -> None:
        rows = [
            dword(ANISO_LEVEL, 16),
            dword(OTHER, 1, default=True),  # shipped by NVIDIA
            dword(VSYNC, 5, location=3),  # inherited from the global profile
            (0x5, 3, 0, 0, "Zażółć".encode("utf-16-le")),
            (0x6, 1, 0, 0, (3).to_bytes(4, "little") + b"\x01\x02\x03rest"),
        ]
        driver = FakeDriver(settings=rows, apps=[(EXE, ""), ("game.exe", "fallout76.esm")])
        profile = nv.read_profile(EXE, driver)
        self.assertTrue(profile.exists)
        self.assertEqual(profile.name, "Fallout 76")
        self.assertEqual(profile.apps, [(EXE, ""), ("game.exe", "fallout76.esm")])
        self.assertEqual(profile.values, {ANISO_LEVEL: "16", OTHER: "1", 0x5: "Zażółć", 0x6: "AQID"})
        self.assertEqual(set(profile.custom), {ANISO_LEVEL, 0x5, 0x6})
        self.assertEqual(profile.custom[0x6].kind, "Binary")
        self.assertEqual(driver.closed, ["session", "api"])
        # The driver rejects structures whose size and version it does not know
        self.assertEqual(driver.versions, {0x0004500C, 0x00011014, 0x00013020})

    def test_reads_more_settings_than_fit_in_one_batch(self) -> None:
        profile = nv.read_profile(EXE, FakeDriver(settings=[dword(key, key) for key in range(1, 151)]))
        self.assertEqual(profile.values, {key: str(key) for key in range(1, 151)})

    def test_falls_back_to_the_profile_name(self) -> None:
        self.assertTrue(nv.read_profile(EXE, FakeDriver(found_by="name")).exists)
        self.assertFalse(nv.read_profile(EXE, FakeDriver(found_by="none")).exists)

    def test_no_active_card(self) -> None:
        self.assertIsNone(nv.read_profile(EXE, FakeDriver(init=-6)))

    @unittest.skipIf(sys.platform == "win32", "a Windows computer can have the driver")
    def test_no_driver(self) -> None:
        self.assertIsNone(nv.read_profile(EXE))


class SettingsTests(unittest.TestCase):
    def test_wanted_settings(self) -> None:
        self.assertEqual(
            nv.wanted_settings(True, True, 122),
            {ANISO_MODE: 1, ANISO_LEVEL: 16, VSYNC: 0x18888888, FPS_CAP: 122},
        )
        self.assertEqual(nv.wanted_settings(False, False, None), {})
        for cap in (0, 61, 1024):
            with self.assertRaises(ValueError):
                nv.wanted_settings(False, False, cap)

    def test_nip_file(self) -> None:
        data = nv.build_nip("A & B", [(EXE, ""), ("game.exe", "x.esm")], {VSYNC: SettingValue("Vertical Sync", "5")})
        self.assertTrue(data.startswith(b"\xff\xfe<\0?\0x\0m\0l\0"))
        root = ET.fromstring(data)
        self.assertEqual(root.tag, "ArrayOfProfile")
        self.assertEqual(root.findtext("Profile/ProfileName"), "A & B")
        self.assertEqual([n.text for n in root.findall("Profile/Executeables/string")], [EXE, "game.exe"])
        self.assertEqual({n.tag: n.text for n in root.find("Profile/Settings/ProfileSetting")}, {
            "SettingNameInfo": "Vertical Sync", "SettingID": str(VSYNC), "SettingValue": "5", "ValueType": "Dword",
        })
        self.assertEqual([n.attrib for n in root.findall("Profile/ExecutableFindFiles/*")], [
            {"Executable": "game.exe", "FindFile": "x.esm"},
        ])


class ChangeTests(unittest.TestCase):
    """The driver is a DriverProfile here, and an import changes it the way Profile Inspector does."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.driver = DriverProfile("Fallout 76", True, [(EXE, "")], {OTHER: SettingValue("Power", "1")}, {OTHER: "1", 0x9: "4"})
        self.imports: list[str] = []
        self.answer: Exception | None = None
        self.ignore: set[int] = set()
        for name, new in {
            "get_data_dir": lambda: self.data,
            "read_profile": lambda _exe: DriverProfile(
                self.driver.name, True, list(self.driver.apps), dict(self.driver.custom), dict(self.driver.values)
            ),
            "_run_import": self._import,
        }.items():
            patch = mock.patch.object(nv, name, new)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(game_guard, "process_names", lambda: set())
        patch.start()
        self.addCleanup(patch.stop)

    def _import(self, nip: bytes, mode: str, _progress) -> None:
        if self.answer:
            raise self.answer
        self.imports.append(mode)
        if mode == "-replaceImport":
            for key in list(self.driver.custom):
                del self.driver.custom[key], self.driver.values[key]
        for row in ET.fromstring(nip).iter("ProfileSetting"):
            key, value = int(row.findtext("SettingID")), row.findtext("SettingValue")
            if key not in self.ignore:
                self.driver.custom[key] = SettingValue(row.findtext("SettingNameInfo"), value, row.findtext("ValueType"))
                self.driver.values[key] = value

    def test_apply_then_undo_restores_the_profile(self) -> None:
        before = dict(self.driver.custom), dict(self.driver.values)
        self.driver.custom[VSYNC] = SettingValue("Vertical Sync", "7")
        self.driver.values[VSYNC] = "7"
        after = nv.apply_settings(EXE, nv.wanted_settings(True, True, 62))
        self.assertTrue(after.has(nv.wanted_settings(True, True, 62)))
        self.assertEqual(self.driver.values[OTHER], "1")
        self.assertTrue(nv.can_undo())

        nv.undo_settings(EXE)
        self.assertEqual(self.imports, ["-mergeImport", "-replaceImport"])
        self.assertEqual(self.driver.values.pop(VSYNC), "7")
        self.driver.custom.pop(VSYNC)
        self.assertEqual((self.driver.custom, self.driver.values), before)
        self.assertFalse(nv.can_undo())

    def test_second_change_keeps_the_first_old_value(self) -> None:
        nv.apply_settings(EXE, nv.wanted_settings(False, False, 62))
        nv.apply_settings(EXE, nv.wanted_settings(False, False, 122))
        self.assertEqual(self.driver.values[FPS_CAP], "122")
        nv.undo_settings(EXE)
        self.assertNotIn(FPS_CAP, self.driver.values)

    def test_leaving_a_setting_out_puts_only_that_one_back(self) -> None:
        nv.apply_settings(EXE, nv.wanted_settings(True, True, 62))
        nv.apply_settings(EXE, nv.wanted_settings(True, False, 62))
        self.assertNotIn(VSYNC, self.driver.values)
        self.assertEqual(self.driver.values[ANISO_LEVEL], "16")
        self.assertTrue(nv.can_undo())

    def test_values_that_were_already_there_are_not_undone(self) -> None:
        self.driver.custom[FPS_CAP] = SettingValue("Frame Rate Limiter", "62")
        self.driver.values[FPS_CAP] = "62"
        nv.apply_settings(EXE, nv.wanted_settings(False, False, 62))
        self.assertEqual(self.imports, [])
        self.assertFalse(nv.can_undo())

    def test_saying_no_changes_nothing(self) -> None:
        self.answer = ElevationCancelled("no")
        with self.assertRaises(ElevationCancelled):
            nv.apply_settings(EXE, nv.wanted_settings(True, True, 62))
        self.assertFalse(nv.can_undo())
        self.answer = None
        nv.apply_settings(EXE, nv.wanted_settings(True, True, 62))
        self.answer = NvidiaError("no download")
        with self.assertRaises(NvidiaError):
            nv.undo_settings(EXE)
        self.assertTrue(nv.can_undo())

    def test_reports_a_setting_the_driver_did_not_keep(self) -> None:
        self.ignore = {FPS_CAP}
        with self.assertRaises(NvidiaError):
            nv.apply_settings(EXE, nv.wanted_settings(True, False, 62))
        self.assertTrue(nv.can_undo())  # the filtering change did go in

    def test_refuses_while_the_game_runs(self) -> None:
        with mock.patch.object(game_guard, "process_names", lambda: {"fallout76.exe"}), self.assertRaises(GameRunningError):
            nv.apply_settings(EXE, nv.wanted_settings(True, True, 62))
        self.assertEqual(self.imports, [])


class InspectorTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as zf:
            zf.writestr("nvidiaProfileInspector.exe", b"program")
        self.archive = buffer.getvalue()
        for name, new in {
            "get_data_dir": lambda: self.data,
            "INSPECTOR_SHA256": hashlib.sha256(self.archive).hexdigest(),
            "process_names": lambda: set(),
        }.items():
            patch = mock.patch.object(nv, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def _serve(self, data: bytes):
        return mock.patch.object(urllib.request, "urlopen", mock.Mock(side_effect=lambda *_a, **_k: io.BytesIO(data)))

    def test_downloads_once(self) -> None:
        with self._serve(self.archive) as urlopen:
            self.assertEqual(nv.fetch_inspector(), self.archive)
            self.assertEqual(nv.fetch_inspector(), self.archive)
            self.assertEqual(urlopen.call_count, 1)
            stored = next((self.data / "nvidia").iterdir())
            stored.write_bytes(b"changed on disk")
            self.assertEqual(nv.fetch_inspector(), self.archive)
            self.assertEqual(urlopen.call_count, 2)

    def test_never_uses_another_file(self) -> None:
        with self._serve(self.archive + b"x"), self.assertRaises(NvidiaError):
            nv.fetch_inspector()
        self.assertFalse((self.data / "nvidia").exists())

    def test_import_runs_the_checked_program(self) -> None:
        seen = {}

        def run(program: Path, args: list[str], **_kwargs) -> int:
            seen.update(program=program.read_bytes(), profile=Path(args[0]).read_bytes(), args=args[1:])
            return 0

        with self._serve(self.archive), mock.patch.object(nv, "run_elevated", run):
            nv._run_import(b"nip", "-mergeImport", None)
        self.assertEqual(seen, {"program": b"program", "profile": b"nip", "args": ["-silentImport", "-mergeImport"]})

    def test_waits_for_an_open_inspector(self) -> None:
        with mock.patch.object(nv, "process_names", lambda: {"nvidiaprofileinspector.exe"}), self.assertRaises(NvidiaError):
            nv._run_import(b"nip", "-mergeImport", None)


@unittest.skipUnless(os.environ.get("OWL_ONLINE_TESTS"), "downloads from GitHub")
class RealInspectorTests(unittest.TestCase):
    def test_release_matches_the_fixed_checksum(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(nv, "get_data_dir", lambda: Path(tmp)):
            with zipfile.ZipFile(io.BytesIO(nv.fetch_inspector())) as zf:
                self.assertIn("nvidiaProfileInspector.exe", zf.namelist())


if __name__ == "__main__":
    unittest.main()
