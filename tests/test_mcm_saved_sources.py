"""Typed MCM Helper keymaps retain source identity and do not become hotkey rows."""

import json
import unittest

from keybind_manager.model import ParseResult
from keybind_manager.parsers.mcm_common import SRC_SAVE, SavedValueSource, load_mcm_mods
from keybind_manager.parsers.mcm_hotkeys import PARSER as HOTKEYS
from keybind_manager.parsers.mcm_keymaps import PARSER as KEYMAPS
from keybind_manager.vfs import DirVfs

from .helpers import TempTree


class TestSavedSourceDeclarations(unittest.TestCase):
    def test_typed_properties_and_global_keep_locator_even_without_id(self):
        controls = [
            {
                "type": "keymap",
                "text": "Dodge",
                "valueOptions": {
                    "sourceType": "PropertyValueInt",
                    "sourceForm": "Example.esp|123",
                    "scriptName": "ExampleScript",
                    "propertyName": "DodgeKey",
                    "defaultValue": 34,
                },
            },
            {
                "id": "Shared",
                "type": "keymap",
                "text": "Global",
                "valueOptions": {
                    "sourceType": "GlobalValue",
                    "sourceForm": "Example.esp|456",
                    "defaultValue": 35.0,
                },
            },
            {
                "type": "keymap",
                "text": "Implicit attachment",
                "valueOptions": {
                    "sourceType": "PropertyValueInt",
                    "propertyName": "OtherKey",
                    "defaultValue": -1,
                },
            },
        ]
        files = {
            "mods/M/MCM/Config/M/config.json": json.dumps({"pages": [{"content": controls}]}),
        }
        with TempTree(files) as root:
            vfs = DirVfs(root)
            result = ParseResult()
            rows = load_mcm_mods(vfs, result)[0].keymaps
            keymaps = KEYMAPS.parse(vfs)
            hotkeys = HOTKEYS.parse(vfs)
        self.assertFalse(result.warnings)
        self.assertEqual(len(rows), 3)
        self.assertEqual([row.source for row in rows], [SRC_SAVE] * 3)
        self.assertEqual(
            rows[0].saved_source,
            SavedValueSource(
                "PropertyValueInt",
                "Example.esp|123",
                "ExampleScript",
                "DodgeKey",
                34,
                ("pages", 0, "content", 0),
            ),
        )
        self.assertEqual(rows[1].saved_source.source_form, "Example.esp|456")
        self.assertEqual(rows[1].saved_source.reset_value, 35.0)
        self.assertIsNone(rows[2].saved_source.source_form)
        self.assertIsNone(rows[2].saved_source.script_name)
        self.assertEqual(rows[2].saved_source.reset_value, -1)
        self.assertEqual(rows[0].id, "")
        self.assertIsNotNone(rows[0].line)
        self.assertFalse(keymaps.binds)
        self.assertFalse(hotkeys.binds)
        self.assertIn("3 MCM keymap(s)", keymaps.cant_read[0].reason)

    def test_invalid_locator_and_reset_not_inferred(self):
        data = {
            "content": [
                {
                    "id": "K",
                    "type": "keymap",
                    "valueOptions": {
                        "sourceType": "PropertyValueInt",
                        "sourceForm": 32,
                        "scriptName": [],
                        "propertyName": "",
                        "defaultValue": True,
                    },
                }
            ]
        }
        with TempTree({"mods/M/MCM/Config/M/config.json": json.dumps(data)}) as root:
            row = load_mcm_mods(DirVfs(root), ParseResult())[0].keymaps[0]
        self.assertEqual(row.source, SRC_SAVE)
        self.assertIsNone(row.saved_source.source_form)
        self.assertIsNone(row.saved_source.script_name)
        self.assertIsNone(row.saved_source.property_name)
        self.assertIsNone(row.saved_source.reset_value)
        self.assertEqual(
            row.saved_source.invalid_locator_fields,
            ("sourceForm", "scriptName", "propertyName"),
        )


if __name__ == "__main__":
    unittest.main()
