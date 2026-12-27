import json
import unittest

from keybind_manager.model import BindStatus, KeyChord, SetIn
from keybind_manager.parsers.mcm_hotkeys import PARSER
from keybind_manager.vfs import DirVfs

from .helpers import TempTree

USER = """{
    "version": 1,
    "keybinds": [
        {
            "keycode": 42,
            "modName": "MyMod",
            "id": "toggle"
        },
        {
            "keycode": -1,
            "modName": "mymod",
            "id": "cleared"
        },
        {
            "keycode": 20,
            "modName": "Gone",
            "id": "x"
        }
    ]
}"""


def defs(*ids):
    return json.dumps({"modName": "MyMod", "keybinds": [{"id": i, "desc": f"Do {i}"} for i in ids]})


class TestHotkeys(unittest.TestCase):
    def parse(self, files):
        with TempTree(files) as root:
            return PARSER.parse(DirVfs(root))

    def test_join_definitions_to_user_file(self):
        r = self.parse(
            {
                "mods/My Mod/MCM/Config/MyMod/keybinds.json": defs("toggle", "cleared", "never"),
                "overwrite/MCM/Settings/keybinds.json": USER,
            }
        )
        binds = {b.action: b for b in r.binds}
        toggle = binds["Do toggle"]
        self.assertEqual(toggle.chord, KeyChord(42))
        self.assertEqual(toggle.status, BindStatus.SET_IN_GAME)
        self.assertEqual(toggle.mod, "My Mod")
        self.assertEqual(toggle.source.set_in, SetIn.OVERWRITE)
        self.assertEqual((toggle.source.line, toggle.source.column), (5, 24))  # "keycode" value
        self.assertFalse(toggle.can_store_modifier)
        self.assertEqual(binds["Do cleared"].status, BindStatus.UNBOUND)
        never = binds["Do never"]
        self.assertEqual(never.status, BindStatus.NO_KEY)
        self.assertIsNone(never.chord)
        self.assertEqual(never.source.set_in, SetIn.MOD_DEFAULT)
        self.assertEqual(never.source.line, 1)
        self.assertIn("'Gone'", r.warnings[0])

    def test_keymap_without_source_is_a_hotkey(self):
        cfg = json.dumps(
            {"pages": [{"content": [{"id": "toggle", "text": "Toggle it", "type": "keymap"}]}]}
        )
        r = self.parse(
            {
                "mods/M/MCM/Config/MyMod/config.json": cfg,
                "overwrite/MCM/Settings/keybinds.json": USER,
            }
        )
        self.assertEqual([(b.action, b.chord) for b in r.binds], [("Toggle it", KeyChord(42))])

    def test_ini_backed_keymap_is_not_duplicated(self):
        cfg = json.dumps(
            {
                "pages": [
                    {
                        "content": [
                            {
                                "id": "iKey:Main",
                                "text": "Key",
                                "type": "keymap",
                                "valueOptions": {"sourceType": "ModSettingInt"},
                            }
                        ]
                    }
                ]
            }
        )
        r = self.parse(
            {
                "mods/M/MCM/Config/MyMod/config.json": cfg,
                "mods/M/MCM/Config/MyMod/keybinds.json": defs("iKey:Main"),
            }
        )
        self.assertEqual(r.binds, [])

    def test_no_user_file(self):
        r = self.parse({"mods/M/MCM/Config/MyMod/keybinds.json": defs("a")})
        self.assertEqual([b.status for b in r.binds], [BindStatus.NO_KEY])


if __name__ == "__main__":
    unittest.main()
