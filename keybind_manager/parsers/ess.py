"""Read the plugin list, form table and Papyrus block of a Skyrim SE save."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

# Bound both disk reads and decompression in the MO2 process.
LIMIT = 128 * 1024 * 1024


class Reader:
    """Little-endian cursor with checked ranges for variable-size fields."""

    def __init__(self, data: bytes | bytearray | memoryview) -> None:
        """Keep a view of the input without duplicating large tables."""
        self.data = memoryview(data)
        self.pos = 0

    def take(self, size: int) -> memoryview:
        """Consume exactly size bytes."""
        end = self.pos + size
        if size < 0 or end > len(self.data):
            raise ValueError("truncated save data")
        piece = self.data[self.pos : end]
        self.pos = end
        return piece

    def byte(self) -> int:
        """Consume one byte."""
        if self.pos >= len(self.data):
            raise ValueError("truncated save data")
        self.pos += 1
        return self.data[self.pos - 1]

    def uint(self) -> int:
        """Consume a 32-bit unsigned integer."""
        (value,) = struct.unpack_from("<I", self.data, self.pos)
        self.pos += 4
        return value

    def short(self) -> int:
        """Consume a 16-bit unsigned integer."""
        (value,) = struct.unpack_from("<H", self.data, self.pos)
        self.pos += 2
        return value

    def string(self) -> bytes:
        """Read a length-prefixed byte string."""
        return bytes(self.take(self.short()))


def _lz4(data: memoryview, size: int) -> bytearray:
    """Decode a single raw LZ4 block, including overlapping matches."""
    out = bytearray()
    src = Reader(data)

    def length(n: int) -> int:
        """Extend a saturated length nibble with the following bytes."""
        if n == 15:
            extra = 255
            while extra == 255:
                extra = src.byte()
                n += extra
        return n

    while src.pos < len(data):
        token = src.byte()
        literals = length(token >> 4)
        if len(out) + literals > size:
            raise ValueError("oversized LZ4 literal")
        out.extend(src.take(literals))
        if src.pos == len(data):
            break
        offset = src.short()
        count = length(token & 15) + 4
        if not 0 < offset <= len(out) or len(out) + count > size:
            raise ValueError("invalid LZ4 match")
        start = len(out) - offset
        if count <= offset:
            out.extend(out[start : start + count])
        else:
            repeats, tail = divmod(count, offset)
            out.extend(out[start:] * repeats)
            out.extend(out[start : start + tail])
    if len(out) != size:
        raise ValueError("wrong LZ4 output size")
    return out


def _body(src: Reader, codec: int) -> Reader:
    """Decode only the body. File table offsets exclude compression fields."""
    if codec == 0:
        return Reader(src.data[src.pos :])
    size, packed = src.uint(), src.uint()
    if size > LIMIT or packed != len(src.data) - src.pos:
        raise ValueError("invalid compressed size or over 128 MiB")
    data = src.take(packed)
    if codec == 2:
        return Reader(_lz4(data, size))
    if codec == 1:
        stream = zlib.decompressobj()
        raw = stream.decompress(data, size + 1)
        if len(raw) != size or not stream.eof or stream.unused_data:
            raise ValueError("invalid zlib save")
        return Reader(raw)
    raise ValueError("unsupported save compression")


@dataclass
class Save:
    """Save-local identifiers and the VM state they belong to."""

    plugins: dict[bytes, int]
    forms: memoryview
    papyrus: memoryview
    globals: dict[int, float] | None = None

    def form_id(self, plugin: str, local: int) -> int:
        """Resolve a local FormID using the save's full or light index."""
        base = self.plugins.get(plugin.encode().lower())
        if base is None:
            raise ValueError(f"{plugin} is absent from the save")
        if base >= 0xFE000000 and local > 0xFFF:
            raise ValueError("invalid light plugin FormID")
        return base | local

    def resolve(self, ref: int) -> int | None:
        """Resolve static RefIDs from the save-local FormID table or slot zero.

        The two high bits distinguish a table index (00), a default
        Skyrim.esm FormID (01), a dynamically created reference (10), and an
        invalid reference (11). The latter two cannot identify a static form.
        """
        if 0 < ref < 0x400000 and ref * 4 <= len(self.forms):
            return struct.unpack_from("<I", self.forms, (ref - 1) * 4)[0]
        if 0x400000 < ref < 0x800000 and self.plugins.get(b"skyrim.esm") == 0:
            return ref & 0x3FFFFF
        return None


