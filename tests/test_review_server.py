"""Tests for the mod review server: what it keeps, what it refuses and who can change what."""

from __future__ import annotations

import http.client
import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import review_server as rs

ANN, BOB, CAT, DAN = ("a" * 43, "b" * 43, "c" * 43, "d" * 43)
PASSWORD = "correct horse battery"
OPEN_LIMITS = {kind: (10_000, 60) for kind in rs.LIMITS}


class ServerCase(unittest.TestCase):
    hold = "first"
    limits = OPEN_LIMITS

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.store = rs.ReviewStore(self.folder / "reviews.sqlite3", self.hold)
        self.addCleanup(self.store.close)
        handler = rs.make_handler(self.store, rs.RateLimiter(self.limits), PASSWORD, "someone@example.org")
        handler.log_message = lambda *_args: None
        server = rs.ReviewHTTPServer(("127.0.0.1", 0), handler)
        self.port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def raw(self, method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, rs.PREFIX + path, body, headers or {})
            reply = conn.getresponse()
            return reply.status, reply.headers, reply.read()
        finally:
            conn.close()

    def call(self, method: str, path: str, key: str = "", data=None, headers: dict[str, str] | None = None):
        head = dict(headers or {})
        if key:
            head["Authorization"] = f"Bearer {key}"
        status, _, body = self.raw(method, path, None if data is None else json.dumps(data).encode(), head)
        return status, json.loads(body)

    def write(self, key: str, mod_id: int = 10, stars: int = 5, text: str = "Works well.", name: str = "Ann", **extra):
        return self.call("PUT", f"/mods/{mod_id}", key, {"stars": stars, "text": text, "name": name, **extra})

    def approve(self, review_id: int) -> None:
        self.store.moderate(review_id, "approve")

    def shown(self, mod_id: int = 10, key: str = "") -> list[str]:
        return [r["text"] for r in self.call("GET", f"/mods/{mod_id}", key)[1]["reviews"]]


