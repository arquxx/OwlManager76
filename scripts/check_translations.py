"""List the app texts that need a translation and check the catalogs in owlmanager76/locale.

    python scripts/check_translations.py             report problems, exit 1 if there are any
    python scripts/check_translations.py --missing   print the untranslated texts as JSON
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from owlmanager76.i18n import DEFAULT_LANGUAGE, LANGUAGE_LABELS, load_catalog  # noqa: E402

PACKAGE = ROOT / "owlmanager76"
_PLACEHOLDER = re.compile(r"\{(\w+)[^{}]*\}")
_COMBO_CALLS = ("addItem", "addItems")


def _literals(node: ast.AST) -> list[str]:
    """Return the plain strings an expression can produce, looking into lists and conditionals."""
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else []
    if isinstance(node, (ast.List, ast.Tuple)):
        return [text for item in node.elts for text in _literals(item)]
    if isinstance(node, ast.IfExp):
        return _literals(node.body) + _literals(node.orelse)
    return []


def source_texts() -> set[str]:
    """Collect every English text that is passed to tr(), N_() or a translated combo box."""
    found: set[str] = set()
    for path in [ROOT / "main.py", *sorted(PACKAGE.glob("*.py"))]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        combos = {
            ast.unparse(node.targets[0])
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign) and ast.unparse(node.value) == "TrComboBox()"
        }
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id in ("tr", "N_"):
                found.update(_literals(node.args[0]))
            elif isinstance(func, ast.Attribute) and func.attr in _COMBO_CALLS and ast.unparse(func.value) in combos:
                found.update(_literals(node.args[0]))
    return found | _table_texts()


def _table_texts() -> set[str]:
    """Texts that live in data tables and are translated where they are shown."""
    from owlmanager76 import external_tools, ini_knowledge, ini_manager, live_preview, nexus_api, profile_icons, theme

    texts = {rule.recommended for rule in ini_knowledge.INI_RULES.values()}
    texts.add("(none)")  # the only default value that is a word
    texts |= {label for _section, _key, label, _default in ini_manager.BASIC_TWEAKS}
    texts |= {str(mod["summary"]) for mod in nexus_api.FEATURED_MODS}
    texts |= {str(mod["category"]) for mod in nexus_api.FEATURED_MODS}
    texts |= set(nexus_api.OBSOLETE_MOD_REASONS.values())
    texts |= set(nexus_api.FLAGGED_MOD_REASONS.values())
    texts |= set(nexus_api.SORT_OPTIONS) | set(nexus_api.LOCAL_SORT_OPTIONS) | set(nexus_api.TIER_OPTIONS)
    texts |= {label for label, _rgb in live_preview.PIPBOY_COLOR_PRESETS}
    texts |= {label for _key, label in profile_icons.TEMPLATE_SPECS}
    texts |= set(theme.THEME_LABELS.values())
    for spec in external_tools.TOOL_SPECS:
        texts.update((spec.category, spec.description, spec.safety_note))
    return {text for text in texts if re.search(r"[A-Za-z]{2}", text)}


def problems(code: str) -> list[str]:
    catalog = load_catalog(code)
    wanted = source_texts()
    out = [f"{code}: no translation for {text!r}" for text in sorted(wanted - catalog.keys())]
    out += [f"{code}: no translation for {text!r}" for text in sorted(_RUNTIME_TEXTS - catalog.keys() - wanted)]
    out += [f"{code}: unused entry {text!r}" for text in sorted(catalog.keys() - wanted - _RUNTIME_TEXTS)]
    for text, translated in catalog.items():
        if not set(_PLACEHOLDER.findall(translated)) <= set(_PLACEHOLDER.findall(text)):
            out.append(f"{code}: unknown placeholder in the translation of {text!r}")
        lost = set(_PLACEHOLDER.findall(text)) - set(_PLACEHOLDER.findall(translated))
        if lost:
            out.append(f"{code}: {text!r} lost the placeholder(s) {', '.join(sorted(lost))}")
    return out


# Values that reach tr() from data: Nexus categories, INI and mod health statuses, match kinds.
_RUNTIME_TEXTS: set[str] = {
    "OPTIMAL", "DEFAULT", "WARN", "RISK", "CUSTOM", "ERROR",
    "Exact File", "Exact Size", "Stem Match", "Name Match", "Linked", "Live Lookup", "Local DB",
    "INI & Load Order", "BA2 Mod", "Config", "Strings & Data", "xScal",
    "Featured",
    "Animations", "Audio - Music", "Audio - SFX", "Audio - Voice", "Body, Face, and Hair", "Bug Fixes",
    "ENB and ReShade", "Environment", "Gameplay Effects and Changes", "Miscellaneous", "Models and Textures",
    "Patches", "Performance", "Pip-Boy", "Radio", "Tools and Utilities", "User Interface", "Utilities", "Weapons",
}


def main() -> int:
    languages = [code for code in LANGUAGE_LABELS if code != DEFAULT_LANGUAGE]
    if "--missing" in sys.argv:
        for code in languages:
            catalog = load_catalog(code)
            print(json.dumps(sorted(source_texts() - catalog.keys()), ensure_ascii=False, indent=0))
        return 0
    found = [line for code in languages for line in problems(code)]
    print("\n".join(found) or f"Translations complete: {', '.join(languages)} ({len(source_texts())} texts)")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
