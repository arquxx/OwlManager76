"""Pointing the website's downloads at a new release."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import set_site_release as site

FILES = (site.PAGE, site.SCRIPT, site.POLISH, site.SITEMAP)


def _checksums(version: str) -> dict:
    artifacts = {}
    for number, (key, pattern) in enumerate(site.FILE_NAMES.items(), start=1):
        name = pattern.format(version=version)
        artifacts[key] = {
            "filename": name,
            "path": f"dist_release/{name}",
            "size_bytes": number * 10_000_000,
            "sha256": hashlib.sha256(name.encode()).hexdigest(),
        }
    return {"version": version, "artifacts": artifacts}


class SiteReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "release_checksums.json"
        self.path.write_text(json.dumps(_checksums("10.0.7")), encoding="utf-8")
        self.old = json.loads(site.RELEASE_FILE.read_text(encoding="utf-8"))
        self.texts = {rel: (ROOT / rel).read_text(encoding="utf-8") for rel in FILES}

    def test_every_link_text_and_checksum_moves_to_the_new_release(self) -> None:
        new = site.read_release(self.path, "2027-01-15")
        out = site.rewrite(self.texts, self.old, new)
        self.assertEqual(site.missing(out, new), [])
        self.assertIn("Download 1.07 Beta for Windows (19.1 MB)", out[site.PAGE])
        self.assertIn('"Pobierz 1.07 Beta na Windows (19,1 MB)"', out[site.POLISH])
        for rel in FILES:
            with self.subTest(file=rel):
                self.assertLessEqual(set(re.findall(r"OwlManager76-(\d+\.\d+\.\d+)", out[rel])), {"10.0.7"})
                for info in self.old["artifacts"].values():
                    self.assertNotIn(info["sha256"][:18], out[rel])
        self.assertEqual(set(re.findall(r"<lastmod>(.*?)<", out[site.SITEMAP])), {"2027-01-15"})
        json.loads(out[site.POLISH])
        self.assertNotEqual(*(re.search(r"app\.js\?v=\d+", texts[site.PAGE])[0] for texts in (self.texts, out)))

    def test_the_same_release_again_changes_nothing(self) -> None:
        self.assertEqual(site.rewrite(self.texts, self.old, self.old), self.texts)

    def test_a_file_that_does_not_match_its_checksum_stops_it(self) -> None:
        (self.path.parent / "OwlManager76-10.0.7-linux.run").write_bytes(b"something else")
        with self.assertRaisesRegex(ValueError, "does not match"):
            site.read_release(self.path, "2027-01-15")

    @unittest.skipUnless(shutil.which("bash") and sys.platform != "win32", "needs bash")
    def test_linux_installer_says_the_public_name(self) -> None:
        script = (ROOT / "site" / "install.sh").read_text(encoding="utf-8")
        naming = script[script.index('VERSION_NAME="$VERSION"') : script.index('echo "[OwlManager76] Found')]
        for number in ("10.0.0", "10.0.7", "10.1.0", "10.3.0", "4.2.0"):
            with self.subTest(number=number):
                run = subprocess.run(
                    ["bash", "-c", f'set -euo pipefail; VERSION="{number}"\n{naming}\nprintf %s "$VERSION_NAME"'],
                    capture_output=True, text=True, check=True,
                )
                self.assertEqual(run.stdout, site.display_version(number))


if __name__ == "__main__":
    unittest.main()
