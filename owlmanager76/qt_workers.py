"""Thread-safe QThread + QObject worker runner for PyQt6 OwlManager76."""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal

from . import net
from .logger import emit, emit_exception


class TaskWorker(QObject):
    """Runs a Python callable on a worker QThread and emits typed signals."""

    finished = pyqtSignal(object)
    failed = pyqtSignal(object)
    progress = pyqtSignal(int, str)

    def __init__(self, fn: Callable[..., Any], pass_progress: bool = False) -> None:
        super().__init__()
        self._fn = fn
        self._pass_progress = pass_progress
        self._lock = threading.Lock()
        self._latest: tuple[int, str] | None = None  # progress the window has not got yet
        self._drawing = False  # the window has not finished with the last progress it got

    def _report(self, pct: int, msg: str) -> None:
        """Pass progress on only as fast as the window draws it, so that a fast task can't flood it."""
        with self._lock:
            self._latest = (int(pct), str(msg))
            if self._drawing:
                return
        self.send_latest()

    def send_latest(self) -> None:
        with self._lock:
            latest, self._latest = self._latest, None
            self._drawing = latest is not None
            if latest is not None:
                self.progress.emit(*latest)  # inside the lock, so that an older step can't overtake a newer one

    def run(self) -> None:
        try:
            if self._pass_progress:
                try:
                    result = self._fn(self._report)
                finally:
                    self.send_latest()  # the last step is always shown
            else:
                result = self._fn()
        except Exception as exc:
            self.failed.emit(exc)
        except BaseException as exc:
            self.failed.emit(RuntimeError(f"{type(exc).__name__}: {exc}"))
        else:
            self.finished.emit(result)


_LIVE_PAIRS: set[tuple[QThread, TaskWorker]] = set()


class BackgroundRunner:
    """Retains live QThread references until completion so GC never destroys active threads."""

    def __init__(self) -> None:
        self._active: list[tuple[QThread, TaskWorker]] = []

    @property
    def busy(self) -> bool:
        return bool(self._active)

    def start(
        self,
        fn: Callable[..., Any],
        on_ok: Callable[[Any], None],
        on_err: Callable[[Exception], None],
        on_progress: Callable[[int, str], None] | None = None,
    ) -> None:
        thread = QThread()
        worker = TaskWorker(fn, pass_progress=on_progress is not None)
        worker.moveToThread(thread)

        pair = (thread, worker)
        self._active.append(pair)
        _LIVE_PAIRS.add(pair)

        def _cleanup() -> None:
            if pair in self._active:
                self._active.remove(pair)
            _LIVE_PAIRS.discard(pair)
            worker.deleteLater()
            thread.deleteLater()

        def _handle_ok(res: Any) -> None:
            try:
                on_ok(res)
            except Exception as cb_exc:
                emit_exception("Background task completion callback failed", cb_exc)
                try:
                    on_err(cb_exc)
                except Exception as err_exc:
                    emit_exception("Background task error callback failed", err_exc)
            finally:
                thread.quit()

        def _handle_err(exc: Exception) -> None:
            try:
                on_err(exc)
            except Exception as err_exc:
                emit_exception("Background task error callback failed", err_exc)
            finally:
                thread.quit()

        thread.started.connect(worker.run)
        thread.finished.connect(_cleanup)
        if on_progress is not None:

            def _handle_progress(pct: int, msg: str) -> None:
                try:
                    on_progress(pct, msg)
                finally:
                    worker.send_latest()

            worker.progress.connect(_handle_progress, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(_handle_ok)
        worker.failed.connect(_handle_err)
        thread.start()


class _WindowThread(QObject):
    """Runs functions on the window's thread, whichever thread asks for it."""

    call = pyqtSignal(object)

    def __init__(self) -> None:
        super().__init__()
        self.call.connect(lambda fn: fn(), Qt.ConnectionType.QueuedConnection)


_window_thread: _WindowThread | None = None


@dataclass(eq=False)
class _Job:
    fn: Callable[[threading.Event], Any]
    on_ok: Callable[[Any], None]
    on_err: Callable[[Exception], None] | None
    cancel: threading.Event = field(default_factory=threading.Event)


class TaskGroup:
    """Runs network jobs beside the window, a few at a time, and can drop them all at once.

    Make and use it on the window's thread. Callbacks run there too, and never after cancel() or after the owner
    is destroyed. Nothing is shown when a job fails: that is up to on_err. Jobs that change files belong in
    BackgroundRunner, because a dropped job is not waited for.
    """

    def __init__(self, owner: QObject | None = None, limit: int = 4) -> None:
        global _window_thread
        if _window_thread is None:
            _window_thread = _WindowThread()
        self._window = _window_thread
        self._limit = limit
        self._waiting: deque[_Job] = deque()
        self._running: set[_Job] = set()
        if owner is not None:
            owner.destroyed.connect(self.cancel)

    @property
    def busy(self) -> bool:
        return bool(self._waiting or self._running)

    def start(
        self,
        fn: Callable[[threading.Event], Any],
        on_ok: Callable[[Any], None],
        on_err: Callable[[Exception], None] | None = None,
    ) -> None:
        """Run fn(cancel) on another thread. Requests it makes through net stop when the group is cancelled."""
        self._waiting.append(_Job(fn, on_ok, on_err))
        self._fill()

    def cancel(self) -> None:
        """Drop every job. Their places are free at once, also when a server still keeps one waiting."""
        self._waiting.clear()
        for job in self._running:
            job.cancel.set()
        self._running.clear()

    def _fill(self) -> None:
        while self._waiting and len(self._running) < self._limit:
            job = self._waiting.popleft()
            self._running.add(job)
            # A daemon thread, so that a silent server can't keep the app from closing
            threading.Thread(target=self._work, args=(job,), name="net", daemon=True).start()

    def _work(self, job: _Job) -> None:
        result, error = None, None
        try:
            with net.cancelled_by(job.cancel):
                result = job.fn(job.cancel)
        except Exception as exc:
            error = exc
        try:
            self._window.call.emit(lambda: self._finish(job, result, error))
        except RuntimeError:  # the app is closing and its Qt objects are gone
            pass

    def _finish(self, job: _Job, result: Any, error: Exception | None) -> None:
        if job not in self._running:
            return
        self._running.discard(job)
        self._fill()
        try:
            if error is None:
                job.on_ok(result)
            elif job.on_err is not None:
                job.on_err(error)
            else:
                emit("DEBUG", f"Background request failed: {type(error).__name__}: {error}")
        except Exception as exc:
            emit_exception("Background request callback failed", exc)
