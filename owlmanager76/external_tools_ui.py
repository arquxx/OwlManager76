"""The "Companion Tools" page: install, launch, and auto-update external FO76 modding & GPU tools."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import external_tools as et
from .config import save_config
from .i18n import tr
from .logger import emit, emit_exception
from .paths import get_tools_dir, open_path_cross_platform
from .qt_theme import mono_font
from .theme import ThemePalette, status_colors

if TYPE_CHECKING:
    from .qt_gui import OwlManager76Window

_ON_WINDOWS = sys.platform == "win32"


def _muted(text: str = "") -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("mutedLabel")
    lbl.setWordWrap(True)
    return lbl


def _fmt_size(num_bytes: int) -> str:
    if num_bytes <= 0:
        return ""
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    return f"{max(1, num_bytes // 1024)} KB"


class _ReleaseNotesDialog(QDialog):
    def __init__(self, parent: QWidget, title: str, notes: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(560)
        self.setMinimumHeight(360)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        edit = QPlainTextEdit()
        edit.setReadOnly(True)
        edit.setFont(mono_font(9))
        edit.setPlainText(notes or tr("No release notes provided."))
        lay.addWidget(edit, 1)
        foot = QHBoxLayout()
        foot.addStretch(1)
        btn_close = QPushButton(tr("Close"))
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        lay.addLayout(foot)


class _ToolCardWidgets:
    def __init__(self, spec: et.ToolSpec) -> None:
        self.spec = spec
        self.frame = QFrame()
        self.status_badge = QLabel()
        self.meta_lbl = _muted()
        self.link_lbl = QLabel()
        self.link_lbl.setOpenExternalLinks(True)
        self.btn_install = QPushButton()
        self.btn_launch = QPushButton()
        self.btn_launch_admin: QPushButton | None = None
        self.btn_check = QPushButton()
        self.btn_notes = QPushButton()
        self.btn_folder = QPushButton()
        self.btn_uninstall = QPushButton()


class ExternalToolsPage(QWidget):
    def __init__(self, window: OwlManager76Window) -> None:
        super().__init__()
        self.win = window
        self._statuses: dict[str, et.ToolUpdateStatus] = {}
        self._cards: dict[str, _ToolCardWidgets] = {}
        self._links: list[tuple[QLabel, str, str]] = []
        self._checking = False
        self._checked_this_session = False
        self._local_seq = 0

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)
        window._section_header(
            lay,
            tr("Modding & GPU Tools"),
            tr("Install, launch, and auto-update companion Fallout 76 modding and GPU utilities from GitHub Releases."),
        )
        self._body = window._page_body
        self._build_controls_bar()
        for spec in et.TOOL_SPECS:
            self._build_tool_card(spec)
        self._body.addStretch(1)
        self._render_all()

    # ── Layout builders ─────────────────────────────────────────────────────

    def _build_controls_bar(self) -> None:
        card = QFrame()
        card.setObjectName("easySetupCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(8)

        btns = QHBoxLayout()
        self.btn_check_all = QPushButton(tr("Check All Updates"))
        self.btn_check_all.setObjectName("btnEasyPrimary")
        self.btn_check_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_check_all.clicked.connect(lambda: self.check_all_updates(silent=False))
        btns.addWidget(self.btn_check_all)

        self.btn_update_all = QPushButton(tr("Update All (0)"))
        self.btn_update_all.setObjectName("btnAccent")
        self.btn_update_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update_all.setEnabled(False)
        self.btn_update_all.clicked.connect(self._update_all_pending)
        btns.addWidget(self.btn_update_all)

        btns.addStretch(1)

        self.btn_open_tools_dir = QPushButton(tr("Open Tools Folder"))
        self.btn_open_tools_dir.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_tools_dir.clicked.connect(self._open_tools_root)
        btns.addWidget(self.btn_open_tools_dir)
        lay.addLayout(btns)

        opts = QHBoxLayout()
        opts.setSpacing(18)
        self.chk_auto_check = QCheckBox(tr("Auto-check tool updates on startup"))
        self.chk_auto_check.setChecked(bool(self.win.cfg.auto_check_tool_updates))
        self.chk_auto_check.toggled.connect(self._on_auto_check_toggled)
        opts.addWidget(self.chk_auto_check)

        self.chk_prereleases = QCheckBox(tr("Include preview / nightly builds (JPEXS & NVIDIA Profile Inspector)"))
        self.chk_prereleases.setChecked(bool(self.win.cfg.tools_include_prereleases))
        self.chk_prereleases.toggled.connect(self._on_prereleases_toggled)
        opts.addWidget(self.chk_prereleases)
        opts.addStretch(1)
        lay.addLayout(opts)

        self.lbl_summary = _muted(tr("Nothing is downloaded until you press Check All Updates or Install."))
        lay.addWidget(self.lbl_summary)
        self._body.addWidget(card)

    def _build_tool_card(self, spec: et.ToolSpec) -> None:
        cw = _ToolCardWidgets(spec)
        cw.frame.setObjectName("easySetupCard")
        lay = QVBoxLayout(cw.frame)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel(spec.name)
        title.setObjectName("easyCardHeading")
        head.addWidget(title)

        cat_pill = QLabel(tr(spec.category))
        cat_pill.setObjectName("pillMuted")
        head.addWidget(cat_pill)

        lic_pill = QLabel(spec.license_name)
        lic_pill.setObjectName("pillMuted")
        head.addWidget(lic_pill)

        head.addStretch(1)
        cw.status_badge.setObjectName("pillMuted")
        head.addWidget(cw.status_badge)
        lay.addLayout(head)

        lay.addWidget(_muted(tr(spec.description)))
        if spec.safety_note:
            note = _muted(tr(spec.safety_note))
            lay.addWidget(note)

        meta_row = QHBoxLayout()
        meta_row.addWidget(cw.meta_lbl, 1)
        cw.link_lbl.setToolTip(spec.github_url)
        self._links.append((cw.link_lbl, spec.github_url, "GitHub"))
        meta_row.addWidget(cw.link_lbl)
        lay.addLayout(meta_row)

        actions = QHBoxLayout()
        cw.btn_install.setObjectName("btnEasyPrimary")
        cw.btn_install.setCursor(Qt.CursorShape.PointingHandCursor)
        cw.btn_install.clicked.connect(lambda _c=False, tid=spec.tool_id: self._install_or_update(tid))
        actions.addWidget(cw.btn_install)

        cw.btn_launch.setObjectName("btnAccent")
        cw.btn_launch.setCursor(Qt.CursorShape.PointingHandCursor)
        cw.btn_launch.clicked.connect(lambda _c=False, tid=spec.tool_id: self._launch(tid, as_admin=False))
        actions.addWidget(cw.btn_launch)

        if _ON_WINDOWS and spec.supports_admin_launch and not spec.needs_admin:
            cw.btn_launch_admin = QPushButton(tr("Run as Admin"))
            cw.btn_launch_admin.setCursor(Qt.CursorShape.PointingHandCursor)
            cw.btn_launch_admin.clicked.connect(lambda _c=False, tid=spec.tool_id: self._launch(tid, as_admin=True))
            actions.addWidget(cw.btn_launch_admin)

        cw.btn_check.setText(tr("Check Update"))
        cw.btn_check.setCursor(Qt.CursorShape.PointingHandCursor)
        cw.btn_check.clicked.connect(lambda _c=False, tid=spec.tool_id: self._check_single(tid))
        actions.addWidget(cw.btn_check)

        cw.btn_notes.setText(tr("Release Notes"))
        cw.btn_notes.setCursor(Qt.CursorShape.PointingHandCursor)
        cw.btn_notes.clicked.connect(lambda _c=False, tid=spec.tool_id: self._show_notes(tid))
        actions.addWidget(cw.btn_notes)

        actions.addStretch(1)

        cw.btn_folder.setText(tr("Open Folder"))
        cw.btn_folder.setCursor(Qt.CursorShape.PointingHandCursor)
        cw.btn_folder.clicked.connect(lambda _c=False, tid=spec.tool_id: self._open_tool_folder(tid))
        actions.addWidget(cw.btn_folder)

        cw.btn_uninstall.setText(tr("Uninstall"))
        cw.btn_uninstall.setCursor(Qt.CursorShape.PointingHandCursor)
        cw.btn_uninstall.clicked.connect(lambda _c=False, tid=spec.tool_id: self._uninstall(tid))
        actions.addWidget(cw.btn_uninstall)
        lay.addLayout(actions)

        self._cards[spec.tool_id] = cw
        self._body.addWidget(cw.frame)

    # ── Theme & state refresh ───────────────────────────────────────────────

    def set_palette(self, pal: ThemePalette) -> None:
        for link, url, text in self._links:
            link.setText(f'<a href="{url}" style="color: {pal.accent};">{text}</a>')
        self._render_all()

    def _probe_local_state(self) -> tuple[dict[str, et.InstalledToolState], dict[str, bool]]:
        installed_map = et.load_tools_state()
        missing_map: dict[str, bool] = {}
        for spec in et.TOOL_SPECS:
            inst = installed_map.get(spec.tool_id)
            missing_map[spec.tool_id] = inst is not None and et.installed_executable_path(inst) is None
        return installed_map, missing_map

    def _apply_local_state(
        self, installed_map: dict[str, et.InstalledToolState], missing_map: dict[str, bool]
    ) -> None:
        for spec in et.TOOL_SPECS:
            prev = self._statuses.get(spec.tool_id)
            inst = installed_map.get(spec.tool_id)
            exe_missing = bool(missing_map.get(spec.tool_id, False))
            remote = prev.remote if prev is not None else None
            upd = bool(
                inst is not None
                and not exe_missing
                and remote is not None
                and remote.version_tag
                and remote.version_tag != inst.version_tag
            )
            self._statuses[spec.tool_id] = et.ToolUpdateStatus(
                spec=spec,
                installed=inst,
                remote=remote,
                update_available=upd,
                executable_missing=exe_missing,
                supported=spec.supports_platform(),
                error=prev.error if prev is not None else "",
            )
        self._render_all()

    def refresh_local(self) -> None:
        """Reload installed state from local state.json without network access."""
        installed_map, missing_map = self._probe_local_state()
        self._apply_local_state(installed_map, missing_map)

    def refresh_local_async(self) -> None:
        """Reload installed state asynchronously so switching to Tools never stalls the UI thread."""
        self._local_seq += 1
        seq = self._local_seq

        def _done(result: tuple[dict[str, et.InstalledToolState], dict[str, bool]]) -> None:
            if seq != self._local_seq or getattr(self.win, "_quitting", False):
                return
            self._apply_local_state(*result)

        def _err(exc: Exception) -> None:
            emit_exception("Local companion tools refresh failed", exc)

        self.win.runner.start(self._probe_local_state, _done, _err)

    def on_view_opened(self) -> None:
        self.refresh_local_async()
        if self.win.cfg.auto_check_tool_updates and not self._checked_this_session:
            self.check_all_updates(silent=True)

    def _render_all(self) -> None:
        sc = status_colors(self.win.pal)
        updates_count = 0
        for spec in et.TOOL_SPECS:
            st = self._statuses.get(spec.tool_id) or et.ToolUpdateStatus(spec=spec, supported=spec.supports_platform())
            cw = self._cards[spec.tool_id]
            inst = st.installed
            remote = st.remote
            has_exe = inst is not None and not st.executable_missing

            if not st.supported:
                cw.status_badge.setText(tr("Windows only"))
                cw.status_badge.setStyleSheet(f"color: {self.win.pal.fg_muted};")
            elif st.error:
                cw.status_badge.setText(tr("Check failed"))
                cw.status_badge.setStyleSheet(f"color: {sc['ERROR']}; font-weight: 700;")
            elif st.update_available and remote is not None:
                updates_count += 1
                cw.status_badge.setText(tr("Update available: {tag}", tag=remote.version_tag))
                cw.status_badge.setStyleSheet(f"color: {sc['WARN']}; font-weight: 700;")
            elif has_exe:
                cw.status_badge.setText(tr("Installed: {tag}", tag=inst.version_tag))
                cw.status_badge.setStyleSheet(f"color: {sc['OK']}; font-weight: 700;")
            elif st.executable_missing:
                cw.status_badge.setText(tr("Files missing"))
                cw.status_badge.setStyleSheet(f"color: {sc['WARN']}; font-weight: 700;")
            else:
                cw.status_badge.setText(tr("Not installed"))
                cw.status_badge.setStyleSheet(f"color: {self.win.pal.fg_muted};")

            meta_parts: list[str] = []
            if inst is not None:
                meta_parts.append(tr("Installed: {tag}", tag=inst.version_tag or "—"))
            else:
                meta_parts.append(tr("Installed: none"))
            if remote is not None:
                pub = remote.published_at[:10] if remote.published_at else ""
                size_txt = _fmt_size(remote.asset_size)
                tag_label = remote.version_tag + (f" ({tr('preview')})" if remote.prerelease else "")
                detail = ", ".join(p for p in (pub, size_txt) if p)
                meta_parts.append(
                    tr("Latest: {tag}", tag=tag_label) + (f" [{detail}]" if detail else "")
                )
            elif st.error:
                meta_parts.append(st.error)
            cw.meta_lbl.setText("  |  ".join(meta_parts))

            if st.update_available and remote is not None:
                cw.btn_install.setText(tr("Update to {tag}", tag=remote.version_tag))
            elif has_exe:
                cw.btn_install.setText(tr("Reinstall"))
            else:
                cw.btn_install.setText(tr("Install"))
            cw.btn_install.setEnabled(st.supported and not self._checking)

            launch_label = tr("Launch (Admin)") if (_ON_WINDOWS and spec.needs_admin) else tr("Launch")
            cw.btn_launch.setText(launch_label)
            cw.btn_launch.setEnabled(has_exe)
            if cw.btn_launch_admin is not None:
                cw.btn_launch_admin.setEnabled(has_exe)

            cw.btn_check.setEnabled(st.supported and not self._checking)
            has_notes = bool((remote and remote.release_notes) or (inst and inst.release_notes))
            cw.btn_notes.setEnabled(has_notes)
            cw.btn_folder.setEnabled(inst is not None)
            cw.btn_uninstall.setEnabled(inst is not None)

        self.btn_update_all.setText(tr("Update All ({count})", count=updates_count))
        self.btn_update_all.setEnabled(updates_count > 0 and not self._checking)
        self.btn_check_all.setEnabled(not self._checking)

    # ── Settings toggles ────────────────────────────────────────────────────

    def _on_auto_check_toggled(self, checked: bool) -> None:
        self.win.cfg.auto_check_tool_updates = checked
        save_config(self.win.cfg)

    def _on_prereleases_toggled(self, checked: bool) -> None:
        self.win.cfg.tools_include_prereleases = checked
        save_config(self.win.cfg)

    # ── Actions ─────────────────────────────────────────────────────────────

    def check_all_updates(
        self,
        *,
        silent: bool = False,
        on_done: Callable[[list[et.ToolUpdateStatus]], None] | None = None,
    ) -> None:
        if self._checking:
            return
        self._checking = True
        self._checked_this_session = True
        self.lbl_summary.setText(tr("Checking GitHub releases for companion tools..."))
        self._render_all()
        include_pre = bool(self.win.cfg.tools_include_prereleases)

        def _work() -> list[et.ToolUpdateStatus]:
            return et.check_all_tool_updates(include_prereleases=include_pre)

        def _ok(results: list[et.ToolUpdateStatus]) -> None:
            self._checking = False
            for st in results:
                self._statuses[st.spec.tool_id] = st
            self._render_all()
            upd = [st for st in results if st.update_available]
            errs = [st for st in results if st.error]
            if upd:
                names = ", ".join(f"{st.spec.name} {st.remote.version_tag}" for st in upd if st.remote)
                self.lbl_summary.setText(tr("Updates available: {names}", names=names))
            elif errs:
                self.lbl_summary.setText(tr("Checked with {count} error(s). See tool cards below.", count=len(errs)))
            else:
                self.lbl_summary.setText(tr("All installed companion tools are up to date."))
            if on_done is not None:
                on_done(results)

        def _err(exc: Exception) -> None:
            self._checking = False
            self.lbl_summary.setText(tr("Failed checking tool updates: {exc}", exc=exc))
            self._render_all()
            if not silent:
                QMessageBox.warning(self, tr("Companion Tools"), str(exc))

        if silent:
            self.win.runner.start(_work, _ok, _err)
        else:
            self.win._run_bg(_work, _ok, tr("Checking companion tool updates..."), on_err=_err)

    def _check_single(self, tool_id: str) -> None:
        if self._checking:
            return
        spec = et.get_tool_spec(tool_id)
        self._checking = True
        self._render_all()
        include_pre = bool(self.win.cfg.tools_include_prereleases)

        def _work() -> et.ToolUpdateStatus:
            return et.check_tool_update(tool_id, include_prereleases=include_pre)

        def _ok(st: et.ToolUpdateStatus) -> None:
            self._checking = False
            self._statuses[tool_id] = st
            self._render_all()

        def _err(exc: Exception) -> None:
            self._checking = False
            self._render_all()
            QMessageBox.warning(self, spec.name, str(exc))

        self.win._run_bg(_work, _ok, tr("Checking {name}...", name=spec.name), on_err=_err)

    def _install_or_update(self, tool_id: str) -> None:
        spec = et.get_tool_spec(tool_id)
        st = self._statuses.get(tool_id)
        remote = st.remote if st is not None else None
        include_pre = bool(self.win.cfg.tools_include_prereleases)

        def _work(report: Callable[[int, str], None]) -> et.InstalledToolState:
            return et.install_or_update_tool(
                tool_id,
                release=remote,
                include_prereleases=include_pre,
                progress=report,
            )

        def _done(entry: et.InstalledToolState) -> None:
            self.refresh_local()
            QMessageBox.information(
                self,
                spec.name,
                tr("{name} {tag} is installed and ready to launch.", name=spec.name, tag=entry.version_tag),
            )

        self.win._run_bg(
            _work,
            _done,
            tr("Installing {name}...", name=spec.name),
            with_progress=True,
        )

    def _update_all_pending(self) -> None:
        pending = [st for st in self._statuses.values() if st.update_available and st.remote is not None]
        if not pending:
            return
        include_pre = bool(self.win.cfg.tools_include_prereleases)

        def _work(report: Callable[[int, str], None]) -> list[str]:
            done: list[str] = []
            total = len(pending)
            for idx, st in enumerate(pending, start=1):
                base_pct = int((idx - 1) * 100 / total)
                span = max(1, int(100 / total))

                def _sub(pct: int, msg: str, b: int = base_pct, s: int = span) -> None:
                    report(min(99, b + int(pct * s / 100)), msg)

                entry = et.install_or_update_tool(
                    st.spec.tool_id,
                    release=st.remote,
                    include_prereleases=include_pre,
                    progress=_sub,
                )
                done.append(f"{st.spec.name} {entry.version_tag}")
            report(100, tr("All tool updates completed."))
            return done

        def _ok(done: list[str]) -> None:
            self.refresh_local()
            QMessageBox.information(
                self,
                tr("Companion Tools"),
                tr("Updated: {names}", names=", ".join(done)),
            )

        self.win._run_bg(
            _work,
            _ok,
            tr("Updating companion tools..."),
            with_progress=True,
        )

    def _launch(self, tool_id: str, *, as_admin: bool) -> None:
        spec = et.get_tool_spec(tool_id)
        try:
            et.launch_tool(tool_id, as_admin=as_admin)
        except Exception as exc:
            emit_exception(f"Failed to launch {spec.name}", exc)
            QMessageBox.warning(self, spec.name, str(exc))

    def _show_notes(self, tool_id: str) -> None:
        spec = et.get_tool_spec(tool_id)
        st = self._statuses.get(tool_id)
        notes = ""
        tag = ""
        if st and st.remote and st.remote.release_notes:
            notes = st.remote.release_notes
            tag = st.remote.version_tag
        elif st and st.installed and st.installed.release_notes:
            notes = st.installed.release_notes
            tag = st.installed.version_tag
        dlg = _ReleaseNotesDialog(self, f"{spec.name} {tag}".strip(), notes)
        dlg.exec()

    def _open_tools_root(self) -> None:
        folder = get_tools_dir()
        folder.mkdir(parents=True, exist_ok=True)
        open_path_cross_platform(folder)

    def _open_tool_folder(self, tool_id: str) -> None:
        st = self._statuses.get(tool_id)
        if st is None or st.installed is None or not st.installed.install_dir:
            return
        folder = get_tools_dir() / tool_id
        if folder.is_dir():
            open_path_cross_platform(folder)

    def _uninstall(self, tool_id: str) -> None:
        spec = et.get_tool_spec(tool_id)
        ans = QMessageBox.question(
            self,
            tr("Uninstall {name}?", name=spec.name),
            tr("Remove the downloaded files for {name} from OwlManager76's tools folder?", name=spec.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            et.uninstall_tool(tool_id)
        except Exception as exc:
            emit_exception(f"Failed to uninstall {spec.name}", exc)
            QMessageBox.warning(self, spec.name, str(exc))
            return
        emit("INFO", f"[Tools] Removed {spec.name}")
        self.refresh_local()
