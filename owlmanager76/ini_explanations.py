"""What each INI setting in our presets does, and the page that says so.

Every explanation names its source. A setting that no reliable page explains has no entry here, and
the app says exactly that instead of guessing from the setting's name.

Texts are English source texts. The Polish ones are in locale/pl.json. site/app/data/ini_notes.json is
built from this module by scripts/build_studio_data.py.
"""

from __future__ import annotations

from dataclasses import dataclass

from .i18n import N_, tr


@dataclass(frozen=True)
class Source:
    title: str
    url: str
    kind: str  # a key of KIND_LABELS


@dataclass(frozen=True)
class Explanation:
    text: str
    source: str  # a key of SOURCES
    no_effect: bool = False  # the source tested the setting, or believes the game ignores it
    listed_in: str = ""  # the section the source puts the setting in, when our presets use another one
    caution: str = ""
    caution_source: str = ""


KIND_LABELS: dict[str, str] = {
    "official": N_("Bethesda"),
    "fo76": N_("Fallout 76 guide"),
    "engine": N_("Older game, same engine"),
}
KIND_HINTS: dict[str, str] = {
    "official": N_("Bethesda describes this option. We matched it to the setting by its name."),
    "fo76": N_("Written by Fallout 76 players who tried it. Not confirmed by Bethesda."),
    "engine": N_("Documented for Fallout 4 or Skyrim, which run on the same engine. Not confirmed for Fallout 76."),
}
NO_SOURCE_LABEL = N_("No source")
NO_SOURCE_TEXT = N_("We found no reliable source that says what this setting does.")
NO_EFFECT_LABEL = N_("Probably does nothing")
LISTED_IN_TEXT = N_("The source lists it under [{section}], so in this section it may do nothing.")

_WIKI = "https://stepmodifications.org/wiki/"
_STEAM = "https://steamcommunity.com/app/1151340/discussions/0/"
_NEXUS = "https://www.nexusmods.com/fallout76/mods/"

SOURCES: dict[str, Source] = {
    "bethesda": Source(
        "Bethesda: Gameplay and Accessibility Settings Guide",
        "https://fallout.bethesda.net/en-ZA/news/fallout-76-gameplay-and-accessibility-settings-guide",
        "official",
    ),
    "camp_notes": Source(
        "Bethesda: C.A.M.P. Revamp release notes",
        "https://fallout.bethesda.net/en-AU/news/fallout-76-c-a-m-p-revamp-release-notes",
        "official",
    ),
    "infestations": Source(
        "Bethesda: Infestations release notes",
        "https://fallout.bethesda.net/en-NZ/news/fallout-76-infestations-release-notes",
        "official",
    ),
    "papyrus": Source(
        "Fallout 4 Creation Kit wiki: Papyrus",
        "https://falloutck.uesp.net/wiki/INI_Settings_(Papyrus)",
        "engine",
    ),
    "tuning": Source("Steam: graphics settings explained", _STEAM + "4357872216490437983", "fo76"),
    "performance": Source("Steam: performance settings", _STEAM + "6690735268998604601", "fo76"),
    "nexus201": Source("Nexus Mods 201: comments", _NEXUS + "201?tab=posts", "fo76"),
    "nexus359": Source("Nexus Mods 359: comments", _NEXUS + "359?tab=posts", "fo76"),
    "nexus464": Source("Nexus Mods 464", _NEXUS + "464", "fo76"),
    "nexus977": Source("Nexus Mods 977", _NEXUS + "977", "fo76"),
    "nexus1174": Source("Nexus Mods 1174", _NEXUS + "1174?tab=description", "fo76"),
    "nexus2807": Source("Nexus Mods 2807", _NEXUS + "2807", "fo76"),
    "nexus3677": Source("Nexus Mods 3677", _NEXUS + "3677?tab=description", "fo76"),
    "quickboy": Source("Steam: Pip-Boy lag thread", _STEAM + "4521135947668567726", "fo76"),
    "segmentnext": Source(
        "SegmentNext: PC tweaks guide", "https://segmentnext.com/fallout-76-pc-tweaks-guide", "fo76"
    ),
    "twinfinite": Source("Twinfinite: PC performance guide", "https://twinfinite.net/?p=1070968", "fo76"),
}
for _code, _game, _path, _sections in (
    ("f4", "Fallout 4", "Guide:Fallout4Prefs_INI/", "Controls Display GamePlay General Imagespace Interface LOD MAIN TerrainManager Water"),
    ("sk", "Skyrim", "Guide:Skyrim_INI/", "BackgroundLoad Camera Combat Decals Display General Grass HAVOK MAIN Water Weather"),
    ("se", "Skyrim SE", "SkyrimSE:SkyrimPrefs_INI/", "Display Grass MAIN"),
):
    for _name in _sections.split():
        SOURCES[f"{_code}.{_name.lower()}"] = Source(f"STEP wiki: {_game}, {_name}", _WIKI + _path + _name, "engine")

