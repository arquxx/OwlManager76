# Changelog

All notable changes to OwlManager76 are documented in this file. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and Semantic Versioning.

## [Unreleased]

## [10.4.3] - 2026-12-29

The app calls this version 1.4.3 Beta. Its number is 10.4.3.

### Added
- **Always Open as Administrator Prompt & Auto-Elevation (Windows):** Added a one-time setup/standalone prompt and Settings checkbox (`always_run_as_admin`, `admin_prompt_asked`) with `--no-elevate` loop protection and skipping COM fallback on user-cancelled UAC (`rc` 5 / 1223).
- **Tray "Run on startup" Checkbox:** Added a checkable `Run on startup` action to the system tray menu, synced with `chk_start_os` and automatically reverting if `set_autostart()` fails.
- **Website Preview & Comparison Overhaul (`f76.online`):** Updated hero messaging to *"Fallout 76, but it just works."*, removed obsolete legacy migration / "Meh?" / "What's new in 1.4 Beta" blocks, added a 6-tab desktop preview with paired EN/PL screenshots, added a comparison table highlighting the private-to-public 109-rule INI engine heritage, and documented lightweight `--tk` / `v3.1.0` / `v4.2.0` options.

### Fixed
- **Linux Optimizer Exception Hardening:** Added `OSError`/`ELOOP`/`PermissionError`-safe filesystem helpers and per-probe isolation in `owlmanager76/linux_optimizer.py`, guarded empty `scheduler` splits, `os.uname()` fallback, and empty `apply_cmd` report lines; added HTML escaping, clipboard `None` checks, quitting/`RuntimeError` guards, `ValueError` and empty-path checks, and `try/except` around `apply_ini_overrides()` and report export in `owlmanager76/linux_optimizer_ui.py`.

## [10.4.2] - 2026-12-28

The app calls this version 1.4.2 Beta. Its number is 10.4.2.

### Fixed
- **Quick System Setup Startup Crash (`NameError: QDialogButtonBox`):** Imported `QDialogButtonBox` in `owlmanager76/qt_gui.py`, added `None` button guards and modal-overlap protection in `_maybe_prompt_system_setup()`, synced an already-open Owl Chat overlay with the chosen setting, and added an AST undefined-name CI guard across `owlmanager76/`.
- **Async Category & View Switching (Main-Thread Stutter Fix):**
  - **Browse Mods Categories:** Replaced per-card directory-wide `Path.glob()` thumbnail scans with O(1) direct URL cache lookups in `owlmanager76/thumb_cache.py`; moved thumbnail disk reads, network fetches, `QImage` decoding/center-crop smooth scaling, and periodic cache pruning completely off the UI thread (with a 256-entry in-memory LRU `QPixmap` cache and immediate cancellation on category switches); added progressive 12-card chunked rendering for Easy Mode cards, `setUpdatesEnabled(False)` batching for mod/INI trees, cached icon pixmaps, and skip-unchanged nav/pill restyling.
  - **Sidebar Categories / Views:** Moved synchronous filesystem and process scans off the main UI thread for **Home** (`_refresh_home_cards`), **Settings / Backups** (`_refresh_backups_view`), **Performance** (`process_names()`, timer probe, and INI V-Sync reads), **Companion Tools** (`refresh_local_async()`), and **Photo Gallery** (async directory discovery + scan, throttled `TaskGroup` off-thread thumbnail `QImage` decode, and 18-card chunked grid rendering).
  - **Cursor & Teardown Hygiene:** Refcounted background task `BusyCursor` state in `_run_bg()` and cleanly stopped/cancelled all new timers and `TaskGroup` workers in `closeEvent()`.

## [10.4.0] - 2026-12-28

The app calls this version 1.4.0 Beta. Its number is 10.4.0.

