"""Tests for startup auto-update consent prompt and persistent update reminder banner."""

from __future__ import annotations

import ast
import builtins
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QMessageBox

from owlmanager76 import config as cfg_mod
from owlmanager76.config import AppConfig
from owlmanager76.i18n import set_language
from owlmanager76.qt_gui import OwlManager76Window
from owlmanager76.qt_theme import build_qss
from owlmanager76.updater import UpdateCheckResult, UpdateManifest


class UpdateConsentAndReminderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp = tempfile.TemporaryDirectory()
        cls.tmp_path = Path(cls.tmp.name)
        cls.custom_ini = cls.tmp_path / "Fallout76Custom.ini"
        cls.custom_ini.write_text("[Display]\nfDefaultWorldFOV=95\n", encoding="utf-8")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def _make_window(
        self,
        *,
        auto_check: bool = False,
        consent_asked: bool = False,
        setup_asked: bool = True,
        admin_asked: bool = True,
        ui_mode: str = "advanced",
    ) -> OwlManager76Window:
        cfg = AppConfig(
            ini_path=str(self.custom_ini),
            auto_check_updates=auto_check,
            update_consent_asked=consent_asked,
            system_setup_prompt_asked=setup_asked,
            admin_prompt_asked=admin_asked,
            ui_mode=ui_mode,
        )
        with mock.patch("owlmanager76.qt_gui.load_config", return_value=cfg), mock.patch(
            "owlmanager76.qt_gui.save_config"
        ), mock.patch.object(OwlManager76Window, "_run_browse"):
            return OwlManager76Window(self.app)

    def test_defaults_opt_in_and_persist_round_trip(self) -> None:
        cfg = AppConfig()
        self.assertFalse(cfg.auto_check_updates)
        self.assertFalse(cfg.update_consent_asked)
        self.assertFalse(cfg.always_run_as_admin)
        self.assertFalse(cfg.admin_prompt_asked)

        cfg_file = self.tmp_path / "cfg_roundtrip.json"
        legacy_file = self.tmp_path / "legacy_missing.json"
        cfg.auto_check_updates = True
        cfg.update_consent_asked = True
        cfg.always_run_as_admin = True
        cfg.admin_prompt_asked = True
        with mock.patch.object(cfg_mod, "CONFIG_PATH", cfg_file), mock.patch.object(
            cfg_mod, "LEGACY_CONFIG_PATH", legacy_file
        ):
            cfg_mod.save_config(cfg)
            loaded = cfg_mod.load_config()
        self.assertTrue(loaded.auto_check_updates)
        self.assertTrue(loaded.update_consent_asked)
        self.assertTrue(loaded.always_run_as_admin)
        self.assertTrue(loaded.admin_prompt_asked)

    def test_always_admin_prompt_flows_and_relaunch_args(self) -> None:
        from owlmanager76 import system_tools

        if sys.platform == "win32":
            win = self._make_window(consent_asked=True, setup_asked=True, admin_asked=False)
            try:
                with mock.patch.object(win, "isVisible", return_value=True), mock.patch.object(
                    QMessageBox, "question", return_value=QMessageBox.StandardButton.No
                ), mock.patch("owlmanager76.qt_gui.save_config") as m_save, mock.patch(
                    "owlmanager76.qt_gui.relaunch_as_admin"
                ) as m_rel:
                    win._maybe_prompt_always_admin()
                self.assertTrue(win.cfg.admin_prompt_asked)
                self.assertFalse(win.cfg.always_run_as_admin)
                self.assertFalse(win.chk_always_admin.isChecked())
                m_save.assert_called_once_with(win.cfg)
                m_rel.assert_not_called()

                win.cfg.admin_prompt_asked = False
                with mock.patch.object(win, "isVisible", return_value=True), mock.patch.object(
                    QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
                ), mock.patch("owlmanager76.qt_gui.is_process_elevated", return_value=False), mock.patch(
                    "owlmanager76.qt_gui.save_config"
                ), mock.patch("owlmanager76.qt_gui.relaunch_as_admin", return_value=True) as m_rel, mock.patch.object(
                    win, "_quit_app"
                ) as m_quit:
                    win._maybe_prompt_always_admin()
                self.assertTrue(win.cfg.admin_prompt_asked)
                self.assertTrue(win.cfg.always_run_as_admin)
                self.assertTrue(win.chk_always_admin.isChecked())
                m_rel.assert_called_once_with(extra_args=["--no-elevate"])
                m_quit.assert_called_once()

                # Already asked: no dialog
                with mock.patch.object(win, "isVisible", return_value=True), mock.patch.object(
                    QMessageBox, "question"
                ) as m_q:
                    win._maybe_prompt_always_admin()
                m_q.assert_not_called()
            finally:
                win.close()

            seen: list[str] = []

            def _fake_shell(_hwnd, _verb, _exe, params, _cwd, _show):
                seen.append(params)
                return 5  # SE_ERR_ACCESSDENIED (user cancelled UAC)

            with mock.patch.object(system_tools.ctypes.windll.shell32, "ShellExecuteW", side_effect=_fake_shell), mock.patch(
                "owlmanager76.system_tools.subprocess.Popen"
            ) as m_popen:
                ok = system_tools.relaunch_as_admin(extra_args=["--no-elevate"])
            self.assertFalse(ok)
            self.assertIn("--no-elevate", seen[0])
            m_popen.assert_not_called()

    def test_tray_autostart_checkbox_toggles_and_syncs(self) -> None:
        win = self._make_window(consent_asked=True, setup_asked=True, admin_asked=True)
        try:
            act = getattr(win, "_tray_autostart_act", None)
            if act is None:
                self.skipTest("System tray unavailable in this environment.")
            self.assertTrue(act.isCheckable())
            with mock.patch("owlmanager76.qt_gui.set_autostart") as m_auto, mock.patch(
                "owlmanager76.qt_gui.save_config"
            ) as m_save:
                act.setChecked(True)
            m_auto.assert_called_once_with(True)
            m_save.assert_called_once_with(win.cfg)
            self.assertTrue(win.cfg.start_with_os)
            self.assertTrue(win.chk_start_os.isChecked())

            with mock.patch("owlmanager76.qt_gui.set_autostart", side_effect=OSError("blocked")), mock.patch(
                "owlmanager76.qt_gui.save_config"
            ) as m_save2:
                act.setChecked(False)
            self.assertTrue(act.isChecked())
            self.assertTrue(win.cfg.start_with_os)
            m_save2.assert_not_called()
        finally:
            win.close()

    def test_prompt_yes_enables_and_triggers_silent_check(self) -> None:
        win = self._make_window(auto_check=False, consent_asked=False)
        try:
            with mock.patch("owlmanager76.qt_gui.save_config") as m_save, mock.patch.object(
                win, "_check_for_updates"
            ) as m_check, mock.patch.object(
                QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes
            ):
                enabled = win._prompt_startup_update_consent()
            self.assertTrue(enabled)
            self.assertTrue(win.cfg.update_consent_asked)
            self.assertTrue(win.cfg.auto_check_updates)
            self.assertTrue(win.chk_upd_auto.isChecked())
            m_save.assert_called_once_with(win.cfg)
            m_check.assert_called_once_with(silent=True)
        finally:
            win.close()

    def test_prompt_no_disables_and_skips_check(self) -> None:
        win = self._make_window(auto_check=False, consent_asked=False)
        try:
            with mock.patch("owlmanager76.qt_gui.save_config") as m_save, mock.patch.object(
                win, "_check_for_updates"
            ) as m_check, mock.patch.object(
                QMessageBox, "exec", return_value=QMessageBox.StandardButton.No
            ):
                enabled = win._prompt_startup_update_consent()
            self.assertFalse(enabled)
            self.assertTrue(win.cfg.update_consent_asked)
            self.assertFalse(win.cfg.auto_check_updates)
            self.assertFalse(win.chk_upd_auto.isChecked())
            m_save.assert_called_once_with(win.cfg)
            m_check.assert_not_called()
        finally:
            win.close()

    def test_prompt_skipped_when_already_asked(self) -> None:
        win = self._make_window(auto_check=False, consent_asked=True)
        try:
            with mock.patch.object(QMessageBox, "exec") as m_exec:
                enabled = win._prompt_startup_update_consent()
            self.assertFalse(enabled)
            m_exec.assert_not_called()
        finally:
            win.close()

    def test_update_found_shows_banner_pill_and_reminds_when_visible(self) -> None:
        win = self._make_window(auto_check=True, consent_asked=True)
        try:
            manifest = UpdateManifest(
                version="9.9.9",
                channel="stable",
                url="/downloads/OwlManager76-9.9.9.zip",
                sha256="a" * 64,
                size_bytes=123456,
                changelog="Test reminder release notes.",
                endpoint_used="https://f76.online",
            )
            res = UpdateCheckResult(
                update_available=True,
                current_version="3.1.0",
                endpoint_used="https://f76.online",
                manifest=manifest,
            )
            with mock.patch.object(win, "isVisible", return_value=True), mock.patch.object(
                win, "_remind_update_available"
            ) as m_remind:
                win._handle_update_check_result(res, silent=True)
            self.assertFalse(win.btn_update_pill.isHidden())
            self.assertIn("9.9.9", win.btn_update_pill.text())
            self.assertFalse(win.update_banner.isHidden())
            self.assertIn("9.9.9", win.lbl_update_banner.text())
            m_remind.assert_called_once_with(manifest)

            # Skip version persists and hides both banner and pill
            with mock.patch("owlmanager76.qt_gui.save_config") as m_save:
                win._skip_latest_update()
            self.assertEqual(win.cfg.update_skipped_version, "9.9.9")
            self.assertTrue(win.btn_update_pill.isHidden())
            self.assertTrue(win.update_banner.isHidden())
            m_save.assert_called_once_with(win.cfg)
        finally:
            win.close()

    def test_qss_contains_update_banner_without_forbidden_props(self) -> None:
        forbidden = ("line-height", "box-sizing", "backdrop-filter")
        for mode in ("system", "light", "dark", "mojave", "amoled"):
            qss, _pal = build_qss(mode)
            self.assertIn("#updateBanner", qss)
            self.assertIn("#updateBannerLabel", qss)
            for bad in forbidden:
                self.assertNotIn(bad, qss)

    def test_system_setup_prompt_accept_in_easy_polish_mode(self) -> None:
        set_language("pl")
        self.addCleanup(set_language, "en")
        win = self._make_window(auto_check=False, consent_asked=True, setup_asked=False, ui_mode="easy")
        seen_labels: list[tuple[str, str]] = []

        def _fake_exec(dlg: QDialog) -> int:
            boxes = dlg.findChildren(QDialogButtonBox)
            self.assertEqual(len(boxes), 1)
            ok_btn = boxes[0].button(QDialogButtonBox.StandardButton.Ok)
            cancel_btn = boxes[0].button(QDialogButtonBox.StandardButton.Cancel)
            self.assertIsNotNone(ok_btn)
            self.assertIsNotNone(cancel_btn)
            seen_labels.append((ok_btn.text(), cancel_btn.text()))
            return int(QDialog.DialogCode.Accepted)

        try:
            with mock.patch.object(win, "isVisible", return_value=True), mock.patch(
                "owlmanager76.qt_gui.is_autostart_enabled", return_value=False
            ), mock.patch("owlmanager76.qt_gui.set_autostart") as m_autostart, mock.patch(
                "owlmanager76.qt_gui.save_config"
            ) as m_save, mock.patch.object(
                win, "_select_view"
            ) as m_select, mock.patch.object(
                QDialog, "exec", new=_fake_exec
            ):
                win._maybe_prompt_system_setup()
            self.assertEqual(seen_labels, [("Zastosuj wybór", "Pomiń na razie")])
            self.assertTrue(win.cfg.system_setup_prompt_asked)
            self.assertTrue(win.cfg.auto_optimize_on_startup)
            m_autostart.assert_called_once_with(False)
            m_save.assert_called_once_with(win.cfg)
            expected_view = "win_optimizer" if sys.platform == "win32" else "linux"
            m_select.assert_called_once_with(expected_view)
        finally:
            win.close()

    def test_system_setup_prompt_reject_marks_asked_without_side_effects(self) -> None:
        win = self._make_window(auto_check=False, consent_asked=True, setup_asked=False, ui_mode="easy")
        try:
            with mock.patch.object(win, "isVisible", return_value=True), mock.patch(
                "owlmanager76.qt_gui.is_autostart_enabled", return_value=False
            ), mock.patch("owlmanager76.qt_gui.set_autostart") as m_autostart, mock.patch(
                "owlmanager76.qt_gui.save_config"
            ) as m_save, mock.patch.object(
                win, "_select_view"
            ) as m_select, mock.patch.object(
                QDialog, "exec", return_value=QDialog.DialogCode.Rejected
            ):
                win._maybe_prompt_system_setup()
            self.assertTrue(win.cfg.system_setup_prompt_asked)
            m_autostart.assert_not_called()
            m_select.assert_not_called()
            m_save.assert_called_once_with(win.cfg)
        finally:
            win.close()

    def test_no_undefined_names_in_package_modules(self) -> None:
        """Guard against missing imports (e.g. PyQt6 widgets) causing runtime NameError."""
        pkg_dir = Path(__file__).resolve().parents[1] / "owlmanager76"
        known_builtins = set(dir(builtins)) | {
            "__file__",
            "__name__",
            "__doc__",
            "__package__",
            "__spec__",
            "__annotations__",
        }

        def _assigned(node: ast.AST) -> set[str]:
            if isinstance(node, ast.Name):
                return {node.id}
            if isinstance(node, (ast.Tuple, ast.List)):
                out: set[str] = set()
                for elt in node.elts:
                    out |= _assigned(elt)
                return out
            if isinstance(node, ast.Starred):
                return _assigned(node.value)
            return set()

        def _scope_defs(stmts: list[ast.stmt]) -> set[str]:
            defs: set[str] = set()
            for stmt in stmts:
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    defs.add(stmt.name)
                elif isinstance(stmt, ast.Import):
                    for alias in stmt.names:
                        defs.add(alias.asname or alias.name.split(".")[0])
                elif isinstance(stmt, ast.ImportFrom):
                    for alias in stmt.names:
                        if alias.name != "*":
                            defs.add(alias.asname or alias.name)
                elif isinstance(stmt, ast.Assign):
                    for tgt in stmt.targets:
                        defs |= _assigned(tgt)
                elif isinstance(stmt, (ast.AnnAssign, ast.AugAssign)):
                    defs |= _assigned(stmt.target)
                elif isinstance(stmt, (ast.For, ast.AsyncFor)):
                    defs |= _assigned(stmt.target) | _scope_defs(stmt.body) | _scope_defs(stmt.orelse)
                elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                    for item in stmt.items:
                        if item.optional_vars is not None:
                            defs |= _assigned(item.optional_vars)
                    defs |= _scope_defs(stmt.body)
                elif isinstance(stmt, ast.If):
                    defs |= _scope_defs(stmt.body) | _scope_defs(stmt.orelse)
                elif isinstance(stmt, ast.Try):
                    defs |= _scope_defs(stmt.body) | _scope_defs(stmt.orelse) | _scope_defs(stmt.finalbody)
                    for handler in stmt.handlers:
                        if handler.name:
                            defs.add(handler.name)
                        defs |= _scope_defs(handler.body)
                elif isinstance(stmt, ast.While):
                    defs |= _scope_defs(stmt.body) | _scope_defs(stmt.orelse)
                elif isinstance(stmt, (ast.Global, ast.Nonlocal)):
                    defs |= set(stmt.names)

            class _Walrus(ast.NodeVisitor):
                def visit_FunctionDef(self, _n: ast.FunctionDef) -> None:
                    return

                def visit_AsyncFunctionDef(self, _n: ast.AsyncFunctionDef) -> None:
                    return

                def visit_ClassDef(self, _n: ast.ClassDef) -> None:
                    return

                def visit_Lambda(self, _n: ast.Lambda) -> None:
                    return

                def visit_NamedExpr(self, n: ast.NamedExpr) -> None:
                    defs.add(n.target.id)
                    self.generic_visit(n)

            walrus = _Walrus()
            for stmt in stmts:
                if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    walrus.visit(stmt)
            return defs

        undefined: list[str] = []
        for py_file in sorted(pkg_dir.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8-sig"), filename=str(py_file))

            def _visit(node: ast.AST | None, scopes: list[set[str]]) -> None:
                if node is None:
                    return
                if isinstance(node, ast.Name):
                    if isinstance(node.ctx, ast.Load):
                        if node.id not in known_builtins and not any(node.id in sc for sc in scopes):
                            undefined.append(f"{py_file.name}:{node.lineno}:{node.id}")
                    return
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for dec in node.decorator_list:
                        _visit(dec, scopes)
                    for default in node.args.defaults + [d for d in node.args.kw_defaults if d is not None]:
                        _visit(default, scopes)
                    params = {
                        a.arg for a in (node.args.posonlyargs + node.args.args + node.args.kwonlyargs)
                    }
                    if node.args.vararg:
                        params.add(node.args.vararg.arg)
                    if node.args.kwarg:
                        params.add(node.args.kwarg.arg)
                    local_scope = params | _scope_defs(node.body)
                    for stmt in node.body:
                        _visit(stmt, scopes + [local_scope])
                    return
                if isinstance(node, ast.ClassDef):
                    for dec in node.decorator_list:
                        _visit(dec, scopes)
                    for base in node.bases:
                        _visit(base, scopes)
                    for kw in node.keywords:
                        _visit(kw.value, scopes)
                    body_scopes = scopes + [_scope_defs(node.body)]
                    for stmt in node.body:
                        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            for dec in stmt.decorator_list:
                                _visit(dec, body_scopes)
                            for default in stmt.args.defaults + [
                                d for d in stmt.args.kw_defaults if d is not None
                            ]:
                                _visit(default, body_scopes)
                            params = {
                                a.arg
                                for a in (stmt.args.posonlyargs + stmt.args.args + stmt.args.kwonlyargs)
                            }
                            if stmt.args.vararg:
                                params.add(stmt.args.vararg.arg)
                            if stmt.args.kwarg:
                                params.add(stmt.args.kwarg.arg)
                            local_scope = params | _scope_defs(stmt.body)
                            for inner in stmt.body:
                                _visit(inner, scopes + [local_scope])
                        else:
                            _visit(stmt, body_scopes)
                    return
                if isinstance(node, ast.Lambda):
                    for default in node.args.defaults + [d for d in node.args.kw_defaults if d is not None]:
                        _visit(default, scopes)
                    params = {
                        a.arg for a in (node.args.posonlyargs + node.args.args + node.args.kwonlyargs)
                    }
                    if node.args.vararg:
                        params.add(node.args.vararg.arg)
                    if node.args.kwarg:
                        params.add(node.args.kwarg.arg)
                    _visit(node.body, scopes + [params])
                    return
                if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                    comp_defs: set[str] = set()
                    comp_scopes = scopes + [comp_defs]
                    for gen in node.generators:
                        _visit(gen.iter, comp_scopes)
                        comp_defs |= _assigned(gen.target)
                        for cond in gen.ifs:
                            _visit(cond, comp_scopes)
                    if isinstance(node, ast.DictComp):
                        _visit(node.key, comp_scopes)
                        _visit(node.value, comp_scopes)
                    else:
                        _visit(node.elt, comp_scopes)
                    return
                if isinstance(node, ast.AnnAssign):
                    _visit(node.value, scopes)
                    return
                for child in ast.iter_child_nodes(node):
                    _visit(child, scopes)

            mod_defs = _scope_defs(tree.body)
            for stmt in tree.body:
                _visit(stmt, [mod_defs])

        self.assertEqual(undefined, [], f"Undefined names found: {undefined}")


if __name__ == "__main__":
    unittest.main()
