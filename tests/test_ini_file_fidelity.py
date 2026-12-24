"""Saving an INI or config file must not change text the user did not touch."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from owlmanager76 import text_encoding
from owlmanager76.archive_extract import decode_text_preview
from owlmanager76.diff_editor import save_merged_file
from owlmanager76.ini_manager import apply_ini_overrides, parse_ini_document, read_archive_list, write_archive_list


class IniFileFidelityTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ini = Path(tmp.name) / "Fallout76Custom.ini"

    def _save_unrelated_change(self, raw: bytes) -> bytes:
        self.ini.write_bytes(raw)
        apply_ini_overrides(self.ini, {"Display": {"iPresentInterval": "0"}}, make_backup=False)
        return self.ini.read_bytes()

    def test_polish_windows_encoding_survives_a_save(self) -> None:
        raw = "[Archive]\r\nsResourceIndexFileList=Świecące żółwie.ba2\r\n[Display]\r\niPresentInterval=1\r\n".encode("cp1250")
        self.assertEqual(self._save_unrelated_change(raw), raw.replace(b"Interval=1", b"Interval=0"))

    def test_polish_windows_encoding_is_read_as_polish_letters(self) -> None:
        self.ini.write_bytes("[Archive]\r\nsResourceIndexFileList=Świecące.ba2\r\n".encode("cp1250"))
        with mock.patch.object(text_encoding, "_system_codepage", return_value="cp1250"):
            self.assertEqual(read_archive_list(self.ini), ["Świecące.ba2"])

    def test_every_byte_survives_a_save(self) -> None:
        odd = bytes(b for b in range(0x80, 0x100))
        raw = b"[Display]\r\niPresentInterval=1\r\n; " + odd + b"\r\n[General]\r\nsName=" + odd + b"x\r\n"
        self.assertEqual(self._save_unrelated_change(raw), raw.replace(b"Interval=1", b"Interval=0"))

    def test_utf8_file_stays_utf8(self) -> None:
        raw = "[General]\r\nsName=Żółw\r\n[Display]\r\niPresentInterval=1\r\n".encode("utf-8")
        self.assertEqual(self._save_unrelated_change(raw), raw.replace(b"Interval=1", b"Interval=0"))

    def test_line_endings_stay_as_they_were(self) -> None:
        for nl in (b"\r\n", b"\n"):
            with self.subTest(newline=nl):
                raw = b"[Display]" + nl + b"iPresentInterval=1" + nl
                self.assertEqual(self._save_unrelated_change(raw), raw.replace(b"=1", b"=0"))

    def test_letter_missing_from_the_old_encoding_is_not_lost(self) -> None:
        self.ini.write_bytes("[General]\r\nsName=Świt\r\n".encode("cp1250"))
        with mock.patch.object(text_encoding, "_system_codepage", return_value="cp1250"):
            apply_ini_overrides(self.ini, {"General": {"sOther": "日本"}}, make_backup=False)
        self.assertEqual(self.ini.read_bytes().decode("utf-8"), "[General]\r\nsName=Świt\r\nsOther=日本\r\n")

    def test_mod_names_with_comment_characters_stay_in_the_load_order(self) -> None:
        for names in (
            ["Glow#2.ba2", "Third.ba2"],
            ["Glow #2.ba2", "Third.ba2"],
            ["Glow;2.ba2", "Third.ba2"],
            ["#1 Glow.ba2", "Third.ba2"],
            ["First.ba2", "#1 Glow.ba2"],
        ):
            with self.subTest(names=names):
                raw = f"[Archive]\r\nsResourceIndexFileList={','.join(names)}\r\n[Display]\r\niPresentInterval=1\r\n".encode()
                self.assertEqual(self._save_unrelated_change(raw), raw.replace(b"Interval=1", b"Interval=0"))
                self.assertEqual(read_archive_list(self.ini), names)
                write_archive_list(self.ini, [*names, "New.ba2"], make_backup=False)
                self.assertEqual(read_archive_list(self.ini), [*names, "New.ba2"])

    def test_comment_after_the_load_order_is_still_a_comment(self) -> None:
        for tail in (" ; my mods", " # my mods", " ; was Old.ba2"):
            with self.subTest(tail=tail):
                doc = parse_ini_document(f"[Archive]\r\nsResourceIndexFileList=A.ba2,B.ba2{tail}\r\n")
                self.assertEqual(doc.get_list("Archive", "sResourceIndexFileList"), ["A.ba2", "B.ba2"])
                self.assertIn(tail.strip(), doc.render())

    def test_hash_inside_a_value_is_not_a_comment(self) -> None:
        text = "[General]\r\nsName=abc#1\r\nbFlag=1;note\r\niCount=2 # two\r\n"
        doc = parse_ini_document(text)
        self.assertEqual(doc.get("General", "sName"), "abc#1")
        self.assertEqual(doc.get("General", "bFlag"), "1")
        self.assertEqual(doc.get("General", "iCount"), "2")
        self.assertEqual(doc.render(), text)

    def test_merge_editor_keeps_the_encoding(self) -> None:
        raw = "[General]\r\nsName=Żółw\r\n".encode("cp1250")
        self.ini.write_bytes(raw)
        save_merged_file(self.ini, decode_text_preview(raw) + "sNew=1\r\n", make_backup=False)
        self.assertEqual(self.ini.read_bytes(), raw + b"sNew=1\r\n")


if __name__ == "__main__":
    unittest.main()
