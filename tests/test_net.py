"""Tests for the shared request functions, against a server on this computer that can misbehave."""

from __future__ import annotations

import socket
import ssl
import threading
import time
import unittest
import urllib.error
import urllib.request
from email.utils import formatdate
from pathlib import Path
from unittest import mock

from owlmanager76 import net
from owlmanager76.net import NetCancelled, NetError

from local_server import LocalServer, drop, reply, trickle


class NetTestCase(unittest.TestCase):
    def setUp(self) -> None:
        patch = mock.patch.object(net, "RETRY_WAIT", 0.01)
        patch.start()
        self.addCleanup(patch.stop)

    def serve(self, *answers) -> LocalServer:
        """Start a server that gives these answers in turn and repeats the last one."""
        left = list(answers)
        server = LocalServer(lambda request: (left.pop(0) if len(left) > 1 else left[0])(request))
        self.addCleanup(server.close)
        return server

    def fail(self, *args, **kwargs) -> NetError:
        with self.assertRaises(NetError) as caught:
            net.request(*args, **kwargs)
        return caught.exception


class RequestTests(NetTestCase):
    def test_returns_status_headers_and_body(self) -> None:
        server = self.serve(lambda r: reply(r, b'{"a": 1}', headers={"X-Owl": "yes"}))
        answer = net.request(server.url + "/x")
        self.assertEqual((answer.status, answer.headers["x-owl"], answer.json()), (200, "yes", {"a": 1}))

    def test_sends_method_headers_and_body(self) -> None:
        server = self.serve(reply)
        net.request(server.url + "/review", method="PUT", headers={"X-Key": "k"}, body=b"text")
        method, path, headers, body = server.requests[0]
        self.assertEqual((method, path, headers["x-key"], body), ("PUT", "/review", "k", b"text"))
        self.assertIn("OwlManager76/", headers["user-agent"])

    def test_error_answer_keeps_status_and_reason(self) -> None:
        server = self.serve(lambda r: reply(r, b'{"reason": "too long"}', 422))
        error = self.fail(server.url)
        self.assertEqual((error.kind, error.status, error.json()), ("http", 422, {"reason": "too long"}))
        self.assertEqual(len(server.requests), 1)

    def test_no_connection(self) -> None:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{free.getsockname()[1]}/"
        error = self.fail(url)
        self.assertEqual(error.kind, "offline")
        self.assertIn("internet connection", str(error))

    def test_unknown_server_name(self) -> None:
        with mock.patch.object(socket, "getaddrinfo", side_effect=socket.gaierror(-2, "Name or service not known")):
            with mock.patch.dict("os.environ", {"HTTPS_PROXY": "", "https_proxy": ""}):
                self.assertEqual(self.fail("https://owl.invalid/").kind, "offline")

    def test_dropped_connection_is_tried_again(self) -> None:
        server = self.serve(drop, drop, lambda r: reply(r, b"ok"))
        self.assertEqual(net.request(server.url).body, b"ok")

    def test_busy_server_is_tried_again(self) -> None:
        server = self.serve(lambda r: reply(r, status=503), lambda r: reply(r, b"ok"))
        self.assertEqual(net.request(server.url).body, b"ok")

    def test_silent_server_gets_one_more_chance(self) -> None:
        server = LocalServer(lambda r: server.hang(r))
        self.addCleanup(server.close)
        self.assertEqual(self.fail(server.url, timeout=0.2, attempts=5).kind, "timeout")
        self.assertEqual(len(server.requests), 2)

    def test_changes_are_sent_only_once(self) -> None:
        server = self.serve(drop)
        self.assertEqual(self.fail(server.url, method="POST", body=b"review").kind, "offline")
        self.assertEqual(len(server.requests), 1)

    def test_retry_date_from_the_server_is_understood(self) -> None:
        later = formatdate(time.time() + 3600, usegmt=True)
        server = self.serve(lambda r: reply(r, status=429, headers={"Retry-After": later}))
        self.assertAlmostEqual(self.fail(server.url, attempts=1).retry_after, 3600, delta=5)

    def test_server_that_asks_for_a_long_break_is_left_alone(self) -> None:
        server = self.serve(lambda r: reply(r, status=429, headers={"Retry-After": "600"}))
        self.assertEqual(self.fail(server.url).status, 429)
        self.assertEqual(len(server.requests), 1)

    def test_half_an_answer_is_not_taken_for_a_whole_one(self) -> None:
        server = self.serve(lambda r: reply(r, b"half", announce=8))
        error = self.fail(server.url)
        self.assertEqual((error.kind, len(server.requests)), ("offline", 3))
        self.assertIn("interrupted", str(error))

    def test_login_page_instead_of_json(self) -> None:
        server = self.serve(lambda r: reply(r, b"<html>Sign in to the Wi-Fi</html>"))
        with self.assertRaises(NetError) as caught:
            net.request(server.url).json()
        self.assertEqual(caught.exception.kind, "invalid")

    def test_answer_that_is_too_large(self) -> None:
        server = self.serve(lambda r: reply(r, b"x" * 100))
        self.assertEqual(self.fail(server.url, max_bytes=99).kind, "too_large")
        self.assertEqual(len(net.request(server.url, max_bytes=100).body), 100)

    def test_slow_answer_that_keeps_coming_is_not_a_timeout(self) -> None:
        server = self.serve(lambda r: trickle(r, 6, 0.1))
        self.assertEqual(net.request(server.url, timeout=0.4).body, b"x" * 6)