class WritingTests(ServerCase):
    def test_first_text_waits_and_its_stars_count_at_once(self) -> None:
        status, saved = self.write(ANN, stars=4)
        self.assertEqual((status, saved["state"]), (200, "waiting"))
        page = self.call("GET", "/mods/10")[1]
        self.assertEqual((page["count"], page["average"], page["stars"]), (1, 4, [0, 0, 0, 1, 0]))
        self.assertEqual((page["reviews"], page["mine"]), ([], None))
        self.assertEqual(self.call("GET", "/mods/10", ANN)[1]["mine"]["text"], "Works well.")

    def test_later_texts_of_an_approved_author_show_at_once(self) -> None:
        self.approve(self.write(ANN)[1]["id"])
        self.assertEqual(self.shown(), ["Works well."])
        self.assertEqual(self.write(ANN, mod_id=20)[1]["state"], "shown")

    def test_stars_without_text_need_no_check_and_are_not_listed(self) -> None:
        self.assertEqual(self.write(ANN, text="")[1]["state"], "shown")
        page = self.call("GET", "/mods/10")[1]
        self.assertEqual((page["count"], page["reviews"]), (1, []))

    def test_a_second_review_replaces_the_first(self) -> None:
        first = self.write(ANN, stars=1)[1]
        second = self.write(ANN, stars=5, text="Fixed now.")[1]
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(self.call("GET", "/ratings")[1], {"mods": {"10": [5.0, 1]}})

    def test_changing_only_the_stars_keeps_an_approved_review_shown(self) -> None:
        self.approve(self.write(ANN)[1]["id"])
        self.store._db.execute("UPDATE authors SET trusted = 0")
        self.assertEqual(self.write(ANN, stars=2)[1]["state"], "shown")
        self.assertEqual(self.write(ANN, text="Something else")[1]["state"], "waiting")

    def test_refusals(self) -> None:
        cases = {
            "bad_stars": {"stars": 6}, "too_long": {"text": "x" * 1001}, "bad_name": {"name": "x"},
            "reserved_name": {"name": "OwLyyy "}, "no_links": {"text": "see bad-site.com now"},
        }
        for reason, change in cases.items():
            with self.subTest(reason):
                self.assertEqual(self.write(ANN, **change), (400, {"error": reason}))
        self.assertEqual(self.write(ANN, stars=True)[1], {"error": "bad_stars"})
        self.assertEqual(self.write("short")[1], {"error": "bad_key"})
        self.assertEqual(self.call("PUT", "/mods/10", ANN, ["not", "an", "object"])[0], 400)
        self.assertEqual(self.raw("PUT", "/mods/10", b"{", {"Authorization": f"Bearer {ANN}"})[0], 400)
        self.assertEqual(self.raw("PUT", "/mods/10", b"x" * (rs.MAX_BODY + 1))[0], 413)
        self.assertEqual(self.call("GET", "/ratings")[1], {"mods": {}})

    def test_unknown_addresses(self) -> None:
        for method, path in (("GET", "/mods/0"), ("GET", "/mods/99999999"), ("GET", "/mods/1x"), ("POST", "/mods/1"),
                             ("GET", "/report/1"), ("PUT", "/ratings"), ("GET", "/nothing"), ("GET", "/mods/١")):
            with self.subTest(path):
                self.assertEqual(self.raw(method, urllib.parse.quote(path))[0], 404)

    def test_only_the_author_can_delete(self) -> None:
        self.write(ANN)
        self.write(ANN, mod_id=20)
        self.assertEqual(self.call("DELETE", "/mods/10", BOB)[1], {"deleted": 0})
        self.assertEqual(self.call("DELETE", "/mods/10", ANN)[1], {"deleted": 1})
        self.assertEqual([r["mod_id"] for r in self.call("GET", "/mine", ANN)[1]["reviews"]], [20])

    def test_deleting_everything_leaves_nothing_about_the_author(self) -> None:
        review = self.write(BOB)[1]["id"]
        self.approve(review)
        self.write(ANN, text="Private words here")
        self.call("POST", f"/report/{review}", ANN, {"reason": "spam"})
        self.assertEqual(self.call("DELETE", "/mine", ANN)[1], {"deleted": 1})
        self.store._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.assertNotIn(b"Private words here", (self.folder / "reviews.sqlite3").read_bytes())
        self.assertEqual(self.store._db.execute("SELECT COUNT(*) FROM authors").fetchone()[0], 1)
        self.assertEqual(self.store._db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 0)

    def test_the_key_itself_is_never_stored_or_sent_back(self) -> None:
        self.approve(self.write(ANN)[1]["id"])
        self.store._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.assertNotIn(ANN.encode(), (self.folder / "reviews.sqlite3").read_bytes())
        page = self.raw("GET", "/mods/10")[2]
        self.assertNotIn(ANN.encode(), page)
        self.assertNotIn(b"key", page)

    def test_long_lists_come_in_pages(self) -> None:
        for n in range(rs.PAGE_SIZE + 1):
            self.approve(self.write(f"{n:043}", text=f"Text {n}")[1]["id"])
        first = self.call("GET", "/mods/10")[1]
        rest = self.call("GET", f"/mods/10?offset={rs.PAGE_SIZE}")[1]
        self.assertEqual((len(first["reviews"]), first["more"], len(rest["reviews"]), rest["more"]), (30, True, 1, False))

    def test_ratings_are_cached_until_something_changes(self) -> None:
        self.write(ANN)
        _, headers, _ = self.raw("GET", "/ratings")
        self.assertIn("max-age", headers["Cache-Control"])
        etag = {"If-None-Match": headers["ETag"]}
        self.assertEqual(self.raw("GET", "/ratings", headers=etag)[0], 304)
        self.write(BOB, stars=1)
        self.assertEqual(self.raw("GET", "/ratings", headers=etag)[0], 200)


class TextTests(unittest.TestCase):
    def test_invisible_characters_go_and_emoji_stay(self) -> None:
        self.assertEqual(rs.clean_text("a\u202eb\x00c\u200b\r\n\n\n\nd 👨\u200d🚀 ", 100), "abc\n\nd 👨\u200d🚀")

    def test_names_are_one_line(self) -> None:
        self.assertEqual(rs.clean_name("  Vault\n Boy  "), "Vault Boy")
        for bad in ("", "..", "x" * 25, "ａｄｍｉｎ", "a.com"):
            with self.subTest(bad), self.assertRaises(rs.Refused):
                rs.clean_name(bad)

    def test_what_counts_as_a_link(self) -> None:
        for text in ("https://x.y", "www.abc", "go to spam.gg", "bit.ly/abc", "shop.zone/x"):
            with self.subTest(text):
                self.assertTrue(rs._LINK.search(text))
        for text in ("Edit Fallout76Custom.ini", "dxgi.dll goes to Data/XSCAL/Plugins", "Great mod.Top!", "v1.2.3", "60 fps...ok",
                     "Działa.Polecam"):
            with self.subTest(text):
                self.assertFalse(rs._LINK.search(text))


