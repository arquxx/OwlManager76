"""Waiting for something to happen in a window, without a fixed pause."""

from __future__ import annotations

import time
from collections.abc import Callable

from PyQt6.QtTest import QTest


def wait_until(condition: Callable[[], object], seconds: float = 10) -> bool:
    """Run the event loop until the condition is true. Returns False when that takes too long."""
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            return False
        QTest.qWait(5)
    return True
