"""Mod review server for OwlManager76 (pure stdlib, one SQLite file).

Run it behind the Nginx HTTPS proxy, next to update_server.py but as its own process:
    python review_server.py --db ./reviews.sqlite3 --backup-dir ./backups

What it keeps: stars, text, nickname, language and dates of each review, and a SHA-256 of the
random key that the reviewer's app made for itself. The key itself, IP addresses and Nexus Mods
accounts are never stored. IP addresses are used in memory only, to slow down floods.

Environment:
    OWLMANAGER_REVIEW_PASSWORD   opens the moderation page (/api/reviews/moderate); no password, no page
    OWLMANAGER_REVIEW_CONTACT    address shown to people who ask about their data
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import hmac
import html
import http.server
import ipaddress
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
import urllib.parse
from collections import deque
from pathlib import Path
from typing import Any

PREFIX = "/api/reviews"
MAX_BODY = 16 * 1024
MAX_TEXT = 1000
MAX_NOTE = 500
NAME_LENGTH = (2, 24)
PAGE_SIZE = 30
MAX_MOD_ID = 10_000_000
REPORTS_TO_WITHHOLD = 3
SESSION_HOURS = 12
BACKUPS_KEPT = 7

HOLD_CHOICES = ("first", "all", "none")
REPORT_REASONS = ("spam", "abuse", "illegal", "personal_data", "off_topic", "other")
LANGUAGES = ("en", "pl")

# (requests, seconds) that one address may make. "all" counts every address together.
LIMITS = {
    "read": (240, 60),
    "write": (20, 3600),
    "report": (10, 3600),
    "login": (5, 900),
    "all": (600, 3600),
}

_KEY = re.compile(r"[A-Za-z0-9_-]{43}")
# Endings that are also words ("Great mod.Top!") count as a link only when a path follows.
_LINK = re.compile(
    r"://|\bwww\.|\b[\w-]+\.(?:com|net|org|gg|io|ru|pl|de|eu|cn|xyz|ly|cc)\b|\b[\w-]{2,}\.[a-z]{2,}/\w",
    re.IGNORECASE,
)
_RESERVED_NAMES = {"owlyyy", "owlmanager76", "owlmanager", "admin", "administrator", "moderator", "nexusmods", "bethesda"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS authors (
    id INTEGER PRIMARY KEY,
    key_hash TEXT NOT NULL UNIQUE,
    trusted INTEGER NOT NULL DEFAULT 0,
    blocked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mod_id INTEGER NOT NULL,
    author_id INTEGER NOT NULL REFERENCES authors(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    stars INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
    text TEXT NOT NULL,
    lang TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('shown', 'waiting', 'hidden')),
    reason TEXT NOT NULL DEFAULT '',
    cleared INTEGER NOT NULL DEFAULT 0,
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    UNIQUE (mod_id, author_id)
);
CREATE INDEX IF NOT EXISTS reviews_by_state ON reviews (state);
CREATE TABLE IF NOT EXISTS reports (
    review_id INTEGER NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
    reporter TEXT NOT NULL,
    reason TEXT NOT NULL,
    note TEXT NOT NULL,
    created TEXT NOT NULL,
    PRIMARY KEY (review_id, reporter)
);
"""


