"""The 0.5 ms timer request: where it can reach the game, and the real call on Windows."""

from __future__ import annotations

import sys
import unittest
from unittest import mock

from owlmanager76 import system_timer
from owlmanager76.system_timer import TimerRequest, reach


class ReachTests(unittest.TestCase):
    def test_depends_on_the_windows_version(self) -> None:
        for build, expected in {
            17763: "all", 18363: "all",  # Windows 10 before version 2004
            19041: "self", 19045: "self",  # Windows 10 2004 to 22H2
            20348: "switch", 22000: "switch", 26200: "switch",  # Server 2022 and Windows 11
        }.items():
            self.assertEqual(reach(build), expected, build)

    @unittest.skipIf(sys.platform == "win32", "Windows has the timer")
    def test_not_on_linux(self) -> None:
        self.assertEqual(reach(), "none")

    def test_turning_the_switch_off_removes_only_that_value(self) -> None:
        on, off = system_timer._reg_args(True), system_timer._reg_args(False)
        self.assertEqual(on[0], "add")
        self.assertEqual(off[0], "delete")
        self.assertEqual(off[off.index("/v") + 1], "GlobalTimerResolutionRequests")

    def test_switch_already_set_asks_for_nothing(self) -> None:
        with (
            mock.patch.object(system_timer, "shared_requests_on", lambda: True),
            mock.patch.object(system_timer, "run_elevated", side_effect=AssertionError),
        ):
            system_timer.set_shared_requests(True)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WindowsTests(unittest.TestCase):
    def test_request_reaches_half_a_millisecond(self) -> None:
        request = TimerRequest()
        request.set(True)
        self.addCleanup(request.set, False)
        self.assertTrue(request.active)
        self.assertLessEqual(system_timer.current_ms(), 1.0)  # some virtual machines stop at 1 ms
        request.set(False)
        self.assertFalse(request.active)
        self.assertGreater(system_timer.current_ms(), 0)

    def test_reads_the_windows_setting(self) -> None:
        self.assertIn(system_timer.shared_requests_on(), (True, False))


if __name__ == "__main__":
    unittest.main()
