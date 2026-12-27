"""Bounded SKSE co-save container reader."""

import struct
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from .ess import LIMIT, Reader

# Bound the metadata allocation independently of the container's byte limit.
MAX_INVENTORY_RECORDS = 262144


@dataclass(frozen=True, slots=True)
class RecordInfo:
    """On-disk plugin and record IDs, version, absolute payload offset and length."""

    uid: bytes
    tag: bytes
    version: int
    offset: int
    length: int


def _open_container(path: Path) -> tuple[Reader, int]:
    """Read a bounded co-save and validate the container header."""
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
    return src, plugins


def iter_records(
    path: Path, uid: bytes, *, count: int | None = None, label: str
) -> Iterator[tuple[bytes, int, memoryview]]:
    """Yield (tag, version, payload) for one plugin, using on-disk FourCC bytes.

    The caller specifies a diagnostic label and optionally an exact record count.
    Consume the iterator fully before using the results, since duplicate blocks
    and malformed trailing data can occur after the selected records.
    """
    src, plugins = _open_container(path)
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
    if src.pos != len(src.data):
        raise ValueError("invalid co-save length")


def inventory_records(path: Path) -> tuple[RecordInfo, ...]:
    """Inventory every plugin's record headers, leaving opaque payloads uninterpreted.

    Offsets refer to the start of the payload in the file. Return metadata only
    after validating every block, record boundary and aggregate record budget.
    Unlike selected-plugin readers, this diagnostic requires even unrecognized
    plugin blocks to have a valid container structure.
    """
    src, plugins = _open_container(path)
    records: list[RecordInfo] = []
    seen = set()
    for _ in range(plugins):
        uid, total, size = struct.unpack("<4sII", src.take(12))
        if uid in seen:
            raise ValueError(f"duplicate co-save plugin UID {uid.hex()}")
        seen.add(uid)
        if total > size // 12:
            raise ValueError(f"invalid co-save record count for plugin UID {uid.hex()}")
        if total > MAX_INVENTORY_RECORDS - len(records):
            raise ValueError("co-save inventory record limit exceeded")
        base = src.pos
        try:
            block = Reader(src.take(size))
            for _ in range(total):
                tag, version, length = struct.unpack("<4sII", block.take(12))
                offset = base + block.pos
                block.take(length)
                records.append(RecordInfo(uid, tag, version, offset, length))
            if block.pos != size:
                raise ValueError("block length mismatch")
        except ValueError as exc:
            raise ValueError(f"invalid co-save block for plugin UID {uid.hex()}: {exc}") from exc
    if src.pos != len(src.data):
        raise ValueError("invalid co-save length")
    return tuple(records)
