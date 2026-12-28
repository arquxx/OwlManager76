"""The "Performance and fixes" page: driver profile, shader caches, overlays, timer and a stutter tool."""

from __future__ import annotations

import sys
import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import nvidia_profile as nvidia
from . import shader_cache, system_timer
from .config import prefs_ini_for_custom, save_config
from .game_guard import GAME_EXES, process_names
from .i18n import tr
from .ini_manager import get_ini_value, parse_ini_sections
from .logger import emit, emit_exception

if TYPE_CHECKING:
    from .qt_gui import OwlManager76Window
    from .theme import ThemePalette

STUTTOMETER_URL = "https://github.com/xdr0p/stuttometer"
FAST_SYNC_URL = "https://www.blurbusters.com/gsync/gsync101-input-lag-tests-and-settings/8/"
HIGH_FPS_URL = "https://www.pcgamer.com/the-114-fallout-76-patch-allows-unlocked-fps-and-fixes-speed-hacks"

_ON_WINDOWS = sys.platform == "win32"


def _overlays() -> list[tuple[str, tuple[str, ...], str, str]]:
    """Name, programs that show it is running, how to turn it off, and where that is described."""
    rows = [
        (
            tr("NVIDIA app"),
            ("nvidia overlay.exe",),
            tr("Settings > Features: turn off NVIDIA overlay."),
            "https://www.digitalcitizen.life/turn-off-geforce-experience-in-game-overlay-alt-z/",
        ),
        (
            tr("AMD Software"),
            ("radeonsoftware.exe", "amdrsserv.exe", "amdrssrcext.exe", "amdow.exe"),
            tr("Alt+R > gear icon > Preferences: turn off In-Game Overlay. On AMD + NVIDIA laptops where this toggle is hidden or respawns, use Crash Guard > Suppress Laptop AMD Overlay."),
            "https://exputer.com/guides/errors/disable-third-party-application-overlays/",
        ),
        (
            "Steam",
            ("steam.exe", "steam"),
            tr("Settings > In Game: turn off Enable the Steam Overlay while in-game."),
            "https://exputer.com/guides/errors/disable-third-party-application-overlays/",
        ),
        (
            "Discord",
            ("discord.exe", "discord"),
            tr("User settings > Game Overlay: turn off Enable in-game overlay."),
            "https://www.howtogeek.com/839887/how-to-turn-off-the-discord-overlay/",
        ),
        (
            "Xbox Game Bar",
            ("gamebar.exe",),
            tr("Windows Settings > Apps > Installed apps > Xbox Game Bar > Advanced options: set background permissions to Never."),
            "https://windowsreport.com/disable-xbox-game-bar-windows-11/",
        ),
        (
            "MSI Afterburner, RivaTuner",
            ("msiafterburner.exe", "rtss.exe"),
            tr("Close both programs before you play."),
            "https://slayersclub.bethesda.net/article/doom-the-dark-ages-troubleshooting-guide",
        ),
    ]
    return rows if _ON_WINDOWS else rows[2:4]


def _size(size: int) -> str:
    return f"{size / 1024**3:.1f} GB" if size >= 1024**3 else f"{max(size / 1024**2, 0.1):.1f} MB"