### Added
- **In-Game Owl Chat Overlay Integration:** Click-through ghost mode (`Ctrl+Shift+T`), global show/hide hotkey (`Ctrl+Shift+O`), auto-show when Fallout 76 starts, auto-fade after idle in ghost mode, faster in-game polling (`2s`), and one-click `Fallout76Prefs.ini` Borderless Windowed switch with timestamped backup.
- **Auth0 OIDC Verification & Security Hardening (Chat Backend & Web):** Optional pure-stdlib RS256 JWKS Bearer JWT verification (`AUTH0_DOMAIN`, `AUTH0_CLIENT_ID`, `AUTH0_AUDIENCE`, `AUTH0_REQUIRED`), `GET /api/chat/auth-config`, PKCE (`S256`) sign-in on desktop loopback and web (`/chat/`) with in-memory access tokens only, verified `✓` message badges, trusted-proxy IP check (only honors `X-Real-IP`/`X-Forwarded-For` from loopback), per-room nonce replay protection (`HTTP 409`), and moving web passphrase storage from `localStorage` to `sessionStorage`.
- **Encrypted DNS (SSL / DNS-over-HTTPS & DoT):** One-click preview-first switcher in Windows System Optimizer supporting Cloudflare (`1.1.1.1`), AdGuard (`94.140.14.14`), Quad9 (`9.9.9.9`), Google (`8.8.8.8`), and Automatic DHCP for the current primary adapter or all active adapters with rollback support; copy-first `systemd-resolved` DNS-over-TLS guidance added to Linux Optimizer.
- **Quick System Setup Prompt & >80% Disk Health Alerts:** Startup prompt offering login auto-startup, automatic in-game Owl Chat overlay, and System Optimizer launch; automatic background fixed-drive usage check (strictly skipping active EFI partition `K:`) with a dismissible warning banner and one-click preview-first actions for **Clean Temp**, **Trim SSDs**, and **Loosen Up Disk Space**.
- **Expanded Safe Space Reclaim:** Added `WindowsTemp` (`C:\Windows\Temp` >1h old, Admin) and `RecycleBin` cleanup targets.

## [10.3.0] - 2026-12-27

The app calls this version 1.3.0 Beta. Its number is 10.3.0.

### Added
- **Floating Encrypted Owl Chat & Web Client (`/chat/`):** cute frameless, translucent, always-on-top, resizable desktop overlay (`owlmanager76/chat_widget.py`) and strict-CSP web client (`site/chat/`) backed by a hardened pure-stdlib Python server (`scripts/chat_server.py`, SQLite WAL, sliding-window rate limits, at-rest double encryption). Shared PBKDF2-HMAC-SHA256 + SHA-256-CTR + HMAC-SHA256 Encrypt-then-MAC wire format (`v1`), Discord-like markdown (XSS-safe), emoji shortcodes, Steam/F76 nickname detection, and custom rooms/passphrases.
- **In-App Fallout 76 Photo Gallery:** `PHOTO GALLERY` view (`owlmanager76/gallery.py` + `gallery_ui.py`) discovering Windows, OneDrive, and Linux Proton `Photos` folders with async cached JPEG thumbnails, filtering, sorting, and full-size lightbox (`Copy Image`, `Save As...`, `Open File`, `Delete`).
- **Auto-Startup, System Tray, Live Sensors, Free RAM & Async Pool:** OS login auto-startup (`--minimized` via Windows `HKCU\...\Run` or Linux XDG autostart), `QSystemTrayIcon` with close-to-tray, `QThreadPool` async runner (`owlmanager76/system_tools.py`), safe working-set RAM cleaner, live CPU/RAM/GPU status-bar & tray sensors with optional periodic logging, and one-click Windows elevation relaunch offer.
- **Multi-Distro Linux System & Gaming Optimizer:** replaces the basic Linux view with `LINUX OPTIMIZER` (`owlmanager76/linux_optimizer.py` + `linux_optimizer_ui.py`) covering Arch/CachyOS, Bazzite, Fedora Atomic, SteamOS, Fedora/Nobara, Ubuntu/Debian/Pop!_OS/Mint, and openSUSE — kernel cmdline/sysctl drop-ins, `sched_ext`, I/O schedulers, competing power-daemon checks, Proton Experimental/GE/CachyOS discovery & ranking, Gamescope + Steam Launch Options builder (`--mangoapp` deduplication), and DXVK/QoL INI tools (copy-first, never runs `sudo`).

### Fixed
- **Updater Pre-1980 ZIP Timestamp Bug:** passed `strict_timestamps=False` in `updater.create_app_backup()` and `scripts/build_release.py` so files with pre-1980/post-2107 mtimes clamp cleanly instead of failing with `ValueError`.
- **Hardened External URL Launching:** `safe_open_url()` restricts external launches to `https://`, `http://`, and `steam://` schemes.

## [10.2.0] - 2026-12-27

The app calls this version 1.2.0 Beta. Its number is 10.2.0.

