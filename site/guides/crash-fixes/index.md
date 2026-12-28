# Fallout 76 Crash Fixes on PC (D3D11, Overlays & Freezes)

URL: https://f76.online/guides/crash-fixes/
Author: owlyyy | Updated: 2026-12-28

## Quick Answer

When Fallout 76 crashes to desktop on PC, stop conflicting D3D11/DXGI overlays (RTSS, MSI Afterburner, Nahimic, ASUS Sonic Studio, Overwolf, AMD Adrenalin), cap FPS externally if `iPresentInterval=0` is set, quarantine competing `d3d11.dll`/`dxgi.dll` proxies in the game root folder, and inspect Windows Event ID 1000 to identify the exact faulting module.

## Windows Event Viewer Code Decoder

- `0xc0000005` (`STATUS_ACCESS_VIOLATION`): Corrupted D3D11 hook, outdated plugin/Address Library, or unstable RAM XMP.
- `0xc00000fd` (`STATUS_STACK_OVERFLOW`): Infinite hook recursion between two D3D11/DXGI injectors (e.g., RTSS + ReShade/xScal).
- `0xc0000409` (`STATUS_STACK_BUFFER_OVERRUN`): Fatal C++ abort or ABI mismatch in a DLL/plugin.
- `0xc000007b` (`STATUS_INVALID_IMAGE_FORMAT`): 32-bit DLL dropped into 64-bit `Fallout76.exe`.
- `0xc0000135` (`STATUS_DLL_NOT_FOUND`): Missing VC++ x64 runtime or dependency.
- System Event ID `4101`: GPU driver TDR timeout (cap FPS, test stock clocks, check temps).

## Hard PC Freezes & Mod Isolation

- Cap FPS at 60–141 FPS externally, set an SSD custom page file (`4096`–`16384` MB), clear Windows DirectX Shader Cache, verify game files, and test Borderless Windowed (`bBorderless=1`, `bFull Screen=0`).
- If the whole PC locks up with looping audio, test disabling Windows 11 Core Isolation Memory Integrity temporarily.
- After Bethesda patches, isolate broken mods in half-splits (Bisect Half) or run D3D11 Crash Guard in [OwlManager76](https://f76.online/#download) with preview-first dry-runs and one-click Restore All.
