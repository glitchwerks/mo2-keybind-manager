"""Selected-save scans use generic Papyrus extraction without a native companion."""

import json
import struct
import unittest
from pathlib import Path

from keybind_manager import view
from keybind_manager.model import BindStatus, KeyChord, SetIn
from keybind_manager.scanner import scan, to_json
from keybind_manager.snapshot import capture
from keybind_manager.vfs import DirVfs
from tests.helpers import TempTree
from tests.test_bsa_scripts import archive
from tests.test_global_keymaps import _block, _row
from tests.test_papyrus_members import FORM, OTHER_FORM, papyrus_save
from tests.test_pex import PexFixture, sample_file
from tests.test_pex_keymaps import KeymapFixture
from tests.test_save_keys import save_bytes


def complete_ess(save, globals_data=None):
    """Wrap synthetic Papyrus state and form IDs in an uncompressed ESS fixture."""
    original = save_bytes(33, compression=0, light=False)
    body = 13 + 4 + struct.unpack_from("<I", original, 13)[0] + 4
    locations = body + 5 + struct.unpack_from("<I", original, body + 1)[0]
    start = locations + 100
    table1 = (
        struct.pack("<II", 3, len(globals_data)) + globals_data if globals_data is not None else b""
    )
    table3 = struct.pack("<II", 1001, len(save.papyrus)) + save.papyrus.tobytes()
    third = start + len(table1)
    end = third + len(table3)
    forms = struct.pack("<I", len(save.forms) // 4) + save.forms.tobytes() + struct.pack("<I", 0)
    return (
        original[:locations]
        + struct.pack(
            "<10I60x",
            end,
            end + len(forms),
            start,
            third,
            third,
            third,
            int(globals_data is not None),
            0,
            0,
            0,
        )
        + table1
        + table3
        + forms
    )


def sample_state(code):
    return papyrus_save(
        [("Sample", "", [("::SomeKey_var", "Int")])],
        [(1, "Sample", 1)],
        [(1, [(3, code)])],
        forms=(FORM,),
    )


class TestGenericSaveScanner(unittest.TestCase):
    def _scan(self, files, *, archives=(), save=True):
        with TempTree(files) as root:
            path = Path(root, "saves/Generic.ess")
            vfs = capture(DirVfs(root, archives=archives), include_save_sources=save)
            result = scan(vfs, save_path=str(path) if save else "", profile="Fixture")
            self.assertFalse(vfs.misses)
            self.assertNotIn(root, str(to_json(result)))
            if save:
                self.assertEqual(path.read_bytes(), files["saves/Generic.ess"])
            return result

    def test_selected_save_value_clear_and_unknown_and_no_save(self):
        for code in (33, -1, 888):
            with self.subTest(code=code):
                files = {
                    "mods/Plain/Scripts/Sample.pex": sample_file(),
                    "saves/Generic.ess": complete_ess(sample_state(code)),
                }
                without = self._scan(files, save=False)
                self.assertFalse(any(b.source.kind == "Papyrus keymap" for b in without.binds))
                scanned = self._scan(files)
                rows = [b for b in scanned.binds if b.mod == "Plain"]
                limits = [c for c in scanned.cant_read if c.mod == "Plain"]
                self.assertEqual(len(limits), 1)
                if code == 888:
                    self.assertFalse(rows)
                    self.assertFalse(limits[0].partial)
                    continue
                (binding,) = rows
                self.assertEqual(binding.action, "Toggle")
                self.assertEqual(binding.source.origin, "Fixture")
                self.assertEqual(binding.source.raw_value, str(code))
                self.assertFalse(binding.source.can_open)
                self.assertEqual(binding.layers[0].set_in, SetIn.SCRIPT_DECLARATION)
                self.assertFalse(binding.layers[0].can_open)
                self.assertTrue(limits[0].partial)
                self.assertIn("partially read", view.footer_text(scanned))
                if code == 33:
                    self.assertEqual(binding.chord, KeyChord(33))
                    self.assertEqual(binding.status, BindStatus.SET_IN_GAME)
                    self.assertIn(binding.id, scanned.by_bind)
                else:
                    self.assertEqual(binding.status, BindStatus.UNBOUND)
                    self.assertIsNone(binding.chord)
                    self.assertNotIn(binding.id, scanned.by_bind)

    def test_named_saved_global_is_resolved_in_production_scan(self):
        f = KeymapFixture()
        get = f.call(23, [f.ident("GetValueInt"), f.ident("source"), f.ident("temp")], [])
        func = f.function(
            "OnPageReset", [get, f.keymap(f.ident("temp"))], locals_=[("temp", "Int")]
        )
        pex = f.file(
            [f.object([("", [func])], fields=[f.field("source", "GlobalVariable", b"\x00")])]
        )
        saved = papyrus_save(
            [("Sample", "", [("source", "GlobalVariable")]), ("GlobalVariable", "", [])],
            [(1, "Sample", 1), (2, "GlobalVariable", 2)],
            [(1, [(1, ("GlobalVariable", 2))]), (2, [])],
            forms=(FORM, OTHER_FORM),
        )
        result = self._scan(
            {
                "mods/Plain/Scripts/Sample.pex": pex,
                "saves/Generic.ess": complete_ess(saved, _block(_row(2, 38.0))),
            }
        )
        (binding,) = [b for b in result.binds if b.mod == "Plain"]
        self.assertEqual(binding.chord, KeyChord(38))
        self.assertIn("ess_global", binding.layers[-1].raw_value)

    def test_helper_saved_global_and_partial_limit(self):
        controls = [
            {
                "type": "keymap",
                "id": "toggle",
                "text": "Toggle",
                "valueOptions": {
                    "sourceType": "GlobalValue",
                    "sourceForm": "OBody.esp|D6A",
                    "defaultValue": 33,
                },
            },
            {
                "type": "keymap",
                "id": "other",
                "text": "Other",
                "valueOptions": {
                    "sourceType": "GlobalValue",
                    "sourceForm": "OBody.esp|D6B",
                },
            },
        ]
        files = {
            "mods/Helper/MCM/Config/Fixture/config.json": json.dumps(
                {"modName": "Fixture", "content": controls}
            ),
            "saves/Generic.ess": complete_ess(sample_state(33), _block(_row(1, 38.0))),
        }
        without = self._scan(files, save=False)
        self.assertFalse(any(b.mod == "Helper" for b in without.binds))
        result = self._scan(files)
        (binding,) = [b for b in result.binds if b.mod == "Helper"]
        self.assertEqual(binding.source.kind, "MCM saved keymap")
        self.assertEqual(binding.chord, KeyChord(38))
        self.assertEqual(binding.layers[0].raw_value, "33")
        (limit,) = [c for c in result.cant_read if c.mod == "Helper"]
        self.assertTrue(limit.partial)
        self.assertIn("1 MCM Helper", limit.reason)
        controls.pop()
        files["mods/Helper/MCM/Config/Fixture/config.json"] = json.dumps({"content": controls})
        result = self._scan(files)
        self.assertFalse(any(c.mod == "Helper" for c in result.cant_read))

    def test_archive_property_metadata_is_used_only_for_a_unique_member(self):
        target = PexFixture()
        controller = target.file(
            [
                target.object(
                    [],
                    name="Controller",
                    parent="Quest",
                    fields=[target.field("::Key_var", "Int", target.integer(-1))],
                    properties=[target.property("Key", "Int", "::Key_var")],
                )
            ]
        )
        f = KeymapFixture()
        get = b"\x1c" + f.ident("Key") + f.ident("controller") + f.ident("temp")
        func = f.function(
            "OnPageReset", [get, f.keymap(f.ident("temp"))], locals_=[("temp", "Int")]
        )
        pex = f.file(
            [f.object([("", [func])], fields=[f.field("controller", "Controller", b"\x00")])]
        )
        saved = papyrus_save(
            [
                ("Sample", "", [("controller", "Controller")]),
                ("Controller", "", [("::Key_var", "Int")]),
            ],
            [(1, "Sample", 1), (2, "Controller", 2)],
            [(1, [(1, ("Controller", 2))]), (2, [(3, 87)])],
        )
        bsa = archive([(b"Scripts", [(b"Controller.pex", controller, 0)])])
        files = {
            "mods/Plain/Scripts/Sample.pex": pex,
            "mods/Metadata/controller.bsa": bsa,
            "saves/Generic.ess": complete_ess(saved),
        }
        result = self._scan(files, archives=("controller.bsa",))
        (binding,) = [b for b in result.binds if b.mod == "Plain"]
        self.assertEqual(binding.chord, KeyChord(87))
        self.assertIn("controller.bsa", {layer.vfs_path.lower() for layer in binding.layers})
        files["mods/Other/duplicate.bsa"] = bsa
        ambiguous = self._scan(files, archives=("controller.bsa", "duplicate.bsa"))
        self.assertFalse(any(b.mod == "Plain" for b in ambiguous.binds))

    def test_same_label_state_tokens_are_distinct_controls(self):
        f = PexFixture()
        instructions = [
            f.call(
                23,
                [f.ident("AddKeyMapOptionST"), f.ident("self"), f.ident("dst")],
                [f.text(token), f.text("Hotkey"), f.ident(member), f.integer(0)],
            )
            for token, member in (("FIRST", "KeyA"), ("SECOND", "KeyB"))
        ]
        pex = f.file(
            [
                f.object(
                    [("", [f.function("OnPageReset", instructions)])],
                    fields=[f.field(member, "Int", f.integer(-1)) for member in ("KeyA", "KeyB")],
                )
            ]
        )
        saved = papyrus_save(
            [("Sample", "", [("KeyA", "Int"), ("KeyB", "Int")])],
            [(1, "Sample", 1)],
            [(1, [(3, 87), (3, 87)])],
            forms=(FORM,),
        )
        result = self._scan(
            {"mods/Plain/Scripts/Sample.pex": pex, "saves/Generic.ess": complete_ess(saved)}
        )
        rows = [b for b in result.binds if b.mod == "Plain"]
        self.assertEqual({b.action for b in rows}, {"Hotkey (FIRST)", "Hotkey (SECOND)"})
        self.assertEqual(len({b.stable_key for b in rows}), 2)
        self.assertTrue(all(b.counts for b in rows))