### Added
- **Windows System Optimizer (Windows):** first-class diagnostic and safe remediation module powered by the bundled `assets/tools/OwlManager76.WindowsOptimizer.ps1` engine (PowerShell 5.1/7, strict UTF-8 JSON envelope, COM `ShellExecute` elevation support, full EN + PL localization).
  - **Motherboard & BIOS Age Risk Audit:** reports motherboard vendor/model/revision, BIOS version/release date/age, vivid age-tiered breakdown of missing CPU microcode/security patches (Sinkclose, Zenbleed, Downfall), fTPM/AGESA/ME stutter fixes, DDR/XMP stability, ReBAR, and Secure Boot certificate updates, plus direct vendor BIOS support links and a safe update checklist.
  - **RAM XMP / DOCP / EXPO & Resizable BAR Caveats:** detects rated vs. running memory clock mismatches, single-channel configurations, and legacy 256 MB BAR windows with step-by-step BIOS guidance.
  - **Temperatures, Clocks & Throttling:** live read-only CPU clock/load, `nvidia-smi` GPU temp/power/throttle flags, ACPI thermal zones, SMART drive temp/wear, and 7-day Windows Event ID 37 throttling history.
  - **Outdated Drivers & Unresolved PnP Errors:** audits signed drivers across `Display`, `Net` (Wi-Fi/LAN), `MEDIA` (Audio), `SCSIAdapter`, `DiskDrive`, `System` (Chipset), `Bluetooth`, and `USB` (2+ yrs WARN, 4+ yrs HIGH) plus Device Manager error codes (`ConfigManagerErrorCode != 0`).
  - **Performance & StartAllBack-like Shell Tweaks:** 16 preview-first reversible tweaks with rollback (`HAGS`, Game Mode, windowed optimizations, GameDVR off, network throttling, Ultimate Performance with Process Lasso guard, DiagTrack/telemetry, classic full context menu, left taskbar, hide taskbar clutter, Bing search off, transparency off, zero-delay menus, best-performance visuals, Start tips off).
  - **Safe NTFS TRIM, Biggest Directories & Space Reclaim:** protects EFI System Partitions (`mountvol` + GPT GUID) and Unknown/Linux partitions during `TrimDisks`, scans top child directories (skipping reparse points), and previews safe reclaim targets (`UserTemp`, `DeliveryOpt`, `WindowsUpdateCache`, reversible `DismComponentCleanup` without `/ResetBase`).
- **Nexus Mods Collections Browser:** added `★ Collections` category, Easy-mode pill, and Advanced lens backed by Nexus GraphQL v2 (`collectionsV2` and `collectionRevision`) with deduplicated mod list viewing directly inside Browse Mods.

### Changed
- **Browse Default Filters:** disabled hiding of obsolete and adult content by default in both Nexus API helpers and the Qt / legacy Tk browse UIs.

## [10.1.1] - 2026-12-26

The app calls this version 1.1.1 Beta. Its number is 10.1.1.

### Added
- **Vital Actions Bar (My Mods / Load Order):** icon-labeled toolbar for **Refresh / Reload**, **Verify Health** (mod structure & configs), **Attempt to Fix** (runs safe auto-fixes with backups), **Import Instance...**, and **Export Instance...**.
- **Exported Instance Import:** restore a previously exported OwlManager76 instance folder with a preview-first file picker, automatic Steam ↔ Game Pass INI name translation, backup before overwrite, and protection against overwriting game executables or base INIs.
- **Mod Browser Enhancements:** cached Nexus Mods thumbnails (lazy-loaded on disk via `owlmanager76/thumb_cache.py`), clearer descriptions on cards, **Presets: Yes / No** indicator in both Easy cards and the Advanced table, and **Hide mod managers** enabled by default (direct ID/link search still finds them).
- **Companion Tools Hub:** auto-updating GitHub Releases installer/updater for `Nvidia-RTX-Mobile-210MHz-Fix`, `NifSkope`, `JPEXS FFDec`, and `nvidiaProfileInspector` (opt-in auto-check).
- **Laptop AMD Overlay Suppression (Crash Guard):** `SuppressAmdOverlay` action disables `\StartCN`/`\StartDVR` auto-respawn tasks, stops mutual watchdog overlay processes, and restores cleanly via rollback without touching the AMD iGPU display driver.

### Changed
- **Fraudulent Mod Flag:** marked *Text Chat (Now with Clans)* by Liyalai (`#151`) as fraudulent, removed it from Featured picks, highlighted it with a warning badge in search results, and required explicit confirmation before downloading.

## [10.1.0] - 2026-12-26

The app calls this version 1.1.0 Beta. Its number is 10.1.0.

