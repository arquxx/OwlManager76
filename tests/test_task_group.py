"""Tests for running many small network jobs beside the window."""

from __future__ import annotations

import os
import threading
import time
import unittest
from collections.abc import Callable

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import sip
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget

from owlmanager76 import net
from owlmanager76.qt_workers import BackgroundRunner, TaskGroup

from qt_wait import wait_until


class TaskGroupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.release = threading.Event()  # lets the jobs that wait finish
        self.addCleanup(self.release.set)
        self.results: list[object] = []

    def until(self, condition: Callable[[], bool]) -> None:
        self.assertTrue(wait_until(condition), "nothing happened in ten seconds")

    def settle(self) -> None:
        """Let the jobs finish and give wrong callbacks the time to show up."""
        self.release.set()
        QTest.qWait(150)

    def test_work_runs_beside_the_window_and_the_answer_comes_back_to_it(self) -> None:
        threads: list[int] = []
        group = TaskGroup()
        group.start(lambda _cancel: threads.append(threading.get_ident()), lambda _res: threads.append(threading.get_ident()))
        self.until(lambda: len(threads) == 2)
        self.assertNotEqual(threads[0], threading.get_ident())
        self.assertEqual(threads[1], threading.get_ident())

    def test_window_keeps_running_while_a_server_is_silent(self) -> None:
        TaskGroup().start(lambda _cancel: self.release.wait(5), self.results.append)
        started = time.monotonic()
        QTest.qWait(50)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(self.results, [])

    def test_no_more_jobs_at_once_than_the_limit(self) -> None:
        lock, now, most = threading.Lock(), [0], [0]

        def work(_cancel: threading.Event) -> None:
            with lock:
                now[0] += 1
                most[0] = max(most[0], now[0])
            time.sleep(0.01)
            with lock:
                now[0] -= 1

        group = TaskGroup(limit=3)
        for _ in range(30):
            group.start(work, self.results.append)
        self.until(lambda: len(self.results) == 30)
        self.assertEqual(most[0], 3)

    def test_failure_goes_to_the_caller(self) -> None:
        def work(_cancel: threading.Event) -> None:
            raise net.NetError("no answer", "timeout")

        TaskGroup().start(work, self.fail, self.results.append)
        self.until(lambda: bool(self.results))
        self.assertEqual(self.results[0].kind, "timeout")

    def test_failure_without_a_handler_is_quiet_and_frees_its_place(self) -> None:
        group = TaskGroup(limit=1)
        group.start(lambda _cancel: 1 / 0, self.fail)
        group.start(lambda _cancel: "next", self.results.append)
        self.until(lambda: self.results == ["next"])

    def test_callback_that_fails_does_not_stop_the_others(self) -> None:
        group = TaskGroup(limit=1)
        group.start(lambda _cancel: 0, lambda _res: 1 / 0)
        group.start(lambda _cancel: "next", self.results.append)
        self.until(lambda: self.results == ["next"])

    def test_cancel_drops_waiting_and_running_jobs(self) -> None:
        begun: list[int] = []

        def work(number: int) -> Callable[[threading.Event], int]:
            def run(_cancel: threading.Event) -> int:
                begun.append(number)
                self.release.wait(5)
                return number

            return run

        group = TaskGroup(limit=2)
        for number in range(10):
            group.start(work(number), self.results.append, self.results.append)
        self.until(lambda: len(begun) == 2)
        group.cancel()
        self.assertFalse(group.busy)
        self.settle()
        self.assertEqual((len(begun), self.results), (2, []))

    def test_cancel_frees_the_places_of_jobs_that_still_hang(self) -> None:
        group = TaskGroup(limit=1)
        group.start(lambda _cancel: self.release.wait(5), self.fail)
        group.cancel()
        group.start(lambda _cancel: "new page", self.results.append)
        self.until(lambda: self.results == ["new page"])
        self.assertFalse(self.release.is_set())

    def test_cancel_reaches_the_requests_inside_the_job(self) -> None:
        seen: list[BaseException] = []

        def work(cancel: threading.Event) -> None:
            cancel.wait(5)
            try:
                net.request("http://127.0.0.1:9/")
            except net.NetError as exc:
                seen.append(exc)

        group = TaskGroup()
        group.start(work, self.fail)
        group.cancel()
        self.until(lambda: bool(seen))
        self.assertIsInstance(seen[0], net.NetCancelled)

    def test_no_callback_after_the_window_is_gone(self) -> None:
        window = QWidget()
        group = TaskGroup(window)
        group.start(lambda _cancel: self.release.wait(5), self.results.append, self.results.append)
        sip.delete(window)
        self.settle()
        self.assertEqual(self.results, [])

    def test_no_callback_after_the_window_is_gone_even_with_the_answer_on_its_way(self) -> None:
        window = QWidget()
        group = TaskGroup(window)
        done = threading.Event()
        group.start(lambda _cancel: done.set(), self.results.append)
        done.wait(5)
        time.sleep(0.05)  # the answer is now waiting for the window's event loop
        sip.delete(window)
        self.settle()
        self.assertEqual(self.results, [])


class ProgressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_step_before_a_long_wait_is_shown(self) -> None:
        shown: list[str] = []
        waiting = threading.Event()
        self.addCleanup(waiting.set)

        def work(report: Callable[[int, str], None]) -> None:
            report(1, "first")
            report(2, "second")
            report(3, "waiting for you")
            waiting.wait(10)

        BackgroundRunner().start(work, lambda _res: None, self.fail, lambda _pct, text: shown.append(text))
        self.assertTrue(wait_until(lambda: shown and shown[-1] == "waiting for you"), shown)

    def test_fast_progress_does_not_flood_the_window(self) -> None:
        shown: list[tuple[int, str]] = []
        result: list[object] = []

        def work(report: Callable[[int, str], None]) -> str:
            for step in range(20_000):
                report(step // 200, f"step {step}")
            return "done"

        def show(percent: int, text: str) -> None:
            shown.append((percent, text))
            time.sleep(0.005)  # drawing takes a moment

        runner = BackgroundRunner()
        runner.start(work, result.append, result.append, show)
        self.assertTrue(wait_until(lambda: bool(result)))
        self.app.processEvents()
        self.assertEqual(result, ["done"])
        self.assertEqual(shown[-1], (99, "step 19999"))
        self.assertLess(len(shown), 1000)


if __name__ == "__main__":
    unittest.main()
