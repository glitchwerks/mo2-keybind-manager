"""Exercise the small, read-only save catalog independently of Qt and the VM parser."""

import os
import unittest
from dataclasses import FrozenInstanceError
from datetime import datetime, timezone
from pathlib import Path
from struct import pack
from unittest.mock import patch

from keybind_manager import save_browser

from .helpers import TempTree

FILENAME = "Save4_ABCD_0_52617A68696E6461_WhiterunWorld_000120_20261227044138_1_1.ess"
PIXELS = b"\x10\x20\x30\x00\x40\x50\x60\x12"


def string(value: bytes) -> bytes:
    return pack("<H", len(value)) + value


def ess_header(*, version=12, width=2, height=1, filetime=116445600000000000):
    """Build a v12 header followed by two pixels and no save body."""
    header = (
        pack("<II", version, 4)
        + string("Razhinda".encode())
        + pack("<I", 17)
        + string(b"Whiterun")
        + string(b"001.20.37")
        + string(b"KhajiitRace")
        + pack("<HffQIIH", 0, 0.5, 2.0, filetime, width, height, 2)
    )
    return b"TESV_SAVEGAME" + pack("<I", len(header)) + header


class TestSaveBrowser(unittest.TestCase):
    browser = save_browser

    def test_metadata_from_header_and_cosave(self):
        with TempTree(
            {FILENAME: ess_header() + PIXELS, FILENAME[:-4] + ".skse": b"cosave"}
        ) as root:
            path = Path(root, FILENAME)
            before = path.stat()
            entry = self.browser.read_entry(str(path))

            self.assertEqual(entry.path, str(path))
            self.assertEqual(entry.name, "Save4")
            self.assertEqual(entry.character, "Razhinda")
            self.assertEqual(entry.location, "Whiterun")
            self.assertEqual(entry.level, 17)
            self.assertEqual(entry.playtime, "001.20.37")
            self.assertEqual(entry.saved_at, datetime(1970, 1, 2, tzinfo=timezone.utc))
            self.assertEqual(entry.save_type, "Manual")
            self.assertTrue(entry.has_cosave)
            self.assertFalse(entry.warning)
            self.assertEqual(path.read_bytes(), ess_header() + PIXELS)
            self.assertEqual(path.stat().st_mtime_ns, before.st_mtime_ns)
            with self.assertRaises(FrozenInstanceError):
                entry.name = "Changed"

    def test_preview_is_rgbx_and_reads_only_on_request(self):
        with TempTree({FILENAME: ess_header() + PIXELS}) as root:
            path = Path(root, FILENAME)
            data_limit = len(ess_header())
            original_open = open

            class HeaderOnly:
                def __enter__(self):
                    self.fp = original_open(path, "rb")
                    return self

                def __exit__(self, *_):
                    self.fp.close()

                def __getattr__(self, name):
                    return getattr(self.fp, name)

                def read(self, count=-1):
                    if count < 0 or self.fp.tell() + count > data_limit:
                        raise AssertionError(
                            "Save listing attempted to read the embedded image or body"
                        )
                    return self.fp.read(count)

            with patch("builtins.open", side_effect=lambda *_args, **_kwargs: HeaderOnly()):
                entry = self.browser.read_entry(str(path))
            self.assertEqual(entry.level, 17)
            self.assertFalse(entry.has_cosave)
            self.assertEqual(
                self.browser.read_thumbnail(entry), (2, 1, b"\x10\x20\x30\xff\x40\x50\x60\xff")
            )

    def test_filename_and_mtime_when_metadata_is_invalid(self):
        with TempTree({FILENAME: b"broken"}) as root:
            path = Path(root, FILENAME)
            os.utime(path, (86400, 86400))
            entry = self.browser.read_entry(str(path))
            self.assertEqual(entry.name, "Save4")
            self.assertEqual(entry.character, "Razhinda")
            self.assertEqual(entry.location, "WhiterunWorld")
            self.assertIsNone(entry.level)
            self.assertEqual(entry.saved_at, datetime(1970, 1, 2, tzinfo=timezone.utc))
            self.assertTrue(entry.warning)
            self.assertIsNone(self.browser.read_thumbnail(entry))

    def test_filename_fallback_preserves_caption_separator_in_character(self):
        character = "Hero · Friend"
        filename = FILENAME.replace("52617A68696E6461", character.encode().hex())
        with TempTree({filename: b"broken"}) as root:
            entry = self.browser.read_entry(str(Path(root, filename)))
            self.assertEqual(entry.character, character)
            self.assertEqual(entry.location, "WhiterunWorld")

    def test_save_types_and_nonstandard_name(self):
        for name, label, kind in (
            ("AutoSave1_foo.ess", "AutoSave1", "Auto"),
            ("quicksave_foo.ess", "quicksave", "Quick"),
            ("save7.ESS", "save7", "Manual"),
            ("My adventure.ess", "My adventure", "Other"),
            ("Saved manual backup.ess", "Saved manual backup", "Other"),
        ):
            with self.subTest(name=name), TempTree({name: ess_header() + PIXELS}) as root:
                entry = self.browser.read_entry(str(Path(root, name)))
                self.assertEqual(entry.name, label)
                self.assertEqual(entry.save_type, kind)

    def test_missing_save(self):
        with TempTree({}) as root:
            path = Path(root, "Lost.ess")
            entry = self.browser.read_entry(str(path))
            self.assertEqual(entry.path, str(path))
            self.assertEqual(entry.name, "Lost")
            self.assertTrue(entry.warning)
            self.assertIsNone(entry.saved_at)
            self.assertIsNone(self.browser.read_thumbnail(entry))

    def test_oversized_or_truncated_header_falls_back(self):
        for data in (
            b"TESV_SAVEGAME" + pack("<I", 0xFFFFFFFF),
            ess_header()[:-5],
            ess_header(version=11) + PIXELS,
        ):
            with self.subTest(size=len(data)), TempTree({"A.ess": data}) as root:
                entry = self.browser.read_entry(str(Path(root, "A.ess")))
                self.assertIsNone(entry.level)
                self.assertTrue(entry.warning)
                self.assertIsNone(self.browser.read_thumbnail(entry))

    def test_bad_preview_does_not_hide_header_metadata(self):
        for data in (
            ess_header(width=0xFFFFFFFF, height=0xFFFFFFFF),
            ess_header(width=0, height=1),
            ess_header(width=32768, height=1) + bytes(32768 * 4),
            ess_header() + PIXELS[:-1],
        ):
            with self.subTest(size=len(data)), TempTree({"A.ess": data}) as root:
                entry = self.browser.read_entry(str(Path(root, "A.ess")))
                self.assertEqual(entry.level, 17)
                self.assertTrue(entry.warning)
                self.assertIsNone(self.browser.read_thumbnail(entry))

    def test_preview_unavailable_after_change_or_deletion(self):
        with TempTree({"A.ess": ess_header() + PIXELS}) as root:
            path = Path(root, "A.ess")
            entry = self.browser.read_entry(str(path))
            path.write_bytes(ess_header() + PIXELS + b"change")
            self.assertIsNone(self.browser.read_thumbnail(entry))
            path.unlink()
            self.assertIsNone(self.browser.read_thumbnail(entry))

    def test_invalid_filetime_falls_back_to_mtime(self):
        with TempTree({"A.ess": ess_header(filetime=0xFFFFFFFFFFFFFFFF) + PIXELS}) as root:
            path = Path(root, "A.ess")
            os.utime(path, (86400, 86400))
            entry = self.browser.read_entry(str(path))
            self.assertEqual(entry.level, 17)
            self.assertEqual(entry.saved_at, datetime(1970, 1, 2, tzinfo=timezone.utc))


if __name__ == "__main__":
    unittest.main()
