"""Bounded SKSE co-save container reader."""

import struct
from collections.abc import Iterator
from pathlib import Path

from .ess import LIMIT, Reader


def iter_records(
    path: Path, uid: bytes, *, count: int | None = None, label: str
) -> Iterator[tuple[bytes, int, memoryview]]:
    """Yield (tag, version, payload) for one plugin, using on-disk FourCC bytes.

    The caller specifies a diagnostic label and optionally an exact record count.
    Consume the iterator fully before using the results, since duplicate blocks
    and malformed trailing data can occur after the selected records.
    """
    with path.open("rb") as fp:
        size = fp.seek(0, 2)
        if size > LIMIT:
            raise ValueError("co-save exceeds 128 MiB")
        fp.seek(0)
        data = fp.read(size + 1)
    if len(data) != size:
        raise ValueError("co-save size changed during scan")
    src = Reader(data)
    magic, version, _, _, plugins = struct.unpack("<4s4I", src.take(20))
    if magic != b"SKSE" or version != 1 or plugins > 4096:
        raise ValueError("unsupported SKSE co-save header")
    found = False
    for _ in range(plugins):
        plugin, total, size = struct.unpack("<4sII", src.take(12))
        payload = src.take(size)
        if plugin != uid:
            continue
        if found or (count is not None and total != count) or total > size // 12:
            raise ValueError(f"ambiguous or incomplete {label} data")
        found = True
        block = Reader(payload)
        for _ in range(total):
            tag, version, length = struct.unpack("<4sII", block.take(12))
            yield tag, version, block.take(length)
        if block.pos != size:
            raise ValueError(f"invalid {label} block size")
    if src.pos != len(data):
        raise ValueError("invalid co-save length")