class Refused(Exception):
    """The request can't be done. `reason` is a short code that the app turns into a sentence."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean_text(raw: Any, limit: int, one_line: bool = False) -> str:
    """Return plain text without control or direction-changing characters."""
    if not isinstance(raw, str):
        raise Refused(400, "bad_request")
    text = unicodedata.normalize("NFC", raw.replace("\r\n", "\n").replace("\r", "\n"))
    if one_line:
        text = " ".join(text.split())
    # U+200D joins emoji. Every other invisible format character is dropped.
    text = "".join(c for c in text if c in "\n\u200d" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Cn"))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > limit:
        raise Refused(400, "too_long")
    return text


def clean_name(raw: Any) -> str:
    name = clean_text(raw, NAME_LENGTH[1], one_line=True)
    if len(name) < NAME_LENGTH[0] or not any(c.isalnum() for c in name):
        raise Refused(400, "bad_name")
    if "".join(c for c in unicodedata.normalize("NFKC", name).casefold() if c.isalnum()) in _RESERVED_NAMES:
        raise Refused(400, "reserved_name")
    if _LINK.search(name):
        raise Refused(400, "no_links")
    return name


class RateLimiter:
    """Counts recent requests per address, in memory only."""

    def __init__(self, limits: dict[str, tuple[int, int]] = LIMITS) -> None:
        self._limits = limits
        self._seen: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, kind: str, who: str) -> None:
        most, seconds = self._limits[kind]
        now = time.monotonic()
        with self._lock:
            if len(self._seen) > 20_000:
                self._forget_old(now)
            times = self._seen.setdefault((kind, who), deque())
            while times and times[0] <= now - seconds:
                times.popleft()
            if len(times) >= most:
                raise Refused(429, "slow_down")
            times.append(now)

    def _forget_old(self, now: float) -> None:
        for key in [k for k, times in self._seen.items() if not times or times[-1] <= now - self._limits[k[0]][1]]:
            del self._seen[key]


class ReviewStore:
    """Every read and write of the review database."""

    def __init__(self, path: Path | str, hold: str = "first") -> None:
        self._hold = hold
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA secure_delete = ON")  # a deleted review leaves nothing in the file
        self._db.executescript(_SCHEMA)
        self._ratings: tuple[bytes, str] | None = None

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def backup(self, target: Path) -> None:
        with self._lock:
            copy = sqlite3.connect(target)
            try:
                self._db.backup(copy)
            finally:
                copy.close()

    # ── For the app ─────────────────────────────────────────────────────────

    def ratings(self) -> tuple[bytes, str]:
        """Return the JSON with every mod's average and count, and its ETag."""
        with self._lock:
            if self._ratings is None:
                rows = self._db.execute(
                    "SELECT mod_id, AVG(stars), COUNT(*) FROM reviews WHERE state != 'hidden' GROUP BY mod_id ORDER BY mod_id"
                )
                mods = {str(mod_id): [round(average, 2), count] for mod_id, average, count in rows}
                body = json.dumps({"mods": mods}, separators=(",", ":")).encode()
                self._ratings = (body, f'"{hashlib.sha256(body).hexdigest()[:20]}"')
            return self._ratings

    def mod_page(self, mod_id: int, key_hash: str = "", offset: int = 0) -> dict[str, Any]:
        with self._lock:
            stars = [0] * 5
            for star, count in self._db.execute(
                "SELECT stars, COUNT(*) FROM reviews WHERE mod_id = ? AND state != 'hidden' GROUP BY stars", (mod_id,)
            ):
                stars[star - 1] = count
            total = sum(stars)
            rows = self._db.execute(
                "SELECT r.*, a.key_hash = ? AS mine FROM reviews r JOIN authors a ON a.id = r.author_id "
                "WHERE mod_id = ? AND state = 'shown' AND text != '' ORDER BY updated DESC, r.id DESC LIMIT ? OFFSET ?",
                (key_hash, mod_id, PAGE_SIZE + 1, offset),
            ).fetchall()
            mine = self._own(key_hash, mod_id)
        return {
            "mod_id": mod_id,
            "average": round(sum((n + 1) * c for n, c in enumerate(stars)) / total, 2) if total else 0,
            "count": total,
            "stars": stars,
            "reviews": [
                {**{k: row[k] for k in ("id", "name", "stars", "text", "lang", "updated")}, "mine": bool(row["mine"])}
                for row in rows[:PAGE_SIZE]
            ],
            "more": len(rows) > PAGE_SIZE,
            "mine": dict(mine[0]) if mine else None,
        }

    def _own(self, key_hash: str, mod_id: int | None = None) -> list[sqlite3.Row]:
        return self._db.execute(
            "SELECT r.id, mod_id, name, stars, text, lang, state, reason, created, updated FROM reviews r "
            "JOIN authors a ON a.id = r.author_id WHERE key_hash = ? AND (? IS NULL OR mod_id = ?) ORDER BY mod_id",
            (key_hash, mod_id, mod_id),
        ).fetchall()

    def own(self, key_hash: str) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(row) for row in self._own(key_hash)]

    def save(self, mod_id: int, key_hash: str, name: str, stars: int, text: str, lang: str) -> dict[str, Any]:
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO authors (key_hash) VALUES (?)", (key_hash,))
            author = self._db.execute("SELECT * FROM authors WHERE key_hash = ?", (key_hash,)).fetchone()
            if author["blocked"]:
                raise Refused(403, "blocked")
            old = self._db.execute(
                "SELECT * FROM reviews WHERE mod_id = ? AND author_id = ?", (mod_id, author["id"])
            ).fetchone()
            state, cleared = self._state_for(author, old, name, text)
            now = _now()
            self._db.execute(
                "INSERT INTO reviews (mod_id, author_id, name, stars, text, lang, state, cleared, created, updated) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (mod_id, author_id) DO UPDATE SET name = excluded.name, "
                "stars = excluded.stars, text = excluded.text, lang = excluded.lang, state = excluded.state, "
                "cleared = excluded.cleared, updated = excluded.updated",
                (mod_id, author["id"], name, stars, text, lang, state, cleared, now, now),
            )
            self._ratings = None
            return dict(self._own(key_hash, mod_id)[0])

    def _state_for(self, author: sqlite3.Row, old: sqlite3.Row | None, name: str, text: str) -> tuple[str, int]:
        """Return the state of a new or changed review, and whether a moderator already read this wording."""
        if old is not None and old["state"] == "hidden":
            return "hidden", 0  # only a moderator brings a hidden review back
        if old is not None and (old["name"], old["text"]) == (name, text):
            return old["state"], old["cleared"]
        if old is not None and old["state"] == "waiting" and self._reports(old["id"]):
            return "waiting", 0  # others reported it, so a moderator looks at it first
        if not text or self._hold == "none" or (self._hold == "first" and author["trusted"]):
            return "shown", 0
        return "waiting", 0

    def _reports(self, review_id: int) -> int:
        return self._db.execute("SELECT COUNT(*) FROM reports WHERE review_id = ?", (review_id,)).fetchone()[0]

    def delete(self, key_hash: str, mod_id: int | None = None) -> int:
        """Delete one or all reviews of an author, and the author when nothing else is left."""
        with self._lock, self._db:
            count = self._db.execute(
                "DELETE FROM reviews WHERE author_id IN (SELECT id FROM authors WHERE key_hash = ?) "
                "AND (? IS NULL OR mod_id = ?)",
                (key_hash, mod_id, mod_id),
            ).rowcount
            self._db.execute(
                "DELETE FROM authors WHERE key_hash = ? AND blocked = 0 AND id NOT IN (SELECT author_id FROM reviews)",
                (key_hash,),
            )
            if mod_id is None:
                self._db.execute("DELETE FROM reports WHERE reporter = ?", (key_hash,))
            self._ratings = None
            return count

    def report(self, review_id: int, key_hash: str, reason: str, note: str) -> None:
        with self._lock, self._db:
            review = self._db.execute(
                "SELECT state, cleared FROM reviews WHERE id = ? AND state = 'shown'", (review_id,)
            ).fetchone()
            if review is None:
                raise Refused(404, "not_found")
            self._db.execute(
                "INSERT OR REPLACE INTO reports VALUES (?, ?, ?, ?, ?)", (review_id, key_hash, reason, note, _now())
            )
            if self._reports(review_id) >= REPORTS_TO_WITHHOLD and not review["cleared"]:
                self._db.execute("UPDATE reviews SET state = 'waiting' WHERE id = ?", (review_id,))

    # ── For the moderator ───────────────────────────────────────────────────

    def queue(self) -> dict[str, list[dict[str, Any]]]:
        """Return the reviews that need a decision, the newest shown ones and the hidden ones."""
        picks = {
            "waiting": "r.state = 'waiting'",
            "reported": "r.state = 'shown' AND r.id IN (SELECT review_id FROM reports)",
            "shown": "r.state = 'shown' AND r.text != '' AND r.id NOT IN (SELECT review_id FROM reports)",
            "hidden": "r.state = 'hidden'",
        }
        with self._lock:
            found: dict[str, list[dict[str, Any]]] = {}
            for name, where in picks.items():
                rows = self._db.execute(
                    f"SELECT r.*, a.blocked FROM reviews r JOIN authors a ON a.id = r.author_id WHERE {where} "
                    "ORDER BY r.updated DESC LIMIT 100"
                ).fetchall()
                found[name] = [
                    {**dict(row), "reports": [dict(r) for r in self._db.execute(
                        "SELECT reason, note, created FROM reports WHERE review_id = ? ORDER BY created", (row["id"],)
                    )]}
                    for row in rows
                ]
            return found

    def moderate(self, review_id: int, action: str, reason: str = "") -> None:
        with self._lock, self._db:
            row = self._db.execute("SELECT author_id FROM reviews WHERE id = ?", (review_id,)).fetchone()
            if row is None:
                raise Refused(404, "not_found")
            if action == "approve":
                self._db.execute("UPDATE reviews SET state = 'shown', reason = '', cleared = 1 WHERE id = ?", (review_id,))
                self._db.execute("UPDATE authors SET trusted = 1, blocked = 0 WHERE id = ?", (row["author_id"],))
            elif action == "hide":
                self._db.execute("UPDATE reviews SET state = 'hidden', reason = ? WHERE id = ?", (reason, review_id))
                self._db.execute("UPDATE authors SET trusted = 0 WHERE id = ?", (row["author_id"],))
            elif action == "block":
                self._db.execute(
                    "UPDATE reviews SET state = 'hidden', reason = ? WHERE author_id = ?", (reason, row["author_id"])
                )
                self._db.execute("UPDATE authors SET trusted = 0, blocked = 1 WHERE id = ?", (row["author_id"],))
            else:
                raise Refused(400, "bad_request")
            self._db.execute("DELETE FROM reports WHERE review_id = ?", (review_id,))
            self._ratings = None


