"""Tests for fraud flags, mod-manager hiding, presets indicator, thumbnail cache, and instance import."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from owlmanager76 import nexus_api, thumb_cache
from owlmanager76.mod_state import build_instance_import_plan, is_exported_instance_dir

_PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00\x02"
    b"\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)


class NexusFlagsAndFiltersTests(unittest.TestCase):
    def test_text_chat_by_liyalai_is_flagged_and_not_featured(self) -> None:
        self.assertTrue(nexus_api.flag_reason_for(151))
        self.assertTrue(nexus_api.flag_reason_for(9999, "Text Chat", "Liyalai"))
        self.assertEqual(nexus_api.flag_reason_for(4183, "xScal", "DCHoaxer"), "")
        self.assertNotIn(151, [m.mod_id for m in nexus_api.get_featured_mods()])

    def test_mod_managers_detected_except_owlmanager76(self) -> None:
        self.assertTrue(nexus_api.is_mod_manager_mod(546, "Fallout 76 Quick Configuration"))
        self.assertTrue(nexus_api.is_mod_manager_mod(9999, "Some Fallout Mod Manager"))
        self.assertTrue(nexus_api.is_mod_manager_mod(2090, "FO76 Plugin for MO2"))
        self.assertFalse(nexus_api.is_mod_manager_mod(9999, "OwlManager76"))
        self.assertFalse(nexus_api.is_mod_manager_mod(3231, "BetterFishing"))

    def test_presets_supported_heuristic(self) -> None:
        self.assertTrue(nexus_api.presets_supported(949, "Optimized Textures", ""))
        self.assertTrue(nexus_api.presets_supported(9999, "Clean HUD", "Includes 3 presets and variants"))
        self.assertFalse(nexus_api.presets_supported(9999, "Simple Fix", "Fixes one mesh typo."))

    def test_browse_mods_hides_managers_by_default_and_flags_fraud(self) -> None:
        fake_payload = {
            "mods": {
                "totalCount": 2,
                "facetsData": {},
                "nodes": [
                    {
                        "modId": 546,
                        "name": "Fallout 76 Quick Configuration - Mod Manager",
                        "author": "FelisDiligens",
                        "version": "1.0",
                        "downloads": 1000,
                        "endorsements": 500,
                        "fileSize": 100,
                        "createdAt": "2020-01-01T00:00:00Z",
                        "updatedAt": "2026-12-01T00:00:00Z",
                        "adultContent": False,
                        "summary": "A mod manager.",
                        "thumbnailUrl": "https://staticdelivery.nexusmods.com/mods/2590/images/546.png",
                        "modCategory": {"name": "Tools and Utilities"},
                    },
                    {
                        "modId": 151,
                        "name": "Text Chat (Now with Clans)",
                        "author": "Liyalai",
                        "version": "6.15.2",
                        "downloads": 150000,
                        "endorsements": 3500,
                        "fileSize": 6000,
                        "createdAt": "2018-12-07T00:00:00Z",
                        "updatedAt": "2026-12-23T00:00:00Z",
                        "adultContent": False,
                        "summary": "Text chat overlay.",
                        "thumbnailUrl": "https://staticdelivery.nexusmods.com/mods/2590/images/151.png",
                        "modCategory": {"name": "User Interface"},
                    },
                ],
            }
        }
        with mock.patch.object(nexus_api, "_request_graphql", return_value=fake_payload):
            hidden = nexus_api.browse_mods(hide_obsolete=False)
            self.assertEqual([m.mod_id for m in hidden.items], [151])
            self.assertTrue(hidden.items[0].flagged_reason)
            self.assertTrue(hidden.items[0].thumbnail_url.startswith("https://"))

            shown = nexus_api.browse_mods(hide_obsolete=False, hide_mod_managers=False)
            self.assertEqual([m.mod_id for m in shown.items], [546, 151])


class ThumbCacheTests(unittest.TestCase):
    def test_url_allowlist_and_magic_sniffing(self) -> None:
        self.assertTrue(thumb_cache.is_allowed_thumb_url("https://staticdelivery.nexusmods.com/a.png"))
        self.assertFalse(thumb_cache.is_allowed_thumb_url("http://staticdelivery.nexusmods.com/a.png"))
        self.assertFalse(thumb_cache.is_allowed_thumb_url("https://evil.example/a.png"))
        self.assertEqual(thumb_cache.sniff_image_ext(_PNG_1X1), "png")
        self.assertEqual(thumb_cache.sniff_image_ext(b"RIFF\x00\x00\x00\x00WEBP"), "webp")
        self.assertEqual(thumb_cache.sniff_image_ext(b"not an image"), "")

    def test_fetch_cache_and_prune(self) -> None:
        with tempfile.TemporaryDirectory(prefix="owl_thumb_") as tmp:
            base = Path(tmp)
            fake_resp = mock.Mock(body=_PNG_1X1)
            with mock.patch.object(thumb_cache.net, "request", return_value=fake_resp) as req:
                url = "https://staticdelivery.nexusmods.com/mods/2590/images/3231.png"
                p1 = thumb_cache.fetch_thumb(3231, url, cache_dir=base)
                p2 = thumb_cache.fetch_thumb(3231, url, cache_dir=base)
                self.assertEqual(p1, p2)
                self.assertEqual(req.call_count, 1)
                self.assertTrue(p1 is not None and p1.is_file())
            self.assertEqual(thumb_cache.prune_thumb_cache(max_files=0, cache_dir=base), 1)


class InstanceImportPlanTests(unittest.TestCase):
    def test_import_plan_translates_ini_and_skips_protected_files(self) -> None:
        with tempfile.TemporaryDirectory(prefix="owl_imp_") as tmp:
            root = Path(tmp)
            inst = root / "exported"
            (inst / "inis").mkdir(parents=True)
            (inst / "Data" / "XSCAL" / "Plugins").mkdir(parents=True)
            (inst / "game_root").mkdir(parents=True)
            (inst / "instance_manifest.json").write_text(
                json.dumps({"load_order": ["ModA.ba2"], "xscal_plugins": {"Foo.dll": True}}),
                encoding="utf-8",
            )
            (inst / "inis" / "Fallout76Custom.ini").write_text("[Archive]\nsResourceIndexFileList=ModA.ba2\n", encoding="utf-8")
            (inst / "inis" / "Fallout76Prefs.ini").write_text("[Display]\niSize W=1920\n", encoding="utf-8")
            (inst / "Data" / "ModA.ba2").write_bytes(b"BTDX1")
            (inst / "Data" / "XSCAL" / "Plugins" / "Foo.dll").write_bytes(b"MZ1")
            (inst / "game_root" / "dxgi.dll").write_bytes(b"MZ2")
            (inst / "game_root" / "Fallout76.exe").write_bytes(b"NOPE")

            tgt_data = root / "Game" / "Data"
            tgt_data.mkdir(parents=True)
            tgt_ini = root / "Docs" / "Project76Custom.ini"

            self.assertTrue(is_exported_instance_dir(inst))
            plan = build_instance_import_plan(inst, tgt_data, tgt_ini)
            dst_names = {c.dst.name for c in plan.items}
            self.assertIn("Project76Custom.ini", dst_names)
            self.assertIn("Project76Prefs.ini", dst_names)
            self.assertIn("ModA.ba2", dst_names)
            self.assertIn("Foo.dll", dst_names)
            self.assertIn("dxgi.dll", dst_names)
            self.assertNotIn("Fallout76.exe", dst_names)


if __name__ == "__main__":
    unittest.main()