class ReportTests(ServerCase):
    def setUp(self) -> None:
        super().setUp()
        self.review = self.write(ANN)[1]["id"]
        self.approve(self.review)
        self.store._db.execute("UPDATE reviews SET cleared = 0")

    def report(self, key: str, reason: str = "abuse"):
        return self.call("POST", f"/report/{self.review}", key, {"reason": reason, "note": "Look at this"})

    def test_three_people_withhold_a_review_until_it_is_checked(self) -> None:
        self.report(BOB)
        self.report(BOB)
        self.report(CAT)
        self.assertEqual(self.shown(), ["Works well."])
        self.assertEqual(self.report(DAN), (200, {"reported": True}))
        self.assertEqual(self.shown(), [])
        self.assertEqual(self.write(ANN, text="Reworded")[1]["state"], "waiting")
        self.approve(self.review)
        for key in (BOB, CAT, DAN):
            self.report(key)
        self.assertEqual(self.shown(), ["Reworded"])

    def test_refusals(self) -> None:
        self.assertEqual(self.report(BOB, "because")[0], 400)
        self.assertEqual(self.report("")[0], 401)
        self.assertEqual(self.call("POST", "/report/999", BOB, {"reason": "spam"})[0], 404)

    def test_a_hidden_review_tells_its_author_why_and_stays_hidden(self) -> None:
        self.store.moderate(self.review, "hide", "abuse")
        mine = self.call("GET", "/mods/10", ANN)[1]["mine"]
        self.assertEqual((mine["state"], mine["reason"]), ("hidden", "abuse"))
        self.assertEqual(self.write(ANN, text="Again")[1]["state"], "hidden")
        self.assertEqual(self.call("GET", "/ratings")[1], {"mods": {}})
        self.call("DELETE", "/mods/10", ANN)
        self.assertEqual(self.write(ANN, text="Again")[1]["state"], "waiting")

    def test_a_blocked_author_cannot_write_or_start_over_with_the_same_key(self) -> None:
        self.write(ANN, mod_id=20)
        self.store.moderate(self.review, "block", "spam")
        self.assertEqual(self.call("GET", "/ratings")[1], {"mods": {}})
        self.call("DELETE", "/mine", ANN)
        self.assertEqual(self.write(ANN), (403, {"error": "blocked"}))


class HoldAllTests(ServerCase):
    hold = "all"

    def test_every_text_waits(self) -> None:
        self.approve(self.write(ANN)[1]["id"])
        self.assertEqual(self.write(ANN, mod_id=20)[1]["state"], "waiting")


class HoldNoneTests(ServerCase):
    hold = "none"

    def test_no_text_waits_unless_it_was_reported(self) -> None:
        review = self.write(ANN)[1]
        self.assertEqual(review["state"], "shown")
        for key in (BOB, CAT, DAN):
            self.call("POST", f"/report/{review['id']}", key, {"reason": "abuse"})
        self.assertEqual(self.write(ANN, text="Reworded")[1]["state"], "waiting")


