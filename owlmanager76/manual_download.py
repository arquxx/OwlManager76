"""Manual (non-API-key / free-account) Nexus Mods download watcher & continuity dialog.

When a user downloads Nexus mods without a Premium API key, opening the browser alone
leaves no continuity. This module snapshots the user's Downloads folders, opens the
Nexus Files page(s), watches for browser downloads (.crdownload/.part -> finished archive)
until file size stabilizes, matches detected archives to queued Nexus mod IDs, and
hands them straight into OwlManager76's archive inspection & installation pipeline.
"""

from __future__ import annotations

import os
import re
import time
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QDragEnterEvent, QDropEvent
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from .i18n import tr
from .logger import emit, emit_exception
from .theme import ThemePalette, status_colors

ARCHIVE_EXTS: frozenset[str] = frozenset({".zip", ".7z", ".rar", ".ba2"})
BROWSER_PARTIAL_EXTS: frozenset[str] = frozenset({".crdownload", ".part", ".opdownload", ".tmp", ".download"})


@dataclass
class PollResult:
    ready_files: list[Path] = field(default_factory=list)
    in_progress_names: list[str] = field(default_factory=list)


class ManualDownloadWatcher:
    """Watches one or more download directories for newly completed mod archives."""

    def __init__(self, watch_dirs: list[Path], *, min_stable_polls: int = 2) -> None:
        self.watch_dirs: list[Path] = []
        seen: set[str] = set()
        for d in watch_dirs:
            try:
                norm = os.path.normcase(os.path.normpath(str(d.expanduser())))
            except Exception:
                norm = str(d)
            if norm not in seen:
                seen.add(norm)
                self.watch_dirs.append(d.expanduser())
        self.min_stable_polls = max(1, int(min_stable_polls))
        self._baseline: dict[str, tuple[int, int]] = {}
        self._baseline_partials: dict[str, tuple[int, int]] = {}
        self._candidates: dict[str, tuple[int, int, int]] = {}  # norm -> (size, mtime_ns, stable_count)
        self._handled: set[str] = set()

    @staticmethod
    def _norm(p: Path) -> str:
        return os.path.normcase(os.path.normpath(str(p)))

    def snapshot(self) -> None:
        """Record pre-existing files so only newly downloaded/updated archives trigger."""
        self._baseline.clear()
        self._baseline_partials.clear()
        self._candidates.clear()
        for d in self.watch_dirs:
            if not d.is_dir():
                continue
            try:
                for p in d.iterdir():
                    if not p.is_file():
                        continue
                    ext = p.suffix.lower()
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    key = self._norm(p)
                    if ext in ARCHIVE_EXTS:
                        self._baseline[key] = (st.st_size, st.st_mtime_ns)
                    elif ext in BROWSER_PARTIAL_EXTS:
                        self._baseline_partials[key] = (st.st_size, st.st_mtime_ns)
            except OSError as exc:
                emit("WARN", f"Could not snapshot download folder {d}: {exc}")

    def mark_handled(self, path: Path) -> None:
        key = self._norm(path)
        self._handled.add(key)
        self._candidates.pop(key, None)

    def poll(self) -> PollResult:
        """Scan watched folders; return completed archives with stable size + active partial downloads."""
        res = PollResult()
        active_partial_stems: set[str] = set()

        for d in self.watch_dirs:
            if not d.is_dir():
                continue
            try:
                entries = list(d.iterdir())
            except OSError:
                continue

            for p in entries:
                if not p.is_file():
                    continue
                ext = p.suffix.lower()
                if ext not in BROWSER_PARTIAL_EXTS:
                    continue
                key = self._norm(p)
                try:
                    st = p.stat()
                except OSError:
                    continue
                base = self._baseline_partials.get(key)
                if base is None or base != (st.st_size, st.st_mtime_ns):
                    res.in_progress_names.append(p.name)
                    active_partial_stems.add(p.stem.lower())

            for p in entries:
                if not p.is_file():
                    continue
                if p.suffix.lower() not in ARCHIVE_EXTS:
                    continue
                key = self._norm(p)
                if key in self._handled:
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                if st.st_size <= 0:
                    continue
                base = self._baseline.get(key)
                if base is not None and base == (st.st_size, st.st_mtime_ns):
                    continue
                if p.name.lower() in active_partial_stems or p.stem.lower() in active_partial_stems:
                    self._candidates.pop(key, None)
                    continue

                prev = self._candidates.get(key)
                if prev is not None and prev[0] == st.st_size and prev[1] == st.st_mtime_ns:
                    stable = prev[2] + 1
                else:
                    stable = 1
                self._candidates[key] = (st.st_size, st.st_mtime_ns, stable)

                if stable >= self.min_stable_polls:
                    self._handled.add(key)
                    self._candidates.pop(key, None)
                    res.ready_files.append(p)

        return res


