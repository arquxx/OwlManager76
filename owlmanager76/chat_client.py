"""Encrypted Owl Chat client: F76 nickname detection, Discord-like Markdown, emojis & HTTPS transport."""

from __future__ import annotations

import datetime as _dt
import html
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from . import chat_crypto, net
from .config import discover_steam_libraries
from .net import NetError

ROOM_RE = re.compile(r"^[a-z0-9_-]{2,32}$")
NICK_RE = re.compile(r"^[A-Za-z0-9_.-]{2,24}$")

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

    @property
    def time_label(self) -> str:
        try:
            return _dt.datetime.fromtimestamp(self.ts).strftime("%H:%M")
        except (OSError, OverflowError, ValueError):
            return "--:--"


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
            # Split per SteamID block and prefer MostRecent "1"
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
    """Safely render Discord-like markdown & emoji shortcodes to Qt rich HTML (zero XSS).

    Escapes ALL HTML characters first before applying markdown tags and https-only links.
    """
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

        # Stash inline code spans so markdown/links don't rewrite inside them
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

    def update_settings(self, endpoint: str, room: str, passphrase: str, nickname: str) -> None:
        self.endpoint = (endpoint or "https://f76.online").strip().rstrip("/")
        self.room = sanitize_room(room)
        self.passphrase = (passphrase or "").strip() or chat_crypto.DEFAULT_LOBBY_PASSPHRASE
        self.nickname = sanitize_nickname(nickname or detect_f76_nickname())

    def health(self) -> dict[str, Any]:
        url = f"{self.endpoint}/api/chat/health"
        try:
            resp = net.request(url, timeout=6.0, attempts=1, allow_http=self.endpoint.startswith("http://127.0.0.1"))
            return resp.json()
        except NetError as exc:
            raise ChatError(str(exc)) from exc

    def fetch_messages(self, after_id: int = 0, limit: int = 50) -> list[ChatMessage]:
        qs = urlencode({"room": self.room, "after": max(0, int(after_id)), "limit": max(1, min(100, int(limit)))})
        url = f"{self.endpoint}/api/chat/messages?{qs}"
        allow_local = self.endpoint.startswith(("http://127.0.0.1", "http://localhost"))
        try:
            resp = net.request(url, timeout=8.0, attempts=1, max_bytes=512 * 1024, allow_http=allow_local)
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
            payload = item.get("payload")
            try:
                text = chat_crypto.decrypt_message(payload, self.passphrase, rm)
                out.append(ChatMessage(id=mid, room=rm, nick=nk, ts=ts, text=text, decrypted=True))
            except chat_crypto.ChatCryptoError:
                out.append(
                    ChatMessage(
                        id=mid,
                        room=rm,
                        nick=nk,
                        ts=ts,
                        text="[Encrypted message — wrong room passphrase]",
                        decrypted=False,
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
        url = f"{self.endpoint}/api/chat/messages"
        allow_local = self.endpoint.startswith(("http://127.0.0.1", "http://localhost"))
        try:
            resp = net.request(
                url,
                method="POST",
                headers={"Content-Type": "application/json"},
                body=body,
                timeout=8.0,
                attempts=1,
                max_bytes=64 * 1024,
                allow_http=allow_local,
            )
            data = resp.json()
        except NetError as exc:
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
        )
