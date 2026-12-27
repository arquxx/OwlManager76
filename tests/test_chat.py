"""Unit & integration tests for E2E encrypted Owl Chat (crypto, markdown, server, rate limit, at-rest encryption)."""

from __future__ import annotations

import http.server
import json
import sqlite3
import sys
import tempfile
import threading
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
        env = chat_crypto.encrypt_message("hi", "pw", "room1")
        body = json.dumps({"room": "room1", "nick": "Tester", "payload": env}).encode("utf-8")
        codes = [self._raw_post(body)[0] for _ in range(6)]
        self.assertIn(429, codes)


if __name__ == "__main__":
    unittest.main()
