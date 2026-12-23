"""Adapter over the existing pure-Python ba2_engine.py and ba2_studio.py."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Optional

from .i18n import tr


def load_ba2_engine(tool_dir: Path) -> Any:
    """Import ba2_engine from the user's existing _c_o_mpile directory."""
    engine_file = tool_dir / "ba2_engine.py"
    if not engine_file.is_file():
        raise FileNotFoundError(tr("ba2_engine.py not found in {tool_dir}", tool_dir=tool_dir))
    dir_str = str(tool_dir)
    if dir_str not in sys.path:
        sys.path.insert(0, dir_str)
    import ba2_engine  # type: ignore[import-not-found]
    return ba2_engine


def list_ba2_files(data_dir: Path) -> list[Path]:
    if not data_dir.is_dir():
        return []
    return sorted(
        (p for p in data_dir.iterdir() if p.is_file() and p.suffix.lower() == ".ba2"),
        key=lambda p: p.name.lower(),
    )


def inspect_ba2(tool_dir: Path, ba2_path: Path) -> dict[str, Any]:
    engine = load_ba2_engine(tool_dir)
    archive = engine.read_ba2(ba2_path)
    entries = [
        {
            "path": e.path,
            "size": int(e.effective_size),
            "compressed": bool(e.is_compressed),
        }
        for e in archive.entries
        if e.status != "removed"
    ]
    return {
        "name": ba2_path.name,
        "format": archive.archive_type,
        "version": archive.version,
        "count": len(entries),
        "entries": entries,
    }


def extract_ba2(
    tool_dir: Path,
    ba2_path: Path,
    dest_dir: Path,
    overwrite: bool = True,
    progress_cb: Optional[Callable[[Any], None]] = None,
) -> tuple[int, list[str]]:
    engine = load_ba2_engine(tool_dir)
    archive = engine.read_ba2(ba2_path)
    return engine.extract_entries(
        archive,
        archive.entries,
        dest_dir,
        overwrite=overwrite,
        progress_cb=progress_cb,
    )


def audit_ba2(tool_dir: Path, ba2_path: Path) -> dict[str, Any]:
    engine = load_ba2_engine(tool_dir)
    archive = engine.read_ba2(ba2_path)
    report = engine.audit_ba2_for_fo76(archive)
    return {
        "passed": bool(report.passed),
        "errors": int(report.error_count),
        "warnings": int(report.warn_count),
        "info": int(report.info_count),
        "findings": [
            {
                "severity": str(f.severity),
                "message": str(getattr(f, "message", f)),
            }
            for f in report.findings
        ],
    }


def launch_ba2_studio(tool_dir: Path, ba2_path: Path | None = None) -> None:
    """Launch the existing ba2_studio.py GUI as a detached process."""
    studio = tool_dir / "ba2_studio.py"
    if not studio.is_file():
        raise FileNotFoundError(tr("ba2_studio.py not found in {tool_dir}", tool_dir=tool_dir))
    cmd = [sys.executable, str(studio)]
    if ba2_path is not None and ba2_path.is_file():
        cmd.append(str(ba2_path))
    subprocess.Popen(cmd, cwd=str(tool_dir))
