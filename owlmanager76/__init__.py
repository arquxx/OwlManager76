"""OwlManager76 - Fallout 76 Mod Manager, Nexus Premium Downloader & BA2/INI Suite."""

import re as _re

__version__ = "10.1.0"


def display_version(version: str) -> str:
    """Return the name people see for a version: 10.0.0 is "1.0 Beta", 10.0.1 is "1.01 Beta", 10.1.0 is "1.1.0 Beta".

    The alpha versions went up to 4.2.0 and the updater only offers higher numbers, so the beta
    counts from 10. Other versions are returned unchanged.
    """
    match = _re.fullmatch(r"v?10\.(\d+)\.(\d+)", version)
    if match is None:
        return version
    minor, patch = match.groups()
    if minor == "0":
        suffix = "" if patch == "0" else (patch if len(patch) == 1 else f".{patch}")
        return f"1.0{suffix} Beta"
    return f"1.{minor}.{patch} Beta"


VERSION_NAME = display_version(__version__)
