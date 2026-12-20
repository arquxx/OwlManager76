"""Structured rotating file logger + UI callback fanout for OwlManager76."""

from __future__ import annotations

import datetime as _dt
import logging
import os
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable

from .paths import get_log_dir

LOG_DIR = get_log_dir()
LOG_FILE = LOG_DIR / "owlmanager76.log"

_UI_CALLBACK: Callable[[str, str], None] | None = None
_LOGGER: logging.Logger | None = None


def get_logger() -> logging.Logger:
    global _LOGGER
    if _LOGGER is not None:
        return _LOGGER
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("owlmanager76")
    logger.setLevel(logging.DEBUG)
    if not logger.handlers:
        handler = RotatingFileHandler(
            LOG_FILE,
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(handler)
    _LOGGER = logger
    return logger


def set_ui_sink(cb: Callable[[str, str], None] | None) -> None:
    global _UI_CALLBACK
    _UI_CALLBACK = cb


def emit(level: str, message: str) -> None:
    """Log to rotating file and push a formatted line to the in-app Activity Log."""
    lvl = level.upper()
    if lvl not in ("INFO", "OK", "WARN", "ERROR", "DEBUG"):
        lvl = "INFO"
    logger = get_logger()
    py_level = {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "OK": logging.INFO,
        "WARN": logging.WARNING,
        "ERROR": logging.ERROR,
    }[lvl]
    logger.log(py_level, message)
    if _UI_CALLBACK is not None:
        stamp = _dt.datetime.now().strftime("%H:%M:%S")
        try:
            _UI_CALLBACK(lvl, f"[{stamp}] [{lvl:<5}] {message}")
        except Exception:
            pass


def emit_exception(context: str, exc: BaseException) -> None:
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    get_logger().error("%s: %s\n%s", context, exc, tb)
    emit("ERROR", f"{context}: {exc}")
