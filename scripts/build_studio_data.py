"""Write the setting explanations and preset descriptions the Web Studio shows.

    python scripts/build_studio_data.py            update site/app/data
    python scripts/build_studio_data.py --check    fail if site/app/data is out of date

The app is the source: owlmanager76/ini_explanations.py and owlmanager76/preset_guide.py. Run
scripts/build_site_pl.py afterwards for the Polish texts.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from owlmanager76 import ini_explanations as ex  # noqa: E402
from owlmanager76.preset_guide import PRESET_GUIDES  # noqa: E402

DATA = ROOT / "site" / "app" / "data"


def _note(entry: ex.Explanation) -> dict[str, object]:
    fields = {
        "text": entry.text,
        "source": entry.source,
        "no_effect": entry.no_effect,
        "listed_in": entry.listed_in,
        "caution": entry.caution,
        "caution_source": entry.caution_source,
    }
    return {name: value for name, value in fields.items() if value}


def build() -> dict[Path, str]:
    notes = {
        "kinds": {kind: {"label": label, "hint": ex.KIND_HINTS[kind]} for kind, label in ex.KIND_LABELS.items()},
        "sources": {name: {"title": s.title, "url": s.url, "kind": s.kind} for name, s in ex.SOURCES.items()},
        "notes": {f"{section}.{key}": _note(entry) for (section, key), entry in sorted(ex.EXPLANATIONS.items())},
    }
    presets = json.loads((DATA / "presets.json").read_text(encoding="utf-8"))
    for preset in presets:
        guide = PRESET_GUIDES[preset["id"]]
        preset.update(
            title=guide.title,
            description=guide.summary,
            good_for=guide.good_for,
            effects=list(guide.effects),
            know=list(guide.know),
        )
    return {
        DATA / "ini_notes.json": json.dumps(notes, ensure_ascii=False, indent=1) + "\n",
        DATA / "presets.json": json.dumps(presets),
    }


def main() -> int:
    stale = [path for path, text in build().items() if not path.is_file() or path.read_text(encoding="utf-8") != text]
    if "--check" in sys.argv:
        for path in stale:
            print(f"{path.relative_to(ROOT)} is out of date, run scripts/build_studio_data.py")
        return 1 if stale else 0
    for path in stale:
        path.write_text(build()[path], encoding="utf-8", newline="\n")
    print("Web Studio data: up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
