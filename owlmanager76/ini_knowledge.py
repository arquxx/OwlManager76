"""Fallout 76 INI rules: defaults, recommended values and thresholds.

What each setting does, and the page that says so, is in ini_explanations.py.
"""

from __future__ import annotations

from dataclasses import dataclass

from .ini_explanations import explain


@dataclass(frozen=True)
class IniRule:
    default: str
    recommended: str
    kind: str  # "eq" | "range" | "max" | "min" | "empty" | "nonempty" | "info"
    target: str = ""
    min_val: float | None = None
    max_val: float | None = None
    warn_high: float | None = None
    warn_low: float | None = None
    risk_if_ne: bool = False  # True -> mismatch is RISK instead of WARN


# Keyed by (section_lower, key_lower)
INI_RULES: dict[tuple[str, str], IniRule] = {
    # [Archive]
    ("archive", "binvalidateolderfiles"): IniRule(
        "0", "1", "eq", target="1", risk_if_ne=True,
    ),
    ("archive", "sresourcedatadirsfinal"): IniRule(
        "STRINGS\\", "(empty)", "empty", risk_if_ne=True,
    ),
    ("archive", "sresourceindexfilelist"): IniRule(
        "(none)", "Active mods only", "info",
    ),
    # [BackgroundLoad]
    ("backgroundload", "bbackgroundcellloads"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("backgroundload", "busebackgroundfileloader"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("backgroundload", "busemultithreadedfacegen"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("backgroundload", "busemultithreadedtrees"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("backgroundload", "bselectivepurgeunusedonfasttravel"): IniRule(
        "1", "1", "eq", target="1",
    ),
    # [Camera]
    ("camera", "defaultworldfov"): IniRule(
        "70", "90–100", "range", min_val=85, max_val=105, warn_low=70, warn_high=120,
    ),
    ("camera", "fdefault1stpersonfov"): IniRule(
        "80", "90–100", "range", min_val=85, max_val=105, warn_low=70, warn_high=120,
    ),
    ("camera", "f3rdpersonaimfov"): IniRule(
        "70", "90–115", "range", min_val=80, max_val=115, warn_high=130,
    ),
    ("camera", "bdisableautovanitymode"): IniRule(
        "0", "1", "eq", target="1",
    ),
    ("camera", "fselfiemoderange"): IniRule(
        "1000", "1000–10000", "range", min_val=500, max_val=50000,
    ),
    # [Controls]
    ("controls", "bmouseacceleration"): IniRule(
        "1", "0", "eq", target="0",
    ),
    ("controls", "bforceignoresmoothness"): IniRule(
        "0", "1", "eq", target="1",
    ),
    ("controls", "fironsightspitchspeedratio"): IniRule(
        "0.8", "1", "range", min_val=0.8, max_val=1.2,
    ),
    ("controls", "fironsightspitchspeedratiomult"): IniRule(
        "1", "1", "range", min_val=0.5, max_val=1.5,
    ),
    ("controls", "balwaysrunbydefault"): IniRule(
        "1", "1", "eq", target="1",
    ),
    # [Culling]
    ("culling", "bmultithreadedlodculling"): IniRule(
        "1", "1", "eq", target="1",
    ),
    # [Decals]
    ("decals", "umaxdecals"): IniRule(
        "100", "50–150", "range", min_val=0, max_val=200, warn_high=400,
    ),
    ("decals", "umaxskindecals"): IniRule(
        "32", "16–40", "range", min_val=0, max_val=60, warn_high=120,
    ),
    # [Display]
    ("display", "isize w"): IniRule(
        "1920", "Monitor width", "range", min_val=640, max_val=7680, warn_low=1280, warn_high=7680,
    ),
    ("display", "isize h"): IniRule(
        "1080", "Monitor height", "range", min_val=480, max_val=4320, warn_low=720, warn_high=4320,
    ),
    ("display", "bfull screen"): IniRule(
        "0", "0 (borderless) or 1", "info",
    ),
    ("display", "bborderless"): IniRule(
        "1", "1 (with bFull Screen=0)", "info",
    ),
    ("display", "bmaximizewindow"): IniRule(
        "0", "0", "eq", target="0",
    ),
    ("display", "btopmostwindow"): IniRule(
        "0", "0", "eq", target="0",
    ),
    ("display", "ipresentinterval"): IniRule(
        "1", "0 (with cap)", "eq", target="0",
    ),
    ("display", "fdefaultworldfov"): IniRule(
        "70", "90–100", "range", min_val=85, max_val=105, warn_low=70, warn_high=120,
    ),
    ("display", "fdefault1stpersonfov"): IniRule(
        "80", "90–100", "range", min_val=85, max_val=105, warn_low=70, warn_high=120,
    ),
    ("display", "fshadowdistance"): IniRule(
        "120000", "20000–65536", "range", min_val=10000, max_val=66000, warn_high=100000,
    ),
    ("display", "fdirshadowdistance"): IniRule(
        "120000", "20000–60000", "range", min_val=10000, max_val=60000, warn_high=90000,
    ),
    ("display", "ishadowmapresolution"): IniRule(
        "2048", "1024–2048", "range", min_val=512, max_val=2048, warn_high=4096,
    ),
    ("display", "fsunupdatethreshold"): IniRule(
        "2.0", "0.2–0.5", "range", min_val=0.1, max_val=0.6, warn_high=1.5,
    ),
    ("display", "uiorthoshadowfilter"): IniRule(
        "1", "3", "eq", target="3",
    ),
    ("display", "uishadowfilter"): IniRule(
        "3", "3", "eq", target="3",
    ),
    ("display", "imaxanisotropy"): IniRule(
        "16", "16", "range", min_val=8, max_val=16,
    ),
    ("display", "bsaoenable"): IniRule(
        "1", "0 (FPS) / 1", "range", min_val=0, max_val=1,
    ),
    ("display", "bvolumetriclightingenable"): IniRule(
        "1", "0 (FPS)", "eq", target="0",
    ),
    ("display", "ivolumetriclightingquality"): IniRule(
        "2", "0–1", "max", max_val=1, warn_high=2,
    ),
    ("display", "bactorselfshadowing"): IniRule(
        "1", "0", "eq", target="0",
    ),
    ("display", "itexmipmapskip"): IniRule(
        "0", "0", "range", min_val=0, max_val=1, warn_high=2,
    ),
    ("display", "fdepthoffieldwst"): IniRule(
        "1.0", "0", "eq", target="0",
    ),
    ("display", "bmultithreadedrendering"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("display", "bmultithreadedaccumulation"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("display", "bshadercache"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("display", "busepreculledobjects"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("display", "busecombinedobjects"): IniRule(
        "1", "1", "eq", target="1", risk_if_ne=True,
    ),
    ("display", "bshowcorpsehighlighting"): IniRule(
        "1", "1", "eq", target="1",
    ),
    # [General]
    ("general", "sintrosequence"): IniRule(
        "BGSLogo.bik", "(empty)", "empty",
    ),
    ("general", "umainmenudelaybeforeallowskip"): IniRule(
        "5", "0", "eq", target="0",
    ),
    ("general", "bskipsplash"): IniRule(
        "0", "1", "eq", target="1",
    ),
    ("general", "balwaysactive"): IniRule(
        "0", "1", "eq", target="1",
    ),
    ("general", "busethreadedai"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("general", "busethreadedblood"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("general", "busethreadedmorpher"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("general", "busethreadedparticlesystem"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("general", "busethreadedtextures"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("general", "busethreadedmeshes"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("general", "busethreadedlod"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("general", "benablestorymanagerlogging"): IniRule(
        "0", "0", "eq", target="0", risk_if_ne=True,
    ),
    ("general", "binvalidateolderfiles"): IniRule(
        "0", "1", "eq", target="1",
    ),
    ("general", "inumhwthreads"): IniRule(
        "4", "CPU threads (8–16)", "range", min_val=4, max_val=32, warn_low=2,
    ),
    ("general", "ugridstoload"): IniRule(
        "5", "5", "eq", target="5", risk_if_ne=True,
    ),
    # [Grass]
    ("grass", "ballowcreategrass"): IniRule(
        "1", "0 (FPS) / 1", "range", min_val=0, max_val=1,
    ),
    ("grass", "imingrasssize"): IniRule(
        "20", "28–60", "range", min_val=20, max_val=80,
    ),
    ("grass", "fgrassstartfadedistance"): IniRule(
        "7000", "2000–5000", "range", min_val=0, max_val=7000, warn_high=12000,
    ),
    # [HAVOK]
    ("havok", "fmaxtime"): IniRule(
        "0.0166", "0.0083–0.0166", "range", min_val=0.0069, max_val=0.0167, warn_low=0.004, warn_high=0.033,
    ),
    ("havok", "inumthreads"): IniRule(
        "2", "2–4", "range", min_val=1, max_val=4,
    ),
    # [ImageSpace]
    ("imagespace", "bdodepthoffield"): IniRule(
        "1", "0", "eq", target="0",
    ),
    ("imagespace", "bdynamicdepthoffield"): IniRule(
        "1", "0", "eq", target="0",
    ),
    ("imagespace", "bmbenable"): IniRule(
        "1", "0", "eq", target="0",
    ),
    ("imagespace", "blensflare"): IniRule(
        "1", "0", "eq", target="0",
    ),
    ("imagespace", "bdoradialblur"): IniRule(
        "1", "0", "eq", target="0",
    ),
    ("imagespace", "bdoambientocclusion"): IniRule(
        "1", "0 (FPS)", "eq", target="0",
    ),
    ("imagespace", "bscreenspacebokeh"): IniRule(
        "1", "0", "eq", target="0",
    ),
    # [Interface]
    ("interface", "bshowcompass"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("interface", "ffadetoblackfadeseconds"): IniRule(
        "1.0", "0.05–0.25", "max", max_val=0.35, warn_high=1.0,
    ),
    ("interface", "funlockdoordelay"): IniRule(
        "0.5", "0.01–0.1", "max", max_val=0.2,
    ),
    ("interface", "fplayerafktimeoutsec"): IniRule(
        "1800", "1800–7200", "range", min_val=600, max_val=7200,
    ),
    # [InterfaceFX]
    ("interfacefx", "benableflickermenus"): IniRule(
        "1", "0", "eq", target="0",
    ),
    ("interfacefx", "benablescanlinesmenus"): IniRule(
        "1", "0", "eq", target="0",
    ),
    ("interfacefx", "benablescanlinespipboy"): IniRule(
        "1", "0", "eq", target="0",
    ),
    ("interfacefx", "fblurradiusmenus"): IniRule(
        "2.0", "0", "eq", target="0",
    ),
    # [LOD]
    ("lod", "flodfadeoutmultactors"): IniRule(
        "6", "10–15", "range", min_val=5, max_val=15, warn_high=25,
    ),
    ("lod", "flodfadeoutmultobjects"): IniRule(
        "5", "5–10", "range", min_val=3, max_val=12, warn_high=20,
    ),
    ("lod", "flodfadeoutmultitems"): IniRule(
        "3", "4–8", "range", min_val=2, max_val=10,
    ),
    # [MAIN]
    ("main", "bsaveontravel"): IniRule(
        "1", "1", "eq", target="1",
    ),
    ("main", "benablepowerarmorhud"): IniRule(
        "1", "0 (clean HUD)", "range", min_val=0, max_val=1,
    ),
    # [MapMenu]
    ("mapmenu", "fmapmaxzoomscale"): IniRule(
        "1.0", "1.5–2.5", "range", min_val=1.0, max_val=3.0,
    ),
    # [Papyrus]
    ("papyrus", "benablelogging"): IniRule(
        "0", "0", "eq", target="0", risk_if_ne=True,
    ),
    ("papyrus", "benabletrace"): IniRule(
        "0", "0", "eq", target="0", risk_if_ne=True,
    ),
    ("papyrus", "benableprofiling"): IniRule(
        "0", "0", "eq", target="0", risk_if_ne=True,
    ),
    ("papyrus", "bloaddebuginformation"): IniRule(
        "0", "0", "eq", target="0", risk_if_ne=True,
    ),
    ("papyrus", "fupdatebudgetms"): IniRule(
        "1.2", "0.4–1.4", "range", min_val=0.3, max_val=1.6, warn_high=2.5,
    ),
    # [Particles]
    ("particles", "imaxdesired"): IniRule(
        "750", "400–750", "range", min_val=200, max_val=750, warn_high=1200,
    ),
    # [Pipboy]
    ("pipboy", "bquickboymode"): IniRule(
        "0", "1", "eq", target="1",
    ),
    ("pipboy", "benableflickerpipboy"): IniRule(
        "1", "0", "eq", target="0",
    ),
    ("pipboy", "fscanlinescalepipboy"): IniRule(
        "1", "0", "eq", target="0",
    ),
    ("pipboy", "fpipboyeffectcolorr"): IniRule(
        "0.10", "0.0–1.0", "range", min_val=0.0, max_val=1.0,
    ),
    ("pipboy", "fpipboyeffectcolorg"): IniRule(
        "1.00", "0.0–1.0", "range", min_val=0.0, max_val=1.0,
    ),
    ("pipboy", "fpipboyeffectcolorb"): IniRule(
        "0.09", "0.0–1.0", "range", min_val=0.0, max_val=1.0,
    ),
    # [SaveGame]
    ("savegame", "fsavegamefadeinduration"): IniRule(
        "0.5", "0.001–0.1", "max", max_val=0.2,
    ),
    # [ScreenSplatter]
    ("screensplatter", "bbloodsplatterenabled"): IniRule(
        "1", "0", "eq", target="0",
    ),
    # [Water]
    ("water", "busewaterhires"): IniRule(
        "1", "1 (or 0 FPS)", "range", min_val=0, max_val=1,
    ),
    ("water", "umaxexteriorwaterreflections"): IniRule(
        "2", "1–2", "max", max_val=2, warn_high=4,
    ),
    ("water", "fnearwaterfogamount"): IniRule(
        "0.5", "0", "eq", target="0",
    ),
    # [Weather]
    ("weather", "bfogenabled"): IniRule(
        "1", "0 (clarity)", "range", min_val=0, max_val=1,
    ),
    ("weather", "irainocclusionmapresolution"): IniRule(
        "512", "256–512", "max", max_val=512, warn_high=1024,
    ),
    # [Workshop]
    ("workshop", "bworkshopstartinfreecamera"): IniRule(
        "0", "1", "eq", target="1",
    ),
    ("workshop", "bworkshopfreecamerastartatpreviousfreecameralocation"): IniRule(
        "0", "1", "eq", target="1",
    ),
    # [Logging]
    ("logging", "buseloggingthread"): IniRule(
        "0", "0", "eq", target="0",
    ),
}


def lookup_rule(section: str, key: str) -> IniRule | None:
    return INI_RULES.get((section.strip().lower(), key.strip().lower()))


def evaluate_ini_status(section: str, key: str, current_value: str) -> tuple[str, str, str]:
    """Return (status, recommended_display, description) for a section/key/value.

    The description is empty when no reliable source explains the setting.

    Status values: OPTIMAL | DEFAULT | WARN | RISK | CUSTOM
    """
    entry = explain(section, key)
    description = entry.text if entry else ""
    rule = lookup_rule(section, key)
    if rule is None:
        return "CUSTOM", "", description

    val = current_value.strip()
    if rule.kind == "info":
        return "OPTIMAL", rule.recommended, description

    if rule.kind == "empty":
        if val == "":
            return "OPTIMAL", rule.recommended, description
        if val.lower() == rule.default.lower():
            return ("RISK" if rule.risk_if_ne else "DEFAULT"), rule.recommended, description
        return ("RISK" if rule.risk_if_ne else "WARN"), rule.recommended, description

    if rule.kind == "eq":
        # Numeric equivalence check so '0', '0.0', '0.0000' all match '0'
        eq = val.lower() == rule.target.lower()
        if not eq:
            try:
                eq = abs(float(val) - float(rule.target)) < 1e-4
            except ValueError:
                pass
        if eq:
            return "OPTIMAL", rule.recommended, description
        if rule.risk_if_ne:
            return "RISK", rule.recommended, description
        if val.lower() == rule.default.lower():
            return "DEFAULT", rule.recommended, description
        return "WARN", rule.recommended, description

    # Numeric threshold rules (range / min / max)
    try:
        num = float(val.rstrip("fF"))
    except ValueError:
        return "WARN", rule.recommended, description

    if rule.kind == "range":
        if rule.warn_high is not None and num > rule.warn_high:
            return "WARN", rule.recommended, description
        if rule.warn_low is not None and num < rule.warn_low:
            return "WARN", rule.recommended, description
        lo_ok = rule.min_val is None or num >= rule.min_val
        hi_ok = rule.max_val is None or num <= rule.max_val
        if lo_ok and hi_ok:
            return "OPTIMAL", rule.recommended, description
        if val == rule.default:
            return "DEFAULT", rule.recommended, description
        return "WARN", rule.recommended, description

    if rule.kind == "max":
        if rule.warn_high is not None and num > rule.warn_high:
            return "WARN", rule.recommended, description
        if rule.max_val is not None and num <= rule.max_val:
            return "OPTIMAL", rule.recommended, description
        return "DEFAULT" if val == rule.default else "WARN", rule.recommended, description

    if rule.kind == "min":
        if rule.warn_low is not None and num < rule.warn_low:
            return "WARN", rule.recommended, description
        if rule.min_val is not None and num >= rule.min_val:
            return "OPTIMAL", rule.recommended, description
        return "DEFAULT" if val == rule.default else "WARN", rule.recommended, description

    return "CUSTOM", rule.recommended, description