EXPLANATIONS: dict[tuple[str, str], Explanation] = {}


def _add(section: str, keys: str, source: str, text: str, **extra: object) -> None:
    """Register one text for one or more keys. Keys are split on "|" because some contain spaces."""
    for key in keys.split("|"):
        EXPLANATIONS[(section.lower(), key.lower())] = Explanation(text, source, **extra)


# [Accessibility]
_add("Accessibility", "fMessageFadeOptionSpeed", "bethesda", N_("How long the message window stays on screen after the last message."))
_add("Accessibility", "fMessageFadeAmountOption", "bethesda", N_("How see-through the message window is."))
_add("Accessibility", "bUserPrefSpeechToText", "bethesda", N_("Shows nearby voice chat as text in a message window."))
_add("Accessibility", "bUserPrefTextToSpeech", "bethesda", N_("Reads text you type aloud to nearby players who have the option on."))
_add("Accessibility", "uiTextToSpeechVoice", "bethesda", N_("Which voice reads your typed messages."))
_add("Accessibility", "uiTextToSpeechVoiceVolume", "bethesda", N_("Volume of the voice that reads messages."))
_add("Accessibility", "bScreenNarrationEnabled", "bethesda", N_("Reads the emotes of nearby players aloud."))
_add("Adventure", "bShowDamageNumbers", "bethesda", N_("Shows or hides damage numbers."))

# [Archive]
_ARCHIVE = N_("One of the lines that let the game load mod files.")
_add("Archive", "bInvalidateOlderFiles|sResourceDataDirsFinal", "nexus464", _ARCHIVE)
_add("General", "bInvalidateOlderFiles|sResourceDataDirsFinal", "nexus464", _ARCHIVE, listed_in="Archive")

_add("Archive", "sResourceIndexFileList", "tuning", N_("A list of texture archives for the game to load."))

# [BackgroundLoad], [Culling] and the threading keys of [General]
_THREADS = N_("Part of a group that spreads effects, trees, faces and AI over several processor threads.")
_IGNORED = N_("The wiki believes the engine ignores this setting.")
_add("BackgroundLoad", "bUseMultiThreadedFaceGen|bUseMultiThreadedTrees", "nexus3677", _THREADS, listed_in="General")
_add("BackgroundLoad", "bLoadBackgroundFaceGen|bUseBackgroundFileLoader", "sk.backgroundload", _IGNORED, no_effect=True)
_add("Culling", "bMultiThreadedLODCulling", "nexus3677", N_("Uses several processor threads to work out which distant objects can be skipped."))
_add("General", "bUseThreadedAI|bUseThreadedBlood|bUseThreadedMorpher|bUseThreadedParticleSystem|bUseThreadedTempEffects", "nexus3677", _THREADS)
_add(
    "General",
    "iAIThread1HWThread|iAIThread2HWThread|iHWThread1|iHWThread2|iHWThread3|iHWThread4|iHWThread5|iHWThread6"
    "|iRenderingThread1HWThread|iRenderingThread2HWThread|bUseOptimizedTextureLoading",
    "sk.general", _IGNORED, no_effect=True,
)
_add(
    "General", "iNumHWThreads", "sk.general", N_("The most processor threads the game may use."),
    caution=N_("The wiki says to match your own processor's thread count. The preset's number may not fit yours."),
    caution_source="sk.general",
)

# [Camera]
_add("Camera", "bDisableAutoVanityMode", "sk.camera", N_("1 stops the camera from circling your character when you stand still."))
_add("Camera", "f1st3rdSwitchDelay", "sk.camera", N_("Longest time the switch between first and third person can take. 0 is instant."))
_FOV_WORLD = N_("Field of view: how wide the view of the world is.")
_FOV_FIRST = N_("Field of view in first person.")
_add("Camera", "fDefault1stPersonFOV", "nexus464", _FOV_FIRST, listed_in="Interface")
_add("Display", "fDefault1stPersonFOV", "sk.display", _FOV_FIRST)
_add("Display", "fDefaultWorldFOV", "sk.display", _FOV_WORLD)
_add("Interface", "fDefault1stPersonFOV", "nexus464", _FOV_FIRST)
_add("Interface", "fDefaultWorldFOV", "nexus464", _FOV_WORLD)

# [Combat]
_add("Combat", "bdisablePlayerDismemberments", "nexus977", N_("0 lets players lose limbs."))
_add("Combat", "iShowHitVector", "sk.combat", _IGNORED, no_effect=True)

