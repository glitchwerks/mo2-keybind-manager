import dataclasses
import json
import os
import unittest

from keybind_manager import conflicts
from keybind_manager.model import GAMEPLAY, KeyChord, SetIn, Severity
from keybind_manager.parsers.controlmap import (
    BUNDLED,
    ControlMapParser,
    context_name,
    load_bundled,
    scan_controlmap,
)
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
        self.assertEqual(
            (first.context, first.event, first.device, first.line),
            (GAMEPLAY, "Left Attack/Block", "keyboard", 5),
        )
        mouse = fields[1]
        self.assertEqual((mouse.text, mouse.column), ("0x1", 25))
        self.assertEqual(fields[-1].context, "Lockpicking")

    def test_header_after_explanatory_comments(self):
        # Real files put "// Main Gameplay" after a comment block, with no blank line.
        text = (
            "// 1st field: User event name.  DO NOT ALTER!\n//\t\t\n"
            "// Blank lines signify the start of a new input context.\n// Main Gameplay\t\t\n"
            "Forward\t0x11\t0xff\t0xff\t1\t1\t0\t0x801\n\t\t\n"
            "// Menu Mode\nAccept\t!0,Forward\t0xff\t0x1000\t0\t0\t0\t0x8\n"
        )
        fields, warnings = scan_controlmap(text)
        self.assertEqual(warnings, [])
        self.assertEqual([f.context for f in fields[::3]], [GAMEPLAY, "Menu Mode"])

    def test_unknown_headers_fall_back_to_vanilla_order(self):
        # Gamepad++ writes notes as comments; only the block position counts.
        text = (
            "// B + LEFT TRIGGER - Zoom out\nForward\t0x11\t0xff\t0xff\t1\t1\t0\n\n"
            "// my notes\nAccept\t0x1c\t0xff\t0xff\t0\t0\t0\n"
        )
        fields, _ = scan_controlmap(text)
        self.assertEqual([f.context for f in fields[::3]], [GAMEPLAY, "Menu Mode"])

    def test_references_resolve_to_block_zero(self):
        text = (
            "// Main Gameplay\nActivate\t0x12\t0xff\t0x1000\t1\t1\t1\n"
            "Tween Menu\t0x0f\t0xff\t0x0020\t1\t1\t1\nPause\t0x01\t0xff\t0xff\t1\t1\t0\n\n"
            "// Menu Mode\nAccept\t!0,Activate\t0xff\t0x1000\t0\t0\t0\n"
            "Cancel\t!0,Tween Menu,!0,Pause\t0xff\t!0,Tween Menu\t0\t0\t0\n"
            "Bad\t!0,Nothing\t0xff\t0xff\t0\t0\t0\n"
        )
        fields, warnings = scan_controlmap(text)
        got = {(f.event, f.device): (f.text, f.raw) for f in fields if f.context == "Menu Mode"}
        self.assertEqual(got[("Accept", "keyboard")], ("0x12", "!0,Activate"))
        self.assertEqual(got[("Cancel", "keyboard")], ("0x0f,0x01", "!0,Tween Menu,!0,Pause"))
        self.assertEqual(got[("Cancel", "gamepad")], ("0x0020", "!0,Tween Menu"))
        self.assertEqual(got[("Bad", "keyboard")][0], "0xff")
        self.assertEqual(len(warnings), 1)
        self.assertIn("Nothing", warnings[0])

    def test_context_aliases(self):
        self.assertEqual(context_name(" Main Gameplay "), GAMEPLAY)
        self.assertEqual(context_name("Menu Mode"), "Menu Mode")


