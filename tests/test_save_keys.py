"""Synthetic Skyrim SE saves for read-only MCM binding tests."""
import unittest
import zlib
from pathlib import Path
from struct import pack

from keybind_manager import view
from keybind_manager.model import BindStatus, KeyChord
from keybind_manager.scanner import scan, to_json
from keybind_manager.snapshot import capture
from keybind_manager.vfs import DirVfs

from .helpers import TempTree
from .test_plugin_defaults import BASE, plugin, string


def save_bytes(key=33, *, compression=0, light=True, quest=0xD6A,
               member=b"::PresetKey_var", kind=3, duplicate=False):
    """Build an ESS with a decoy quest, a parent member and a saved key."""
    strings = [b"", b"Quest", b"OBodyNGScript", b"Other", member, b"Int"]
    pap = pack("<HI", 2, len(strings)) + b"".join(map(string, strings))
    pap += pack("<I", 2)  # script definitions, then name/parent/members
    pap += pack("<5I", 1, 0, 1, 3, 5) + pack("<5I", 2, 1, 1, 4, 5)
    pap += pack("<I", 2)
    for eid, ref in ((100, 2 if duplicate else 1), (200, 2)):
        pap += pack("<QII", eid, 2, 0) + ref.to_bytes(3, "big") + b"\0"
    pap += pack("<4I", 0, 0, 0, 0)  # refs, arrays, runtime, stacks
    for eid, value in ((100, 45), (200, key)):
        pap += pack("<QBIIII", eid, 4, 0, 0, 0, 2)
        pap += pack("<BiBi", 3, 17, kind, value)
    table = pack("<II", 1001, len(pap)) + pap
    header = (pack("<II", 12, 1) + string(b"Hero") + pack("<I", 1)
              + string(b"Town") + string(b"01.02.03") + string(b"NordRace")
              + pack("<HffQIIH", 0, 0, 0, 0, 1, 1, compression))
    prefix = b"TESV_SAVEGAME" + pack("<I", len(header)) + header + bytes(4)
    mods = bytes([1 if light else 2]) + string(b"Skyrim.esm")
    if light:
        mods += pack("<H", 2) + string(b"Other.esl") + string(b"obody.esp")
        form = 0xFE001000 | quest
    else:
        mods += string(b"OBody.esp") + pack("<H", 0)
        form = 0x01000000 | quest
    body = pack("<BI", 78, len(mods)) + mods
    start = len(prefix) + len(body) + 100
    end = start + len(table)
    body += pack("<10I60x", end, end + 16, start, start, start, start,
                 0, 0, 0, 0)
    body += table + pack("<4I", 2, form + 1, form, 0)
    if compression:
        if compression == 1:
            data = zlib.compress(body)
        else:
            # One literal-only LZ4 sequence.
            n, rest = divmod(len(body) - 15, 255)
            data = b"\xf0" + b"\xff" * n + bytes([rest]) + body
        body = pack("<II", len(body), len(data)) + data
    return prefix + body


class TestSaveKeys(unittest.TestCase):
    """A selected save replaces only the verified control."""

    def read(self, data):
        files = {BASE: plugin(),
                 "mods/OBody Next Generation/Scripts/MCM.pex": b"SKI_ConfigBase"}
        if data is not None:
            files["saves/Hero.ess"] = data
        with TempTree(files) as root:
            path = Path(root, "saves/Hero.ess")
            snap = capture(DirVfs(root, load_order=("OBody.esp",)))
            result = scan(snap, save_path=str(path), profile="NAC")
            if data is not None:
                self.assertEqual(path.read_bytes(), data)
            self.assertNotIn(root, str(to_json(result)))
            row, = [b for b in result.binds if b.mod == "OBody Next Generation"]
            return row, result

    def test_changed_key_wins_with_source_and_conflicts(self):
        for codec in (0, 1, 2):
            with self.subTest(codec=codec):
                row, result = self.read(save_bytes(33, compression=codec,
                                                   light=codec != 1))
                self.assertEqual(result.warnings, [])
                self.assertFalse(result.cant_read)
                self.assertNotIn("save games can't be read", view.footer_text(result))
                self.assertEqual(row.chord, KeyChord(33))
                self.assertTrue(row.counts)
                self.assertIn(row.id, result.by_bind)  # vanilla F
                self.assertEqual(row.source.vfs_path, "Hero.ess")
                self.assertEqual(row.source.origin, "NAC")
                self.assertFalse(row.source.can_open)
                self.assertEqual(row.layers[0].raw_value, "24")
                details = view.detail(row, result)
                self.assertIn("OBody.esp", str(details.layers))
                self.assertIn("NAC", str(details.grid))
                self.assertIn("Hero.ess", str(details.grid))

    def test_lz4_repeated_matches_and_invalid_distance(self):
        from keybind_manager.parsers.ess import _lz4

        self.assertEqual(_lz4(memoryview(b"\x22ab\x02\x00\x50cdefg"), 13),
                         b"ababababcdefg")
        for offset in (0, 3):
            with self.assertRaises(ValueError):
                _lz4(memoryview(b"\x22ab" + pack("<H", offset)), 8)

    def test_no_enabled_supported_mod_reports_unavailable(self):
        with TempTree({"saves/A.ess": save_bytes()}) as root:
            result = scan(DirVfs(root), save_path=str(Path(root, "saves/A.ess")),
                          profile="Test")
            self.assertTrue(any("supported" in w for w in result.warnings))
            self.assertFalse(any(b.source.kind == "Skyrim save"
                                 for b in result.binds))

    def test_explicit_clear_wins(self):
        row, result = self.read(save_bytes(-1))
        self.assertEqual(row.status, BindStatus.UNBOUND)
        self.assertIsNone(row.chord)
        self.assertEqual(row.layers[0].raw_value, "24")
        self.assertNotIn(row.id, result.by_bind)

    def test_missing_unreadable_or_ambiguous_data_cannot_confirm_a_key(self):
        for data in (None, b"wrong", save_bytes()[:-20], save_bytes(777),
                     save_bytes().replace(b"obody.esp", b"other.esp"),
                     save_bytes(member=b"OtherKey"), save_bytes(kind=4),
                     save_bytes(quest=0xD6B), save_bytes(duplicate=True),
                     save_bytes(compression=1)[:-2],
                     save_bytes(compression=2)[:-2]):
            with self.subTest(length=len(data or b"")):
                row, result = self.read(data)
                self.assertEqual(row.status, BindStatus.PLUGIN_DEFAULT)
                self.assertEqual(len(result.cant_read), 1)
                self.assertNotIn(row.id, result.by_bind)
                self.assertTrue(any("Hero.ess" in w for w in result.warnings))