# [Controls]
_add("Controls", "bAlwaysRunByDefault", "f4.controls", N_("Your character runs by default instead of walking."))
_add("Controls", "bForceIgnoreSmoothness", "segmentnext", N_("1 turns mouse smoothing off."))
_VIBRATION = N_("Controller vibration.")
_add("Controls", "bGamePadRumble", "bethesda", _VIBRATION)
_add("General", "bGamePadRumble", "f4.controls", _VIBRATION, listed_in="Controls")
_add("Controls", "bInvertXValues", "bethesda", N_("Swaps left and right when you look around."))
_add("Controls", "bInvertYValues", "bethesda", N_("Swaps up and down when you look around."))
_add("Controls", "bMouseAcceleration", "nexus464", N_("Mouse acceleration. 0 turns it off, so the same hand movement always turns you the same amount."))
_add("Controls", "bToggleAim", "bethesda", N_("1 keeps you aiming after one press. 0 means you hold the button."))
_PAD_SENS = N_("Look sensitivity on a controller.")
_MOUSE_SENS = N_("Look sensitivity with a mouse.")
_add("Controls", "fGamepadHeadingSensitivity|fGamepadHeadingSensitivityY", "f4.controls", _PAD_SENS)
_add("Controls", "fMouseHeadingSensitivity", "f4.controls", _MOUSE_SENS)
_add("Controls", "fMouseHeadingSensitivityX|fMouseHeadingSensitivityY", "bethesda", N_("Look sensitivity, separate for left and right (X) and up and down (Y)."))
_add(
    "Controls", "fMouseHeadingXScale|fMouseHeadingYScale", "nexus464",
    N_("Balances left-right against up-down mouse speed. The right Y value depends on the shape of your screen."),
)
_add("Controls", "fIronSightsFOVRotateMult", "nexus464", N_("Mouse sensitivity while aiming down sights. 1 leaves it unchanged."), listed_in="MAIN")
_add("Controls", "fPitchSpeedRatio", "nexus201", N_("How fast you look up and down compared with left and right."))
_add("Controls", "fIronSightsPitchSpeedRatio", "nexus201", N_("How fast you aim up and down compared with left and right while looking down sights."))
_add("Controls", "fPowerArmorExitDelay", "performance", N_("How many seconds you hold the button to leave power armor."))

# [Decals]
_add("Decals", "bDecals", "sk.decals", N_("Marks such as bullet holes and blood. 0 turns them off."))
_add("Decals", "bAllowDecalsOnAlpha", "sk.decals", N_("Allows marks on alpha surfaces. The wiki does not explain which ones."))
_add("Decals", "bDecalMultithreaded", "sk.decals", _IGNORED, no_effect=True)
_add("Decals", "bSkinnedDecals", "tuning", N_("Allows marks on characters and creatures."))
_add("Decals", "fDebrisDecalTimer", "sk.decals", N_("How long debris keeps its marks."))
_add("Decals", "uMaxDecals", "nexus3677", N_("Most bullet holes, scorch marks and blood stains shown at once. Lower is lighter."))
_add("Decals", "uMaxSkinDecals", "sk.decals", N_("Most marks shown on characters at once, counted apart from other marks."))
_add("Decals", "uMaxSkinDecalPerActor", "sk.decals", N_("Most marks shown on one character."))
_add("Display", "fDecalLifetime", "sk.display", N_("How many seconds some marks stay visible."))
_add("Display", "iMaxDecalsPerFrame", "se.display", N_("Most marks drawn in one frame."))
_add("Display", "iMaxSkinDecalsPerFrame", "se.display", N_("Most marks on characters drawn in one frame."))

# [Display]: window and output
_add("Display", "iSize W", "f4.display", N_("Screen width in pixels."))
_add("Display", "iSize H", "f4.display", N_("Screen height in pixels."))
_add("Display", "iLocation X|iLocation Y", "sk.display", N_("Where the game window sits on the screen, in windowed mode."))
_add("Display", "bFull Screen", "f4.display", N_("Fullscreen on or off."))
_add("Display", "bFullScreen", "tuning", N_("Fullscreen on or off. The author is not sure whether the game reads this or bFull Screen."))
_add("Display", "bBorderless", "f4.display", N_("Removes the frame around the game window."))
_add("Display", "bMaximizeWindow", "f4.display", N_("Stretches the window to the screen. It can distort the image, so it is usually off."))
_add("Display", "bTopMostWindow", "f4.display", N_("Keeps the game window above all other windows."))
_add("Display", "iScreenShotIndex", "f4.display", N_("The number your next screenshot gets."))
_add("Display", "sD3DDevice", "f4.display", N_("Your graphics card's name. Only the launcher uses it, not the game."))
_add(
    "Display", "iPresentInterval", "nexus1174", N_("Built-in VSync. 0 turns it off and unlocks the frame rate."),
    caution=N_("The guide warns that an uncapped frame rate can cause engine bugs. Set an FPS limit in your graphics card's settings."),
    caution_source="nexus1174",
)
_add(
    "Display", "sAntiAliasing", "performance", N_("The method that smooths jagged edges, TAA or FXAA. Empty means none."),
    caution=N_("The preset leaves this empty, so edges look jagged. Set it to TAA if you prefer a smooth picture."),
    caution_source="performance",
)

