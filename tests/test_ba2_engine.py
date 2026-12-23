"""Tests for the built-in BA2 reader, extractor and Fallout 76 audit."""

from __future__ import annotations

import io
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ba2_samples import write_general, write_texture  # noqa: E402

from owlmanager76 import ba2_bridge, ba2_engine  # noqa: E402

NO_TOOL_DIR = Path("")


class Ba2Case(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="owl_ba2_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ba2 = self.root / "Test.ba2"
        self.out = self.root / "out"

    def messages(self, severity: str) -> str:
        res = ba2_bridge.audit_ba2(NO_TOOL_DIR, self.ba2)
        return "\n".join(f["message"] for f in res["findings"] if f["severity"] == severity)


class InspectTests(Ba2Case):
    def test_inspect_works_without_a_tool_folder(self) -> None:
        write_general(self.ba2, [("Interface\\a.swf", b"abc", False), ("Meshes\\b.nif", b"x" * 500, True)])
        info = ba2_bridge.inspect_ba2(NO_TOOL_DIR, self.ba2)
        self.assertEqual((info["name"], info["format"], info["version"], info["count"]), ("Test.ba2", "GNRL", 1, 2))
        self.assertEqual(
            info["entries"],
            [
                {"path": "Interface/a.swf", "size": 3, "compressed": False},
                {"path": "Meshes/b.nif", "size": 500, "compressed": True},
            ],
        )

    def test_saved_tool_folder_that_no_longer_has_an_engine_is_ignored(self) -> None:
        write_general(self.ba2, [("a.txt", b"abc", False)])
        self.assertEqual(ba2_bridge.inspect_ba2(self.root / "gone", self.ba2)["count"], 1)

    def test_own_engine_in_the_tool_folder_is_preferred(self) -> None:
        (self.root / "ba2_engine.py").write_text("MARK = 'own copy'\n", encoding="utf-8")
        self.addCleanup(sys.modules.pop, "ba2_engine", None)
        self.addCleanup(lambda: sys.path.remove(str(self.root)))
        self.assertEqual(ba2_bridge.load_ba2_engine(self.root).MARK, "own copy")

    def test_all_header_versions_are_readable(self) -> None:
        for version in (1, 2, 3, 7, 8):
            with self.subTest(version=version):
                write_general(self.ba2, [("a.txt", b"abc", True)], version=version)
                self.assertEqual(ba2_bridge.extract_ba2(NO_TOOL_DIR, self.ba2, self.out), (1, []))
                self.assertEqual((self.out / "a.txt").read_bytes(), b"abc")

    def test_archive_without_names_gets_names_from_hashes(self) -> None:
        write_general(self.ba2, [("Strings\\ccBGSFO4001-PipBoy(Black)_en.DLSTRINGS", b"abc", False)], names=False)
        self.assertEqual(ba2_engine.read_ba2(self.ba2).entries[0].path, "29f6b58b/1985075c.dlst")

    def test_broken_files_give_a_readable_error(self) -> None:
        good = write_general(self.ba2, [("a.txt", b"abc", False)]).read_bytes()
        for label, raw in {
            "empty": b"",
            "not a ba2": b"PK\x03\x04" + b"\0" * 60,
            "unknown version": good[:4] + struct.pack("<I", 99) + good[8:],
            "unknown type": good[:8] + b"ABCD" + good[12:],
            "huge file count": good[:12] + struct.pack("<I", 0xFFFFFFFF) + good[16:],
            "cut off names": good[:-2],
            "names past the end": good[:16] + struct.pack("<Q", 10**9) + good[24:],
        }.items():
            with self.subTest(label):
                self.ba2.write_bytes(raw)
                with self.assertRaises(ba2_engine.Ba2Error):
                    ba2_engine.read_ba2(self.ba2)


class HashTests(unittest.TestCase):
    def test_known_game_paths(self) -> None:
        # Values from the test suite of the open-source "ba2" Rust crate.
        for path, name, ext, folder in (
            ("Strings\\ccBGSFO4001-PipBoy(Black)_en.DLSTRINGS", 0x1985075C, b"dlst", 0x29F6B58B),
            ("Interface\\Pipboy_StatsPage.swf", 0x2F26E4D0, b"swf\0", 0xD2FDF873),
            ("Textures/Terrain/Commonwealth/Commonwealth.4.-8.12_msn.DDS", 0x55E37BD8, b"dds\0", 0x4409E1A9),
        ):
            self.assertEqual(ba2_engine.hash_path(path), (name, ext, folder), path)


class ExtractTests(Ba2Case):
    def test_contents_and_folders_are_restored(self) -> None:
        big = os.urandom(3_000_000)
        write_general(self.ba2, [("Interface\\a.swf", b"abc", False), ("Sound\\fx\\b.xwm", big, True), ("empty.txt", b"", False)])
        self.assertEqual(ba2_bridge.extract_ba2(NO_TOOL_DIR, self.ba2, self.out), (3, []))
        self.assertEqual((self.out / "Interface" / "a.swf").read_bytes(), b"abc")
        self.assertEqual((self.out / "Sound" / "fx" / "b.xwm").read_bytes(), big)
        self.assertEqual((self.out / "empty.txt").read_bytes(), b"")

    def test_existing_files_are_kept_when_overwrite_is_off(self) -> None:
        write_general(self.ba2, [("a.txt", b"new", False)])
        self.out.mkdir()
        (self.out / "a.txt").write_bytes(b"old")
        self.assertEqual(ba2_bridge.extract_ba2(NO_TOOL_DIR, self.ba2, self.out, overwrite=False), (0, []))
        self.assertEqual((self.out / "a.txt").read_bytes(), b"old")
        self.assertEqual(ba2_bridge.extract_ba2(NO_TOOL_DIR, self.ba2, self.out), (1, []))
        self.assertEqual((self.out / "a.txt").read_bytes(), b"new")

    def test_unsafe_paths_are_never_written(self) -> None:
        bad = ["..\\evil.txt", "a\\..\\..\\evil.txt", "C:\\evil.txt", "\\evil.txt", "a.txt:stream", "CON.txt", "x\\nul", "bad\0.txt"]
        write_general(self.ba2, [(p, b"x", False) for p in bad] + [("ok.txt", b"x", False)])
        count, errors = ba2_bridge.extract_ba2(NO_TOOL_DIR, self.ba2, self.out)
        self.assertEqual((count, len(errors)), (1, len(bad)))
        found = sorted(p.name for p in self.root.rglob("*") if p.is_file())
        self.assertEqual(found, ["Test.ba2", "ok.txt"])

    @unittest.skipIf(sys.platform == "win32", "Creating links needs extra rights on Windows")
    def test_links_inside_the_target_are_not_followed(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        self.out.mkdir()
        (self.out / "Meshes").symlink_to(outside, target_is_directory=True)
        write_general(self.ba2, [("Meshes\\a.nif", b"x", False)])
        count, errors = ba2_bridge.extract_ba2(NO_TOOL_DIR, self.ba2, self.out)
        self.assertEqual((count, len(errors)), (0, 1))
        self.assertEqual(list(outside.iterdir()), [])

    def test_damaged_entry_is_reported_and_leaves_nothing_behind(self) -> None:
        write_general(self.ba2, [("bad.txt", b"hello" * 100, True), ("good.txt", b"fine", False)])
        raw = bytearray(self.ba2.read_bytes())
        raw[24 + 72 : 24 + 72 + 8] = b"\xff" * 8
        self.ba2.write_bytes(bytes(raw))
        count, errors = ba2_bridge.extract_ba2(NO_TOOL_DIR, self.ba2, self.out)
        self.assertEqual(count, 1)
        self.assertIn("bad.txt", errors[0])
        self.assertEqual([p.name for p in self.out.iterdir()], ["good.txt"])

    def test_data_larger_than_its_declared_size_is_rejected(self) -> None:
        write_general(self.ba2, [("bomb.txt", b"\0" * 5_000_000, True)])
        raw = bytearray(self.ba2.read_bytes())
        raw[24 + 16 + 12 : 24 + 16 + 16] = struct.pack("<I", 10)
        self.ba2.write_bytes(bytes(raw))
        count, errors = ba2_bridge.extract_ba2(NO_TOOL_DIR, self.ba2, self.out)
        self.assertEqual((count, len(errors)), (0, 1))

    def test_progress_reaches_the_total(self) -> None:
        write_general(self.ba2, [("a.txt", b"1", False), ("b.txt", b"2", False)])
        seen: list = []
        ba2_bridge.extract_ba2(NO_TOOL_DIR, self.ba2, self.out, progress_cb=seen.append)
        self.assertEqual([(p.done, p.total, p.path) for p in seen], [(1, 2, "a.txt"), (2, 2, "b.txt")])


class TextureTests(Ba2Case):
    def _dds(self) -> bytes:
        self.assertEqual(ba2_bridge.extract_ba2(NO_TOOL_DIR, self.ba2, self.out), (1, []))
        data = (self.out / "Textures" / "t.dds").read_bytes()
        self.assertEqual(ba2_bridge.inspect_ba2(NO_TOOL_DIR, self.ba2)["entries"][0]["size"], len(data))
        return data

    def test_formats_open_as_real_images(self) -> None:
        red_bc1 = struct.pack("<HHI", 0xF800, 0xF800, 0) * 4
        red_bc3 = (b"\xff\xff" + b"\0" * 6 + struct.pack("<HHI", 0xF800, 0xF800, 0)) * 4
        for dxgi, pixels in ((71, red_bc1), (77, red_bc3), (28, b"\xff\0\0\xff" * 64), (87, b"\0\0\xff\xff" * 64)):
            with self.subTest(dxgi=dxgi):
                write_texture(self.ba2, "Textures\\t.dds", width=8, height=8, dxgi=dxgi, mips=[pixels])
                img = Image.open(io.BytesIO(self._dds())).convert("RGBA")
                self.assertEqual((img.size, img.getpixel((3, 3))), ((8, 8), (255, 0, 0, 255)))

    def test_mips_are_joined_and_size_is_kept(self) -> None:
        mips = [b"\x11" * 64, b"\x22" * 16, b"\x33" * 16]
        write_texture(self.ba2, "Textures\\t.dds", width=16, height=8, dxgi=98, mips=mips)
        data = self._dds()
        self.assertEqual(struct.unpack_from("<II", data, 12), (8, 16))
        self.assertEqual(struct.unpack_from("<I", data, 28)[0], 3)
        self.assertEqual(data[84:88], b"DX10")
        self.assertEqual(struct.unpack_from("<IIIII", data, 128), (98, 3, 0, 1, 0))
        self.assertEqual(data[148:], b"".join(mips))

    def test_srgb_formats_keep_their_exact_format(self) -> None:
        write_texture(self.ba2, "Textures\\t.dds", width=4, height=4, dxgi=72, mips=[b"\0" * 8])
        data = self._dds()
        self.assertEqual((data[84:88], struct.unpack_from("<I", data, 128)[0]), (b"DX10", 72))

    def test_cubemap_is_marked(self) -> None:
        write_texture(self.ba2, "Textures\\t.dds", width=4, height=4, dxgi=98, mips=[b"\0" * 96], cubemap=True)
        data = self._dds()
        self.assertEqual(struct.unpack_from("<I", data, 112)[0], 0xFE00)
        self.assertEqual(struct.unpack_from("<I", data, 136)[0], 4)


class AuditTests(Ba2Case):
    def test_clean_archive_passes_with_no_findings(self) -> None:
        write_general(self.ba2, [("Interface\\a.swf", b"abc", True), ("Sound\\fx\\a.xwm", b"abc", False)])
        self.assertEqual(
            ba2_bridge.audit_ba2(NO_TOOL_DIR, self.ba2),
            {"passed": True, "errors": 0, "warnings": 0, "info": 0, "findings": []},
        )

    def test_other_game_versions_fail(self) -> None:
        for version in (2, 3, 7, 8):
            with self.subTest(version=version):
                write_general(self.ba2, [("a.txt", b"abc", False)], version=version)
                self.assertFalse(ba2_bridge.audit_ba2(NO_TOOL_DIR, self.ba2)["passed"])
                self.assertIn("version 1", self.messages("ERROR"))

    def test_damaged_data_fails(self) -> None:
        write_general(self.ba2, [("bad.txt", b"hello" * 100, True)])
        raw = bytearray(self.ba2.read_bytes())
        raw[60:68] = b"\xff" * 8
        self.ba2.write_bytes(bytes(raw))
        self.assertIn("bad.txt", self.messages("ERROR"))

    def test_unsafe_path_fails(self) -> None:
        write_general(self.ba2, [("..\\evil.txt", b"x", False)])
        self.assertIn("evil.txt", self.messages("ERROR"))

    def test_duplicates_ignoring_case_warn(self) -> None:
        write_general(self.ba2, [("A\\x.txt", b"1", False), ("a\\X.txt", b"2", False)])
        self.assertIn("more than once", self.messages("WARN"))

    def test_compressed_sound_warns(self) -> None:
        write_general(self.ba2, [("Sound\\a.xwm", b"abc" * 50, True)])
        self.assertIn("Sound/a.xwm", self.messages("WARN"))

    def test_name_that_does_not_match_its_hash_warns(self) -> None:
        write_general(self.ba2, [("Interface\\a.swf", b"abc", False)], hash_paths={"Interface\\a.swf": "Interface\\b.swf"})
        self.assertIn("Interface/a.swf", self.messages("WARN"))

    def test_empty_and_nameless_archives_warn(self) -> None:
        write_general(self.ba2, [])
        self.assertIn("no files", self.messages("WARN"))
        write_general(self.ba2, [("a.txt", b"abc", False)], names=False)
        self.assertIn("no file names", self.messages("WARN"))

    def test_many_similar_findings_are_summarised(self) -> None:
        write_general(self.ba2, [(f"Sound\\{i}.xwm", b"abc" * 50, True) for i in range(60)])
        res = ba2_bridge.audit_ba2(NO_TOOL_DIR, self.ba2)
        self.assertLessEqual(len(res["findings"]), 21)
        self.assertIn("40 more", res["findings"][-1]["message"])


if __name__ == "__main__":
    unittest.main()
