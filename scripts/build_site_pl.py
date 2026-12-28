"""Build the Polish pages of f76.online from the English ones.

    python scripts/build_site_pl.py            write site/pl/ and the Polish script texts
    python scripts/build_site_pl.py --check    fail if they are out of date or a text has no Polish

The English pages are the source. Each piece of text is looked up in scripts/site_pl.json, and a text without
a translation stops the build, so the two versions cannot drift apart. Texts that the desktop app also shows
(rules, presets, mods) come from owlmanager76/locale/pl.json.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
TEXTS = ROOT / "scripts" / "site_pl.json"
APP_CATALOG = ROOT / "owlmanager76" / "locale" / "pl.json"

INLINE_TAGS = {"a", "code", "del", "em", "ins", "span", "strong", "time"}
TEXT_ATTRIBUTES = ("aria-label", "alt", "title", "placeholder")
TEXT_METAS = {"description", "ai-summary", "og:title", "og:description", "og:image:alt", "twitter:title", "twitter:description", "twitter:image:alt"}
JSONLD_TEXTS = {"description", "headline", "text", "browserRequirements", "featureList"}

_TOKEN = re.compile(r"(<!--.*?-->|<script\b.*?</script>|<[^>]+>)", re.S)
_LETTERS = re.compile(r"[A-Za-z]{2}")


class Translator:
    def __init__(self, texts: dict[str, str]) -> None:
        self.texts = texts
        self.missing: list[str] = []
        self.used: set[str] = set()

    def __call__(self, text: str) -> str:
        if text not in self.texts:
            self.missing.append(text)
            return text
        self.used.add(text)
        return self.texts[text]


def _tag_name(tag: str) -> str:
    return re.match(r"</?([a-zA-Z0-9]+)", tag).group(1).lower()


def _translate_tag(tag: str, tr: Translator) -> str:
    def _one(match: re.Match[str]) -> str:
        value = match.group(2)
        return f'{match.group(1)}"{tr(value)}"' if _LETTERS.search(value) else match.group(0)

    if tag.startswith("<meta"):
        name = re.search(r'(?:name|property)="([^"]+)"', tag)
        return re.sub(r'(content=)"([^"]*)"', _one, tag) if name and name.group(1) in TEXT_METAS else tag
    return re.sub(rf'(\b(?:{"|".join(TEXT_ATTRIBUTES)})=)"([^"]*)"', _one, tag)


def _translate_run(run: list[str], tr: Translator) -> str:
    """Translate one line of text together with the inline tags inside it."""
    head: list[str] = []
    tail: list[str] = []
    while run and (run[0].startswith("<") or not run[0].strip()) and len(run) > 1:
        head.append(run.pop(0))
    while run and (run[-1].startswith("<") or not run[-1].strip()) and len(run) > 1:
        tail.insert(0, run.pop())
    # A tag that opens in the head but closes inside the text belongs to the text, and the other way round.
    depth = sum(-1 if t.startswith("</") else 1 for t in run if t.startswith("<"))
    while depth < 0:
        tag = head.pop()
        run.insert(0, tag)
        depth += tag.startswith("<")
    while depth > 0:
        tag = tail.pop(0)
        run.append(tag)
        depth -= tag.startswith("<")
    text = "".join(run)
    lead = text[: len(text) - len(text.lstrip())]
    trail = text[len(text.rstrip()) :]
    core = text.strip()
    only_code = "<code" in "".join(head) and "<" not in core
    plain = re.sub(r"<code.*?</code>|<[^>]+>|&\w+;", "", core)
    if _LETTERS.search(plain) and not only_code:
        core = tr(core)
    return "".join(head) + lead + core + trail + "".join(tail)


def _translate_jsonld(block: str, tr: Translator) -> str:
    start, end = block.index("{"), block.rindex("}") + 1
    data = json.loads(block[start:end])

    def _localize_url(val: str) -> str:
        if val == "https://f76.online/#faq":
            return "https://f76.online/pl/#faq"
        for prefix in ("https://f76.online/guides/", "https://f76.online/welcome/", "https://f76.online/app/"):
            if val.startswith(prefix):
                return val.replace("https://f76.online/", "https://f76.online/pl/", 1)
        return val

    def _walk(node: object, key: str = "") -> object:
        if isinstance(node, dict):
            is_named = node.get("@type") in {"Question", "ListItem", "CollectionPage"}
            out = {}
            for k, v in node.items():
                if k == "name" and is_named and isinstance(v, str) and v != "F76.ONLINE":
                    out[k] = html.unescape(tr(html.escape(v, quote=False)))
                elif k == "inLanguage" and v == "en":
                    out[k] = "pl"
                else:
                    out[k] = _walk(v, k)
            return out
        if isinstance(node, list):
            return [_walk(item, key) for item in node]
        if isinstance(node, str):
            if key in JSONLD_TEXTS:
                return html.unescape(tr(html.escape(node, quote=False)))
            return _localize_url(node)
        return node

    data = _walk(data)
    if "@graph" not in data:
        data["inLanguage"] = "pl"
    body = "\n".join("  " + line for line in json.dumps(data, ensure_ascii=False, indent=2).splitlines())
    return block[: block.rindex("\n", 0, start) + 1] + body + block[end:]


def translate_page(source: str, tr: Translator) -> str:
    out: list[str] = []
    run: list[str] = []

    def _flush() -> None:
        if run:
            has_text = any(not t.startswith("<") and t.strip() for t in run)
            out.append(_translate_run(run.copy(), tr) if has_text else "".join(run))
            run.clear()

    for token in _TOKEN.split(source):
        if not token:
            continue
        if token.startswith(("<!", "<script")):
            _flush()
            out.append(_translate_jsonld(token, tr) if "ld+json" in token else token)
        elif token.startswith("<") and _tag_name(token) in INLINE_TAGS:
            run.append(_translate_tag(token, tr))
        elif token.startswith("<"):
            _flush()
            out.append(_translate_tag(token, tr))
        elif not token.strip() and "\n" in token:
            _flush()
            out.append(token)
        else:
            run.append(token)
    _flush()
    return "".join(out)


def _localize_links(page: str, path: str, script_texts: str) -> str:
    """Point the page at itself, its Polish neighbours, its share image and its script texts."""
    page = page.replace('<html lang="en">', '<html lang="pl">')
    page = page.replace(f'rel="canonical" href="https://f76.online{path}"', f'rel="canonical" href="https://f76.online/pl{path}"')
    page = page.replace(f'property="og:url" content="https://f76.online{path}"', f'property="og:url" content="https://f76.online/pl{path}"')
    page = page.replace('property="og:locale" content="en_US"', 'property="og:locale" content="pl_PL"')
    page = page.replace('property="og:locale:alternate" content="pl_PL"', 'property="og:locale:alternate" content="en_US"')
    page = page.replace("/assets/og-image.png?v=2", "/assets/og-image-pl.png?v=1")
    page = re.sub(r"(/assets/screenshots/[\w-]+)\.webp", r"\1-pl.webp", page)
    page = page.replace('href="/"', 'href="/pl/"').replace('href="/#', 'href="/pl/#').replace('href="/app/"', 'href="/pl/app/"')
    page = page.replace('href="/welcome/"', 'href="/pl/welcome/"').replace('href="/guides/', 'href="/pl/guides/')
    page = re.sub(
        r'<a class="lang-switch" href="[^"]*" hreflang="pl" lang="pl" data-lang="pl">Polski</a>',
        f'<a class="lang-switch" href="{path}" hreflang="en" lang="en" data-lang="en">English</a>',
        page,
    )
    version = hashlib.sha256(script_texts.encode("utf-8")).hexdigest()[:8]
    texts_url = f"{'/app' if path == '/app/' else ''}/assets/pl.js?v={version}"
    lang_script = '  <script src="/assets/lang.js'
    return page.replace(lang_script, f'  <script src="{texts_url}" defer data-cfasync="false"></script>\n{lang_script}', 1)


def _script_texts(sources: tuple[str, ...], tr: Translator, extra: set[str] = frozenset()) -> str:
    found = set(extra)
    for rel in sources:
        found |= {json.loads(m) for m in re.findall(r'\bt\(("(?:[^"\\]|\\.)*")', (SITE / rel).read_text(encoding="utf-8"))}
    table = {text: tr(text) for text in sorted(found)}
    body = json.dumps(table, ensure_ascii=False, indent=0)
    return f'// Generated by scripts/build_site_pl.py. Edit scripts/site_pl.json instead.\nwindow.OWL_TEXTS = {body};\n'


def _studio_data_texts() -> set[str]:
    data = SITE / "app" / "data"
    rules = json.loads((data / "ini_rules.json").read_text(encoding="utf-8")).values()
    presets = json.loads((data / "presets.json").read_text(encoding="utf-8"))
    mods = json.loads((data / "featured_mods.json").read_text(encoding="utf-8"))
    notes = json.loads((data / "ini_notes.json").read_text(encoding="utf-8"))
    texts = {rule["recommended"] for rule in rules} | {"(none)"}
    texts |= {note[key] for note in notes["notes"].values() for key in ("text", "caution") if key in note}
    texts |= {kind[key] for kind in notes["kinds"].values() for key in ("label", "hint")}
    texts |= {preset[key] for preset in presets for key in ("title", "description", "good_for")}
    texts |= {line for preset in presets for line in (*preset["effects"], *preset["know"])}
    texts |= {mod[key] for mod in mods for key in ("category", "summary")}
    return {text for text in texts if _LETTERS.search(text)}


def build() -> tuple[dict[Path, str], list[str]]:
    """Return the files to write and the problems found."""
    own = json.loads(TEXTS.read_text(encoding="utf-8"))
    page_tr = Translator(own["pages"])
    script_tr = Translator({**json.loads(APP_CATALOG.read_text(encoding="utf-8")), **own["scripts"]})
    files: dict[Path, str] = {}
    landing = _script_texts(("assets/app.js", "assets/scene.js", "assets/welcome.js"), script_tr)
    studio = _script_texts(("app/assets/app.js",), script_tr, _studio_data_texts())
    files[SITE / "assets" / "pl.js"] = landing
    files[SITE / "app" / "assets" / "pl.js"] = studio
    pages = (
        ("/", "index.html", landing),
        ("/welcome/", "welcome/index.html", landing),
        ("/app/", "app/index.html", studio),
        ("/guides/", "guides/index.html", landing),
        ("/guides/performance-tweaks/", "guides/performance-tweaks/index.html", landing),
        ("/guides/crash-fixes/", "guides/crash-fixes/index.html", landing),
        ("/guides/mods-and-modpacks/", "guides/mods-and-modpacks/index.html", landing),
    )
    for path, rel, texts in pages:
        page = translate_page((SITE / rel).read_text(encoding="utf-8"), page_tr)
        files[SITE / "pl" / rel] = _localize_links(page, path, texts)
    problems = [f"no Polish text for {text!r}" for text in dict.fromkeys(page_tr.missing + script_tr.missing)]
    problems += [f"unused text {text!r}" for text in own["pages"] if text not in page_tr.used]
    problems += [f"unused text {text!r}" for text in own["scripts"] if text not in script_tr.used]
    return files, problems


def main(argv: list[str]) -> int:
    files, problems = build()
    if "--missing" in argv:
        print("\n".join(problems))
        return 0
    if "--check" in argv:
        problems += [
            f"{path.relative_to(ROOT)} is out of date, run scripts/build_site_pl.py"
            for path, text in files.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
    elif not problems:
        for path, text in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
    print("\n".join(problems) or "Polish site: up to date")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