# [Display]: shadows
_MENTATS = N_("Players report that removing custom shadow values brings back missing Berry Mentats highlights.")
_add("Display", "fShadowDistance", "twinfinite", N_("How far away shadows are drawn. Lower is faster."), caution=_MENTATS, caution_source="nexus359")
_add("Display", "fDirShadowDistance", "twinfinite", N_("How far away sun shadows are drawn. Lower is faster."), caution=_MENTATS, caution_source="nexus359")
_add("Display", "fMaxFocusShadowMapDistance", "tuning", N_("How far away focus shadows are drawn."), caution=_MENTATS, caution_source="nexus359")
_add("Display", "bEffectShaderAllowPBRShadows", "tuning", N_("Lets visual effects receive physically based shadows."), caution=_MENTATS, caution_source="nexus359")
_add("Display", "iShadowMapResolution", "twinfinite", N_("Shadow detail. 1024 is faster, 4096 is sharper."))
_add("Display", "fBlendSplitDirShadow", "f4.display", N_("Distance over which near and far shadows blend, which hides the line between them."))
_add("Display", "iDirShadowSplits", "tuning", N_("Number of quality steps in sun shadows. The author found that values other than 4 broke shadows."))
_add("Display", "uiShadowFilter", "twinfinite", N_("How soft shadow edges are. 3 is the softest."))
_add("Display", "uiOrthoShadowFilter", "performance", N_("Softens shadow edges so they look less blocky. The author saw no performance cost."))
_add("Display", "uPointLightShadowMapMaxResLog2", "tuning", N_("Resolution of shadows cast by lamps and other point lights."))
_add("Display", "bAllowShadowcasterNPCLights", "tuning", N_("Lets lights on characters and turrets cast shadows."))
_NO_CHANGE = N_("A shadow setting. The author changed it and saw no difference.")
_add("Display", "uShadowExpirationMS|flocalShadowMapHalveEveryXUnit|bDisableShadowJumps", "tuning", _NO_CHANGE, no_effect=True)
_add("Display", "fShadowBiasScale", "f4.display", _NO_CHANGE, no_effect=True)
_add("Display", "fSMObjRejectionSize|fSMProjRadiusRejectionSize|uSMObjRejectionSplit", "tuning", N_("Controls which objects are left out when shadows are drawn."))
_add("Display", "fSunUpdateThreshold", "nexus464", N_("How often sun shadows move as the day passes."))
_add("Display", "fSunShadowUpdateTime", "sk.display", N_("How long each move of the sun's shadows takes, in seconds. 0 is an instant jump."))
_add("Display", "bActorSelfShadowing", "sk.display", N_("Characters casting shadows on themselves. An Oblivion setting that was already broken in Skyrim."), no_effect=True)

# [Display]: lighting, blur and distance
_add("Display", "bSAOEnable", "nexus1174", N_("Ambient occlusion: soft shading in corners and creases. The author rates its cost as medium."))
_add("Display", "bVolumetricLightingEnable", "nexus1174", N_("Light shafts through fog and trees. The author rates their cost as high."))
_add("Display", "iVolumetricLightingQuality", "f4.display", N_("Quality of light shafts, from 0 to 3. Only matters when light shafts are on."))
_add("Display", "iVolumetricLightingTextureQuality", "nexus1174", N_("Quality of light shafts. 1 or 2 looks better and costs a lot of performance."))
_add("Display", "fLuminanceHistogramIgnoredBrightsPercentile", "nexus977", N_("How the picture adapts to light: the share of the brightest pixels it ignores."))
_add("Display", "fLuminanceHistogramIgnoredDarksPercentile", "nexus977", N_("How the picture adapts to light: the share of the darkest pixels it ignores."))
_add("Display", "bAlwaysInstantEyeAdapt", "nexus977", N_("0 lets the picture adapt slowly between dark and bright places, 1 at once."))
_DOF = N_("Part of the group that removes depth of field, the blur on things out of focus.")
_add("Display", "fDOFBlendRatio|fDOFCenterWeightInt|fDOFDynamicFarRange|fDOFFarDistance|fDOFMaxFocalCoefDist|fDOFMinFocalCoefDist", "segmentnext", _DOF)
_add("Display", "fDepthOfFieldWST", "tuning", N_("Strength of the blur on distant things. 0 is sharp."))
_add("Display", "iMaxAnisotropy", "nexus201", N_("Keeps ground textures sharp at an angle. 16 is the sharpest."))
_add("Display", "bAutoViewDistance", "sk.display", N_("Automatic view distance. It is buggy and makes distant scenery flash, so 0 is recommended."))
_add("Display", "fLeafAnimDampenDistStart", "tuning", N_("Distance where trees start to sway less in the wind."))
_add("Display", "fLeafAnimDampenDistEnd", "tuning", N_("Distance where trees stop swaying in the wind."))
_add("Display", "fTessFactorMaxDistanceScale|fTessFactorMinDistanceScale", "tuning", N_("Distance range for tessellation, extra detail added to surfaces. The author did not test it."))
_add("Display", "fRainOccObjRejectionSize|fRainOccProjRadiusRejectionSize", "tuning", N_("Controls which objects are left out when the game works out where rain is blocked."))
_add("Display", "bFadeInCulledGeometries", "tuning", N_("1 fades objects in as they appear. 0 makes them pop in."))
_add("Display", "uFaceGenTextureResolution", "tuning", N_("Resolution of face textures."))
_add(
    "Display", "uPipboyTargetHeight|uPipboyTargetWidth", "nexus201", N_("Resolution of the Pip-Boy screen. Higher is sharper."),
    caution=N_("Another author saw lag with a Pip-Boy screen larger than 876 by 700."), caution_source="tuning",
)
_add("Display", "bPauseMenuDrawOptimization", "performance", N_("0 makes the map open faster when you press Esc."))