### Added
- **D3D11 Crash Guard (Windows):** first-class diagnostic and remediation module powered by the bundled `assets/tools/OwlManager76.D3D11CrashGuard.ps1` engine (PowerShell 7 preferred, Windows PowerShell 5.1 fallback, UTF-8 strict JSON/NDJSON IPC, full EN + PL localization).
  - **Verdict Summary Card:** severity badge (`CRITICAL` / `HIGH` / `INFO`), headline, mechanism explanation, stale `xscal.log` notice, correlated evidence list, and dynamic one-click buttons driven by `Verdict.RecommendedActions`.
  - **Overlays, Services & Registry Hooks Audit:** risk-sorted running overlay list with PIDs and protected-launcher/service badges, `GameBar` / `GameDVR` / `AppInit_DLLs` / WER `LocalDumps` status, and live injected DLL inspection when Fallout 76 is running.
  - **xScal & Directory Audit:** xScal vs. Address Library version-skew indicator, D3D11 hook-boundary warning, root proxy DLL audit with owner & PE bitness checks, active plugin DLL audit highlighting non-x64/corrupt binaries, quarantine list, and `xscal.log` tail viewer.
  - **Windows Event Logs & Dumps:** Event ID `1000` crash table, Event ID `1001` WER count, Event ID `4101` GPU TDR count, local `.dmp` dump viewer with folder shortcut, and WER `LocalDumps` enable control.
  - **Preview-First Reversible Remediation:** every mutating action (`KillOverlays`, `QuarantineProxies`, `QuarantinePlugins` with FaultingOnly / All / BisectHalf / KeepSingle modes, `DisableXScalPriority`, `EnableWerDumps`, `RestoreAll`) runs `-DryRun` first and displays exact planned changes before applying, offers UAC elevation (`Run as Administrator`) when needed, records rollback state in OwlManager76 app data, and refreshes the xScal plugin panel automatically afterwards.
  - **Live Crash Watch (`WatchStream`):** asynchronous NDJSON monitoring with **Watch Next Launch**, optional **Auto-watch on PLAY**, clean process termination on stop/exit, and immediate alert modal on `crash_captured` or `silent_d3d11_crash`.
  - **Developer Audit Trace, Export & Standalone TUI:** collapsible `auditTrace` drawer, `.txt` diagnostic report export, and optional standalone 7-tab interactive terminal launcher.

## [10.0.1] - 2026-12-26

The app calls this version 1.01 Beta. Its number is 10.0.1.

### Added
- **Tutorial** at the first start, in four short parts: an owl on an old TV says what INI tweaks are, shows the same valley before and after the Featured preset with the real values, and leads to your game and the preset. Rookies get plain words and Easy mode, insiders get the INI names and Advanced mode. Skip it at any time, and open it again with the Tutorial button at the top of the app.
- **Website:** a one-minute welcome tour at `/welcome/`, in English and Polish, linked from the home page. An owl in a bar shows what the tweaks change, with real before and after values: the file itself, two starts running side by side in real time, the view with and without the file, and the side effects. Newcomers get plain words and insiders also see the INI names.

### Fixed
- A mod download that breaks off halfway starts again. Before, the half file was taken for the whole one.
- Requests that fail because of a dropped connection are tried again, and the message says in plain words what happened.
- Checking your mods without a connection stops after the first failed request instead of trying each mod.
- On Windows, the Polish tutorial window now gives its pages enough height so the final step fits cleanly without clipping.

## [10.0.0] - 2026-12-24

The first beta. Versions up to 4.2.0 were alphas. The app calls this version 1.0 Beta. Its number is 10.0.0, so that older versions see it as newer.

### Added
- **See what a preset changes before you apply it.** Each preset opens a window that says what it does, who it is for and what to know first. It lists every setting with its current and new value.
- **A source for every explanation.** Each explained setting links to the page that describes it: Bethesda, a Fallout 76 guide, or a wiki for an older game on the same engine. When no reliable source was found, the app says so.
- Warnings on settings that a source links to crashes, stutter or jagged edges.
- Undo right after applying a preset. It puts both INI files back exactly as they were.
- **Performance and fixes page**, in Easy and Advanced mode. Nothing on it changes by itself.
  - **NVIDIA driver settings for Fallout 76:** 16x anisotropic filtering, Fast V-Sync and a frame rate limit of 62 or 122 FPS. A higher limit needs a second yes, because it can break the game's physics. Only the driver's profile for Fallout 76 changes, and Undo puts the old values back. NVIDIA Profile Inspector makes the change. It is downloaded from its GitHub page the first time and checked.
  - **Shader caches:** shows the size of the DirectX, NVIDIA and AMD caches and clears the ones you tick.
  - **Overlays:** how to turn off each common overlay, and which of the programs is running now.
  - **0.5 ms system timer** while the game runs, off by default. The page says what your Windows version allows.
  - A link to Stuttometer, a free tool that shows what causes a stutter.
