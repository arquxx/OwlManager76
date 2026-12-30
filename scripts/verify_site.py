"""Verify f76.online static site: SEO, strict CSP, tokens, anti-slop, WCAG contrast, JS syntax, and headless Edge render."""

from __future__ import annotations

import argparse
import functools
import html
import http.server
import json
import os
import re
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import set_site_release

from owlmanager76 import display_version
from owlmanager76.ini_manager import split_ini_sections_for_targets

SITE = ROOT / "site"
OUT_DIR = Path(
    os.environ.get("OWLMANAGER_VERIFY_OUT", str(Path(tempfile.gettempdir()) / "owlmanager76_verify"))
)


def find_browser() -> Path | None:
    env_exe = os.environ.get("EDGE_EXE", "").strip()
    if env_exe and Path(env_exe).is_file():
        return Path(env_exe)
    for cand in (
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ):
        if cand.is_file():
            return cand
    for name in ("msedge", "microsoft-edge", "chromium", "chromium-browser", "google-chrome"):
        found = shutil.which(name)
        if found:
            return Path(found)
    return None

PRODUCTION_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; connect-src 'self'; frame-ancestors 'self'; "
    "base-uri 'self'; form-action 'self';"
)

# The release the page was last pointed at (scripts/set_site_release.py), as the update server announces it.
RELEASE = json.loads((ROOT / "scripts" / "site_release.json").read_text(encoding="utf-8"))
RELEASE_NAME = display_version(RELEASE["version"])


def mock_manifest(release: dict) -> dict:
    platforms = {
        key: {"url": f"/downloads/{info['filename']}", "sha256": info["sha256"], "size_bytes": info["size_bytes"]}
        for key, info in release["artifacts"].items()
    }
    return {
        "version": release["version"],
        "channel": "stable",
        "published_at": f"{release['published']}T12:00:00+00:00",
        **platforms["source"],
        "changelog": "",
        "signature": "0" * 64,
        "platforms": platforms,
    }


MOCK_MANIFEST = mock_manifest(RELEASE)

BANNED_WORDS = [
    "journey", "delightful", "unlock", "empower", "seamless",
    "leverage", "ai-powered", "robust", "cutting-edge", "the future of",
]


