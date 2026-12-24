"""Take the app pictures shown on f76.online: the start screen and the "What's new" windows, in both languages.

    python scripts/make_site_screens.py            write site/assets/screenshots/

Runs without a screen. The windows are the real ones with sample data, except that the mod browser asks
Nexus Mods for its current list, so it needs a connection. Run it again when one of these windows changes.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

_HOME = tempfile.TemporaryDirectory(prefix="owl_screens_")
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR="2", OWLMANAGER_HOME=_HOME.name)
os.environ.pop("NEXUS_API_KEY", None)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image
from PyQt6.QtCore import QEvent, QRect
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QWidget

from owlmanager76 import game_guard, nvidia_profile, performance_ui, qt_gui, shader_cache, sound_ui, system_timer
from owlmanager76.config import AppConfig, GameProfile
from owlmanager76.i18n import set_language, tr
from owlmanager76.ini_manager import parse_ini_sections
from owlmanager76.loading_screen import LoadingScreen
from owlmanager76.mod_updates import DatabaseStatus, InstalledMod, ModUpdate, ModUpdateReport, NexusFile
from owlmanager76.mod_updates_ui import UpdatesDialog
from owlmanager76.nexus_api import browse_mods
from owlmanager76.nvidia_profile import ANISO_LEVEL, ANISO_MODE, FPS_CAP, VSYNC, DriverProfile
from owlmanager76.preset_dialog import PresetDialog
from owlmanager76.qt_i18n import install_qt_translation
from owlmanager76.shader_cache import CacheInfo
from owlmanager76.sound_routes import Device, SoundSettings
from owlmanager76.sound_ui import SoundDialog

OUT = ROOT / "site" / "assets" / "screenshots"
WIDTH, HEIGHT = 900, 594  # the frame on the page has this shape
CONTENT = QRect(220, 50, 900, 594)  # the main window without its menu and bottom bar
OUTPUTS = [Device("spk", "Headset", True), Device("c", "CABLE Input (VB-Audio Virtual Cable)")]
INPUTS = [Device("mic", "Headset", True), Device("co", "CABLE Output (VB-Audio Virtual Cable)")]


class _Now:
    """Runs background work at once, so the picture shows its result."""

    def start(self, fn, on_ok, on_err, on_progress=None) -> None:
        on_ok(fn(lambda *_args: None) if on_progress else fn())


def _settle(app: QApplication, rounds: int = 6) -> None:
    for _ in range(rounds):
        app.processEvents()


def _save(shot: QPixmap, name: str, lang: str, width: int = 1500) -> None:
    raw = shot.toImage().convertToFormat(shot.toImage().Format.Format_RGB888)
    data = raw.constBits().asstring(raw.sizeInBytes())
    img = Image.frombuffer("RGB", (raw.width(), raw.height()), data, "raw", "RGB", raw.bytesPerLine(), 1)
    img = img.resize((width, round(img.height * width / img.width)), Image.Resampling.LANCZOS)
    path = OUT / f"{name}{'-pl' if lang == 'pl' else ''}.webp"
    img.save(path, "WEBP", quality=82, method=6)
    print(f"{path.relative_to(ROOT)}: {img.width} x {img.height}, {path.stat().st_size // 1024} KB")


def _grab(app: QApplication, widget: QWidget, size: tuple[int, int] = (WIDTH, HEIGHT), crop: QRect | None = None) -> QPixmap:
    widget.resize(*size)
    widget.show()
    _settle(app)
    return widget.grab(crop) if crop else widget.grab()


def _window(app: QApplication, lang: str, mode: str) -> qt_gui.OwlManager76Window:
    """The main window with a game that was found and six mods that are on."""
    game = Path(_HOME.name) / f"game-{lang}-{mode}"
    data = game / "Data"
    data.mkdir(parents=True)
    names = [f"Mod{n}.ba2" for n in range(1, 7)]
    for name in names:
        (data / name).write_bytes(b"BTDX")
    (data / "SeventySix.esm").write_bytes(b"TES4")  # what the app looks for
    ini = game / "Fallout76Custom.ini"
    ini.write_text(f"[Archive]\nsResourceIndexFileList={', '.join(names)}\n", encoding="utf-8")
    (game / "Fallout76Prefs.ini").write_text("[Display]\niPresentInterval=1\n", encoding="utf-8")
    profile = GameProfile(id="main", name="Główna postać" if lang == "pl" else "Main character", edition="steam", game_data_dir=str(data), ini_path=str(ini))
    cfg = AppConfig(
        game_data_dir=str(data), ini_path=str(ini), theme="dark", ui_mode=mode, language=lang, language_asked=True,
        update_consent_asked=True, support_ask=False, profiles=[profile], active_profile_id="main",
    )
    with mock.patch.object(qt_gui, "load_config", return_value=cfg), mock.patch.object(qt_gui.OwlManager76Window, "_run_browse"):
        win = qt_gui.OwlManager76Window(app)
    win.runner = _Now()
    return win


def _updates(lang: str) -> ModUpdateReport:
    def update(mod_id: int, name: str, old: str, new: str, uploaded: int) -> ModUpdate:
        installed = NexusFile(1, name, old, "OLD_VERSION")
        return ModUpdate(mod_id, name, installed, NexusFile(2, name, new, "MAIN", uploaded), True)

    sample = (
        ("Example map mod", "Example menu mod", "Example texture mod") if lang == "en"
        else ("Przykładowy mod mapy", "Przykładowy mod menu", "Przykładowy mod tekstur")
    )
    updates = [
        update(3231, "BetterFishing", "0.2", "0.3", 1797768000),
        update(1, sample[0], "1.4", "1.5", 1797595200),
        update(2, sample[1], "2.0", "2.1", 1797336000),
        update(3, sample[2], "3.1", "4.0", 1796904000),
    ]
    return ModUpdateReport(updates, checked=14, database=DatabaseStatus("2026-12-20T00:00:00+00:00", 37))


def _start_picture(app: QApplication, loading: QWidget) -> QPixmap:
    """The loading screen in the middle of an empty desktop."""
    art = loading.grab()
    out = QPixmap(WIDTH * 2, HEIGHT * 2)
    out.fill(QColor("#173a69"))
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    width = round(out.width() * 0.86)
    height = round(width * art.height() / art.width())
    painter.drawPixmap(QRect((out.width() - width) // 2, (out.height() - height) // 2, width, height), art)
    painter.end()
    return out


def take(app: QApplication, lang: str) -> None:
    set_language(lang)
    install_qt_translation(app)
    easy = _window(app, lang, "easy")
    _save(_grab(app, easy, (1233, 811)), "start", lang, 1850)

    easy._select_view("performance")
    _save(_grab(app, easy, (1120, 760), CONTENT), "new-performance", lang)

    preset = ROOT / "presets" / "featured_all_optimizations.ini"
    dialog = PresetDialog(easy, preset, parse_ini_sections(preset))
    _save(_grab(app, dialog, (WIDTH, 860), QRect(0, 0, WIDTH, HEIGHT)), "new-presets", lang)

    easy._mod_update_report = _updates(lang)
    _save(_grab(app, UpdatesDialog(easy), (800, 528)), "new-updates", lang)

    _save(_grab(app, SoundDialog(easy), (780, 515)), "new-sound", lang)

    loading = LoadingScreen("valley")
    loading.step(tr("Starting..."), 64)
    _save(_start_picture(app, loading), "new-start", lang)

    advanced = _window(app, lang, "advanced")
    with mock.patch.object(qt_gui, "browse_mods", browse_mods):
        advanced._select_view("browse")
        advanced.browse_sort.setCurrentText("Most Downloaded")
        _save(_grab(app, advanced, (1120, 760), CONTENT), "new-browse", lang)
    for win in (easy, advanced):
        win.close()
        win.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def main() -> int:
    app = QApplication([])
    from owlmanager76.qt_theme import load_app_fonts

    load_app_fonts()
    driver = DriverProfile("Fallout 76", True, values={ANISO_MODE: "1", ANISO_LEVEL: "16", VSYNC: str(0x18888888), FPS_CAP: "122"})
    client = mock.Mock()
    client.request.return_value = None
    client.autostart_enabled.return_value = True
    with (
        mock.patch.object(qt_gui, "save_config"),
        mock.patch.object(performance_ui, "save_config"),
        mock.patch.object(performance_ui, "_ON_WINDOWS", True),
        mock.patch.object(performance_ui, "process_names", set),
        mock.patch.object(game_guard, "process_names", set),
        mock.patch.object(system_timer, "reach", lambda: "switch"),
        mock.patch.object(system_timer, "shared_requests_on", lambda: False),
        mock.patch.object(nvidia_profile, "read_profile", lambda _exe: driver),
        mock.patch.object(nvidia_profile, "can_undo", lambda: True),
        mock.patch.object(shader_cache, "find_caches", lambda: [CacheInfo("DirectX", [], 312, 1_400_000_000), CacheInfo("NVIDIA", [], 2041, 3_970_000_000)]),
        mock.patch.object(sound_ui, "list_devices", lambda: (OUTPUTS, INPUTS)),
        mock.patch.object(sound_ui, "load_settings", SoundSettings),
        mock.patch.object(sound_ui, "sound_client", client),
    ):
        for lang in ("en", "pl"):
            take(app, lang)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
