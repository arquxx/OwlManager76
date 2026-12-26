"""Tests for OwlManager76 D3D11 Crash Guard backend bridge, parsers, WatchStream, and PyQt6 UI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

from owlmanager76 import crash_guard as cg
from owlmanager76 import crash_guard_ui as cgu
from owlmanager76 import qt_gui, win_elevate
from owlmanager76.config import AppConfig
from owlmanager76.win_elevate import ElevationCancelled

ROOT = Path(__file__).resolve().parent.parent


def _sample_scan_payload(*, is_admin: bool = False, dir_found: bool = True, version_skew: bool = True) -> dict:
    return {
        "schemaVersion": "1.0.0",
        "toolVersion": "2.0.0",
        "action": "Scan",
        "timestamp": "2026-12-26T12:00:00.000+01:00",
        "isAdmin": is_admin,
        "ok": True,
        "error": None,
        "data": {
            "LastScanIso": "2026-12-26T12:00:00+01:00",
            "ProcessName": "Fallout76.exe",
            "GameDir": r"F:\Games\Fallout76" if dir_found else "",
            "IsAdmin": is_admin,
            "Overlays": [
                {
                    "Name": "RivaTuner Statistics Server (RTSS)",
                    "ProcessName": "RTSS",
                    "PIDs": "1234",
                    "Risk": "HIGH",
                    "HookNote": "Hooks D3D11 Present",
                    "Path": r"C:\RTSS\RTSS.exe",
                    "IsService": False,
                    "Protected": False,
                },
                {
                    "Name": "Steam Client (Overlay Injector)",
                    "ProcessName": "steam",
                    "PIDs": "4321",
                    "Risk": "MEDIUM",
                    "HookNote": "Protected launcher",
                    "Path": r"C:\Steam\steam.exe",
                    "IsService": False,
                    "Protected": True,
                },
            ],
            "RegHooks": {
                "AppInitX64Active": False,
                "AppInitX64Dlls": "",
                "AppInitX86Active": False,
                "AppInitX86Dlls": "",
                "GameBarEnabled": True,
                "GameDvrEnabled": False,
                "WerLocalDumpsOn": False,
                "WerDumpFolder": "",
            },
            "DirAudit": {
                "DirectoryFound": dir_found,
                "DirectoryPath": r"F:\Games\Fallout76" if dir_found else "",
                "ProxyDlls": [
                    {
                        "FileName": "dxgi.dll",
                        "FullPath": r"F:\Games\Fallout76\dxgi.dll",
                        "SizeKB": 412.5,
                        "Bitness": "x64",
                        "IsXScalOwner": True,
                        "Category": "xScal Core Loader Proxy",
                        "Risk": "LOW",
                        "VersionInfo": "xScal Core",
                    },
                    {
                        "FileName": "d3d11.dll",
                        "FullPath": r"F:\Games\Fallout76\d3d11.dll",
                        "SizeKB": 2048.0,
                        "Bitness": "x64",
                        "IsXScalOwner": False,
                        "Category": "Competing D3D11/DXGI Proxy",
                        "Risk": "HIGH",
                        "VersionInfo": "ReShade64",
                    },
                ],
                "PluginDir": r"F:\Games\Fallout76\xScal\Plugins",
                "PluginFiles": [
                    {
                        "Name": "BadPlugin.dll",
                        "BaseName": "BadPlugin",
                        "Bitness": "x86",
                        "SizeKB": 64.0,
                        "LastWriteTime": "2026-12-25 10:00:00",
                        "FullName": r"F:\Games\Fallout76\xScal\Plugins\BadPlugin.dll",
                    },
                    {
                        "Name": "GoodPlugin.dll",
                        "BaseName": "GoodPlugin",
                        "Bitness": "x64",
                        "SizeKB": 128.0,
                        "LastWriteTime": "2026-12-25 11:00:00",
                        "FullName": r"F:\Games\Fallout76\xScal\Plugins\GoodPlugin.dll",
                    },
                ],
                "QuarantinedItems": [],
                "XScalLogPath": r"F:\Games\Fallout76\xscal.log",
                "XScalLogLastWrite": "2026-12-26T11:55:00+01:00",
                "XScalVersion": "0.6.44",
                "AddrLibVersion": "0.6.42" if version_skew else "0.6.44",
                "RuntimeVersion": "1.7.28.16",
                "Platform": "Steam",
                "D3D11InterceptCount": 3,
                "ChainedPluginHook": True,
                "VersionSkew": version_skew,
                "D3D11HookBoundary": True,
                "LastLogLines": [
                    "xScal initialized",
                    "D3D11CreateDeviceAndSwapChain hook: device created (S_OK)",
                ],
                "LoadedPlugins": ["BadPlugin", "GoodPlugin"],
                "PriorityEnabled": True,
                "AffinityChanged": "0xFFFF -> 0x0FFF",
                "XScalIniPath": r"F:\Games\Fallout76\xscal.ini",
            },
            "Events": {
                "AppCrashes": [
                    {
                        "TimeCreatedIso": "2026-12-26 11:50:00",
                        "AppName": "Fallout76.exe",
                        "AppVersion": "1.7.28.16",
                        "ModuleName": "BadPlugin.dll",
                        "ModuleVersion": "1.0.0.0",
                        "ExceptionCode": "0xc0000005",
                        "ExceptionName": "STATUS_ACCESS_VIOLATION",
                        "ExceptionMeaning": "Invalid memory read/write/execute",
                        "FaultOffset": "0x001234",
                        "AppPath": r"F:\Games\Fallout76\Fallout76.exe",
                        "ModulePath": r"F:\Games\Fallout76\xScal\Plugins\BadPlugin.dll",
                    }
                ],
                "WerReports": [{"TimeCreatedIso": "2026-12-26 11:50:01", "BucketId": "123", "EventName": "APPCRASH", "Summary": "ok"}],
                "GpuTdrs": [{"TimeCreatedIso": "2026-12-26 11:45:00", "Message": "Display driver nvlddmkm stopped"}],
                "CrashDumps": [
                    {
                        "Name": "Fallout76.exe.1234.dmp",
                        "FullPath": r"C:\Temp\CrashDumps\Fallout76.exe.1234.dmp",
                        "SizeMB": 12.5,
                        "LastWriteTime": "2026-12-26 11:50:02",
                    }
                ],
            },
            "LiveModules": {
                "IsRunning": False,
                "ProcessId": 0,
                "AccessDenied": False,
                "TotalModules": 0,
                "SuspiciousMods": [],
            },
            "Verdict": {
                "Severity": "CRITICAL",
                "Headline": "PLUGIN / HOST ABI FAULT INSIDE BadPlugin.dll",
                "Mechanism": "BadPlugin.dll crashed during D3D11 init.",
                "StaleLogWarning": "xscal.log timestamp differs by 5.0 min.",
                "LatestCrash": None,
                "FaultingPluginName": "BadPlugin.dll",
                "PluginCrashSuspected": True,
                "Evidence": ["Event ID 1000: BadPlugin.dll @ 0x001234"],
                "Actions": ["Quarantine BadPlugin.dll"],
                "RecommendedActions": [
                    {
                        "ActionId": "KillOverlays",
                        "Label": "Force-Disable Active Overlays",
                        "Reason": "Eliminates competing hooks.",
                        "RequiresAdmin": True,
                        "Params": {"DisableServices": True, "DisableRegHooks": True},
                    },
                    {
                        "ActionId": "QuarantinePlugins",
                        "Label": "Quarantine BadPlugin.dll",
                        "Reason": "Isolates faulting plugin.",
                        "RequiresAdmin": False,
                        "Params": {"PluginMode": "FaultingOnly", "TargetPlugin": "BadPlugin.dll"},
                    },
                ],
            },
            "RollbackState": {
                "QuarantinedCount": 1,
                "ServicesCount": 1,
                "RegistryCount": 0,
                "HasXScalIniBak": True,
                "Services": [{"Name": "NahimicService", "OriginalStartType": "Automatic", "WasRunning": True}],
                "Registry": [],
            },
        },
        "auditTrace": [
            {"Time": "12:00:00.100", "Level": "INFO", "Component": "Scan", "Message": "Completed scan."},
            {"Time": "12:00:00.120", "Level": "WARN", "Component": "PECheck", "Message": "BadPlugin.dll is x86."},
        ],
    }


class CrashGuardBridgeTests(unittest.TestCase):
    def test_script_bundled_and_included_in_release_builds(self) -> None:
        script = cg.resolve_script_path()
        self.assertTrue(script.is_file())
        self.assertEqual(script.name, "OwlManager76.D3D11CrashGuard.ps1")
        # Independent of CWD
        old_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                os.chdir(tmp)
                self.assertEqual(cg.resolve_script_path(), script)
            finally:
                os.chdir(old_cwd)

        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import build_release  # type: ignore
        finally:
            sys.path.remove(str(ROOT / "scripts"))
        self.assertTrue(build_release.include_file("assets/tools/OwlManager76.D3D11CrashGuard.ps1"))

    def test_find_powershell_prefers_pwsh_and_falls_back(self) -> None:
        with mock.patch.object(cg.shutil, "which", side_effect=lambda n: r"C:\pwsh.exe" if n == "pwsh" else r"C:\powershell.exe"):
            self.assertEqual(cg.find_powershell(), Path(r"C:\pwsh.exe"))
        with mock.patch.object(cg.shutil, "which", side_effect=lambda n: r"C:\powershell.exe" if n == "powershell.exe" else None):
            self.assertEqual(cg.find_powershell(), Path(r"C:\powershell.exe"))

    def test_game_root_and_edition_exe(self) -> None:
        self.assertEqual(cg.game_root_from_data_dir(r"F:\Steam\Fallout76\Data"), str(Path(r"F:\Steam\Fallout76")))
        self.assertEqual(cg.game_root_from_data_dir(r"F:\Steam\Fallout76"), str(Path(r"F:\Steam\Fallout76")))
        self.assertEqual(cg.game_root_from_data_dir(""), "")
        self.assertEqual(cg.process_name_for_edition("steam"), "Fallout76.exe")
        self.assertEqual(cg.process_name_for_edition("gamepass"), "Project76_GamePass.exe")

    def test_build_command_and_recommendation_mapping(self) -> None:
        cmd = cg.build_command(
            Path("pwsh.exe"),
            Path("script.ps1"),
            "KillOverlays",
            game_path=r"F:\Fallout76",
            process_name="Fallout76.exe",
            rollback_state_path=Path(r"C:\AppData\rollback.json"),
            disable_services=True,
            disable_reg_hooks=True,
            dry_run=True,
        )
        self.assertEqual(cmd[:8], ["pwsh.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", "script.ps1", "-Action"])
        for flag in ("-Json", "-GamePath", "-RollbackStatePath", "-DisableServices", "-DisableRegHooks", "-DryRun"):
            self.assertIn(flag, cmd)

        rec = cg.RecommendedAction(
            action_id="QuarantinePlugins",
            label="Quarantine",
            reason="Crash",
            params={"PluginMode": "BisectHalf", "TargetPlugin": "Foo.dll"},
        )
        req = cg.action_request_from_recommendation(rec)
        self.assertEqual((req.action_id, req.plugin_mode, req.target_plugin), ("QuarantinePlugins", "BisectHalf", "Foo.dll"))

        with self.assertRaises(cg.CrashGuardError):
            cg.action_request_from_recommendation(cg.RecommendedAction(action_id="BogusAction"))

        tui_cmd = cg.build_command(Path("pwsh.exe"), Path("script.ps1"), "TUI", json_mode=False)
        self.assertNotIn("-NonInteractive", tui_cmd)
        self.assertNotIn("-Json", tui_cmd)

    def test_parse_envelope_scan_and_single_item_coercion(self) -> None:
        payload = _sample_scan_payload()
        # Simulate PowerShell 5.1 unrolling a 1-element array into a bare object
        payload["data"]["Overlays"] = payload["data"]["Overlays"][0]
        raw = "\ufeffwarning banner line\n" + json.dumps(payload)
        env = cg.parse_envelope(raw)
        self.assertTrue(env.ok)
        self.assertEqual(env.schema_version, "1.0.0")
        snap = cg.parse_scan_snapshot(env.data)
        self.assertEqual(len(snap.overlays), 1)
        self.assertEqual(snap.overlays[0].process_name, "RTSS")
        self.assertTrue(snap.dir_audit.version_skew)
        self.assertEqual(snap.rollback_state.total_pending, 3)
        self.assertTrue(snap.rollback_state.requires_admin_for_restore)
        self.assertEqual(len(snap.verdict.recommended_actions), 2)

    def test_parse_envelope_rejects_bad_schema_and_empty(self) -> None:
        with self.assertRaises(cg.CrashGuardSchemaError):
            cg.parse_envelope("")
        with self.assertRaises(cg.CrashGuardSchemaError):
            cg.parse_envelope(json.dumps({"schemaVersion": "9.9.9", "ok": True}))
        with self.assertRaises(cg.CrashGuardSchemaError):
            cg.parse_envelope("not json at all")

    def test_service_surfaces_error_and_audit_trace_and_handles_timeout(self) -> None:
        err_payload = {
            "schemaVersion": "1.0.0",
            "toolVersion": "2.0.0",
            "action": "Scan",
            "timestamp": "2026-12-26T12:00:00+01:00",
            "isAdmin": False,
            "ok": False,
            "error": "Access denied reading log",
            "data": None,
            "auditTrace": [{"Time": "12:00:00.000", "Level": "ERROR", "Component": "Main", "Message": "boom"}],
        }
        svc = cg.CrashGuardService(
            script_path=Path("fake.ps1"),
            ps_exe=Path("pwsh.exe"),
            rollback_state_path=Path("rb.json"),
        )
        fake_proc = mock.Mock()
        fake_proc.poll.return_value = 1
        fake_proc.returncode = 1
        fake_proc.stdout.read.return_value = json.dumps(err_payload)
        fake_proc.stderr.read.return_value = "noisy stderr warning"
        with mock.patch.object(cg.subprocess, "Popen", return_value=fake_proc):
            with self.assertRaisesRegex(cg.CrashGuardError, "Access denied") as ctx:
                svc.scan(game_data_dir=r"F:\Fallout76\Data")
        self.assertEqual(len(ctx.exception.audit_trace), 1)

        # Cancel event kills child cleanly
        cancel = threading.Event()
        cancel.set()
        stuck = mock.Mock()
        stuck.poll.return_value = None
        stuck.stdout.read.return_value = ""
        stuck.stderr.read.return_value = ""
        with mock.patch.object(cg.subprocess, "Popen", return_value=stuck), mock.patch.object(cg, "_terminate_proc") as term:
            with self.assertRaises(cg.CrashGuardTimeoutError):
                svc.scan(cancel=cancel)
            term.assert_called_once_with(stuck)

    def test_elevated_action_uses_json_output_path_and_propagates_cancel(self) -> None:
        svc = cg.CrashGuardService(
            script_path=Path("fake.ps1"),
            ps_exe=Path("pwsh.exe"),
            rollback_state_path=Path("rb.json"),
        )
        req = cg.ActionRequest("EnableWerDumps", label="Enable WER")
        ok_env = {
            "schemaVersion": "1.0.0",
            "toolVersion": "2.0.0",
            "action": "EnableWerDumps",
            "timestamp": "2026-12-26T12:00:00+01:00",
            "isAdmin": True,
            "ok": True,
            "error": None,
            "data": {"DryRun": False, "Messages": ["[ENABLED] WER LocalDumps"], "Changes": [{"Kind": "EnableWerDumps", "Target": "Fallout76.exe", "Status": "Applied"}]},
            "auditTrace": [],
        }

        def _fake_elev(_exe, args, *, show=False, timeout=120.0):
            idx = args.index("-JsonOutputPath")
            Path(args[idx + 1]).write_text(json.dumps(ok_env), encoding="utf-8")
            return 0

        with mock.patch.object(win_elevate, "run_elevated", side_effect=_fake_elev) as run_el:
            res = svc.run_action(req, elevate=True)
        self.assertTrue(res.is_admin)
        self.assertEqual(res.messages, ("[ENABLED] WER LocalDumps",))
        run_el.assert_called_once()

        with mock.patch.object(win_elevate, "run_elevated", side_effect=ElevationCancelled("No")):
            with self.assertRaises(ElevationCancelled):
                svc.run_action(req, elevate=True)

    def test_parse_all_watch_event_types_and_stop(self) -> None:
        self.assertIsNone(cg.parse_ndjson_line("   "))
        for et in sorted(cg.WATCH_EVENT_TYPES):
            line = json.dumps({"schemaVersion": "1.0.0", "type": et, "timestamp": "2026-12-26T12:00:00", "data": {"ok": True}})
            ev = cg.parse_ndjson_line(line)
            self.assertIsNotNone(ev)
            assert ev is not None
            self.assertEqual(ev.event_type, et)
        with self.assertRaises(cg.CrashGuardSchemaError):
            cg.parse_ndjson_line(json.dumps({"schemaVersion": "2.0.0", "type": "heartbeat"}))

        # Verify session.stop() terminates the child process
        events: list[cg.WatchEvent] = []
        done = threading.Event()
        fake = mock.Mock()
        fake.pid = 9999
        fake.poll.return_value = None
        fake.stdout = [
            json.dumps({"schemaVersion": "1.0.0", "type": "watch_started", "timestamp": "t", "data": {}}) + "\n",
        ]
        fake.stderr = []
        session = cg.CrashWatchSession(fake, on_event=events.append, on_finished=done.set)
        self.assertTrue(done.wait(timeout=3.0))
        self.assertEqual([e.event_type for e in events], ["watch_started"])
        session.stop()


class NowRunner:
    def start(self, fn, on_ok, on_err, on_progress=None) -> None:
        try:
            result = fn(lambda *_args: None) if on_progress else fn()
        except Exception as exc:
            on_err(exc)
        else:
            on_ok(result)


class CrashGuardUiTests(unittest.TestCase):
    on_windows = True

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.data = self.base / "Data"
        self.data.mkdir()
        self.custom = self.base / "Fallout76Custom.ini"
        self.custom.write_text("[Display]\nfDefaultWorldFOV=95\n", encoding="utf-8")
        self.cfg = AppConfig(
            ini_path=str(self.custom),
            game_data_dir=str(self.data),
            auto_check_updates=False,
            update_consent_asked=True,
            ui_mode="easy",
        )
        self.snap = cg.parse_scan_snapshot(_sample_scan_payload()["data"])
        self.trace = (cg.AuditTraceEntry("12:00:00.1", "INFO", "Scan", "Done"),)
        self.service = mock.Mock(spec=cg.CrashGuardService)
        self.service.scan.return_value = (self.snap, self.trace)
        self.service.run_action.return_value = cg.ActionResult(
            action="KillOverlays",
            dry_run=True,
            is_admin=False,
            messages=("[DRY-RUN] Would kill RTSS",),
            changes=(cg.PlannedChange("DisableService", "NahimicService", requires_admin=True),),
        )
        patch_win = mock.patch.object(cgu, "_ON_WINDOWS", self.on_windows)
        patch_win.start()
        self.addCleanup(patch_win.stop)
        patch_info = mock.patch.object(QMessageBox, "information", mock.Mock())
        patch_info.start()
        self.addCleanup(patch_info.stop)
        self.win = self._make_window()
        self.page = self.win.crash_guard_page
        self.page.service = self.service

    def _make_window(self) -> qt_gui.OwlManager76Window:
        with (
            mock.patch.object(qt_gui, "load_config", return_value=self.cfg),
            mock.patch.object(qt_gui, "save_config"),
            mock.patch.object(qt_gui.OwlManager76Window, "_run_browse"),
        ):
            win = qt_gui.OwlManager76Window(self.app)
        win.runner = NowRunner()
        self.addCleanup(self._discard, win)
        return win

    def _discard(self, win: qt_gui.OwlManager76Window) -> None:
        win.close()
        win.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_opens_and_renders_full_snapshot_in_both_modes(self) -> None:
        for mode in ("easy", "advanced"):
            with mock.patch.object(qt_gui, "save_config"), mock.patch.object(self.win, "_run_browse"):
                self.win._apply_ui_mode(mode)
            self.assertFalse(self.win._nav_btns["crash_guard"][0].isHidden())
            self.win._select_view("crash_guard")
        self.assertEqual(self.page.lbl_severity.text(), "CRITICAL")
        self.assertIn("BadPlugin.dll", self.page.lbl_verdict_headline.text())
        self.assertFalse(self.page.lbl_stale_log.isHidden())
        self.assertEqual(self.page.tbl_overlays.rowCount(), 2)
        self.assertEqual(self.page.tbl_proxies.rowCount(), 2)
        self.assertEqual(self.page.tbl_plugins.rowCount(), 2)
        self.assertEqual(self.page.tbl_events.rowCount(), 1)
        self.assertEqual(self.page.tbl_dumps.rowCount(), 1)
        self.assertIn("3", self.page.btn_restore_all.text())
        self.assertTrue(self.page.btn_restore_all.isEnabled())
        self.assertEqual(self.page.rec_actions_layout.count(), 3)  # 2 buttons + stretch

    def test_missing_game_dir_shows_prompt(self) -> None:
        missing_snap = cg.parse_scan_snapshot(_sample_scan_payload(dir_found=False)["data"])
        self.service.scan.return_value = (missing_snap, self.trace)
        self.page.refresh()
        self.assertFalse(self.page.missing_path_card.isHidden())

    def test_preview_first_admin_flow_and_xscal_refresh(self) -> None:
        self.page.refresh()
        real_res = cg.ActionResult(
            action="KillOverlays",
            dry_run=False,
            is_admin=True,
            messages=("[SERVICE DISABLED] NahimicService",),
            changes=(),
        )
        self.service.run_action.side_effect = [self.service.run_action.return_value, real_res]

        def _elevate_dialog(dlg: cgu._ActionConfirmDialog) -> int:
            dlg.choice = "elevate"
            return QDialog.DialogCode.Accepted

        with (
            mock.patch.object(cgu._ActionConfirmDialog, "exec", new=_elevate_dialog),
            mock.patch.object(self.win, "_refresh_xscal_panel") as xscal_sync,
        ):
            self.page._preview_and_apply(cg.ActionRequest("KillOverlays", disable_services=True, label="Kill Overlays"))
        self.assertEqual(self.service.run_action.call_count, 2)
        self.assertTrue(self.service.run_action.call_args_list[0].kwargs["dry_run"])
        self.assertTrue(self.service.run_action.call_args_list[1].kwargs["elevate"])
        xscal_sync.assert_called_once()

    def test_crash_captured_modal_and_shutdown_stops_watch(self) -> None:
        fake_session = mock.Mock(running=True)
        self.service.start_watch.return_value = fake_session
        self.page.ensure_watch_started()
        self.assertFalse(self.page.watch_strip.isHidden())

        ev = cg.WatchEvent(
            schema_version="1.0.0",
            event_type="crash_captured",
            timestamp="2026-12-26T12:01:00",
            data={
                "crash": {
                    "ModuleName": "BadPlugin.dll",
                    "FaultOffset": "0x1234",
                    "ExceptionCode": "0xc0000005",
                    "ExceptionName": "STATUS_ACCESS_VIOLATION",
                },
                "verdict": _sample_scan_payload()["data"]["Verdict"],
            },
        )
        with mock.patch.object(cgu._CrashAlertDialog, "exec", return_value=QDialog.DialogCode.Accepted) as alert:
            self.page._on_watch_event(ev)
        alert.assert_called_once()
        fake_session.stop.assert_called()

        # Re-start and confirm win.close() terminates active watch session
        fake_session2 = mock.Mock(running=True)
        self.service.start_watch.return_value = fake_session2
        self.page.ensure_watch_started()
        self.win.close()
        fake_session2.stop.assert_called_once()

    def test_amd_overlay_task_parsing_and_ui_controls(self) -> None:
        raw = _sample_scan_payload()
        raw["data"]["Overlays"].append(
            {
                "Name": "AMD Auto-Respawn Task (StartCN)",
                "ProcessName": "StartCN",
                "PIDs": "Task",
                "Risk": "HIGH",
                "HookNote": "Scheduled logon task that respawns AMD Adrenalin.",
                "Path": r"Task:\StartCN",
                "IsService": False,
                "IsTask": True,
                "Protected": False,
            }
        )
        raw["data"]["RegHooks"].update(
            {
                "AmdStartCnTaskEnabled": True,
                "AmdStartDvrTaskEnabled": True,
                "AmdDvrRegActive": True,
                "HybridAmdNvidiaDetected": True,
            }
        )
        raw["data"]["RollbackState"]["ScheduledTasksCount"] = 2
        raw["data"]["RollbackState"]["ScheduledTasks"] = [
            {"TaskName": "StartCN", "TaskPath": "\\", "OriginalState": "Ready"},
            {"TaskName": "StartDVR", "TaskPath": "\\", "OriginalState": "Ready"},
        ]
        raw["data"]["RollbackState"]["Registry"] = [
            {
                "Path": r"HKCU:\Software\AMD\CN",
                "Name": "CN_Hide_Toast_Notification",
                "OriginalValue": "false",
                "ValueType": "String",
                "Label": "AMD Adrenalin Toast Suppression (HKCU)",
            }
        ]
        snap = cg.parse_scan_snapshot(raw["data"])
        self.assertTrue(snap.overlays[-1].is_task)
        self.assertTrue(snap.reg_hooks.amd_start_cn_task_enabled)
        self.assertTrue(snap.reg_hooks.amd_start_dvr_task_enabled)
        self.assertTrue(snap.reg_hooks.amd_dvr_reg_active)
        self.assertTrue(snap.reg_hooks.hybrid_amd_nvidia_detected)
        self.assertEqual(snap.rollback_state.scheduled_tasks_count, 2)
        self.assertEqual(snap.rollback_state.total_pending, 5)
        self.assertTrue(snap.rollback_state.requires_admin_for_restore)
        self.assertEqual(snap.rollback_state.registry[0].original_value, "false")
        self.assertEqual(snap.rollback_state.registry[0].value_type, "String")

        cmd = cg.build_command(
            Path("pwsh"),
            Path("script.ps1"),
            "KillOverlays",
            disable_services=True,
            disable_reg_hooks=True,
            disable_scheduled_tasks=True,
        )
        self.assertIn("-DisableScheduledTasks", cmd)
        cmd_amd = cg.build_command(Path("pwsh"), Path("script.ps1"), "SuppressAmdOverlay", dry_run=True)
        self.assertIn("SuppressAmdOverlay", cmd_amd)
        self.assertIn("-DryRun", cmd_amd)

        req = cg.action_request_from_recommendation(
            cg.RecommendedAction(
                action_id="KillOverlays",
                label="Kill",
                params={"DisableScheduledTasks": True},
            )
        )
        self.assertTrue(req.disable_scheduled_tasks)
        req_amd = cg.action_request_from_recommendation(
            cg.RecommendedAction(action_id="SuppressAmdOverlay", label="Suppress AMD")
        )
        self.assertEqual(req_amd.action_id, "SuppressAmdOverlay")

        self.service.scan.return_value = (snap, self.trace)
        self.page.refresh()
        self.assertIn("StartCN", self.page.lbl_reg_hooks.text())
        self.assertIn("Hybrid AMD", self.page.lbl_reg_hooks.text())
        self.assertTrue(hasattr(self.page, "chk_disable_tasks"))
        self.assertTrue(hasattr(self.page, "btn_suppress_amd"))


class CrashGuardLinuxUiTests(CrashGuardUiTests):
    on_windows = False

    def test_opens_and_renders_full_snapshot_in_both_modes(self) -> None:
        self.win._select_view("crash_guard")
        self.service.scan.assert_not_called()
        self.assertFalse(hasattr(self.page, "tbl_overlays"))

    def test_missing_game_dir_shows_prompt(self) -> None:
        self.assertFalse(hasattr(self.page, "missing_path_card"))

    def test_preview_first_admin_flow_and_xscal_refresh(self) -> None:
        self.page._preview_and_apply(cg.ActionRequest("KillOverlays"))
        self.service.run_action.assert_not_called()

    def test_crash_captured_modal_and_shutdown_stops_watch(self) -> None:
        self.page.ensure_watch_started()
        self.service.start_watch.assert_not_called()

    def test_amd_overlay_task_parsing_and_ui_controls(self) -> None:
        self.assertFalse(hasattr(self.page, "chk_disable_tasks"))
        self.assertFalse(hasattr(self.page, "btn_suppress_amd"))


if __name__ == "__main__":
    unittest.main()
