# Changelog

All notable changes to OwlManager76 are documented in this file. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and Semantic Versioning.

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
