"""Point the site's downloads at a published release.

    gh release download v10.0.0 --dir release_files
    python scripts/set_site_release.py release_files --date 2027-01-15

Takes the names, sizes and checksums from release_checksums.json, which every GitHub release has. If the
release files are in the same folder, it checks them first. Then it updates the fallback links and texts of
the page (visitors without a connection to the update server see those), the sitemap dates and the Polish
pages. It does not write the "What's new" text and does not copy anything to the server.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import build_site_pl

from owlmanager76 import display_version

RELEASE_FILE = ROOT / "scripts" / "site_release.json"
PAGE = "site/index.html"
SCRIPT = "site/assets/app.js"
POLISH = "scripts/site_pl.json"
SITEMAP = "site/sitemap.xml"

FILE_NAMES = {
    "windows_sfx": "OwlManager76-{version}-windows-installer.exe",
    "windows": "OwlManager76-{version}-windows-x64.zip",
    "linux_run": "OwlManager76-{version}-linux.run",
    "linux": "OwlManager76-{version}-linux.tar.gz",
    "source": "OwlManager76-{version}.zip",
}
# The button texts that hold a size, in English and Polish
LABELS = {
    "windows_sfx": ("Windows installer (.exe, {mb} MB)", "Instalator dla Windows (.exe, {mb} MB)"),
    "windows": ("Download {name} for Windows ({mb} MB)", "Pobierz {name} na Windows ({mb} MB)"),
    "linux_run": ("Download {name} for Linux ({mb} MB)", "Pobierz {name} na Linuksa ({mb} MB)"),
    "linux": ("Linux portable .tar.gz ({mb} MB)", "Linux, wersja przenośna .tar.gz ({mb} MB)"),
    "source": ("Python source ({mb} MB)", "Kod źródłowy w Pythonie ({mb} MB)"),
}


def read_release(path: Path, published: str) -> dict:
    """Read release_checksums.json, and check the release files that are next to it."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    version = raw["version"]
    artifacts = {}
    for key, pattern in FILE_NAMES.items():
        info = raw["artifacts"][key]
        if info["filename"] != pattern.format(version=version):
            raise ValueError(f"unexpected file name for {key}: {info['filename']}")
        if not re.fullmatch(r"[0-9a-f]{64}", info["sha256"]):
            raise ValueError(f"not a SHA-256: {info['sha256']}")
        local = path.parent / info["filename"]
        if local.is_file() and hashlib.sha256(local.read_bytes()).hexdigest() != info["sha256"]:
            raise ValueError(f"{info['filename']} does not match its checksum")
        artifacts[key] = {field: info[field] for field in ("filename", "size_bytes", "sha256")}
    return {"version": version, "published": published, "artifacts": artifacts}


def facts(release: dict) -> dict[str, list[str]]:
    """What each file has to say about a release. The same place in the list means the same thing."""
    name = display_version(release["version"])
    out: dict[str, list[str]] = {
        PAGE: [f'"softwareVersion": "{name}"', f">OwlManager76 {name}<"],
        SCRIPT: [f'const RELEASE = "{release["version"]}";'],
        POLISH: [f'"OwlManager76 {name}": "OwlManager76 {name}"'],
    }
    for key, info in release["artifacts"].items():
        mb = f"{info['size_bytes'] / 1048576:.1f}"
        english, polish = (text.format(name=name, mb=size) for text, size in zip(LABELS[key], (mb, mb.replace(".", ","))))
        out[PAGE] += [info["filename"], f"SHA-256: {info['sha256'][:18]}...", f">{english}<"]
        out[SCRIPT].append(info["sha256"])
        out[POLISH].append(f'"{english}": "{polish}"')
    out[POLISH].append(release["artifacts"]["linux_run"]["filename"])
    return out


def rewrite(texts: dict[str, str], old: dict, new: dict) -> dict[str, str]:
    """Replace what the files say about the old release with the new one."""
    before, after = facts(old), facts(new)
    out = dict(texts)
    for rel, needles in before.items():
        for find, put in zip(needles, after[rel]):
            if find not in texts[rel]:
                raise ValueError(f"{rel} does not say {find!r}")
            out[rel] = out[rel].replace(find, put)
    if out[SCRIPT] != texts[SCRIPT]:
        out[PAGE] = re.sub(r"(/assets/app\.js\?v=)(\d+)", lambda m: f"{m[1]}{int(m[2]) + 1}", out[PAGE])
    out[SITEMAP] = re.sub(r"(<lastmod>)[^<]*", rf"\g<1>{new['published']}", texts[SITEMAP])
    return out


def missing(texts: dict[str, str], release: dict) -> list[str]:
    """What the files should say about the release but don't."""
    return [f"{rel} does not say {text!r}" for rel, wanted in facts(release).items() for text in wanted if text not in texts[rel]]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path, help="folder with release_checksums.json")
    parser.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today(), help="release date, YYYY-MM-DD (default: today)")
    args = parser.parse_args()

    new = read_release(args.folder / "release_checksums.json", args.date.isoformat())
    old = json.loads(RELEASE_FILE.read_text(encoding="utf-8"))
    files = (PAGE, SCRIPT, POLISH, SITEMAP)
    texts = rewrite({rel: (ROOT / rel).read_text(encoding="utf-8") for rel in files}, old, new)
    for rel, text in texts.items():
        (ROOT / rel).write_text(text, encoding="utf-8", newline="\n")
    RELEASE_FILE.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"The site now offers OwlManager76 {display_version(new['version'])} ({new['version']}).")
    return build_site_pl.main([])


if __name__ == "__main__":
    raise SystemExit(main())
