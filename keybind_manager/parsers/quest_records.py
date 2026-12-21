"""Read selected Skyrim quest records and their attached Papyrus scripts.

All offsets are file-local. Skip other groups by size and only decompress
a matching record. Never search arbitrary binary data for property names.
"""
from __future__ import annotations

import mmap
import struct
import zlib
from collections.abc import Iterator

HEADER = struct.Struct("<4sIII8x")
FIELD = struct.Struct("<4sH")
MAX_RECORD = 16 * 1024 * 1024
DELETED = 0x20
COMPRESSED = 0x40000


def _fields(data: bytes) -> Iterator[tuple[bytes, bytes]]:
    """Walk subrecords, including the extended size prefix."""
    pos = 0
    while pos < len(data):
        tag, size = FIELD.unpack_from(data, pos)
        pos += FIELD.size
        if tag == b"XXXX":
            if size != 4:
                raise ValueError("invalid extended size")
            size, tag = struct.unpack_from("<I4s", data, pos)
            pos += 4 + FIELD.size
        if pos + size > len(data):
            raise ValueError("truncated subrecord")
        yield tag, data[pos:pos + size]
        pos += size


def _records(data: mmap.mmap, start: int, end: int) -> Iterator[tuple]:
    """Yield validated record ranges. GRUP sizes include the header."""
    while start < end:
        tag, size, flags, form = HEADER.unpack_from(data, start)
        body = start + HEADER.size
        stop = start + size if tag == b"GRUP" else body + size
        if not body <= stop <= end:
            raise ValueError("invalid record size")
        yield tag, flags, form, body, stop
        start = stop


def _body(data: mmap.mmap, start: int, end: int, flags: int) -> bytes:
    """Bound both stored and inflated data before allocating it."""
    if end - start > MAX_RECORD:
        raise ValueError("oversized record")
    if not flags & COMPRESSED:
        return data[start:end]
    size, = struct.unpack_from("<I", data, start)
    if size > MAX_RECORD:
        raise ValueError("oversized compressed record")
    stream = zlib.decompressobj()
    result = stream.decompress(data[start + 4:end], size + 1)
    if len(result) != size or not stream.eof or stream.unused_data:
        raise ValueError("invalid compressed record")
    return result


def quest(path: str, plugin: str, declaring: str, local: int) -> bytes | None:
    """Return the matching quest, empty bytes for deletion, None if absent.

    The high byte selects a MAST entry or the file itself. This is
    independent of the runtime full or light plugin index.
    """
    with open(path, "rb") as fp, mmap.mmap(
            fp.fileno(), 0, access=mmap.ACCESS_READ) as data:
        records = _records(data, 0, len(data))
        tag, flags, _, start, end = next(records)
        if tag != b"TES4":
            raise ValueError("missing TES4 header")
        masters = [value.rstrip(b"\0").decode("utf-8", "replace").casefold()
                   for name, value in _fields(_body(data, start, end, flags))
                   if name == b"MAST"]
        owners = masters + [plugin.casefold()]
        if declaring.casefold() not in owners:
            return None
        target = owners.index(declaring.casefold()) << 24 | local
        for tag, label, group_type, start, end in records:
            if (tag != b"GRUP" or group_type != 0
                    or label != int.from_bytes(b"QUST", "little")):
                continue
            for kind, flags, form, pos, stop in _records(data, start, end):
                if kind == b"QUST" and form == target:
                    return b"" if flags & DELETED else _body(
                        data, pos, stop, flags)
    return None


class _Scripts:
    """Cursor over the script list at the start of a Skyrim VMAD."""

    def __init__(self, data: bytes) -> None:
        """Start at the VMAD header."""
        self.data = data
        self.pos = 0

    def take(self, size: int) -> bytes:
        """Read an exact byte count or reject a truncated property."""
        start = self.pos
        self.pos += size
        if self.pos > len(self.data):
            raise ValueError("truncated VMAD")
        return self.data[start:self.pos]

    def number(self, size: int) -> int:
        """Read an unsigned little-endian count or type."""
        return int.from_bytes(self.take(size), "little")

    def string(self) -> bytes:
        """Read a length-prefixed string."""
        return self.take(self.number(2))

    def value(self, kind: int) -> int | None:
        """Consume one typed value, retaining only scalar integers."""
        if kind == 0:  # None has no payload.
            return None
        if kind == 3:
            return int.from_bytes(self.take(4), "little", signed=True)
        count = 1
        if 11 <= kind <= 15:
            count = self.number(4)
            kind -= 10
        if kind == 2:
            for _ in range(count):
                self.string()
        elif kind in (1, 3, 4, 5):
            self.take({1: 8, 3: 4, 4: 4, 5: 1}[kind] * count)
        else:
            raise ValueError("unsupported VMAD property type")
        return None

    def lookup(self, script: bytes, prop: bytes) -> int | None:
        """Check attached scripts only, excluding fragments and aliases."""
        if self.number(2) != 5 or self.number(2) not in (1, 2):
            raise ValueError("unsupported VMAD header")
        found = None
        for _ in range(self.number(2)):
            name = self.string()
            script_status = self.number(1)
            for _ in range(self.number(2)):
                key = self.string()
                kind, property_status = self.take(2)
                value = self.value(kind)
                # Removed entries can still carry a serialized value.
                if script_status in (2, 3) or property_status == 3:
                    continue
                if (name.lower() == script.lower()
                        and key.lower() == prop.lower()):
                    if found is not None or value is None:
                        raise ValueError("expected one integer property")
                    found = value
        return found


def integer(record: bytes, editor_id: str, script: str,
            prop: str) -> int | None:
    """Read a mapped integer from a quest, if still attached."""
    fields = {}
    for tag, value in _fields(record):
        if tag in (b"EDID", b"VMAD"):
            if tag in fields:
                raise ValueError("duplicate quest field")
            fields[tag] = value
    actual = fields.get(b"EDID", b"").rstrip(b"\0")
    if actual.lower() != editor_id.lower().encode():
        return None
    if b"VMAD" not in fields:
        return None
    return _Scripts(fields[b"VMAD"]).lookup(script.encode(), prop.encode())
