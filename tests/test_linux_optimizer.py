"""Unit tests for owlmanager76.linux_optimizer multi-distro engine."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from owlmanager76 import linux_optimizer as lo


class DistroDetectionTests(unittest.TestCase):
    def test_detect_major_distros(self) -> None:
        cases = [
            ('ID=cachyos\nID_LIKE=arch\nPRETTY_NAME="CachyOS Linux"\n', False, False, "cachyos", False, "pacman"),
            ('ID=arch\nPRETTY_NAME="Arch Linux"\n', False, False, "arch", False, "pacman"),
            ('ID=bazzite\nID_LIKE=fedora\nVARIANT_ID=kinoite\n', True, False, "bazzite", True, "ujust / flatpak / rpm-ostree"),
            ('ID=fedora\nVARIANT_ID=kinoite\nPRETTY_NAME="Fedora Linux 42 (Kinoite)"\n', True, False, "fedora_atomic", True, "flatpak / rpm-ostree"),
            ('ID=steamos\nPRETTY_NAME="SteamOS"\n', False, True, "steamos", True, "flatpak (read-only rootfs)"),
            ('ID=nobara\nID_LIKE=fedora\n', False, False, "nobara", False, "dnf"),
            ('ID=fedora\nPRETTY_NAME="Fedora Linux 42"\n', False, False, "fedora", False, "dnf"),
            ('ID=ubuntu\nID_LIKE=debian\n', False, False, "ubuntu", False, "apt"),
            ('ID=pop\nID_LIKE="ubuntu debian"\n', False, False, "pop", False, "apt"),
            ('ID=linuxmint\nID_LIKE=ubuntu\n', False, False, "linuxmint", False, "apt"),
            ('ID=debian\nPRETTY_NAME="Debian GNU/Linux 13"\n', False, False, "debian", False, "apt"),
            ('ID=opensuse-tumbleweed\nID_LIKE="opensuse suse"\n', False, False, "opensuse", False, "zypper"),
            ('ID=mystery\nPRETTY_NAME="Custom OS"\n', False, False, "generic", False, "distro package manager / flatpak"),
        ]
        for os_rel, is_ostree, is_steamos, want_id, want_imm, want_pm in cases:
            with self.subTest(want_id=want_id):
                prof = lo.detect_distro(os_rel, is_ostree=is_ostree, is_steamos=is_steamos)
                self.assertEqual(prof.id, want_id)
                self.assertEqual(prof.is_immutable, want_imm)
                self.assertEqual(prof.package_manager, want_pm)

    def test_missing_packages_never_use_dnf_on_bazzite_or_steamos(self) -> None:
        for did in ("bazzite", "steamos"):
            distro = lo.DISTRO_PROFILES[did]
            pkgs = [
                lo.PackageStatus("gamescope", "Gamescope", "gamescope", False, "", "", distro.recommended_packages["gamescope"], "", ""),
                lo.PackageStatus("protontricks", "Protontricks", "protontricks", False, "", "", distro.recommended_packages["protontricks"], "", ""),
            ]
            cmd = lo.build_missing_packages_command(distro, pkgs)
            self.assertNotIn("dnf install", cmd)
            self.assertNotIn("apt install", cmd)
            self.assertIn("flatpak", cmd)

        cachy = lo.DISTRO_PROFILES["cachyos"]
        pkgs = [
            lo.PackageStatus("gamescope", "Gamescope", "gamescope", False, "", "", cachy.recommended_packages["gamescope"], "", ""),
            lo.PackageStatus("gamemode", "GameMode", "gamemoderun", False, "", "", cachy.recommended_packages["gamemode"], "", ""),
        ]
        cmd = lo.build_missing_packages_command(cachy, pkgs)
        self.assertTrue(cmd.startswith("sudo pacman -S --needed "))
        self.assertIn("gamescope", cmd)
        self.assertIn("lib32-gamemode", cmd)


class KernelAndSysctlTests(unittest.TestCase):
    def test_kernel_helpers_and_cmdline(self) -> None:
        self.assertEqual(lo.parse_kernel_version("6.14.2-cachyos1"), (6, 14))
        self.assertEqual(lo.classify_kernel_variant("6.14.2-cachyos1"), "cachyos")
        self.assertEqual(lo.classify_kernel_variant("6.12.10-lts"), "lts")
        self.assertEqual(lo.classify_kernel_variant("6.11.0-valve11-neptune"), "steamos")
        tokens = lo.parse_cmdline("quiet splash amd_pstate=active zswap.enabled=0 mitigations=off")
        self.assertIsNone(tokens["quiet"])
        self.assertEqual(tokens["amd_pstate"], "active")
        self.assertEqual(tokens["mitigations"], "off")

    def test_analyze_kernel_params_flags_issues(self) -> None:
        tokens = lo.parse_cmdline("quiet mitigations=off")
        checks = lo.analyze_kernel_params(tokens, cpu_vendor="amd", gpu_vendors=["NVIDIA"], session_type="wayland", zram_active=True)
        by_param = {c.param: c for c in checks}
        self.assertEqual(by_param["zswap.enabled=0"].status, "WARN")
        self.assertEqual(by_param["nvidia-drm.modeset=1"].status, "WARN")
        self.assertEqual(by_param["mitigations=off"].status, "HIGH")
        self.assertEqual(by_param["nowatchdog"].status, "INFO")

    def test_sysctl_dropin_adapts_to_zram(self) -> None:
        snap_zram = lo.LinuxSnapshot(is_linux=True, distro=lo.DISTRO_PROFILES["arch"], zram_active=True)
        content, apply_cmd, revert_cmd = lo.generate_sysctl_dropin(snap_zram)
        self.assertIn("vm.swappiness = 150", content)
        self.assertIn("vm.page-cluster = 0", content)
        self.assertIn("vm.max_map_count = 2147483642", content)
        self.assertIn("# kernel.split_lock_mitigate = 0", content)
        self.assertIn(lo.SYSCTL_DROPIN_PATH, apply_cmd)
        self.assertIn("sudo rm -f", revert_cmd)

        snap_nozram = lo.LinuxSnapshot(is_linux=True, distro=lo.DISTRO_PROFILES["ubuntu"], zram_active=False)
        content2, _, _ = lo.generate_sysctl_dropin(snap_nozram)
        self.assertIn("vm.swappiness = 10", content2)
        self.assertIn("# vm.page-cluster = 0", content2)


class ProtonAndLaunchOptionsTests(unittest.TestCase):
    def test_discover_and_recommend_proton(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Steam"
            lib2 = Path(tmp) / "Storage" / "SteamLibrary"
            (root / "steamapps").mkdir(parents=True)
            (root / "steamapps" / "libraryfolders.vdf").write_text(
                f'"libraryfolders" {{ "1" {{ "path" "{lib2.as_posix()}" }} }}',
                encoding="utf-8",
            )
            (root / "compatibilitytools.d" / "GE-Proton10-4").mkdir(parents=True)
            (root / "compatibilitytools.d" / "proton-cachyos-9.0").mkdir(parents=True)
            (lib2 / "steamapps" / "common" / "Proton - Experimental").mkdir(parents=True)
            (lib2 / "steamapps" / "common" / "Proton 8.0").mkdir(parents=True)

            installs = lo.discover_proton_installations([root])
            names = [p.name for p in installs]
            self.assertIn("Proton - Experimental", names)
            self.assertIn("GE-Proton10-4", names)
            self.assertIn("proton-cachyos-9.0", names)
            self.assertEqual(installs[0].kind, "experimental")
            self.assertTrue(installs[0].is_recommended)

            rec = lo.recommend_proton_version(installs, "cachyos", has_ntsync=True)
            self.assertEqual(rec.severity, "OK")
            self.assertIn("PROTON_USE_NTSYNC=1", rec.rationale)

        old_only = [lo.ProtonInstall("Proton 8.0", "official", "/p/8", (8, 0))]
        rec_old = lo.recommend_proton_version(old_only, "ubuntu", has_ntsync=False)
        self.assertEqual(rec_old.severity, "WARN")
        self.assertEqual(rec_old.recommended_target, "Proton Experimental")

    def test_gamescope_deduplicates_mangohud(self) -> None:
        opts = lo.build_steam_launch_options(lo.LAUNCH_PRESETS["gamescope_vrr"])
        self.assertIn("gamescope", opts)
        self.assertIn("--mangoapp", opts)
        self.assertIn("--adaptive-sync", opts)
        self.assertIn("--force-grab-cursor", opts)
        self.assertNotIn(" mangohud ", f" {opts} ")
        self.assertIn("PROTON_USE_NTSYNC=1", opts)
        self.assertIn("DXVK_FRAME_RATE=120", opts)
        self.assertTrue(opts.endswith("%command%"))

        hybrid = lo.build_steam_launch_options(lo.LAUNCH_PRESETS["hybrid_nvidia"])
        self.assertIn("__NV_PRIME_RENDER_OFFLOAD=1", hybrid)
        self.assertIn("mangohud", hybrid)
        self.assertNotIn("gamescope", hybrid)

        amd_h = lo.build_steam_launch_options(lo.LAUNCH_PRESETS["hybrid_amd"])
        self.assertIn("DRI_PRIME=1", amd_h)

    def test_write_steam_launch_wrapper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = lo.write_steam_launch_wrapper(lo.LAUNCH_PRESETS["cachyos_gaming"], dest=Path(tmp) / "f76-launch")
            text = out.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("#!/usr/bin/env bash\n"))
            self.assertIn("--mangoapp", text)
            self.assertIn("game-performance", text)
            self.assertIn('"$@"', text)
            self.assertNotIn("%command%", text.splitlines()[-1])


class RecommendationsAndReportTests(unittest.TestCase):
    def test_recommendations_detect_conflicts_and_io_schedulers(self) -> None:
        snap = lo.LinuxSnapshot(
            is_linux=True,
            distro=lo.DISTRO_PROFILES["fedora"],
            kernel_release="6.14.1-300.fc42.x86_64",
            kernel_supports_scx=True,
            zram_active=False,
            disk_swap_active=True,
            active_power_daemons=["power-profiles-daemon", "tlp"],
            io_schedulers=[("nvme0n1", "mq-deadline", False), ("sda", "none", True)],
            packages=[
                lo.PackageStatus("gamescope", "Gamescope", "gamescope", False, "", "", "gamescope", "", ""),
            ],
            sysctls=[lo.SysctlCheck("vm.max_map_count", "65530", "2147483642", "WARN", "SAFE", "test")],
            proton_recommendation=lo.recommend_proton_version([], "fedora", False),
        )
        recs = lo.build_linux_recommendations(snap)
        ids = [r.id for r in recs]
        self.assertEqual(recs[0].severity, "HIGH")
        self.assertIn("power_daemon_conflict", ids)
        self.assertIn("zram_missing", ids)
        self.assertIn("iosched_nvme0n1", ids)
        self.assertIn("iosched_sda", ids)
        self.assertIn("sched_ext", ids)

        snap.recommendations = recs
        report = lo.format_linux_report(snap)
        self.assertIn("Fedora Linux", report)
        self.assertIn("Multiple competing power daemons active", report)

    def test_preview_probe_works_cross_platform(self) -> None:
        snap = lo.probe_linux_system(distro_override="bazzite")
        self.assertEqual(snap.distro.id, "bazzite")
        self.assertTrue(snap.distro.is_immutable)
        self.assertGreater(len(snap.recommendations), 0)

    def test_oserror_resilience_in_probes_and_report(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Steam"
            (root / "compatibilitytools.d").mkdir(parents=True)
            entry = root / "compatibilitytools.d" / "GE-Proton-broken"
            entry.mkdir()
            with mock.patch.object(Path, "is_dir", side_effect=OSError("ELOOP")):
                self.assertEqual(lo.discover_proton_installations([root]), [])
                self.assertEqual(lo._probe_gpu_vendors(), [])
                self.assertEqual(lo._probe_vulkan_icds(), [])
                self.assertEqual(lo._detect_io_schedulers(), [])
            with mock.patch.object(Path, "is_file", side_effect=PermissionError("denied")):
                pkgs = lo._probe_packages(lo.DISTRO_PROFILES["arch"])
                self.assertEqual(len(pkgs), len(lo._PACKAGE_SPECS))

        snap = lo.LinuxSnapshot(
            is_linux=True,
            distro=lo.DISTRO_PROFILES["arch"],
            recommendations=[
                lo.LinuxRecommendation("empty", "Test", "INFO", "SAFE", "No apply", "a", "b", "r", "", "v", "rv")
            ],
        )
        report = lo.format_linux_report(snap)
        self.assertIn("No apply", report)

    def test_ui_guards_and_html_escaping(self) -> None:
        import os
        from types import SimpleNamespace
        from unittest import mock

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication, QMessageBox
        from owlmanager76.linux_optimizer_ui import LinuxOptimizerPage

        _app = QApplication.instance() or QApplication([])
        fake_win = SimpleNamespace(
            cfg=SimpleNamespace(game_data_dir="", ini_path="", game_edition="steam"),
            _page_body=None,
            _quitting=False,
            pal=None,
            _set_status=lambda *_a, **_kw: None,
            _game_closed=lambda: True,
            _note_tweaks_applied=lambda: None,
            _refresh_ini_tweaks=lambda: None,
            _run_bg=lambda *_a, **_kw: None,
        )

        def _fake_header(lay, *_a):
            fake_win._page_body = lay
            return (None, None)

        fake_win._section_header = _fake_header
        page = LinuxOptimizerPage(fake_win)
        try:
            with mock.patch.object(QMessageBox, "warning") as m_warn, mock.patch.object(QMessageBox, "information") as m_info:
                page._write_dxvk()
                page._apply_linux_qol()
                page._copy_proton_path()
                self.assertEqual(m_warn.call_count, 2)
                self.assertEqual(m_info.call_count, 1)

            fake_win.cfg.ini_path = "C:\\nonexistent\\Fallout76Custom.ini"
            with mock.patch("owlmanager76.linux_optimizer_ui.apply_ini_overrides", side_effect=OSError("locked")), mock.patch.object(
                QMessageBox, "critical"
            ) as m_crit:
                page._apply_linux_qol()
                m_crit.assert_called_once()

            page.dxvk_lat.setCurrentText("bad")
            page._refresh_dxvk()
            self.assertIn("d3d11.maxFrameLatency = 1", page.dxvk_view.toPlainText())

            snap = lo.LinuxSnapshot(
                is_linux=True,
                distro=lo.DISTRO_PROFILES["arch"],
                pretty_name="<script>alert(1)</script>",
                recommendations=[
                    lo.LinuxRecommendation("r1", "<Cat>", "WARN", "SAFE", "<b>T</b>", "a", "<R>", "why", "echo ok", "v", "rv")
                ],
                proton_recommendation=lo.ProtonRecommendation("", "<P>", "WARN", "<b>Head</b>", "why"),
            )
            page._apply_snapshot(snap)
            self.assertIn("&lt;script&gt;", page.lbl_distro_summary.text())
            self.assertIn("&lt;b&gt;Head&lt;/b&gt;", page.lbl_proton_head.text())
        finally:
            page.close()


if __name__ == "__main__":
    unittest.main()