class DocAuditor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_title = False
        self.in_script = False
        self.in_style = False
        self.in_summary = False
        self.current_script_attrs: dict[str, str] = {}
        self.script_buf: list[str] = []
        self.summary_buf: list[str] = []
        self.title = ""
        self.meta: list[dict[str, str]] = []
        self.links: list[dict[str, str]] = []
        self.headings: list[int] = []
        self.landmarks: set[str] = set()
        self.inline_style_tags = 0
        self.inline_style_attrs: list[str] = []
        self.inline_event_attrs: list[tuple[str, str]] = []
        self.inline_scripts: list[dict[str, str]] = []
        self.jsonld_blocks: list[str] = []
        self.ext_blank_missing_rel: list[str] = []
        self.faq_summaries: list[str] = []
        self.visible_text: list[str] = []
        self.details_count = 0
        self.in_faq = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = {k.lower(): (v or "") for k, v in attrs}
        t = tag.lower()
        if t in {"header", "nav", "main", "footer"}:
            self.landmarks.add(t)
        if t in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.headings.append(int(t[1]))
        if t == "title":
            self.in_title = True
        elif t == "meta":
            self.meta.append(ad)
        elif t == "link":
            self.links.append(ad)
        elif t == "style":
            self.inline_style_tags += 1
            self.in_style = True
        elif t == "script":
            self.in_script = True
            self.current_script_attrs = ad
            self.script_buf = []
        elif t == "details":
            self.in_faq = "faq-item" in ad.get("class", "").split()
            self.details_count += self.in_faq
        elif t == "summary":
            self.in_summary = True
            self.summary_buf = []
        elif t == "a" and ad.get("target") == "_blank":
            rel_tokens = set(ad.get("rel", "").lower().split())
            if not {"noopener", "noreferrer"}.issubset(rel_tokens):
                self.ext_blank_missing_rel.append(ad.get("href", ""))

        if "style" in ad:
            self.inline_style_attrs.append(f"<{t} style='{ad['style'][:40]}'>")
        for k in ad:
            if k.startswith("on"):
                self.inline_event_attrs.append((t, k))

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self.in_title = False
        elif t == "style":
            self.in_style = False
        elif t == "summary":
            self.in_summary = False
            if self.in_faq:
                self.faq_summaries.append(" ".join("".join(self.summary_buf).split()))
        elif t == "script":
            body = "".join(self.script_buf).strip()
            stype = self.current_script_attrs.get("type", "").lower()
            src = self.current_script_attrs.get("src", "")
            if stype == "application/ld+json":
                self.jsonld_blocks.append(body)
            elif not src and body:
                self.inline_scripts.append({"type": stype, "snippet": body[:60]})
            self.in_script = False

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title += data
        if self.in_script:
            self.script_buf.append(data)
        if self.in_summary:
            self.summary_buf.append(data)
        if not self.in_script and not self.in_style:
            self.visible_text.append(data)


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rel_lum(rgb: tuple[int, int, int]) -> float:
    def ch(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(fg: str, bg: str) -> float:
    l1, l2 = rel_lum(hex_to_rgb(fg)), rel_lum(hex_to_rgb(bg))
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def extract_root_tokens(css: str) -> tuple[dict[str, str], str]:
    m = re.search(r":root\s*\{(.*?)\}", css, re.S)
    if not m:
        raise AssertionError("No :root block found in style.css")
    root_body = m.group(1)
    tokens: dict[str, str] = {}
    for line in root_body.splitlines():
        tm = re.match(r"\s*(--[a-z0-9-]+)\s*:\s*([^;]+);", line)
        if tm:
            tokens[tm.group(1)] = tm.group(2).strip()
    css_without_root = css[: m.start()] + css[m.end() :]
    return tokens, css_without_root


def audit_welcome(page: DocAuditor, raw: str, css: str, rules: dict, tuned: dict, applied: int) -> list[str]:
    """The tour (/welcome/) quotes real values and runs two waits in real time, so both must match the rules."""
    found: list[str] = []
    if page.headings.count(1) != 1 or any(b > a + 1 for a, b in zip(page.headings, page.headings[1:])):
        found.append(f"headings out of order: {page.headings}")
    if not {"header", "nav", "main", "footer"}.issubset(page.landmarks):
        found.append(f"landmarks: {page.landmarks}")
    if page.inline_style_tags or page.inline_style_attrs or page.inline_event_attrs or page.inline_scripts:
        found.append("inline styles or scripts, which the CSP blocks")
    text = " ".join(page.visible_text).lower()
    found += [f"banned word: {word}" for word in BANNED_WORDS if re.search(rf"\b{re.escape(word)}\b", text)]

    root, rest = extract_root_tokens(css)
    raw_colors = re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)", re.sub(r"/\*.*?\*/", "", rest, flags=re.S))
    if raw_colors:
        found.append(f"raw colors outside :root in welcome.css: {raw_colors}")
    for fg, bg in (("#f7f5ea", root["--wall"]), ("#ebc04b", root["--wall"]), ("#f7f5ea", root["--wall-low"]), ("#0a2142", root["--page"]),
                   ("#4d5f78", root["--page"]), (root["--wood-ink"], root["--wood-dark"])):
        if contrast(fg, bg) < 4.5:
            found.append(f"contrast of {fg} on {bg} is {contrast(fg, bg):.2f}:1")

    quoted = re.findall(r'data-rule="([^"]+)" data-from="([^"]+)" data-to="([^"]+)"', raw)
    if not quoted:
        found.append("no quoted values")
    for rule_id, before, after in quoted:
        if [float(before), float(after)] != [float(rules[rule_id]["default"]), float(tuned[rule_id])]:
            found.append(f"{rule_id} is out of step with the rules and the Featured preset")
    waits = ("general.umainmenudelaybeforeallowskip", "interface.ffadetoblackfadeseconds")
    expected = {"stock": [float(rules[key]["default"]) for key in waits], "tuned": [float(tuned[key]) for key in waits]}
    lanes = {name: [float(menu), float(fade)] for name, menu, fade in re.findall(r'data-set="(\w+)" data-menu="([\d.]+)" data-fade="([\d.]+)"', raw)}
    if lanes != expected:
        found.append(f"the two clocks run on {lanes}, expected {expected}")
    shown = len(re.findall(r"<code>\w+=", raw))
    if f"And {applied - shown} more values" not in raw:
        found.append(f"should say that {applied - shown} more values follow the {shown} it shows")
    return found


class SiteHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self) -> None:
        self.send_header("Content-Security-Policy", PRODUCTION_CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def do_GET(self) -> None:
        if self.path.split("?", 1)[0] == "/api/update/manifest.json":
            payload = json.dumps(MOCK_MANIFEST).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if self.path.split("?", 1)[0] == "/site.webmanifest":
            p = SITE / "site.webmanifest"
            payload = p.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/manifest+json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        super().do_GET()

    def log_message(self, fmt: str, *args: object) -> None:
        return


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify f76.online static site.")
    ap.add_argument(
        "--static-only",
        action="store_true",
        help="Skip headless browser DOM/screenshot checks.",
    )
    args = ap.parse_args(argv)

    errors: list[str] = []
    index_path = SITE / "index.html"
    css_path = SITE / "assets" / "style.css"
    js_path = SITE / "assets" / "app.js"

    raw_html = index_path.read_text(encoding="utf-8")
    raw_css = css_path.read_text(encoding="utf-8")

    # 1. HTML / SEO / CSP audit
    doc = DocAuditor()
    doc.feed(raw_html)

    title_text = html.unescape(doc.title.strip())
    print(f"Title ({len(title_text)} chars): {title_text}")
    if not (10 <= len(title_text) <= 60):
        errors.append(f"Title length out of range: {len(title_text)}")

    desc = next((m.get("content", "") for m in doc.meta if m.get("name") == "description"), "")
    print(f"Description ({len(desc)} chars): {desc}")
    if not (120 <= len(desc) <= 160):
        errors.append(f"Meta description length out of range: {len(desc)}")

    canonical = next((l.get("href", "") for l in doc.links if l.get("rel") == "canonical"), "")
    if canonical != "https://f76.online/":
        errors.append(f"Unexpected canonical: {canonical}")

    og_props = {m.get("property"): m.get("content") for m in doc.meta if m.get("property", "").startswith("og:")}
    tw_names = {m.get("name"): m.get("content") for m in doc.meta if m.get("name", "").startswith("twitter:")}
    for req in ("og:title", "og:description", "og:image", "og:url", "og:type"):
        if not og_props.get(req):
            errors.append(f"Missing {req}")
    for req in ("twitter:card", "twitter:title", "twitter:description", "twitter:image"):
        if not tw_names.get(req):
            errors.append(f"Missing {req}")

    for asset in ("favicon.svg", "favicon-32x32.png", "apple-touch-icon.png", "site.webmanifest", "assets/og-image.png", "assets/og-image-pl.png", "assets/screenshots/start-pl.webp", "assets/guides.css", "assets/nav.js", "robots.txt", "sitemap.xml", "llms.txt", "llms-full.txt", "ai.txt"):
        if not (SITE / asset).exists():
            errors.append(f"Missing asset: {asset}")

    if doc.headings.count(1) != 1:
        errors.append(f"Expected 1 h1, found {doc.headings.count(1)}")
    for prev, curr in zip(doc.headings, doc.headings[1:]):
        if curr > prev + 1:
            errors.append(f"Skipped heading level: h{prev} -> h{curr}")
    if not {"header", "nav", "main", "footer"}.issubset(doc.landmarks):
        errors.append(f"Missing landmarks: { {'header', 'nav', 'main', 'footer'} - doc.landmarks }")
    if doc.inline_style_tags or doc.inline_style_attrs or doc.inline_event_attrs or doc.inline_scripts:
        errors.append(
            f"CSP violation: style_tags={doc.inline_style_tags} style_attrs={doc.inline_style_attrs} "
            f"events={doc.inline_event_attrs} scripts={doc.inline_scripts}"
        )
    if doc.ext_blank_missing_rel:
        errors.append(f"target=_blank missing rel: {doc.ext_blank_missing_rel}")

    if len(doc.jsonld_blocks) != 1:
        errors.append(f"Expected 1 JSON-LD block, found {len(doc.jsonld_blocks)}")
    else:
        parsed_ld = json.loads(doc.jsonld_blocks[0])
        faq_node = next((n for n in parsed_ld.get("@graph", []) if n.get("@type") == "FAQPage"), None)
        ld_qs = [q["name"] for q in faq_node["mainEntity"]] if faq_node else []
        if len(ld_qs) != doc.details_count:
            errors.append(f"JSON-LD FAQ count ({len(ld_qs)}) != FAQ <details> count ({doc.details_count})")
        elif ld_qs != doc.faq_summaries:
            errors.append(f"JSON-LD FAQ mismatch:\nLD={ld_qs}\nDOM={doc.faq_summaries}")

    body_text_lower = " ".join(doc.visible_text).lower()
    for word in BANNED_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", body_text_lower):
            errors.append(f"Banned word in visible copy: {word}")

    # 2. CSS token audit
    tokens, css_rest = extract_root_tokens(raw_css)
    css_rest_no_comments = re.sub(r"/\*.*?\*/", "", css_rest, flags=re.S)
    raw_colors = re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)", css_rest_no_comments)
    if raw_colors:
        errors.append(f"Raw colors outside :root: {raw_colors}")
    guides_css = re.sub(r"/\*.*?\*/", "", (SITE / "assets" / "guides.css").read_text(encoding="utf-8"), flags=re.S)
    guides_raw_colors = re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)", guides_css)
    if guides_raw_colors:
        errors.append(f"Raw colors in guides.css: {guides_raw_colors}")

    # 3. WCAG 2.2 contrast audit
    pairs = [
        ("primary on canvas", "--text-primary", "--bg-canvas", 4.5),
        ("primary on surface", "--text-primary", "--bg-surface", 4.5),
        ("cream on rail", "--text-cream", "--bg-rail", 4.5),
        ("cream on surface-alt", "--text-cream", "--bg-surface-alt", 4.5),
        ("secondary on surface", "--text-secondary", "--bg-surface", 4.5),
        ("secondary on surface-alt", "--text-secondary", "--bg-surface-alt", 4.5),
        ("muted on canvas", "--text-muted", "--bg-canvas", 4.5),
        ("muted on surface", "--text-muted", "--bg-surface", 4.5),
        ("muted on surface-alt", "--text-muted", "--bg-surface-alt", 4.5),
        ("gold on canvas", "--accent-gold", "--bg-canvas", 4.5),
        ("gold on surface", "--accent-gold", "--bg-surface", 4.5),
        ("gold-fg on gold", "--accent-gold-fg", "--accent-gold", 4.5),
        ("gold-fg on gold-hover", "--accent-gold-fg", "--accent-gold-hover", 4.5),
        ("status-ok on rail", "--status-ok", "--bg-rail", 4.5),
        ("status-warn on rail", "--status-warn", "--bg-rail", 4.5),
        ("muted on rail", "--text-muted", "--bg-rail", 4.5),
        ("status-ok on surface", "--status-ok", "--bg-surface", 4.5),
        ("status-warn on surface", "--status-warn", "--bg-surface", 4.5),
        ("status-risk on surface", "--status-risk", "--bg-surface", 4.5),
        ("ink on paper", "--paper-ink", "--paper", 4.5),
        ("paper-muted on paper", "--paper-muted", "--paper", 4.5),
        ("white on PayPal", "--on-brand", "--paypal", 4.5),
        ("white on PayPal hover", "--on-brand", "--paypal-hover", 4.5),
        ("white on Revolut", "--on-brand", "--revolut", 4.5),
        ("white on Revolut hover", "--on-brand", "--revolut-hover", 4.5),
    ]
    print("\nContrast Ratios:")
    for label, fg_k, bg_k, req in pairs:
        ratio = contrast(tokens[fg_k], tokens[bg_k])
        ok = "PASS" if ratio >= req else "FAIL"
        print(f"  {ok} {label:28s} {ratio:5.2f}:1 ({tokens[fg_k]} on {tokens[bg_k]})")
        if ratio < req:
            errors.append(f"Contrast fail {label}: {ratio:.2f}:1 < {req}:1")

    # 4. JS syntax check
    for script in (
        js_path,
        SITE / "assets" / "scene.js",
        SITE / "assets" / "welcome.js",
        SITE / "assets" / "lang.js",
        SITE / "assets" / "nav.js",
        SITE / "assets" / "pl.js",
        SITE / "audio" / "zip.js",
        SITE / "audio" / "midi.js",
        SITE / "audio" / "dsp.js",
        SITE / "audio" / "audio.js",
    ):
        chk = subprocess.run(["node", "--check", str(script)], capture_output=True, text=True)
        if chk.returncode != 0:
            errors.append(f"JS syntax error in {script.name}: {chk.stderr}")
        else:
            print(f"\nJS syntax check ({script.name}): PASS")

    # The hero preview quotes real rules and preset values, so keep them in step.
    rules = json.loads((SITE / "app" / "data" / "ini_rules.json").read_text(encoding="utf-8"))
    presets = json.loads((SITE / "app" / "data" / "presets.json").read_text(encoding="utf-8"))
    featured = next(p for p in presets if p.get("featured"))["sections"]
    scene_src = (SITE / "assets" / "scene.js").read_text(encoding="utf-8")
    hero_keys = re.findall(r'key: "(\w+)", stock: (\d+), tuned: (\d+), min: (\d+), max: (\d+)', scene_src)
    if len(hero_keys) != 5:
        errors.append(f"Expected 5 hero settings in scene.js, found {len(hero_keys)}")
    for key, stock, tuned, low, high in hero_keys:
        section = next((s for s in ("Display", "Grass", "ImageSpace") if key in featured.get(s, {})), "")
        rule = rules.get(f"{section}.{key}".lower())
        if rule is None:
            errors.append(f"Hero setting {key} has no matching rule")
            continue
        limits = (rule["target"], rule["target"]) if rule["kind"] == "eq" else (rule["min_val"], rule["max_val"])
        expected = [float(v) for v in (rule["default"], featured[section][key], *limits)]
        if [float(v) for v in (stock, tuned, low, high)] != expected:
            errors.append(f"Hero setting {key} is out of step with the rules: expected {expected}")

    # The gains quoted on the page must match the rules' defaults and the Featured preset.
    tuned = {f"{sec}.{key}".lower(): val for sec, keys in featured.items() for key, val in keys.items()}
    quoted = re.findall(r'data-rule="([^"]+)" data-from="([^"]+)" data-to="([^"]+)"', raw_html)
    if not quoted:
        errors.append("No quoted gains found on the page")
    for rule_id, before, after in quoted:
        expected = [float(rules[rule_id]["default"]), float(tuned[rule_id])]
        if [float(before), float(after)] != expected:
            errors.append(f"Quoted gain {rule_id} is out of step: expected {expected}")
    # The app keeps the player's screen size and position, so it applies fewer values than the preset holds.
    custom, prefs, _kept = split_ini_sections_for_targets(featured, source_name="featured_all_optimizations.ini", preserve_resolution=True)
    applied = sum(len(keys) for part in (custom, prefs) for keys in part.values())
    if f"sets {applied} values" not in raw_html:
        errors.append(f"Page should say the Featured preset sets {applied} values")
    welcome_html = (SITE / "welcome" / "index.html").read_text(encoding="utf-8")
    welcome_css = (SITE / "assets" / "welcome.css").read_text(encoding="utf-8")
    welcome = DocAuditor()
    welcome.feed(welcome_html)
    errors.extend(f"welcome/index.html: {p}" for p in audit_welcome(welcome, welcome_html, welcome_css, rules, tuned, applied))
    if f"{len(rules)}-rule" not in raw_html:
        errors.append(f"Page should say the INI check has {len(rules)} rules")

    # The links and checksums on the page belong to one release.
    release_texts = {rel: (ROOT / rel).read_text(encoding="utf-8") for rel in set_site_release.facts(RELEASE)}
    errors.extend(set_site_release.missing(release_texts, RELEASE))

    # Every app picture has a Polish version.
    for shot in sorted(set(re.findall(r"/assets/screenshots/([\w-]+)\.webp", raw_html))):
        for name in (f"{shot}.webp", f"{shot}-pl.webp"):
            if not (SITE / "assets" / "screenshots" / name).is_file():
                errors.append(f"Missing screenshot: {name}")

    # The Polish pages are built from the English ones: same structure, nothing left untranslated.
    import build_site_pl

    built, problems = build_site_pl.build()
    errors.extend(f"Polish site: {p}" for p in problems)
    for path, text in built.items():
        if not path.is_file() or path.read_text(encoding="utf-8") != text:
            errors.append(f"Polish site: {path.relative_to(ROOT)} is out of date, run scripts/build_site_pl.py")
    built[SITE / "welcome" / "index.html"] = welcome_html
    extra_en_pages = (
        "guides/index.html",
        "guides/performance-tweaks/index.html",
        "guides/crash-fixes/index.html",
        "guides/mods-and-modpacks/index.html",
        "chat/index.html",
        "audio/index.html",
    )
    for rel in extra_en_pages:
        built[SITE / rel] = (SITE / rel).read_text(encoding="utf-8")
    sitemap = (SITE / "sitemap.xml").read_text(encoding="utf-8")
    audited_pages = (
        "welcome/index.html",
        "guides/index.html",
        "guides/performance-tweaks/index.html",
        "guides/crash-fixes/index.html",
        "guides/mods-and-modpacks/index.html",
        "chat/index.html",
        "audio/index.html",
        "pl/index.html",
        "pl/welcome/index.html",
        "pl/app/index.html",
        "pl/guides/index.html",
        "pl/guides/performance-tweaks/index.html",
        "pl/guides/crash-fixes/index.html",
        "pl/guides/mods-and-modpacks/index.html",
    )
    for rel in audited_pages:
        url = f"https://f76.online/{rel.removesuffix('index.html')}"
        if f"<loc>{url}</loc>" not in sitemap:
            errors.append(f"sitemap.xml does not list {url}")
        page = DocAuditor()
        page.feed(built[SITE / rel])
        page_title = html.unescape(page.title.strip())
        page_desc = html.unescape(next((m.get("content", "") for m in page.meta if m.get("name") == "description"), ""))
        if not (10 <= len(page_title) <= 60) or not (120 <= len(page_desc) <= 160):
            errors.append(f"{rel}: title has {len(page_title)} characters and description {len(page_desc)}")
        if next((link.get("href") for link in page.links if link.get("rel") == "canonical"), "") != url:
            errors.append(f"{rel}: canonical should be {url}")
        if page.headings.count(1) != 1:
            errors.append(f"{rel}: expected 1 h1, found {page.headings.count(1)}")
        for prev, curr in zip(page.headings, page.headings[1:]):
            if curr > prev + 1:
                errors.append(f"{rel}: skipped heading level h{prev} -> h{curr}")
        if page.inline_style_tags or page.inline_style_attrs or page.inline_event_attrs or page.inline_scripts:
            errors.append(f"{rel}: CSP inline violation")
        if page.ext_blank_missing_rel:
            errors.append(f"{rel}: target=_blank missing rel: {page.ext_blank_missing_rel}")
        page_body_lower = " ".join(page.visible_text).lower()
        for word in BANNED_WORDS:
            if re.search(rf"\b{re.escape(word)}\b", page_body_lower):
                errors.append(f"{rel}: banned word in visible copy: {word}")
        ld_faq = [
            q["name"]
            for block in page.jsonld_blocks
            for n in json.loads(block).get("@graph", [])
            if n.get("@type") == "FAQPage"
            for q in n.get("mainEntity", [])
        ]
        if ld_faq != page.faq_summaries:
            errors.append(f"{rel}: JSON-LD questions differ from the page: {ld_faq} / {page.faq_summaries}")
        print(f"{rel}: {page_title} ({len(page_title)} chars, description {len(page_desc)})")

    # 5. Live local CSP server + Headless browser DOM & screenshots
    browser = None if args.static_only else find_browser()
    if args.static_only or browser is None:
        reason = "--static-only requested" if args.static_only else "no Edge/Chromium binary found"
        print(f"Browser checks skipped ({reason}).")
    else:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        handler = functools.partial(SiteHandler, directory=str(SITE))
        socketserver.TCPServer.allow_reuse_address = True
        with socketserver.TCPServer(("127.0.0.1", 0), handler) as httpd:
            port = httpd.server_address[1]
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            url = f"http://127.0.0.1:{port}/"
            try:
                # Desktop dump-dom
                dom_proc = subprocess.run(
                    [
                        str(browser),
                        "--headless=new",
                        "--disable-gpu",
                        "--no-sandbox",
                        "--virtual-time-budget=3000",
                        "--window-size=1440,900",
                        "--enable-logging=stderr",
                        "--v=0",
                        "--dump-dom",
                        url,
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=30,
                )
                ready = f"OwlManager76 {RELEASE_NAME} is ready to download"
                if ready not in dom_proc.stdout:
                    errors.append(f"Edge DOM missing hydrated release text {ready!r}")
                else:
                    print(f"Edge CSP hydration check: PASS ({ready})")
                csp_errs = [ln for ln in dom_proc.stderr.splitlines() if "Content Security Policy" in ln or "Refused to" in ln]
                if csp_errs:
                    errors.append(f"Edge CSP console errors: {csp_errs}")
                else:
                    print("Edge CSP violation scan: PASS (0 violations)")

                # Desktop full-page screenshot (tall window to show major layout)
                desk_png = OUT_DIR / "f76_desktop_1440.png"
                subprocess.run(
                    [
                        str(browser),
                        "--headless=new",
                        "--disable-gpu",
                        "--no-sandbox",
                        "--virtual-time-budget=3000",
                        "--window-size=1440,2600",
                        "--hide-scrollbars",
                        f"--screenshot={desk_png}",
                        url,
                    ],
                    capture_output=True,
                    timeout=30,
                    check=True,
                )
                # Mobile 390px screenshot
                mob_png = OUT_DIR / "f76_mobile_390.png"
                subprocess.run(
                    [
                        str(browser),
                        "--headless=new",
                        "--disable-gpu",
                        "--no-sandbox",
                        "--virtual-time-budget=3000",
                        "--window-size=390,2600",
                        "--hide-scrollbars",
                        f"--screenshot={mob_png}",
                        url,
                    ],
                    capture_output=True,
                    timeout=30,
                    check=True,
                )
                # Desktop above-the-fold screenshot
                fold_png = OUT_DIR / "f76_desktop_fold.png"
                subprocess.run(
                    [
                        str(browser),
                        "--headless=new",
                        "--disable-gpu",
                        "--no-sandbox",
                        "--virtual-time-budget=3000",
                        "--window-size=1440,900",
                        "--hide-scrollbars",
                        f"--screenshot={fold_png}",
                        url,
                    ],
                    capture_output=True,
                    timeout=30,
                    check=True,
                )
                # Mobile above-the-fold screenshot
                mfold_png = OUT_DIR / "f76_mobile_fold.png"
                subprocess.run(
                    [
                        str(browser),
                        "--headless=new",
                        "--disable-gpu",
                        "--no-sandbox",
                        "--virtual-time-budget=3000",
                        "--window-size=390,844",
                        "--hide-scrollbars",
                        f"--screenshot={mfold_png}",
                        url,
                    ],
                    capture_output=True,
                    timeout=30,
                    check=True,
                )
                print(f"Screenshots saved: {fold_png.name}, {desk_png.name}, {mfold_png.name}, {mob_png.name}")
            finally:
                httpd.shutdown()

    if errors:
        print("\nFAILED CHECKS:")
        for e in errors:
            print(f"  - {e}")
        return 1

    print("\nALL STATIC, SEO, CSP, CONTRAST, JS & EDGE CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