class LimitTests(ServerCase):
    limits = {**OPEN_LIMITS, "write": (2, 60), "login": (1, 60)}

    def test_each_address_has_its_own_limit(self) -> None:
        home, other = {"X-Real-IP": "203.0.113.5"}, {"X-Real-IP": "203.0.113.6"}
        replies = [self.call("DELETE", "/mine", ANN, headers=home) for _ in range(3)]
        self.assertEqual([status for status, _ in replies], [200, 200, 429])
        self.assertEqual(replies[-1][1], {"error": "slow_down"})
        self.assertEqual(self.call("DELETE", "/mine", ANN, headers=other)[0], 200)

    def test_only_the_local_proxy_can_name_an_address(self) -> None:
        self.assertEqual(rs.client_address("127.0.0.1", "203.0.113.5"), "203.0.113.5")
        self.assertEqual(rs.client_address("198.51.100.1", "203.0.113.5"), "198.51.100.1")
        self.assertEqual(rs.client_address("127.0.0.1", "nonsense"), "127.0.0.1")
        self.assertEqual(rs.client_address("::1", "2001:db8:1:2:3::4"), rs.client_address("::1", "2001:db8:1:2::9"))
        self.assertEqual(rs.client_address("::ffff:127.0.0.1", "")[-9:], "127.0.0.1")

    def test_password_guesses_are_limited(self) -> None:
        host = {"Origin": f"http://127.0.0.1:{self.port}"}
        self.assertEqual(self.raw("POST", "/moderate", b"password=x", host)[0], 403)
        self.assertEqual(self.raw("POST", "/moderate", b"password=correct+horse+battery", host)[0], 429)


class ModerationPageTests(ServerCase):
    def post(self, fields: dict[str, str], cookie: str = "", origin: str | None = None):
        headers = {"Origin": origin or f"http://127.0.0.1:{self.port}"}
        if cookie:
            headers["Cookie"] = cookie
        return self.raw("POST", "/moderate", urllib.parse.urlencode(fields).encode(), headers)

    def sign_in(self) -> str:
        status, headers, _ = self.post({"password": PASSWORD})
        self.assertEqual((status, headers["Location"]), (303, "/api/reviews/moderate"))
        for flag in ("HttpOnly", "Secure", "SameSite=Strict"):
            self.assertIn(flag, headers["Set-Cookie"])
        return headers["Set-Cookie"].split(";")[0]

    def test_nothing_shows_without_the_password(self) -> None:
        self.write(ANN, text="Waiting words")
        self.assertNotIn(b"Waiting words", self.raw("GET", "/moderate")[2])
        self.assertEqual(self.post({"password": "wrong"})[0], 403)
        self.assertEqual(self.post({"id": "1", "action": "approve"})[0], 403)
        self.assertNotIn(b"Waiting words", self.raw("GET", "/moderate", headers={"Cookie": "review_session=x"})[2])

    def test_approve_from_the_page(self) -> None:
        review = self.write(ANN, text="<script>alert(1)</script>")[1]["id"]
        cookie = self.sign_in()
        _, headers, page = self.raw("GET", "/moderate", headers={"Cookie": cookie})
        self.assertIn(b"&lt;script&gt;", page)
        self.assertNotIn(b"<script>", page)
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        fields = {"id": str(review), "action": "approve", "reason": "other"}
        self.assertEqual(self.post(fields, cookie, origin="https://evil.example")[0], 403)
        self.assertEqual(self.shown(), [])
        self.assertEqual(self.post(fields, cookie)[0], 303)
        self.assertEqual(self.shown(), ["<script>alert(1)</script>"])

    def test_the_contact_is_public(self) -> None:
        self.assertEqual(self.call("GET", "/about")[1], {"contact": "someone@example.org"})

    def test_there_is_no_page_without_a_password(self) -> None:
        handler = rs.make_handler(self.store, rs.RateLimiter(OPEN_LIMITS))
        handler.log_message = lambda *_args: None
        server = rs.ReviewHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            self.port = server.server_address[1]
            self.assertEqual(self.raw("GET", "/moderate")[0], 404)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


class BackupTests(ServerCase):
    def test_one_copy_a_day_and_only_the_newest_ones_stay(self) -> None:
        self.write(ANN)
        copies = self.folder / "copies"
        copies.mkdir()
        for day in range(1, 11):
            (copies / f"reviews-2020-01-{day:02}.sqlite3").touch()
        made = rs.back_up_if_due(self.store, copies)
        self.assertIsNone(rs.back_up_if_due(self.store, copies))
        self.assertEqual(len(list(copies.iterdir())), rs.BACKUPS_KEPT)
        copy = rs.ReviewStore(made)
        self.addCleanup(copy.close)
        self.assertTrue(re.search(r'"10":\[5.0,1\]', copy.ratings()[0].decode()))


if __name__ == "__main__":
    unittest.main()
