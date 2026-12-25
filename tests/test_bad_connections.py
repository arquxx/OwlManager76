"""How the Nexus Mods, update and NVIDIA downloads behave when the connection or the server is bad."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from local_server import LocalServer, drop, reply

from owlmanager76 import mod_db, mod_updates, net, nexus_api, nvidia_profile, updater
from owlmanager76.net import NetCancelled
from owlmanager76.nexus_api import NexusAPIError


class BadConnectionTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="owl_net_")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.patch(net, "RETRY_WAIT", 0.01)

    def patch(self, target: object, name: str, value: object) -> None:
        patch = mock.patch.object(target, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def serve(self, *answers) -> LocalServer:
        """Start a server that gives these answers in turn, repeats the last one, and stands in for Nexus Mods."""
        left = list(answers)
        server = LocalServer(lambda request: (left.pop(0) if len(left) > 1 else left[0])(request))
        self.addCleanup(server.close)
        self.patch(nexus_api, "GRAPHQL_URL", server.url + "/graphql")
        self.patch(nexus_api, "BASE_URL", server.url)
        return server


class NexusTests(BadConnectionTestCase):
    def nexus_error(self) -> NexusAPIError:
        with self.assertRaises(NexusAPIError) as caught:
            nexus_api.browse_mods()
        return caught.exception

    def test_dropped_connection_is_a_nexus_error_with_a_plain_text(self) -> None:
        self.serve(drop)
        error = self.nexus_error()
        self.assertEqual(error.kind, "offline")
        self.assertNotIn("Remote end", str(error))

    def test_login_page_is_a_nexus_error(self) -> None:
        self.serve(lambda r: reply(r, b"<html>Sign in</html>"))
        self.assertEqual(self.nexus_error().kind, "invalid")

    def test_error_status_is_explained(self) -> None:
        self.serve(lambda r: reply(r, b"{}", 403))
        with self.assertRaises(NexusAPIError) as caught:
            nexus_api.get_download_url("key", 1, 2)
        self.assertEqual(caught.exception.status, 403)
        self.assertIn("HTTP 403 (Forbidden)", str(caught.exception))
        self.assertIn("Premium", str(caught.exception))

    def test_download_that_breaks_off_starts_again(self) -> None:
        server = self.serve(lambda r: reply(r, b"PK\x03\x04half", announce=40), lambda r: reply(r, b"PK\x03\x04whole file"))
        saved = nexus_api.stream_download(server.url + "/mod.zip", self.dir, "x.zip")
        self.assertEqual((saved.name, saved.read_bytes()), ("mod.zip", b"PK\x03\x04whole file"))

    def test_download_that_never_finishes_leaves_nothing_behind(self) -> None:
        server = self.serve(lambda r: reply(r, b"PK\x03\x04half", announce=40))
        with self.assertRaises(NexusAPIError) as caught:
            nexus_api.stream_download(server.url + "/mod.zip", self.dir, "x.zip")
        self.assertIn("interrupted", str(caught.exception))
        self.assertEqual((len(server.requests), list(self.dir.iterdir())), (3, []))

    def test_full_disk_is_not_blamed_on_the_connection(self) -> None:
        server = self.serve(lambda r: reply(r, b"data"))

        def full(_done: int, _total: int) -> None:
            raise OSError(28, "No space left on device")

        with self.assertRaises(NexusAPIError) as caught:
            nexus_api.stream_download(server.url + "/mod.zip", self.dir, "x.zip", progress_cb=full)
        self.assertIn("No space left", str(caught.exception))
        self.assertEqual((len(server.requests), list(self.dir.iterdir())), (1, []))

    def test_cancelled_download_leaves_nothing_behind(self) -> None:
        server = self.serve(lambda r: reply(r, b"data"))
        stop = threading.Event()
        with net.cancelled_by(stop), self.assertRaises(NetCancelled):
            nexus_api.stream_download(server.url + "/mod.zip", self.dir, "x.zip", progress_cb=lambda _d, _t: stop.set())
        self.assertEqual(list(self.dir.iterdir()), [])


class ManyRequestsTests(BadConnectionTestCase):
    """Jobs that would ask a server they can't reach once per mod."""

    def test_mod_check_gives_up_after_the_first_failed_connection(self) -> None:
        server = self.serve(drop)
        installed = [mock.Mock(mod_id=n, file_ids=[1], uploaded=0) for n in range(1, 40)]
        with mock.patch.object(mod_updates, "find_installed_mods", return_value=installed):
            db = mock.Mock(meta=lambda: {"built_at": "2026-01-01T00:00:00+00:00"})
            report = mod_updates.check_mod_updates(db, self.dir, [], [], api_key="key")
        self.assertEqual((report.checked, len(report.errors)), (0, 1))
        self.assertLessEqual(len(server.requests), 3)

    def test_lookup_tells_its_caller_that_there_is_no_connection(self) -> None:
        server = self.serve(drop)
        with self.assertRaises(NexusAPIError):
            mod_db.live_lookup_file_on_nexus("SomeMod.ba2", db=mock.Mock())
        self.assertEqual(len(server.requests), 3)


