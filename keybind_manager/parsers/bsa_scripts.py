"""Bounded PC Skyrim BSA directory reader for exact top-level Scripts PEX files.

The v104/v105 named-folder records, file-name table and compression flag
layout were checked against https://fileformats.org/data/archive/bsa/ and
https://docs.rs/bsa/latest/bsa/v105/type.ArchiveFlagV105.html. No files are
extracted onto disk. The v105 single-block frame form follows
https://github.com/lz4/lz4/blob/dev/doc/lz4_Frame_format.md and reuses the
ESS raw-block decoder. Other frame variants remain unsupported.
"""

from __future__ import annotations

import os
import struct
import zlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import BinaryIO

from .ess import _lz4
from .pex import MAX_PEX_BYTES

_HEADER = struct.Struct("<4s8I")
_FOLDER_104 = struct.Struct("<QII")
_FOLDER_105 = struct.Struct("<QIIQ")
_FILE = struct.Struct("<QII")
_NAMED = 0x003
_COMPRESSED = 0x004
_EMBEDDED_NAMES = 0x100
_PC_FLAGS = 0x1BF
_INVERT_COMPRESSION = 0x40000000
_SIZE_MASK = 0x3FFFFFFF
_MAX_FOLDERS = 65_536
_MAX_FILES = 262_144
_MAX_DIRECTORY_BYTES = 32 * 1024 * 1024
_MAX_STORED_BYTES = MAX_PEX_BYTES + 1024 * 1024
# LZ4 v1, independent 64 KiB blocks, no optional fields or checksums.
# 0x82 is the descriptor checksum of the two fixed FLG/BD bytes 0x60, 0x40.
_LZ4_FRAME_HEADER = b"\x04\x22\x4d\x18\x60\x40\x82"
_LZ4_BLOCK_LIMIT = 64 * 1024


class BsaScriptError(ValueError):
    """Unsupported or malformed Skyrim BSA script data."""


@dataclass(frozen=True, slots=True)
class BsaScriptMember:
    """A validated stored file range; compressed members may require a codec."""

    offset: int
    size: int
    compressed: bool


@dataclass(frozen=True, slots=True)
class BsaScriptIndex:
    """Read-only script member index for one unchanged archive file."""

    path: Path
    version: int
    flags: int
    identity: tuple[int, int, int, int]
    members: Mapping[str, BsaScriptMember]


def _identity(file: BinaryIO) -> tuple[int, int, int, int]:
    stat = os.fstat(file.fileno())
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _read(file: BinaryIO, count: int) -> bytes:
    data = file.read(count)
    if len(data) != count:
        raise BsaScriptError("truncated BSA structure")
    return data


def _script_name(raw: bytes) -> str:
    """Validate a direct script basename without interpreting it as a disk path."""
    if any(char in raw for char in b'\\/:<>"|?*') or raw in {b"", b".pex"}:
        raise BsaScriptError("invalid BSA script basename")
    try:
        name = raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise BsaScriptError("non-ASCII BSA script basename") from exc
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in name):
        raise BsaScriptError("invalid BSA script basename")
    return name.casefold()


def index_bsa_scripts(path: Path) -> BsaScriptIndex:
    """Index exact Scripts/*.pex members, reading only bounded archive metadata."""
    with path.open("rb") as file:
        identity = _identity(file)
        size = identity[2]
        magic, version, start, flags, folders, files, folder_names, names, _ = _HEADER.unpack(
            _read(file, _HEADER.size)
        )
        if magic != b"BSA\x00" or version not in {104, 105} or start != _HEADER.size:
            raise BsaScriptError("unsupported BSA header")
        if flags & _NAMED != _NAMED or flags & ~_PC_FLAGS:
            raise BsaScriptError("unsupported BSA archive flags")
        if folders > _MAX_FOLDERS or files > _MAX_FILES:
            raise BsaScriptError("BSA directory count budget exceeded")
        folder_struct = _FOLDER_104 if version == 104 else _FOLDER_105
        metadata_end = (
            start
            + folders * folder_struct.size
            + folders
            + folder_names
            + files * _FILE.size
            + names
        )
        if metadata_end > size or metadata_end > _MAX_DIRECTORY_BYTES:
            raise BsaScriptError("BSA directory byte budget exceeded or truncated")
        records = [folder_struct.unpack(_read(file, folder_struct.size)) for _ in range(folders)]
        if sum(record[1] for record in records) != files:
            raise BsaScriptError("BSA folder file count mismatch")

        selected: dict[int, tuple[int, int]] = {}
        ordinal = 0
        actual_folder_names = 0
        for record in records:
            count, offset = record[1], record[-1]
            if offset != file.tell() + names:
                raise BsaScriptError("BSA folder record offset mismatch")
            length = _read(file, 1)[0]
            folder = _read(file, length)
            if not folder or not folder.endswith(b"\x00") or b"\x00" in folder[:-1]:
                raise BsaScriptError("invalid BSA folder name")
            actual_folder_names += length
            if actual_folder_names > folder_names:
                raise BsaScriptError("BSA folder name length mismatch")
            if folder[:-1].lower() == b"scripts":
                for index in range(count):
                    _, length_and_flags, file_offset = _FILE.unpack(_read(file, _FILE.size))
                    selected[ordinal + index] = length_and_flags, file_offset
            else:
                file.seek(count * _FILE.size, os.SEEK_CUR)
            ordinal += count
        if actual_folder_names != folder_names or file.tell() + names != metadata_end:
            raise BsaScriptError("BSA directory length mismatch")
        filenames = _read(file, names)
        if files != filenames.count(b"\x00") or (files and not filenames.endswith(b"\x00")):
            raise BsaScriptError("BSA file name count mismatch")

        members = {}
        position = 0
        for index in range(files):
            end = filenames.index(b"\x00", position)
            raw_name = filenames[position:end]
            position = end + 1
            if index not in selected or not raw_name.lower().endswith(b".pex"):
                continue
            name = _script_name(raw_name)
            length_and_flags, file_offset = selected[index]
            stored = length_and_flags & _SIZE_MASK
            compressed = bool(flags & _COMPRESSED) ^ bool(length_and_flags & _INVERT_COMPRESSION)
            if (
                length_and_flags & 0x80000000
                or file_offset < metadata_end
                or file_offset + stored > size
                or name in members
            ):
                raise BsaScriptError("invalid or duplicate BSA script member")
            members[name] = BsaScriptMember(file_offset, stored, compressed)
        if position != len(filenames) or _identity(file) != identity:
            raise BsaScriptError("BSA metadata changed or contains trailing names")
    return BsaScriptIndex(path, version, flags, identity, MappingProxyType(members))


