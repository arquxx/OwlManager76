"""Writable side-by-side PyQt6 file-to-file diff & merge editor for configs, INIs, and backups."""

from __future__ import annotations

import datetime as _dt
import difflib
import json
import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QRect, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QTextFormat
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .i18n import tr
from .archive_extract import (
    InstallResult,
    _backup_existing_file,
    _unique_backup_stamp,
    _write_backup_manifest,
    decode_text_preview,
)
from .game_guard import ensure_game_closed
from .logger import emit
from .qt_theme import mono_font
from .text_encoding import decode_text, encode_text
from .theme import ThemePalette, resolve_theme


@dataclass
class DiffHunk:
    index: int
    tag: str  # "replace" | "delete" | "insert"
    left_start: int
    left_end: int
    right_start: int
    right_end: int


def _dominant_newline(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def compute_diff_hunks(left_text: str, right_text: str) -> tuple[list[DiffHunk], int, int]:
    """Compute line-level diff hunks between left_text and right_text.

    Returns (hunks, added_lines, removed_lines).
    """
    left_lines = left_text.splitlines()
    right_lines = right_text.splitlines()
    sm = difflib.SequenceMatcher(None, left_lines, right_lines)
    hunks: list[DiffHunk] = []
    added = 0
    removed = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        hunks.append(DiffHunk(index=len(hunks), tag=tag, left_start=i1, left_end=i2, right_start=j1, right_end=j2))
        if tag in ("insert", "replace"):
            added += j2 - j1
        if tag in ("delete", "replace"):
            removed += i2 - i1
    return hunks, added, removed


def apply_hunk_right_to_left(left_text: str, right_text: str, hunk: DiffHunk) -> str:
    """Replace left_text's hunk span with right_text's corresponding span, preserving line endings."""
    nl = _dominant_newline(left_text if left_text else right_text)
    had_trailing_nl = left_text.endswith(("\n", "\r\n")) or (not left_text and right_text.endswith(("\n", "\r\n")))
    left_lines = left_text.splitlines()
    right_lines = right_text.splitlines()
    merged = left_lines[: hunk.left_start] + right_lines[hunk.right_start : hunk.right_end] + left_lines[hunk.left_end :]
    if not merged:
        return ""
    out = nl.join(merged)
    if had_trailing_nl:
        out += nl
    return out


def save_merged_file(
    target_path: Path,
    content: str,
    *,
    game_root: Path | None = None,
    make_backup: bool = True,
) -> Path | None:
    """Atomically write merged text content to target_path with optional backup and RO safety."""
    ensure_game_closed()
    backup_path: Path | None = None
    was_ro = False
    encoding = "utf-8"
    if target_path.is_file():
        encoding = decode_text(target_path.read_bytes())[1]
        try:
            was_ro = not bool(target_path.stat().st_mode & stat.S_IWRITE)
        except OSError:
            was_ro = False
        if make_backup:
            inside_game = False
            if game_root is not None:
                try:
                    target_path.resolve().relative_to(game_root.resolve())
                    inside_game = True
                except ValueError:
                    inside_game = False
            if inside_game and game_root is not None:
                stamp = _unique_backup_stamp(game_root)
                bak_res = InstallResult()
                _backup_existing_file(target_path, game_root, stamp, bak_res)
                _write_backup_manifest(game_root, stamp, f"diff_merge_{target_path.name}", "backup_and_replace", bak_res)
                if bak_res.backup_dir:
                    backup_path = Path(bak_res.backup_dir)
            else:
                stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                bak = target_path.with_name(f"{target_path.name}.{stamp}.bak")
                shutil.copy2(target_path, bak)
                backup_path = bak
    else:
        target_path.parent.mkdir(parents=True, exist_ok=True)

    if was_ro:
        try:
            os.chmod(target_path, target_path.stat().st_mode | stat.S_IWRITE)
        except OSError:
            pass
    tmp = target_path.with_name(f".{target_path.name}.owl_tmp")
    try:
        tmp.write_bytes(encode_text(content, encoding))
        os.replace(tmp, target_path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise
    finally:
        if was_ro and target_path.is_file():
            try:
                os.chmod(target_path, target_path.stat().st_mode & ~(stat.S_IWRITE | stat.S_IWGRP | stat.S_IWOTH))
            except OSError:
                pass
    emit("INFO", f"Saved merged file: {target_path}" + (f" (backup: {backup_path})" if backup_path else ""))
    return backup_path


class _LineNumberArea(QWidget):
    def __init__(self, editor: LineNumberedEditor) -> None:
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self._editor.line_number_area_width(), 0)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        self._editor.paint_line_numbers(event)


def _diff_colors(pal: ThemePalette) -> dict[str, QColor]:
    if not pal.is_dark:
        return {
            "gutter_bg": QColor("#F0F2F5"),
            "gutter_fg": QColor("#57606A"),
            "add": QColor("#DCFCE7"),
            "del": QColor("#FEE2E2"),
            "rep": QColor("#FEF3C7"),
            "active_border": QColor("#D97706"),
            "active_bg": QColor("#FDE68A"),
        }
    if pal.name == "mojave":
        return {
            "gutter_bg": QColor("#1A1209"),
            "gutter_fg": QColor("#A6824C"),
            "add": QColor("#1F3319"),
            "del": QColor("#3D1A18"),
            "rep": QColor("#3B2B0F"),
            "active_border": QColor("#FFC44D"),
            "active_bg": QColor("#523B13"),
        }
    if pal.name == "amoled":
        return {
            "gutter_bg": QColor("#070A0F"),
            "gutter_fg": QColor("#64748B"),
            "add": QColor("#0B2B1B"),
            "del": QColor("#331215"),
            "rep": QColor("#2B230B"),
            "active_border": QColor("#38BDF8"),
            "active_bg": QColor("#153147"),
        }
    return {
        "gutter_bg": QColor(pal.nav_bg),
        "gutter_fg": QColor(pal.fg_muted),
        "add": QColor("#17514A"),
        "del": QColor("#5B2B4A"),
        "rep": QColor("#54502F"),
        "active_border": QColor("#EBC04B"),
        "active_bg": QColor("#4A3A15"),
    }


class LineNumberedEditor(QPlainTextEdit):
    """Writable monospace editor with line-number gutter and diff-line background highlighting."""

    def __init__(self, pal: ThemePalette | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pal = pal or resolve_theme("dark")
        self._line_area = _LineNumberArea(self)
        self.setFont(mono_font(10))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.blockCountChanged.connect(self._update_line_area_width)
        self.updateRequest.connect(self._update_line_area)
        self._update_line_area_width(0)

    def line_number_area_width(self) -> int:
        digits = max(3, len(str(max(1, self.blockCount()))))
        return 12 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_line_area_width(self, _new_count: int) -> None:
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def _update_line_area(self, rect: QRect, dy: int) -> None:
        if dy:
            self._line_area.scroll(0, dy)
        else:
            self._line_area.update(0, rect.y(), self._line_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_line_area_width(0)

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._line_area.setGeometry(QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height()))

    def paint_line_numbers(self, event) -> None:
        cols = _diff_colors(self._pal)
        painter = QPainter(self._line_area)
        painter.fillRect(event.rect(), cols["gutter_bg"])
        block = self.firstVisibleBlock()
        block_num = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        painter.setPen(cols["gutter_fg"])
        fm_h = self.fontMetrics().height()
        area_w = self._line_area.width() - 6
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.drawText(0, top, area_w, fm_h, Qt.AlignmentFlag.AlignRight, str(block_num + 1))
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_num += 1
        painter.end()

    def apply_diff_highlights(self, line_tags: dict[int, str], active_lines: set[int]) -> None:
        cols = _diff_colors(self._pal)
        sels: list[QTextEdit.ExtraSelection] = []
        doc = self.document()
        for line_idx, tag in line_tags.items():
            blk = doc.findBlockByLineNumber(line_idx)
            if not blk.isValid():
                continue
            sel = QTextEdit.ExtraSelection()
            if line_idx in active_lines:
                bg = cols["active_bg"]
            elif tag == "add":
                bg = cols["add"]
            elif tag == "del":
                bg = cols["del"]
            else:
                bg = cols["rep"]
            sel.format.setBackground(bg)
            sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            cur = self.textCursor()
            cur.setPosition(blk.position())
            sel.cursor = cur
            sels.append(sel)
        self.setExtraSelections(sels)

    def scroll_to_line(self, line_idx: int) -> None:
        blk = self.document().findBlockByLineNumber(max(0, line_idx))
        if blk.isValid():
            cur = self.textCursor()
            cur.setPosition(blk.position())
            self.setTextCursor(cur)
            self.centerCursor()


class FileDiffMergeDialog(QDialog):
    """Writable side-by-side Qt6 diff & merge dialog comparing two text files."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        left_path: Path | None = None,
        right_path: Path | None = None,
        left_text: str = "",
        right_text: str = "",
        left_label: str = "Target / Existing File (Writable)",
        right_label: str = "Incoming / Compare File (Writable)",
        pal: ThemePalette | None = None,
        game_root: Path | None = None,
        remove_right_option: bool = False,
        allow_browse: bool = True,
    ) -> None:
        super().__init__(parent)
        self._pal = pal or resolve_theme("dark")
        self._game_root = game_root
        self.left_path = left_path
        self.right_path = right_path
        self._orig_left_text = left_text
        self._orig_right_text = right_text
        self._hunks: list[DiffHunk] = []
        self._active_hunk = 0
        self._syncing_scroll = False
        self.accepted_text: str | None = None
        self.saved_path: Path | None = None
        self.backup_path: Path | None = None
        self.removed_right: bool = False
        self._remove_right_enabled: bool = bool(remove_right_option and right_path is not None)

        title_name = left_path.name if left_path else (right_path.name if right_path else tr("Files"))
        self.setWindowTitle(tr("File Diff & Merge Editor — {title_name}", title_name=title_name))
        self.resize(1180, 720)
        self.setMinimumSize(840, 520)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)

        # File path header bar
        fbar = QFrame()
        fbar.setObjectName("checkSelectionBar")
        fl = QHBoxLayout(fbar)
        fl.setContentsMargins(8, 6, 8, 6)
        fl.setSpacing(8)
        self.lbl_left_path = QLabel(str(left_path) if left_path else tr("(unsaved target buffer)"))
        self.lbl_left_path.setFont(mono_font(9))
        self.lbl_left_path.setToolTip(left_label)
        fl.addWidget(QLabel("<b>Left:</b>"))
        fl.addWidget(self.lbl_left_path, 1)
        if allow_browse:
            b_open_l = QPushButton(tr("Open Left..."))
            b_open_l.clicked.connect(lambda: self._browse_side("left"))
            fl.addWidget(b_open_l)
            b_swap = QPushButton(tr("⇄ Swap"))
            b_swap.clicked.connect(self._swap_sides)
            fl.addWidget(b_swap)
        self.lbl_right_path = QLabel(str(right_path) if right_path else tr("(incoming archive / buffer)"))
        self.lbl_right_path.setFont(mono_font(9))
        self.lbl_right_path.setToolTip(right_label)
        fl.addWidget(QLabel("<b>Right:</b>"))
        fl.addWidget(self.lbl_right_path, 1)
        if allow_browse:
            b_open_r = QPushButton(tr("Open Right..."))
            b_open_r.clicked.connect(lambda: self._browse_side("right"))
            fl.addWidget(b_open_r)
        lay.addWidget(fbar)

        # Action toolbar
        tbar = QFrame()
        tbar.setObjectName("checkSelectionBar")
        tl = QHBoxLayout(tbar)
        tl.setContentsMargins(8, 5, 8, 5)
        tl.setSpacing(6)
        self.btn_prev = QPushButton(tr("◀ Prev Diff"))
        self.btn_prev.clicked.connect(lambda: self._step_hunk(-1))
        self.btn_next = QPushButton(tr("Next Diff ▶"))
        self.btn_next.clicked.connect(lambda: self._step_hunk(1))
        self.btn_copy_hunk = QPushButton(tr("← Copy Hunk to Left"))
        self.btn_copy_hunk.clicked.connect(self._copy_active_hunk_to_left)
        self.btn_take_all = QPushButton(tr("← Take All Incoming"))
        self.btn_take_all.clicked.connect(self._take_all_incoming)
        self.btn_revert = QPushButton(tr("Revert Left"))
        self.btn_revert.clicked.connect(self._revert_left)
        self.btn_fmt_json = QPushButton(tr("Format JSON"))
        self.btn_fmt_json.clicked.connect(self._format_json_left)
        for b in (self.btn_prev, self.btn_next, self.btn_copy_hunk, self.btn_take_all, self.btn_revert, self.btn_fmt_json):
            tl.addWidget(b)
        self.chk_wrap = QCheckBox(tr("Word Wrap"))
        self.chk_wrap.toggled.connect(self._toggle_wrap)
        tl.addWidget(self.chk_wrap)
        self.chk_sync = QCheckBox(tr("Sync Scroll"))
        self.chk_sync.setChecked(True)
        tl.addWidget(self.chk_sync)
        tl.addStretch(1)
        self.lbl_diff_stats = QLabel(tr("✓ Identical"))
        self.lbl_diff_stats.setObjectName("previewMetricPill")
        tl.addWidget(self.lbl_diff_stats)
        lay.addWidget(tbar)

        # Dual writable editors in splitter
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        left_wrap = QWidget()
        lw_l = QVBoxLayout(left_wrap)
        lw_l.setContentsMargins(0, 0, 2, 0)
        lw_l.setSpacing(4)
        self.lbl_left_head = QLabel(f"<b>{left_label}</b>")
        lw_l.addWidget(self.lbl_left_head)
        self.left_edit = LineNumberedEditor(self._pal)
        self.left_edit.setPlainText(left_text)
        lw_l.addWidget(self.left_edit, 1)

        right_wrap = QWidget()
        rw_l = QVBoxLayout(right_wrap)
        rw_l.setContentsMargins(2, 0, 0, 0)
        rw_l.setSpacing(4)
        self.lbl_right_head = QLabel(f"<b>{right_label}</b>")
        rw_l.addWidget(self.lbl_right_head)
        self.right_edit = LineNumberedEditor(self._pal)
        self.right_edit.setPlainText(right_text)
        rw_l.addWidget(self.right_edit, 1)

        self.splitter.addWidget(left_wrap)
        self.splitter.addWidget(right_wrap)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        lay.addWidget(self.splitter, 1)

        # Bottom save bar
        bbar = QFrame()
        bbar.setObjectName("saveBar")
        bl = QHBoxLayout(bbar)
        bl.setContentsMargins(12, 8, 12, 8)
        bl.setSpacing(10)
        self.chk_backup = QCheckBox(tr("Backup existing file before saving"))
        self.chk_backup.setChecked(True)
        bl.addWidget(self.chk_backup)
        self.chk_remove_right = QCheckBox(tr("Delete .new sidecar after saving"))
        self.chk_remove_right.setChecked(remove_right_option)
        self.chk_remove_right.setVisible(remove_right_option and right_path is not None)
        bl.addWidget(self.chk_remove_right)
        bl.addStretch(1)
        self.btn_save_as = QPushButton(tr("Save As..."))
        self.btn_save_as.clicked.connect(self._save_as)
        bl.addWidget(self.btn_save_as)
        b_cancel = QPushButton(tr("Cancel"))
        b_cancel.clicked.connect(self.reject)
        bl.addWidget(b_cancel)
        self.btn_accept_save = QPushButton(tr("Accept && save Changes"))
        self.btn_accept_save.setObjectName("btnAccent")
        self.btn_accept_save.clicked.connect(self._accept_and_save)
        bl.addWidget(self.btn_accept_save)
        lay.addWidget(bbar)

        # Debounced live diff recompute
        self._diff_timer = QTimer(self)
        self._diff_timer.setSingleShot(True)
        self._diff_timer.timeout.connect(self.refresh_diff)
        self.left_edit.textChanged.connect(lambda: self._diff_timer.start(150))
        self.right_edit.textChanged.connect(lambda: self._diff_timer.start(150))

        # Synchronized vertical & horizontal scrolling
        self.left_edit.verticalScrollBar().valueChanged.connect(lambda v: self._sync_bar("v", "left", v))
        self.right_edit.verticalScrollBar().valueChanged.connect(lambda v: self._sync_bar("v", "right", v))
        self.left_edit.horizontalScrollBar().valueChanged.connect(lambda v: self._sync_bar("h", "left", v))
        self.right_edit.horizontalScrollBar().valueChanged.connect(lambda v: self._sync_bar("h", "right", v))

        self.refresh_diff()

    def _sync_bar(self, axis: str, source: str, value: int) -> None:
        if not self.chk_sync.isChecked() or self._syncing_scroll:
            return
        self._syncing_scroll = True
        try:
            dst = self.right_edit if source == "left" else self.left_edit
            bar = dst.verticalScrollBar() if axis == "v" else dst.horizontalScrollBar()
            bar.setValue(value)
        finally:
            self._syncing_scroll = False

    def _toggle_wrap(self, enabled: bool) -> None:
        mode = QPlainTextEdit.LineWrapMode.WidgetWidth if enabled else QPlainTextEdit.LineWrapMode.NoWrap
        self.left_edit.setLineWrapMode(mode)
        self.right_edit.setLineWrapMode(mode)

    def _browse_side(self, side: str) -> None:
        cur = self.left_path if side == "left" else self.right_path
        title = tr("Open Left File") if side == "left" else tr("Open Right File")
        picked, _ = QFileDialog.getOpenFileName(self, title, str(cur.parent) if cur else "")
        if not picked:
            return
        p = Path(picked)
        try:
            txt = decode_text_preview(p.read_bytes())
        except Exception as exc:
            QMessageBox.warning(self, tr("Cannot Open File"), str(exc))
            return
        if side == "left":
            self.left_path = p
            self._orig_left_text = txt
            self.lbl_left_path.setText(str(p))
            self.left_edit.setPlainText(txt)
        else:
            self.right_path = p
            self._orig_right_text = txt
            self.lbl_right_path.setText(str(p))
            self.right_edit.setPlainText(txt)
        self.refresh_diff()

    def _swap_sides(self) -> None:
        lt, rt = self.left_edit.toPlainText(), self.right_edit.toPlainText()
        self.left_path, self.right_path = self.right_path, self.left_path
        self.lbl_left_path.setText(str(self.left_path) if self.left_path else "(buffer)")
        self.lbl_right_path.setText(str(self.right_path) if self.right_path else "(buffer)")
        self.left_edit.setPlainText(rt)
        self.right_edit.setPlainText(lt)
        self.refresh_diff()

    def refresh_diff(self) -> None:
        left_text = self.left_edit.toPlainText()
        right_text = self.right_edit.toPlainText()
        hunks, added, removed = compute_diff_hunks(left_text, right_text)
        self._hunks = hunks
        if not hunks:
            self._active_hunk = 0
            self.left_edit.apply_diff_highlights({}, set())
            self.right_edit.apply_diff_highlights({}, set())
            self.btn_prev.setEnabled(False)
            self.btn_next.setEnabled(False)
            self.btn_copy_hunk.setEnabled(False)
            mod_tag = tr(" • Left modified") if left_text != self._orig_left_text else ""
            self.lbl_diff_stats.setText(tr("✓ Identical{mod_tag}", mod_tag=mod_tag))
            return

        if self._active_hunk >= len(hunks):
            self._active_hunk = len(hunks) - 1
        left_tags: dict[int, str] = {}
        right_tags: dict[int, str] = {}
        for h in hunks:
            l_tag = "del" if h.tag == "delete" else "rep"
            r_tag = "add" if h.tag == "insert" else "rep"
            for ln in range(h.left_start, max(h.left_start + 1, h.left_end)):
                left_tags[ln] = l_tag
            for ln in range(h.right_start, max(h.right_start + 1, h.right_end)):
                right_tags[ln] = r_tag

        cur = hunks[self._active_hunk]
        active_l = set(range(cur.left_start, max(cur.left_start + 1, cur.left_end)))
        active_r = set(range(cur.right_start, max(cur.right_start + 1, cur.right_end)))
        self.left_edit.apply_diff_highlights(left_tags, active_l)
        self.right_edit.apply_diff_highlights(right_tags, active_r)
        self.btn_prev.setEnabled(True)
        self.btn_next.setEnabled(True)
        self.btn_copy_hunk.setEnabled(True)
        mod_tag = tr(" • Left modified") if left_text != self._orig_left_text else ""
        self.lbl_diff_stats.setText(
            tr("Diff {value}/{count} • +{added} / -{removed}{mod_tag}", value=self._active_hunk + 1, count=len(hunks), added=added, removed=removed, mod_tag=mod_tag)
        )

    def _step_hunk(self, delta: int) -> None:
        if not self._hunks:
            return
        self._active_hunk = (self._active_hunk + delta) % len(self._hunks)
        h = self._hunks[self._active_hunk]
        self.left_edit.scroll_to_line(h.left_start)
        self.right_edit.scroll_to_line(h.right_start)
        self.refresh_diff()

    def _copy_active_hunk_to_left(self) -> None:
        if not self._hunks:
            return
        h = self._hunks[self._active_hunk]
        merged = apply_hunk_right_to_left(self.left_edit.toPlainText(), self.right_edit.toPlainText(), h)
        self.left_edit.setPlainText(merged)
        self.refresh_diff()

    def _take_all_incoming(self) -> None:
        self.left_edit.setPlainText(self.right_edit.toPlainText())
        self.refresh_diff()

    def _revert_left(self) -> None:
        self.left_edit.setPlainText(self._orig_left_text)
        self.refresh_diff()

    def _format_json_left(self) -> None:
        raw = self.left_edit.toPlainText()
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            QMessageBox.warning(self, tr("Invalid JSON"), tr("JSON syntax error at line {lineno}, col {colno}:\n{msg}", lineno=exc.lineno, colno=exc.colno, msg=exc.msg))
            return
        self.left_edit.setPlainText(json.dumps(parsed, indent=2) + "\n")
        self.refresh_diff()

    def _save_as(self) -> None:
        out_str, _ = QFileDialog.getSaveFileName(
            self,
            tr("Save Merged File As"),
            str(self.left_path) if self.left_path else "",
        )
        if not out_str:
            return
        dst = Path(out_str)
        try:
            bak = save_merged_file(dst, self.left_edit.toPlainText(), game_root=self._game_root, make_backup=self.chk_backup.isChecked())
        except Exception as exc:
            QMessageBox.critical(self, tr("Save Failed"), str(exc))
            return
        self.left_path = dst
        self.lbl_left_path.setText(str(dst))
        self.saved_path = dst
        self.backup_path = bak
        self.accepted_text = self.left_edit.toPlainText()
        self._orig_left_text = self.accepted_text
        self.refresh_diff()
        QMessageBox.information(self, tr("Saved"), tr("Saved merged file to:\n{dst}", dst=dst))

    def _accept_and_save(self) -> None:
        content = self.left_edit.toPlainText()
        dst = self.left_path
        if dst is None:
            out_str, _ = QFileDialog.getSaveFileName(self, tr("Save Merged File"), "")
            if not out_str:
                return
            dst = Path(out_str)
            self.left_path = dst
        try:
            bak = save_merged_file(dst, content, game_root=self._game_root, make_backup=self.chk_backup.isChecked())
        except Exception as exc:
            QMessageBox.critical(self, tr("Save Failed"), str(exc))
            return
        self.saved_path = dst
        self.backup_path = bak
        self.accepted_text = content
        if self._remove_right_enabled and self.chk_remove_right.isChecked() and self.right_path and self.right_path.is_file():
            try:
                self.right_path.unlink()
                self.removed_right = True
            except OSError as exc:
                emit("WARN", f"Could not remove sidecar {self.right_path}: {exc}")
        self.accept()
