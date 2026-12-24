"""Ways to support the project, and when the app may ask for it.

The website shows the same links in the "support" section of site/index.html.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .config import AppConfig
from .qt_theme import asset_dir

ASK_AGAIN_DAYS = 30


@dataclass(frozen=True)
class SupportLink:
    key: str  # file name of the QR code in assets/support, made by scripts/make_support_codes.py
    label: str
    url: str
    shown_until: datetime | None = None  # for an offer that ends; the app and the site hide it from then on
    mark: str = ""  # brand logo in assets/support/<mark>-mark.svg, drawn in the middle of the code and on the card

    def shown(self, now: datetime | None = None) -> bool:
        return self.shown_until is None or (now or datetime.now(timezone.utc)) < self.shown_until

    @property
    def code_file(self) -> Path:
        return asset_dir() / "support" / f"{self.key}.png"

    @property
    def mark_file(self) -> Path:
        return asset_dir() / "support" / f"{self.mark}-mark.svg"

    @property
    def color(self) -> str:
        return BRAND_COLORS.get(self.mark, "#0a2142")


# Logos: Simple Icons (CC0). Colours: the brands' own, as their buttons use them.
BRAND_COLORS = {"paypal": "#0070e0", "revolut": "#191c1f"}


def mark_box(size: int) -> int:
    """Modules of the white square for the logo in a code `size` modules wide, quiet zone included.

    About a quarter of the code's width, which error correction H reads through. It has the parity of `size`,
    so it sits exactly in the middle.
    """
    box = round((size - 8) * 0.26)
    return box + (box % 2 != size % 2)


DONATION_LINKS = (
    SupportLink("paypal", "PayPal", "https://www.paypal.me/ArkadiuszMalek", mark="paypal"),
    SupportLink("revolut", "Revolut", "https://revolut.me/arkadime6", mark="revolut"),
)
# Referral links. owlyyy earns from them, so wherever they are shown the text has to say so.
# Revolut's referral offers end on a set day. The invitation hides itself 8 hours before that.
# For the next offer, change the link, the end and the data-until of the invitation in site/index.html.
REVOLUT_OFFER_ENDS = datetime(2027, 1, 3, tzinfo=timezone(timedelta(hours=1)))  # 3 January, 00:00 Warsaw time
HIDE_BEFORE_END = timedelta(hours=8)
REVOLUT_INVITE = SupportLink(
    "revolut-invite",
    "Revolut",
    "https://revolut.com/referral/?referral-code=arkadime6!DEC1-26-AR-H2&geo-redirect",
    shown_until=REVOLUT_OFFER_ENDS - HIDE_BEFORE_END,
)
ZEN_INVITE = SupportLink("zen-plus", "ZEN+", "https://www.zen.com/invite/?referralCode=19T6609F39")
ALL_LINKS = (*DONATION_LINKS, REVOLUT_INVITE, ZEN_INVITE)
OTHER_PROJECT_URL = "https://www.nexusmods.com/fallout76/mods/3231"


def should_ask(cfg: AppConfig, today: date) -> bool:
    """Only after tweaks were applied, at most once a month, and never again once the user said no or opened a link."""
    if not (cfg.support_ask and cfg.support_tweaks_applied):
        return False
    try:
        days = (today - date.fromisoformat(cfg.support_asked_on)).days
    except ValueError:  # never asked
        return True
    return not 0 <= days < ASK_AGAIN_DAYS