# [Display]: what the screen shows
_add("Display", "bShowCorpseHighlighting|uiShowCorpseHighlighting", "bethesda", N_("How bodies you can search are highlighted."))
_add("Display", "bShowOtherPlayersNames", "bethesda", N_("Shows or hides other players' names."))
_add("Display", "bShowOtherPlayersPings", "bethesda", N_("Shows or hides other players' pings."))
_add("Display", "fConversationHistorySize", "bethesda", N_("How much of a conversation stays on screen."))

# [Enlighten]
_add(
    "Enlighten", "bEnableEnlighten", "nexus977",
    N_("The game's indirect lighting. Turning it off lowers the contrast on characters but makes shadows too dark."),
    caution=N_("Another author says the Enlighten settings were removed from the game's INI files."), caution_source="tuning",
)

# [GamePlay]
_add("GamePlay", "bShowFloatingQuestMarkers", "bethesda", N_("Shows or hides floating markers."))
_add("GamePlay", "bShowFloatingQuestText", "bethesda", N_("Shows or hides the text on floating quest markers."))
_add("GamePlay", "fFloatingQuestMarkersDistance", "bethesda", N_("How far away floating markers are shown."))
_add("GamePlay", "bShowPublicTeamNotifications", "bethesda", N_("Shows or hides public team notifications."))
_add("GamePlay", "uVATSGrenadeMineTargetingMode", "bethesda", N_("Whose grenades and mines you can target: all, none or only your own."))
_add("GamePlay", "iDifficulty", "f4.gameplay", N_("Difficulty for a new single-player game in Fallout 4."))

# [General]
_add("General", "bAlwaysActive", "sk.general", N_("Keeps the game running when you click outside its window."))
_add("General", "bDisableAllGore", "nexus464", N_("1 turns gore off."))
_add("General", "bGamepadEnable", "f4.general", N_("Controller support on or off."))
_add("General", "bSkipSplash", "nexus464", N_("Hides the news window when the game starts."))
_add(
    "General", "bUseHardDriveCache", "sk.general", N_("A disk cache setting. The wiki does not say how it works."),
    caution=N_("The wiki warns that turning this on may cause stutter. The preset turns it on."), caution_source="sk.general",
)
_add("General", "sIntroSequence", "nexus464", N_("The intro video. Empty skips it."))
_add("General", "uMainMenuDelayBeforeAllowSkip", "nexus464", N_("Wait before you can skip to the main menu. 0 removes it."))
_add("General", "uGridsToLoad", "f4.general", N_("How much of the world is loaded around you. Keep it at 5: higher values cause problems over time."))
_add("General", "fMeshLODLevel1FadeDist", "f4.display", N_("Distance where models change to their first simpler version."), listed_in="Display")
_add("General", "fMeshLODLevel2FadeDist", "f4.display", N_("Distance where models change to their second simpler version."), listed_in="Display")

# [Grass]
_add("Grass", "bAllowCreateGrass", "nexus3677", N_("0 removes all grass. Bushes, plants and trees stay."))
_add("Grass", "fGrassStartFadeDistance", "se.grass", N_("Distance where grass starts to fade out."))
_add("Grass", "fGrassMaxStartFadeDistance", "tuning", N_("Highest value of the grass slider in the game's settings."))
_add("Grass", "fGrassMinStartFadeDistance", "tuning", N_("Lowest value of the grass slider in the game's settings."))
_add("Grass", "fGrassWindMagnitudeMax", "sk.grass", N_("Strongest wind that moves the grass."))
_add("Grass", "fGrassWindMagnitudeMin", "sk.grass", N_("Weakest wind that moves the grass."))
_add(
    "Grass", "iMinGrassSize", "sk.grass", N_("Grass density. Higher means thinner grass. The wiki saw almost no change between 1 and 40."),
    caution=N_("A Fallout 76 guide says values other than 20 can crash the game."), caution_source="nexus464",
)