# ── Moderation page ─────────────────────────────────────────────────────────

_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta name="robots" content="noindex"><title>Mod reviews</title><style>
body{{font:16px/1.5 system-ui,sans-serif;background:#0d1b2e;color:#e9eef6;margin:0 auto;padding:24px 16px;max-width:760px}}
h1{{color:#ffc93c}}h2{{margin-top:32px}}article{{background:#152a45;border-radius:10px;padding:14px 16px;margin:12px 0}}
p{{white-space:pre-wrap;overflow-wrap:anywhere;margin:8px 0}}small{{color:#a9b8cc}}a{{color:#ffc93c}}
button,select,input{{font:inherit;padding:8px 14px;border-radius:8px;border:1px solid #3b5679;background:#0d1b2e;color:inherit}}
button.go{{background:#ffc93c;color:#14243a;border:0}}form{{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}}
</style><h1>Mod reviews</h1>{body}</html>"""

_QUEUE_TITLES = {
    "waiting": "Waiting for you",
    "reported": "Reported, still shown",
    "shown": "Newest shown",
    "hidden": "Hidden",
}


def login_page(message: str = "") -> str:
    note = f"<p>{html.escape(message)}</p>" if message else ""
    return _PAGE.format(body=(
        f'{note}<form method="post"><input type="password" name="password" aria-label="Password" '
        'autocomplete="current-password" required autofocus><button class="go">Open</button></form>'
    ))


def queue_page(queue: dict[str, list[dict[str, Any]]]) -> str:
    reasons = "".join(f'<option value="{r}">{r.replace("_", " ")}</option>' for r in REPORT_REASONS)
    parts = []
    for name, title in _QUEUE_TITLES.items():
        parts.append(f"<h2>{title} ({len(queue[name])})</h2>")
        for r in queue[name]:
            reports = "".join(
                f"<p><small>Report: {html.escape(x['reason'])}</small> {html.escape(x['note'])}</p>" for x in r["reports"]
            )
            state = f" · hidden: {html.escape(r['reason'])}" if name == "hidden" else ""
            state += " · author blocked" if r["blocked"] else ""
            approve = "" if name == "shown" else '<button class="go" name="action" value="approve">Show</button>'
            hide = "" if name == "hidden" else (
                f'<select name="reason" aria-label="Reason">{reasons}</select><button name="action" value="hide">Hide</button>'
                '<button name="action" value="block">Hide all by this author and block</button>'
            )
            parts.append(
                f"<article><b>{html.escape(r['name'])}</b> {'★' * r['stars']}{'☆' * (5 - r['stars'])} "
                f'<small><a href="https://www.nexusmods.com/fallout76/mods/{r["mod_id"]}" rel="noreferrer" target="_blank">'
                f"mod {r['mod_id']}</a> · {r['lang']} · {r['updated'][:10]}{state}</small>"
                f"<p>{html.escape(r['text'])}</p>{reports}"
                f'<form method="post"><input type="hidden" name="id" value="{r["id"]}">{approve}{hide}</form></article>'
            )
    return _PAGE.format(body="".join(parts))


# ── HTTP ────────────────────────────────────────────────────────────────────


def client_address(peer: str, forwarded: str) -> str:
    """Return the address to count requests by. Only the local proxy may name another one."""
    try:
        address = ipaddress.ip_address(peer)
        if address.is_loopback and forwarded:
            address = ipaddress.ip_address(forwarded.strip())
    except ValueError:
        return peer
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network((address, 64), strict=False))  # one home has a whole /64
    return str(address)


def make_handler(
    store: ReviewStore,
    limiter: RateLimiter | None = None,
    password: str = "",
    contact: str = "",
) -> type[http.server.BaseHTTPRequestHandler]:
    limits = limiter or RateLimiter()
    sessions: dict[str, float] = {}

    class ReviewHandler(http.server.BaseHTTPRequestHandler):
        server_version = "OwlManager76-Reviews"
        sys_version = ""
        timeout = 15

        def log_message(self, fmt: str, *args) -> None:
            # Without the address: the proxy keeps the access log, this one is for errors.
            print(f"[{_now()}] {fmt % args}", flush=True)

        # ── Replies ─────────────────────────────────────────────────────────

        def _send(self, status: int, body: bytes, ctype: str, headers: dict[str, str] | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for name, value in {"Cache-Control": "no-store", **(headers or {})}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data: Any, status: int = 200) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _html(self, page: str, status: int = 200, headers: dict[str, str] | None = None) -> None:
            self._send(status, page.encode(), "text/html; charset=utf-8", {
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                                           "frame-ancestors 'none'; base-uri 'none'",
                "Referrer-Policy": "same-origin",
                **(headers or {}),
            })

        # ── Requests ────────────────────────────────────────────────────────

        def _who(self) -> str:
            return client_address(self.client_address[0], self.headers.get("X-Real-IP", ""))

        def _key_hash(self, required: bool = True) -> str:
            scheme, _, key = self.headers.get("Authorization", "").partition(" ")
            if scheme == "Bearer" and _KEY.fullmatch(key):
                return hashlib.sha256(key.encode()).hexdigest()
            if required:
                raise Refused(401, "bad_key")
            return ""

        def _read_body(self) -> bytes:
            raw = self.headers.get("Content-Length") or "0"
            if not re.fullmatch(r"\d{1,9}", raw, re.ASCII):
                raise Refused(400, "bad_request")
            if int(raw) > MAX_BODY:
                raise Refused(413, "too_long")
            return self.rfile.read(int(raw))

        def _json_body(self) -> dict[str, Any]:
            try:
                data = json.loads(self._body)
            except (ValueError, RecursionError):
                raise Refused(400, "bad_request") from None
            if not isinstance(data, dict):
                raise Refused(400, "bad_request")
            return data

        def _handle(self) -> None:
            try:
                # Read first: a reply sent over unread data can reach the other side as a broken connection.
                self._body = self._read_body()
                url = urllib.parse.urlsplit(self.path)
                self._route(self.command, url.path, urllib.parse.parse_qs(url.query))
            except Refused as exc:
                self._json({"error": exc.reason}, exc.status)
            except (ConnectionError, TimeoutError):
                self.close_connection = True
            except Exception as exc:
                self.log_message("%s %s failed: %r", self.command, self.path.split("?")[0], exc)
                self._json({"error": "server_error"}, 500)

        do_GET = do_PUT = do_POST = do_DELETE = _handle

        def _route(self, method: str, path: str, query: dict[str, list[str]]) -> None:
            if path == f"{PREFIX}/health" and method == "GET":
                self._json({"status": "ok", "service": "OwlManager76-Reviews"})
                return
            if path == f"{PREFIX}/moderate" and password:
                self._moderate(method)
                return
            who = self._who()
            limits.check("read" if method == "GET" else "report" if method == "POST" else "write", who)
            if method != "GET":
                limits.check("all", "")
            if path == f"{PREFIX}/ratings" and method == "GET":
                body, etag = store.ratings()
                cache = {"ETag": etag, "Cache-Control": "public, max-age=300"}
                if self.headers.get("If-None-Match") == etag:
                    self._send(304, b"", "application/json", cache)
                else:
                    self._send(200, body, "application/json; charset=utf-8", cache)
                return
            if path == f"{PREFIX}/about" and method == "GET":
                self._json({"contact": contact})
                return
            if path == f"{PREFIX}/mine" and method in ("GET", "DELETE"):
                key_hash = self._key_hash()
                self._json({"reviews": store.own(key_hash)} if method == "GET" else {"deleted": store.delete(key_hash)})
                return
            match = re.fullmatch(rf"{PREFIX}/(mods|report)/([1-9]\d{{0,8}})", path, re.ASCII)
            if match and match[1] == "mods" and int(match[2]) <= MAX_MOD_ID:
                self._mod(method, int(match[2]), query)
                return
            if match and match[1] == "report" and method == "POST":
                key_hash, data = self._key_hash(), self._json_body()
                if data.get("reason") not in REPORT_REASONS:
                    raise Refused(400, "bad_request")
                store.report(int(match[2]), key_hash, data["reason"], clean_text(data.get("note", ""), MAX_NOTE))
                self._json({"reported": True})
                return
            raise Refused(404, "not_found")

        def _mod(self, method: str, mod_id: int, query: dict[str, list[str]]) -> None:
            if method == "GET":
                offset = query.get("offset", ["0"])[0]
                if not re.fullmatch(r"\d{1,6}", offset, re.ASCII):
                    raise Refused(400, "bad_request")
                self._json(store.mod_page(mod_id, self._key_hash(required=False), int(offset)))
            elif method == "DELETE":
                self._json({"deleted": store.delete(self._key_hash(), mod_id)})
            elif method == "PUT":
                key_hash, data = self._key_hash(), self._json_body()
                stars = data.get("stars")
                if type(stars) is not int or not 1 <= stars <= 5:
                    raise Refused(400, "bad_stars")
                text = clean_text(data.get("text", ""), MAX_TEXT)
                if _LINK.search(text):
                    raise Refused(400, "no_links")
                lang = data.get("lang") if data.get("lang") in LANGUAGES else "en"
                self._json(store.save(mod_id, key_hash, clean_name(data.get("name", "")), stars, text, lang))
            else:
                raise Refused(404, "not_found")

        # ── Moderation ──────────────────────────────────────────────────────

        def _signed_in(self) -> bool:
            now = time.time()
            for token in [t for t, until in list(sessions.items()) if until < now]:
                sessions.pop(token, None)
            match = re.search(r"(?:^|;\s*)review_session=([\w-]+)", self.headers.get("Cookie", ""))
            return bool(match) and match[1] in sessions

        def _moderate(self, method: str) -> None:
            if method == "GET":
                self._html(queue_page(store.queue()) if self._signed_in() else login_page())
                return
            if method != "POST":
                raise Refused(404, "not_found")
            origin = urllib.parse.urlsplit(self.headers.get("Origin", "")).netloc
            if origin != self.headers.get("Host", ""):
                raise Refused(403, "bad_request")
            fields = urllib.parse.parse_qs(self._body.decode("utf-8", "replace"))
            headers = {"Location": f"{PREFIX}/moderate"}
            if self._signed_in():
                review_id, reason = fields.get("id", [""])[0], fields.get("reason", ["other"])[0]
                if not re.fullmatch(r"\d{1,12}", review_id, re.ASCII) or reason not in REPORT_REASONS:
                    raise Refused(400, "bad_request")
                store.moderate(int(review_id), fields.get("action", [""])[0], reason)
            else:
                try:
                    limits.check("login", self._who())
                except Refused:
                    self._html(login_page("Too many tries. Wait 15 minutes."), 429)
                    return
                if not hmac.compare_digest(fields.get("password", [""])[0].encode(), password.encode()):
                    self._html(login_page("Wrong password."), 403)
                    return
                token = secrets.token_urlsafe(32)
                sessions[token] = time.time() + SESSION_HOURS * 3600
                headers["Set-Cookie"] = (
                    f"review_session={token}; Path={PREFIX}/moderate; Max-Age={SESSION_HOURS * 3600}; "
                    "HttpOnly; Secure; SameSite=Strict"
                )
            self._html("", 303, headers)

    return ReviewHandler


class ReviewHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64


# ── Daily backup ────────────────────────────────────────────────────────────


def back_up_if_due(store: ReviewStore, folder: Path) -> Path | None:
    """Write today's copy once, and delete all but the newest copies."""
    target = folder / f"reviews-{_now()[:10]}.sqlite3"
    if target.exists():
        return None
    folder.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    part.unlink(missing_ok=True)
    store.backup(part)
    part.replace(target)
    for old in sorted(folder.glob("reviews-*.sqlite3"))[:-BACKUPS_KEPT]:
        old.unlink()
    return target


def _backup_loop(store: ReviewStore, folder: Path) -> None:
    while True:
        try:
            back_up_if_due(store, folder)
        except (OSError, sqlite3.Error) as exc:
            print(f"[{_now()}] Backup failed: {exc!r}", flush=True)
        time.sleep(3600)


def main() -> None:
    ap = argparse.ArgumentParser(description="OwlManager76 mod review server")
    ap.add_argument("--bind", default="127.0.0.1", help="Bind address (default: 127.0.0.1, for the Nginx proxy)")
    ap.add_argument("--port", type=int, default=25565, help="Port (default: 25565)")
    ap.add_argument("--db", type=Path, required=True, help="SQLite file, made when it is missing")
    ap.add_argument("--backup-dir", type=Path, help=f"Folder for a daily copy, the newest {BACKUPS_KEPT} are kept")
    ap.add_argument(
        "--hold", choices=HOLD_CHOICES, default="first",
        help="Texts that wait for the moderator: each author's first (default), all, or none",
    )
    args = ap.parse_args()

    password = os.getenv("OWLMANAGER_REVIEW_PASSWORD", "")
    if password and len(password) < 12:
        raise SystemExit("OWLMANAGER_REVIEW_PASSWORD needs at least 12 characters.")
    store = ReviewStore(args.db, args.hold)
    if args.backup_dir:
        threading.Thread(target=_backup_loop, args=(store, args.backup_dir), daemon=True).start()
    handler = make_handler(store, password=password, contact=os.getenv("OWLMANAGER_REVIEW_CONTACT", "").strip())
    server = ReviewHTTPServer((args.bind, args.port), handler)
    print(f"Reviews on http://{args.bind}:{args.port}{PREFIX} (moderation page {'on' if password else 'off'})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        store.close()


if __name__ == "__main__":
    main()
