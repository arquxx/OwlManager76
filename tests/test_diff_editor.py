"""Tests for writable side-by-side Qt6 diff & merge editor and single-member archive extraction."""

from __future__ import annotations

import os
import tempfile
import unittest
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from owlmanager76.archive_extract import decode_text_preview, extract_archive_member_bytes
from owlmanager76.diff_editor import (
    FileDiffMergeDialog,
    apply_hunk_right_to_left,
    compute_diff_hunks,
    save_merged_file,
)


class DiffEditorCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="owl_diff_")
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_compute_hunks_and_apply_right_to_left(self) -> None:
        left = "alpha\nbeta\ngamma\n"
        right = "alpha\nBETA_NEW\ngamma\ndelta\n"
        hunks, added, removed = compute_diff_hunks(left, right)
        self.assertEqual(len(hunks), 2)
        self.assertEqual((added, removed), (2, 1))

        step1 = apply_hunk_right_to_left(left, right, hunks[0])
        self.assertEqual(step1, "alpha\nBETA_NEW\ngamma\n")
        hunks2, _, _ = compute_diff_hunks(step1, right)
        step2 = apply_hunk_right_to_left(step1, right, hunks2[0])
        self.assertEqual(step2, right)

    def test_save_merged_file_backs_up_inside_and_outside_game_root(self) -> None:
        game_root = self.root / "Fallout76"
        cfg = game_root / "Data" / "MyMod" / "config.json"
        cfg.parent.mkdir(parents=True)
        cfg.write_text('{"v": 1}\n', encoding="utf-8")

        bak_dir = save_merged_file(cfg, '{"v": 2}\n', game_root=game_root, make_backup=True)
        self.assertIsNotNone(bak_dir)
        self.assertEqual(cfg.read_text(encoding="utf-8"), '{"v": 2}\n')
        self.assertTrue(list((game_root / "_OwlManager76_Backups").rglob("config.json")))

        ext_file = self.root / "external.ini"
        ext_file.write_text("a=1\n", encoding="utf-8")
        bak_file = save_merged_file(ext_file, "a=2\n", game_root=game_root, make_backup=True)
        self.assertIsNotNone(bak_file)
        self.assertTrue(str(bak_file).endswith(".bak"))
        self.assertEqual(ext_file.read_text(encoding="utf-8"), "a=2\n")

    def test_extract_archive_member_and_binary_guard(self) -> None:
        zp = self.root / "mod.zip"
        with zipfile.ZipFile(zp, "w") as zf:
            zf.writestr("Data/MyMod/cfg.json", b'{"ok": true}')
            zf.writestr("Data/MyMod/bin.dat", b"\x00\x01\x02\x03")
        raw = extract_archive_member_bytes(zp, "Data/MyMod/cfg.json")
        self.assertEqual(decode_text_preview(raw), '{"ok": true}')
        with self.assertRaises(ValueError):
            decode_text_preview(extract_archive_member_bytes(zp, "Data/MyMod/bin.dat"))
        with self.assertRaises(FileNotFoundError):
            extract_archive_member_bytes(zp, "Data/Nope.json")


class DiffEditorUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="owl_diff_ui_")
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_dialog_writable_hunk_merge_json_format_and_sidecar_cleanup(self) -> None:
        left_p = self.root / "settings.json"
        right_p = self.root / "settings.new.json"
        left_p.write_text('{"a": 1, "keep": true}\n', encoding="utf-8")
        right_p.write_text('{"a": 2, "keep": true}\n', encoding="utf-8")

        dlg = FileDiffMergeDialog(
            left_path=left_p,
            right_path=right_p,
            left_text=left_p.read_text(encoding="utf-8"),
            right_text=right_p.read_text(encoding="utf-8"),
            remove_right_option=True,
        )
        try:
            self.assertFalse(dlg.left_edit.isReadOnly())
            self.assertFalse(dlg.right_edit.isReadOnly())
            self.assertIn("Diff 1/1", dlg.lbl_diff_stats.text())

            # Copy hunk from right to left, then make a custom manual edit
            dlg._copy_active_hunk_to_left()
            self.assertIn("Identical", dlg.lbl_diff_stats.text())
            dlg.left_edit.setPlainText('{"a":2,"keep":true,"custom":42}')
            dlg._format_json_left()
            self.assertIn('\n  "custom": 42\n', dlg.left_edit.toPlainText())

            # Accept & save writes target, creates backup, and deletes .new sidecar
            dlg._accept_and_save()
            self.assertEqual(dlg.result(), FileDiffMergeDialog.DialogCode.Accepted)
            self.assertIn('"custom": 42', left_p.read_text(encoding="utf-8"))
            self.assertTrue(list(self.root.glob("settings.json.*.bak")))
            self.assertFalse(right_p.exists())
            self.assertTrue(dlg.removed_right)
        finally:
            dlg.close()


if __name__ == "__main__":
    unittest.main()
