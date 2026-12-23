"""Builds small BA2 archives, byte by byte, for the BA2 tests."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

SENTINEL = 0xBAADF00D


def _crc(text: str) -> int:
    crc = 0
    for byte in text.lower().encode("utf-8"):
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xEDB88320 if crc & 1 else 0)
    return crc


def _hash_fields(path: str) -> tuple[int, bytes, int]:
    folder, _, name = path.replace("/", "\\").rpartition("\\")
    stem, _, ext = name.rpartition(".")
    return _crc(stem), ext.lower().encode("ascii")[:4].ljust(4, b"\0"), _crc(folder)


def _names(paths: list[str]) -> bytes:
    out = b""
    for p in paths:
        raw = p.encode("utf-8")
        out += struct.pack("<H", len(raw)) + raw
    return out


def write_general(
    target: Path,
    files: list[tuple[str, bytes, bool]],
    *,
    version: int = 1,
    names: bool = True,
    hash_paths: dict[str, str] | None = None,
) -> Path:
    """files: (path, data, compress)."""
    extra = b"" if version in (1, 7, 8) else struct.pack("<Q", 1)
    if version == 3:
        extra += struct.pack("<I", 0)
    offset = 24 + len(extra) + 36 * len(files)
    records, blob = b"", b""
    for path, data, compress in files:
        stored = zlib.compress(data) if compress else data
        name_hash, ext, dir_hash = _hash_fields((hash_paths or {}).get(path, path))
        records += struct.pack("<I4sIBBH", name_hash, ext, dir_hash, 0, 1, 16)
        records += struct.pack("<QIII", offset + len(blob), len(stored) if compress else 0, len(data), SENTINEL)
        blob += stored
    names_at = offset + len(blob) if names else 0
    head = struct.pack("<4sI4sIQ", b"BTDX", version, b"GNRL", len(files), names_at)
    target.write_bytes(head + extra + records + blob + (_names([f[0] for f in files]) if names else b""))
    return target


def write_texture(
    target: Path,
    path: str,
    *,
    width: int,
    height: int,
    dxgi: int,
    mips: list[bytes],
    cubemap: bool = False,
    compress: bool = True,
) -> Path:
    """One texture, one chunk per entry of mips."""
    name_hash, ext, dir_hash = _hash_fields(path)
    offset = 24 + 24 + 24 * len(mips)
    record = struct.pack("<I4sIBBH", name_hash, ext, dir_hash, 0, len(mips), 24)
    record += struct.pack("<HHBBBB", height, width, len(mips), dxgi, int(cubemap), 8)
    blob = b""
    for level, data in enumerate(mips):
        stored = zlib.compress(data) if compress else data
        record += struct.pack(
            "<QIIHHI", offset + len(blob), len(stored) if compress else 0, len(data), level, level, SENTINEL
        )
        blob += stored
    head = struct.pack("<4sI4sIQ", b"BTDX", 1, b"DX10", 1, offset + len(blob))
    target.write_bytes(head + record + blob + _names([path]))
    return target
