"""Read, extract and check BA2 archives (the "BTDX" format) without any outside tool.

Layout, all little-endian:
- Header, 24 bytes: magic, version, type (GNRL, DX10 or GNMF), file count, offset of the name table.
  Starfield archives (versions 2 and 3) add 8 or 12 bytes.
- One record per file: name hash, extension, folder hash, then its chunks. GNRL files have one chunk.
  DX10 textures are stored without their DDS header, one chunk per group of mip levels.
- The file data, then the name table: a 16-bit length and the path, in the same order as the records.
"""

from __future__ import annotations

import errno
import os
import re
import struct
import tempfile
import zlib
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from .i18n import N_, tr

FO76_VERSION = 1
_VERSION_GAMES = {2: "Starfield", 3: "Starfield", 7: N_("newer Fallout 4"), 8: N_("newer Fallout 4")}
_CHUNK_SENTINEL = 0xBAADF00D
_IO_BLOCK = 1024 * 1024
_MAX_LISTED = 20
_SOUND_EXTS = (".xwm", ".wav", ".fuz")

_BAD_PATH_CHARS = re.compile(r'[\x00-\x1f<>:"|?*]')
_WIN_RESERVED = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.IGNORECASE)


class Ba2Error(ValueError):
    """The archive, or one file in it, cannot be read."""


@dataclass(frozen=True)
class Ba2Chunk:
    offset: int
    packed: int  # 0 when stored without compression
    size: int


@dataclass(frozen=True)
class Ba2Texture:
    width: int
    height: int
    mips: int
    dxgi: int
    cubemap: bool


@dataclass(frozen=True)
class Ba2Entry:
    path: str  # with forward slashes
    hashes: tuple[int, bytes, int]
    chunks: tuple[Ba2Chunk, ...]
    texture: Ba2Texture | None = None
    status: str = "ok"

    @property
    def is_compressed(self) -> bool:
        return any(c.packed for c in self.chunks)

    @property
    def effective_size(self) -> int:
        """Size of the extracted file."""
        header = len(_dds_header(self.texture)) if self.texture else 0
        return header + sum(c.size for c in self.chunks)


@dataclass(frozen=True)
class Ba2Archive:
    path: Path
    version: int
    archive_type: str
    has_names: bool
    uses_lz4: bool
    entries: list[Ba2Entry]


@dataclass(frozen=True)
class ExtractProgress:
    done: int
    total: int
    path: str


@dataclass(frozen=True)
class Ba2Finding:
    severity: str  # ERROR | WARN | INFO
    message: str


@dataclass
class Ba2AuditReport:
    findings: list[Ba2Finding] = field(default_factory=list)
    error_count: int = 0
    warn_count: int = 0
    info_count: int = 0

    @property
    def passed(self) -> bool:
        return self.error_count == 0

    def add(self, severity: str, messages: list[str]) -> None:
        """Count every message, but list only the first few of a kind."""
        self.findings += [Ba2Finding(severity, m) for m in messages[:_MAX_LISTED]]
        if len(messages) > _MAX_LISTED:
            self.findings.append(Ba2Finding(severity, tr("...and {count} more like this.", count=len(messages) - _MAX_LISTED)))
        if severity == "ERROR":
            self.error_count += len(messages)
        elif severity == "WARN":
            self.warn_count += len(messages)
        else:
            self.info_count += len(messages)


# ── Reading ─────────────────────────────────────────────────────────────────


def _unpack(fh: BinaryIO, fmt: str) -> tuple:
    size = struct.calcsize(fmt)
    raw = fh.read(size)
    if len(raw) != size:
        raise Ba2Error(tr("This BA2 archive is cut off. Download or copy it again."))
    return struct.unpack(fmt, raw)


def _read_names(fh: BinaryIO, count: int) -> list[str]:
    names = []
    for _ in range(count):
        (length,) = _unpack(fh, "<H")
        (raw,) = _unpack(fh, f"<{length}s")
        try:
            name = raw.decode("utf-8")
        except UnicodeDecodeError:
            name = raw.decode("cp1252", errors="replace")
        names.append(name.rstrip("\0").replace("\\", "/"))
    return names


