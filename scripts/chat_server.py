"""Hardened pure-stdlib encrypted chat backend for OwlManager76 (SQLite WAL + rate limits + at-rest encryption).

Run behind Nginx TLS termination on 127.0.0.1:25565:
    OWL_CHAT_AT_REST_KEY=<hex> python3 scripts/chat_server.py --db /var/lib/owlmanager76-chat/chat.db
"""

from __future__ import annotations

import argparse
import collections
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

# Support running both from repo root (scripts/chat_server.py) and standalone (/opt/owlmanager76-chat/).
_HERE = Path(__file__).resolve().parent
if (_HERE / "chat_crypto.py").is_file():
    sys.path.insert(0, str(_HERE))
elif (_HERE.parent / "owlmanager76" / "chat_crypto.py").is_file():
    sys.path.insert(0, str(_HERE.parent / "owlmanager76"))

import chat_crypto  # noqa: E402

ROOM_RE = re.compile(r"^[a-z0-9_-]{2,32}$")
NICK_RE = re.compile(r"^[A-Za-z0-9_.-]{2,24}$")
B64_RE = re.compile(r"^[A-Za-z0-9+/=_-]+$")

MAX_BODY_BYTES = 8192
MAX_CIPHERTEXT_B64 = 4096
MAX_MESSAGES_PER_ROOM = 250
RETENTION_SECONDS = 7 * 24 * 3600
AT_REST_ROOM = "__at_rest__"
ALLOWED_ORIGIN = "https://f76.online"


class SlidingWindowLimiter:
    """Thread-safe per-key sliding-window rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, collections.deque[float]] = {}

    def allow(self, key: str, max_hits: int, window_sec: float) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_sec
        with self._lock:
            dq = self._buckets.get(key)
            if dq is None:
                dq = collections.deque()
                self._buckets[key] = dq
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= max_hits:
                retry = max(1, int(dq[0] + window_sec - now) + 1)
                return False, retry
            dq.append(now)
            # Periodic light sweep so map stays bounded
            if len(self._buckets) > 4096:
                stale = [k for k, v in self._buckets.items() if not v or v[-1] <= cutoff]
                for k in stale[:1024]:
                    self._buckets.pop(k, None)
            return True, 0


class ChatStore:
    """SQLite WAL store with server-side at-rest encryption wrapping each E2E envelope."""

    def __init__(self, db_path: Path, at_rest_key: str) -> None:
        self._db_path = db_path
        self._at_rest_key = at_rest_key
        self._lock = threading.Lock()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room TEXT NOT NULL,
                nick TEXT NOT NULL,
                wrapped_json TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
            """
        )
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_room_id ON messages(room, id);")
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _wrap(self, payload: dict[str, Any]) -> str:
        raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=True)
        env = chat_crypto.encrypt_message(raw, self._at_rest_key, AT_REST_ROOM)
        return json.dumps(env, separators=(",", ":"))

    def _unwrap(self, wrapped_json: str) -> dict[str, Any] | None:
        try:
            env = json.loads(wrapped_json)
            raw = chat_crypto.decrypt_message(env, self._at_rest_key, AT_REST_ROOM)
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def append(self, room: str, nick: str, envelope: dict[str, Any]) -> dict[str, Any]:
        now_ts = int(time.time())
        wrapped = self._wrap(envelope)
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO messages (room, nick, wrapped_json, created_at) VALUES (?, ?, ?, ?)",
                (room, nick, wrapped, now_ts),
            )
            msg_id = int(cur.lastrowid)
            # Prune old messages & cap room history
            self._conn.execute("DELETE FROM messages WHERE created_at < ?", (now_ts - RETENTION_SECONDS,))
            self._conn.execute(
                """
                DELETE FROM messages WHERE room = ? AND id NOT IN (
                    SELECT id FROM messages WHERE room = ? ORDER BY id DESC LIMIT ?
                )
                """,
                (room, room, MAX_MESSAGES_PER_ROOM),
            )
            self._conn.commit()
        return {"id": msg_id, "room": room, "nick": nick, "ts": now_ts, "payload": envelope}

    def fetch(self, room: str, after_id: int = 0, limit: int = 50) -> list[dict[str, Any]]:
        lim = max(1, min(100, int(limit)))
        with self._lock:
            if after_id > 0:
                rows = self._conn.execute(
                    "SELECT id, room, nick, wrapped_json, created_at FROM messages WHERE room = ? AND id > ? ORDER BY id ASC LIMIT ?",
                    (room, int(after_id), lim),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT id, room, nick, wrapped_json, created_at FROM messages WHERE room = ? ORDER BY id DESC LIMIT ?",
                    (room, lim),
                ).fetchall()
                rows.reverse()
        out: list[dict[str, Any]] = []
        for mid, rm, nk, wj, ts in rows:
            payload = self._unwrap(wj)
            if payload is None:
                continue
            out.append({"id": int(mid), "room": rm, "nick": nk, "ts": int(ts), "payload": payload})
        return out

    def stats(self) -> tuple[int, int]:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*), COUNT(DISTINCT room) FROM messages").fetchone()
            return (int(row[0] or 0), int(row[1] or 0))


