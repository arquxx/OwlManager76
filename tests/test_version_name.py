"""The version people read ("1.0 Beta") and the number the updater compares (10.0.0)."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

import owlmanager76
from owlmanager76 import updater

ROOT = Path(__file__).resolve().parents[1]


class VersionNameTests(unittest.TestCase):
    def test_beta_numbers_get_their_public_name(self) -> None:
        for number, name in (
            ("10.0.0", "1.0 Beta"),
            ("v10.0.0", "1.0 Beta"),
            ("10.0.1", "1.01 Beta"),
            ("10.0.2", "1.02 Beta"),
            ("10.0.10", "1.0.10 Beta"),
            ("10.1.0", "1.1.0 Beta"),
            ("10.1.1", "1.1.1 Beta"),
            ("10.2.0", "1.2.0 Beta"),
            ("10.3.0", "1.3.0 Beta"),
            ("10.4.0", "1.4.0 Beta"),
            ("10.4.2", "1.4.2 Beta"),
            ("10.4.3", "1.4.3 Beta"),
        ):
            with self.subTest(number=number):
                self.assertEqual(owlmanager76.display_version(number), name)

    def test_other_versions_are_shown_as_they_are(self) -> None:
        for number in ("4.2.0", "1.0.0", "11.0.0", "100.0.0", "10.0.0-rc1", "", "nonsense"):
            with self.subTest(number=number):
                self.assertEqual(owlmanager76.display_version(number), number)

    def test_this_version_is_newer_than_every_alpha(self) -> None:
        for old in ("3.1.0", "4.2.0", "4.10.0", "9.9.9"):
            with self.subTest(old=old):
                self.assertTrue(updater.is_newer_version(owlmanager76.__version__, old))
        self.assertTrue(updater.is_newer_version("10.0.1", "10.0.0"))
        self.assertTrue(updater.is_newer_version("10.1.0", "10.0.1"))

    def test_other_files_carry_the_same_version(self) -> None:
        number, name = owlmanager76.__version__, owlmanager76.VERSION_NAME
        for rel in ("README.md", "README.pl.md"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            with self.subTest(file=rel):
                self.assertIn(f"`{name}` (`{number}`)", text)
                self.assertEqual(set(re.findall(r"OwlManager76-(\d+\.\d+\.\d+)", text)), {number})
        setup = (ROOT / "scripts" / "owlmanager76.iss").read_text(encoding="utf-8-sig")
        self.assertIn(f'#define MyAppVersion "{number}"', setup)
        self.assertIn(f'#define MyAppVersionName "{name}"', setup)


if __name__ == "__main__":
    unittest.main()