# [HAVOK]
_add("HAVOK", "fMaxTime", "sk.havok", N_("Speed of the physics. It is tied to your frame rate: 0.0166 fits 60 FPS."))

# [ImageSpace]
_add("ImageSpace", "bDoDepthOfField", "f4.imagespace", N_("Depth of field: blurs things that are out of focus."))
_add("ImageSpace", "bDynamicDepthOfField", "nexus464", N_("Depth of field that follows what you look at."))
_add("ImageSpace", "bScreenSpaceBokeh", "f4.imagespace", N_("A prettier kind of background blur."))
_add("ImageSpace", "bMBEnable", "f4.imagespace", N_("Motion blur."))
_add("ImageSpace", "bLensFlare", "f4.imagespace", N_("Lens flare around bright lights."))
_add("ImageSpace", "bDoRadialBlur|iRadialBlurLevel", "nexus464", N_("Radial blur, which smears the edges of the picture."))

# [Interface]
_add("Interface", "bDialogueCameraEnable", "f4.interface", N_("Turns the camera to your character when they speak."))
_add("Interface", "bDialogueSubtitles", "f4.interface", N_("Subtitles for conversations you take part in."))
_add("Interface", "bGeneralSubtitles", "f4.interface", N_("Subtitles for speech around you."))
_add("Interface", "bShowCompass", "f4.interface", N_("Shows or hides the compass."))
_add("Interface", "bUseLargeEasyReadText", "bethesda", N_("Shows notes in a larger, easier view."))
_add("Interface", "fEasyReadBackgroundColorR|fEasyReadBackgroundColorG|fEasyReadBackgroundColorB", "bethesda", N_("Background color of the easier note view."))
_add("Interface", "fEasyReadTextColorR|fEasyReadTextColorG|fEasyReadTextColorB", "bethesda", N_("Text color of the easier note view."))
_add("Interface", "fFadeToBlackFadeSeconds", "nexus464", N_("Length of the fade from black after loading or fast travel."))
_add("Interface", "fMinSecondsForLoadFadeIn", "nexus464", N_("Shortest black screen after loading or fast travel. Lower gives you control sooner."))
_add("Interface", "iHUDColorR|iHUDColorG|iHUDColorB", "f4.interface", N_("Color of the HUD, as red, green and blue."))
_add("Interface", "uHUDActiveEffectWidget", "f4.interface", N_("Active effects on the HUD: 0 none, 1 only harmful, 2 all."))

# [InterfaceFX] and [Pipboy]
_FX = N_("Screen effects in menus, on the HUD and on the Pip-Boy: blur, scan lines and flicker. 0 turns this one off.")
_add("InterfaceFX", "bEnableFlickerMenus|bEnableScanlinesMenus|bEnableScanlinesPipboy|fBlurIntensityHUD|fBlurRadiusHUD|fBlurRadiusMenus|fScanlineFrequencyHUD", "nexus464", _FX)
_add("Pipboy", "bEnableFlickerPipboy|fBlurIntensityPipboy|fBlurRadiusPipboy|fScanlineScalePipboy", "nexus464", _FX)
_add("Pipboy", "fPipboyEffectColorR|fPipboyEffectColorG|fPipboyEffectColorB", "bethesda", N_("Color of the Pip-Boy, as red, green and blue."))
_add("Pipboy", "fQuickBoyEffectColorR|fQuickBoyEffectColorG|fQuickBoyEffectColorB", "bethesda", N_("Color of the Quick-Boy, as red, green and blue."))

# [LightingShader] and [LOD]
_add("LightingShader", "bScreenSpaceReflections", "segmentnext", N_("Reflections of what is on screen. 0 turns them off."))
_add("LOD", "fLODFadeOutMultActors", "nexus359", N_("How far away characters and enemies are drawn. The author calls 15 the maximum."))
_add("LOD", "fLODFadeOutMultItems", "tuning", N_("How far away items are drawn. Higher uses more video memory."))
_add("LOD", "fLODFadeOutMultObjects", "tuning", N_("How far away objects are drawn."))
_add("LOD", "fLODFadeOutMultSkyCell", "f4.lod", _IGNORED, no_effect=True)