- **Files are safe while you play.** While Fallout 76 is running, the app shows a banner and refuses to save settings, install or copy mods, restore backups, change the driver or clear caches.
- **Sound window (Windows).** Keep the game's sound and microphone when a headset or other device disconnects, and choose where they go at any time from the tray, without restarting the game. It needs the free VB-CABLE by VB-Audio, which you install from its own page.
- 3D sound for stereo headphones: the app installs and removes the X3DAudio HRTF add-on that you download. It warns that Bethesda doesn't support mods and that a ban can't be ruled out.
- **Loading screen** at start, with one of three pictures in English or Polish, with a progress bar and the step the app is on.
- **Error window** with a report you can save to a file or copy. It opens for unexpected errors, failed tasks and a failed start. The report leaves out your user name in folder paths and your Nexus Mods key.
- **Mod update alerts.** The app compares your installed mods with the newest files on Nexus Mods and lists the ones with a newer version. Check from My mods or Setup, or let it check when the app starts. No API key is needed.
- **Updates window** with separate choices for the app, the mod list and your mods. You can update only the mods you pick, or skip a version.
- **Mod list refresh.** The built-in list that recognises your mods can be brought up to date from Nexus Mods without waiting for a new app version. Only changed mods are fetched.
- **Mods per page** in Browse mods and Get mods: pick a number or type your own, from 5 to 200. The app remembers it.
- **Keyboard shortcuts in the mod browser** for searching, changing pages, reloading, ticking, opening and downloading mods. Press F1 or the Shortcuts button for the list.
- A Downloads column, a button that reverses the sort order, and sorting in Easy mode.
- **Donate button** at the top of the app. It opens a window with QR codes and links for PayPal and Revolut, and with invitations to Revolut and ZEN. The window says that owlyyy gets a reward for those. The Revolut invitation disappears 8 hours before its offer ends.
- After you apply tweaks, the app asks for a donation once when you open it again. It asks at most once a month, and never again after you press "Don't ask again" or open a link.
- **Website:** the same donation links at the bottom of the page, and over the page after a download starts.
- **Website:** a "What's new in 1.0 Beta" section with pictures of the new windows, and a note for Windows users on 4.2.0 or older, who have to download this version by hand once.

### Changed
- **Two preset values that guides link to crashes now use the values those guides give:** `iMinGrassSize` is 20 instead of 28, and `bUseWaterHiRes` is 0 instead of 1. Grass may look slightly denser. The INI check now recommends the same values.
- Presets have fuller descriptions, and each step says what to do next.
- The Web Studio shows the same descriptions, sources and list of changes. Its presets no longer overwrite your screen size.
- **Sorting in Browse mods covers all results**, not only the page on screen. Click Name, Endorse, End/Mo, End%, Updated or Downloads. The other columns arrange the current page.
- Sorting by momentum, endorsements per month or endorsement ratio, and filtering by standing, compare up to 400 mods instead of 80.
- The first-start question about update checks now also covers mods. If you answered it before, the mod check stays off until you turn it on.
- Requests to Nexus Mods name the app and its version, as the Nexus Mods API policy asks.

### Fixed
- If one INI file can't be saved, applying a preset leaves both files unchanged.
- Installing the X3DAudio HRTF mod left out its `hrtf` folder, and with xScal installed put the DLL in the wrong place.
- Errors in background threads were only written to the log. They now open the error window.
- Several errors at once opened a stack of messages. They now share one window.
- A sort choice in Browse mods could be overridden by the last clicked column.
- Rising, Hidden gems and the other quick filters did nothing while Featured was open.
- **In-app update on Windows.** The installed and portable Windows app downloaded the source package, reported success and stayed on the old version. It now takes the Windows package, replaces its files after closing, and starts again. A package for another kind of install is refused before any file changes. Windows users on 4.2.0 or older need to download this version by hand once, and the update window now tells them.
- "Rollback Update" in the Windows app, which could not replace its own running files.
- The backup made before an update holds only the program files, not your settings, backups and downloads in the same folder.
- **Saving an INI file keeps text it did not change.** Files in an older Windows encoding keep their Polish letters, and mod names with `#` or `;` stay whole in the load order. Line endings and the spacing before comments stay as they were. The merge editor keeps a file's encoding too.
- The update reminder no longer opens on top of another open window. The banner still shows the update.

## [4.2.0] - 2026-12-23

### Added
- **Full Polish version** of the app, the website, the Web Studio, the Windows installer and the README, using Fallout 76's own Polish terms. English stays the default.
- Language menu at the bottom of the app window and in Settings › Appearance & Updates. On a Polish system the app offers Polish once, at first start.
- The website offers the Polish pages (`/pl/`, `/pl/app/`) to visitors whose browser is set to the Polish time zone or language. It never switches on its own and sends nothing to a location service.
- Polish letters in the bundled National Park font.

### Fixed
- **BA2 Studio page works on every install.** Inspect, Audit, Extract and Open in BA2 Studio needed two files that were never shipped with the app. They are now built in, including in the installed Windows app.
- Extract lists the files it could not write, and Inspect says when its list is shortened.

## [4.1.0] - 2026-12-23

