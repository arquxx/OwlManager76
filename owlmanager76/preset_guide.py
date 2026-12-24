"""Plain descriptions of the built-in presets, and the list of what a preset changes."""

from __future__ import annotations

from dataclasses import dataclass

from .i18n import N_
from .ini_explanations import SOURCES, Explanation, Source, explain
from .ini_manager import get_ini_value


@dataclass(frozen=True)
class PresetGuide:
    icon: str
    title: str
    summary: str
    good_for: str
    effects: tuple[str, ...]
    know: tuple[str, ...]


_LIGHTER = N_("Turns off light shafts, ambient occlusion, motion blur, depth of field and lens flare.")
_SHADOWS = N_("Uses lighter shadows and draws grass over a shorter distance.")
_INTRO = N_("Skips the intro video and the news window.")
_FADE = N_("Shortens the black screen after loading.")
_FOV = N_("Sets the field of view to 100.")
_MOUSE = N_("Turns mouse acceleration and mouse smoothing off.")
_MENUS = N_("Removes blur, flicker and scan lines from menus and the Pip-Boy.")
_JAGGED = N_("Edges look jagged, because the preset turns anti-aliasing off.")
_VSYNC = N_("VSync is turned off. Set an FPS limit in your graphics card's settings.")
_REPLACES_INPUT = N_("Replaces your mouse and controller sensitivity, and turns controller vibration off.")
_REPLACES_COLORS = N_("Replaces your HUD and Pip-Boy colors.")
_QUICK_BOY = N_("Switches the Pip-Boy to Quick-Boy mode.")

# Keyed by the preset's file name without .ini
PRESET_GUIDES: dict[str, PresetGuide] = {
    "featured_all_optimizations": PresetGuide(
        "star",
        N_("Featured"),
        N_("The complete setup, aimed at a higher frame rate, a clearer picture and faster loading."),
        N_("Most players who want one preset that covers everything."),
        (_LIGHTER, _SHADOWS, _INTRO, _FADE, _FOV, _MOUSE, _MENUS),
        (_JAGGED, _VSYNC, _REPLACES_INPUT, _REPLACES_COLORS, _QUICK_BOY),
    ),
    "owlyyy_performance_fps": PresetGuide(
        "rocket",
        N_("Max FPS"),
        N_("Only the settings aimed at a higher frame rate. Controls and colors stay yours."),
        N_("A slower PC, or a higher frame rate on a fast one."),
        (_LIGHTER, _SHADOWS, _INTRO, _FOV),
        (_JAGGED, _VSYNC),
    ),
    "owlyyy_full_custom": PresetGuide(
        "spark",
        N_("Full Setup"),
        N_("Nearly the same as Featured, without its texture and far landscape settings."),
        N_("Players who want Featured but keep their own texture quality."),
        (_LIGHTER, _SHADOWS, _INTRO, _FADE, _FOV, _MOUSE, _MENUS),
        (_JAGGED, _VSYNC, _REPLACES_INPUT, _REPLACES_COLORS, _QUICK_BOY),
    ),
    "owlyyy_camera_controls_fov": PresetGuide(
        "gamepad",
        N_("Wide View"),
        N_("Camera, mouse, controller and build mode settings. Graphics stay as they are."),
        N_("Players who want direct mouse control and an easier build mode."),
        (
            _MOUSE,
            N_("Stops the camera from circling your character when you stand still."),
            N_("Lets you zoom the map further in and out."),
            N_("Opens C.A.M.P. build mode with the free camera."),
        ),
        (
            _REPLACES_INPUT,
            N_("Asks for a wider view in the [Camera] section, where guides do not list it. If nothing changes, use the field of view slider."),
        ),
    ),
    "owlyyy_visuals_ui_pipboy": PresetGuide(
        "eye",
        N_("Clean Look"),
        N_("A clearer screen: less clutter on the HUD, in menus and under water."),
        N_("Players who want to see more without changing shadows or detail."),
        (
            _MENUS,
            N_("Hides blood on the screen, the power armor HUD and fog near you."),
            N_("Makes water clear when you dive."),
            _FADE,
            N_("Turns subtitles on."),
            _FOV,
        ),
        (
            _REPLACES_COLORS,
            _QUICK_BOY,
            N_("New side and miscellaneous quests no longer start as active."),
        ),
    ),
    "owlyyy_prefs_safe_qol": PresetGuide(
        "shield",
        N_("Safe Defaults"),
        N_("A full Prefs file: graphics, controls, menus and accessibility, saved to your Prefs INI only."),
        N_("Players who want their whole Prefs file set up in one go."),
        (_LIGHTER, _SHADOWS, _FOV, _MOUSE, _MENUS),
        (
            N_("Despite its name, it changes a lot. Look through the list first."),
            N_("Turns on speech-to-text, text-to-speech and spoken emotes."),
            _JAGGED,
            _VSYNC,
            _REPLACES_INPUT,
            _REPLACES_COLORS,
        ),
    ),
}


def guide_for(stem: str) -> PresetGuide | None:
    return PRESET_GUIDES.get(stem.lower())


@dataclass(frozen=True)
class PresetChange:
    section: str
    key: str
    before: str | None  # None when the setting is not in the file yet
    after: str
    explanation: Explanation | None

    @property
    def changes(self) -> bool:
        return self.before != self.after

    @property
    def source(self) -> Source | None:
        return SOURCES[self.explanation.source] if self.explanation else None


_MISSING = "\0"


def preset_changes(
    overrides: dict[str, dict[str, str]], current: dict[str, dict[str, str]]
) -> list[PresetChange]:
    """Compare a preset's settings with the values in the INI file they will be saved to."""
    out: list[PresetChange] = []
    for section, values in overrides.items():
        for key, after in values.items():
            before = get_ini_value(current, section, key, _MISSING)
            out.append(PresetChange(section, key, None if before == _MISSING else before, after, explain(section, key)))
    return out
