"""Unit tests for the Windows System Optimizer analyzer, JSON parser, and safety invariants."""

from __future__ import annotations

import json
import unittest

from owlmanager76 import win_optimizer as wo


class BiosAnalysisTests(unittest.TestCase):
    def test_fresh_bios_is_ok(self) -> None:
        audit = wo.analyze_bios_risks("F20", "2026-10-01", "Gigabyte", "B650 AORUS", 80)
        self.assertEqual(audit.severity, "OK")
        self.assertEqual(audit.missing_items, [])
        self.assertIn("gigabyte.com", audit.support_url)

    def test_aging_2yr_bios_is_high(self) -> None:
        audit = wo.analyze_bios_risks("1.40", "2024-06-01", "MSI", "MAG B550", 900)
        self.assertEqual(audit.severity, "HIGH")
        self.assertTrue(len(audit.missing_items) >= 3)
        self.assertIn("msi.com", audit.support_url)

    def test_5yr_bios_is_critical_with_vivid_missing_list(self) -> None:
        audit = wo.analyze_bios_risks("F.05", "2021-08-10", "HP", "88E8", 1900, system_vendor="HP", system_model="Victus 16")
        self.assertEqual(audit.severity, "CRITICAL")
        joined = " ".join(audit.missing_items)
        self.assertIn("Sinkclose", joined)
        self.assertIn("fTPM", joined)
        self.assertIn("Resizable BAR", joined)
        self.assertIn("support.hp.com", audit.support_url)

    def test_unknown_vendor_builds_search_url(self) -> None:
        audit = wo.analyze_bios_risks("1.0", "2022-01-01", "CustomBoard", "Z999", 1600)
        self.assertIn("google.com/search", audit.support_url)
        self.assertIn("CustomBoard", audit.support_url)


class RamAndRebarTests(unittest.TestCase):
    def test_xmp_off_detected_when_configured_below_rated(self) -> None:
        ram = wo.analyze_ram_xmp([
            {"slot": "DIMM1", "capacityGb": 16, "speedMhz": 3200, "configuredClockMhz": 2133},
            {"slot": "DIMM2", "capacityGb": 16, "speedMhz": 3200, "configuredClockMhz": 2133},
        ])
        self.assertTrue(ram.xmp_likely_off)
        self.assertEqual(ram.severity, "HIGH")
        self.assertEqual(ram.rated_mhz, 3200)
        self.assertEqual(ram.running_mhz, 2133)
        self.assertIn("-1067 MHz", ram.headline)

    def test_xmp_on_matched_dual_channel_is_ok(self) -> None:
        ram = wo.analyze_ram_xmp([
            {"slot": "A2", "capacityGb": 16, "speedMhz": 3600, "configuredClockMhz": 3600},
            {"slot": "B2", "capacityGb": 16, "speedMhz": 3600, "configuredClockMhz": 3600},
        ])
        self.assertFalse(ram.xmp_likely_off)
        self.assertFalse(ram.single_channel_warning)
        self.assertEqual(ram.severity, "OK")

    def test_single_channel_warning(self) -> None:
        ram = wo.analyze_ram_xmp([
            {"slot": "A1", "capacityGb": 16, "speedMhz": 3200, "configuredClockMhz": 3200},
        ])
        self.assertTrue(ram.single_channel_warning)
        self.assertEqual(ram.severity, "WARN")

    def test_rebar_disabled_enabled_unknown(self) -> None:
        dis = wo.analyze_rebar({"status": "Disabled", "barMb": 256, "gpus": ["RTX 3060"]})
        self.assertEqual(dis.severity, "HIGH")
        self.assertIn("256 MB", dis.caveat)
        self.assertTrue(len(dis.fix_steps) >= 3)

        en = wo.analyze_rebar({"status": "Enabled", "barMb": 16384, "gpus": ["RTX 4070"]})
        self.assertEqual(en.severity, "OK")

        unk = wo.analyze_rebar({"status": "Unknown", "barMb": 0, "gpus": []})
        self.assertEqual(unk.severity, "INFO")