def _muted(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("mutedLabel")
    label.setWordWrap(True)
    return label


class PerformancePage(QWidget):
    def __init__(self, window: OwlManager76Window) -> None:
        super().__init__()
        self.win = window
        self.request = system_timer.TimerRequest()
        self._profile: nvidia.DriverProfile | None = None
        self._caches: dict[str, shader_cache.CacheInfo] = {}
        self._reading = False
        self._links: list[tuple[QLabel, str, str]] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)
        window._section_header(lay, tr("Performance and fixes"), tr("Nothing here changes by itself. You choose each step."))
        self._cards = window._page_body
        if _ON_WINDOWS:
            self.add_link_card(
                tr("Find out what causes your stutter"),
                tr(
                    "Stuttometer is a free tool by another author. It runs next to the game and lists the likely causes of "
                    "each stutter, so you know what to fix. It needs administrator rights. Always take the newest version."
                ),
                tr("Open Stuttometer on GitHub"),
                lambda: webbrowser.open(STUTTOMETER_URL),
            )
            self.add_link_card(
                tr("Companion modding and GPU tools"),
                tr(
                    "Install, launch, and auto-update NifSkope (fo76utils), JPEXS Flash Decompiler, "
                    "NVIDIA Profile Inspector, and the NVIDIA RTX Mobile 210 MHz Fix from GitHub Releases."
                ),
                tr("Open Companion Tools"),
                lambda: window._select_view("tools"),
            )
            self.add_link_card(
                tr("Windows System Optimizer"),
                tr(
                    "Audit BIOS age, XMP/DOCP/EXPO, Resizable BAR, temperatures, throttling, outdated drivers, "
                    "biggest folders, safe NTFS TRIM, and reversible StartAllBack-like Windows 11 shell tweaks."
                ),
                tr("Open System Optimizer"),
                lambda: window._select_view("win_optimizer"),
            )
            self._build_nvidia()
            self._build_caches()
            self.add_link_card(
                tr("Sound"),
                tr("Keep the game's sound and microphone when a device disconnects, and add 3D sound for headphones."),
                tr("Open"),
                window._show_sound_dialog,
            )
        else:
            self.add_link_card(
                tr("Linux Optimizer, Gamescope and Proton"),
                tr("Audit distro packages, kernel flags, sysctl values, sched_ext, Proton Experimental/GE, Gamescope launch options, and DXVK."),
                tr("Open Linux Optimizer"),
                lambda: window._select_view("linux"),
            )
        self._build_overlays()
        if _ON_WINDOWS:
            self._build_timer()
        self._cards.addStretch(1)

    # ── Building blocks ─────────────────────────────────────────────────────

    def _card(self, title: str, text: str) -> QVBoxLayout:
        card = QFrame()
        card.setObjectName("easySetupCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(8)
        head = QLabel(title)
        head.setObjectName("easyCardHeading")
        lay.addWidget(head)
        lay.addWidget(_muted(text))
        self._cards.addWidget(card)
        return lay

    def add_link_card(self, title: str, text: str, button: str, on_click: Callable[[], object]) -> QPushButton:
        """A card with an explanation and one button that opens something."""
        lay = self._card(title, text)
        btn = self._button(button, on_click, "easyPickBtn")
        lay.addWidget(btn, alignment=Qt.AlignmentFlag.AlignLeft)
        return btn

    @staticmethod
    def _button(text: str, on_click: Callable[[], object], style: str = "") -> QPushButton:
        btn = QPushButton(text)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if style:
            btn.setObjectName(style)
        btn.clicked.connect(lambda _checked=False: on_click())
        return btn

    def _source(self, url: str, text: str = "") -> QLabel:
        link = QLabel()
        link.setOpenExternalLinks(True)
        link.setToolTip(url)
        self._links.append((link, url, text or tr("Source")))
        return link

    def set_palette(self, pal: ThemePalette) -> None:
        for link, url, text in self._links:
            link.setText(f'<a href="{url}" style="color: {pal.accent};">{text}</a>')

    def _choice(self, lay: QVBoxLayout, text: str, hint: str, url: str = "") -> QCheckBox:
        box = QCheckBox(text)
        lay.addWidget(box)
        row = QHBoxLayout()
        row.setContentsMargins(24, 0, 0, 4)
        row.addWidget(_muted(hint), 1)
        if url:
            row.addWidget(self._source(url), alignment=Qt.AlignmentFlag.AlignTop)
        lay.addLayout(row)
        return box

    # ── NVIDIA ──────────────────────────────────────────────────────────────

    def _exe(self) -> str:
        return GAME_EXES[1] if self.win.cfg.game_edition == "gamepass" else GAME_EXES[0]

    def _build_nvidia(self) -> None:
        lay = self._card(
            tr("NVIDIA driver settings for Fallout 76"),
            tr("Sets up the driver's own profile for Fallout 76. Your other games keep their settings."),
        )
        self.lbl_nvidia = QLabel(tr("Reading the driver settings..."))
        self.lbl_nvidia.setWordWrap(True)
        lay.addWidget(self.lbl_nvidia)

        self.nvidia_box = QWidget()
        lay.addWidget(self.nvidia_box)
        box = QVBoxLayout(self.nvidia_box)
        box.setContentsMargins(0, 4, 0, 0)
        box.setSpacing(4)
        self.chk_aniso = self._choice(
            box, tr("16x anisotropic filtering"), tr("Keeps ground textures sharp at an angle, whatever the game is set to.")
        )
        self.chk_fast = self._choice(
            box,
            tr("Fast V-Sync"),
            tr(
                "Stops tearing with less delay than normal V-Sync. It is smoothest when the game runs at twice your monitor's "
                "refresh rate or more. With fewer frames it can stutter. Leave it off if you use G-SYNC."
            ),
            FAST_SYNC_URL,
        )
        for chk in (self.chk_aniso, self.chk_fast):
            chk.setChecked(True)

        box.addWidget(QLabel(tr("Frame rate limit")))
        row = QHBoxLayout()
        row.setSpacing(18)
        self.cap_group = QButtonGroup(self)
        self.rad_caps: dict[int, QRadioButton] = {}
        for cap in nvidia.SAFE_CAPS:
            self.rad_caps[cap] = QRadioButton(tr("{fps} FPS", fps=cap))
        self.rad_higher = QRadioButton(tr("Higher (risky)"))
        self.spin_cap = QSpinBox()
        self.spin_cap.setRange(nvidia.SAFE_CAPS[-1] + 1, nvidia.MAX_CAP)
        self.spin_cap.setValue(144)
        self.spin_cap.setSuffix(" FPS")
        self.rad_none = QRadioButton(tr("Leave as it was"))
        for button in (*self.rad_caps.values(), self.rad_higher, self.rad_none):
            self.cap_group.addButton(button)
            row.addWidget(button)
            if button is self.rad_higher:
                row.addWidget(self.spin_cap)
        row.addStretch(1)
        box.addLayout(row)
        screen = self.win.screen()
        hz = round(screen.refreshRate()) if screen else 60
        self.rad_caps[62 if hz <= 75 else 122].setChecked(True)

        self.lbl_risk = QLabel(
            tr(
                "Dangerous: at high frame rates the game's physics can break, and players report glitches and crashes. "
                "PC Gamer's own test at 200 FPS went fine, so it is not the same for everyone. 62 and 122 are the safe choices."
            )
        )
        self.lbl_risk.setObjectName("dirtyBadge")
        self.lbl_risk.setWordWrap(True)
        self.risk_row = QWidget()
        risk = QHBoxLayout(self.risk_row)
        risk.setContentsMargins(0, 0, 0, 0)
        risk.addWidget(self.lbl_risk, 1)
        risk.addWidget(self._source(HIGH_FPS_URL), alignment=Qt.AlignmentFlag.AlignTop)
        box.addWidget(self.risk_row)

        self.game_vsync_row = QWidget()
        vsync = QHBoxLayout(self.game_vsync_row)
        vsync.setContentsMargins(0, 0, 0, 0)
        self.lbl_game_vsync = _muted()
        vsync.addWidget(self.lbl_game_vsync, 1)
        self.btn_game_vsync = self._button("", lambda: self.win._select_view("tweaks"))
        vsync.addWidget(self.btn_game_vsync)
        box.addWidget(self.game_vsync_row)

        buttons = QHBoxLayout()
        self.btn_nvidia = self._button(tr("Apply to Fallout 76"), self._apply_nvidia, "btnEasyPrimary")
        self.btn_nvidia_undo = self._button(tr("Undo"), self._undo_nvidia)
        self.btn_nvidia_undo.setToolTip(tr("Puts back the driver settings from before your first change here."))
        buttons.addWidget(self.btn_nvidia)
        buttons.addWidget(self.btn_nvidia_undo)
        buttons.addStretch(1)
        buttons.addWidget(self._source(nvidia.INSPECTOR_PAGE, "NVIDIA Profile Inspector"))
        box.addLayout(buttons)
        box.addWidget(
            _muted(
                tr(
                    "The change is made by NVIDIA Profile Inspector, a free tool by Orbmu2k. It is downloaded from GitHub the first "
                    "time and checked. Windows then asks for permission."
                )
            )
        )
        self.cap_group.buttonToggled.connect(lambda _button, _on: self._sync_cap())
        self._sync_cap()
        self.nvidia_box.hide()

    def _sync_cap(self) -> None:
        higher = self.rad_higher.isChecked()
        self.spin_cap.setEnabled(higher)
        self.risk_row.setVisible(higher)

    def _chosen_cap(self) -> int | None:
        if self.rad_higher.isChecked():
            return self.spin_cap.value()
        return next((cap for cap, button in self.rad_caps.items() if button.isChecked()), None)

    def _apply_nvidia(self) -> None:
        cap = self._chosen_cap()
        wanted = nvidia.wanted_settings(self.chk_aniso.isChecked(), self.chk_fast.isChecked(), cap)
        if not wanted and not nvidia.can_undo():
            QMessageBox.information(self, tr("Nothing chosen"), tr("Choose at least one setting first."))
            return
        if not self.win._game_closed():
            return
        if cap is not None and cap > nvidia.SAFE_CAPS[-1]:
            ans = QMessageBox.warning(
                self,
                tr("Go above 122 FPS?"),
                tr("{fps} FPS can break the game's physics and make it crash. Use it at your own risk.\n\nSet it anyway?", fps=cap),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        exe = self._exe()
        self._run_nvidia(
            lambda report: nvidia.apply_settings(exe, wanted, report),
            tr("Changing the NVIDIA profile..."),
            tr("The driver settings are in place. Start Fallout 76 and look around. Undo puts your old settings back."),
        )

    def _undo_nvidia(self) -> None:
        if not self.win._game_closed():
            return
        exe = self._exe()
        self._run_nvidia(
            lambda report: nvidia.undo_settings(exe, report),
            tr("Changing the NVIDIA profile..."),
            tr("Your old driver settings are back."),
        )

    def _run_nvidia(self, work: Callable[..., nvidia.DriverProfile], label: str, done: str) -> None:
        self.nvidia_box.setEnabled(False)

        def _finish(profile: nvidia.DriverProfile) -> None:
            self.nvidia_box.setEnabled(True)
            self._show_profile(profile)
            QMessageBox.information(self, tr("NVIDIA profile"), done)

        def _failed(_exc: Exception) -> None:
            self.nvidia_box.setEnabled(True)
            self.refresh()

        self.win._run_bg(work, _finish, label, with_progress=True, on_err=_failed)

    def _show_profile(self, profile: nvidia.DriverProfile | None) -> None:
        if profile is not None and (self._profile is None or profile.values != self._profile.values):
            self._choose(profile)
        self._profile = profile
        self.nvidia_box.setVisible(profile is not None)
        if profile is None:
            self.lbl_nvidia.setText(tr("No active NVIDIA graphics card was found, so there is nothing to set here."))
            return
        on, off = tr("on"), tr("off")
        cap = int(profile.values.get(nvidia.FPS_CAP) or 0)
        self.lbl_nvidia.setText(
            tr(
                "Set now: 16x filtering {aniso}, Fast V-Sync {fast}, frame rate limit {cap}.",
                aniso=on if profile.has(nvidia.wanted_settings(True, False, None)) else off,
                fast=on if profile.has(nvidia.wanted_settings(False, True, None)) else off,
                cap=tr("{fps} FPS", fps=cap) if cap else off,
            )
        )
        self.btn_nvidia_undo.setEnabled(nvidia.can_undo())

    def _choose(self, profile: nvidia.DriverProfile) -> None:
        """Show what the profile holds, so that pressing Apply changes nothing by surprise."""
        changed_here = nvidia.can_undo()
        if changed_here:  # otherwise both stay ticked, as a suggestion
            self.chk_aniso.setChecked(profile.has(nvidia.wanted_settings(True, False, None)))
            self.chk_fast.setChecked(profile.has(nvidia.wanted_settings(False, True, None)))
        cap = int(profile.values.get(nvidia.FPS_CAP) or 0)
        if cap > nvidia.SAFE_CAPS[-1]:
            self.spin_cap.setValue(cap)
            self.rad_higher.setChecked(True)
        elif cap or changed_here:
            self.rad_caps.get(cap, self.rad_none).setChecked(True)

    def _show_game_vsync(self, vsync_on: bool | None = None) -> None:
        self.game_vsync_row.setVisible(self._game_vsync_on() if vsync_on is None else vsync_on)
        if self.win._is_easy():
            how, button = tr("To go past it, turn on Fast Framerate in Game look."), tr("Open Game look")
        else:
            how, button = tr("To go past it, set iPresentInterval to 0 in INI tweaks."), tr("Open INI tweaks")
        self.lbl_game_vsync.setText(tr("The game's own V-Sync is on and holds the frame rate back.") + " " + how)
        self.btn_game_vsync.setText(button)

    def _game_vsync_on(self, custom_path: Path | None = None) -> bool:
        """The game's own V-Sync is on unless one of its two settings files turns it off."""
        custom = custom_path if custom_path is not None else Path(self.win.cfg.ini_path)
        for path in (prefs_ini_for_custom(custom), custom):
            try:
                value = get_ini_value(parse_ini_sections(path), "Display", "iPresentInterval", "") if path.is_file() else ""
            except (OSError, ValueError):
                value = ""
            if value.strip():
                return value.strip() != "0"
        return True

    # ── Shader caches ───────────────────────────────────────────────────────

    def _build_caches(self) -> None:
        lay = self._card(
            tr("Shader caches"),
            tr(
                "Clearing them can help with graphics errors and frees disk space. All your games share them. Windows and the "
                "driver build them again while you play, so games can start slower and stutter more at first."
            ),
        )
        self.lbl_caches = QLabel(tr("Looking for shader caches..."))
        lay.addWidget(self.lbl_caches)
        self.chk_caches: dict[str, QCheckBox] = {}
        for name in ("DirectX", "NVIDIA", "AMD"):
            box = QCheckBox(name)
            box.hide()
            box.toggled.connect(self._sync_caches)
            self.chk_caches[name] = box
            lay.addWidget(box)
        row = QHBoxLayout()
        self.btn_caches = self._button(tr("Clear chosen caches"), self._clear_caches, "easyPickBtn")
        self.btn_caches.setEnabled(False)
        row.addWidget(self.btn_caches)
        row.addStretch(1)
        row.addWidget(self._source(shader_cache.SOURCE_URL))
        lay.addLayout(row)

    def _show_caches(self, caches: list[shader_cache.CacheInfo]) -> None:
        self._caches = {cache.name: cache for cache in caches}
        self.lbl_caches.setVisible(not caches)
        self.lbl_caches.setText(tr("No shader caches were found."))
        for name, box in self.chk_caches.items():
            cache = self._caches.get(name)
            box.setVisible(cache is not None)
            if cache is None:
                box.setChecked(False)
                continue
            label = "DirectX (D3DSCache)" if name == "DirectX" else name
            box.setText(tr("{name}: {size} in {count} {count|file|files}", name=label, size=_size(cache.size), count=cache.files))
        self._sync_caches()

    def _chosen_caches(self) -> list[shader_cache.CacheInfo]:
        return [cache for name, cache in self._caches.items() if self.chk_caches[name].isChecked()]

    def _sync_caches(self) -> None:
        self.btn_caches.setEnabled(bool(self._chosen_caches()))

    def _clear_caches(self) -> None:
        chosen = self._chosen_caches()
        if not chosen or not self.win._game_closed():
            return
        ans = QMessageBox.question(
            self,
            tr("Clear shader caches?"),
            tr(
                "This deletes {size} of shader caches: {names}.\n\nClose your other games first. The files can't be brought back, "
                "but Windows and the driver make new ones by themselves.",
                size=_size(sum(cache.size for cache in chosen)),
                names=", ".join(cache.name for cache in chosen),
            ),
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        def _done(result: shader_cache.PurgeResult) -> None:
            text = tr("Removed {size} of shader caches.", size=_size(result.size)) if result.files else tr("No files could be removed.")
            if result.in_use:
                text += "\n\n" + tr(
                    "{count} {count|file is|files are} in use by other programs and stayed. Restart the computer and try again to "
                    "remove {count|it|them} too.",
                    count=result.in_use,
                )
            QMessageBox.information(self, tr("Shader caches"), text)
            self.refresh()

        self.win._run_bg(lambda: shader_cache.clear_caches(chosen), _done, tr("Clearing shader caches..."))

    # ── Overlays ────────────────────────────────────────────────────────────

    def _build_overlays(self) -> None:
        lay = self._card(
            tr("Turn off overlays"),
            tr("Overlays draw over the game. They can cost frames and make it crash, so turn off the ones you don't need."),
        )
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        self.lbl_overlays: list[tuple[QLabel, tuple[str, ...]]] = []
        for row, (name, programs, how, url) in enumerate(_overlays()):
            top = Qt.AlignmentFlag.AlignTop
            grid.addWidget(QLabel(name), row, 0, top)
            grid.addWidget(_muted(how), row, 1, top)
            state = QLabel(tr("Running now"))
            state.setObjectName("dirtyBadge")
            state.hide()
            self.lbl_overlays.append((state, programs))
            grid.addWidget(state, row, 2, top)
            grid.addWidget(self._source(url), row, 3, top)
        lay.addLayout(grid)

    # ── Timer ───────────────────────────────────────────────────────────────

    def _build_timer(self) -> None:
        reach = system_timer.reach()
        lay = self._card(
            tr("0.5 ms system timer"),
            tr(
                "Asks Windows for its finest timer step. It uses more power and can slow the whole computer down. We found no "
                "measurement that shows more frames or less stutter, so compare the game with it on and off."
            ),
        )
        self.chk_timer = QCheckBox(tr("Use 0.5 ms while Fallout 76 runs and OwlManager76 is open"))
        self.chk_timer.setChecked(self.win.cfg.fine_timer and reach != "self")
        self.chk_timer.setEnabled(reach != "self")
        self.chk_timer.toggled.connect(self._toggle_timer)
        lay.addWidget(self.chk_timer)
        self.lbl_timer = _muted()
        lay.addWidget(self.lbl_timer)
        row = QHBoxLayout()
        self.btn_timer = self._button("", self._toggle_shared_timer)
        self.btn_timer.setVisible(reach == "switch")
        row.addWidget(self.btn_timer)
        row.addStretch(1)
        row.addWidget(self._source(system_timer.SOURCE_URL))
        lay.addLayout(row)
        self._show_timer()

    def _show_timer(self, reach: str | None = None, shared: bool | None = None) -> None:
        reach = system_timer.reach() if reach is None else reach
        if reach == "self":
            text = tr(
                "This Windows version gives every program its own timer step, so OwlManager76 can't change it for the game. "
                "It works on Windows 11 and on Windows 10 older than version 2004."
            )
        elif reach == "switch":
            shared = system_timer.shared_requests_on() if shared is None else shared
            text = (
                tr("The Windows setting is on. It counts from the next restart of the computer.")
                if shared
                else tr("On Windows 11 the game only gets this step after you turn on a Windows setting and restart the computer.")
            )
            self.btn_timer.setText(tr("Turn the Windows setting off") if shared else tr("Turn the Windows setting on"))
        else:
            text = tr("On this Windows version it reaches the game right away.")
        self.lbl_timer.setText(text)

    def _toggle_timer(self, on: bool) -> None:
        self.win.cfg.fine_timer = on
        save_config(self.win.cfg)
        self.game_changed(self.win._game_running)

    def _toggle_shared_timer(self) -> None:
        on = not system_timer.shared_requests_on()
        if on:
            text = tr(
                "This lets every program that asks for a finer timer change it for the whole computer, the way older Windows "
                "versions did. It can use more power. You can turn it off here again.\n\nWindows asks for permission next. "
                "Turn it on?"
            )
            if QMessageBox.question(self, tr("Change a Windows setting?"), text) != QMessageBox.StandardButton.Yes:
                return

        def _done(_result: object) -> None:
            self._show_timer()
            QMessageBox.information(self, tr("0.5 ms system timer"), tr("Restart the computer for the change to count."))

        self.win._run_bg(lambda: system_timer.set_shared_requests(on), _done, tr("Changing the Windows setting..."))

    def game_changed(self, running: bool) -> None:
        """Hold the timer request only while the game runs."""
        if not _ON_WINDOWS:
            return
        wanted = running and self.win.cfg.fine_timer and system_timer.reach() != "self"
        if wanted == self.request.active:
            return
        try:
            self.request.set(wanted)
            emit("INFO", f"0.5 ms timer request: {'on' if wanted else 'off'}, step now {system_timer.current_ms()} ms")
        except OSError as exc:
            emit_exception("0.5 ms timer request failed", exc)

    # ── State ───────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        """Read the current state asynchronously so switching to this view never stalls the UI thread."""
        if self._reading:
            return
        self._reading = True
        on_win = _ON_WINDOWS
        exe = self._exe() if on_win else ""
        ini_path = Path(self.win.cfg.ini_path) if on_win else None

        def _read() -> tuple[
            set[str],
            str | None,
            bool | None,
            bool | None,
            nvidia.DriverProfile | None | Exception,
            list[shader_cache.CacheInfo] | None,
        ]:
            names = process_names()
            if not on_win:
                return names, None, None, None, None, None
            reach = system_timer.reach()
            shared = system_timer.shared_requests_on() if reach == "switch" else None
            vsync_on = self._game_vsync_on(ini_path)
            try:
                profile: nvidia.DriverProfile | None | Exception = nvidia.read_profile(exe)
            except (nvidia.NvidiaError, OSError) as exc:
                emit_exception("Reading the NVIDIA profile failed", exc)
                profile = exc
            return names, reach, shared, vsync_on, profile, shader_cache.find_caches()

        def _show(
            result: tuple[
                set[str],
                str | None,
                bool | None,
                bool | None,
                nvidia.DriverProfile | None | Exception,
                list[shader_cache.CacheInfo] | None,
            ],
        ) -> None:
            self._reading = False
            names, reach, shared, vsync_on, profile, caches = result
            for label, programs in self.lbl_overlays:
                label.setVisible(any(program in names for program in programs))
            if not on_win:
                return
            self._show_timer(reach=reach, shared=shared)
            self._show_game_vsync(vsync_on=vsync_on)
            if isinstance(profile, Exception):
                self.nvidia_box.hide()
                self.lbl_nvidia.setText(str(profile))
            else:
                self._show_profile(profile)
            if caches is not None:
                self._show_caches(caches)

        def _failed(exc: Exception) -> None:
            self._reading = False
            emit_exception("Reading the performance settings failed", exc)

        self.win.runner.start(_read, _show, _failed)
