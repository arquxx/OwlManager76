"""The HRTF add-on goes next to Fallout76.exe with its folder, and comes out again."""

from __future__ import annotations

import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from owlmanager76.archive_extract import BACKUP_ROOT_NAME, detect_xscal_status, install_mod_archive_detailed
from owlmanager76.game_guard import GameRunningError
from owlmanager76.hrtf import HRTF_DLL, hrtf_status, install_hrtf, remove_hrtf


def dll(machine: int = 0x8664) -> bytes:
    return b"MZ" + b"\0" * 58 + struct.pack("<I", 64) + b"PE\0\0" + struct.pack("<H", machine) + b"\0" * 64


class HrtfTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="owl_hrtf_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.game = self.root / "Fallout76"
        self.data = self.game / "Data"
        self.data.mkdir(parents=True)
        running = mock.patch("owlmanager76.game_guard.is_game_running", return_value=False)
        self.running = running.start()
        self.addCleanup(running.stop)

    def zip(self, files: dict[str, bytes]) -> Path:
        path = self.root / "hrtf-mod.zip"
        with zipfile.ZipFile(path, "w") as zf:
            for name, content in files.items():
                zf.writestr(name, content)
        return path

    def installed(self) -> list[str]:
        files = (p.relative_to(self.game).as_posix() for p in self.game.rglob("*") if p.is_file())
        return sorted(f for f in files if not f.startswith(BACKUP_ROOT_NAME))

    def test_the_mod_installer_keeps_dll_and_folder_together(self) -> None:
        archive = self.zip({HRTF_DLL: dll(), "hrtf/default-48000.mhr": b"MinPHR02"})
        install_mod_archive_detailed(archive, self.data)
        self.assertEqual(self.installed(), ["hrtf/default-48000.mhr", HRTF_DLL])

    def test_xscal_does_not_claim_the_dll(self) -> None:
        for name in ("dxgi.dll", "xscal.ini"):
            (self.game / name).write_bytes(b"x")
        install_hrtf(self.zip({HRTF_DLL: dll(), "hrtf/a.mhr": b"1"}), self.data)
        self.assertTrue((self.game / HRTF_DLL).is_file())
        self.assertEqual(detect_xscal_status(self.data).misplaced_dlls, [])

    def test_picks_the_64_bit_version(self) -> None:
        archive = self.zip({
            f"x86/{HRTF_DLL}": dll(0x14C), "x86/hrtf/a.mhr": b"32",
            f"x64/{HRTF_DLL}": dll(), "x64/hrtf/a.mhr": b"64", "readme.md": b"",
        })
        install_hrtf(archive, self.data)
        self.assertEqual((self.game / "hrtf" / "a.mhr").read_bytes(), b"64")
        self.assertTrue(hrtf_status(self.data).working)

    def test_refuses_what_the_game_cannot_use(self) -> None:
        for files, reason in (
            ({HRTF_DLL: dll(0x14C), "hrtf/a.mhr": b"1"}, "32-bit"),
            ({HRTF_DLL: dll()}, "hrtf folder"),
            ({"Data/Mod.ba2": b"BTDX"}, HRTF_DLL),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(RuntimeError, reason):
                install_hrtf(self.zip(files), self.data)
        self.assertEqual(self.installed(), [])

    def test_remove_leaves_a_backup(self) -> None:
        install_hrtf(self.zip({HRTF_DLL: dll(), "hrtf/sub/a.mhr": b"1"}), self.data)
        result = remove_hrtf(self.data)
        self.assertEqual(self.installed(), [])
        self.assertFalse((self.game / "hrtf").exists())
        self.assertEqual((Path(result.backup_dir) / "hrtf" / "sub" / "a.mhr").read_bytes(), b"1")

    def test_nothing_changes_while_the_game_runs(self) -> None:
        archive = self.zip({HRTF_DLL: dll(), "hrtf/a.mhr": b"1"})
        install_hrtf(archive, self.data)
        self.running.return_value = True
        with self.assertRaises(GameRunningError):
            remove_hrtf(self.data)
        with self.assertRaises(GameRunningError):
            install_hrtf(archive, self.data)
        self.assertTrue(hrtf_status(self.data).working)


if __name__ == "__main__":
    unittest.main()
