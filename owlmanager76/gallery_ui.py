"""In-app Fallout 76 Photo Mode gallery browser with async thumbnails and full-size lightbox."""

from __future__ import annotations

import datetime as _dt
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import gallery as gal
from .i18n import tr
from .logger import emit_exception
from .paths import get_cache_dir, open_path_cross_platform
from .qt_workers import TaskGroup
from .system_tools import run_async
from .theme import ThemePalette

if TYPE_CHECKING:
    from .qt_gui import OwlManager76Window


def _fmt_size(size_bytes: int) -> str:
    if size_bytes >= 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    return f"{max(1, size_bytes // 1024)} KB"


class _PhotoLightbox(QDialog):
    def __init__(self, parent: QWidget, photo: gal.PhotoEntry) -> None:
        super().__init__(parent)
        self.photo = photo
        self.deleted = False
        self.setWindowTitle(photo.name)
        self.resize(1024, 680)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        self._pixmap = QPixmap(str(photo.path))
        img_lbl = QLabel()
        img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if not self._pixmap.isNull():
            img_lbl.setPixmap(
                self._pixmap.scaled(980, 560, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
        else:
            img_lbl.setText(tr("Could not load image."))
        lay.addWidget(img_lbl, 1)

        when = _dt.datetime.fromtimestamp(photo.mtime).strftime("%Y-%m-%d %H:%M")
        dims = f"{self._pixmap.width()}×{self._pixmap.height()}" if not self._pixmap.isNull() else "?"
        meta = QLabel(f"{photo.name}  •  {dims}  •  {_fmt_size(photo.size_bytes)}  •  {when}  •  {photo.folder}")
        meta.setObjectName("mutedLabel")
        meta.setWordWrap(True)
        lay.addWidget(meta)

        btns = QHBoxLayout()
        b_copy = QPushButton(tr("Copy Image"))
        b_copy.clicked.connect(self._copy_image)
        btns.addWidget(b_copy)
        b_save = QPushButton(tr("Save As..."))
        b_save.clicked.connect(self._save_as)
        btns.addWidget(b_save)
        b_open = QPushButton(tr("Open File"))
        b_open.clicked.connect(lambda: open_path_cross_platform(self.photo.path))
        btns.addWidget(b_open)
        btns.addStretch(1)
        b_del = QPushButton(tr("Delete"))
        b_del.setObjectName("btnDanger")
        b_del.clicked.connect(self._delete)
        btns.addWidget(b_del)
        b_close = QPushButton(tr("Close"))
        b_close.clicked.connect(self.accept)
        btns.addWidget(b_close)
        lay.addLayout(btns)

    def _copy_image(self) -> None:
        if not self._pixmap.isNull():
            QApplication.clipboard().setPixmap(self._pixmap)

    def _save_as(self) -> None:
        dest, _ = QFileDialog.getSaveFileName(self, tr("Save As..."), self.photo.name, "Images (*.png *.jpg *.jpeg *.webp)")
        if not dest:
            return
        try:
            shutil.copy2(self.photo.path, dest)
        except OSError as exc:
            QMessageBox.critical(self, tr("Error"), str(exc))

    def _delete(self) -> None:
        ans = QMessageBox.question(
            self,
            tr("Delete"),
            tr("Permanently delete this screenshot?\n{name}", name=self.photo.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            self.photo.path.unlink(missing_ok=True)
            self.deleted = True
            self.accept()
        except OSError as exc:
            QMessageBox.critical(self, tr("Error"), str(exc))


class GalleryPage(QWidget):
    """Scrollable Fallout 76 Photo Mode gallery with async JPEG thumbnail loading."""

    def __init__(self, window: OwlManager76Window) -> None:
        super().__init__()
        self.win = window
        self._pal: ThemePalette | None = None
        self._dirs: list[Path] = []
        self._custom_dir: Path | None = None
        self._photos: list[gal.PhotoEntry] = []
        self._thumb_labels: dict[str, QLabel] = {}
        self._has_loaded = False
        self._thumb_cache = get_cache_dir() / "gallery_thumbs"
        self._scan_seq = 0
        self._render_gen = 0
        self._pending_items: list[gal.PhotoEntry] = []
        self._pending_idx = 0
        self._thumb_jobs = TaskGroup(self, limit=4)
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.timeout.connect(self._render_next_chunk)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)
        window._section_header(
            lay,
            tr("Photo Gallery"),
            tr("Browse your in-game Fallout 76 Photo Mode screenshots with fast cached thumbnails."),
        )
        body = window._page_body

        bar = QFrame()
        bar.setObjectName("primaryPicksBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(10, 8, 10, 8)
        bl.setSpacing(8)

        bl.addWidget(QLabel(tr("Folder:")))
        self.cmb_dir = QComboBox()
        self.cmb_dir.setMinimumWidth(220)
        self.cmb_dir.currentIndexChanged.connect(lambda _i: self._reload_photos())
        bl.addWidget(self.cmb_dir)

        b_browse = QPushButton(tr("Browse..."))
        b_browse.clicked.connect(self._browse_folder)
        bl.addWidget(b_browse)

        b_ref = QPushButton(tr("Refresh"))
        b_ref.setObjectName("btnAccent")
        b_ref.clicked.connect(self.refresh)
        bl.addWidget(b_ref)

        b_open = QPushButton(tr("Open Folder"))
        b_open.clicked.connect(self._open_active_dir)
        bl.addWidget(b_open)

        self.cmb_sort = QComboBox()
        self.cmb_sort.addItem(tr("Newest"), "newest")
        self.cmb_sort.addItem(tr("Oldest"), "oldest")
        self.cmb_sort.addItem(tr("Largest"), "largest")
        self.cmb_sort.currentIndexChanged.connect(lambda _i: self._render_grid())
        bl.addWidget(self.cmb_sort)

        self.txt_filter = QLineEdit()
        self.txt_filter.setPlaceholderText(tr("Filter filenames..."))
        self.txt_filter.setMaximumWidth(180)
        self.txt_filter.textChanged.connect(lambda _t: self._render_grid())
        bl.addWidget(self.txt_filter)

        bl.addStretch(1)
        self.lbl_count = QLabel(tr("0 photos"))
        self.lbl_count.setObjectName("mutedLabel")
        bl.addWidget(self.lbl_count)
        body.addWidget(bar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(2, 4, 2, 4)
        self.grid.setSpacing(12)
        self.scroll.setWidget(self.grid_host)
        body.addWidget(self.scroll, 1)

    def set_palette(self, pal: ThemePalette) -> None:
        self._pal = pal

    def shutdown(self) -> None:
        self._scan_seq += 1
        self._render_gen += 1
        self._render_timer.stop()
        self._thumb_jobs.cancel()
        self._thumb_labels.clear()

    def refresh_if_needed(self) -> None:
        if not self._has_loaded:
            self.refresh()

    def refresh(self) -> None:
        self._has_loaded = True
        self._scan_seq += 1
        seq = self._scan_seq
        game_dir = Path(self.win.cfg.game_data_dir) if self.win.cfg.game_data_dir else None
        custom_dir = self._custom_dir
        self.lbl_count.setText(tr("Scanning..."))

        def _discover_and_scan() -> tuple[list[Path], list[gal.PhotoEntry]]:
            dirs = gal.discover_photo_dirs(game_dir)
            if custom_dir is not None and custom_dir.is_dir() and custom_dir not in dirs:
                dirs.insert(0, custom_dir)
            return dirs, gal.scan_gallery_photos(dirs)

        def _done(result: tuple[list[Path], list[gal.PhotoEntry]]) -> None:
            if seq != self._scan_seq or getattr(self.win, "_quitting", False):
                return
            dirs, photos = result
            self._dirs = dirs
            prev_data = str(self.cmb_dir.currentData() or "__ALL__")
            self.cmb_dir.blockSignals(True)
            self.cmb_dir.clear()
            self.cmb_dir.addItem(tr("All discovered folders"), "__ALL__")
            for d in dirs:
                self.cmb_dir.addItem(str(d), str(d))
            idx = self.cmb_dir.findData(prev_data)
            if idx >= 0:
                self.cmb_dir.setCurrentIndex(idx)
            self.cmb_dir.blockSignals(False)
            self._photos = photos
            self._render_grid()

        run_async(_discover_and_scan, _done, on_err=lambda exc: emit_exception("Gallery scan failed", exc))

    def _browse_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, tr("Select Fallout 76 Photos Folder"))
        if not chosen:
            return
        self._custom_dir = Path(chosen)
        self.refresh()

    def _open_active_dir(self) -> None:
        data = str(self.cmb_dir.currentData() or "__ALL__")
        target = Path(data) if data != "__ALL__" else (self._dirs[0] if self._dirs else None)
        if target is not None and target.is_dir():
            open_path_cross_platform(target)
        else:
            QMessageBox.information(self, tr("Photo Gallery"), tr("No Fallout 76 Photos folder found yet."))

    def _reload_photos(self) -> None:
        self._scan_seq += 1
        seq = self._scan_seq
        data = str(self.cmb_dir.currentData() or "__ALL__")
        targets = list(self._dirs) if data == "__ALL__" else [Path(data)]
        self.lbl_count.setText(tr("Scanning..."))

        def _scan() -> list[gal.PhotoEntry]:
            return gal.scan_gallery_photos(targets)

        def _done(photos: list[gal.PhotoEntry]) -> None:
            if seq != self._scan_seq or getattr(self.win, "_quitting", False):
                return
            self._photos = photos
            self._render_grid()

        run_async(_scan, _done, on_err=lambda exc: emit_exception("Gallery scan failed", exc))

    def _render_grid(self) -> None:
        self._render_gen += 1
        self._render_timer.stop()
        self._thumb_jobs.cancel()
        self._thumb_labels.clear()
        self.grid_host.setUpdatesEnabled(False)
        try:
            while self.grid.count():
                it = self.grid.takeAt(0)
                if it and it.widget():
                    w = it.widget()
                    w.hide()
                    w.deleteLater()

            needle = self.txt_filter.text().strip().lower()
            items = [p for p in self._photos if not needle or needle in p.name.lower() or needle in p.folder.lower()]
            sort_key = str(self.cmb_sort.currentData() or "newest")
            if sort_key == "oldest":
                items.sort(key=lambda p: p.mtime)
            elif sort_key == "largest":
                items.sort(key=lambda p: p.size_bytes, reverse=True)
            else:
                items.sort(key=lambda p: p.mtime, reverse=True)

            self.lbl_count.setText(tr("{count} photos", count=len(items)))
            if not items:
                self._pending_items = []
                self._pending_idx = 0
                empty = QLabel(tr("No screenshots found. Click Browse... to pick your Fallout 76 Photos folder."))
                empty.setObjectName("mutedLabel")
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self.grid.addWidget(empty, 0, 0)
                return

            self._pending_items = items[:180]
            self._pending_idx = 0
        finally:
            self.grid_host.setUpdatesEnabled(True)
        self._render_next_chunk()

    def _render_next_chunk(self) -> None:
        gen = self._render_gen
        if self._pending_idx >= len(self._pending_items):
            return
        cols = 3
        end = min(self._pending_idx + 18, len(self._pending_items))
        self.grid_host.setUpdatesEnabled(False)
        try:
            for idx in range(self._pending_idx, end):
                photo = self._pending_items[idx]
                card = QFrame()
                card.setObjectName("easySetupCard")
                cl = QVBoxLayout(card)
                cl.setContentsMargins(8, 8, 8, 8)
                cl.setSpacing(6)

                thumb = QLabel(tr("Loading..."))
                thumb.setFixedSize(288, 162)
                thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
                thumb.setCursor(Qt.CursorShape.PointingHandCursor)
                key = str(photo.path)
                self._thumb_labels[key] = thumb
                cl.addWidget(thumb, alignment=Qt.AlignmentFlag.AlignCenter)

                title = QLabel(photo.name)
                title.setWordWrap(False)
                title.setToolTip(str(photo.path))
                cl.addWidget(title)

                row = QHBoxLayout()
                when = _dt.datetime.fromtimestamp(photo.mtime).strftime("%Y-%m-%d")
                meta = QLabel(f"{when} • {_fmt_size(photo.size_bytes)}")
                meta.setObjectName("mutedLabel")
                row.addWidget(meta, 1)
                btn_view = QPushButton(tr("View"))
                btn_view.clicked.connect(lambda _c=False, p=photo: self._open_lightbox(p))
                row.addWidget(btn_view)
                cl.addLayout(row)

                self.grid.addWidget(card, idx // cols, idx % cols)
                self._load_thumb_async(photo, key, gen)
            self._pending_idx = end
        finally:
            self.grid_host.setUpdatesEnabled(True)
        if self._pending_idx < len(self._pending_items):
            self._render_timer.start(0)

    def _load_thumb_async(self, photo: gal.PhotoEntry, key: str, gen: int) -> None:
        cache_dir = self._thumb_cache

        def _work(_cancel) -> QImage:
            thumb_path = gal.get_or_create_thumbnail(photo, cache_dir, max_size=(288, 162))
            return QImage(str(thumb_path))

        def _done(img: QImage) -> None:
            if gen != self._render_gen or img.isNull():
                return
            lbl = self._thumb_labels.get(key)
            if lbl is None:
                return
            try:
                lbl.setPixmap(QPixmap.fromImage(img))
                lbl.setText("")
            except RuntimeError:
                pass

        self._thumb_jobs.start(_work, _done)

    def _open_lightbox(self, photo: gal.PhotoEntry) -> None:
        dlg = _PhotoLightbox(self, photo)
        dlg.exec()
        if dlg.deleted:
            self._reload_photos()