### Changed
- **Desktop interface redesign** to match the website: vault blue and gold, the illustrated valley and owl, one-colour icons, and the National Park typeface bundled with the app (SIL Open Font License).
- Start opens on the valley scene, with picture tiles for Get mods, My mods, Game look and Setup. Every page has a strip of the same scene, drawn in the colours of the active theme.
- Easy home shows whether the game was found and offers **Play** or **Find my game** accordingly.
- Page titles, descriptions, and button labels use plain wording. "Lens" and "Check" controls in Browse and Downloader have shorter names.
- Cards, presets, and Setup reflow into fewer columns in narrow windows.
- Load order, xScal plugins, and the recommended mods bar follow the same style, and their buttons wrap to a new row in narrow windows.
- The browser editor and the website's share image use the same look as the app and the landing page.

### Fixed
- White page backgrounds in dark themes when the operating system uses a light palette.
- Icons, status colours, and Activity Log lines that kept the previous theme's colours after switching themes.
- Missing `&` in tab, button, and group labels.
- Controls cut off at the minimum window size in Browse, Downloader, Get mods, Setup, and Game look.
- Light theme accent text contrast.

## [4.0.2] - 2026-12-20

### Fixed
- **Manual (Non-API-Key & Free-Account) Nexus Download Continuity (`owlmanager76/manual_download.py`, `qt_gui.py`):** Added `ManualDownloadWatcher` and `ManualNexusDownloadDialog` that snapshots OS and app Downloads folders, opens Nexus `?tab=files`, watches for browser `.crdownload`/`.part` downloads to finish and stabilize, matches `-<mod_id>-` filenames, and automatically runs the full inspect, variant/config picker, install, INI registration, and `mod_registry.json` linking pipeline (with manual file pick, Drag & Drop, and automatic HTTP `403` non-Premium fallback).
- **Windows Temp Folder & Installer Extraction Hardening (`owlmanager76/paths.py`, `archive_extract.py`, `updater.py`, `main.py`, `scripts/owlmanager76.iss`):** Added verified multi-fallback `get_safe_temp_root()` / `safe_temp_dir()` preferring app-local cache temp over broken or AV-blocked `%TEMP%`, resilient AV-lock cleanup retries, frozen-ZIP `_internal` check, and non-solid Inno Setup (`SolidCompression=no`, `Compression=lzma2/normal`, `PrivilegesRequiredOverridesAllowed=dialog`, `InitializeSetup` temp probe).
- **Easy Mode Clarity & Smart Custom/Prefs INI Routing (`owlmanager76/ini_manager.py`, `qt_gui.py`):** Added `PREFS_ONLY_KEYS` and `split_ini_sections_for_targets()` so presets automatically route display/graphics/Pip-Boy RGB keys to `Prefs` and gameplay/mod keys to `Custom` while preserving user monitor resolution (`iSize W`/`iSize H`); eliminated phantom unsaved changes on Easy Mode open; added plain-English labels (`Apply My Settings`) and **★ 1-Click Optimize** on Easy Home.
- **Mod Selection UI Polish (`owlmanager76/qt_theme.py`, `qt_gui.py`):** Styled `QTreeWidget::indicator` and `QTreeWidget::item` across all 5 themes, widened `✓` checkbox columns (`42px`), added checkbox-state sorting, made Easy Mode mod cards clickable with wider pills and a visible `Selected: N mod(s)` + `Clear Selection` bar, synced category dropdown/pills, and fixed archive/file choice hidden-checked counts, `>6` variant dropdown, and `Done (N merged)` button state.
- **Verbose Logging & Exception Handling (`owlmanager76/logger.py`, `qt_workers.py`, `main.py`, `qt_gui.py`):** Added 500-line startup ring-buffer replay, `[module:line]` + thread-name file formatting, startup environment diagnostics, structured `file:line in func()` exception frames in the UI, `QThread` callback exception safety (`finally: thread.quit()`), Qt `qInstallMessageHandler`, Activity Log level/search filters + Export, and Easy Mode **View Live Log**.

## [4.0.1] - 2026-12-20

### Fixed
- **Nested Mod Config Directory Extraction (`owlmanager76/archive_extract.py`):** Preserves nested relative config subdirectories instead of flattening them into `Data/`, `<GameRoot>/`, or `Data/XSCAL/Plugins/` during archive inspection and installation.
  - Split `TOP_LEVEL_DATA_SUBFOLDERS` from `GENERIC_CONFIG_SUBFOLDERS` (`config`, `configs`, `settings`) so paths like `MyMod/config/settings.json` keep `MyMod/`.
  - Tightened `_compute_common_wrappers()` so config-only archives (e.g. `MyMod/config.json`, `MyMod/presets/default.json`) do not peel the mod's own directory or drop files into `<GameRoot>/`.
  - Added two-pass payload anchor detection (`_match_anchor_prefix`) in `_classify_extracted_tree()` so sibling config folders (e.g. `BetterFishing/config.json` next to `BetterFishing.ba2`), multi-variant custom config subfolders, loose xScal plugin nested configs (`Foo/config.toml` -> `Data/XSCAL/Plugins/Foo/config.toml`), and root DLL nested configs (`MyPlugin/settings.ini` -> `<GameRoot>/MyPlugin/settings.ini`) all stay properly nested.
  - Enhanced `detect_xscal_status()` to detect plugin configs inside same-stem subfolders (`Data/XSCAL/Plugins/<PluginStem>/<cfg>`).

