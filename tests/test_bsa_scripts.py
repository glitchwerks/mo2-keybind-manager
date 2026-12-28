"""Synthetic archive fixtures for the bounded read-only BSA script index."""

import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from keybind_manager.parsers.bsa_scripts import BsaScriptError, index_bsa_scripts, read_bsa_script


def archive(folders, *, version=105, flags=3):
    """Encode folder rows and raw member payloads, including size-flag overrides."""
    record_size = 24 if version == 105 else 16
    folder_names = sum(len(folder) + 1 for folder, _ in folders)
    filenames = b"".join(name + b"\x00" for _, files in folders for name, _, _ in files)
    file_count = sum(len(files) for _, files in folders)
    offset = 36 + record_size * len(folders)
    payload_offset = offset + len(folders) + folder_names + 16 * file_count + len(filenames)
    folder_rows, blocks, payloads = [], [], []
    for folder, files in folders:
        if version == 105:
            folder_rows.append(struct.pack("<QIIQ", 0, len(files), 0, offset + len(filenames)))
        else:
            folder_rows.append(struct.pack("<QII", 0, len(files), offset + len(filenames)))
        block = bytes([len(folder) + 1]) + folder + b"\x00"
        for _, payload, size_flags in files:
            block += struct.pack("<QII", 0, len(payload) | size_flags, payload_offset)
            payloads.append(payload)
            payload_offset += len(payload)
        offset += len(block)
        blocks.append(block)
    header = struct.pack(
        "<4s8I",
        b"BSA\x00",
        version,
        36,
        flags,
        len(folders),
        file_count,
        folder_names,
        len(filenames),
        0,
    )
    return header + b"".join(folder_rows + blocks) + filenames + b"".join(payloads)


