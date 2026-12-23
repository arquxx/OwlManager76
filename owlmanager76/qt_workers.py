"""Thread-safe QThread + QObject worker runner for PyQt6 OwlManager76."""

from __future__ import annotations

from typing import Any, Callable
from PyQt6.QtCore import QObject, QThread, pyqtSignal

from .logger import emit_exception


class TaskWorker(QObject):
    """Runs a Python callable on a worker QThread and emits typed signals."""

    finished = pyqtSignal(object)
    failed = pyqtSignal(object)
    progress = pyqtSignal(int, str)

    def __init__(self, fn: Callable[..., Any], pass_progress: bool = False) -> None:
        super().__init__()
        self._fn = fn
        self._pass_progress = pass_progress

    def run(self) -> None:
        try:
            if self._pass_progress:
                result = self._fn(lambda pct, msg: self.progress.emit(int(pct), str(msg)))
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
            worker.progress.connect(on_progress)
        worker.finished.connect(_handle_ok)
        worker.failed.connect(_handle_err)
        thread.start()
