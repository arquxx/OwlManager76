# Code Signing Policy

Free code signing for OwlManager76 is provided by [SignPath.io](https://about.signpath.io/), with a certificate issued by the [SignPath Foundation](https://signpath.org/) *(status: application preparation — unsigned builds carry SHA-256 checksums until certificate issuance)*.

## Project Information

- **Project:** OwlManager76 — Fallout 76 Mod Manager, BA2 & INI Studio
- **Website:** <https://f76.online/>
- **License:** `GPL-3.0-or-later` (compatible with bundled PyQt6 GPL v3 binaries)

## Build Provenance

All official release artifacts are built transparently from tagged commits on this public GitHub repository using GitHub Actions (`.github/workflows/release.yml`):

1. `OwlManager76-<version>-windows-x64.zip` — Portable PyInstaller bundle (x64)
2. `OwlManager76-<version>-windows-installer.exe` — Standard Inno Setup 6 installer (`PrivilegesRequired=lowest`, optional `/PORTABLE` mode)
3. `OwlManager76-<version>-linux.run` — Self-extracting Linux / Steam Deck installer with embedded SHA-256 verification
4. `OwlManager76-<version>-linux.tar.gz` — Portable Linux tarball
5. `OwlManager76-<version>.zip` — Cross-platform source / in-app updater archive

No locally compiled binaries are submitted for SignPath Foundation signing. Every signed release must match a traceable CI build run and publish matching `SHA256SUMS.txt` / `release_checksums.json` files.

## Team Roles & Approval Gate

- **Committers and Reviewers:** Repository maintainers with write access on GitHub. Pull requests must pass automated CI (`ci.yml`) before merge to `main`.
- **Approvers:** Repository owner(s) listed in the SignPath organization approve each release signing request manually before release publication.

## Privacy Policy

This program will **not** transfer any information to other networked systems unless specifically requested by the user or the person installing or operating it.

- Zero telemetry, zero advertising, zero bundled PUPs, and zero background tracking.
- Outbound HTTPS traffic is limited to user-initiated update checks (`https://f76.online`) and optional Nexus Mods API / CDN requests.