## [4.0.0] - 2026-12-20

### Added
- **Embedded Offline Fallout 76 Nexus Mod Database (`assets/f76_mod_db.sqlite`):** Ships 3,460 Fallout 76 Nexus mods and 23,910 `.ba2`/`.dll` file fingerprints (10,318 unique filenames) bundled offline inside every release artifact (`scripts/build_mod_db.py`), with zero API key or network required for initial matching.
- **Auto-Identify & Link Existing Mods (`owlmanager76/mod_db.py`, `qt_gui.py`):** Added a `Nexus Mod` column (`✓ Linked` / `⚡ Auto-matched` / `— Unlinked`) on both `My Mods` and `xScal Plugins`, plus a 1-click **Identify & Link Mods...** migration dialog designed for pre-existing 60+ mod setups. Ranks matches via `Exact Size` (`100%`) → `Exact File` (`92%`/`86%`) → `Stem Match` (`78%`) → `Name Match` (`68–76%`), with `dxgi.dll` → `#4183`.
- **Keyless Live Lookup Fallback & Manual Override:** Unmatched or brand-new mods can be looked up off the GUI thread (`QThread`) via keyless Nexus GraphQL v2 and cached locally in `mod_db_live_cache.json`. Double-clicking or clicking **Pick / Override Nexus Mod...** offers DB candidates, instant offline search across all 3,460 mods, and direct Nexus Mod ID/URL input.
- **Registry Grouping Linker (`link_existing_mods_to_registry`):** Groups multiple `.ba2`/`.dll`/xScal files belonging to the same `nexus_mod_id` into one `InstalledModRecord` while preserving existing tracked configs, backups, and kept archive metadata.
- **1-Click Open on Nexus & Smart Reinstall Pre-Fill:** Added `Link to Nexus...` and `Open on Nexus` on the Load Order rail, `Link / Nexus` on the xScal toolbar, and automatic Nexus Mod ID pre-fill inside `Reinstall Mod...` using the embedded database (removing the old 2-mod hardcoded fallback).

## [3.2.1] - 2026-12-20

### Fixed
- **Get Mods Search (Nexus GraphQL v2):** Explicit mod/author searches now bypass the default 2-year stale cutoff (`STALE_CUTOFF_DAYS = 730`), finding older active mods such as `#2763` ("Godd Howard but he is everywhere").
- **Direct Mod ID & Nexus URL Lookup:** Searching a numeric mod ID (`2763`, `#2763`) or full Nexus URL now queries `gameId` (`2590` for Fallout 76) + `modId` directly without age, category, or endorsement filters.
- **Broader Wildcard Matching:** Main search box now queries an `OR` filter across `name WILDCARD`, `nameStemmed EQUALS`, `author WILDCARD`, and `uploader WILDCARD` (plus optional `description MATCHES`), and author filtering uses `WILDCARD`.
- **Easy / Advanced Search UX:** Searching while `★ Featured` is active automatically switches back to `All Categories`, Easy Mode isolates hidden Advanced filters (`tier`, `min_endorsements`, `updated`, `author`, `hide_obsolete`), added a `Reset` button and clear buttons, replaced the misleading `"Loading mods..."` empty label with an actionable `"No mods found"` state and `"Search All Categories / Reset Filters"` button, and added a request sequence guard against stale responses.
- **Dynamic User-Agent:** `nexus_api.USER_AGENT` now uses `__version__` instead of a stale hardcoded string.

## [3.2.0] - 2026-12-20