class DriversAndEnvelopeTests(unittest.TestCase):
    def test_outdated_drivers_and_pnp_errors(self) -> None:
        warnings, errors = wo.analyze_drivers_and_devices(
            [
                {"deviceName": "Intel Wi-Fi 6", "deviceClass": "Net", "provider": "Intel", "version": "22.0", "driverDate": "2021-01-01", "ageDays": 1825},
                {"deviceName": "Realtek Audio", "deviceClass": "MEDIA", "provider": "Realtek", "version": "6.0", "driverDate": "2024-05-01", "ageDays": 900},
                {"deviceName": "New GPU", "deviceClass": "Display", "provider": "NVIDIA", "version": "32.0", "driverDate": "2026-11-01", "ageDays": 50},
            ],
            [{"name": "Unknown USB Device", "pnpClass": "USB", "status": "Error", "errorCode": 43}],
        )
        self.assertEqual(len(warnings), 2)
        self.assertEqual(warnings[0].severity, "HIGH")
        self.assertEqual(warnings[0].device_name, "Intel Wi-Fi 6")
        self.assertEqual(warnings[1].severity, "WARN")
        self.assertEqual(len(errors), 1)
        self.assertIn("Code 43", errors[0].hint)

    def test_parse_envelope_rejects_bad_schema_and_errors(self) -> None:
        with self.assertRaises(wo.OptimizerSchemaError):
            wo.parse_envelope(json.dumps({"schemaVersion": "9.9.9", "ok": True}))
        with self.assertRaises(wo.OptimizerSchemaError):
            wo.parse_envelope("not json")
        with self.assertRaises(wo.OptimizerError):
            wo.parse_snapshot({"schemaVersion": "1.0.0", "ok": False, "error": "boom"})

    def test_parse_snapshot_protects_esp_and_prioritizes_findings(self) -> None:
        raw = {
            "schemaVersion": "1.0.0",
            "ok": True,
            "isAdmin": False,
            "timestampUtc": "2026-12-26T22:00:00Z",
            "data": {
                "os": {"caption": "Windows 11 Pro", "version": "10.0.22631", "buildNumber": "22631"},
                "powerPlan": {"guid": "abc", "name": "Bitsum Highest Performance", "processLassoRunning": True, "isBitsumPlan": True},
                "bios": {"biosVersion": "F.05", "releaseDate": "2021-01-01", "boardVendor": "HP", "boardModel": "Victus", "ageDays": 2000},
                "ramSticks": [{"slot": "DIMM1", "capacityGb": 16, "speedMhz": 3200, "configuredClockMhz": 2400}],
                "rebar": {"status": "Disabled", "barMb": 256, "gpus": ["RTX 3060"]},
                "thermals": {
                    "cpuName": "Ryzen 5",
                    "cpuCurrentMhz": 3000,
                    "cpuMaxMhz": 4200,
                    "cpuLoadPercent": 35,
                    "gpus": [{"name": "RTX 3060", "tempC": 91, "clockCurrentMhz": 1500, "clockMaxMhz": 1900, "powerWatts": 90.0, "throttleReasons": ["SW Thermal Slowdown"]}],
                    "cpuThrottleEvents7d": 4,
                },
                "drivers": {
                    "outdatedDrivers": [{"deviceName": "Realtek Wi-Fi", "deviceClass": "Net", "ageDays": 1850, "driverDate": "2021-11-01"}],
                    "old2YrCount": 1,
                    "old4YrCount": 1,
                    "deviceErrors": [],
                },
                "storage": {
                    "trimEnabled": False,
                    "volumes": [
                        {"driveLetter": "C", "fileSystem": "NTFS", "driveType": "Fixed", "sizeGb": 500, "freeGb": 120, "trimSafe": True, "protectedReason": ""},
                        {"driveLetter": "K", "fileSystem": "FAT32", "driveType": "Fixed", "sizeGb": 0.5, "freeGb": 0.3, "trimSafe": False, "protectedReason": "Protected: Active Windows EFI System Partition (mountvol)"},
                    ],
                },
                "reclaimEstimates": {"userTempGb": 1.5, "windowsUpdateCacheGb": 0.4, "hiberfilGb": 6.4},
                "tweaks": [],
                "pendingRollbackCnt": 2,
            },
            "auditTrace": [],
        }
        snap = wo.parse_snapshot(raw)
        self.assertEqual(snap.findings[0].severity, "CRITICAL")
        self.assertEqual(snap.findings[0].category, "BIOS")
        k_vol = next(v for v in snap.volumes if v.drive_letter == "K")
        self.assertFalse(k_vol.trim_safe)
        self.assertIn("EFI", k_vol.protected_reason)
        report = wo.format_text_report(snap)
        self.assertIn("PROTECTED", report)
        self.assertIn("K:", report)


if __name__ == "__main__":
    unittest.main()
