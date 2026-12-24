"""The donation window: opened from the header, or once at start after tweaks were applied."""

from __future__ import annotations

import webbrowser
from typing import TYPE_CHECKING

from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .i18n import tr
from .scenery import SceneBanner, View
from .support import DONATION_LINKS, OTHER_PROJECT_URL, REVOLUT_INVITE, ZEN_INVITE, SupportLink, mark_box

if TYPE_CHECKING:
    from .qt_gui import OwlManager76Window

_WIDTH = 720
_DONATION_CODE, _INVITE_CODE = 140, 96  # one size per kind, so the codes line up


def _text(text: str, name: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setObjectName(name)
    return label


class SupportDialog(QDialog):
    def __init__(self, window: OwlManager76Window, asking: bool = False) -> None:
        """`asking` is True when the app opens this by itself. It then offers to never ask again."""
        super().__init__(window)
        self.win = window
        self.setWindowTitle(tr("Support f76.online"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        banner = SceneBanner(window.pal, View(focal=1.9, center=0.72, horizon=0.56), 104, fade=0.8)
        head = QVBoxLayout(banner)
        head.setContentsMargins(24, 0, 24, 16)
        head.setSpacing(2)
        head.addStretch(1)
        self.lbl_title = QLabel(tr("Did the tweaks help?") if asking else tr("Support f76.online"))
        self.lbl_title.setObjectName("sectionTitle")
        head.addWidget(self.lbl_title)
        sub = _text(tr("Development of the website, mod manager and open-source tools"), "bannerSub")
        sub.setMaximumWidth(380)  # keeps the words off the busy part of the picture
        head.addWidget(sub)
        lay.addWidget(banner)

        body = QVBoxLayout()
        body.setContentsMargins(24, 16, 24, 20)
        body.setSpacing(0)
        lay.addLayout(body)
        body.addWidget(
            _text(tr("Scan a code with your phone camera, or press Donate. Any amount helps, and the app stays free either way."), "mutedLabel")
        )
        body.addSpacing(14)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        for link in DONATION_LINKS:
            cards.addWidget(self._donation_card(link), 1)
        body.addLayout(cards)

        invites = [
            (link, title, text)
            for link, title, text in (
                (
                    REVOLUT_INVITE,
                    tr("Don't have Revolut?"),
                    tr("If you heard about Revolut from owlyyy: free transfers between Revolut users, and rewards for inviting friends."),
                ),
                (ZEN_INVITE, tr("3 months of ZEN+ free"), tr("Open a ZEN account, order a card and pay with it 3 times within 30 days.")),
            )
            if link.shown()
        ]
        if invites:
            body.addSpacing(20)
            eyebrow = _text(tr("Invitations").upper(), "supportEyebrow")
            font = eyebrow.font()
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1)
            eyebrow.setFont(font)
            body.addWidget(eyebrow)
            body.addSpacing(8)
            box = QFrame()
            box.setObjectName("supportPaper")
            rows = QVBoxLayout(box)
            rows.setContentsMargins(0, 0, 0, 0)
            rows.setSpacing(0)
            for index, (link, title, text) in enumerate(invites):
                if index:
                    line = QFrame()
                    line.setObjectName("supportRule")
                    line.setFixedHeight(1)
                    rows.addWidget(line)
                rows.addWidget(self._invite_row(link, title, text))
            body.addWidget(box)
            body.addSpacing(6)
            body.addWidget(_text(tr("owlyyy gets a reward when you join with an invitation and meet Revolut's or ZEN's conditions."), "supportNote"))

        body.addSpacing(18)
        row = QHBoxLayout()
        row.setSpacing(8)
        other = _text(tr("Other projects:") + f' <a href="{OTHER_PROJECT_URL}">BetterFishing</a>', "supportNote")
        other.setOpenExternalLinks(True)
        row.addWidget(other, 1)
        self.btn_never = QPushButton(tr("Don't ask again"))
        self.btn_never.setVisible(asking)
        self.btn_never.setAutoDefault(False)
        self.btn_never.clicked.connect(self._never_ask)
        row.addWidget(self.btn_never)
        self.btn_close = QPushButton(tr("Not now") if asking else tr("Close"))
        self.btn_close.setDefault(True)
        self.btn_close.clicked.connect(self.reject)
        row.addWidget(self.btn_close)
        body.addLayout(row)
        # Qt gives wrapped text too little room by itself, and that would cut the codes.
        self.setFixedSize(_WIDTH, lay.heightForWidth(_WIDTH))

    def _code(self, link: SupportLink, size: int) -> QLabel:
        """The QR code on a white square of `size`, enlarged by whole pixels so its edges stay sharp."""
        ratio = self.devicePixelRatioF()
        code = QPixmap(str(link.code_file))
        scale = max(1, size // max(1, code.width()))
        code = code.scaledToWidth(round(code.width() * scale * ratio), Qt.TransformationMode.FastTransformation)
        pix = QPixmap(round(size * ratio), round(size * ratio))
        pix.fill(QColor("#ffffff"))
        painter = QPainter(pix)
        left, top = (pix.width() - code.width()) // 2, (pix.height() - code.height()) // 2
        painter.drawPixmap(left, top, code)
        if link.mark:  # the code was made with error correction H for this
            modules = QPixmap(str(link.code_file)).width()
            box = mark_box(modules) * scale * ratio
            at = (modules - mark_box(modules)) / 2 * scale * ratio
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#ffffff"))
            painter.drawRoundedRect(QRectF(left + at, top + at, box, box), box * 0.18, box * 0.18)
            pad = box * 0.16
            _mark(link).render(painter, QRectF(left + at + pad, top + at + pad, box - 2 * pad, box - 2 * pad))
        painter.end()
        pix.setDevicePixelRatio(ratio)
        label = QLabel()
        label.setPixmap(pix)
        label.setFixedSize(size, size)
        label.setAccessibleName(tr("QR code for {name}", name=link.label))
        return label

    def _open_button(self, link: SupportLink, text: str, style: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName(style)
        button.setAutoDefault(False)
        button.setToolTip(link.url)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda: self._open(link))
        return button

    def _donation_card(self, link: SupportLink) -> QFrame:
        card = QFrame()
        card.setObjectName("supportPaper")
        row = QHBoxLayout(card)
        row.setContentsMargins(10, 10, 16, 14)
        row.setSpacing(14)
        row.addWidget(self._code(link, _DONATION_CODE))
        col = QVBoxLayout()
        col.setSpacing(2)
        name = QHBoxLayout()
        name.setSpacing(8)
        logo = QLabel()
        logo.setPixmap(self._mark_pixmap(link, 22))
        name.addWidget(logo)
        name.addWidget(_text(link.label, "supportName"), 1)
        col.addSpacing(6)
        col.addLayout(name)
        col.addWidget(_text(link.url.split("//", 1)[-1].removeprefix("www."), "supportLink"))
        col.addStretch(1)
        button = self._open_button(link, tr("Donate"), "supportBrandBtn")
        button.setStyleSheet(f"QPushButton {{ background-color: {link.color}; }}")
        col.addWidget(button)
        row.addLayout(col, 1)
        return card

    def _mark_pixmap(self, link: SupportLink, size: int) -> QPixmap:
        ratio = self.devicePixelRatioF()
        pix = QPixmap(round(size * ratio), round(size * ratio))
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        _mark(link).render(painter, QRectF(0, 0, pix.width(), pix.height()))
        painter.end()
        pix.setDevicePixelRatio(ratio)
        return pix

    def _invite_row(self, link: SupportLink, title: str, text: str) -> QWidget:
        """An invitation, not a donation. The note under the list says what owlyyy gets."""
        item = QWidget()
        row = QHBoxLayout(item)
        row.setContentsMargins(12, 12, 16, 12)
        row.setSpacing(16)
        row.addWidget(self._code(link, _INVITE_CODE))
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addStretch(1)
        col.addWidget(_text(title, "supportPaperTitle"))
        col.addWidget(_text(text, "supportPaperText"))
        col.addStretch(1)
        row.addLayout(col, 1)
        row.addWidget(self._open_button(link, tr("Open the invitation"), "supportPaperBtn"), 0, Qt.AlignmentFlag.AlignVCenter)
        return item

    def _open(self, link: SupportLink) -> None:
        webbrowser.open(link.url)
        self.win.stop_asking_for_support()

    def _never_ask(self) -> None:
        self.win.stop_asking_for_support()
        self.reject()


def _mark(link: SupportLink) -> QSvgRenderer:
    return QSvgRenderer(QByteArray(link.mark_file.read_bytes()))
