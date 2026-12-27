"""Pure-stdlib authenticated E2E encryption shared between OwlManager76 client, server, and web chat.

Wire format v1 (matches site/chat/chat.js Web Crypto implementation byte-for-byte):
- master = PBKDF2-HMAC-SHA256(passphrase, "owlmanager76-chat-v1:" + room, 100_000, dklen=32)
- k_enc  = HMAC-SHA256(master, b"enc")
- k_mac  = HMAC-SHA256(master, b"mac")
- nonce  = 16 random bytes (os.urandom)
- stream = SHA256(k_enc || nonce || uint32_be(counter)) concatenated for counter = 0, 1, 2, ...
- ct     = plaintext_utf8 XOR stream[:len(plaintext_utf8)]
- tag    = HMAC-SHA256(k_mac, b"v1|" + room.encode("utf-8") + b"|" + nonce + b"|" + ct)
- env    = {"v": 1, "n": base64(nonce), "c": base64(ct), "t": base64(tag)}

Encrypt-then-MAC: tag is strictly verified with hmac.compare_digest before decryption.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct
import threading
from typing import Any

DEFAULT_LOBBY_ROOM = "appalachia"
DEFAULT_LOBBY_PASSPHRASE = "owl76-appalachia-public-v1"
PBKDF2_ITERATIONS = 100_000
NONCE_BYTES = 16
MAX_PLAINTEXT_BYTES = 2048

_KEY_CACHE: dict[tuple[str, str], tuple[bytes, bytes]] = {}
_KEY_CACHE_LOCK = threading.Lock()


class ChatCryptoError(ValueError):
    """Raised when ciphertext is malformed, tampered with, or uses the wrong passphrase."""


def derive_room_keys(passphrase: str, room: str) -> tuple[bytes, bytes]:
    """Derive (k_enc, k_mac) for a room and passphrase (cached in memory)."""
    pw = passphrase or ""
    rm = (room or DEFAULT_LOBBY_ROOM).strip().lower()
    cache_key = (pw, rm)
    with _KEY_CACHE_LOCK:
        cached = _KEY_CACHE.get(cache_key)
        if cached is not None:
            return cached
    salt = f"owlmanager76-chat-v1:{rm}".encode("utf-8")
    master = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, PBKDF2_ITERATIONS, dklen=32)
    k_enc = hmac.new(master, b"enc", hashlib.sha256).digest()
    k_mac = hmac.new(master, b"mac", hashlib.sha256).digest()
    with _KEY_CACHE_LOCK:
        if len(_KEY_CACHE) > 64:
            _KEY_CACHE.clear()
        _KEY_CACHE[cache_key] = (k_enc, k_mac)
    return k_enc, k_mac


def _sha256_ctr_xor(k_enc: bytes, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    blocks = (len(data) + 31) // 32
    offset = 0
    for counter in range(blocks):
        keystream = hashlib.sha256(k_enc + nonce + struct.pack(">I", counter)).digest()
        chunk_len = min(32, len(data) - offset)
        for i in range(chunk_len):
            out[offset + i] = data[offset + i] ^ keystream[i]
        offset += chunk_len
    return bytes(out)


def _compute_tag(k_mac: bytes, room: str, nonce: bytes, ct: bytes) -> bytes:
    rm_bytes = (room or DEFAULT_LOBBY_ROOM).strip().lower().encode("utf-8")
    return hmac.new(k_mac, b"v1|" + rm_bytes + b"|" + nonce + b"|" + ct, hashlib.sha256).digest()


def encrypt_message(plaintext: str, passphrase: str, room: str) -> dict[str, Any]:
    """Encrypt a UTF-8 message into a v1 Encrypt-then-MAC JSON envelope."""
    pt_bytes = (plaintext or "").encode("utf-8")
    if len(pt_bytes) > MAX_PLAINTEXT_BYTES:
        raise ChatCryptoError(f"Message exceeds {MAX_PLAINTEXT_BYTES} bytes.")
    k_enc, k_mac = derive_room_keys(passphrase, room)
    nonce = os.urandom(NONCE_BYTES)
    ct = _sha256_ctr_xor(k_enc, nonce, pt_bytes)
    tag = _compute_tag(k_mac, room, nonce, ct)
    return {
        "v": 1,
        "n": base64.b64encode(nonce).decode("ascii"),
        "c": base64.b64encode(ct).decode("ascii"),
        "t": base64.b64encode(tag).decode("ascii"),
    }


def decrypt_message(envelope: dict[str, Any], passphrase: str, room: str) -> str:
    """Verify HMAC tag and decrypt a v1 JSON envelope. Raises ChatCryptoError on mismatch."""
    if not isinstance(envelope, dict) or envelope.get("v") != 1:
        raise ChatCryptoError("Unsupported or malformed chat envelope version.")
    try:
        nonce = base64.b64decode(str(envelope["n"]), validate=True)
        ct = base64.b64decode(str(envelope["c"]), validate=True)
        tag = base64.b64decode(str(envelope["t"]), validate=True)
    except Exception as exc:
        raise ChatCryptoError("Invalid base64 encoding in chat envelope.") from exc
    if len(nonce) != NONCE_BYTES or len(tag) != 32:
        raise ChatCryptoError("Invalid nonce or HMAC tag length.")
    k_enc, k_mac = derive_room_keys(passphrase, room)
    expected = _compute_tag(k_mac, room, nonce, ct)
    if not hmac.compare_digest(expected, tag):
        raise ChatCryptoError("HMAC authentication failed (wrong passphrase or tampered payload).")
    pt_bytes = _sha256_ctr_xor(k_enc, nonce, ct)
    try:
        return pt_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ChatCryptoError("Decrypted payload is not valid UTF-8.") from exc