def match_archive_to_mod_id(archive_path: Path, pending_mod_ids: list[int]) -> int | None:
    """Match a Nexus-downloaded filename (e.g. 'BetterFishing-3231-1-4-171234.zip') to a queued mod_id."""
    if not pending_mod_ids:
        return None
    name = archive_path.name
    # Nexus manual downloads almost always contain '-<mod_id>-' (e.g. Foo-3231-1-2-1710000000.zip)
    for mid in pending_mod_ids:
        if re.search(rf"(?:^|[-_.\s]){mid}(?:[-_.\s]|$)", name):
            return mid
    return pending_mod_ids[0]


class ManualNexusDownloadDialog(QDialog):
    """Interactive continuity dialog that opens Nexus pages, watches Downloads, and auto-installs."""

    def __init__(
        self,
        parent,
        *,
        mods: list[tuple[int, str, str]],
        watch_dirs: list[Path],
        pal: ThemePalette,
        install_callback: Callable[[Path, int], tuple[bool, str]],
        open_settings_callback: Callable[[], None] | None = None,
        auto_open_browser: bool = False,
        reason_banner: str = "",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Manual Nexus Download — Waiting & Auto-Install"))
        self.resize(760, 490)
        self.setAcceptDrops(True)

        self._mods = list(mods)
        self._pal = pal
        self._install_cb = install_callback
        self._open_settings_cb = open_settings_callback
        self._watcher = ManualDownloadWatcher(watch_dirs, min_stable_polls=2)
        self._watcher.snapshot()
        self._started_at = time.monotonic()
        self._busy_installing = False
        self._browser_opened = False
        self._queued_files: list[Path] = []
        self._rows: dict[int, QTreeWidgetItem] = {}
        self._states: dict[int, str] = {mid: "waiting" for mid, _name, _url in self._mods}
        self.installed_count = 0
        self.skipped_count = 0

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        title_txt = (
            tr("Download {count} mod", count=1)
            if len(self._mods) == 1
            else tr("Download {count} mods", count=len(self._mods))
        )
        head = QLabel(title_txt)
        head.setObjectName("sectionTitle")
        lay.addWidget(head)

        banner = reason_banner or (
            tr("No Nexus Premium API key is active — download the file(s) in your browser and "
            "OwlManager76 will automatically detect and install them as soon as they finish!")
        )
        steps_lbl = QLabel(
            tr(
                "{banner}\n"
                "1. Click 'Open in Browser' below   •   "
                "2. Click 'Manual Download' → 'Slow Download' on Nexus   •   "
                "3. Keep this window open (or drag & drop / pick the downloaded archive below).",
                banner=banner,
            )
        )
        steps_lbl.setObjectName("mutedLabel")
        steps_lbl.setWordWrap(True)
        lay.addWidget(steps_lbl)

        watch_frame = QFrame()
        watch_frame.setObjectName("checkSelectionBar")
        wl = QHBoxLayout(watch_frame)
        wl.setContentsMargins(10, 7, 10, 7)
        wl.setSpacing(8)
        dirs_txt = ", ".join(str(d) for d in self._watcher.watch_dirs if d.is_dir()) or str(watch_dirs[0])
        self.lbl_watch = QLabel(tr("● Watching: {dirs_txt}", dirs_txt=dirs_txt))
        self.lbl_watch.setWordWrap(True)
        wl.addWidget(self.lbl_watch, 1)
        self.chk_auto_install = QCheckBox(tr("Auto-install on finish"))
        self.chk_auto_install.setChecked(True)
        wl.addWidget(self.chk_auto_install)
        lay.addWidget(watch_frame)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels([tr("Mod"), tr("Nexus ID"), tr("Status"), tr("Archive / Result")])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        hdr = self.tree.header()
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hdr.setStretchLastSection(False)
        sc = status_colors(self._pal)
        for mid, name, url in self._mods:
            it = QTreeWidgetItem([name, f"#{mid}", tr("⏳ Waiting for browser..."), "—"])
            it.setData(1, Qt.ItemDataRole.UserRole, mid)
            it.setData(2, Qt.ItemDataRole.UserRole, url)
            it.setToolTip(0, url)
            it.setForeground(2, QColor(sc["WARN"]))
            self.tree.addTopLevelItem(it)
            self._rows[mid] = it
        lay.addWidget(self.tree, 1)

        self.lbl_live = QLabel(tr("Ready — click 'Open in Browser' to start downloading, or pick/drop an archive."))
        self.lbl_live.setObjectName("mutedLabel")
        self.lbl_live.setWordWrap(True)
        lay.addWidget(self.lbl_live)

        # Action row
        act_row = QHBoxLayout()
        act_row.setSpacing(6)
        self.btn_open = QPushButton(tr("Open All in Browser ({count})", count=len(self._mods)))
        self.btn_open.setObjectName("btnEasyPrimary")
        self.btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open.clicked.connect(self._open_pending_in_browser)
        act_row.addWidget(self.btn_open)

        self.btn_pick = QPushButton(tr("Pick Downloaded File..."))
        self.btn_pick.setToolTip(tr("Manually select an archive if your browser saved it to another folder"))
        self.btn_pick.clicked.connect(self._pick_manual_file)
        act_row.addWidget(self.btn_pick)

        self.btn_skip = QPushButton(tr("Skip Selected"))
        self.btn_skip.clicked.connect(self._skip_selected)
        act_row.addWidget(self.btn_skip)

        if self._open_settings_cb is not None:
            b_key = QPushButton(tr("Add API Key..."))
            b_key.clicked.connect(self._goto_api_key)
            act_row.addWidget(b_key)

        act_row.addStretch(1)
        self.btn_close = QPushButton(tr("Cancel / Close"))
        self.btn_close.clicked.connect(self.accept)
        act_row.addWidget(self.btn_close)
        lay.addLayout(act_row)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(1000)
        self._poll_timer.timeout.connect(self._on_poll_tick)
        self._poll_timer.start()

        if auto_open_browser:
            QTimer.singleShot(150, self._open_pending_in_browser)

    def _pending_mod_ids(self) -> list[int]:
        return [mid for mid, _n, _u in self._mods if self._states.get(mid) == "waiting"]

    def _selected_mod_id(self) -> int | None:
        sel = self.tree.selectedItems()
        if sel:
            mid = sel[0].data(1, Qt.ItemDataRole.UserRole)
            if mid is not None:
                return int(mid)
        pending = self._pending_mod_ids()
        return pending[0] if pending else (self._mods[0][0] if self._mods else None)

    def _set_row_state(self, mid: int, state: str, status_txt: str, detail: str, color_key: str) -> None:
        self._states[mid] = state
        it = self._rows.get(mid)
        if it is None:
            return
        sc = status_colors(self._pal)
        it.setText(2, status_txt)
        it.setText(3, detail)
        it.setForeground(2, QColor(sc.get(color_key, self._pal.fg)))

    def _refresh_footer(self) -> None:
        pending = self._pending_mod_ids()
        if not pending:
            self.btn_open.setEnabled(False)
            self.btn_close.setText(tr("Done ({installed_count} installed)", installed_count=self.installed_count))
            self.btn_close.setObjectName("btnEasyPrimary")
            self.btn_close.style().unpolish(self.btn_close)
            self.btn_close.style().polish(self.btn_close)
            self.lbl_live.setText(
                tr("All queued mods processed: {installed_count} installed, {skipped_count} skipped.", installed_count=self.installed_count, skipped_count=self.skipped_count)
            )
        else:
            self.btn_open.setEnabled(True)
            verb = tr("Re-open Remaining") if self._browser_opened else tr("Open All in Browser")
            self.btn_open.setText(f"{verb} ({len(pending)})")

    def _open_pending_in_browser(self) -> None:
        pending = set(self._pending_mod_ids())
        to_open = [(mid, name, url) for mid, name, url in self._mods if mid in pending]
        if not to_open:
            return
        if len(to_open) > 8:
            ans = QMessageBox.question(
                self,
                tr("Open Many Tabs?"),
                tr("This will open {count} browser tabs at once. Continue?", count=len(to_open)),
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        opened_cnt = 0
        for mid, name, url in to_open:
            try:
                webbrowser.open_new_tab(url)
                opened_cnt += 1
                self._set_row_state(mid, "waiting", tr("⏳ Waiting for download..."), tr("Opened in browser"), "WARN")
                emit("INFO", f"Manual download: opened browser tab for {name} (#{mid}) -> {url}")
            except Exception as exc:
                emit_exception(f"Could not open browser for mod #{mid}", exc)
                self._set_row_state(mid, "waiting", tr("⚠ Open failed"), str(exc), "ERROR")
        self._browser_opened = True
        self._started_at = time.monotonic()
        self.lbl_live.setText(
            tr("Opened {opened_cnt} Nexus tab(s). Waiting for completed archive in your Downloads folder...", opened_cnt=opened_cnt)
        )
        self._refresh_footer()

    def _on_poll_tick(self) -> None:
        if self._busy_installing:
            return
        pending = self._pending_mod_ids()
        if not pending and not self._queued_files:
            return
        try:
            res = self._watcher.poll()
        except Exception as exc:
            emit_exception("Manual download watcher poll failed", exc)
            return

        if res.in_progress_names:
            first_part = res.in_progress_names[0]
            self.lbl_live.setText(tr("⬇ Browser download in progress: {first_part} — waiting for finish...", first_part=first_part))
            if pending:
                it = self._rows.get(pending[0])
                if it is not None:
                    it.setText(2, tr("⬇ Downloading..."))
                    it.setText(3, first_part)
        elif self._browser_opened and pending:
            elapsed = int(time.monotonic() - self._started_at)
            self.lbl_live.setText(
                tr("⏳ Waiting for {count} download(s) ({elapsed}s) — download in browser, or click 'Pick Downloaded File...' / drag & drop.", count=len(pending), elapsed=elapsed)
            )

        if res.ready_files:
            self._queued_files.extend(res.ready_files)
            emit("INFO", f"Manual download watcher detected {len(res.ready_files)} completed archive(s): {[p.name for p in res.ready_files]}")

        if self._queued_files and self.chk_auto_install.isChecked():
            next_file = self._queued_files.pop(0)
            self._process_detected_archive(next_file)
        elif self._queued_files:
            self.lbl_live.setText(
                tr("Detected {count} archive(s): {name} — enable Auto-install or click 'Pick Downloaded File...'.", count=len(self._queued_files), name=self._queued_files[0].name)
            )

    def _process_detected_archive(self, archive_path: Path, explicit_mod_id: int | None = None) -> None:
        if not archive_path.is_file():
            return
        self._watcher.mark_handled(archive_path)
        pending = self._pending_mod_ids()
        mid = explicit_mod_id if explicit_mod_id is not None else match_archive_to_mod_id(archive_path, pending)
        if mid is None:
            mid = self._selected_mod_id() or 0

        self._busy_installing = True
        self._poll_timer.stop()
        try:
            if mid in self._rows:
                self._set_row_state(mid, "installing", tr("⚙ Installing..."), archive_path.name, "INFO")
            self.lbl_live.setText(tr("Installing {name} (mod #{mid})...", name=archive_path.name, mid=mid))
            ok, summary = self._install_cb(archive_path, mid)
            if ok:
                self.installed_count += 1
                if mid in self._rows:
                    self._set_row_state(mid, "done", tr("✓ Installed"), summary or archive_path.name, "OK")
                emit("OK", f"Manual download installed: {archive_path.name} (mod #{mid}) — {summary}")
            else:
                if mid in self._rows:
                    self._set_row_state(mid, "waiting", tr("⚠ Retry / Skipped"), summary or tr("Not installed"), "WARN")
                emit("WARN", f"Manual download not installed ({archive_path.name}): {summary}")
        except Exception as exc:
            emit_exception(f"Manual download install failed for {archive_path.name}", exc)
            if mid in self._rows:
                self._set_row_state(mid, "waiting", tr("✗ Error (retryable)"), str(exc), "ERROR")
            QMessageBox.critical(self, tr("Install Failed"), tr("Could not install {name}:\n{exc}", name=archive_path.name, exc=exc))
        finally:
            self._busy_installing = False
            self._refresh_footer()
            if self.isVisible():
                self._poll_timer.start()

    def _pick_manual_file(self) -> None:
        start_dir = str(self._watcher.watch_dirs[0]) if self._watcher.watch_dirs else str(Path.home())
        files, _ = QFileDialog.getOpenFileNames(
            self,
            tr("Select Downloaded Mod Archive(s)"),
            start_dir,
            tr("Mod Archives (*.zip *.7z *.rar *.ba2);;All Files (*)"),
        )
        if not files:
            return
        sel_mid = self._selected_mod_id()
        for idx, raw in enumerate(files):
            self._process_detected_archive(Path(raw), explicit_mod_id=(sel_mid if idx == 0 and len(files) == 1 else None))

    def _skip_selected(self) -> None:
        mid = self._selected_mod_id()
        if mid is None or mid not in self._rows:
            return
        if self._states.get(mid) == "waiting":
            self.skipped_count += 1
        self._set_row_state(mid, "skipped", tr("⊘ Skipped"), tr("Skipped by user"), "WARN")
        emit("INFO", f"Manual download skipped mod #{mid}.")
        self._refresh_footer()

    def _goto_api_key(self) -> None:
        self._poll_timer.stop()
        self.reject()
        if self._open_settings_cb is not None:
            self._open_settings_cb()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for u in event.mimeData().urls():
                if u.isLocalFile() and Path(u.toLocalFile()).suffix.lower() in ARCHIVE_EXTS:
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasUrls():
            paths = [
                Path(u.toLocalFile())
                for u in event.mimeData().urls()
                if u.isLocalFile() and Path(u.toLocalFile()).suffix.lower() in ARCHIVE_EXTS
            ]
            if paths:
                event.acceptProposedAction()
                for p in paths:
                    self._process_detected_archive(p)
                return
        super().dropEvent(event)

    def done(self, result: int) -> None:
        self._poll_timer.stop()
        super().done(result)