class TestParser(unittest.TestCase):
    def test_winning_loose_file(self):
        files = {f"mods/Base Map/{CM}": TEXT, f"mods/Patch/{CM}": TEXT.replace("0x38", "0x2a", 1)}
        with TempTree(files) as root:
            r = ControlMapParser(bundled_path="/nonexistent").parse(
                DirVfs(root, ["Base Map", "Patch"])
            )
        b = binds_by(r)
        sprint = b[(GAMEPLAY, "Sprint", "Keyboard")]
        self.assertEqual(sprint.chord, KeyChord(0x2A))
        self.assertEqual(sprint.mod, "Patch")
        self.assertEqual(sprint.source.origin, "Patch")
        self.assertEqual(sprint.source.set_in, SetIn.MOD_FILE)
        self.assertEqual([layer.origin for layer in sprint.layers], ["Base Map"])
        self.assertTrue(sprint.context_known)
        self.assertEqual(b[(GAMEPLAY, "Left Attack/Block", "Mouse")].chord, KeyChord(257))
        self.assertEqual(b[(GAMEPLAY, "Left Attack/Block", "Gamepad")].chord, KeyChord(280))
        self.assertEqual(
            b[(GAMEPLAY, "Combo", "Keyboard")].chord, KeyChord(0x22, frozenset({0x2A}))
        )
        self.assertEqual(b[("Lockpicking", "RotateLock", "Keyboard")].chord, KeyChord(0x1E))
        # 0xff, mouse move and sticks give no bind
        self.assertNotIn(("Lockpicking", "RotatePick", "Mouse"), b)
        self.assertEqual(len(r.binds), 6)

    def test_custom_overrides_single_assignments(self):
        files = {
            f"mods/Base Map/{CM}": TEXT,
            "custom/ControlMap_Custom.txt": "// Main Gameplay\nSprint\t0x2a\t0xff\t0x0040\t1\t0\t1\t0x8\n",
        }
        with TempTree(files) as root:
            r = ControlMapParser(bundled_path="/nonexistent").parse(DirVfs(root))
        b = binds_by(r)
        self.assertEqual(len(r.binds), 6)  # base map kept
        sprint = b[(GAMEPLAY, "Sprint", "Keyboard")]
        self.assertEqual(
            (sprint.chord, sprint.source.set_in, sprint.source.line),
            (KeyChord(0x2A), SetIn.CUSTOM_INGAME, 2),
        )
        self.assertEqual(sprint.mod, "Base Map")
        # unchanged assignments still point at the base file
        self.assertEqual(b[(GAMEPLAY, "Sprint", "Gamepad")].source.set_in, SetIn.MOD_FILE)

    def test_binary_custom_is_reported_and_base_kept(self):
        files = {
            f"mods/Base Map/{CM}": TEXT,
            "custom/ControlMap_Custom.txt": b"\x01\x00\x02\x00\xff",
        }
        with TempTree(files) as root:
            r = ControlMapParser(bundled_path="/nonexistent").parse(DirVfs(root))
        self.assertEqual(len(r.binds), 6)
        self.assertIn("not text", r.warnings[0])

    def test_bundled_fallback(self):
        table = {"rows": [["Gameplay", "Journal", "0x24", "0xff", "0x0020"]]}
        with TempTree({"table.json": json.dumps(table), "mods/A/x.txt": ""}) as root:
            parser = ControlMapParser(bundled_path=os.path.join(root, "table.json"))
            r = parser.parse(DirVfs(root))
        self.assertEqual(
            [(b.action, b.chord.code, b.source.set_in) for b in r.binds],
            [("Journal", 0x24, SetIn.GAME_DEFAULT), ("Journal", 271, SetIn.GAME_DEFAULT)],
        )
        self.assertEqual(r.binds[0].mod, "Vanilla")

    def test_shipped_vanilla_table(self):
        fields = load_bundled(BUNDLED)
        kb = {(f.context, f.event): f.text for f in fields if f.device == "keyboard"}
        self.assertEqual(kb[(GAMEPLAY, "Journal")], "0x24")
        self.assertEqual(kb[(GAMEPLAY, "Sprint")], "0x38")
        self.assertEqual(kb[(GAMEPLAY, "Toggle POV")], "0x21")
        self.assertEqual(kb[("Menu Mode", "Accept")], "0x12")
        self.assertFalse(any("!" in f.text for f in fields))
        with TempTree({"mods/A/x.txt": ""}) as root:
            r = ControlMapParser().parse(DirVfs(root))
        self.assertEqual(r.warnings, [])
        self.assertGreater(len(r.binds), 150)

    def test_vanilla_check_flags_a_mod_on_a_vanilla_key(self):
        from .helpers import bind

        with TempTree({"mods/A/x.txt": ""}) as root:
            vanilla = ControlMapParser().parse(DirVfs(root)).binds
        mod_bind = bind(10_000, code=0x24, mod="Photo Mode")  # J
        binds = [dataclasses.replace(b, id=i) for i, b in enumerate(vanilla, 1)]
        found = conflicts.find(binds + [mod_bind])
        hit = [f for f in found if f.severity is Severity.CONFLICT and 10_000 in f.bind_ids]
        self.assertEqual(len(hit), 1)
        self.assertIn("Vanilla", hit[0].summary)

    def test_no_source_warns(self):
        with TempTree({"mods/A/x.txt": ""}) as root:
            r = ControlMapParser(bundled_path="/nonexistent").parse(DirVfs(root))
        self.assertEqual(r.binds, [])
        self.assertEqual(len(r.warnings), 1)

    def test_bad_value_warns(self):
        with TempTree(
            {f"mods/A/{CM}": "// Main Gameplay\nX\tzz\t0xff\t0xff\t0\t0\t0\t0\n"}
        ) as root:
            r = ControlMapParser(bundled_path="/nonexistent").parse(DirVfs(root))
        self.assertEqual(r.binds, [])
        self.assertIn("not a number", r.warnings[0])


if __name__ == "__main__":
    unittest.main()
