"""Unit tests for archive extraction, config copying, conflict policies, atomic backups, and GUI safety."""

from __future__ import annotations

import ast
import json
import os
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path

from owlmanager76.archive_extract import (
    BACKUP_MANIFEST_NAME,
    BACKUP_ROOT_NAME,
    detect_xscal_status,
    inspect_mod_archive,
    install_mod_archive,
    install_mod_archive_detailed,
    relocate_misplaced_xscal_dlls,
    toggle_xscal_plugin,
)


def _make_zip(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return path


class ArchiveExtractTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="owl_arch_")
        self.root = Path(self._tmp.name)
        self.game_root = self.root / "Fallout76"
        self.data_dir = self.game_root / "Data"
        self.data_dir.mkdir(parents=True)
        self.arch_dir = self.root / "archives"
        self.arch_dir.mkdir()

    def tearDown(self) -> None:
        # Ensure read-only test files can be removed cleanly on Windows
        for p in self.root.rglob("*"):
            if p.is_file():
                try:
                    os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    pass
        self._tmp.cleanup()

    def test_nested_data_data_and_game_wrapper_collapse(self) -> None:
        zp = _make_zip(
            self.arch_dir / "NestedMod.zip",
            {
                "Fallout 76/Content/Data/Data/Foo.ba2": b"BTDXfoo",
                "Fallout 76/Content/Data/Data/Strings/SeventySix_en.strings": b"strdata",
            },
        )
        plan = inspect_mod_archive(zp, self.data_dir)
        self.assertFalse(plan.needs_choice)
        self.assertEqual(plan.variants, ["(root)"])
        self.assertTrue(any("Data/Data/" in w for w in plan.warnings))

        res = install_mod_archive_detailed(zp, self.data_dir)
        self.assertTrue((self.data_dir / "Foo.ba2").is_file())
        self.assertTrue((self.data_dir / "Strings" / "SeventySix_en.strings").is_file())
        self.assertFalse((self.data_dir / "Data").exists())
        self.assertEqual(res.installed_ba2s, ["Foo.ba2"])
        self.assertEqual(res.installed_strings, ["Strings/SeventySix_en.strings"])

    def test_wrapper_peeling_and_junk_ignored(self) -> None:
        zp = _make_zip(
            self.arch_dir / "WrappedMod.zip",
            {
                "BetterMod-1234-1-0/BetterMod.ba2": b"BTDX1",
                "BetterMod-1234-1-0/Strings/SeventySix_en.ilstrings": b"ilstr",
                "BetterMod-1234-1-0/Thumbs.db": b"junk",
                "BetterMod-1234-1-0/README.md": b"docs",
                "BetterMod-1234-1-0/changelog.txt": b"v1.0",
                "__MACOSX/._BetterMod.ba2": b"macjunk",
            },
        )
        plan = inspect_mod_archive(zp, self.data_dir)
        self.assertEqual(len(plan.entries), 2)
        self.assertEqual(plan.variants, ["(root)"])
        self.assertTrue(any("wrapper" in w.lower() for w in plan.warnings))

    def test_config_txt_in_data_extracted_while_readme_txt_skipped(self) -> None:
        cfg_dst = self.data_dir / "HUDModLoader" / "settings.txt"
        cfg_dst.parent.mkdir(parents=True)
        cfg_dst.write_text("old=1\n", encoding="utf-8")

        zp = _make_zip(
            self.arch_dir / "TxtCfgMod.zip",
            {
                "Data/HUDModLoader/settings.txt": b"new=2\n",
                "Data/README.txt": b"do not copy me",
                "Data/CHANGELOG_v2.txt": b"changes",
                "notes.txt": b"root notes",
            },
        )
        plan = inspect_mod_archive(zp, self.data_dir)
        self.assertEqual([e.target_rel for e in plan.entries], ["HUDModLoader/settings.txt"])
        self.assertTrue(plan.entries[0].is_config)
        self.assertEqual(plan.existing_config_conflicts, ["Data/HUDModLoader/settings.txt"])

        res = install_mod_archive_detailed(zp, self.data_dir, config_policy="backup_and_replace")
        self.assertEqual(cfg_dst.read_text(encoding="utf-8"), "new=2\n")
        self.assertFalse((self.data_dir / "README.txt").exists())
        self.assertIn("Data/HUDModLoader/settings.txt", res.backed_up_files)

    def test_root_ba2_strings_and_config_grouped_together(self) -> None:
        zp = _make_zip(
            self.arch_dir / "UnifiedMod.zip",
            {
                "Unified.ba2": b"BTDXuni",
                "Strings/SeventySix_en.dlstrings": b"dl",
                "unified_config.json": b'{"ok": true}',
            },
        )
        plan = inspect_mod_archive(zp, self.data_dir)
        self.assertEqual(plan.variants, ["(root)"])
        self.assertFalse(plan.needs_choice)

        res = install_mod_archive_detailed(zp, self.data_dir)
        self.assertTrue((self.data_dir / "Unified.ba2").is_file())
        self.assertTrue((self.data_dir / "Strings" / "SeventySix_en.dlstrings").is_file())
        self.assertTrue((self.data_dir / "unified_config.json").is_file())
        self.assertEqual(res.installed_configs, ["Data/unified_config.json"])

    def test_nested_subfolder_configs_preserved_under_data(self) -> None:
        zp = _make_zip(
            self.arch_dir / "SubCfg.zip",
            {
                "Data/Interface/HUD/config.json": b'{"hud": 1}',
                "HUDModLoader/settings.yaml": b"enabled: true\n",
            },
        )
        res = install_mod_archive_detailed(zp, self.data_dir)
        self.assertTrue((self.data_dir / "Interface" / "HUD" / "config.json").is_file())
        self.assertTrue((self.data_dir / "HUDModLoader" / "settings.yaml").is_file())
        self.assertEqual(
            sorted(res.installed_configs),
            ["Data/HUDModLoader/settings.yaml", "Data/Interface/HUD/config.json"],
        )

    def test_dll_and_plugin_config_route_to_game_root(self) -> None:
        zp = _make_zip(
            self.arch_dir / "PluginMod.zip",
            {
                "MyPlugin.dll": b"MZdll",
                "MyPlugin.ini": b"[Main]\nEnabled=1\n",
            },
        )
        res = install_mod_archive_detailed(zp, self.data_dir)
        self.assertTrue((self.game_root / "MyPlugin.dll").is_file())
        self.assertTrue((self.game_root / "MyPlugin.ini").is_file())
        self.assertEqual(res.installed_dlls, ["MyPlugin.dll"])
        self.assertEqual(res.installed_configs, ["MyPlugin.ini"])

    def test_protected_game_inis_skipped(self) -> None:
        zp = _make_zip(
            self.arch_dir / "BadIniMod.zip",
            {
                "Safe.ba2": b"BTDXsafe",
                "Fallout76Custom.ini": b"[Archive]\nbInvalidateOlderFiles=0",
                "Data/Project76Prefs.ini": b"[Display]\niSize W=800",
            },
        )
        plan = inspect_mod_archive(zp, self.data_dir)
        self.assertEqual([e.target_rel for e in plan.entries], ["Safe.ba2"])
        self.assertEqual(len([w for w in plan.warnings if "Skipped core game INI" in w]), 2)

    def test_multi_variant_keeps_companion_strings_and_configs(self) -> None:
        zp = _make_zip(
            self.arch_dir / "MultiVariant.zip",
            {
                "01 Standard/Data/HUD.ba2": b"std",
                "01 Standard/Data/Strings/SeventySix_en.strings": b"std_str",
                "01 Standard/Data/hud.json": b'{"v":"std"}',
                "02 Ultrawide/Data/HUD.ba2": b"uw",
                "02 Ultrawide/Data/Strings/SeventySix_en.strings": b"uw_str",
                "02 Ultrawide/Data/hud.json": b'{"v":"uw"}',
            },
        )
        plan = inspect_mod_archive(zp, self.data_dir)
        self.assertTrue(plan.needs_choice)
        self.assertEqual(plan.variants, ["01 Standard", "02 Ultrawide"])
        self.assertEqual(
            plan.recommended_rel_paths,
            {
                "01 Standard/Data/HUD.ba2",
                "01 Standard/Data/Strings/SeventySix_en.strings",
                "01 Standard/Data/hud.json",
            },
        )

    def test_config_conflict_keep_existing_and_replace(self) -> None:
        cfg_dst = self.data_dir / "MyMod" / "config.json"
        cfg_dst.parent.mkdir(parents=True)
        cfg_dst.write_text('{"user": true}', encoding="utf-8")
        zp = _make_zip(self.arch_dir / "CfgMod.zip", {"Data/MyMod/config.json": b'{"archive": true}'})

        plan = inspect_mod_archive(zp, self.data_dir)
        self.assertEqual(plan.existing_config_conflicts, ["Data/MyMod/config.json"])
        self.assertTrue(plan.needs_choice)

        # keep_existing backs up, preserves original, writes .new sidecar
        res_keep = install_mod_archive_detailed(zp, self.data_dir, config_policy="keep_existing")
        self.assertEqual(cfg_dst.read_text(encoding="utf-8"), '{"user": true}')
        self.assertEqual((cfg_dst.parent / "config.new.json").read_text(encoding="utf-8"), '{"archive": true}')
        self.assertEqual(res_keep.kept_existing_configs, ["Data/MyMod/config.json"])
        self.assertEqual(res_keep.sidecar_configs, ["Data/MyMod/config.new.json"])
        mf = json.loads((Path(res_keep.backup_dir) / BACKUP_MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual(mf["config_policy"], "keep_existing")
        self.assertEqual(mf["sidecar_configs"], ["Data/MyMod/config.new.json"])

        # backup_and_replace backs up & atomically overwrites
        res_rep = install_mod_archive_detailed(zp, self.data_dir, config_policy="backup_and_replace")
        self.assertEqual(cfg_dst.read_text(encoding="utf-8"), '{"archive": true}')
        self.assertIn("Data/MyMod/config.json", res_rep.backed_up_files)
        self.assertNotEqual(res_keep.backup_stamp, res_rep.backup_stamp)

    def test_same_second_installs_create_unique_backup_dirs(self) -> None:
        cfg_dst = self.data_dir / "ModCfg.ini"
        cfg_dst.write_text("v=1\n", encoding="utf-8")
        zp1 = _make_zip(self.arch_dir / "v2.zip", {"Data/ModCfg.ini": b"v=2\n"})
        zp2 = _make_zip(self.arch_dir / "v3.zip", {"Data/ModCfg.ini": b"v=3\n"})

        r1 = install_mod_archive_detailed(zp1, self.data_dir, config_policy="backup_and_replace")
        r2 = install_mod_archive_detailed(zp2, self.data_dir, config_policy="backup_and_replace")
        self.assertNotEqual(r1.backup_stamp, r2.backup_stamp)
        b1 = (self.game_root / BACKUP_ROOT_NAME / r1.backup_stamp / "Data" / "ModCfg.ini").read_text(encoding="utf-8")
        b2 = (self.game_root / BACKUP_ROOT_NAME / r2.backup_stamp / "Data" / "ModCfg.ini").read_text(encoding="utf-8")
        self.assertEqual(b1, "v=1\n")
        self.assertEqual(b2, "v=2\n")

    def test_direct_ba2_and_readonly_config_overwrite_backup_cleanly(self) -> None:
        existing_ba2 = self.data_dir / "TestMod.ba2"
        existing_ba2.write_bytes(b"BTDX_OLD")
        incoming_ba2 = self.arch_dir / "TestMod.ba2"
        incoming_ba2.write_bytes(b"BTDX_NEW")
        self.assertEqual(install_mod_archive(incoming_ba2, self.data_dir), ["TestMod.ba2"])
        self.assertEqual(existing_ba2.read_bytes(), b"BTDX_NEW")
        backed_ba2 = list((self.game_root / BACKUP_ROOT_NAME).rglob("TestMod.ba2"))
        self.assertEqual(len(backed_ba2), 1)
        self.assertEqual(backed_ba2[0].read_bytes(), b"BTDX_OLD")

        ro_cfg = self.data_dir / "locked.json"
        ro_cfg.write_text('{"locked": true}', encoding="utf-8")
        os.chmod(ro_cfg, stat.S_IREAD)
        zp = _make_zip(self.arch_dir / "ro.zip", {"Data/locked.json": b'{"locked": false}'})
        res = install_mod_archive_detailed(zp, self.data_dir, config_policy="backup_and_replace")
        self.assertEqual(ro_cfg.read_text(encoding="utf-8"), '{"locked": false}')
        self.assertIn("Data/locked.json", res.backed_up_files)

    def test_zip_slip_symlink_restore_ast_and_no_templates(self) -> None:
        slip_zip = self.arch_dir / "slip.zip"
        with zipfile.ZipFile(slip_zip, "w") as zf:
            zf.writestr("../escape.ba2", b"evil")
        with self.assertRaises(RuntimeError):
            inspect_mod_archive(slip_zip, self.data_dir)

        link_zip = self.arch_dir / "link.zip"
        with zipfile.ZipFile(link_zip, "w") as zf:
            zi = zipfile.ZipInfo("evil_link.ba2")
            zi.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(zi, "/etc/passwd")
        with self.assertRaises(RuntimeError):
            inspect_mod_archive(link_zip, self.data_dir)

        repo = Path(__file__).resolve().parent.parent
        self.assertFalse((repo / "owlmanager76" / "mod_templates.py").exists())
        self.assertFalse((repo / "templates").exists())
        for mod_name in ("archive_extract.py", "qt_gui.py"):
            src = (repo / "owlmanager76" / mod_name).read_text(encoding="utf-8")
            self.assertNotIn("mod_templates", src)
            self.assertNotIn("matched_template", src)

        qt_src = (repo / "owlmanager76" / "qt_gui.py").read_text(encoding="utf-8")
        tree = ast.parse(qt_src)
        fn = next(
            n for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef) and n.name == "_restore_selected_backup"
        )
        self.assertTrue(any(isinstance(stmt, ast.Try) for stmt in fn.body))

    def test_xscal_core_routes_to_game_root_even_with_data_xscal(self) -> None:
        (self.data_dir / "XSCAL" / "AddressLibrary").mkdir(parents=True)
        zp = _make_zip(
            self.arch_dir / "xScal-4183.zip",
            {
                "dxgi.dll": b"MZdxgi",
                "xscal.ini": b"[Main]\nAutoUpdate=0\n",
                "Data/XSCAL/AddressLibrary/version-1-7-15-17-steam.bin": b"ADDR",
            },
        )
        res = install_mod_archive_detailed(zp, self.data_dir)
        self.assertTrue((self.game_root / "dxgi.dll").is_file())
        self.assertTrue((self.game_root / "xscal.ini").is_file())
        self.assertTrue((self.data_dir / "XSCAL" / "AddressLibrary" / "version-1-7-15-17-steam.bin").is_file())
        self.assertEqual(res.installed_dlls, ["dxgi.dll"])
        self.assertEqual(res.installed_configs, ["xscal.ini"])

    def test_xscal_plugin_layouts_all_route_to_data_xscal_plugins(self) -> None:
        # Layout A: Data/XSCAL/Plugins/Foo.dll + .sig + .json
        z_a = _make_zip(
            self.arch_dir / "PluginA.zip",
            {
                "Data/XSCAL/Plugins/Foo.dll": b"MZfoo",
                "Data/XSCAL/Plugins/Foo.dll.sig": b"SIG",
                "Data/XSCAL/Plugins/Foo.json": b'{"on": true}',
            },
        )
        r_a = install_mod_archive_detailed(z_a, self.data_dir)
        self.assertTrue((self.data_dir / "XSCAL" / "Plugins" / "Foo.dll").is_file())
        self.assertTrue((self.data_dir / "XSCAL" / "Plugins" / "Foo.dll.sig").is_file())
        self.assertTrue((self.data_dir / "XSCAL" / "Plugins" / "Foo.json").is_file())
        self.assertEqual(r_a.installed_xscal_plugins, ["XSCAL/Plugins/Foo.dll"])

        # Layout B: XSCAL/Plugins/Bar.dll (no Data/ wrapper — must NOT be stripped!)
        z_b = _make_zip(self.arch_dir / "PluginB.zip", {"XSCAL/Plugins/Bar.dll": b"MZbar"})
        r_b = install_mod_archive_detailed(z_b, self.data_dir)
        self.assertTrue((self.data_dir / "XSCAL" / "Plugins" / "Bar.dll").is_file())
        self.assertEqual(r_b.installed_xscal_plugins, ["XSCAL/Plugins/Bar.dll"])

        # Layout C: Plugins/Baz.dll + .json (no XSCAL/ wrapper)
        z_c = _make_zip(
            self.arch_dir / "PluginC.zip",
            {
                "Plugins/Baz.dll": b"MZbaz",
                "Plugins/Baz.json": b'{"baz": 1}',
            },
        )
        r_c = install_mod_archive_detailed(z_c, self.data_dir)
        self.assertTrue((self.data_dir / "XSCAL" / "Plugins" / "Baz.dll").is_file())
        self.assertTrue((self.data_dir / "XSCAL" / "Plugins" / "Baz.json").is_file())
        self.assertEqual(r_c.installed_xscal_plugins, ["XSCAL/Plugins/Baz.dll"])

        # Layout D: Bare Qux.dll + Qux.dll.sig + Qux.ini at archive root
        z_d = _make_zip(
            self.arch_dir / "PluginD.zip",
            {
                "Qux.dll": b"MZqux",
                "Qux.dll.sig": b"SIGQ",
                "Qux.ini": b"[Qux]\nEnabled=1\n",
            },
        )
        r_d = install_mod_archive_detailed(z_d, self.data_dir)
        self.assertTrue((self.data_dir / "XSCAL" / "Plugins" / "Qux.dll").is_file())
        self.assertTrue((self.data_dir / "XSCAL" / "Plugins" / "Qux.dll.sig").is_file())
        self.assertTrue((self.data_dir / "XSCAL" / "Plugins" / "Qux.ini").is_file())
        self.assertEqual(r_d.installed_xscal_plugins, ["XSCAL/Plugins/Qux.dll"])

    def test_xscal_address_library_without_xscal_wrapper(self) -> None:
        zp = _make_zip(
            self.arch_dir / "AddrLib.zip",
            {
                "AddressLibrary/version-1-7-15-17-steam.bin": b"BIN1",
                "XSCAL/AddressLibrary/version-1-7-15-17-gamepass.bin": b"BIN2",
            },
        )
        install_mod_archive_detailed(zp, self.data_dir)
        addr_dir = self.data_dir / "XSCAL" / "AddressLibrary"
        self.assertTrue((addr_dir / "version-1-7-15-17-steam.bin").is_file())
        self.assertTrue((addr_dir / "version-1-7-15-17-gamepass.bin").is_file())

    def test_xscal_detect_toggle_and_relocate_misplaced(self) -> None:
        (self.game_root / "dxgi.dll").write_bytes(b"MZdxgi")
        (self.game_root / "xscal.ini").write_text("[Main]\n", encoding="utf-8")
        plug_dir = self.data_dir / "XSCAL" / "Plugins"
        plug_dir.mkdir(parents=True)
        (plug_dir / "SmartDoc.dll").write_bytes(b"MZdoc")
        (plug_dir / "SmartDoc.dll.sig").write_bytes(b"SIG")
        (plug_dir / "SmartDoc.json").write_text("{}", encoding="utf-8")
        addr_dir = self.data_dir / "XSCAL" / "AddressLibrary"
        addr_dir.mkdir(parents=True)
        (addr_dir / "version-test.bin").write_bytes(b"ADDR")

        # Misplaced plugin under Data/Plugins/ and Data/
        bad_dir = self.data_dir / "Plugins"
        bad_dir.mkdir(parents=True)
        (bad_dir / "LostPlugin.dll").write_bytes(b"MZlost")
        (bad_dir / "LostPlugin.dll.sig").write_bytes(b"SIGL")
        (bad_dir / "LostPlugin.json").write_text('{"x":1}', encoding="utf-8")
        (self.data_dir / "StrayPlugin.dll").write_bytes(b"MZstray")

        st = detect_xscal_status(self.data_dir)
        self.assertTrue(st.core_installed)
        self.assertEqual(st.address_library_files, ["version-test.bin"])
        self.assertEqual(len(st.plugins), 1)
        self.assertTrue(st.plugins[0].enabled)
        self.assertTrue(st.plugins[0].has_sig)
        self.assertEqual(st.plugins[0].config_files, ["SmartDoc.json"])
        self.assertEqual({p.name for p in st.misplaced_dlls}, {"LostPlugin.dll", "StrayPlugin.dll"})

        # Toggle off and back on
        dis_p = toggle_xscal_plugin(st.plugins[0].path, False)
        self.assertEqual(dis_p.name, "SmartDoc.dll.disabled")
        st2 = detect_xscal_status(self.data_dir)
        self.assertFalse(st2.plugins[0].enabled)
        en_p = toggle_xscal_plugin(dis_p, True)
        self.assertEqual(en_p.name, "SmartDoc.dll")

        # Relocate misplaced DLLs + companion sig/json
        moved = relocate_misplaced_xscal_dlls(self.data_dir)
        self.assertIn("LostPlugin.dll", moved)
        self.assertIn("LostPlugin.dll.sig", moved)
        self.assertIn("LostPlugin.json", moved)
        self.assertIn("StrayPlugin.dll", moved)
        st3 = detect_xscal_status(self.data_dir)
        self.assertEqual(st3.misplaced_dlls, [])
        self.assertEqual({p.name for p in st3.plugins}, {"LostPlugin.dll", "SmartDoc.dll", "StrayPlugin.dll"})

    def test_sibling_mod_config_dir_nested_under_data(self) -> None:
        zp = _make_zip(
            self.arch_dir / "BetterFishing.zip",
            {
                "BetterFishing.ba2": b"BTDXfish",
                "BetterFishing/config.json": b'{"auto_reel": true}',
                "BetterFishing/config/settings.json": b'{"volume": 0.5}',
            },
        )
        plan = inspect_mod_archive(zp, self.data_dir)
        self.assertEqual(plan.variants, ["(root)"])
        self.assertFalse(plan.needs_choice)

        res = install_mod_archive_detailed(zp, self.data_dir)
        self.assertTrue((self.data_dir / "BetterFishing.ba2").is_file())
        self.assertTrue((self.data_dir / "BetterFishing" / "config.json").is_file())
        self.assertTrue((self.data_dir / "BetterFishing" / "config" / "settings.json").is_file())
        self.assertFalse((self.data_dir / "config.json").exists())
        self.assertFalse((self.data_dir / "config" / "settings.json").exists())
        self.assertEqual(
            sorted(res.installed_configs),
            ["Data/BetterFishing/config.json", "Data/BetterFishing/config/settings.json"],
        )

    def test_config_only_archive_preserves_directory_nesting(self) -> None:
        zp = _make_zip(
            self.arch_dir / "MyModConfigs.zip",
            {
                "MyMod/config.json": b'{"enabled": true}',
                "MyMod/presets/default.json": b'{"preset": "clean"}',
                "MyMod/config/extra.ini": b"[Main]\nKey=1\n",
            },
        )
        plan = inspect_mod_archive(zp, self.data_dir)
        self.assertEqual(plan.variants, ["(root)"])
        self.assertFalse(plan.needs_choice)

        res = install_mod_archive_detailed(zp, self.data_dir)
        self.assertTrue((self.data_dir / "MyMod" / "config.json").is_file())
        self.assertTrue((self.data_dir / "MyMod" / "presets" / "default.json").is_file())
        self.assertTrue((self.data_dir / "MyMod" / "config" / "extra.ini").is_file())
        self.assertFalse((self.game_root / "config.json").exists())
        self.assertEqual(
            sorted(res.installed_configs),
            ["Data/MyMod/config.json", "Data/MyMod/config/extra.ini", "Data/MyMod/presets/default.json"],
        )

    def test_multi_variant_preserves_custom_config_subdir(self) -> None:
        zp = _make_zip(
            self.arch_dir / "MultiHud.zip",
            {
                "01 Standard/HUD.ba2": b"std",
                "01 Standard/MyHUD/config.json": b'{"mode":"std"}',
                "02 Ultrawide/HUD.ba2": b"uw",
                "02 Ultrawide/MyHUD/config.json": b'{"mode":"uw"}',
            },
        )
        plan = inspect_mod_archive(zp, self.data_dir)
        self.assertTrue(plan.needs_choice)
        self.assertEqual(plan.variants, ["01 Standard", "02 Ultrawide"])
        self.assertEqual(
            plan.recommended_rel_paths,
            {"01 Standard/HUD.ba2", "01 Standard/MyHUD/config.json"},
        )

        res = install_mod_archive_detailed(zp, self.data_dir)
        self.assertTrue((self.data_dir / "HUD.ba2").is_file())
        self.assertTrue((self.data_dir / "MyHUD" / "config.json").is_file())
        self.assertEqual(
            (self.data_dir / "MyHUD" / "config.json").read_text(encoding="utf-8"),
            '{"mode":"std"}',
        )
        self.assertEqual(res.installed_configs, ["Data/MyHUD/config.json"])

    def test_loose_xscal_plugin_preserves_nested_config_dir(self) -> None:
        zp = _make_zip(
            self.arch_dir / "FooXscal.zip",
            {
                "Foo.dll": b"MZfoo",
                "Foo.dll.sig": b"SIG",
                "Foo/config.toml": b"enabled = true\n",
            },
        )
        res = install_mod_archive_detailed(zp, self.data_dir)
        self.assertTrue((self.data_dir / "XSCAL" / "Plugins" / "Foo.dll").is_file())
        self.assertTrue((self.data_dir / "XSCAL" / "Plugins" / "Foo.dll.sig").is_file())
        self.assertTrue((self.data_dir / "XSCAL" / "Plugins" / "Foo" / "config.toml").is_file())
        self.assertFalse((self.data_dir / "XSCAL" / "Plugins" / "config.toml").exists())
        self.assertEqual(res.installed_configs, ["Data/XSCAL/Plugins/Foo/config.toml"])

        st = detect_xscal_status(self.data_dir)
        self.assertEqual(len(st.plugins), 1)
        self.assertEqual(st.plugins[0].config_files, ["Foo/config.toml"])

    def test_root_dll_preserves_nested_config_dir(self) -> None:
        zp = _make_zip(
            self.arch_dir / "RootPlug.zip",
            {
                "MyPlugin.dll": b"MZdll",
                "MyPlugin/settings.ini": b"[Main]\nEnabled=1\n",
            },
        )
        res = install_mod_archive_detailed(zp, self.data_dir)
        self.assertTrue((self.game_root / "MyPlugin.dll").is_file())
        self.assertTrue((self.game_root / "MyPlugin" / "settings.ini").is_file())
        self.assertFalse((self.game_root / "settings.ini").exists())
        self.assertEqual(res.installed_configs, ["MyPlugin/settings.ini"])


if __name__ == "__main__":
    unittest.main()
