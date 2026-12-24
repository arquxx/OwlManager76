"""Reference dual-port OwlManager76 update server (ports 25555 & 25545, pure stdlib).

Run on your release host (behind Nginx HTTPS reverse proxy):
    python update_server.py --dir ./releases --version 2.2.0 --zip OwlManager76-2.2.0.zip

Optional HMAC-SHA256 signing:
    set OWLMANAGER_UPDATE_SECRET=your-secret
    (matches client env var OWLMANAGER_UPDATE_SECRET or config update_hmac_secret)
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import hmac
import http.server
import json
import os
import re
import threading
import urllib.parse
from pathlib import Path


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(64 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


# The Windows app up to this version can't install any update by itself, so its update window has to
# say what to do. It shows about 217 characters of the changelog before it asks to install.
LAST_BROKEN_UPDATER = (4, 2, 0)
OLD_APP_NOTICE = (
    "Windows: this version can't update itself. Get the new one from https://f76.online/#download\n"
    "Windows: pobierz nową wersję ręcznie: https://f76.online/pl/#download\n\n"
)


def _has_broken_updater(query: str) -> bool:
    current = urllib.parse.parse_qs(query).get("current", [""])[0]
    match = re.match(r"v?(\d+)\.(\d+)\.(\d+)", current)
    return match is not None and tuple(int(n) for n in match.groups()) <= LAST_BROKEN_UPDATER


def _make_handler(releases_dir: Path, manifest: dict) -> type[http.server.BaseHTTPRequestHandler]:
    payload = json.dumps(manifest, indent=2).encode("utf-8")
    old_app_manifest = {**manifest, "changelog": OLD_APP_NOTICE + str(manifest.get("changelog", ""))}
    old_app_payload = json.dumps(old_app_manifest, indent=2).encode("utf-8")

    class UpdateHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args) -> None:
            stamp = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            print(f"[{stamp}] {self.address_string()} {fmt % args}", flush=True)

        def _send_bytes(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if path == "/health":
                self._send_bytes(200, b'{"status":"ok","service":"OwlManager76-Updater"}', "application/json")
                return
            if path in ("/api/update/manifest.json", "/manifest.json", "/version.json"):
                self._send_bytes(200, old_app_payload if _has_broken_updater(parsed.query) else payload, "application/json")
                return
            if path.startswith("/downloads/"):
                name = Path(urllib.parse.unquote(path[len("/downloads/"):])).name
                target = (releases_dir / name).resolve()
                try:
                    target.relative_to(releases_dir.resolve())
                except ValueError:
                    self._send_bytes(403, b"Forbidden", "text/plain")
                    return
                if not target.is_file():
                    self._send_bytes(404, b"Not Found", "text/plain")
                    return
                size = target.stat().st_size
                if target.name.endswith(".tar.gz"):
                    ctype = "application/gzip"
                elif target.name.endswith(".exe"):
                    ctype = "application/vnd.microsoft.portable-executable"
                elif target.name.endswith(".run"):
                    ctype = "application/x-sh"
                else:
                    ctype = "application/zip"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(size))
                self.send_header("Content-Disposition", f'attachment; filename="{target.name}"')
                self.end_headers()
                with target.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(64 * 1024), b""):
                        self.wfile.write(chunk)
                return
            self._send_bytes(404, b"Not Found", "text/plain")

    return UpdateHandler


def main() -> None:
    ap = argparse.ArgumentParser(description="OwlManager76 dual-port update server")
    ap.add_argument("--bind", default="0.0.0.0", help="Bind address (default: 0.0.0.0)")
    ap.add_argument("--ports", nargs="+", type=int, default=[25555, 25545], help="Ports (default: 25555 25545)")
    ap.add_argument("--dir", dest="releases_dir", required=True, help="Directory containing release .zip files")
    ap.add_argument("--version", required=True, help="Release semver (e.g. 2.2.0)")
    ap.add_argument("--zip", dest="zip_name", required=True, help="Zip filename inside --dir")
    ap.add_argument("--channel", default="stable", choices=["stable", "beta"])
    ap.add_argument("--notes", default="", help="Changelog text")
    ap.add_argument("--mandatory", action="store_true")
    args = ap.parse_args()

    rdir = Path(args.releases_dir).resolve()
    zpath = rdir / args.zip_name
    if not zpath.is_file():
        raise SystemExit(f"Release archive not found: {zpath}")

    sha = _sha256_file(zpath)
    size = zpath.stat().st_size
    url = f"/downloads/{zpath.name}"
    secret = os.getenv("OWLMANAGER_UPDATE_SECRET", "").strip()

    def sign(url: str, sha: str, size: int) -> str:
        if not secret:
            return ""
        canon = f"{args.version.strip()}|{args.channel.strip().lower()}|{url}|{sha}|{size}".encode("utf-8")
        return hmac.new(secret.encode("utf-8"), canon, hashlib.sha256).hexdigest()

    sig = sign(url, sha, size)

    platforms: dict[str, dict[str, object]] = {
        "source": {
            "label": "Cross-Platform Source / Auto-Updater",
            "url": url,
            "sha256": sha,
            "size_bytes": size,
            "notes": "Works on Windows & Linux (run launch_owlmanager76.bat or ./launch_linux.sh)",
        }
    }
    win_sfx_candidates = sorted(rdir.glob(f"OwlManager76-{args.version}-windows-installer*.exe")) or sorted(
        rdir.glob(f"OwlManager76-{args.version}-windows-setup*.exe")
    )
    if win_sfx_candidates:
        wsp = win_sfx_candidates[-1]
        platforms["windows_sfx"] = {
            "label": "Windows 10/11 Setup Installer (.exe)",
            "url": f"/downloads/{wsp.name}",
            "sha256": _sha256_file(wsp),
            "size_bytes": wsp.stat().st_size,
            "notes": "Standard Inno Setup installer (no Admin/UAC, Desktop & Start Menu shortcuts, portable mode, Apps & Features uninstaller).",
        }
    win_candidates = sorted(rdir.glob(f"OwlManager76-{args.version}-windows*.zip"))
    if win_candidates:
        wp = win_candidates[-1]
        platforms["windows"] = {
            "label": "Windows 10/11 Portable ZIP (.zip)",
            "url": f"/downloads/{wp.name}",
            "sha256": _sha256_file(wp),
            "size_bytes": wp.stat().st_size,
            "notes": "Recommended for Chrome — extract & double-click OwlManager76.exe, zero install needed.",
        }
        # The packaged Windows app updates itself from this entry.
        win = platforms["windows"]
        win["signature"] = sign(str(win["url"]), str(win["sha256"]), int(str(win["size_bytes"])))
    lin_run_candidates = sorted(rdir.glob(f"OwlManager76-{args.version}-linux*.run"))
    if lin_run_candidates:
        lrp = lin_run_candidates[-1]
        platforms["linux_run"] = {
            "label": "Linux & Steam Deck One-Click Installer (.run)",
            "url": f"/downloads/{lrp.name}",
            "sha256": _sha256_file(lrp),
            "size_bytes": lrp.stat().st_size,
            "notes": "Right-click -> Executable -> Run (or bash .run). Zero sudo, SHA-256 self-check, menu & Desktop icon.",
        }
    lin_candidates = sorted(rdir.glob(f"OwlManager76-{args.version}-linux*.tar.gz"))
    if lin_candidates:
        lp = lin_candidates[-1]
        platforms["linux"] = {
            "label": "Linux Universal (Arch / Ubuntu / Debian / Steam Deck)",
            "url": f"/downloads/{lp.name}",
            "sha256": _sha256_file(lp),
            "size_bytes": lp.stat().st_size,
            "notes": "Extract & run ./launch_linux.sh (auto-sets up .venv + desktop entry).",
        }

    manifest = {
        "version": args.version,
        "channel": args.channel,
        "published_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "url": url,
        "sha256": sha,
        "size_bytes": size,
        "changelog": args.notes,
        "mandatory": args.mandatory,
        "signature": sig,
        "platforms": platforms,
    }
    handler = _make_handler(rdir, manifest)

    servers: list[http.server.ThreadingHTTPServer] = []
    for port in args.ports:
        srv = http.server.ThreadingHTTPServer((args.bind, port), handler)
        servers.append(srv)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        print(f"Serving v{args.version} (sha256={sha[:12]}...) on http://{args.bind}:{port}", flush=True)

    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        for srv in servers:
            srv.shutdown()


if __name__ == "__main__":
    main()