def read_ba2(path: Path) -> Ba2Archive:
    """Read the list of files. The file data itself is not read or checked."""
    path = Path(path)
    file_size = path.stat().st_size
    with path.open("rb") as fh:
        if fh.read(4) != b"BTDX":
            raise Ba2Error(tr("{name} is not a BA2 archive.", name=path.name))
        version, raw_type, count, names_at = _unpack(fh, "<I4sIQ")
        if version != FO76_VERSION and version not in _VERSION_GAMES:
            raise Ba2Error(tr("{name} uses BA2 version {version}, which is not supported.", name=path.name, version=version))
        if raw_type not in (b"GNRL", b"DX10", b"GNMF"):
            raise Ba2Error(tr("{name} has an unknown BA2 type.", name=path.name))
        if version in (2, 3):
            fh.seek(8, os.SEEK_CUR)
        uses_lz4 = version == 3 and _unpack(fh, "<I")[0] == 3
        if names_at > file_size:
            raise Ba2Error(tr("This BA2 archive is cut off. Download or copy it again."))

        # Stops at the end of the file, so a false file count cannot use up memory.
        records = []
        for _ in range(count):
            name_hash, ext, dir_hash, _flags, chunk_count, _size = _unpack(fh, "<I4sIBBH")
            texture = None
            if raw_type == b"DX10":
                height, width, mips, dxgi, flags, _tile = _unpack(fh, "<HHBBBB")
                texture = Ba2Texture(width, height, mips, dxgi, bool(flags & 1))
            elif raw_type == b"GNMF":
                fh.seek(32, os.SEEK_CUR)
            chunks = []
            for _ in range(chunk_count):
                offset, packed, size = _unpack(fh, "<QII")
                if raw_type != b"GNRL":
                    fh.seek(4, os.SEEK_CUR)  # first and last mip level
                if _unpack(fh, "<I")[0] != _CHUNK_SENTINEL:
                    raise Ba2Error(tr("The file list in {name} is damaged.", name=path.name))
                chunks.append(Ba2Chunk(offset, packed, size))
            records.append(((name_hash, ext, dir_hash), tuple(chunks), texture))

        if names_at:
            fh.seek(names_at)
            names = _read_names(fh, count)
        else:
            names = [
                f"{d:08x}/{n:08x}.{e.rstrip(bytes(1)).decode('ascii', errors='replace')}" for (n, e, d), _, _ in records
            ]
    return Ba2Archive(
        path=path,
        version=version,
        archive_type=raw_type.decode("ascii"),
        has_names=bool(names_at),
        uses_lz4=uses_lz4,
        entries=[Ba2Entry(name, *record) for name, record in zip(names, records)],
    )


def hash_path(path: str) -> tuple[int, bytes, int]:
    """Return the (name, extension, folder) hashes the game looks a file up by."""

    def crc(text: str) -> int:
        # The game's CRC-32 starts at 0 and skips the final inversion, unlike zlib's.
        return zlib.crc32(text.encode("utf-8"), 0xFFFFFFFF) ^ 0xFFFFFFFF

    folder, _, name = path.lower().replace("/", "\\").rpartition("\\")
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    return crc(stem), ext.encode("utf-8")[:4].ljust(4, b"\0"), crc(folder)


# ── File data ───────────────────────────────────────────────────────────────

_DXGI_FOURCC = {71: b"DXT1", 74: b"DXT3", 77: b"DXT5", 80: b"BC4U", 83: b"ATI2"}
# Bits per pixel, then the red, green, blue and alpha masks.
_DXGI_MASKS = {
    28: (32, 0x000000FF, 0x0000FF00, 0x00FF0000, 0xFF000000),
    87: (32, 0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000),
}
_DXGI_BLOCK_8 = {70, 71, 72, 79, 80, 81}
_DXGI_BLOCK_16 = {73, 74, 75, 76, 77, 78, 82, 83, 84, 94, 95, 96, 97, 98, 99}