class TestBsaScripts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "fixture.bsa"

    def index(self, data):
        self.path.write_bytes(data)
        return index_bsa_scripts(self.path)

    def test_named_versions_only_index_direct_script_files(self):
        for version in (104, 105):
            with self.subTest(version=version):
                data = archive(
                    [
                        (b"Scripts", [(b"Exact.PEX", b"payload", 0), (b"other.txt", b"text", 0)]),
                        (b"scripts\\source", [(b"Else.pex", b"nested", 0)]),
                        (b"textures", [(b"Other.pex", b"not a script folder", 0)]),
                    ],
                    version=version,
                )
                index = self.index(data)
                self.assertEqual(set(index.members), {"exact.pex"})
                self.assertEqual(read_bsa_script(index, "EXACT.PEX"), b"payload")
                with self.assertRaises(BsaScriptError):
                    read_bsa_script(index, "Else.pex")
                self.assertEqual(self.path.read_bytes(), data)

    def test_zlib_and_compression_override_with_embedded_names(self):
        raw = b"pex data" * 32
        name = b"Scripts\\Compiled.pex"
        payload = bytes([len(name)]) + name + struct.pack("<I", len(raw)) + zlib.compress(raw)
        other = b"scripts\\loose.pex"
        noncompressed = bytes([len(other)]) + other + b"actual"
        data = archive(
            [(b"Scripts", [(b"Compiled.pex", payload, 0), (b"Loose.pex", noncompressed, 1 << 30)])],
            version=104,
            flags=0x107,
        )
        index = self.index(data)
        self.assertTrue(index.members["compiled.pex"].compressed)
        self.assertFalse(index.members["loose.pex"].compressed)
        self.assertEqual(read_bsa_script(index, "compiled.pex"), raw)
        self.assertEqual(read_bsa_script(index, "loose.pex"), b"actual")

    def test_v105_single_independent_lz4_block(self):
        header = b"\x04\x22\x4d\x18\x60\x40\x82"
        raw = b"abcdabcdabcdtail!"
        compressed = b"\x44abcd\x04\x00\x50tail!"
        for block in (compressed, raw):
            size = len(block) | (0x80000000 if block == raw else 0)
            payload = (
                struct.pack("<I", len(raw)) + header + struct.pack("<I", size) + block + b"\x00" * 4
            )
            index = self.index(archive([(b"scripts", [(b"x.pex", payload, 1 << 30)])]))
            self.assertTrue(index.members["x.pex"].compressed)
            self.assertEqual(read_bsa_script(index, "x.pex"), raw)

    def test_unsupported_or_malformed_v105_frames_fail_closed(self):
        header = b"\x04\x22\x4d\x18\x60\x40\x82"
        block = struct.pack("<I", 2) + b"\x10x"
        valid = header + block + b"\x00" * 4
        for frame, expected in (
            (b"not an LZ4 frame", 1),
            (header[:-1] + b"\x00" + block + b"\x00" * 4, 1),
            (header + block * 2 + b"\x00" * 4, 2),
            (valid + b"trailing", 1),
            (valid, 65_537),
            (valid, 2),
            (header + struct.pack("<I", 2) + b"\x00\x00" + b"\x00" * 4, 1),
        ):
            with self.subTest(frame=frame, expected=expected):
                payload = struct.pack("<I", expected) + frame
                index = self.index(archive([(b"scripts", [(b"x.pex", payload, 1 << 30)])]))
                with self.assertRaises(BsaScriptError):
                    read_bsa_script(index, "x.pex")

    def test_duplicate_or_unsafe_script_basename_rejected(self):
        for files in (
            [(b"X.pex", b"a", 0), (b"x.PEX", b"b", 0)],
            [(b"..\\x.pex", b"a", 0)],
            [(b"X:.pex", b"a", 0)],
        ):
            with self.subTest(files=files), self.assertRaises(BsaScriptError):
                self.index(archive([(b"scripts", files)]))

    def test_malformed_metadata_offsets_sizes_and_count_rejected(self):
        data = archive([(b"scripts", [(b"x.pex", b"actual", 0)])])
        for offset, replacement in (
            (4, struct.pack("<I", 106)),
            (8, struct.pack("<I", 0)),
            (12, struct.pack("<I", 0x43)),
            (16, struct.pack("<I", 0xFFFFFFFF)),
            (24, struct.pack("<I", 0)),
            (52, struct.pack("<Q", 0)),  # first v105 folder record offset
            (81, struct.pack("<I", 0)),  # script file data offset into archive header
            (77, struct.pack("<I", 0x3FFFFFFF)),  # script file size beyond EOF
        ):
            corrupted = data[:offset] + replacement + data[offset + len(replacement) :]
            with self.subTest(offset=offset), self.assertRaises(BsaScriptError):
                self.index(corrupted)
        with self.assertRaises(BsaScriptError):
            self.index(data[:-1])

    def test_zlib_bounds_decoded_size_and_rejects_trailing_data(self):
        raw = b"x" * 100
        for payload in (
            struct.pack("<I", 99) + zlib.compress(raw),
            struct.pack("<I", 100) + zlib.compress(raw) + b"tail",
            struct.pack("<I", 99999999) + zlib.compress(raw),
        ):
            with self.subTest(payload=payload):
                index = self.index(
                    archive([(b"scripts", [(b"x.pex", payload, 1 << 30)])], version=104)
                )
                with self.assertRaises(BsaScriptError):
                    read_bsa_script(index, "x.pex")

    def test_changed_archive_and_oversized_member_rejected(self):
        index = self.index(archive([(b"scripts", [(b"x.pex", b"actual", 0)])]))
        with patch("keybind_manager.parsers.bsa_scripts._MAX_STORED_BYTES", 1):
            with self.assertRaises(BsaScriptError):
                read_bsa_script(index, "x.pex")
        self.path.write_bytes(b"replacement")
        with self.assertRaisesRegex(BsaScriptError, "changed since indexing"):
            read_bsa_script(index, "x.pex")