def _validate_envelope(payload: Any) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    if set(payload.keys()) != {"v", "n", "c", "t"} or payload.get("v") != 1:
        return None
    n, c, t = payload.get("n"), payload.get("c"), payload.get("t")
    if not all(isinstance(x, str) for x in (n, c, t)):
        return None
    if not (16 <= len(n) <= 40) or not (1 <= len(c) <= MAX_CIPHERTEXT_B64) or not (32 <= len(t) <= 64):
        return None
    if not (B64_RE.match(n) and B64_RE.match(c) and B64_RE.match(t)):
        return None
    return {"v": 1, "n": n, "c": c, "t": t}


def make_handler(store: ChatStore, limiter: SlidingWindowLimiter, allowed_origin: str = ALLOWED_ORIGIN):
    class ChatHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            sys.stderr.write(f"[{ts}] {self.client_address[0]} {fmt % args}\n")

        def _client_ip(self) -> str:
            xff = self.headers.get("X-Real-IP") or self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            return xff or self.client_address[0]

        def _send_json(self, code: int, obj: dict[str, Any], extra_headers: dict[str, str] | None = None) -> None:
            body = json.dumps(obj, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Access-Control-Allow-Origin", allowed_origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self) -> None:
            self._send_json(204, {})

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/")
            if path in ("/api/chat/health", "/health"):
                total, rooms = store.stats()
                self._send_json(200, {"ok": True, "version": 1, "messages": total, "rooms": rooms})
                return

            if path == "/api/chat/messages":
                ip = self._client_ip()
                ok, retry = limiter.allow(f"poll:{ip}", 60, 60.0)
                if not ok:
                    self._send_json(429, {"ok": False, "error": "rate_limited"}, {"Retry-After": str(retry)})
                    return
                qs = urllib.parse.parse_qs(parsed.query)
                room = (qs.get("room", [chat_crypto.DEFAULT_LOBBY_ROOM])[0] or "").strip().lower()
                if not ROOM_RE.match(room):
                    self._send_json(400, {"ok": False, "error": "invalid_room"})
                    return
                try:
                    after_id = max(0, int(qs.get("after", ["0"])[0]))
                    limit = max(1, min(100, int(qs.get("limit", ["50"])[0])))
                except ValueError:
                    self._send_json(400, {"ok": False, "error": "invalid_query"})
                    return
                msgs = store.fetch(room, after_id=after_id, limit=limit)
                self._send_json(200, {"ok": True, "room": room, "messages": msgs})
                return

            self._send_json(404, {"ok": False, "error": "not_found"})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path.rstrip("/") != "/api/chat/messages":
                self._send_json(404, {"ok": False, "error": "not_found"})
                return

            ip = self._client_ip()
            ok_burst, retry_b = limiter.allow(f"post_burst:{ip}", 5, 10.0)
            ok_sust, retry_s = limiter.allow(f"post_sust:{ip}", 20, 60.0)
            if not ok_burst or not ok_sust:
                self._send_json(
                    429,
                    {"ok": False, "error": "rate_limited"},
                    {"Retry-After": str(max(retry_b, retry_s))},
                )
                return

            try:
                content_len = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(400, {"ok": False, "error": "invalid_length"})
                return
            if content_len <= 0:
                self._send_json(400, {"ok": False, "error": "empty_body"})
                return
            if content_len > MAX_BODY_BYTES:
                self._send_json(413, {"ok": False, "error": "payload_too_large"})
                return

            raw = self.rfile.read(content_len)
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(400, {"ok": False, "error": "invalid_json"})
                return
            if not isinstance(data, dict):
                self._send_json(400, {"ok": False, "error": "invalid_json"})
                return

            room = str(data.get("room") or "").strip().lower()
            nick = str(data.get("nick") or "").strip()
            if not ROOM_RE.match(room):
                self._send_json(400, {"ok": False, "error": "invalid_room"})
                return
            if not NICK_RE.match(nick):
                self._send_json(400, {"ok": False, "error": "invalid_nick"})
                return
            ok_nick, retry_n = limiter.allow(f"nick:{nick.lower()}", 20, 60.0)
            if not ok_nick:
                self._send_json(429, {"ok": False, "error": "rate_limited"}, {"Retry-After": str(retry_n)})
                return

            env = _validate_envelope(data.get("payload"))
            if env is None:
                self._send_json(400, {"ok": False, "error": "invalid_envelope"})
                return

            saved = store.append(room, nick, env)
            self._send_json(201, {"ok": True, "message": saved})

    return ChatHandler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OwlManager76 encrypted chat backend server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=25565)
    parser.add_argument("--db", default="/var/lib/owlmanager76-chat/chat.db")
    parser.add_argument("--origin", default=ALLOWED_ORIGIN)
    args = parser.parse_args(argv)

    at_rest_key = os.getenv("OWL_CHAT_AT_REST_KEY", "").strip()
    if not at_rest_key:
        at_rest_key = secrets.token_hex(32)
        print("WARN: OWL_CHAT_AT_REST_KEY unset; using ephemeral key (messages unreadable after restart).", file=sys.stderr)

    # Constant-time sanity compare avoids accidental blank env keys
    if hmac.compare_digest(at_rest_key, ""):
        return 1

    store = ChatStore(Path(args.db), at_rest_key)
    limiter = SlidingWindowLimiter()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(store, limiter, allowed_origin=args.origin))
    print(f"OwlManager76 chat server listening on http://{args.host}:{args.port} (db={args.db})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        store.close()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