# [MAIN]
_add("MAIN", "bCrosshairEnabled", "bethesda", N_("Shows or hides the crosshair."))
_add("MAIN", "bEnableCameraShake", "bethesda", N_("Camera shake."))
_add("MAIN", "bEnableMuzzleFlashes", "bethesda", N_("Shows or hides muzzle flashes."))
_add("MAIN", "bEnableWeaponImpactEffects", "bethesda", N_("Shows or hides impact effects of weapons that don't explode."))
_add("MAIN", "bEnablePowerArmorHUD", "bethesda", N_("Shows or hides the power armor HUD. 0 hides it."))
_add("MAIN", "bEnableQuestAutoTrackMain", "bethesda", N_("Whether new main quests start as active."))
_add("MAIN", "bEnableQuestAutoTrackSide", "bethesda", N_("Whether new side quests start as active."))
_add("MAIN", "bEnableQuestAutoTrackMisc", "bethesda", N_("Whether new miscellaneous quests start as active."))
_add("MAIN", "bEnableQuestAutoTrackEvent", "bethesda", N_("Whether new events start as active."))
_add("MAIN", "bSaveOnRest", "se.main", N_("Saves when you sleep. From the single-player games."))
_add("MAIN", "bSaveOnTravel", "se.main", N_("Saves when you travel. From the single-player games."))
_add("MAIN", "bSaveOnWait", "se.main", N_("Saves when you wait. From the single-player games."))
_add("MAIN", "bTransferLockSettingAllowConsumableUse", "camp_notes", N_("Whether you can still use locked food, drinks and chems."))
_add("MAIN", "bTransferLockSettingAllowCraftingUse", "infestations", N_("Whether crafting and repairs may use up locked items."))
_add("MAIN", "bUserAimAssistModelEnabled", "bethesda", N_("Aim assist for controllers."))
_add("MAIN", "bUseWaterHDR", "sk.main", _IGNORED, no_effect=True)
_add("MAIN", "fHUDOpacity", "bethesda", N_("How see-through the HUD is. 1 is solid."))
_add("MAIN", "fImageContrastHDR", "tuning", N_("Picture contrast in HDR. The author says the game puts 1.75 back."))
_add("MAIN", "fImageContrastSDR", "tuning", N_("Picture contrast without HDR."))
_add("MAIN", "fSkyCellRefFadeDistance", "f4.main", _IGNORED, no_effect=True)

# [MapMenu]
_add("MapMenu", "fMapMaxZoomScale|fMapMinZoomScale", "nexus464", N_("How far you can zoom the map in and out."))

# [Papyrus], the game's script engine
_add("Papyrus", "bEnableLogging", "papyrus", N_("Writes script logs to disk. 0 writes nothing."))
_add("Papyrus", "bEnableTrace", "papyrus", N_("Extra script log messages. Ignored when script logs are off."))
_add("Papyrus", "bEnableProfiling", "papyrus", N_("Measures scripts for developers and slows them slightly."))
_add("Papyrus", "bLoadDebugInformation", "papyrus", N_("Adds line numbers to script errors and uses more memory."))
_add("Papyrus", "fUpdateBudgetMS", "papyrus", N_("Time per frame for scripts. Higher helps scripts but may lower the frame rate."))
_add("Papyrus", "fExtraTaskletBudgetMS", "papyrus", N_("Extra time per frame for scripts when there is a lot to do."))
_add("Papyrus", "fPostLoadUpdateTimeMS", "papyrus", N_("Extra loading screen time for scripts to finish. Lower loads sooner."))
_add("Papyrus", "iMaxAllocatedMemoryBytes", "papyrus", N_("Most memory running scripts can use."))
_add("Papyrus", "iMinMemoryPageSize|iMaxMemoryPageSize", "papyrus", N_("Smallest and largest block of memory a script gets at once."))
_add("Papyrus", "iMaxStackDepth", "papyrus", N_("How deeply scripts can call each other before the game stops them."))

_add("Pipboy", "bQuickboyMode", "quickboy", N_("Switches the Pip-Boy to Quick-Boy mode."))

# [Particles], [SaveGame] and [ScreenSplatter]
_add(
    "Particles", "iMaxDesired", "nexus3677", N_("Most particles on screen, such as smoke and sparks. The normal value is 750 and lower is lighter."),
    caution=N_("A player reports that very low values hide flamethrower flames."), caution_source="nexus359",
)
_add("SaveGame", "fAutosaveEveryXMins", "segmentnext", N_("Minutes between automatic saves. The normal value is 10."))
_add("ScreenSplatter", "bBloodSplatterEnabled", "nexus3677", N_("Blood on the screen when you are hit. 0 hides it."))

