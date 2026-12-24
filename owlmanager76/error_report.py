"""Builds the text of an error report that is safe to post in public."""

from __future__ import annotations

import datetime as _dt
import platform
import re
import sys
import traceback
from pathlib import Path

from . import VERSION_NAME, __version__
from .config import load_config
from .logger import get_recent_log_lines

_LOG_LINES = 60
_USER_FOLDER = re.compile(r"((?:[A-Za-z]:)?[\\/]+(?:users|home)[\\/]+)[^\\/:*?\"'<>|\r\n]+", re.IGNORECASE)
_URL_SECRET = re.compile(r"([?&](?:key|apikey|api_key|md5|expires|user_id|token)=)[^&\s\"']+", re.IGNORECASE)


def redact(text: str, api_key: str = "") -> str:
    """Take out what identifies the user: the home folder, user names in paths, and keys."""
    if api_key:
        text = text.replace(api_key, "<key removed>")
    text = _URL_SECRET.sub(r"\1<removed>", text)
    home = str(Path.home())
    if len(home) > 3:  # never a bare drive or "/"
        for form in {home.replace("\\", "\\\\"), home, home.replace("\\", "/")}:
            text = re.sub(re.escape(form) + r"(?![\w.-])", "~", text, flags=re.IGNORECASE)
    return _USER_FOLDER.sub(r"\1<user>", text)


def summarize(exc: BaseException) -> str:
    text = str(exc).strip()
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def build_report(context: str, exc: BaseException) -> str:
    """Return the full report: app and system facts, the traceback and the last log lines."""
    api_key = settings = ""
    try:
        cfg = load_config()
        api_key = cfg.effective_api_key()
        settings = f"language {cfg.language}, theme {cfg.theme}, mode {cfg.ui_mode or 'advanced'}, edition {cfg.game_edition}"
    except Exception as cfg_exc:  # a damaged settings file may be the very error being reported
        settings = f"could not be read ({summarize(cfg_exc)})"
    qt = sys.modules.get("PyQt6.QtCore")
    lines = [
        "OwlManager76 error report",
        "",
        f"Time:     {_dt.datetime.now():%Y-%m-%d %H:%M:%S}",
        f"Version:  {VERSION_NAME}, {__version__} ({'packaged app' if getattr(sys, 'frozen', False) else 'Python source'})",
        f"System:   {platform.platform()} ({platform.machine()})",
        f"Python:   {platform.python_version()}, Qt {qt.qVersion() if qt else 'not loaded'}",
        f"Settings: {settings}",
        f"Context:  {context}",
        f"Error:    {summarize(exc)}",
        "",
        "".join(traceback.format_exception(exc)).rstrip(),
        "",
        f"Last {_LOG_LINES} log lines",
        *(line for _level, line in get_recent_log_lines()[-_LOG_LINES:]),
    ]
    return redact("\n".join(lines), api_key) + "\n"
