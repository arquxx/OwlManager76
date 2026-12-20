# Security Policy

## Supported Versions

| Version | Supported |
| :--- | :--- |
| `3.1.x` | Yes |
| `< 3.1.0` | No (upgrade to latest release) |

## Reporting a Vulnerability

Please report security issues privately through **GitHub Security Advisories** (the *Security* tab -> *Report a vulnerability*) rather than opening a public issue. Include:

- Affected version and OS (Windows / Linux / Steam Deck)
- Clear reproduction steps or proof-of-concept
- Potential impact

If you do not see the private advisory button, open a minimal public issue asking for a private contact channel without posting exploit details or secrets.

## Security Design & Safe Usage

- **Nexus Mods API Key:** Prefer setting `NEXUS_API_KEY` as an environment variable rather than storing it in local config files. Never paste API keys into issues, logs, or screenshots.
- **Auto-Updater Verification:** Defaults to HTTPS (`https://f76.online`), rejects HTTP downgrades unless `OWLMANAGER_ALLOW_INSECURE_HTTP=1` is explicitly set, verifies SHA-256 checksums, supports optional HMAC-SHA256 manifest signatures (`OWLMANAGER_UPDATE_SECRET`), enforces archive size and zip-slip guards, and creates a backup before applying updates.
- **Mod Archive Safety:** `.zip` extraction validates target paths against traversal. Only install mods and DLLs from sources you trust. Existing INI/config files are backed up with timestamps before modification.
- **Executable Verification:** Always compare downloaded releases against `SHA256SUMS.txt` on the GitHub Release page.
