"""Interface languages: English source text looked up in one JSON catalog per language.

English is the default and the lookup key, so a missing translation shows English instead of failing.
Catalogs live in owlmanager76/locale/<code>.json as {"English text": "translated text"}.

Placeholders use {name} or {name:format}. A translation can also pick a word by number with
{name|one|few|many}, for example "{count} {count|mod|mody|modów}".
"""

from __future__ import annotations

import ctypes
import json
import locale
import os
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_LANGUAGE = "en"
LANGUAGE_LABELS: dict[str, str] = {"en": "English", "pl": "Polski"}

_PLACEHOLDER = re.compile(r"\{(\w+)(?::([^{}|]+)|\|([^{}]+))?\}")
_WINDOWS_POLISH = 0x15  # LANG_POLISH, the primary language part of a LANGID

_language = DEFAULT_LANGUAGE
_catalog: dict[str, str] = {}


def locale_dir() -> Path:
    bundled = getattr(sys, "_MEIPASS", None)
    root = Path(bundled) / "owlmanager76" if bundled else Path(__file__).resolve().parent
    return root / "locale"


def load_catalog(code: str) -> dict[str, str]:
    """Return the catalog for a language, or an empty one when it is missing or damaged."""
    if code == DEFAULT_LANGUAGE:
        return {}
    try:
        raw = json.loads((locale_dir() / f"{code}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in raw.items() if isinstance(v, str) and v} if isinstance(raw, dict) else {}


def set_language(code: str) -> str:
    """Switch the interface language. Unknown codes fall back to English."""
    global _language, _catalog
    _language = code if code in LANGUAGE_LABELS else DEFAULT_LANGUAGE
    _catalog = load_catalog(_language)
    return _language


def current_language() -> str:
    return _language


def system_language() -> str:
    """Return the supported language this computer uses, or English."""
    if sys.platform == "win32":
        try:
            if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == _WINDOWS_POLISH:
                return "pl"
        except (AttributeError, OSError):
            pass
        return DEFAULT_LANGUAGE
    name = next((os.environ[v] for v in ("LC_ALL", "LC_MESSAGES", "LANG") if os.environ.get(v)), "")
    if not name:
        name = locale.getlocale()[0] or ""
    return "pl" if name.lower().split("_")[0].split(".")[0] in ("pl", "polish") else DEFAULT_LANGUAGE


def plural_index(n: float) -> int:
    """Polish plural form: 0 for one, 1 for few (2-4, 22-24...), 2 for many."""
    if n == 1:
        return 0
    if n == int(n) and 2 <= int(n) % 10 <= 4 and not 12 <= int(n) % 100 <= 14:
        return 1
    return 2


def _format_value(value: Any, spec: str) -> str:
    text = format(value, spec)
    if _language == "pl" and isinstance(value, (int, float)) and (spec == "," or spec.endswith("f")):
        # Polish writes 1 234,5 where English writes 1,234.5
        text = text.replace(",", "\u00a0").replace(".", ",")
    return text


def _fill(template: str, values: dict[str, Any]) -> str:
    def _one(match: re.Match[str]) -> str:
        name, spec, forms = match.groups()
        if name not in values:
            return match.group(0)
        value = values[name]
        if forms is not None:
            options = forms.split("|")
            number = value if isinstance(value, (int, float)) else 0
            return options[min(plural_index(abs(number)), len(options) - 1)]
        return _format_value(value, spec or "")

    return _PLACEHOLDER.sub(_one, template)


def tr(text: str, /, **values: Any) -> str:
    """Translate an English source text and fill in its placeholders."""
    template = _catalog.get(text, text)
    return _fill(template, values) if values else template


def N_(text: str, /) -> str:
    """Mark a text for translation where it is defined; call tr() on it where it is shown."""
    return text


set_language(DEFAULT_LANGUAGE)
