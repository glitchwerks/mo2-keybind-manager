"""Plugin defaults, including winning records and the worker snapshot."""

from __future__ import annotations

import dataclasses
import json
import unittest
import zlib
from pathlib import Path
from struct import pack
from unittest.mock import patch
from zipfile import ZipFile

from keybind_manager import conflicts, view
from keybind_manager.model import BindStatus, KeyChord, ParseResult
from keybind_manager.parsers import plugin_defaults
from keybind_manager.scanner import reapply, scan, to_json
from keybind_manager.snapshot import capture
from keybind_manager.vfs import DirVfs, OrganizerVfs

from .helpers import TempTree, bind


def field(tag: bytes, data: bytes) -> bytes:
    """Encode a short subrecord."""
    return pack("<4sH", tag, len(data)) + data


def string(data: bytes) -> bytes:
    """Encode a VMAD string."""
    return pack("<H", len(data)) + data


def record(tag: bytes, data: bytes, form: int = 0, flags: int = 0) -> bytes:
    """Encode a Skyrim SE record."""
    return pack("<4sIII4xH2x", tag, len(data), flags, form, 44) + data


def plugin(
    key: int = 24,
    masters: tuple = ("Skyrim.esm",),
    *,
    index: int = 1,
    local: int = 0xD6A,
    flags: int = 0,
    script: bytes = b"OBodyNGScript",
    prop: bytes = b"PresetKey",
    vmad: bytes | None = None,
) -> bytes:
    """Build a quest with neighboring booleans and an unrelated integer."""
    header = field(b"HEDR", pack("<fII", 1.7, 2, 0xD6B))
    for master in masters:
        header += field(b"MAST", master.encode() + b"\0")
        header += field(b"DATA", bytes(8))
    if vmad is None:
        vmad = (
            pack("<HHH", 5, 2, 1)
            + string(script)
            + pack("<BH", 0, 3)
            + string(b"ORefitEnabled")
            + b"\x05\x01\x01"
            + string(b"Count")
            + pack("<BBi", 3, 1, 42)
            + string(prop)
            + pack("<BBi", 3, 1, key)
        )
    data = field(b"EDID", b"OBodyNGQuest\0") + field(b"VMAD", vmad)
    if flags & 0x40000:
        data = pack("<I", len(data)) + zlib.compress(data)
    quest = record(b"QUST", data, index << 24 | local, flags)
    group = pack("<4sI4s12x", b"GRUP", 24 + len(quest), b"QUST")
    return record(b"TES4", header) + group + quest


BASE = "mods/OBody Next Generation/OBody.esp"
MASTERS = ("Skyrim.esm", "obody.ESP", "Other.esm")


