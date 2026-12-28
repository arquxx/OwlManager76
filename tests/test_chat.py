"""Unit & integration tests for E2E encrypted Owl Chat (crypto, markdown, server, rate limit, at-rest encryption)."""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from owlmanager76 import chat_client as cc
from owlmanager76 import chat_crypto

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
try:
    import chat_server
finally:
    sys.path.pop(0)


class ChatCryptoTests(unittest.TestCase):
    def test_roundtrip_and_tamper_rejection(self) -> None:
        env = chat_crypto.encrypt_message("Hello **Appalachia** :owl:!", "super-secret-key", "camp-team")
        self.assertEqual(env["v"], 1)
        self.assertEqual(chat_crypto.decrypt_message(env, "super-secret-key", "camp-team"), "Hello **Appalachia** :owl:!")

        with self.assertRaises(chat_crypto.ChatCryptoError):
            chat_crypto.decrypt_message(env, "wrong-key", "camp-team")
        with self.assertRaises(chat_crypto.ChatCryptoError):
            chat_crypto.decrypt_message(env, "super-secret-key", "other-room")

        tampered = dict(env)
        tampered["c"] = ("A" if env["c"][0] != "A" else "B") + env["c"][1:]
        with self.assertRaises(chat_crypto.ChatCryptoError):
            chat_crypto.decrypt_message(tampered, "super-secret-key", "camp-team")


class ChatClientMarkdownTests(unittest.TestCase):
    def test_markdown_escapes_xss_and_renders_discord_syntax(self) -> None:
        raw = '<script>alert(1)</script> **bold** *it* ~~old~~ `x=1` :owl: https://f76.online/chat\n> quoted'
        html_out = cc.render_discord_markdown(raw)
        self.assertNotIn("<script>", html_out)
        self.assertIn("&lt;script&gt;", html_out)
        self.assertIn("<b>bold</b>", html_out)
        self.assertIn("<i>it</i>", html_out)
        self.assertIn("<s>old</s>", html_out)
        self.assertIn("x=1", html_out)
        self.assertIn("🦉", html_out)
        self.assertIn('href="https://f76.online/chat"', html_out)
        self.assertIn("quoted", html_out)

        js_url = cc.render_discord_markdown("javascript:alert(1)")
        self.assertNotIn("href=", js_url)

    def test_sanitizers(self) -> None:
        self.assertEqual(cc.sanitize_room("My Room!!"), "myroom")
        self.assertEqual(cc.sanitize_room("x"), chat_crypto.DEFAULT_LOBBY_ROOM)
        self.assertEqual(cc.sanitize_nickname("Vault Boy!"), "VaultBoy")
        self.assertEqual(cc.sanitize_nickname("!"), "VaultDweller")


class ChatServerIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.db_path = Path(tmp.name) / "chat.db"
        self.store = chat_server.ChatStore(self.db_path, at_rest_key="server-master-at-rest-key")
        self.addCleanup(self.store.close)
        self.limiter = chat_server.SlidingWindowLimiter()
        self.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), chat_server.make_handler(self.store, self.limiter)
        )
        self.addCleanup(self.server.server_close)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.shutdown)
        self.endpoint = f"http://127.0.0.1:{self.port}"

    def _raw_post(self, body: bytes) -> tuple[int, dict]:
        req = urllib.request.Request(
            f"{self.endpoint}/api/chat/messages",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_e2e_roundtrip_and_at_rest_encryption(self) -> None:
        client = cc.ChatClient(endpoint=self.endpoint, room="squatters", passphrase="pw123", nickname="Owly")
        h = client.health()
        self.assertTrue(h["ok"])

        sent = client.send_message("Testing encrypted relay :owl:")
        self.assertGreater(sent.id, 0)

        # Verify SQLite stores ONLY double-encrypted JSON (no plaintext, no raw E2E fields)
        conn = sqlite3.connect(str(self.db_path))
        try:
            row = conn.execute("SELECT wrapped_json FROM messages WHERE id = ?", (sent.id,)).fetchone()
        finally:
            conn.close()
        self.assertIsNotNone(row)
        self.assertNotIn("Testing encrypted relay", row[0])
        self.assertNotIn(sent.text, row[0])

        msgs = client.fetch_messages(after_id=0, limit=10)
        self.assertEqual(len(msgs), 1)
        self.assertTrue(msgs[0].decrypted)
        self.assertEqual(msgs[0].text, "Testing encrypted relay :owl:")

        wrong = cc.ChatClient(endpoint=self.endpoint, room="squatters", passphrase="wrong", nickname="Spy")
        wmsgs = wrong.fetch_messages(after_id=0, limit=10)
        self.assertEqual(len(wmsgs), 1)
        self.assertFalse(wmsgs[0].decrypted)

    def test_rate_limit_and_oversized_body(self) -> None:
        code_big, _ = self._raw_post(b"x" * (chat_server.MAX_BODY_BYTES + 10))
        self.assertEqual(code_big, 413)

        # Burst limit is 5 posts per 10s per IP (oversized request counted as #1 -> remaining 4 succeed, 6th hits 429)
        codes = []
        for idx in range(6):
            env = chat_crypto.encrypt_message(f"hi {idx}", "pw", "room1")
            body = json.dumps({"room": "room1", "nick": "Tester", "payload": env}).encode("utf-8")
            codes.append(self._raw_post(body)[0])
        self.assertIn(429, codes)

    def test_replay_protection_returns_409(self) -> None:
        env = chat_crypto.encrypt_message("once only", "pw", "room-rep")
        body = json.dumps({"room": "room-rep", "nick": "Tester", "payload": env}).encode("utf-8")
        c1, d1 = self._raw_post(body)
        c2, d2 = self._raw_post(body)
        self.assertEqual(c1, 201)
        self.assertTrue(d1["ok"])
        self.assertEqual(c2, 409)
        self.assertEqual(d2["error"], "replay_detected")

    def test_xff_spoofing_ignored_for_non_loopback(self) -> None:
        handler_cls = chat_server.make_handler(self.store, self.limiter)
        dummy = object.__new__(handler_cls)
        dummy.client_address = ("203.0.113.99", 54321)
        dummy.headers = {"X-Real-IP": "10.0.0.1", "X-Forwarded-For": "10.0.0.2"}
        self.assertEqual(dummy._client_ip(), "203.0.113.99")
        dummy.client_address = ("127.0.0.1", 54321)
        self.assertEqual(dummy._client_ip(), "10.0.0.1")

    def test_auth_config_endpoint_and_pkce_and_borderless_ini(self) -> None:
        client = cc.ChatClient(endpoint=self.endpoint, room="appalachia", passphrase="pw", nickname="Owly")
        ac = client.fetch_auth_config()
        self.assertFalse(ac.enabled)

        verifier, challenge = cc.generate_pkce_pair()
        self.assertGreaterEqual(len(verifier), 43)
        expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
        self.assertEqual(challenge, expected)

        with tempfile.TemporaryDirectory() as tmp:
            prefs = Path(tmp) / "Fallout76Prefs.ini"
            prefs.write_text("[Display]\nbFull Screen=1\nbBorderless=0\n", encoding="utf-8")
            ok, found = cc.check_game_borderless_windowed(prefs)
            self.assertFalse(ok)
            self.assertEqual(found, prefs)
            bak = cc.enable_game_borderless_windowed(prefs)
            self.assertTrue(bak.is_file())
            ok2, _ = cc.check_game_borderless_windowed(prefs)
            self.assertTrue(ok2)

    def test_auth0_rs256_jwt_verification(self) -> None:
        # Deterministic 1024-bit RSA test keypair (p, q primes; pure stdlib, test-only!)
        p = 0xD2D5E13B5E9A96A9B02E5C3144F40E379F3F4F4D1D0A5B7B8C9D0E1F2A3B4C5D
        q = 0xE1F2A3B4C5D6E7F8091A2B3C4D5E6F708192A3B4C5D6E7F8091A2B3C4D5E6F71
        # Use Python pow to find real primes close to p, q via deterministic Miller-Rabin
        def _is_prime(n: int) -> bool:
            if n < 2:
                return False
            for sp in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
                if n % sp == 0:
                    return n == sp
            d, r = n - 1, 0
            while d % 2 == 0:
                d //= 2
                r += 1
            for a in (2, 3, 5, 7, 11, 13, 17):
                x = pow(a, d, n)
                if x in (1, n - 1):
                    continue
                for _ in range(r - 1):
                    x = pow(x, 2, n)
                    if x == n - 1:
                        break
                else:
                    return False
            return True

        while not _is_prime(p):
            p += 2
        while not _is_prime(q):
            q += 2
        n = p * q
        e = 65537
        phi = (p - 1) * (q - 1)
        d = pow(e, -1, phi)
        k = (n.bit_length() + 7) // 8

        def _b64u(raw: bytes) -> str:
            return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

        def _sign(header: dict, claims: dict) -> str:
            h_b = _b64u(json.dumps(header, separators=(",", ":")).encode("utf-8"))
            p_b = _b64u(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
            inp = f"{h_b}.{p_b}".encode("ascii")
            di = chat_server._SHA256_DIGEST_INFO_PREFIX + hashlib.sha256(inp).digest()
            em = b"\x00\x01" + (b"\xff" * (k - len(di) - 3)) + b"\x00" + di
            sig = pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")
            return f"{h_b}.{p_b}.{_b64u(sig)}"

        jwks = {
            "keys": [
                {
                    "kty": "RSA",
                    "kid": "test-kid-1",
                    "n": _b64u(n.to_bytes(k, "big")),
                    "e": _b64u(e.to_bytes(3, "big")),
                }
            ]
        }
        verifier = chat_server.Auth0Verifier(
            domain="owltest.us.auth0.com",
            client_id="client123",
            audience="https://api.f76.online/chat",
            required=False,
            static_jwks=jwks,
        )
        now = int(time.time())
        good = _sign(
            {"alg": "RS256", "typ": "JWT", "kid": "test-kid-1"},
            {"iss": "https://owltest.us.auth0.com/", "aud": "https://api.f76.online/chat", "sub": "auth0|123", "exp": now + 600},
        )
        claims = verifier.verify_bearer(good)
        self.assertEqual(claims["sub"], "auth0|123")

        # Reject expired token
        expired = _sign(
            {"alg": "RS256", "typ": "JWT", "kid": "test-kid-1"},
            {"iss": "https://owltest.us.auth0.com/", "aud": "https://api.f76.online/chat", "sub": "auth0|123", "exp": now - 120},
        )
        with self.assertRaises(chat_server.AuthError):
            verifier.verify_bearer(expired)

        # Reject wrong audience
        bad_aud = _sign(
            {"alg": "RS256", "typ": "JWT", "kid": "test-kid-1"},
            {"iss": "https://owltest.us.auth0.com/", "aud": "https://wrong.example", "sub": "auth0|123", "exp": now + 600},
        )
        with self.assertRaises(chat_server.AuthError):
            verifier.verify_bearer(bad_aud)

        # Reject alg=none
        alg_none = f"{_b64u(b'{\"alg\":\"none\",\"kid\":\"test-kid-1\"}')}.{_b64u(b'{\"iss\":\"https://owltest.us.auth0.com/\"}')}."
        with self.assertRaises(chat_server.AuthError):
            verifier.verify_bearer(alg_none)


if __name__ == "__main__":
    unittest.main()