### Added
- **Writable Side-by-Side Diff & Merge Editor (`owlmanager76/diff_editor.py`):** Dual writable monospace PyQt6 editors with line-number gutters, synchronized vertical/horizontal scrolling, 150ms debounced live diffing, `Prev/Next Diff`, `Copy Hunk to Left`, `Take All Incoming`, `Revert Left`, `Format JSON`, Word Wrap, automatic backup on save, and optional `.new` sidecar removal. Integrated into archive extraction conflicts, broken-mod diagnostics, Load Order rail, and Backups.
- **Checkable `*` Load Order & Easy Mode `MY MODS`:** Replaced the flat list with a 6-column checkable `QTreeWidget` where unchecking prefixes `*` in `sResourceIndexFileList`, preserving exact order. Added `Enable All`, `Disable All Mods` (with automatic safety snapshot), `Toggle Selected`, state filters, and named Save/Restore Load Order snapshots (`.json`, `.ini`, `.bak`, `.txt`). Now accessible in both Easy and Advanced modes.
- **xScal Core & Plugin Manager:** Full detection, routing (`Data/XSCAL/Plugins/`, `Data/XSCAL/AddressLibrary/`, root `dxgi.dll`/`xscal.ini`), live `.dll` ↔ `.dll.disabled` toggling, and 1-click relocation for misplaced plugin DLLs.
- **Primary Mods Recommendations:** Highlights **xScal (#4183)** and **BetterFishing (#3231)** with `★ PRIMARY` badges and a 1-click `★ PRIMARY MODS` bar above Browse / Get Mods.
- **Mod Install Event Tracking & Reinstall on Demand:** Tracks every unpacked file and config in `mod_registry.json`, adds `Reinstall Mod...` / `Reinstall Plugin...` (defaults to fresh Nexus redownload with local archive option), and prompts whether to keep or delete downloaded mod archives (`archive_keep_policy`).
- **Copy Instance (Folder + One-Button Xbox / Game Pass + Google Drive Placeholder):** Unified checkable **"Check What We Copy"** preview dialog running off the GUI thread via `QThread`. Translates `Fallout76Custom.ini`/`Prefs.ini` → `Project76Custom.ini`/`Prefs.ini` with backups and manifest export.
- **Broken Mod & Placement Diagnostics:** Detects missing/corrupt BA2s, `Data/Data/`, root `.ba2`, misplaced xScal DLLs, `dxgi.dll`/`xscal.ini` inside `Data/`, loose `Strings/`, missing tracked configs, unmerged `.new` sidecars, missing xScal core/Address Library, and broken INI invalidation — with 1-click safe auto-fixes.
- **Startup Auto-Update Consent & Reminder Banner:** Opt-in `auto_check_updates=False` default with one-time startup consent prompt and persistent top reminder banner (`View & Update`, `Remind Later`, `Skip Version`).

### Changed
- Overhauled `f76.online` for clarity and ease of use: plain-English hero with smart OS download CTA, 3-step Quick-Start strip, promoted Downloads section, and 4-tab Workbench preview including Config Diff & Health.

## [3.1.0] - 2026-12-20

### Added
- **Real-Time Fallout 76 Look & Feel Preview** (`owlmanager76/live_preview.py`) with day/nuke scenes, side-by-side split comparison, live hover previews, and Pip-Boy RGB INI rules (`fPipboyEffectColorR/G/B`).
- **Multi-Checkbox Mod File Selection** allowing users to select multiple main/optional files in a single workflow.
- **Standard Zero-Admin Inno Setup 6 Installer** (`scripts/owlmanager76.iss`) replacing the legacy custom C# SFX stub to eliminate AV false-positive heuristics; supports `/PORTABLE` CLI mode without registry entries or uninstaller files.
- **Linux / Steam Deck / Bazzite Packaging** (`OwlManager76-3.1.0-linux.run`, `.tar.gz`, `launch_linux.sh`, and HTTPS `site/install.sh`) with embedded SHA-256 verification and wheel-safe Python selection.
- **Open-Source Governance & CI/CD:** GNU GPL v3.0 license, `CODE_SIGNING.md` (SignPath Foundation ready), `SECURITY.md`, `CONTRIBUTING.md`, GitHub Actions CI (`ci.yml`), and reproducible release pipeline (`release.yml`).

### Changed
- **Portable ZIP primary UX** on `f76.online`, with Inno Setup `.exe` installer secondary plus SHA-256 verification and SmartScreen guidance.
- **HTTPS-only default auto-updater endpoint** (`https://f76.online`), auto-migrating legacy plain-HTTP endpoint settings on load.
- **Portable tests & verification scripts:** removed hardcoded developer paths and added `--static-only` mode to `verify_site.py` and `verify_app.py`.

### Fixed
- Nested `Data/` and `Strings/` archive extraction scenarios with automatic backups of existing game config files before overwrite.
- Cross-platform path handling (`owlmanager76/paths.py`), `xdg-open` support on Linux, and Steam `libraryfolders.vdf` discovery.
- Duplicate `sResourceIndexFileList` entries and Game Pass (`Project76*.ini`) / custom profile preservation.

## [3.0.0]

### Added
- Hardened exception handling, rotating cross-platform logs, main/optional Nexus file chooser, visible backup browser, and Browser Web Studio (`https://f76.online/app/`).
