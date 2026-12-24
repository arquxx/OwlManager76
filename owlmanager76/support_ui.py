"""The donation window: opened from the header, or once at start after tweaks were applied."""

from __future__ import annotations

import webbrowser
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .i18n import tr
from .scenery import SceneBanner, View
from .support import DONATION_LINKS, OTHER_PROJECT_URL, REVOLUT_INVITE, ZEN_INVITE, SupportLink

if TYPE_CHECKING:
    from .qt_gui import OwlManager76Window

_WIDTH = 820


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
        lay.setContentsMargins(0, 0, 0, 16)
        lay.setSpacing(0)

        banner = SceneBanner(window.pal, View(focal=1.9, center=0.72, horizon=0.56), 104, fade=0.8)
        head = QVBoxLayout(banner)
        head.setContentsMargins(20, 0, 20, 0)
        head.setSpacing(0)
        head.addStretch(1)
        self.lbl_title = QLabel(tr("Did the tweaks help?") if asking else tr("Support f76.online"))
        self.lbl_title.setObjectName("sectionTitle")
        head.addWidget(self.lbl_title)
        head.addWidget(_text(tr("Development of the website, mod manager and open-source tools"), "bannerSub"))
        head.addStretch(1)
        lay.addWidget(banner)

        body = QVBoxLayout()
        body.setContentsMargins(20, 14, 20, 0)
        body.setSpacing(12)
        lay.addLayout(body)
        body.addWidget(
            _text(tr("OwlManager76 is free and works the same whether you donate or not. Scan a code with your phone, or open the link here."))
        )

        cards = QHBoxLayout()
        cards.setSpacing(12)
        for link in DONATION_LINKS:
            cards.addWidget(self._donation_card(link), 1)
        body.addLayout(cards)
        invites = QHBoxLayout()
        invites.setSpacing(12)
        for link, title, text in (
            (
                REVOLUT_INVITE,
                tr("Don't have Revolut?"),
                tr("If you heard about Revolut from owlyyy, register with this invitation. Transfers between Revolut users are free, and you can invite friends and earn rewards too. owlyyy gets a reward if you meet Revolut's conditions."),
            ),
            (
                ZEN_INVITE,
                tr("3 months of ZEN+ free"),
                tr("Open a ZEN account with owlyyy's invitation, order a card and pay with it 3 times within 30 days. owlyyy then gets a bonus from ZEN. ZEN sets the conditions."),
            ),
        ):
            if link.shown():
                invites.addWidget(self._invite_card(link, title, text), 1)
        body.addLayout(invites)
        other = _text(
            tr("Other projects:")
            + f' <a href="{OTHER_PROJECT_URL}">BetterFishing</a>. '
            + tr("5 years of work for the Fallout 76 community."),
            "mutedLabel",
        )
        other.setOpenExternalLinks(True)
        body.addWidget(other)

        row = QHBoxLayout()
        row.addWidget(_text(tr("Thank you for your support!"), "easyCardHeading"), 1)
        self.btn_never = QPushButton(tr("Don't ask again"))
        self.btn_never.setVisible(asking)
        self.btn_never.clicked.connect(self._never_ask)
        row.addWidget(self.btn_never)
        self.btn_close = QPushButton(tr("Not now") if asking else tr("Close"))
        self.btn_close.setDefault(True)
        self.btn_close.clicked.connect(self.reject)
        row.addWidget(self.btn_close)
        body.addLayout(row)
        # Qt gives wrapped text too little room by itself, and that would cut the codes.
        self.setFixedSize(_WIDTH, lay.heightForWidth(_WIDTH))

    def _code(self, link: SupportLink, scale: int) -> QLabel:
        """The QR code, enlarged by whole pixels so its edges stay sharp."""
        ratio = self.devicePixelRatioF()
        pix = QPixmap(str(link.code_file))
        pix = pix.scaledToWidth(round(pix.width() * scale * ratio), Qt.TransformationMode.FastTransformation)
        pix.setDevicePixelRatio(ratio)
        label = QLabel()
        label.setPixmap(pix)
        label.setFixedSize(pix.deviceIndependentSize().toSize())
        label.setAccessibleName(tr("QR code for {name}", name=link.label))
        return label

    def _open_button(self, link: SupportLink, text: str, style: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName(style)
        button.setAutoDefault(False)
        button.setToolTip(link.url)
        button.clicked.connect(lambda: self._open(link))
        return button

    def _donation_card(self, link: SupportLink) -> QFrame:
        card = QFrame()
        card.setObjectName("easySetupCard")
        col = QVBoxLayout(card)
        col.setContentsMargins(14, 14, 14, 14)
        col.setSpacing(10)
        col.addWidget(self._code(link, 4), 1, Qt.AlignmentFlag.AlignCenter)
        col.addWidget(self._open_button(link, tr("Donate with {name}", name=link.label), "btnEasyPrimary"))
        return card

    def _invite_card(self, link: SupportLink, title: str, text: str) -> QFrame:
        """An invitation, not a donation: the text says what the reader gets and what owlyyy gets."""
        card = QFrame()
        card.setObjectName("easySetupCard")
        row = QHBoxLayout(card)
        row.setContentsMargins(14, 12, 14, 12)
        row.setSpacing(14)
        row.addWidget(self._code(link, 2), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(_text(title, "easyCardHeading"))
        col.addWidget(_text(text, "mutedLabel"))
        col.addStretch(1)
        col.addWidget(self._open_button(link, tr("Open the invitation"), "easyPickBtn"), 0, Qt.AlignmentFlag.AlignLeft)
        row.addLayout(col, 1)
        return card

    def _open(self, link: SupportLink) -> None:
        webbrowser.open(link.url)
        self.win.stop_asking_for_support()

    def _never_ask(self) -> None:
        self.win.stop_asking_for_support()
        self.reject()
