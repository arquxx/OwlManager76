"""Unit tests for system_tools (URL hardening, sensors, RAM cleaner) and gallery."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from owlmanager76 import gallery, system_tools


class SystemToolsTests(unittest.TestCase):
    def test_safe_open_url_blocks_unsafe_schemes(self) -> None:
        with mock.patch("owlmanager76.system_tools.webbrowser.open", return_value=True) as mocked:
            self.assertTrue(system_tools.safe_open_url("https://f76.online"))
            self.assertTrue(system_tools.safe_open_url("steam://rungameid/1151340"))
            self.assertFalse(system_tools.safe_open_url("file:///etc/passwd"))
            self.assertFalse(system_tools.safe_open_url("javascript:alert(1)"))
            self.assertFalse(system_tools.safe_open_url("cmd://whoami"))
            self.assertEqual(mocked.call_count, 2)

    def test_sensor_snapshot_and_format(self) -> None:
        snap = system_tools.probe_system_sensors()
        self.assertGreaterEqual(snap.ram_total_mb, 0)
        line = system_tools.format_sensor_line(snap)
        self.assertIn("CPU", line)
        hot = system_tools.SensorSnapshot(
            timestamp="12:00:00",
            cpu_percent=50.0,
            ram_used_mb=8000,
            ram_total_mb=16000,
            ram_percent=50.0,
            gpu_temp_c=88,
            gpu_util_percent=99,
            gpu_power_w=120.0,
            warning="GPU 88°C",
        )
        self.assertIn("[WARN: GPU 88°C]", system_tools.format_sensor_line(hot))

    def test_free_ram_runs_safely(self) -> None:
        res = system_tools.free_ram()
        self.assertGreaterEqual(res.total_mb, 0)
        self.assertGreaterEqual(res.freed_mb, 0)

    def test_disk_usage_alerts_filters_threshold_and_skips_k_esp(self) -> None:
        from collections import namedtuple

        Usage = namedtuple("Usage", ["total", "used", "free"])

        def _fake_usage(root: str):
            if root.startswith("C:"):
                return Usage(1000 * 1024**3, 850 * 1024**3, 150 * 1024**3)
            if root.startswith("D:"):
                return Usage(1000 * 1024**3, 500 * 1024**3, 500 * 1024**3)
            if root.startswith("K:"):
                return Usage(1000 * 1024**3, 990 * 1024**3, 10 * 1024**3)
            raise OSError("missing")

        from types import SimpleNamespace

        fake_windll = SimpleNamespace(kernel32=SimpleNamespace(GetDriveTypeW=lambda _root: 3))
        with mock.patch("owlmanager76.system_tools.sys.platform", "win32"), mock.patch(
            "owlmanager76.system_tools.shutil.disk_usage", side_effect=_fake_usage
        ), mock.patch.object(system_tools.ctypes, "windll", fake_windll, create=True):
            alerts = system_tools.check_disk_usage_alerts(80.0)
        self.assertEqual([a.drive for a in alerts], ["C:"])
        self.assertEqual(alerts[0].used_percent, 85.0)


class GalleryTests(unittest.TestCase):
    def test_scan_skips_duplicate_thumbnail_and_builds_cached_jpg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            photos_dir = Path(tmp) / "Photos" / "12345"
            photos_dir.mkdir(parents=True)
            full_img = photos_dir / "Photo_2026.png"
            dup_thumb = photos_dir / "Photo_2026-thumbnail.png"
            Image.new("RGB", (640, 360), color=(40, 120, 90)).save(full_img)
            Image.new("RGB", (160, 90), color=(40, 120, 90)).save(dup_thumb)
            os.utime(full_img, (1700000000, 1700000000))

            found = gallery.scan_gallery_photos([photos_dir])
            self.assertEqual([p.name for p in found], ["Photo_2026.png"])

            cache = Path(tmp) / "cache"
            t1 = gallery.get_or_create_thumbnail(found[0], cache, max_size=(160, 90))
            self.assertTrue(t1.is_file())
            self.assertEqual(t1.suffix, ".jpg")
            t2 = gallery.get_or_create_thumbnail(found[0], cache, max_size=(160, 90))
            self.assertEqual(t1, t2)


if __name__ == "__main__":
    unittest.main()
