"""Encrypted Owl Chat client: F76 nickname detection, Discord-like Markdown, emojis, Auth0 PKCE & HTTPS transport."""

from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import hmac
import html
import http.server
import json
import os
import re
import secrets
import shutil
import threading
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from . import chat_crypto, net
from .config import discover_steam_libraries
from .net import NetError

ROOM_RE = re.compile(r"^[a-z0-9_-]{2,32}$")
NICK_RE = re.compile(r"^[A-Za-z0-9_.-]{2,24}$")
DOMAIN_RE = re.compile(r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$")

EMOJI_MAP: dict[str, str] = {
    ":owl:": "🦉",
    ":vault:": "☢️",
    ":nuka:": "🥤",
    ":rad:": "☢️",
    ":fire:": "🔥",
    ":heart:": "❤️",
    ":sparkles:": "✨",
    ":thumbsup:": "👍",
    ":thumbsdown:": "👎",
    ":gg:": "🏆",
    ":skull:": "💀",
    ":star:": "⭐",
    ":smile:": "😄",
    ":laugh:": "😂",
    ":wink:": "😉",
    ":cry:": "😢",
    ":cool:": "😎",
    ":rocket:": "🚀",
    ":wrench:": "🔧",
    ":shield:": "🛡️",
    ":warn:": "⚠️",
    ":check:": "✅",
    ":cross:": "❌",
    ":cat:": "🐱",
    ":party:": "🎉",
    ":coffee:": "☕",
    ":eyes:": "👀",
    ":wave:": "👋",
    ":zap:": "⚡",
    ":lock:": "🔒",
    ":camera:": "📸",
    ":crown:": "👑",
    ":gem:": "💎",
    ":ghost:": "👻",
}

_SHORTCODE_RE = re.compile(r":[a-z0-9_]+:")
_URL_RE = re.compile(r"(https://[^\s<>&\"']+)")
_CODE_RE = re.compile(r"`([^`\n]+)`")
_BOLD_RE = re.compile(r"\*\*([^\*\n]+)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^\*\n]+)\*(?!\*)")
_STRIKE_RE = re.compile(r"~~([^~\n]+)~~")


class ChatError(RuntimeError):
    """User-facing chat API or validation error."""


@dataclass(frozen=True)
class ChatMessage:
    id: int
    room: str
    nick: str
    ts: int
    text: str
    decrypted: bool = True
    verified: bool = False

    @property
    def time_label(self) -> str:
        try:
            return _dt.datetime.fromtimestamp(self.ts).strftime("%H:%M")
        except (OSError, OverflowError, ValueError):
            return "--:--"


@dataclass(frozen=True)
class Auth0Config:
    enabled: bool = False
    domain: str = ""
    client_id: str = ""
    audience: str = ""
    required: bool = False


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE (verifier, S256 challenge) pair."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def login_auth0_pkce_loopback(cfg: Auth0Config, timeout: float = 120.0) -> str:
    """Authenticate a desktop user with Auth0 Authorization Code + PKCE via loopback redirect.

    Returns the access token string (caller MUST keep it strictly in memory).
    """
    from .system_tools import safe_open_url

    if not cfg.enabled or not DOMAIN_RE.match(cfg.domain) or not cfg.client_id or not cfg.audience:
        raise ChatError("Auth0 sign-in is not configured on this server.")

    verifier, challenge = generate_pkce_pair()
    expected_state = secrets.token_urlsafe(24)
    result_box: dict[str, str] = {}
    done_ev = threading.Event()

    class _CallbackHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, _fmt: str, *_args: object) -> None:
            return

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            qs = urllib.parse.parse_qs(parsed.query)
            err = (qs.get("error", [""])[0] or "").strip()
            code = (qs.get("code", [""])[0] or "").strip()
            st = (qs.get("state", [""])[0] or "").strip()
            if err:
                result_box["error"] = f"Sign-in cancelled or denied ({err})."
                body = b"<!doctype html><html><body><h2>OwlManager76</h2><p>Sign-in cancelled. You may close this tab.</p></body></html>"
                status = 400
            elif not code or not hmac.compare_digest(st, expected_state):
                result_box["error"] = "OAuth state mismatch or missing authorization code."
                body = b"<!doctype html><html><body><h2>OwlManager76</h2><p>State check failed. Please retry from OwlManager76.</p></body></html>"
                status = 400
            else:
                result_box["code"] = code
                body = b"<!doctype html><html><body><h2>OwlManager76</h2><p>Signed in! You may close this tab and return to the game.</p></body></html>"
                status = 200
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            done_ev.set()

    server = http.server.HTTPServer(("127.0.0.1", 0), _CallbackHandler)
    server.timeout = 0.5
    port = server.server_port
    redirect_uri = f"http://127.0.0.1:{port}/callback"
    qs = urlencode(
        {
            "response_type": "code",
            "client_id": cfg.client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid profile",
            "audience": cfg.audience,
            "state": expected_state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    auth_url = f"https://{cfg.domain}/authorize?{qs}"

    def _serve() -> None:
        while not done_ev.is_set():
            server.handle_request()

    t = threading.Thread(target=_serve, daemon=True)
    t.start()
    try:
        if not safe_open_url(auth_url):
            raise ChatError("Could not open browser for Auth0 sign-in.")
        if not done_ev.wait(timeout=timeout):
            raise ChatError("Auth0 sign-in timed out.")
    finally:
        done_ev.set()
        server.server_close()

    if "error" in result_box:
        raise ChatError(result_box["error"])
    code = result_box.get("code", "")
    if not code:
        raise ChatError("No authorization code received.")

    form = urlencode(
        {
            "grant_type": "authorization_code",
            "client_id": cfg.client_id,
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": redirect_uri,
        }
    ).encode("ascii")
    try:
        resp = net.request(
            f"https://{cfg.domain}/oauth/token",
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            body=form,
            timeout=10.0,
            attempts=1,
            max_bytes=64 * 1024,
            allow_http=False,
        )
        tok = resp.json()
    except NetError as exc:
        raise ChatError(f"Auth0 token exchange failed: {exc}") from exc
    access_token = str(tok.get("access_token") or "").strip() if isinstance(tok, dict) else ""
    if not access_token:
        raise ChatError("Auth0 returned no access token.")
    return access_token


def resolve_prefs_ini(ini_path: Path | None) -> Path | None:
    if ini_path is None:
        return None
    if ini_path.name.lower() == "fallout76prefs.ini":
        return ini_path
    candidate = ini_path.parent / "Fallout76Prefs.ini"
    return candidate


def check_game_borderless_windowed(ini_path: Path | None) -> tuple[bool, Path | None]:
    """Check whether Fallout76Prefs.ini uses Borderless Windowed (required for desktop overlay chat)."""
    prefs = resolve_prefs_ini(ini_path)
    if prefs is None or not prefs.is_file():
        return (True, None)
    try:
        text = prefs.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return (True, None)
    in_display = False
    full_screen: int | None = None
    borderless: int | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            in_display = line[1:-1].strip().lower() == "display"
            continue
        if not in_display or "=" not in line or line.startswith(";"):
            continue
        k, v = line.split("=", 1)
        kl = k.strip().lower()
        vl = v.strip()
        if kl == "bfull screen":
            try:
                full_screen = int(vl)
            except ValueError:
                pass
        elif kl == "bborderless":
            try:
                borderless = int(vl)
            except ValueError:
                pass
    is_ok = (full_screen == 0) and (borderless == 1)
    return (is_ok, prefs)


def enable_game_borderless_windowed(ini_path: Path) -> Path:
    """Safely switch Fallout76Prefs.ini [Display] to Borderless Windowed with a timestamped backup."""
    prefs = resolve_prefs_ini(ini_path)
    if prefs is None or not prefs.is_file():
        raise ChatError("Fallout76Prefs.ini not found — launch Fallout 76 once first.")

    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = prefs.with_name(f"{prefs.name}.{stamp}.bak")
    shutil.copy2(prefs, backup)

    text = prefs.read_text(encoding="utf-8", errors="replace")
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()

    out: list[str] = []
    in_display = False
    saw_display = False
    wrote_full = False
    wrote_border = False

    def _flush_missing() -> None:
        nonlocal wrote_full, wrote_border
        if not wrote_full:
            out.append("bFull Screen=0")
            wrote_full = True
        if not wrote_border:
            out.append("bBorderless=1")
            wrote_border = True

    for raw in lines:
        stripped = raw.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_display:
                _flush_missing()
            sec = stripped[1:-1].strip().lower()
            in_display = sec == "display"
            if in_display:
                saw_display = True
            out.append(raw)
            continue
        if in_display and "=" in stripped and not stripped.startswith(";"):
            k, _v = stripped.split("=", 1)
            kl = k.strip().lower()
            if kl == "bfull screen":
                out.append("bFull Screen=0")
                wrote_full = True
                continue
            if kl == "bborderless":
                out.append("bBorderless=1")
                wrote_border = True
                continue
        out.append(raw)

    if in_display:
        _flush_missing()
    elif not saw_display:
        if out and out[-1].strip():
            out.append("")
        out.append("[Display]")
        out.append("bFull Screen=0")
        out.append("bBorderless=1")

    tmp = prefs.with_suffix(".ini.tmp")
    tmp.write_text(newline.join(out) + newline, encoding="utf-8")
    os.replace(tmp, prefs)
    return backup


def sanitize_room(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_-]", "", (raw or "").strip().lower())[:32]
    if ROOM_RE.match(cleaned):
        return cleaned
    return chat_crypto.DEFAULT_LOBBY_ROOM


def sanitize_nickname(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "", (raw or "").strip())[:24]
    if NICK_RE.match(cleaned):
        return cleaned
    return "VaultDweller"


def detect_f76_nickname() -> str:
    """Best-effort Steam PersonaName lookup (used by Fallout 76 on Steam), fallback to OS user."""
    try:
        for lib_root, _src in discover_steam_libraries():
            vdf = lib_root / "config" / "loginusers.vdf"
            if not vdf.is_file():
                continue
            txt = vdf.read_text(encoding="utf-8", errors="replace")
            blocks = re.findall(r'"\d+"\s*\{([^}]*)\}', txt, flags=re.DOTALL)
            recent_name = ""
            any_name = ""
            for blk in blocks:
                m_name = re.search(r'"PersonaName"\s+"([^"]+)"', blk)
                if not m_name:
                    continue
                if not any_name:
                    any_name = m_name.group(1)
                if re.search(r'"MostRecent"\s+"1"', blk):
                    recent_name = m_name.group(1)
                    break
            picked = recent_name or any_name
            if picked:
                return sanitize_nickname(picked)
    except Exception:
        pass
    for env_key in ("USERNAME", "USER"):
        val = os.getenv(env_key, "").strip()
        if val:
            return sanitize_nickname(val)
    return "VaultDweller"


def expand_emojis(text: str) -> str:
    return _SHORTCODE_RE.sub(lambda m: EMOJI_MAP.get(m.group(0).lower(), m.group(0)), text)


def render_discord_markdown(text: str, accent_color: str = "#6EE7B7") -> str:
    """Safely render Discord-like markdown & emoji shortcodes to Qt rich HTML (zero XSS)."""
    escaped = html.escape(text or "")
    lines_out: list[str] = []
    for raw_line in escaped.splitlines():
        line = expand_emojis(raw_line)
        is_quote = False
        if line.startswith("&gt; "):
            is_quote = True
            line = line[5:]
        elif line == "&gt;":
            is_quote = True
            line = ""

        code_stash: list[str] = []

        def _stash_code(m: re.Match[str]) -> str:
            idx = len(code_stash)
            code_stash.append(
                f'<code style="background:rgba(255,255,255,0.12);padding:1px 4px;">{m.group(1)}</code>'
            )
            return f"\x00CODE{idx}\x00"

        line = _CODE_RE.sub(_stash_code, line)
        line = _BOLD_RE.sub(r"<b>\1</b>", line)
        line = _STRIKE_RE.sub(r"<s>\1</s>", line)
        line = _ITALIC_RE.sub(r"<i>\1</i>", line)
        line = _URL_RE.sub(
            lambda m: f'<a href="{m.group(1)}" style="color:{accent_color};text-decoration:none;">{m.group(1)}</a>',
            line,
        )
        for idx, html_code in enumerate(code_stash):
            line = line.replace(f"\x00CODE{idx}\x00", html_code)

        if is_quote:
            line = f'<span style="color:#9CA3AF;">▍ <i>{line}</i></span>'
        lines_out.append(line)
    return "<br>".join(lines_out)


def nick_color(nick: str) -> str:
    palette = ("#6EE7B7", "#93C5FD", "#F9A8D4", "#FCD34D", "#C4B5FD", "#67E8F9", "#FDBA74")
    return palette[sum(ord(c) for c in (nick or "x")) % len(palette)]


class ChatClient:
    """HTTPS client for OwlManager76's E2E encrypted chat backend."""

    def __init__(
        self,
        endpoint: str = "https://f76.online",
        room: str = chat_crypto.DEFAULT_LOBBY_ROOM,
        passphrase: str = "",
        nickname: str = "",
    ) -> None:
        self.endpoint = (endpoint or "https://f76.online").strip().rstrip("/")
        self.room = sanitize_room(room)
        self.passphrase = (passphrase or "").strip() or chat_crypto.DEFAULT_LOBBY_PASSPHRASE
        self.nickname = sanitize_nickname(nickname or detect_f76_nickname())
        self.access_token: str = ""  # In-memory only (never persisted to disk).

    def set_access_token(self, token: str) -> None:
        self.access_token = (token or "").strip()

    def update_settings(self, endpoint: str, room: str, passphrase: str, nickname: str) -> None:
        self.endpoint = (endpoint or "https://f76.online").strip().rstrip("/")
        self.room = sanitize_room(room)
        self.passphrase = (passphrase or "").strip() or chat_crypto.DEFAULT_LOBBY_PASSPHRASE
        self.nickname = sanitize_nickname(nickname or detect_f76_nickname())

    def _allow_local_http(self) -> bool:
        return self.endpoint.startswith(("http://127.0.0.1", "http://localhost"))

    def health(self) -> dict[str, Any]:
        url = f"{self.endpoint}/api/chat/health"
        try:
            resp = net.request(url, timeout=6.0, attempts=1, allow_http=self._allow_local_http())
            return resp.json()
        except NetError as exc:
            raise ChatError(str(exc)) from exc

    def fetch_auth_config(self) -> Auth0Config:
        url = f"{self.endpoint}/api/chat/auth-config"
        try:
            resp = net.request(url, timeout=6.0, attempts=1, allow_http=self._allow_local_http())
            data = resp.json()
        except NetError:
            return Auth0Config()
        if not isinstance(data, dict) or not data.get("enabled"):
            return Auth0Config()
        domain = str(data.get("domain") or "").strip().lower()
        client_id = str(data.get("clientId") or "").strip()
        audience = str(data.get("audience") or "").strip()
        if not (DOMAIN_RE.match(domain) and client_id and audience):
            return Auth0Config()
        return Auth0Config(
            enabled=True,
            domain=domain,
            client_id=client_id,
            audience=audience,
            required=bool(data.get("required")),
        )

    def fetch_messages(self, after_id: int = 0, limit: int = 50) -> list[ChatMessage]:
        qs = urlencode({"room": self.room, "after": max(0, int(after_id)), "limit": max(1, min(100, int(limit)))})
        url = f"{self.endpoint}/api/chat/messages?{qs}"
        try:
            resp = net.request(url, timeout=8.0, attempts=1, max_bytes=512 * 1024, allow_http=self._allow_local_http())
            data = resp.json()
        except NetError as exc:
            if exc.status == 429:
                wait = int(exc.retry_after or 5)
                raise ChatError(f"Rate limited — wait {wait}s before refreshing.") from exc
            raise ChatError(str(exc)) from exc

        if not isinstance(data, dict) or not data.get("ok"):
            raise ChatError(str(data.get("error") if isinstance(data, dict) else "Invalid server reply."))

        out: list[ChatMessage] = []
        for item in data.get("messages") or []:
            if not isinstance(item, dict):
                continue
            mid = int(item.get("id") or 0)
            rm = str(item.get("room") or self.room)
            nk = sanitize_nickname(str(item.get("nick") or "VaultDweller"))
            ts = int(item.get("ts") or 0)
            verified = bool(item.get("verified"))
            payload = item.get("payload")
            try:
                text = chat_crypto.decrypt_message(payload, self.passphrase, rm)
                out.append(ChatMessage(id=mid, room=rm, nick=nk, ts=ts, text=text, decrypted=True, verified=verified))
            except chat_crypto.ChatCryptoError:
                out.append(
                    ChatMessage(
                        id=mid,
                        room=rm,
                        nick=nk,
                        ts=ts,
                        text="[Encrypted message — wrong room passphrase]",
                        decrypted=False,
                        verified=verified,
                    )
                )
        return out

    def send_message(self, plaintext: str) -> ChatMessage:
        msg = (plaintext or "").strip()
        if not msg:
            raise ChatError("Message is empty.")
        try:
            env = chat_crypto.encrypt_message(msg, self.passphrase, self.room)
        except chat_crypto.ChatCryptoError as exc:
            raise ChatError(str(exc)) from exc

        body = json.dumps(
            {"room": self.room, "nick": self.nickname, "payload": env},
            separators=(",", ":"),
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"
        url = f"{self.endpoint}/api/chat/messages"
        try:
            resp = net.request(
                url,
                method="POST",
                headers=headers,
                body=body,
                timeout=8.0,
                attempts=1,
                max_bytes=64 * 1024,
                allow_http=self._allow_local_http(),
            )
            data = resp.json()
        except NetError as exc:
            if exc.status == 401:
                raise ChatError("Authentication required — sign in with Auth0 in chat settings.") from exc
            if exc.status == 409:
                raise ChatError("Duplicate message rejected (replay protection).") from exc
            if exc.status == 429:
                wait = int(exc.retry_after or 5)
                raise ChatError(f"Sending too fast — retry in {wait}s.") from exc
            raise ChatError(str(exc)) from exc

        if not isinstance(data, dict) or not data.get("ok"):
            raise ChatError(str(data.get("error") if isinstance(data, dict) else "Failed to send message."))

        saved = data.get("message") or {}
        return ChatMessage(
            id=int(saved.get("id") or 0),
            room=self.room,
            nick=self.nickname,
            ts=int(saved.get("ts") or _dt.datetime.now().timestamp()),
            text=msg,
            decrypted=True,
            verified=bool(saved.get("verified")),
        )
