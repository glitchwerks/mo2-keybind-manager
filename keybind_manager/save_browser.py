"""Read save browser metadata without loading the save body or Papyrus state."""

from __future__ import annotations

import os
import re
import stat
import struct
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from typing import BinaryIO

from .parsers.ess import Reader

_MAGIC = b"TESV_SAVEGAME"
_FILETIME_START = datetime(1601, 1, 1, tzinfo=timezone.utc)
_HEADER_LIMIT = 64 * 1024
_IMAGE_LIMIT = 16 * 1024 * 1024  # four bytes per pixel
_IMAGE_EDGE_LIMIT = 8192
_SAVE_TYPE = re.compile(r"^(save|autosave|quicksave)\d*(?:_|$)", re.IGNORECASE)


@dataclass(frozen=True)
class _Thumbnail:
    offset: int
    width: int
    height: int
    identity: tuple[int, int, int, int]
    header_hash: bytes


@dataclass(frozen=True)
class SaveEntry:
    """A selectable path and its small, read-only catalog metadata (dates in UTC)."""

    path: str
    name: str
    character: str = ""
    location: str = ""
    level: int | None = None
    playtime: str = ""
    saved_at: datetime | None = None
    save_type: str = "Other"
    has_cosave: bool = False
    warning: str = ""
    _thumbnail: _Thumbnail | None = None


def _identity(info: os.stat_result) -> tuple[int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _mtime(info: os.stat_result) -> datetime | None:
    try:
        return datetime.fromtimestamp(info.st_mtime, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def _saved_at(filetime: int, fallback: datetime | None) -> datetime | None:
    if filetime:
        try:
            return _FILETIME_START + timedelta(microseconds=filetime // 10)
        except OverflowError:
            pass
    return fallback


def _fallback(path: str) -> SaveEntry:
    file = Path(path)
    name = file.stem
    save_type = "Other"
    match = _SAVE_TYPE.match(name)
    if match:
        save_type = {"save": "Manual", "autosave": "Auto", "quicksave": "Quick"}[
            match[1].casefold()
        ]
        name = name.split("_", 1)[0]
    character, location = "", ""
    # Like view.save_caption, decode Skyrim's standard filename fields, but
    # keep the actual metadata separate from the human-readable separator.
    fields = file.name.split("_")
    if len(fields) >= 9 and len(fields[-3]) == 14 and fields[-3].isdigit():
        try:
            decoded = bytes.fromhex(fields[3]).decode("utf-8")
        except ValueError:
            decoded = ""
        if decoded and decoded.isprintable():
            character, location = decoded, "_".join(fields[4:-4])
    try:
        has_cosave = file.with_suffix(".skse").is_file()
    except OSError:
        has_cosave = False
    return SaveEntry(path, name, character, location, save_type=save_type, has_cosave=has_cosave)


def _read_header(fp: BinaryIO) -> bytes:
    """Read exactly the bounded, length-prefixed header after the magic."""
    prefix = fp.read(17)
    if len(prefix) != 17 or prefix[:13] != _MAGIC:
        raise ValueError("not a Skyrim save")
    (size,) = struct.unpack_from("<I", prefix, 13)
    if not 0 < size <= _HEADER_LIMIT:
        raise ValueError("invalid save header length")
    header = fp.read(size)
    if len(header) != size:
        raise ValueError("truncated save header")
    return header


def _text(raw: bytes) -> str:
    return "".join(c if c.isprintable() else " " for c in raw.decode("utf-8", "replace")).strip()


def _image_size(width: int, height: int) -> int:
    size = width * height * 4
    if 0 < width <= _IMAGE_EDGE_LIMIT and 0 < height <= _IMAGE_EDGE_LIMIT:
        return size if size <= _IMAGE_LIMIT else 0
    return 0


def read_entry(path: str) -> SaveEntry:
    """List v12 header metadata, falling back to the filename and mtime on error."""
    entry = _fallback(path)
    try:
        info = os.stat(path)
        entry = replace(entry, saved_at=_mtime(info))
        if not stat.S_ISREG(info.st_mode):
            raise OSError("not a regular file")
        with open(path, "rb") as fp:
            info = os.fstat(fp.fileno())
            entry = replace(entry, saved_at=_mtime(info))
            raw = _read_header(fp)
            offset = fp.tell()
            if _identity(info) != _identity(os.fstat(fp.fileno())):
                raise OSError("save changed while listing")
        header = Reader(raw)
        if header.uint() != 12:
            raise ValueError("unsupported save version")
        header.uint()  # save number
        character = _text(header.string())
        level = header.uint()
        location = _text(header.string())
        playtime = _text(header.string())
        header.string()  # race
        header.take(10)  # sex, current and required experience
        filetime, width, height, _ = struct.unpack("<QIIH", header.take(18))
        if header.pos != len(raw):
            raise ValueError("unexpected save header length")
    except OSError:
        return replace(entry, warning="Unable to read save metadata.")
    except (ValueError, struct.error):
        return replace(entry, warning="Invalid or unsupported save metadata.")

    entry = replace(
        entry,
        character=character or entry.character,
        level=level,
        location=location or entry.location,
        playtime=playtime,
        saved_at=_saved_at(filetime, entry.saved_at),
    )
    if not width and not height:
        return entry
    byte_count = _image_size(width, height)
    if not byte_count or byte_count > info.st_size - offset:
        return replace(entry, warning="Invalid or truncated save screenshot.")
    thumbnail = _Thumbnail(offset, width, height, _identity(info), sha256(raw).digest())
    return replace(entry, _thumbnail=thumbnail)


def read_thumbnail(entry: SaveEntry) -> tuple[int, int, bytes] | None:
    """Lazily read packed row-major RGBX pixels for the unchanged listed save.

    The fourth byte in Skyrim's v12 screenshot pixels is normalized to opaque
    (255) so it can be passed directly to Qt's RGBX8888 image format.
    """
    image = entry._thumbnail
    if image is None:
        return None
    size = _image_size(image.width, image.height)
    if not size:
        return None
    try:
        info = os.stat(entry.path)
        if not stat.S_ISREG(info.st_mode) or _identity(info) != image.identity:
            return None
        with open(entry.path, "rb") as fp:
            if _identity(os.fstat(fp.fileno())) != image.identity:
                return None
            raw = _read_header(fp)
            if fp.tell() != image.offset or sha256(raw).digest() != image.header_hash:
                return None
            data = fp.read(size)
            if len(data) != size or _identity(os.fstat(fp.fileno())) != image.identity:
                return None
    except (OSError, ValueError, struct.error):
        return None
    pixels = bytearray(data)
    pixels[3::4] = b"\xff" * (size // 4)
    return image.width, image.height, bytes(pixels)