def _plugins(src: Reader, version: int) -> dict[bytes, int]:
    """Read full and light plugin slots in save order."""
    info = Reader(src.take(src.uint()))
    names = {}
    for light in (False, True):
        if light and version < 78:
            break
        count = info.short() if light else info.byte()
        if count > (4096 if light else 254):
            raise ValueError("invalid plugin count")
        for i in range(count):
            name = info.string().lower()
            if name in names:
                raise ValueError("duplicate plugin name")
            names[name] = (0xFE000000 | (i << 12)) if light else i << 24
    if info.pos != len(info.data):
        raise ValueError("unsupported save plugin table")
    return names


def _global_values(block: memoryview, save: Save) -> dict[int, float]:
    """Read GlobalData type 3's VSVal count and exact RefID/Float values.

    Layout cross-checked against FallrimTools GlobalVariableTable.java,
    GlobalVariable.java and VSVal.java. Only static form IDs are returned.
    """
    reader = Reader(block)
    first = reader.byte()
    size_tag = first & 3
    if size_tag == 3:
        raise ValueError("unsupported global table count encoding")
    count = int.from_bytes(bytes((first,)) + reader.take(size_tag).tobytes(), "little") >> 2
    if count > 250_000 or len(block) - reader.pos != 7 * count:
        raise ValueError("invalid global variable table size")
    result = {}
    for _ in range(count):
        form = save.resolve(int.from_bytes(reader.take(3), "big"))
        (value,) = struct.unpack("<f", reader.take(4))
        if form is None or not 0 < form < 0xFF000000:
            continue
        if form in result:
            raise ValueError("duplicate static global variable")
        result[form] = value
    return result


def _saved_globals(
    body: Reader, locations: tuple[int, ...], offset: int, save: Save
) -> dict[int, float] | None:
    """Locate GlobalData type 3 in the validated table-1 record sequence."""
    start = locations[2] - offset
    end = locations[3] - offset
    count = locations[6]
    if not body.pos <= start <= end <= locations[5] - offset or count > 250_000:
        raise ValueError("invalid global data table 1")
    table = Reader(body.data[start:end])
    result = None
    for _ in range(count):
        tag = table.uint()
        block = table.take(table.uint())
        if tag == 3:
            if result is not None:
                raise ValueError("duplicate global variable table")
            result = _global_values(block, save)
    if table.pos != len(table.data):
        raise ValueError("invalid global data table 1 length")
    return result


def read_save(path: str, *, include_globals: bool = False) -> Save:
    """Locate Papyrus state, and optionally saved GLOB values, in a version 12 ESS."""
    with open(path, "rb") as fp:
        data = fp.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("save exceeds the 128 MiB limit")
    src = Reader(data)
    if src.take(13) != b"TESV_SAVEGAME":
        raise ValueError("not a Skyrim save")
    header = Reader(src.take(src.uint()))
    if header.uint() != 12 or len(header.data) < 14:
        raise ValueError("unsupported save version")
    width, height, codec = struct.unpack_from("<IIH", header.data, -10)
    src.take(width * height * 4)
    offset = src.pos
    body = _body(src, codec)
    version = body.byte()
    if version not in (77, 78):
        raise ValueError(f"unsupported form version {version}")
    plugins = _plugins(body, version)
    locations = struct.unpack("<10I60x", body.take(100))
    start = locations[5] - offset
    end = locations[0] - offset
    if not body.pos <= start < end <= len(body.data):
        raise ValueError("invalid save table offsets")
    ids = Reader(body.data[end:])
    forms = ids.take(ids.uint() * 4)
    table = Reader(body.data[start:end])
    # Skyrim writes one less than the actual global table 3 entry count.
    for _ in range(locations[8] + 1):
        tag = table.uint()
        block = table.take(table.uint())
        if tag == 1001:
            save = Save(plugins, forms, block)
            if include_globals:
                save.globals = _saved_globals(body, locations, offset, save)
            return save
    raise ValueError("no Papyrus data in save")
