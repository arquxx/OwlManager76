"""Hardened pure-stdlib encrypted chat backend for OwlManager76.

Features:
- SQLite WAL storage with server-side at-rest double encryption wrapping each E2E envelope
- Trusted-proxy IP extraction (only honors X-Real-IP / X-Forwarded-For from loopback)
- Nonce replay protection per room (HTTP 409 Conflict)
- Sliding-window rate limiting per IP & nickname
- Optional pure-stdlib Auth0 OIDC / RS256 JWKS Bearer JWT verification (zero external deps)

Run behind Nginx TLS termination on 127.0.0.1:25565:
    OWL_CHAT_AT_REST_KEY=<hex> python3 scripts/chat_server.py --db /var/lib/owlmanager76-chat/chat.db
Optional Auth0 env vars:
    AUTH0_DOMAIN=your-tenant.us.auth0.com
    AUTH0_CLIENT_ID=<spa/native client id>
    AUTH0_AUDIENCE=<api identifier>
    AUTH0_REQUIRED=0  # set to 1 to require Bearer token on POST
"""

from __future__ import annotations

import argparse
import base64
import collections
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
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
DOMAIN_RE = re.compile(r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$")

MAX_BODY_BYTES = 8192
MAX_CIPHERTEXT_B64 = 4096
MAX_MESSAGES_PER_ROOM = 250
RETENTION_SECONDS = 7 * 24 * 3600
AT_REST_ROOM = "__at_rest__"
ALLOWED_ORIGIN = "https://f76.online"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1"})
_SHA256_DIGEST_INFO_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")
_CLOCK_SKEW_SECONDS = 30
_JWKS_TTL_SECONDS = 3600


class ReplayError(Exception):
    """Raised when a client reuses a message nonce within the same room."""


class AuthError(Exception):
    """Raised when a Bearer JWT fails Auth0 RS256 verification."""


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * ((4 - len(segment) % 4) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def _verify_rs256_signature(signing_input: bytes, signature: bytes, n_bytes: bytes, e_bytes: bytes) -> bool:
    """Verify RSASSA-PKCS1-v1_5 SHA-256 signature using pure Python arithmetic."""
    n = int.from_bytes(n_bytes, "big")
    e = int.from_bytes(e_bytes, "big")
    if n <= 0 or e <= 1 or (e & 1) == 0:
        return False
    k = (n.bit_length() + 7) // 8
    if len(signature) != k:
        return False
    s = int.from_bytes(signature, "big")
    if not (0 <= s < n):
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    digest_info = _SHA256_DIGEST_INFO_PREFIX + hashlib.sha256(signing_input).digest()
    pad_len = k - len(digest_info) - 3
    if pad_len < 8:
        return False
    expected = b"\x00\x01" + (b"\xff" * pad_len) + b"\x00" + digest_info
    return hmac.compare_digest(em, expected)


class Auth0Verifier:
    """Pure-stdlib Auth0 RS256 JWKS verifier (zero external dependencies)."""

    def __init__(
        self,
        domain: str = "",
        client_id: str = "",
        audience: str = "",
        required: bool = False,
        *,
        static_jwks: dict[str, Any] | None = None,
    ) -> None:
        clean_domain = (domain or "").strip().lower()
        self.domain = clean_domain if DOMAIN_RE.match(clean_domain) else ""
        self.client_id = (client_id or "").strip()
        self.audience = (audience or "").strip()
        self.required = bool(required) and self.enabled
        self._static_jwks = static_jwks
        self._jwks_lock = threading.Lock()
        self._jwks_keys: dict[str, dict[str, Any]] = {}
        self._jwks_fetched_at = 0.0
        if static_jwks is not None:
            self._load_jwks_dict(static_jwks)

    @property
    def enabled(self) -> bool:
        return bool(self.domain and self.audience)

    def public_config(self) -> dict[str, Any]:
        return {
            "ok": True,
            "enabled": self.enabled,
            "domain": self.domain if self.enabled else "",
            "clientId": self.client_id if self.enabled else "",
            "audience": self.audience if self.enabled else "",
            "required": self.required,
        }

    def _load_jwks_dict(self, jwks: dict[str, Any]) -> None:
        keys: dict[str, dict[str, Any]] = {}
        for item in jwks.get("keys") or []:
            if not isinstance(item, dict):
                continue
            if item.get("kty") == "RSA" and item.get("kid") and item.get("n") and item.get("e"):
                keys[str(item["kid"])] = item
        self._jwks_keys = keys
        self._jwks_fetched_at = time.monotonic()

    def _fetch_jwks(self) -> None:
        if self._static_jwks is not None or not self.domain:
            return
        url = f"https://{self.domain}/.well-known/jwks.json"
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "OwlManager76-Chat/1"})
        try:
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                raw = resp.read(256 * 1024)
            data = json.loads(raw.decode("utf-8"))
        except (urllib.error.URLError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise AuthError("Unable to retrieve identity provider signing keys.") from exc
        if not isinstance(data, dict):
            raise AuthError("Malformed JWKS response.")
        with self._jwks_lock:
            self._load_jwks_dict(data)

    def _get_jwk(self, kid: str) -> dict[str, Any]:
        with self._jwks_lock:
            stale = (time.monotonic() - self._jwks_fetched_at) > _JWKS_TTL_SECONDS
            key = self._jwks_keys.get(kid)
        if (key is None or stale) and self._static_jwks is None:
            self._fetch_jwks()
            with self._jwks_lock:
                key = self._jwks_keys.get(kid)
        if key is None:
            raise AuthError("Unknown token signing key.")
        return key

    def verify_bearer(self, token: str) -> dict[str, Any]:
        if not self.enabled:
            raise AuthError("Auth0 verification is not configured.")
        parts = (token or "").strip().split(".")
        if len(parts) != 3:
            raise AuthError("Malformed JWT structure.")
        h_b64, p_b64, s_b64 = parts
        try:
            header = json.loads(_b64url_decode(h_b64).decode("utf-8"))
            claims = json.loads(_b64url_decode(p_b64).decode("utf-8"))
            sig = _b64url_decode(s_b64)
        except Exception as exc:
            raise AuthError("Malformed JWT encoding.") from exc
        if not isinstance(header, dict) or not isinstance(claims, dict):
            raise AuthError("Invalid JWT object.")
        # Strictly require RS256 (blocks alg=none, HS256 confusion, etc.)
        if header.get("alg") != "RS256":
            raise AuthError("Unsupported JWT algorithm.")
        kid = str(header.get("kid") or "").strip()
        if not kid:
            raise AuthError("Missing JWT key identifier.")

        jwk = self._get_jwk(kid)
        try:
            n_bytes = _b64url_decode(str(jwk["n"]))
            e_bytes = _b64url_decode(str(jwk["e"]))
        except Exception as exc:
            raise AuthError("Malformed JWK parameters.") from exc

        signing_input = f"{h_b64}.{p_b64}".encode("ascii")
        if not _verify_rs256_signature(signing_input, sig, n_bytes, e_bytes):
            raise AuthError("Invalid JWT signature.")

        expected_iss = f"https://{self.domain}/"
        if claims.get("iss") != expected_iss:
            raise AuthError("Invalid token issuer.")

        aud = claims.get("aud")
        aud_list = [aud] if isinstance(aud, str) else (aud if isinstance(aud, list) else [])
        if self.audience not in aud_list:
            raise AuthError("Invalid token audience.")

        now = time.time()
        exp = claims.get("exp")
        if not isinstance(exp, (int, float)) or exp <= now - _CLOCK_SKEW_SECONDS:
            raise AuthError("Token expired.")
        nbf = claims.get("nbf")
        if nbf is not None and (not isinstance(nbf, (int, float)) or nbf > now + _CLOCK_SKEW_SECONDS):
            raise AuthError("Token not yet valid.")

        sub = str(claims.get("sub") or "").strip()
        if not sub:
            raise AuthError("Missing token subject.")
        return claims


def auth0_verifier_from_env() -> Auth0Verifier:
    req_raw = os.getenv("AUTH0_REQUIRED", "0").strip().lower()
    required = req_raw in ("1", "true", "yes")
    return Auth0Verifier(
        domain=os.getenv("AUTH0_DOMAIN", ""),
        client_id=os.getenv("AUTH0_CLIENT_ID", ""),
        audience=os.getenv("AUTH0_AUDIENCE", ""),
        required=required,
    )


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
            if len(self._buckets) > 4096:
                stale = [k for k, v in self._buckets.items() if not v or v[-1] <= cutoff]
                for k in stale[:1024]:
                    self._buckets.pop(k, None)
            return True, 0


class ChatStore:
    """SQLite WAL store with server-side at-rest encryption, replay protection, and verified flags."""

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
                created_at INTEGER NOT NULL,
                nonce TEXT,
                verified INTEGER NOT NULL DEFAULT 0,
                auth_sub TEXT NOT NULL DEFAULT ''
            )
            """
        )
        # Auto-migrate older databases cleanly
        cols = {row[1] for row in self._conn.execute("PRAGMA table_info(messages)").fetchall()}
        if "nonce" not in cols:
            self._conn.execute("ALTER TABLE messages ADD COLUMN nonce TEXT;")
        if "verified" not in cols:
            self._conn.execute("ALTER TABLE messages ADD COLUMN verified INTEGER NOT NULL DEFAULT 0;")
        if "auth_sub" not in cols:
            self._conn.execute("ALTER TABLE messages ADD COLUMN auth_sub TEXT NOT NULL DEFAULT '';")
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_room_id ON messages(room, id);")
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_room_nonce ON messages(room, nonce);")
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

    def append(
        self,
        room: str,
        nick: str,
        envelope: dict[str, Any],
        *,
        verified: bool = False,
        auth_sub: str = "",
    ) -> dict[str, Any]:
        now_ts = int(time.time())
        nonce = str(envelope.get("n") or "")
        wrapped = self._wrap(envelope)
        ver_int = 1 if verified else 0
        sub_clean = (auth_sub or "")[:128]
        with self._lock:
            if nonce:
                dup = self._conn.execute(
                    "SELECT 1 FROM messages WHERE room = ? AND nonce = ? LIMIT 1",
                    (room, nonce),
                ).fetchone()
                if dup is not None:
                    raise ReplayError("Duplicate message nonce detected.")
            cur = self._conn.execute(
                "INSERT INTO messages (room, nick, wrapped_json, created_at, nonce, verified, auth_sub) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (room, nick, wrapped, now_ts, nonce or None, ver_int, sub_clean),
            )
            msg_id = int(cur.lastrowid)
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
        return {
            "id": msg_id,
            "room": room,
            "nick": nick,
            "ts": now_ts,
            "payload": envelope,
            "verified": bool(ver_int),
        }

    def fetch(self, room: str, after_id: int = 0, limit: int = 50) -> list[dict[str, Any]]:
        lim = max(1, min(100, int(limit)))
        with self._lock:
            if after_id > 0:
                rows = self._conn.execute(
                    "SELECT id, room, nick, wrapped_json, created_at, verified FROM messages "
                    "WHERE room = ? AND id > ? ORDER BY id ASC LIMIT ?",
                    (room, int(after_id), lim),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT id, room, nick, wrapped_json, created_at, verified FROM messages "
                    "WHERE room = ? ORDER BY id DESC LIMIT ?",
                    (room, lim),
                ).fetchall()
                rows.reverse()
        out: list[dict[str, Any]] = []
        for mid, rm, nk, wj, ts, ver in rows:
            payload = self._unwrap(wj)
            if payload is None:
                continue
            out.append(
                {
                    "id": int(mid),
                    "room": rm,
                    "nick": nk,
                    "ts": int(ts),
                    "payload": payload,
                    "verified": bool(ver),
                }
            )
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


def make_handler(
    store: ChatStore,
    limiter: SlidingWindowLimiter,
    allowed_origin: str = ALLOWED_ORIGIN,
    verifier: Auth0Verifier | None = None,
):
    auth_verifier = verifier if verifier is not None else Auth0Verifier()

    class ChatHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            sys.stderr.write(f"[{ts}] {self.client_address[0]} {fmt % args}\n")

        def _client_ip(self) -> str:
            remote = self.client_address[0]
            if remote in LOOPBACK_HOSTS:
                xff = self.headers.get("X-Real-IP") or self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
                if xff:
                    return xff
            return remote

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
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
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
                self._send_json(
                    200,
                    {"ok": True, "version": 2, "messages": total, "rooms": rooms, "auth0Enabled": auth_verifier.enabled},
                )
                return

            if path == "/api/chat/auth-config":
                self._send_json(200, auth_verifier.public_config())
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

            # Optional or required Auth0 RS256 Bearer verification
            verified = False
            auth_sub = ""
            auth_hdr = (self.headers.get("Authorization") or "").strip()
            if auth_hdr:
                if not auth_hdr.lower().startswith("bearer "):
                    self._send_json(401, {"ok": False, "error": "invalid_authorization_header"})
                    return
                token = auth_hdr[7:].strip()
                if auth_verifier.enabled:
                    try:
                        claims = auth_verifier.verify_bearer(token)
                        verified = True
                        auth_sub = str(claims.get("sub") or "")
                    except AuthError:
                        self._send_json(401, {"ok": False, "error": "invalid_token"})
                        return
                elif auth_verifier.required:
                    self._send_json(401, {"ok": False, "error": "auth_unavailable"})
                    return
            elif auth_verifier.required:
                self._send_json(401, {"ok": False, "error": "authentication_required"})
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

            try:
                saved = store.append(room, nick, env, verified=verified, auth_sub=auth_sub)
            except ReplayError:
                self._send_json(409, {"ok": False, "error": "replay_detected"})
                return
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

    if hmac.compare_digest(at_rest_key, ""):
        return 1

    store = ChatStore(Path(args.db), at_rest_key)
    limiter = SlidingWindowLimiter()
    verifier = auth0_verifier_from_env()
    server = ThreadingHTTPServer(
        (args.host, args.port),
        make_handler(store, limiter, allowed_origin=args.origin, verifier=verifier),
    )
    print(
        f"OwlManager76 chat server listening on http://{args.host}:{args.port} "
        f"(db={args.db}, auth0={'enabled' if verifier.enabled else 'off'})",
        flush=True,
    )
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
