# Fallout 76 Optimization & Performance Tweaks Guide

URL: https://f76.online/guides/performance-tweaks/
Author: owlyyy | Updated: 2026-12-28

## Quick Answer

To raise Fallout 76 FPS and stop stutter safely, set `iPresentInterval=0` while capping FPS in your GPU driver (60–141 FPS), disable volumetric lighting (`bVolumetricLightingEnable=0`), reduce shadow resolution from `2048` to `1024`, shorten sun shadow distance from `120000` to `32768`, and disable depth of field, motion blur, and lens flare in `Fallout76Custom.ini`.

## Starter `Fallout76Custom.ini` Block

```ini
[Display]
iPresentInterval=0
bVolumetricLightingEnable=0
iShadowMapResolution=1024
fDirShadowDistance=32768.0000
fShadowDistance=65536.0000
bSAOEnable=0
bMultiThreadedRendering=1
bShaderCache=1
fDefaultWorldFOV=100.0000

[ImageSpace]
bDoDepthOfField=0
bDynamicDepthOfField=0
bMBEnable=0
bLensFlare=0

[Grass]
fGrassStartFadeDistance=3000.0000

[General]
uMainMenuDelayBeforeAllowSkip=0

[Interface]
fFadeToBlackFadeSeconds=0.2000

[Controls]
bMouseAcceleration=0
```

## GPU, Hardware & Linux Notes

- **External FPS cap:** Always cap `Fallout76.exe` at 60–141 FPS when `iPresentInterval=0` is enabled so indoor Creation Engine physics do not lock movement.
- **NVIDIA laptops stuck at 210 MHz:** Use the reversible NVIDIA RTX Mobile 210 MHz Fix integrated in OwlManager76.
- **AMD terrain stretching:** Override Tessellation Mode to `16x` (or `8x`) in AMD Adrenalin.
- **Windows hardware bottlenecks:** Enable RAM XMP/EXPO and Resizable BAR, check BIOS age, and keep SSD usage under 80% with NTFS TRIM.
- **Linux / Steam Deck:** Use `dxvk.conf` (`dxgi.syncInterval = 0`, `d3d11.presentInterval = 0`, `dxgi.maxFrameRate = 120` or `45`/`60` on Deck) and `gamemoderun gamescope -W 1920 -H 1080 -r 120 -f -- %command%`.

Apply all 558 Featured preset values with automatic backups using [OwlManager76](https://f76.online/#download) or compare files in [Web Studio](https://f76.online/app/).
