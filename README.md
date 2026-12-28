# OwlManager76

**English** | [Polski](README.pl.md)

Cross-platform **Fallout 76 Mod Manager, BA2 Load Order Manager & INI Studio** with a real-time Fallout 76 Look & Feel preview, Easy/Advanced modes, multi-platform game profiles, and a zero-install Browser Web Studio.

- **Website & Downloads:** <https://f76.online/>
- **Zero-Install Web Studio:** <https://f76.online/app/>
- **Version:** `1.4.2 Beta` (`10.4.2`)
- **License:** [GNU GPL v3.0 or later](LICENSE)

---

## Features

- **Easy & Advanced Modes:** Friendly icon-driven presets for newcomers, plus a full sortable/searchable INI audit grid with recommended threshold comparisons (`OPTIMAL` / `WARN` / `INFO`).
- **Tutorial:** Four short parts at the first start say what INI tweaks are and show the difference the Featured preset makes. The Tutorial button at the top opens it again.
- **Real-Time Fallout 76 Look & Feel Preview:** Live offscreen-tested visual preview widget reflecting FOV, shadow quality, volumetric lighting, fog, grass, DoF/motion blur, Power Armor HUD, Quick-Boy, and Pip-Boy RGB colors before saving.
- **Multi-Checkbox Mod File Selection & Smart Archive Extraction:** Handles `.ba2`, `.zip`, `.7z`, and `.rar` archives including nested `Data/` and `Strings/` folders, automatic conflict/config backups, and timestamped rollback snapshots.
- **Multi-Platform Game Profiles:** Auto-detects **Steam** (including custom `libraryfolders.vdf` libraries), **Xbox / Game Pass** (`Project76*.ini`), **Steam PTS**, and **Linux Proton / Vulkan** (`compatdata` + DXVK config helpers).
- **Comment-Preserving INI Editing:** Atomic writes with timestamped backups for both `*Custom.ini` and `*Prefs.ini`, plus deduplication and ordering checks for `sResourceIndexFileList`.
- **Optional Nexus Mods Integration:** Direct CDN downloads when `NEXUS_API_KEY` is provided, or browser-assisted download prompts with no API key required.
- **Mod Update Alerts:** Lists installed mods that have a newer file on Nexus Mods, with separate choices for updating the app, the mod list and each mod. No API key required.
- **Performance and Fixes (Windows):** NVIDIA driver profile for Fallout 76 with Undo, shader cache cleaning, overlay advice, an optional 0.5 ms system timer and a link to Stuttometer. The app refuses to change game files while the game is running.
- **D3D11 Crash Guard (Windows):** Bundled diagnostic engine for Fallout 76 / xScal crashes, D3D11/DXGI hook collisions, conflicting overlays, persistent audio OSD services, proxy DLL and plugin PE checks, Windows Event Log correlation, preview-first reversible fixes with optional UAC elevation, live crash watch on launch, report export, and standalone TUI.
- **Windows System Optimizer (Windows):** Read-only hardware & BIOS audit (BIOS/motherboard age risk breakdown, chipset/Wi-Fi/GPU/audio driver age check, unresolved PnP errors, RAM XMP/DOCP/EXPO mismatch, Resizable BAR status, CPU/GPU/SMART temps & Event ID 37 throttling), biggest directories scanner, safe NTFS SSD TRIM (protects EFI/ESP and Unknown/Linux partitions), safe space reclaim, and preview-first reversible performance & StartAllBack-like Windows 11 shell tweaks.
- **Nexus Mods Collections:** Browse Fallout 76 Collections (`★ Collections`) and open each collection's mod list directly in the browser, with obsolete and adult content visible by default.
- **English & Polish:** The app, the website and the Web Studio are fully available in both languages, with Fallout 76's own Polish terms. English is the default; switch at the bottom of the app window or in the website menu.
- **HTTPS Auto-Updater:** Pure-stdlib updater with SHA-256 verification, optional HMAC-SHA256 manifest signatures, zip-slip/decompression-bomb guards, and backup/rollback staging.

---

## Download & Install

### Windows (10 / 11 x64)

