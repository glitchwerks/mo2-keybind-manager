import json
import os
import unittest

from keybind_manager.model import GAMEPLAY, KeyChord, SetIn
from keybind_manager.parsers.controlmap import (ControlMapParser, context_name,
                                                scan_controlmap)
from keybind_manager.vfs import DirVfs

from .helpers import TempTree

CM = "Interface/Controls/PC/controlmap.txt"
TEXT = (
    "// header comment\n// more header\n\n"
    "// Main Gameplay\n"
    "Left Attack/Block\t0xff\t\t0x1\t0x0009\t0\t1\t1\t0x8\n"
    "Sprint\t0x38\t0xff\t0x0040\t1\t0\t1\t0x8\n"
    "Combo\t0x2a+0x22\t0xff\t0xff\t1\t0\t0\t0x8\n"
    "\n// Lockpicking\n"
    "RotatePick\t0xff\t0xa\t0x000b\t0\t0\t0\t0x8\n"
    "RotateLock\t0x1e,0xff\t0xff\t0x000c\t0\t0\t0\t0x8\n"
)


def binds_by(result):
    return {(b.context, b.action, b.chord.device): b for b in result.binds}


class TestScan(unittest.TestCase):
    def test_contexts_and_positions(self):
        fields, warnings = scan_controlmap(TEXT)
        self.assertEqual(warnings, [])
        first = fields[0]
        self.assertEqual((first.context, first.event, first.device, first.line), (GAMEPLAY, "Left Attack/Block", "keyboard", 5))
        mouse = fields[1]
        self.assertEqual((mouse.text, mouse.column), ("0x1", 25))
        self.assertEqual(fields[-1].context, "Lockpicking")

    def test_context_aliases(self):
        self.assertEqual(context_name(" Main Gameplay "), GAMEPLAY)
        self.assertEqual(context_name("Menu Mode"), "Menu Mode")


class TestParser(unittest.TestCase):
    def test_winning_loose_file(self):
        files = {f"mods/Base Map/{CM}": TEXT, f"mods/Patch/{CM}": TEXT.replace("0x38", "0x2a", 1)}
        with TempTree(files) as root:
            r = ControlMapParser(bundled_path="/nonexistent").parse(DirVfs(root, ["Base Map", "Patch"]))
        b = binds_by(r)
        sprint = b[(GAMEPLAY, "Sprint", "Keyboard")]
        self.assertEqual(sprint.chord, KeyChord(0x2A))
        self.assertEqual(sprint.mod, "Base Map")
        self.assertEqual(sprint.source.origin, "Patch")
        self.assertEqual(sprint.source.set_in, SetIn.MOD_FILE)
        self.assertEqual([l.origin for l in sprint.layers], ["Base Map"])
        self.assertTrue(sprint.context_known)
        self.assertEqual(b[(GAMEPLAY, "Left Attack/Block", "Mouse")].chord, KeyChord(257))
        self.assertEqual(b[(GAMEPLAY, "Left Attack/Block", "Gamepad")].chord, KeyChord(280))
        self.assertEqual(b[(GAMEPLAY, "Combo", "Keyboard")].chord, KeyChord(0x22, frozenset({0x2A})))
        self.assertEqual(b[("Lockpicking", "RotateLock", "Keyboard")].chord, KeyChord(0x1E))
        # 0xff, mouse move and sticks give no bind
        self.assertNotIn(("Lockpicking", "RotatePick", "Mouse"), b)
        self.assertEqual(len(r.binds), 6)

    def test_custom_overrides_single_assignments(self):
        files = {f"mods/Base Map/{CM}": TEXT,
                 "custom/ControlMap_Custom.txt": "// Main Gameplay\nSprint\t0x2a\t0xff\t0x0040\t1\t0\t1\t0x8\n"}
        with TempTree(files) as root:
            r = ControlMapParser(bundled_path="/nonexistent").parse(DirVfs(root))
        b = binds_by(r)
        self.assertEqual(len(r.binds), 6)                   # base map kept
        sprint = b[(GAMEPLAY, "Sprint", "Keyboard")]
        self.assertEqual((sprint.chord, sprint.source.set_in, sprint.source.line),
                         (KeyChord(0x2A), SetIn.CUSTOM_INGAME, 2))
        self.assertEqual(sprint.mod, "Base Map")
        # unchanged assignments still point at the base file
        self.assertEqual(b[(GAMEPLAY, "Sprint", "Gamepad")].source.set_in, SetIn.MOD_FILE)

    def test_binary_custom_is_reported_and_base_kept(self):
        files = {f"mods/Base Map/{CM}": TEXT,
                 "custom/ControlMap_Custom.txt": b"\x01\x00\x02\x00\xff"}
        with TempTree(files) as root:
            r = ControlMapParser(bundled_path="/nonexistent").parse(DirVfs(root))
        self.assertEqual(len(r.binds), 6)
        self.assertIn("not text", r.warnings[0])

    def test_bundled_fallback(self):
        table = {"rows": [["Gameplay", "Journal", "0x24", "0xff", "0x0020"]]}
        with TempTree({"table.json": json.dumps(table), "mods/A/x.txt": ""}) as root:
            parser = ControlMapParser(bundled_path=os.path.join(root, "table.json"))
            r = parser.parse(DirVfs(root))
        self.assertEqual([(b.action, b.chord.code, b.source.set_in) for b in r.binds],
                         [("Journal", 0x24, SetIn.GAME_DEFAULT), ("Journal", 271, SetIn.GAME_DEFAULT)])
        self.assertEqual(r.binds[0].mod, "Vanilla")

    def test_no_source_warns(self):
        with TempTree({"mods/A/x.txt": ""}) as root:
            r = ControlMapParser(bundled_path="/nonexistent").parse(DirVfs(root))
        self.assertEqual(r.binds, [])
        self.assertEqual(len(r.warnings), 1)

    def test_bad_value_warns(self):
        with TempTree({f"mods/A/{CM}": "// Main Gameplay\nX\tzz\t0xff\t0xff\t0\t0\t0\t0\n"}) as root:
            r = ControlMapParser(bundled_path="/nonexistent").parse(DirVfs(root))
        self.assertEqual(r.binds, [])
        self.assertIn("not a number", r.warnings[0])


if __name__ == "__main__":
    unittest.main()