class TestPluginDefaults(unittest.TestCase):
    """Exercise real scan output, including source details and conflicts."""

    def test_rules_travel_with_plugin(self):
        from tools.deploy import deploy
        from tools.package_plugin import build_zip

        path = "keybind_manager/rules/plugin_defaults.json"
        with TempTree({"plugins/placeholder": ""}) as root:
            with ZipFile(build_zip(root)) as archive:
                self.assertIn(path, archive.namelist())
                data = archive.read(path)
            deploy(root)
            self.assertEqual((Path(root) / "plugins" / path).read_bytes(), data)
            self.assertEqual(json.loads(data)[0]["plugin"], "OBody.esp")

    def test_snapshot_freezes_an_additional_mapping_and_skips_invalid_entries(self):
        from .test_save_keys import save_bytes

        rule = dict(
            plugin="Example.esm",
            local="001ABC",
            editor_id="AnotherQuest",
            script="InputScript",
            prop="Toggle",
            action="Toggle light",
        )
        obody = dict(
            plugin="OBody.esp",
            local="000D6A",
            editor_id="OBodyNGQuest",
            script="OBodyNGScript",
            prop="PresetKey",
            action="Custom label",
        )
        bad = [
            None,
            {},
            dict(rule, local="1000000"),
            dict(rule, local=True),
            dict(rule, script=" "),
            dict(rule, plugin="../Example.esm"),
            dict(rule, action="Duplicate"),
        ]
        files = {
            BASE: plugin(),
            "Hero.ess": save_bytes(33),
            "mods/Example/Example.esm": plugin(
                35, local=0x1ABC, script=b"InputScript", prop=b"Toggle"
            ).replace(b"OBodyNGQuest", b"AnotherQuest"),
            "rules.json": json.dumps([rule, *bad, obody]),
        }
        with TempTree(files) as root:
            path = Path(root) / "rules.json"
            with patch.object(plugin_defaults, "RULES_PATH", path, create=True):
                snap = capture(
                    DirVfs(root, load_order=("Example.esm", "OBody.esp")),
                    include_save_sources=True,
                )
                path.write_text("[]", encoding="utf-8")
                result = scan(snap, save_path=str(Path(root) / "Hero.ess"))
        rows = [
            (b.action, b.chord.code)
            for b in result.binds
            if b.mod in ("Example", "OBody Next Generation")
        ]
        self.assertEqual(rows, [("Toggle light", 35), ("Custom label", 33)])
        self.assertEqual(sum("plugin_defaults.json" in w for w in result.warnings), len(bad))

    def test_missing_or_invalid_file_preserves_other_sources(self):
        for data in (None, "{", "{}", b"\xff"):
            with self.subTest(data=data), TempTree({BASE: plugin()}) as root:
                path = Path(root) / "rules.json"
                if data is not None:
                    path.write_bytes(data if isinstance(data, bytes) else data.encode())
                with patch.object(plugin_defaults, "RULES_PATH", path, create=True):
                    result = scan(capture(DirVfs(root, load_order=("OBody.esp",))))
                self.assertTrue(any("plugin_defaults.json" in w for w in result.warnings))
                self.assertTrue(result.binds)
                self.assertFalse(any(b.mod == "OBody Next Generation" for b in result.binds))

    def test_organizer_limits_reads_to_active_declaring_and_dependent_files(self):
        class Plugins:
            order = {"Late.esl": 8, "Off.esp": -1, "OBody.esp": 4, "Other.esp": 6, "Early.esm": 5}

            def pluginNames(self):
                return list(self.order)

            def loadOrder(self, name):
                return self.order.get(name, -1)

            def masters(self, name):
                return [] if name == "Other.esp" else ["OBODY.ESP"]

        class Organizer:
            def pluginList(self):
                return Plugins()

            def getFileOrigins(self, name):
                return ["overwrite"]

            def overwritePath(self):
                return "output"

        vfs = OrganizerVfs(Organizer())
        files = vfs.plugin_files("obody.esp")
        self.assertEqual([name for name, copies in files], ["OBody.esp", "Early.esm", "Late.esl"])
        self.assertEqual(files[0][1][0].origin, "Overwrite")
        self.assertEqual(vfs.plugin_files("Off.esp"), [])
        self.assertEqual(vfs.plugin_files("Missing.esp"), [])

    def read(self, files, order=("OBody.esp",), extra=()):
        """Scan the snapshot after the directory VFS goes out of scope."""
        from keybind_manager.parsers import PARSERS

        with TempTree(files) as root:
            vfs = DirVfs(root, load_order=order)
            snap = capture(vfs)
            result = scan(snap, [*PARSERS, *extra])
            self.assertFalse(snap.misses)
            return result

    def test_default_is_visible_but_never_conflicts(self):
        result = self.read({BASE: plugin()})
        self.assertEqual(result.warnings, [])
        rows = [b for b in result.binds if b.mod == "OBody Next Generation"]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.chord, KeyChord(24))
        self.assertEqual(view.key_text(row), "O")
        self.assertEqual(view.set_in_text(row), "Plugin default")
        self.assertIn("unknown", row.status.value)
        self.assertFalse(row.counts)
        self.assertEqual(conflicts.find([row, bind(999, 24)]), [])
        changed = reapply(result, {"mods": {row.mod: "Global"}, "binds": {}})
        self.assertNotIn(row.id, changed.by_bind)
        self.assertFalse(changed.binds[row.id - 1].counts)

    def test_winner_uses_file_local_master_index_and_active_order(self):
        files = {
            BASE: plugin(),
            "mods/A/First.esm": plugin(33, MASTERS),
            "mods/B/Last.esl": plugin(35, MASTERS),
            "overwrite/Last.esl": plugin(36, MASTERS, flags=0x40000),
            "mods/C/Off.esp": plugin(37, MASTERS),
            "mods/D/Other.esp": plugin(38),
        }
        order = ("OBody.esp", "First.esm", "Last.esl", "Other.esp")
        result = self.read(files, order)
        self.assertEqual(result.warnings, [])
        rows = [b for b in result.binds if b.mod == "OBody Next Generation"]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.chord, KeyChord(36))
        self.assertEqual(row.source.vfs_path, "Last.esl")
        self.assertEqual(row.source.origin, "Overwrite")
        details = str(view.detail(row, result).grid)
        for name in (
            "OBody.esp",
            "QUST",
            "000D6A",
            "OBodyNGQuest",
            "OBodyNGScript",
            "PresetKey",
            "Last.esl",
            "Overwrite",
        ):
            self.assertIn(name, details)
        self.assertNotIn(row.source.real_path, str(to_json(result)))
        other = self.read(files, ("OBody.esp", "Last.esl", "First.esm"))
        self.assertEqual(other.binds[-1].chord, KeyChord(33))

    def test_missing_or_disabled_declaration_has_no_default(self):
        for order in ((), ("Patch.esp",)):
            result = self.read({BASE: plugin(), "mods/A/Patch.esp": plugin(33, MASTERS)}, order)
            self.assertFalse(any(b.mod == "OBody Next Generation" for b in result.binds))

    def test_wrong_identity_and_removed_property_never_leak_defaults(self):
        for patch_data, expected in (
            (plugin(33, MASTERS, index=2), 24),
            (plugin(33, MASTERS, local=0xD6B), 24),
            (plugin(33, MASTERS, prop=b"Hotkey"), None),
            (plugin(33, MASTERS, script=b"AnotherScript"), None),
            (plugin(33, MASTERS, flags=0x20), None),
        ):
            with self.subTest(expected=expected):
                data = {BASE: plugin(), "mods/A/Patch.esp": patch_data}
                result = self.read(data, ("OBody.esp", "Patch.esp"))
                codes = [b.chord.code for b in result.binds if b.mod == "OBody Next Generation"]
                self.assertEqual(codes, [] if expected is None else [expected])

    def test_removed_vmad_entries_suppress_both_patch_and_base_keys(self):
        """A winning patch can mark a value removed and retain its bytes."""
        for script, prop in ((2, 1), (3, 1), (0, 3)):
            with self.subTest(script_status=script, property_status=prop):
                vmad = (
                    pack("<HHH", 5, 2, 1)
                    + string(b"OBodyNGScript")
                    + pack("<BH", script, 1)
                    + string(b"PresetKey")
                    + pack("<BBi", 3, prop, 33)
                )
                patch = plugin(masters=MASTERS, vmad=vmad)
                files = {BASE: plugin(), "mods/A/Patch.esp": patch}
                result = self.read(files, ("OBody.esp", "Patch.esp"))
                self.assertEqual(result.warnings, [])
                self.assertFalse(any(b.mod == "OBody Next Generation" for b in result.binds))

    def test_inherited_key_after_removed_scripts_and_properties(self):
        """Removed entries consume their payloads without claiming the key."""
        script = string(b"OBodyNGScript")
        key = string(b"PresetKey")
        vmad = (
            pack("<HHH", 5, 2, 2)
            + script
            + pack("<BH", 2, 1)
            + key
            + pack("<BBi", 3, 1, 33)
            + script
            + pack("<BH", 1, 3)
            + key
            + pack("<BBi", 3, 3, 34)
            + string(b"OldSetting")
            + pack("<BB", 0, 3)
            + key
            + pack("<BBi", 3, 1, 35)
        )
        result = self.read({BASE: plugin(vmad=vmad)})
        self.assertEqual(result.warnings, [])
        (row,) = [b for b in result.binds if b.mod == "OBody Next Generation"]
        self.assertEqual(row.chord, KeyChord(35))

    def test_bad_winner_warns_without_resurrecting_the_base(self):
        for bad in (
            b"",
            b"TES4",
            plugin(42, MASTERS)[:-1],
            plugin(9999, MASTERS),
            plugin(42, MASTERS, vmad=b"\x05\x00"),
            plugin(42, MASTERS, flags=0x40000)[:-5] + bytes(5),
        ):
            data = {BASE: plugin(), "mods/A/Bad.esp": bad}
            result = self.read(data, ("OBody.esp", "Bad.esp"))
            self.assertTrue(any("Bad.esp" in w for w in result.warnings))
            self.assertFalse(any(b.mod == "OBody Next Generation" for b in result.binds))

    def test_cannot_mislabel_a_different_quest_as_obody(self):
        renamed = plugin().replace(b"OBodyNGQuest", b"AnotherQuest")
        result = self.read({BASE: renamed})
        self.assertFalse(any(b.mod == "OBody Next Generation" for b in result.binds))

    def test_skips_array_values_and_alias_tail(self):
        vmad = (
            pack("<HHH", 5, 2, 1)
            + string(b"OBodyNGScript")
            + pack("<BH", 0, 3)
            + string(b"Names")
            + pack("<BBI", 12, 1, 1)
            + string(b"PresetKey")
            + string(b"Numbers")
            + pack("<BBIii", 13, 1, 2, 24, 55)
            + string(b"PresetKey")
            + pack("<BBi", 3, 1, 32)
            + b"\x02\x00\x00\x00\x00\x00\x00"
        )
        result = self.read({BASE: plugin(vmad=vmad)})
        (row,) = [b for b in result.binds if b.mod == "OBody Next Generation"]
        self.assertEqual(row.chord, KeyChord(32))

    def test_saved_or_cleared_value_keeps_default_as_a_layer(self):
        default = self.read({BASE: plugin()}).binds[-1]
        for code, status in ((30, BindStatus.SET_IN_GAME), (None, BindStatus.UNBOUND)):
            saved = dataclasses.replace(
                default,
                status=status,
                chord=KeyChord(code) if code else None,
                source=dataclasses.replace(
                    default.source, kind="Save", vfs_path="Hero.ess", raw_value=str(code or -1)
                ),
            )

            class Save:
                name = "Save"

                def parse(self, vfs):
                    return ParseResult([saved])

            result = self.read({BASE: plugin()}, extra=[Save()])
            rows = [b for b in result.binds if b.mod == "OBody Next Generation"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].chord, saved.chord)
            self.assertEqual(rows[0].source, saved.source)
            (layer,) = rows[0].layers
            self.assertEqual(layer.vfs_path, "OBody.esp")
            self.assertEqual(layer.raw_value, "24")
            self.assertEqual(layer.setting, default.source.setting)
            self.assertIn("OBody.esp", str(view.detail(rows[0], result).layers))

    def test_unbound_default_remains_a_default(self):
        result = self.read({BASE: plugin(-1)})
        (row,) = [b for b in result.binds if b.mod == "OBody Next Generation"]
        self.assertIsNone(row.chord)
        self.assertEqual(view.set_in_text(row), "Plugin default")
        self.assertFalse(row.counts)

    def test_noninteger_property_and_unsupported_format_are_rejected(self):
        script = string(b"OBodyNGScript") + pack("<BH", 0, 1) + string(b"PresetKey")
        for version, kind in ((5, 4), (6, 3)):
            vmad = pack("<HHH", version, 2, 1) + script + pack("<BBi", kind, 1, 24)
            result = self.read({BASE: plugin(vmad=vmad)})
            self.assertTrue(any("OBody.esp" in w for w in result.warnings))
            self.assertFalse(any(b.mod == "OBody Next Generation" for b in result.binds))