1. **Portable ZIP (Recommended):** Download `OwlManager76-10.4.2-windows-x64.zip` from [f76.online](https://f76.online/#download) or GitHub Releases, extract to a folder of your choice, and run `OwlManager76.exe`.
2. **Setup Installer (`.exe`):** Download `OwlManager76-10.4.2-windows-installer.exe` (built with Inno Setup 6, `PrivilegesRequired=lowest` — no Admin/UAC prompt required). Supports optional portable mode via checkbox or:
   ```powershell
   .\OwlManager76-10.4.2-windows-installer.exe /VERYSILENT /DIR="D:\Tools\OwlManager76" /PORTABLE /TASKS=""
   ```
3. **Verify SHA-256 (PowerShell):**
   ```powershell
   Get-FileHash .\OwlManager76-10.4.2-windows-x64.zip -Algorithm SHA256
   ```

> **Note on unsigned binaries:** Until Authenticode code signing is active, Windows SmartScreen or browsers may display an *"Uncommon download"* / *"Unknown publisher"* prompt on the `.exe` installer. Compare the SHA-256 hash against `SHA256SUMS.txt` on the release page, or use the Portable ZIP.

### Linux / Steam Deck / Bazzite / Immutable Distros

- **One-Click Self-Extractor (`.run`):** Download `OwlManager76-10.4.2-linux.run`, mark executable, and run it (verifies embedded SHA-256 before extracting; creates a `.desktop` launcher without needing root or `rpm-ostree` layering).
- **Portable Tarball (`.tar.gz`):** Extract `OwlManager76-10.4.2-linux.tar.gz` and run `./launch_linux.sh`.
- **HTTPS Install Script:**
  ```bash
  curl --proto '=https' --tlsv1.2 -sSf https://f76.online/install.sh | bash
  ```

### Run from Source

Requires Python 3.11–3.13 (recommended for prebuilt PyQt6 wheels).

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux / macOS:
source .venv/bin/activate

pip install -r requirements.txt
python main.py
```

Optional environment variables:

| Variable | Purpose |
| :--- | :--- |
| `NEXUS_API_KEY` | Optional Nexus Mods API key (preferred over saving in GUI config) |
| `OWLMANAGER_HOME` | Override data/config/log root for fully portable installs |
| `OWLMANAGER_BA2_DIR` | Optional folder with your own `ba2_engine.py` / `ba2_studio.py`, used instead of the built-in BA2 tools |
| `OWLMANAGER_PYTHON` | Override Python binary used by `launch_linux.sh` |
| `OWLMANAGER_UPDATE_SECRET` | Optional HMAC-SHA256 secret for verifying update manifests |

---

## Running Tests & Verification

```bash
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
python scripts/verify_site.py --static-only
python scripts/verify_app.py --static-only
```

### Translations

English text in the code is the lookup key; Polish lives in `owlmanager76/locale/pl.json` (app) and `scripts/site_pl.json` (website). After changing a text:

```bash
python scripts/check_translations.py   # app texts without a Polish translation
python scripts/build_site_pl.py        # rebuild site/pl/ from the English pages
```

---

## Code Signing Policy

Free code signing is provided by [SignPath.io](https://about.signpath.io/), certificate by [SignPath Foundation](https://signpath.org/) *(application pending / active once issued)*.

- Release binaries are compiled transparently from this public repository via GitHub Actions (`.github/workflows/release.yml`).
- Only official OwlManager76 release artifacts built from tagged commits are submitted for signing.
- Full roles, provenance, and artifact scope are documented in [CODE_SIGNING.md](CODE_SIGNING.md).

## Privacy Policy

- OwlManager76 collects **no telemetry, analytics, or crash uploads**.
- Configuration, backups, logs, and mod staging stay locally on your machine (Windows Known Folders / XDG paths, or inside the app folder when `.portable` is present).
- The app contacts `https://f76.online` for app updates and Nexus Mods for browsing, downloads and mod updates. Checking your mods sends the Nexus IDs of the installed mods to Nexus Mods. Update checks at startup run only if you turn them on. NVIDIA Profile Inspector is downloaded from GitHub the first time you apply the NVIDIA driver settings.

## Security & Contributing

- Security policy & reporting: [SECURITY.md](SECURITY.md)
- Contributing & PR guidelines: [CONTRIBUTING.md](CONTRIBUTING.md)
- Release history: [CHANGELOG.md](CHANGELOG.md)

## License

OwlManager76 is licensed under the **GNU General Public License v3.0 or later** (`GPL-3.0-or-later`). See [LICENSE](LICENSE) for full terms. Standalone builds bundle PyQt6 (GPL v3) and Pillow.