class UpdateTests(BadConnectionTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.patch(updater, "is_windows_app", lambda: False)
        env = mock.patch.dict(os.environ, {"OWLMANAGER_ALLOW_INSECURE_HTTP": "1"})
        env.start()
        self.addCleanup(env.stop)
        archive = self.dir / "package.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("main.py", "print()" * 50)
        self.package = archive.read_bytes()
        self.manifest = json.dumps(
            {
                "version": "99.0.0",
                "url": "/downloads/app.zip",
                "sha256": hashlib.sha256(self.package).hexdigest(),
                "size_bytes": len(self.package),
            }
        ).encode()

    def _check(self, *servers: LocalServer, **kwargs) -> updater.UpdateCheckResult:
        return updater.check_for_updates("1.0.0", [server.url for server in servers], **kwargs)

    def test_next_address_answers_when_the_first_is_down(self) -> None:
        down, up = self.serve(drop), self.serve(lambda r: reply(r, self.manifest))
        result = self._check(down, up)
        self.assertTrue(result.update_available)
        self.assertEqual((result.endpoint_used, len(down.requests)), (up.url, 2))

    def test_silent_server_is_not_asked_for_every_path(self) -> None:
        server = LocalServer(lambda r: server.hang(r))
        self.addCleanup(server.close)
        result = self._check(server, timeout=0.2)
        self.assertIsNone(result.manifest)
        self.assertEqual(len(server.requests), 2)
        self.assertIn("did not answer in time", result.errors[0])

    def test_missing_path_is_skipped(self) -> None:
        server = self.serve(lambda r: reply(r, status=404), lambda r: reply(r, self.manifest))
        self.assertTrue(self._check(server).update_available)

    def test_check_can_be_cancelled(self) -> None:
        stop = threading.Event()
        stop.set()
        with net.cancelled_by(stop), self.assertRaises(NetCancelled):
            self._check(self.serve(drop))

    def _download(self, server: LocalServer, **kwargs) -> Path:
        manifest = self._check(self.serve(lambda r: reply(r, self.manifest))).manifest
        manifest = dataclasses.replace(manifest, url=server.url + "/downloads/app.zip")
        return updater.download_update(manifest, self.dir / "updates", [server.url], **kwargs)

    def test_download_that_breaks_off_starts_again(self) -> None:
        half = self.package[:20]
        server = self.serve(lambda r: reply(r, half, announce=len(self.package)), lambda r: reply(r, self.package))
        self.assertEqual(self._download(server).read_bytes(), self.package)

    def test_wrong_file_is_refused_at_once(self) -> None:
        server = self.serve(lambda r: reply(r, b"x" * len(self.package)))
        with self.assertRaises(updater.IntegrityError):
            self._download(server)
        self.assertEqual((len(server.requests), list((self.dir / "updates").iterdir())), (1, []))

    def test_cancel_while_waiting_for_the_next_try(self) -> None:
        self.patch(net, "RETRY_WAIT", 8)
        stop = threading.Event()
        threading.Timer(0.2, stop.set).start()
        started = time.monotonic()
        with self.assertRaises(updater.CancelledError):
            self._download(self.serve(drop), cancel_event=stop)
        self.assertLess(time.monotonic() - started, 4)

    def test_plain_http_needs_permission(self) -> None:
        server = self.serve(lambda r: reply(r, self.manifest))
        with mock.patch.dict(os.environ, {"OWLMANAGER_ALLOW_INSECURE_HTTP": ""}):
            self.assertIsNone(self._check(server).manifest)
        self.assertEqual(server.requests, [])

    def test_probe_tells_a_busy_server_from_a_missing_one(self) -> None:
        busy, down = self.serve(lambda r: reply(r, status=503)), self.serve(drop)
        first, second = updater.probe_update_endpoints([busy.url, down.url])
        self.assertEqual((first.reachable, first.status_code), (True, 503))
        self.assertEqual((second.reachable, second.status_code), (False, None))


class InspectorTests(BadConnectionTestCase):
    def test_failed_download_is_explained(self) -> None:
        self.patch(nvidia_profile, "get_data_dir", lambda: self.dir)
        self.patch(nvidia_profile, "INSPECTOR_URL", self.serve(drop).url)
        with self.assertRaises(nvidia_profile.NvidiaError) as caught:
            nvidia_profile.fetch_inspector()
        self.assertIn("could not be downloaded", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