def _decode_lz4_frame(frame: bytes, expected_size: int) -> bytes:
    """Decode the independently verified single-block Skyrim SE frame variant."""
    if not frame.startswith(_LZ4_FRAME_HEADER):
        raise BsaScriptError("unsupported v105 BSA LZ4 frame descriptor")
    if not 0 < expected_size <= _LZ4_BLOCK_LIMIT or len(frame) < 15:
        raise BsaScriptError("unsupported or truncated single-block BSA LZ4 frame")
    block_word = struct.unpack_from("<I", frame, 7)[0]
    block_size = block_word & 0x7FFFFFFF
    block_end = 11 + block_size
    if (
        not 0 < block_size <= _LZ4_BLOCK_LIMIT
        or block_end + 4 != len(frame)
        or frame[block_end:] != b"\x00" * 4
    ):
        raise BsaScriptError("unsupported or malformed single-block BSA LZ4 boundary")
    block = memoryview(frame)[11:block_end]
    if block_word & 0x80000000:
        if len(block) != expected_size:
            raise BsaScriptError("BSA LZ4 stored block size mismatch")
        return bytes(block)
    try:
        return bytes(_lz4(block, expected_size))
    except (ValueError, struct.error) as exc:
        raise BsaScriptError("invalid BSA LZ4 compressed block") from exc


def read_bsa_script(index: BsaScriptIndex, name: str) -> bytes:
    """Read one exact indexed PEX, verifying bounded size and archive identity."""
    name = name.casefold()
    member = index.members.get(name)
    if member is None:
        raise BsaScriptError("BSA script member not indexed")
    if member.size > _MAX_STORED_BYTES:
        raise BsaScriptError("BSA stored script byte budget exceeded")
    with index.path.open("rb") as file:
        if _identity(file) != index.identity:
            raise BsaScriptError("BSA archive changed since indexing")
        file.seek(member.offset)
        payload = _read(file, member.size)
        if _identity(file) != index.identity:
            raise BsaScriptError("BSA archive changed while reading script")
    if index.flags & _EMBEDDED_NAMES:
        if not payload or payload[0] + 1 > len(payload):
            raise BsaScriptError("truncated embedded BSA filename")
        prefix_end = 1 + payload[0]
        expected = ("scripts\\" + name).encode("ascii")
        if payload[1:prefix_end].replace(b"/", b"\\").lower() != expected:
            raise BsaScriptError("embedded BSA script filename mismatch")
        payload = payload[prefix_end:]
    if not member.compressed:
        if len(payload) > MAX_PEX_BYTES:
            raise BsaScriptError("BSA script byte budget exceeded")
        return payload
    if len(payload) < 4:
        raise BsaScriptError("truncated compressed BSA script size")
    expected_size = struct.unpack_from("<I", payload)[0]
    if expected_size > MAX_PEX_BYTES:
        raise BsaScriptError("BSA decoded script byte budget exceeded")
    if index.version == 105:
        return _decode_lz4_frame(payload[4:], expected_size)
    decompressor = zlib.decompressobj()
    try:
        data = decompressor.decompress(payload[4:], expected_size + 1)
    except zlib.error as exc:
        raise BsaScriptError("invalid zlib BSA script payload") from exc
    if (
        len(data) != expected_size
        or not decompressor.eof
        or decompressor.unused_data
        or decompressor.unconsumed_tail
    ):
        raise BsaScriptError("BSA decoded script size or zlib boundary mismatch")
    return data
