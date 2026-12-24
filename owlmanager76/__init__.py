"""OwlManager76 - Fallout 76 Mod Manager, Nexus Premium Downloader & BA2/INI Suite."""

import re as _re

__version__ = "10.0.0"


def display_version(version: str) -> str:
    """Return the name people see for a version: 10.0.0 is "1.0 Beta" and 10.0.2 is "1.0.2 Beta".

    The alpha versions went up to 4.2.0 and the updater only offers higher numbers, so the beta
    counts from 10. Other versions are returned unchanged.
    """
    match = _re.fullmatch(r"v?10\.(\d+)\.(\d+)", version)
    if match is None:
        return version
    minor, patch = match.groups()
    return f"1.{minor}{'' if patch == '0' else '.' + patch} Beta"


VERSION_NAME = display_version(__version__)