def _dds_header(tex: Ba2Texture) -> bytes:
    """Rebuild the DDS header, which the archive leaves out."""
    flags = 0x1 | 0x2 | 0x4 | 0x1000  # caps, height, width, pixel format
    caps = 0x1000
    pitch = 0
    block = 8 if tex.dxgi in _DXGI_BLOCK_8 else 16 if tex.dxgi in _DXGI_BLOCK_16 else 0
    if block:
        flags |= 0x80000
        pitch = max(1, (tex.width + 3) // 4) * max(1, (tex.height + 3) // 4) * block
    elif tex.dxgi in _DXGI_MASKS:
        flags |= 0x8
        pitch = tex.width * _DXGI_MASKS[tex.dxgi][0] // 8
    if tex.mips > 1:
        flags |= 0x20000
        caps |= 0x400008
    if tex.cubemap:
        caps |= 0x8

    extended = b""
    if tex.dxgi in _DXGI_FOURCC:
        pixel_format = struct.pack("<II4s5I", 32, 0x4, _DXGI_FOURCC[tex.dxgi], 0, 0, 0, 0, 0)
    elif tex.dxgi in _DXGI_MASKS:
        pixel_format = struct.pack("<II4s5I", 32, 0x41, b"", *_DXGI_MASKS[tex.dxgi])
    else:
        pixel_format = struct.pack("<II4s5I", 32, 0x4, b"DX10", 0, 0, 0, 0, 0)
        extended = struct.pack("<5I", tex.dxgi, 3, 0x4 if tex.cubemap else 0, 1, 0)

    header = struct.pack("<4s7I44x", b"DDS ", 124, flags, tex.height, tex.width, pitch, 1, max(1, tex.mips))
    return header + pixel_format + struct.pack("<5I", caps, 0xFE00 if tex.cubemap else 0, 0, 0, 0) + extended


def _chunk_data(fh: BinaryIO, chunk: Ba2Chunk) -> Iterator[bytes]:
    fh.seek(chunk.offset)
    inflate = zlib.decompressobj() if chunk.packed else None
    to_read = chunk.packed or chunk.size
    written = 0
    while to_read:
        raw = fh.read(min(to_read, _IO_BLOCK))
        if not raw:
            raise Ba2Error(tr("its data is cut off"))
        to_read -= len(raw)
        if inflate is None:
            written += len(raw)
            yield raw
            continue
        while raw:
            try:
                out = inflate.decompress(raw, _IO_BLOCK)
            except zlib.error as exc:
                raise Ba2Error(tr("its data is damaged")) from exc
            written += len(out)
            if written > chunk.size:
                raise Ba2Error(tr("its data is larger than the archive says"))
            yield out
            raw = inflate.unconsumed_tail
    # Output can still be waiting after the last input was taken in.
    while inflate is not None and not inflate.eof:
        out = inflate.decompress(b"", _IO_BLOCK)
        if not out:
            break
        written += len(out)
        if written > chunk.size:
            raise Ba2Error(tr("its data is larger than the archive says"))
        yield out
    if written != chunk.size or (inflate is not None and not inflate.eof):
        raise Ba2Error(tr("its data is cut off"))


def _entry_data(fh: BinaryIO, archive: Ba2Archive, entry: Ba2Entry) -> Iterator[bytes]:
    if archive.archive_type == "GNMF":
        raise Ba2Error(tr("PlayStation textures cannot be extracted"))
    if archive.uses_lz4 and entry.is_compressed:
        raise Ba2Error(tr("Starfield's LZ4 compression is not supported"))
    if entry.texture:
        yield _dds_header(entry.texture)
    for chunk in entry.chunks:
        yield from _chunk_data(fh, chunk)


# ── Extracting ──────────────────────────────────────────────────────────────


def _path_problem(path: str) -> str | None:
    for part in path.split("/"):
        if part in ("", ".", "..") or _BAD_PATH_CHARS.search(part) or part[-1] in ". ":
            return tr("its path is not safe to write")
        if _WIN_RESERVED.fullmatch(part):
            return tr("Windows reserves this file name")
    return None


def _write_entry(fh: BinaryIO, archive: Ba2Archive, entry: Ba2Entry, root: Path, overwrite: bool) -> bool:
    problem = _path_problem(entry.path)
    if problem:
        raise Ba2Error(problem)
    target = root / entry.path
    if not target.parent.resolve().is_relative_to(root):
        raise Ba2Error(tr("a linked folder leads outside the chosen folder"))
    if not overwrite and os.path.lexists(target):
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the target first, so a damaged file never replaces a good one.
    fd, tmp_name = tempfile.mkstemp(prefix=".owl_", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            for block in _entry_data(fh, archive, entry):
                out.write(block)
        if os.name != "nt":
            os.chmod(tmp_name, 0o644)  # mkstemp makes files only their owner can read
        os.replace(tmp_name, target)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return True


def extract_entries(
    archive: Ba2Archive,
    entries: Iterable[Ba2Entry],
    dest_dir: Path,
    overwrite: bool = True,
    progress_cb: Callable[[ExtractProgress], None] | None = None,
) -> tuple[int, list[str]]:
    """Extract files, keeping their folders. Returns how many were written, and one message per failed file."""
    todo = list(entries)
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    root = dest_dir.resolve()
    written = 0
    errors: list[str] = []
    with archive.path.open("rb") as fh:
        for done, entry in enumerate(todo, start=1):
            try:
                written += _write_entry(fh, archive, entry, root, overwrite)
            except (Ba2Error, OSError) as exc:
                if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
                    raise
                errors.append(f"{entry.path}: {exc}")
            if progress_cb is not None:
                progress_cb(ExtractProgress(done, len(todo), entry.path))
    return written, errors


# ── Checking ────────────────────────────────────────────────────────────────


def audit_ba2_for_fo76(archive: Ba2Archive) -> Ba2AuditReport:
    """Look for problems in Fallout 76. Reads all of the archive's data to find damage."""
    report = Ba2AuditReport()
    if archive.version != FO76_VERSION:
        report.add(
            "ERROR",
            [
                tr(
                    "This archive was made for {game} (BA2 version {version}). Fallout 76 uses version {expected}.",
                    game=tr(_VERSION_GAMES[archive.version]),
                    version=archive.version,
                    expected=FO76_VERSION,
                )
            ],
        )
    if archive.archive_type == "GNMF":
        report.add("ERROR", [tr("This archive holds PlayStation textures, which do not work on PC.")])
    if not archive.entries:
        report.add("WARN", [tr("This archive has no files in it.")])
    elif not archive.has_names:
        report.add("WARN", [tr("This archive has no file names, so files are listed by their hashes.")])

    unsafe, damaged, repeated, mismatched, sounds = [], [], [], [], []
    seen: set[str] = set()
    can_read_data = archive.archive_type != "GNMF" and not archive.uses_lz4
    with archive.path.open("rb") as fh:
        for entry in archive.entries:
            key = entry.path.lower()
            if _path_problem(entry.path):
                unsafe.append(f"{entry.path}: {_path_problem(entry.path)}.")
            if key in seen:
                repeated.append(tr("{path}: is in the archive more than once.", path=entry.path))
            seen.add(key)
            # Other characters depend on the code page the archive was packed with.
            if archive.has_names and entry.path.isascii() and hash_path(entry.path) != entry.hashes:
                mismatched.append(tr("{path}: its name does not match its hash, so the game may not find it.", path=entry.path))
            if entry.is_compressed and key.endswith(_SOUND_EXTS):
                sounds.append(tr("{path}: is a compressed sound, which may not play. Pack sounds without compression.", path=entry.path))
            if can_read_data:
                try:
                    for _ in _entry_data(fh, archive, entry):
                        pass
                except Ba2Error as exc:
                    damaged.append(f"{entry.path}: {exc}.")
    report.add("ERROR", unsafe)
    report.add("ERROR", damaged)
    report.add("WARN", repeated)
    report.add("WARN", mismatched)
    report.add("WARN", sounds)
    return report
