"""Verify f76.online/app/ Web Studio: SEO, CSP, 4-theme WCAG contrast, JS syntax, E2E CDP flows, and screenshots."""

from __future__ import annotations

import argparse
import asyncio
import base64
import functools
import html
import http.server
import json
import os
import re
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
APP = SITE / "app"
OUT_DIR = Path(
    os.environ.get("OWLMANAGER_VERIFY_OUT", str(Path(tempfile.gettempdir()) / "owlmanager76_verify"))
)

sys.path.insert(0, str(ROOT / "scripts"))
import verify_site


def extract_theme_blocks(css: str) -> tuple[dict[str, dict[str, str]], str]:
    themes: dict[str, dict[str, str]] = {}
    rest = css
    pattern = re.compile(r'(:root|\[data-theme="(mojave|amoled|light)"\])\s*\{(.*?)\}', re.S)
    spans = []
    for m in pattern.finditer(css):
        name = "vault" if m.group(1) == ":root" else m.group(2)
        toks: dict[str, str] = {}
        for line in m.group(3).splitlines():
            tm = re.match(r"\s*(--[a-z0-9-]+)\s*:\s*([^;]+);", line)
            if tm:
                toks[tm.group(1)] = tm.group(2).strip()
        themes[name] = toks
        spans.append(m.span())
    for start, end in reversed(spans):
        rest = rest[:start] + rest[end:]
    return themes, rest


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def cdp_send(ws, msg_id: int, method: str, params: dict | None = None) -> dict:
    payload = {"id": msg_id, "method": method}
    if params:
        payload["params"] = params
    await ws.send(json.dumps(payload))
    while True:
        raw = await ws.recv()
        data = json.loads(raw)
        if data.get("id") == msg_id:
            return data