# [TerrainManager] and [Texture]
_add("TerrainManager", "fBlockLevel0Distance|fBlockLevel1Distance|fBlockLevel2Distance|fBlockMaximumDistance", "f4.terrainmanager", N_("Distances where the far landscape changes to simpler versions. Lower is lighter."))
_add("TerrainManager", "fSplitDistanceMult", "f4.terrainmanager", N_("Multiplies the distances where the far landscape gets simpler."))
_add("TerrainManager", "fTreeLoadDistance|bShowLODInEditor", "f4.terrainmanager", _IGNORED, no_effect=True)
_add("Texture", "iTextureQualityLevel", "tuning", N_("Overall texture quality."))
_add(
    "Texture",
    "iLargeTextureArrayMipSkip|iTextureMipSkipBC1UNorm|iTextureMipSkipBC1UNormSrgb|iTextureMipSkipBC3UNormSrgb|iTextureMipSkipBC4UNorm|iTextureMipSkipBC5SNorm",
    "tuning", N_("Skips the most detailed version of some textures to save video memory. 0 keeps full detail."),
)
_add("Texture", "iTextureMipSkipMinDimension", "tuning", N_("Textures smaller than this always keep full detail."))
_add(
    "Texture", "iLargeTextureArrayCount", "performance", N_("Lowers texture complexity so that high-resolution textures can be used. The author says 8, 16 and 32 are valid."),
    caution=N_("The author says to use 32 if the game will not load."), caution_source="performance",
)

# [VATS]
_add(
    "VATS",
    "|".join(f"fModMenuEffect{part}Color{c}" for part in ("", "Highlight", "HighlightPA", "PA") for c in "RGB"),
    "nexus464", N_("Highlight color of targets in V.A.T.S., as red, green and blue."),
)

# [Water]
_add("Water", "bUseWaterDisplacements", "f4.water", N_("Ripples and trails when something moves through water."))
_add("Water", "bUseWaterDepth|bUseWaterReflections|bUseWaterRefractions", "f4.water", _IGNORED, no_effect=True)
_add(
    "Water", "bUseWaterHiRes", "f4.water", N_("High-resolution water. The wiki saw no visible difference."), no_effect=True,
    caution=N_("The wiki warns that 1 can make the game unstable or crash, above all in Fallout 76. The preset uses 1."),
    caution_source="f4.water",
)
_add("Water", "bReflectExplosions|bUseWaterShader|fInteriorWaterReflectionThreshold|uMaxExteriorWaterReflections|uSurfaceFPS", "sk.water", _IGNORED, no_effect=True)
_add("Water", "fNearWaterFogAmount|fNearWaterFogClamp", "nexus2807", N_("Murkiness under water. 0 makes it clear."))
_add("Water", "fNearWaterFogDistance", "nexus2807", N_("How far away the murkiness under water starts. A very high value removes it."))
_add("Water", "fWaterSSALevel", "nexus2807", N_("Ambient occlusion on water. 0 turns it off."))

# [Weather]
_add("Weather", "bFogEnabled", "nexus3677", N_("Fog near you. 0 removes most of it, and distant fog stays."))
_add("Weather", "bPrecipitation", "sk.weather", N_("Rain and snow."))
_add("Weather", "bWetnessOcclusion", "tuning", N_("The wet look on surfaces."), listed_in="Display")
_add("Weather", "bEnableWetnessMaterials", "f4.display", N_("Makes objects look wet when it rains."), listed_in="Display")
_add("Weather", "iRainOcclusionMapResolution", "tuning", N_("Detail of the map the game uses to work out where rain is blocked."))

# [Workshop]
_add("Workshop", "bClientShowWorkshopWeatherOverride", "bethesda", N_("Shows or hides weather at your C.A.M.P."))
_add("Workshop", "bClientEnableIntenseLightEffects", "bethesda", N_("Shows or hides intense weather effects."))
_add("Workshop", "bWorkshopStartInFreeCamera", "bethesda", N_("Build mode opens with the free camera."))
_add("Workshop", "bWorkshopFreeCameraStartAtPreviousFreeCameraLocation", "bethesda", N_("The free camera starts where you last left it."))
_add("Workshop", "bWorkshopFreeCameraControlsHoldToggle", "bethesda", N_("Whether you hold the free camera button or press it once."))
_add("Workshop", "fWorkshopFreeCameraRotationSpeed", "bethesda", N_("How fast the free camera turns."))
_add("Workshop", "fWorkshopFreeCameraTranslationSpeed", "bethesda", N_("How fast the free camera moves."))


def explain(section: str, key: str) -> Explanation | None:
    return EXPLANATIONS.get((section.strip().lower(), key.strip().lower()))


def source_for(section: str, key: str) -> Source | None:
    entry = explain(section, key)
    return SOURCES[entry.source] if entry else None


def source_label(section: str, key: str) -> str:
    """Short translated label for how well a setting is documented."""
    source = source_for(section, key)
    return tr(KIND_LABELS[source.kind] if source else NO_SOURCE_LABEL)


def full_text(section: str, key: str) -> str:
    """The translated explanation, or the text for a setting without a source."""
    entry = explain(section, key)
    if entry is None:
        return tr(NO_SOURCE_TEXT)
    parts = [tr(entry.text)]
    if entry.listed_in:
        parts.append(tr(LISTED_IN_TEXT, section=entry.listed_in))
    return " ".join(parts)
