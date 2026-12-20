"""Hardcoded Fallout 76 INI knowledge base: descriptions, defaults, recommended values & thresholds.

Research-backed values for Creation Engine / Fallout 76 (current Steam/Game Pass/Proton patches).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class IniRule:
    description: str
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
        "Required to load loose/custom BA2 mod overrides.",
        "0", "1", "eq", target="1", risk_if_ne=True,
    ),
    ("archive", "sresourcedatadirsfinal"): IniRule(
        "Leave empty to enable modded Data archive overrides.",
        "STRINGS\\", "(empty)", "empty", risk_if_ne=True,
    ),
    ("archive", "sresourceindexfilelist"): IniRule(
        "Comma-separated list of active custom mod .ba2 archives.",
        "(none)", "Active mods only", "info",
    ),
    # [BackgroundLoad]
    ("backgroundload", "bbackgroundcellloads"): IniRule(
        "Streams distant cells on background threads.",
        "1", "1", "eq", target="1",
    ),
    ("backgroundload", "busebackgroundfileloader"): IniRule(
        "Asynchronous asset loading; reduces cell hitching.",
        "1", "1", "eq", target="1",
    ),
    ("backgroundload", "busemultithreadedfacegen"): IniRule(
        "Offloads NPC face generation to worker threads.",
        "1", "1", "eq", target="1",
    ),
    ("backgroundload", "busemultithreadedtrees"): IniRule(
        "Parallelizes tree mesh loading for smoother traversal.",
        "1", "1", "eq", target="1",
    ),
    ("backgroundload", "bselectivepurgeunusedonfasttravel"): IniRule(
        "Frees stale assets on fast travel to curb VRAM bloat.",
        "1", "1", "eq", target="1",
    ),
    # [Camera]
    ("camera", "defaultworldfov"): IniRule(
        "World camera field of view (degrees).",
        "70", "90–100", "range", min_val=85, max_val=105, warn_low=70, warn_high=120,
    ),
    ("camera", "fdefault1stpersonfov"): IniRule(
        "First-person weapon/viewmodel FOV (degrees).",
        "80", "90–100", "range", min_val=85, max_val=105, warn_low=70, warn_high=120,
    ),
    ("camera", "f3rdpersonaimfov"): IniRule(
        "Third-person aiming camera FOV.",
        "70", "90–115", "range", min_val=80, max_val=115, warn_high=130,
    ),
    ("camera", "bdisableautovanitymode"): IniRule(
        "Stops idle camera from spinning around your character.",
        "0", "1", "eq", target="1",
    ),
    ("camera", "fselfiemoderange"): IniRule(
        "Photomode camera max distance from player.",
        "1000", "1000–10000", "range", min_val=500, max_val=50000,
    ),
    # [Controls]
    ("controls", "bmouseacceleration"): IniRule(
        "Mouse acceleration (0 = crisp raw aim).",
        "1", "0", "eq", target="0",
    ),
    ("controls", "bforceignoresmoothness"): IniRule(
        "Disables mouse smoothing lag.",
        "0", "1", "eq", target="1",
    ),
    ("controls", "fironsightspitchspeedratio"): IniRule(
        "Vertical ADS sensitivity ratio (1 = matches horizontal).",
        "0.8", "1", "range", min_val=0.8, max_val=1.2,
    ),
    ("controls", "fironsightspitchspeedratiomult"): IniRule(
        "Multiplier for vertical ADS pitch speed.",
        "1", "1", "range", min_val=0.5, max_val=1.5,
    ),
    ("controls", "balwaysrunbydefault"): IniRule(
        "Walk/run toggle default.",
        "1", "1", "eq", target="1",
    ),
    # [Culling]
    ("culling", "bmultithreadedlodculling"): IniRule(
        "Parallelizes LOD occlusion culling on multi-core CPUs.",
        "1", "1", "eq", target="1",
    ),
    # [Decals]
    ("decals", "umaxdecals"): IniRule(
        "Max world decals (bullet holes, scorch marks).",
        "100", "50–150", "range", min_val=0, max_val=200, warn_high=400,
    ),
    ("decals", "umaxskindecals"): IniRule(
        "Max decals rendered on actors/creatures.",
        "32", "16–40", "range", min_val=0, max_val=60, warn_high=120,
    ),
    # [Display]
    ("display", "isize w"): IniRule(
        "Horizontal screen resolution in pixels (set in Prefs INI).",
        "1920", "Monitor width", "range", min_val=640, max_val=7680, warn_low=1280, warn_high=7680,
    ),
    ("display", "isize h"): IniRule(
        "Vertical screen resolution in pixels (set in Prefs INI).",
        "1080", "Monitor height", "range", min_val=480, max_val=4320, warn_low=720, warn_high=4320,
    ),
    ("display", "bfull screen"): IniRule(
        "Exclusive fullscreen mode (Prefs INI; 0 with bBorderless=1 = borderless).",
        "0", "0 (borderless) or 1", "info",
    ),
    ("display", "bborderless"): IniRule(
        "Borderless fullscreen window (Prefs INI; fast Alt-Tab).",
        "1", "1 (with bFull Screen=0)", "info",
    ),
    ("display", "bmaximizewindow"): IniRule(
        "Start windowed game maximized (Prefs INI).",
        "0", "0", "eq", target="0",
    ),
    ("display", "btopmostwindow"): IniRule(
        "Keep game window always on top (Prefs INI).",
        "0", "0", "eq", target="0",
    ),
    ("display", "ipresentinterval"): IniRule(
        "Built-in VSync (0 = unlock FPS; cap in GPU/DXVK!).",
        "1", "0 (with cap)", "eq", target="0",
    ),
    ("display", "fdefaultworldfov"): IniRule(
        "World FOV (keep <= 110 to avoid HUD distortion).",
        "70", "90–100", "range", min_val=85, max_val=105, warn_low=70, warn_high=120,
    ),
    ("display", "fdefault1stpersonfov"): IniRule(
        "First-person FOV (matches world FOV for consistency).",
        "80", "90–100", "range", min_val=85, max_val=105, warn_low=70, warn_high=120,
    ),
    ("display", "fshadowdistance"): IniRule(
        "Max shadow draw distance (huge GPU cost above 80k).",
        "120000", "20000–65536", "range", min_val=10000, max_val=66000, warn_high=100000,
    ),
    ("display", "fdirshadowdistance"): IniRule(
        "Directional sun shadow distance.",
        "120000", "20000–60000", "range", min_val=10000, max_val=60000, warn_high=90000,
    ),
    ("display", "ishadowmapresolution"): IniRule(
        "Shadow map resolution (2048 balanced, 1024 max FPS).",
        "2048", "1024–2048", "range", min_val=512, max_val=2048, warn_high=4096,
    ),
    ("display", "fsunupdatethreshold"): IniRule(
        "Lower values make sun shadows move smoothly instead of jumping.",
        "2.0", "0.2–0.5", "range", min_val=0.1, max_val=0.6, warn_high=1.5,
    ),
    ("display", "uiorthoshadowfilter"): IniRule(
        "Softens harsh low-res shadow edges with near-zero cost.",
        "1", "3", "eq", target="3",
    ),
    ("display", "uishadowfilter"): IniRule(
        "Shadow PCF filter quality (3 = soft).",
        "3", "3", "eq", target="3",
    ),
    ("display", "imaxanisotropy"): IniRule(
        "Anisotropic texture filtering (16x is cheap on modern GPUs).",
        "16", "16", "range", min_val=8, max_val=16,
    ),
    ("display", "bsaoenable"): IniRule(
        "Screen-space ambient occlusion (0 boosts FPS, flatter look).",
        "1", "0 (FPS) / 1", "range", min_val=0, max_val=1,
    ),
    ("display", "bvolumetriclightingenable"): IniRule(
        "Godrays / volumetric fog (big FPS win when disabled).",
        "1", "0 (FPS)", "eq", target="0",
    ),
    ("display", "ivolumetriclightingquality"): IniRule(
        "Volumetric lighting quality (0 = off/low).",
        "2", "0–1", "max", max_val=1, warn_high=2,
    ),
    ("display", "bactorselfshadowing"): IniRule(
        "Self-shadowing on characters (0 saves GPU frames).",
        "1", "0", "eq", target="0",
    ),
    ("display", "itexmipmapskip"): IniRule(
        "Texture mip skip (0 = sharpest, 1 = lower VRAM).",
        "0", "0", "range", min_val=0, max_val=1, warn_high=2,
    ),
    ("display", "fdepthoffieldwst"): IniRule(
        "World-space depth of field strength (0 = sharper).",
        "1.0", "0", "eq", target="0",
    ),
    ("display", "bmultithreadedrendering"): IniRule(
        "Multithreaded draw command submission.",
        "1", "1", "eq", target="1",
    ),
    ("display", "bmultithreadedaccumulation"): IniRule(
        "Multithreaded scene accumulation.",
        "1", "1", "eq", target="1",
    ),
    ("display", "bshadercache"): IniRule(
        "Caches compiled shaders to prevent repeat stutters.",
        "1", "1", "eq", target="1",
    ),
    ("display", "busepreculledobjects"): IniRule(
        "Enables preculled geometry optimization.",
        "1", "1", "eq", target="1",
    ),
    ("display", "busecombinedobjects"): IniRule(
        "Enables combined meshes (keep 1 to avoid massive FPS drop!).",
        "1", "1", "eq", target="1", risk_if_ne=True,
    ),
    ("display", "bshowcorpsehighlighting"): IniRule(
        "Outlines lootable corpses nearby.",
        "1", "1", "eq", target="1",
    ),
    # [General]
    ("general", "sintrosequence"): IniRule(
        "Empty skips startup logo/intro videos.",
        "BGSLogo.bik", "(empty)", "empty",
    ),
    ("general", "umainmenudelaybeforeallowskip"): IniRule(
        "Seconds before pressing key skips main menu delay.",
        "5", "0", "eq", target="0",
    ),
    ("general", "bskipsplash"): IniRule(
        "Skips splash video on boot.",
        "0", "1", "eq", target="1",
    ),
    ("general", "balwaysactive"): IniRule(
        "Keeps rendering/audio alive when alt-tabbed.",
        "0", "1", "eq", target="1",
    ),
    ("general", "busethreadedai"): IniRule(
        "Runs AI updates across worker threads.",
        "1", "1", "eq", target="1",
    ),
    ("general", "busethreadedblood"): IniRule(
        "Parallelizes blood effect updates.",
        "1", "1", "eq", target="1",
    ),
    ("general", "busethreadedmorpher"): IniRule(
        "Parallelizes facial/mesh morph updates.",
        "1", "1", "eq", target="1",
    ),
    ("general", "busethreadedparticlesystem"): IniRule(
        "Parallelizes particle simulation.",
        "1", "1", "eq", target="1",
    ),
    ("general", "busethreadedtextures"): IniRule(
        "Parallelizes texture decompression/loading.",
        "1", "1", "eq", target="1",
    ),
    ("general", "busethreadedmeshes"): IniRule(
        "Parallelizes mesh streaming.",
        "1", "1", "eq", target="1",
    ),
    ("general", "busethreadedlod"): IniRule(
        "Parallelizes LOD updates.",
        "1", "1", "eq", target="1",
    ),
    ("general", "benablestorymanagerlogging"): IniRule(
        "Story manager debug log (0 avoids disk stutter).",
        "0", "0", "eq", target="0", risk_if_ne=True,
    ),
    ("general", "binvalidateolderfiles"): IniRule(
        "Mirrors [Archive] invalidation flag for mod loading.",
        "0", "1", "eq", target="1",
    ),
    ("general", "inumhwthreads"): IniRule(
        "Hardware threads allocated (match CPU logical threads).",
        "4", "CPU threads (8–16)", "range", min_val=4, max_val=32, warn_low=2,
    ),
    ("general", "ugridstoload"): IniRule(
        "Loaded exterior cell grid (MUST stay 5 in FO76!).",
        "5", "5", "eq", target="5", risk_if_ne=True,
    ),
    # [Grass]
    ("grass", "ballowcreategrass"): IniRule(
        "0 disables grass for big FPS gain & cleaner loot visibility.",
        "1", "0 (FPS) / 1", "range", min_val=0, max_val=1,
    ),
    ("grass", "imingrasssize"): IniRule(
        "Higher = sparser grass & higher FPS (20=dense, 40–60=light).",
        "20", "28–60", "range", min_val=20, max_val=80,
    ),
    ("grass", "fgrassstartfadedistance"): IniRule(
        "Distance where grass starts fading out.",
        "7000", "2000–5000", "range", min_val=0, max_val=7000, warn_high=12000,
    ),
    # [HAVOK]
    ("havok", "fmaxtime"): IniRule(
        "Physics timestep (0.0166=60Hz, 0.0083=120Hz; avoid extremes).",
        "0.0166", "0.0083–0.0166", "range", min_val=0.0069, max_val=0.0167, warn_low=0.004, warn_high=0.033,
    ),
    ("havok", "inumthreads"): IniRule(
        "Physics worker threads (2 is stable default).",
        "2", "2–4", "range", min_val=1, max_val=4,
    ),
    # [ImageSpace]
    ("imagespace", "bdodepthoffield"): IniRule(
        "Depth of field blur (0 = crisp distant visuals).",
        "1", "0", "eq", target="0",
    ),
    ("imagespace", "bdynamicdepthoffield"): IniRule(
        "Dynamic autofocus DoF blur.",
        "1", "0", "eq", target="0",
    ),
    ("imagespace", "bmbenable"): IniRule(
        "Motion blur (0 = cleaner camera pans).",
        "1", "0", "eq", target="0",
    ),
    ("imagespace", "blensflare"): IniRule(
        "Sun lens flare post-effect.",
        "1", "0", "eq", target="0",
    ),
    ("imagespace", "bdoradialblur"): IniRule(
        "Radial hit/explosion blur.",
        "1", "0", "eq", target="0",
    ),
    ("imagespace", "bdoambientocclusion"): IniRule(
        "ImageSpace ambient occlusion pass.",
        "1", "0 (FPS)", "eq", target="0",
    ),
    ("imagespace", "bscreenspacebokeh"): IniRule(
        "Bokeh blur shader (expensive).",
        "1", "0", "eq", target="0",
    ),
    # [Interface]
    ("interface", "bshowcompass"): IniRule(
        "HUD compass visibility.",
        "1", "1", "eq", target="1",
    ),
    ("interface", "ffadetoblackfadeseconds"): IniRule(
        "Fade-to-black loading transition duration.",
        "1.0", "0.05–0.25", "max", max_val=0.35, warn_high=1.0,
    ),
    ("interface", "funlockdoordelay"): IniRule(
        "Delay before door unlock/open animation triggers.",
        "0.5", "0.01–0.1", "max", max_val=0.2,
    ),
    ("interface", "fplayerafktimeoutsec"): IniRule(
        "Client AFK warning threshold (server still enforces ~30m).",
        "1800", "1800–7200", "range", min_val=600, max_val=7200,
    ),
    # [InterfaceFX]
    ("interfacefx", "benableflickermenus"): IniRule(
        "Pip-Boy / menu flicker effect (0 = crisp).",
        "1", "0", "eq", target="0",
    ),
    ("interfacefx", "benablescanlinesmenus"): IniRule(
        "Menu CRT scanlines overlay.",
        "1", "0", "eq", target="0",
    ),
    ("interfacefx", "benablescanlinespipboy"): IniRule(
        "Pip-Boy CRT scanlines overlay.",
        "1", "0", "eq", target="0",
    ),
    ("interfacefx", "fblurradiusmenus"): IniRule(
        "Background menu blur radius.",
        "2.0", "0", "eq", target="0",
    ),
    # [LOD]
    ("lod", "flodfadeoutmultactors"): IniRule(
        "Actor/NPC draw distance multiplier (higher = sees further).",
        "6", "10–15", "range", min_val=5, max_val=15, warn_high=25,
    ),
    ("lod", "flodfadeoutmultobjects"): IniRule(
        "World object LOD fade multiplier.",
        "5", "5–10", "range", min_val=3, max_val=12, warn_high=20,
    ),
    ("lod", "flodfadeoutmultitems"): IniRule(
        "Loot item draw distance multiplier.",
        "3", "4–8", "range", min_val=2, max_val=10,
    ),
    # [MAIN]
    ("main", "bsaveontravel"): IniRule(
        "Legacy save-on-travel flag.",
        "1", "1", "eq", target="1",
    ),
    ("main", "benablepowerarmorhud"): IniRule(
        "0 replaces bulky Power Armor dashboard HUD with clean standard HUD.",
        "1", "0 (clean HUD)", "range", min_val=0, max_val=1,
    ),
    # [MapMenu]
    ("mapmenu", "fmapmaxzoomscale"): IniRule(
        "Maximum zoom-out/in scale on Appalachia map.",
        "1.0", "1.5–2.5", "range", min_val=1.0, max_val=3.0,
    ),
    # [Papyrus]
    ("papyrus", "benablelogging"): IniRule(
        "Script debug logging (KEEP 0 — causes micro-stutters!).",
        "0", "0", "eq", target="0", risk_if_ne=True,
    ),
    ("papyrus", "benabletrace"): IniRule(
        "Script trace dump (KEEP 0 — heavy disk I/O!).",
        "0", "0", "eq", target="0", risk_if_ne=True,
    ),
    ("papyrus", "benableprofiling"): IniRule(
        "Script profiler (KEEP 0 outside debugging).",
        "0", "0", "eq", target="0", risk_if_ne=True,
    ),
    ("papyrus", "bloaddebuginformation"): IniRule(
        "Loads debug symbols for Papyrus scripts (KEEP 0).",
        "0", "0", "eq", target="0", risk_if_ne=True,
    ),
    ("papyrus", "fupdatebudgetms"): IniRule(
        "Per-frame script execution budget in ms.",
        "1.2", "0.4–1.4", "range", min_val=0.3, max_val=1.6, warn_high=2.5,
    ),
    # [Particles]
    ("particles", "imaxdesired"): IniRule(
        "Max concurrent particles (lower helps FPS in nukes/events).",
        "750", "400–750", "range", min_val=200, max_val=750, warn_high=1200,
    ),
    # [Pipboy]
    ("pipboy", "bquickboymode"): IniRule(
        "Transparent Quick-Boy overlay instead of wrist animation.",
        "0", "1", "eq", target="1",
    ),
    ("pipboy", "benableflickerpipboy"): IniRule(
        "Pip-Boy screen flicker effect.",
        "1", "0", "eq", target="0",
    ),
    ("pipboy", "fscanlinescalepipboy"): IniRule(
        "Pip-Boy scanline intensity (0 = crystal clear).",
        "1", "0", "eq", target="0",
    ),
    ("pipboy", "fpipboyeffectcolorr"): IniRule(
        "Pip-Boy red color channel (0.0–1.0 in Prefs INI).",
        "0.10", "0.0–1.0", "range", min_val=0.0, max_val=1.0,
    ),
    ("pipboy", "fpipboyeffectcolorg"): IniRule(
        "Pip-Boy green color channel (0.0–1.0 in Prefs INI).",
        "1.00", "0.0–1.0", "range", min_val=0.0, max_val=1.0,
    ),
    ("pipboy", "fpipboyeffectcolorb"): IniRule(
        "Pip-Boy blue color channel (0.0–1.0 in Prefs INI).",
        "0.09", "0.0–1.0", "range", min_val=0.0, max_val=1.0,
    ),
    # [SaveGame]
    ("savegame", "fsavegamefadeinduration"): IniRule(
        "Fade-in duration after fast travel/loading.",
        "0.5", "0.001–0.1", "max", max_val=0.2,
    ),
    # [ScreenSplatter]
    ("screensplatter", "bbloodsplatterenabled"): IniRule(
        "Red screen blood splatter on damage.",
        "1", "0", "eq", target="0",
    ),
    # [Water]
    ("water", "busewaterhires"): IniRule(
        "High-resolution water rendering.",
        "1", "1 (or 0 FPS)", "range", min_val=0, max_val=1,
    ),
    ("water", "umaxexteriorwaterreflections"): IniRule(
        "Exterior water reflection passes (2 balanced, 1 FPS).",
        "2", "1–2", "max", max_val=2, warn_high=4,
    ),
    ("water", "fnearwaterfogamount"): IniRule(
        "Underwater fog haze (0 = crystal clear underwater).",
        "0.5", "0", "eq", target="0",
    ),
    # [Weather]
    ("weather", "bfogenabled"): IniRule(
        "Atmospheric world fog (0 boosts visibility & FPS).",
        "1", "0 (clarity)", "range", min_val=0, max_val=1,
    ),
    ("weather", "irainocclusionmapresolution"): IniRule(
        "Rain occlusion map resolution (512 balanced).",
        "512", "256–512", "max", max_val=512, warn_high=1024,
    ),
    # [Workshop]
    ("workshop", "bworkshopstartinfreecamera"): IniRule(
        "Opens CAMP build mode directly in free camera.",
        "0", "1", "eq", target="1",
    ),
    ("workshop", "bworkshopfreecamerastartatpreviousfreecameralocation"): IniRule(
        "Remembers last free-camera position in CAMP mode.",
        "0", "1", "eq", target="1",
    ),
    # [Logging]
    ("logging", "buseloggingthread"): IniRule(
        "Background logging thread (0 = minimal overhead).",
        "0", "0", "eq", target="0",
    ),
}


def lookup_rule(section: str, key: str) -> IniRule | None:
    return INI_RULES.get((section.strip().lower(), key.strip().lower()))


def evaluate_ini_status(section: str, key: str, current_value: str) -> tuple[str, str, str]:
    """Return (status, recommended_display, description) for a section/key/value.

    Status values: OPTIMAL | DEFAULT | WARN | RISK | CUSTOM
    """
    rule = lookup_rule(section, key)
    if rule is None:
        return "CUSTOM", "", ""

    val = current_value.strip()
    if rule.kind == "info":
        return "OPTIMAL", rule.recommended, rule.description

    if rule.kind == "empty":
        if val == "":
            return "OPTIMAL", rule.recommended, rule.description
        if val.lower() == rule.default.lower():
            return ("RISK" if rule.risk_if_ne else "DEFAULT"), rule.recommended, rule.description
        return ("RISK" if rule.risk_if_ne else "WARN"), rule.recommended, rule.description

    if rule.kind == "eq":
        # Numeric equivalence check so '0', '0.0', '0.0000' all match '0'
        eq = val.lower() == rule.target.lower()
        if not eq:
            try:
                eq = abs(float(val) - float(rule.target)) < 1e-4
            except ValueError:
                pass
        if eq:
            return "OPTIMAL", rule.recommended, rule.description
        if rule.risk_if_ne:
            return "RISK", rule.recommended, rule.description
        if val.lower() == rule.default.lower():
            return "DEFAULT", rule.recommended, rule.description
        return "WARN", rule.recommended, rule.description

    # Numeric threshold rules (range / min / max)
    try:
        num = float(val.rstrip("fF"))
    except ValueError:
        return "WARN", rule.recommended, rule.description

    if rule.kind == "range":
        if rule.warn_high is not None and num > rule.warn_high:
            return "WARN", rule.recommended, rule.description
        if rule.warn_low is not None and num < rule.warn_low:
            return "WARN", rule.recommended, rule.description
        lo_ok = rule.min_val is None or num >= rule.min_val
        hi_ok = rule.max_val is None or num <= rule.max_val
        if lo_ok and hi_ok:
            return "OPTIMAL", rule.recommended, rule.description
        if val == rule.default:
            return "DEFAULT", rule.recommended, rule.description
        return "WARN", rule.recommended, rule.description

    if rule.kind == "max":
        if rule.warn_high is not None and num > rule.warn_high:
            return "WARN", rule.recommended, rule.description
        if rule.max_val is not None and num <= rule.max_val:
            return "OPTIMAL", rule.recommended, rule.description
        return "DEFAULT" if val == rule.default else "WARN", rule.recommended, rule.description

    if rule.kind == "min":
        if rule.warn_low is not None and num < rule.warn_low:
            return "WARN", rule.recommended, rule.description
        if rule.min_val is not None and num >= rule.min_val:
            return "OPTIMAL", rule.recommended, rule.description
        return "DEFAULT" if val == rule.default else "WARN", rule.recommended, rule.description

    return "CUSTOM", rule.recommended, rule.description