async def run_cdp(url: str, browser: Path) -> list[str]:
    import websockets

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    dbg_port = free_port()
    proc = subprocess.Popen(
        [
            str(browser),
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            f"--remote-debugging-port={dbg_port}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        target_ws = None
        for _ in range(40):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{dbg_port}/json/list", timeout=1) as r:
                    tabs = json.loads(r.read().decode("utf-8"))
                    page = next((t for t in tabs if t.get("type") == "page"), None)
                    if page:
                        target_ws = page["webSocketDebuggerUrl"]
                        break
            except Exception:
                time.sleep(0.15)
        if not target_ws:
            return ["Could not connect to Edge CDP"]

        console_errs: list[str] = []
        async with websockets.connect(target_ws, max_size=25 * 1024 * 1024) as ws:
            seq = 0

            async def call(method: str, params: dict | None = None) -> dict:
                nonlocal seq
                seq += 1
                payload = {"id": seq, "method": method}
                if params:
                    payload["params"] = params
                await ws.send(json.dumps(payload))
                while True:
                    data = json.loads(await ws.recv())
                    if data.get("method") == "Runtime.exceptionThrown":
                        console_errs.append(str(data.get("params", {}).get("exceptionDetails", {}).get("text", "exception")))
                    elif data.get("method") == "Log.entryAdded":
                        entry = data.get("params", {}).get("entry", {})
                        if entry.get("level") == "error" or "Content Security Policy" in entry.get("text", ""):
                            console_errs.append(f"{entry.get('source')}: {entry.get('text')}")
                    if data.get("id") == seq:
                        return data

            await call("Page.enable")
            await call("Runtime.enable")
            await call("Log.enable")

            # Desktop 1440x900
            await call("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
            await call("Page.navigate", {"url": url})
            await asyncio.sleep(1.2)

            # Capture clean initial desktop screenshot
            desk_fold = await call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
            (OUT_DIR / "app_desktop_1440.png").write_bytes(base64.b64decode(desk_fold["result"]["data"]))

            # Exercise E2E flows
            e2e = await call("Runtime.evaluate", {
                "expression": """(() => {
                  const res = {};
                  res.presetsCount = document.querySelectorAll('#preset-grid .preset-card').length;
                  res.togglesCount = document.querySelectorAll('#toggle-grid .toggle-card').length;
                  res.deskOverflow = document.documentElement.scrollWidth - window.innerWidth;

                  // 1. Apply Featured preset
                  const featBtn = document.querySelector('#preset-grid .preset-card.is-featured button');
                  featBtn?.click();
                  const dlg = document.querySelector('dialog.preset-dialog[open]');
                  res.dialogRows = dlg?.querySelectorAll('.preset-changes li').length || 0;
                  res.dialogSources = dlg?.querySelectorAll('.preset-changes .note-source').length || 0;
                  res.savedBeforeApply = document.querySelectorAll('#audit-tbody tr').length;
                  dlg?.querySelector('[data-action="apply-preset"]').click();
                  res.summaryAfterPreset = document.getElementById('export-summary')?.textContent || '';

                  // 2. Test INI Audit + Sort + Add Setting
                  document.getElementById('tab-audit').click();
                  res.auditRowsAfterPreset = document.querySelectorAll('#audit-tbody tr').length;
                  document.querySelector('.sort-btn[data-sort="status"]').click();
                  res.statusSortDir = document.querySelector('.sort-btn[data-sort="status"]').closest('th').getAttribute('aria-sort');
                  document.getElementById('new-ini-sec').value = 'Camera';
                  document.getElementById('new-ini-key').value = 'fTestVerifyKey';
                  document.getElementById('new-ini-val').value = '42';
                  document.getElementById('add-key-form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
                  res.addedKeyFound = document.getElementById('audit-tbody').textContent.includes('fTestVerifyKey');

                  // 3. Test BA2 Load Order dedupe, warning, reorder, and Archive header fix
                  document.getElementById('tab-ba2').click();
                  document.getElementById('ba2-add-input').value = 'sResourceIndexFileList=TexLite_1K.ba2,BetterFishing.ba2,TexLite_1K.ba2,SFE.ba2';
                  document.getElementById('btn-ba2-add').click();
                  res.ba2CountDeduped = document.querySelectorAll('#ba2-list .ba2-item').length;
                  res.ba2WarnVisible = !document.getElementById('ba2-warnings').hidden;
                  document.getElementById('btn-fix-archive').click();
                  res.archiveOk = document.getElementById('archive-health-chips').textContent.includes('bInvalidateOlderFiles=1 (OK)')
                    && document.getElementById('archive-health-chips').textContent.includes('sResourceDataDirsFinal= (OK)');

                  // 4. Test Backups tab
                  document.getElementById('tab-backups').click();
                  res.snapshotsCount = document.querySelectorAll('#snapshot-list .snapshot-card').length;

                  // 5. Test Featured Mods search & selection
                  document.getElementById('tab-mods').click();
                  res.modsCount = document.querySelectorAll('#mods-grid .mod-card').length;
                  const firstCb = document.querySelector('#mods-grid input[type="checkbox"]');
                  firstCb.click();
                  res.copySelectedText = document.getElementById('btn-copy-selected-mods').textContent;

                  // 6. Test Linux / Proton DXVK v3.0.2 format + QoL apply
                  document.getElementById('tab-linux').click();
                  const dxvk = document.getElementById('dxvk-preview').textContent;
                  res.dxvkV3 = dxvk.includes('dxgi.syncInterval = 0') && dxvk.includes('d3d11.presentInterval = 0');
                  document.getElementById('btn-apply-linux-qol').click();

                  // 7. Test Mode + Themes
                  document.getElementById('mode-advanced').click();
                  res.advMode = document.body.getAttribute('data-mode');
                  document.getElementById('theme-select').value = 'mojave';
                  document.getElementById('theme-select').dispatchEvent(new Event('change'));
                  res.mojaveSet = document.documentElement.getAttribute('data-theme');
                  document.getElementById('theme-select').value = 'vault';
                  document.getElementById('theme-select').dispatchEvent(new Event('change'));
                  document.getElementById('mode-easy').click();
                  document.getElementById('tab-builder').click();
                  return JSON.stringify(res);
                })()""",
                "returnByValue": True,
            })
            info = json.loads(e2e["result"]["result"]["value"])
            print("E2E DESKTOP:", info)

            if info["presetsCount"] != 6:
                errors.append(f"Expected 6 presets, got {info['presetsCount']}")
            if info["dialogRows"] < 100 or info["dialogSources"] < 100:
                errors.append(f"Preset window should list settings with sources, got {info['dialogRows']} and {info['dialogSources']}")
            if info["savedBeforeApply"] >= 100:
                errors.append("Opening the preset window must not change the profile")
            if info["togglesCount"] != 10:
                errors.append(f"Expected 10 toggles, got {info['togglesCount']}")
            if info["deskOverflow"] > 0:
                errors.append(f"Desktop overflow: {info['deskOverflow']}px")
            if info["auditRowsAfterPreset"] < 100:
                errors.append(f"Expected Featured preset to populate audit table, got {info['auditRowsAfterPreset']}")
            if info["statusSortDir"] != "ascending":
                errors.append(f"Expected status sort ascending, got {info['statusSortDir']}")
            if not info["addedKeyFound"]:
                errors.append("Add Setting form did not add fTestVerifyKey")
            if info["ba2CountDeduped"] != 3:
                errors.append(f"Expected BA2 dedupe count 3, got {info['ba2CountDeduped']}")
            if not info["ba2WarnVisible"]:
                errors.append("Expected outdated mod warning for SFE.ba2")
            if not info["archiveOk"]:
                errors.append("Fix Archive Headers did not resolve both headers to OK")
            if info["snapshotsCount"] < 2:
                errors.append(f"Expected >=2 auto snapshots, got {info['snapshotsCount']}")
            if info["modsCount"] != 10:
                errors.append(f"Expected 10 featured mods, got {info['modsCount']}")
            if info["copySelectedText"] != "Copy Selected URLs (1)":
                errors.append(f"Unexpected Copy Selected text: {info['copySelectedText']}")
            if not info["dxvkV3"]:
                errors.append("DXVK config missing v3.0.2 syncInterval/presentInterval lines")
            if info["advMode"] != "advanced" or info["mojaveSet"] != "mojave":
                errors.append("Mode or theme switch failed")

            # Mobile 390x844 overflow check & screenshot (on clean Vault theme)
            await call("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True})
            await asyncio.sleep(0.4)
            mob_eval = await call("Runtime.evaluate", {
                "expression": """JSON.stringify({
                  iw: window.innerWidth,
                  sw: document.documentElement.scrollWidth,
                  overflow: document.documentElement.scrollWidth - window.innerWidth,
                })""",
                "returnByValue": True,
            })
            mob_info = json.loads(mob_eval["result"]["result"]["value"])
            print("MOBILE 390:", mob_info)
            if mob_info["overflow"] > 0:
                errors.append(f"Mobile 390 overflow: {mob_info['overflow']}px")
            mob_fold = await call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
            (OUT_DIR / "app_mobile_390.png").write_bytes(base64.b64decode(mob_fold["result"]["data"]))

            if console_errs:
                errors.append(f"Console/CSP errors: {console_errs}")
            else:
                print("Edge CSP & runtime errors: 0")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
    return errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify f76.online/app/ Web Studio.")
    ap.add_argument(
        "--static-only",
        action="store_true",
        help="Skip headless browser CDP E2E and screenshot checks.",
    )
    args = ap.parse_args(argv)

    errors: list[str] = []
    raw_html = (APP / "index.html").read_text(encoding="utf-8")
    raw_css = (APP / "assets" / "app.css").read_text(encoding="utf-8")
    raw_js = (APP / "assets" / "app.js").read_text(encoding="utf-8")

    # 1. HTML / SEO / CSP
    doc = verify_site.DocAuditor()
    doc.feed(raw_html)
    title = html.unescape(doc.title.strip())
    desc = next((m.get("content", "") for m in doc.meta if m.get("name") == "description"), "")
    print(f"Title ({len(title)} chars): {title}")
    print(f"Description ({len(desc)} chars): {desc}")
    if len(title) > 60:
        errors.append(f"Title > 60 chars: {len(title)}")
    if not (120 <= len(desc) <= 160):
        errors.append(f"Description out of 120..160: {len(desc)}")
    if doc.headings.count(1) != 1:
        errors.append(f"Expected 1 h1, found {doc.headings.count(1)}")
    for prev, curr in zip(doc.headings, doc.headings[1:]):
        if curr > prev + 1:
            errors.append(f"Skipped heading: h{prev} -> h{curr}")
    if doc.inline_style_tags or doc.inline_style_attrs or doc.inline_event_attrs or doc.inline_scripts:
        errors.append("CSP inline violation detected")
    if len(doc.jsonld_blocks) != 1:
        errors.append(f"Expected 1 JSON-LD block, got {len(doc.jsonld_blocks)}")
    else:
        json.loads(doc.jsonld_blocks[0])

    # Banned words in HTML + JS
    visible_lower = " ".join(doc.visible_text).lower()
    js_lower = raw_js.lower()
    for word in verify_site.BANNED_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", visible_lower):
            errors.append(f"Banned word in HTML: {word}")
        if re.search(rf"\b{re.escape(word)}\b", js_lower):
            errors.append(f"Banned word in JS: {word}")

    if "innerHTML" in raw_js:
        errors.append("Found innerHTML in app.js")

    # 2. CSS raw colors outside theme blocks + 4-theme WCAG contrast
    themes, css_rest = extract_theme_blocks(raw_css)
    css_rest = re.sub(r"/\*.*?\*/", "", css_rest, flags=re.S)
    raw_colors = re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)", css_rest)
    if raw_colors:
        errors.append(f"Raw colors outside theme blocks: {raw_colors}")

    contrast_pairs = [
        ("primary on canvas", "--text-primary", "--bg-canvas"),
        ("primary on surface", "--text-primary", "--bg-surface"),
        ("cream on surface-alt", "--text-cream", "--bg-surface-alt"),
        ("secondary on surface", "--text-secondary", "--bg-surface"),
        ("muted on surface", "--text-muted", "--bg-surface"),
        ("muted on surface-alt", "--text-muted", "--bg-surface-alt"),
        ("accent-text on surface", "--accent-text", "--bg-surface"),
        ("accent-fg on accent", "--accent-fg", "--accent"),
        ("status-ok on surface", "--status-ok", "--bg-surface"),
        ("status-warn on surface", "--status-warn", "--bg-surface"),
        ("status-risk on surface", "--status-risk", "--bg-surface"),
    ]
    print("\n4-Theme Contrast Audit:")
    for tname in ("vault", "mojave", "amoled", "light"):
        toks = themes.get(tname, {})
        worst = 99.0
        for label, fk, bk in contrast_pairs:
            ratio = verify_site.contrast(toks[fk], toks[bk])
            worst = min(worst, ratio)
            if ratio < 4.5:
                errors.append(f"[{tname}] Contrast FAIL {label}: {ratio:.2f}:1 ({toks[fk]} on {toks[bk]})")
        print(f"  {tname:8s} min={worst:.2f}:1 ({'PASS' if worst >= 4.5 else 'FAIL'})")

    # 3. JS syntax check
    chk = subprocess.run(["node", "--check", str(APP / "assets" / "app.js")], capture_output=True, text=True)
    if chk.returncode != 0:
        errors.append(f"JS syntax error: {chk.stderr}")
    else:
        print("\nJS syntax check: PASS")

    # 4. Live CSP Server + CDP E2E
    browser = None if args.static_only else verify_site.find_browser()
    if args.static_only or browser is None:
        reason = "--static-only requested" if args.static_only else "no Edge/Chromium binary found"
        print(f"CDP browser checks skipped ({reason}).")
    else:
        handler = functools.partial(verify_site.SiteHandler, directory=str(SITE))
        socketserver.TCPServer.allow_reuse_address = True
        with socketserver.TCPServer(("127.0.0.1", 0), handler) as httpd:
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                errors.extend(asyncio.run(run_cdp(f"http://127.0.0.1:{port}/app/", browser)))
            finally:
                httpd.shutdown()

    if errors:
        print("\nFAILED CHECKS:")
        for e in errors:
            print(f"  - {e}")
        return 1

    print("\nALL /app/ STATIC, SEO, CSP, 4-THEME CONTRAST, E2E & VIEWPORT CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