class SafetyTests(NetTestCase):
    def test_plain_http_is_only_for_this_computer(self) -> None:
        for url in ("http://example.com/", "ftp://example.com/", "file:///etc/hosts", "https://", "nonsense"):
            with self.subTest(url=url):
                self.assertEqual(self.fail(url).kind, "blocked")

    def _redirect(self, url: str, target: str) -> urllib.request.Request | None:
        request = urllib.request.Request(url, headers={"apikey": "secret", "Accept": "x"})
        return net._Redirects(False).redirect_request(request, None, 302, "Found", {}, target)

    def test_redirect_away_from_https_is_refused(self) -> None:
        for target in ("http://nexusmods.com/", "file:///etc/hosts"):
            with self.subTest(target=target), self.assertRaises(NetError) as caught:
                self._redirect("https://nexusmods.com/", target)
            self.assertEqual(caught.exception.kind, "blocked")

    def test_api_key_stays_with_its_server(self) -> None:
        same = self._redirect("https://api.nexusmods.com/a", "https://api.nexusmods.com/b")
        other = self._redirect("https://api.nexusmods.com/a", "https://cdn.example.com/b")
        self.assertEqual((same.get_header("Apikey"), other.get_header("Apikey"), other.get_header("Accept")), ("secret", None, "x"))

    def test_bad_certificate_is_not_tried_again(self) -> None:
        bad = urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate has expired"))
        with mock.patch.object(urllib.request.OpenerDirector, "open", side_effect=bad) as opened:
            error = self.fail("https://f76.online/")
        self.assertEqual((error.kind, opened.call_count), ("blocked", 1))
        self.assertIn("date and time", str(error))


class CancelTests(NetTestCase):
    def test_cancelled_before_it_starts(self) -> None:
        server = self.serve(reply)
        stop = threading.Event()
        stop.set()
        with self.assertRaises(NetCancelled):
            net.request(server.url, cancel=stop)
        self.assertEqual(server.requests, [])

    def test_cancel_ends_the_wait_before_the_next_try(self) -> None:
        server = self.serve(lambda r: reply(r, status=503, headers={"Retry-After": "9"}))
        stop = threading.Event()
        threading.Timer(0.1, stop.set).start()
        started = time.monotonic()
        with self.assertRaises(NetCancelled):
            net.request(server.url, cancel=stop)
        self.assertLess(time.monotonic() - started, 3)

    def test_cancel_stops_a_slow_answer(self) -> None:
        server = self.serve(lambda r: trickle(r, 100, 0.05))
        stop = threading.Event()
        threading.Timer(0.2, stop.set).start()
        started = time.monotonic()
        with self.assertRaises(NetCancelled):
            net.request(server.url, cancel=stop)
        self.assertLess(time.monotonic() - started, 3)

    def test_requests_inside_a_cancellable_block_follow_its_event(self) -> None:
        server = self.serve(reply)
        stop = threading.Event()
        with net.cancelled_by(stop):
            net.request(server.url)
            stop.set()
            with self.assertRaises(NetCancelled):
                net.request(server.url)
        net.request(server.url)
        self.assertEqual(len(server.requests), 2)


class OnlyOneWayOutTests(unittest.TestCase):
    def test_no_other_module_opens_connections_itself(self) -> None:
        package = Path(net.__file__).parent
        direct = [
            path.name
            for path in package.glob("*.py")
            if path.name != "net.py" and any(word in path.read_text(encoding="utf-8") for word in ("urlopen", "build_opener", "http.client"))
        ]
        self.assertEqual(direct, [])


if __name__ == "__main__":
    unittest.main()
