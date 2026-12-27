import json
import unittest

from keybind_manager.model import BindStatus, KeyChord, SetIn
from keybind_manager.parsers.mcm_keymaps import PARSER
from keybind_manager.vfs import DirVfs

from .helpers import TempTree


def config(*controls):
    return json.dumps(
        {
            "pages": [
                {
                    "content": [
                        {
                            "id": cid,
                            "text": cid.split(":")[0],
                            "type": "keymap",
                            "valueOptions": {"sourceType": src},
                        }
                        for cid, src in controls
                    ]
                }
            ]
        }
    )


def by_action(result):
    return {b.action: b for b in result.binds}


class TestUserOverDefault(unittest.TestCase):
    def test_user_value_replaces_default(self):
        files = {
            "mods/OCPA Mod/MCM/Config/OCPA/config.json": config(
                ("iKeycode:General", "ModSettingInt")
            ),
            "mods/OCPA Mod/MCM/Config/OCPA/settings.ini": "[General]\niKeycode=257\n",
            "overwrite/MCM/Settings/OCPA.ini": "[General]\n\niKeycode = 34\n",
        }
        with TempTree(files) as root:
            result = PARSER.parse(DirVfs(root))
        self.assertEqual(len(result.binds), 1)  # one bind, not default + user
        b = result.binds[0]
        self.assertEqual(b.chord, KeyChord(34))
        self.assertEqual(b.status, BindStatus.SET_IN_GAME)
        self.assertEqual(b.mod, "OCPA Mod")
        self.assertEqual(
            (b.source.set_in, b.source.line, b.source.column), (SetIn.OVERWRITE, 3, 12)
        )
        self.assertEqual(b.source.setting, "iKeycode:General")
        self.assertEqual([layer.raw_value for layer in b.layers], ["257"])
        self.assertEqual(b.layers[0].set_in, SetIn.MOD_DEFAULT)

    def test_default_only_and_unbound_and_missing(self):
        files = {
            "mods/M/MCM/Config/M/config.json": config(
                ("uA:Keys", "ModSettingInt"),
                ("uB:Keys", "ModSettingInt"),
                ("uC:Keys", "ModSettingInt"),
            ),
            "mods/M/MCM/Config/M/settings.ini": "[Keys]\nuA=258\nuB=-1\n",
        }
        with TempTree(files) as root:
            binds = by_action(PARSER.parse(DirVfs(root)))
        self.assertEqual(binds["uA"].status, BindStatus.DEFAULT)
        self.assertEqual(binds["uA"].chord, KeyChord(258))
        self.assertEqual(binds["uB"].status, BindStatus.UNBOUND)
        self.assertIsNone(binds["uB"].chord)
        self.assertEqual(binds["uC"].status, BindStatus.NO_KEY)
        self.assertTrue(binds["uC"].source.real_path.endswith("config.json"))

    def test_patch_override_keeps_owner(self):
        files = {
            "mods/Orig/MCM/Config/M/config.json": config(("iK:S", "ModSettingInt")),
            "mods/Orig/MCM/Config/M/settings.ini": "[S]\niK=10\n",
            "mods/Patch/MCM/Config/M/settings.ini": "[S]\niK=11\n",
        }
        with TempTree(files) as root:
            b = PARSER.parse(DirVfs(root, priority=["Orig", "Patch"])).binds[0]
        self.assertEqual(b.mod, "Orig")
        self.assertEqual(b.source.origin, "Patch")
        self.assertEqual(b.chord, KeyChord(11))
        self.assertEqual([(layer.origin, layer.raw_value) for layer in b.layers], [("Orig", "10")])

    def test_losing_user_copy_never_wins(self):
        # Overwrite's user INI shadows the mod-provided one, even without the key.
        files = {
            "mods/Orig/MCM/Config/M/config.json": config(("iK:S", "ModSettingInt")),
            "mods/Orig/MCM/Config/M/settings.ini": "[S]\niK=34\n",
            "mods/Preset/MCM/Settings/M.ini": "[S]\niK=35\n",
            "overwrite/MCM/Settings/M.ini": "[S]\niOther=1\n",
        }
        with TempTree(files) as root:
            b = PARSER.parse(DirVfs(root)).binds[0]
        self.assertEqual(b.chord, KeyChord(34))
        self.assertEqual(b.status, BindStatus.DEFAULT)
        self.assertEqual(sorted(layer.raw_value for layer in b.layers), ["35"])

    def test_bad_value_warns(self):
        files = {
            "mods/M/MCM/Config/M/config.json": config(("iK:S", "ModSettingInt")),
            "mods/M/MCM/Config/M/settings.ini": "[S]\niK=abc\n",
        }
        with TempTree(files) as root:
            result = PARSER.parse(DirVfs(root))
        self.assertEqual(result.binds, [])
        self.assertIn("line 2 is not an int", result.warnings[0])

    def test_bad_json_warns(self):
        files = {"mods/M/MCM/Config/M/config.json": "{ nope"}
        with TempTree(files) as root:
            result = PARSER.parse(DirVfs(root))
        self.assertEqual(result.binds, [])
        self.assertEqual(len(result.warnings), 1)

    def test_invalid_source_type_skips_only_that_control(self):
        cfg = json.dumps(
            {
                "pages": [
                    {
                        "content": [
                            {
                                "id": "iBad:S",
                                "text": "Bad",
                                "type": "keymap",
                                "valueOptions": {"sourceType": None},
                            },
                            {
                                "id": "iK:S",
                                "text": "Good",
                                "type": "keymap",
                                "valueOptions": {"sourceType": "ModSettingInt"},
                            },
                        ]
                    }
                ]
            }
        )
        files = {
            "mods/M/MCM/Config/M/config.json": cfg,
            "mods/M/MCM/Config/M/settings.ini": "[S]\niK=2\niBad=3\n",
        }
        with TempTree(files) as root:
            r = PARSER.parse(DirVfs(root))
        self.assertEqual([b.action for b in r.binds], ["Good"])
        self.assertIn("invalid sourceType", r.warnings[0])

    def test_save_bound_sources_are_cant_read(self):
        files = {
            "mods/G/MCM/Config/G/config.json": config(
                ("kA", "GlobalValue"), ("kB", "PropertyValue")
            )
        }
        with TempTree(files) as root:
            result = PARSER.parse(DirVfs(root))
        self.assertEqual(result.binds, [])
        self.assertEqual([c.mod for c in result.cant_read], ["G"])


class TestModifierPairing(unittest.TestCase):
    def parse(self, controls, ini):
        files = {
            "mods/M/MCM/Config/M/config.json": config(*[(c, "ModSettingInt") for c in controls]),
            "mods/M/MCM/Config/M/settings.ini": ini,
        }
        with TempTree(files) as root:
            return PARSER.parse(DirVfs(root))

    def test_bare_modifier_pairs_with_only_key_in_section(self):
        r = self.parse(
            ["iKeycode:General", "iModifierKey:General"],
            "[General]\niKeycode=257\niModifierKey=42\n",
        )
        self.assertEqual(len(r.binds), 1)
        self.assertEqual(r.binds[0].chord, KeyChord(257, frozenset({42})))
        self.assertTrue(r.binds[0].can_store_modifier)

    def test_unset_modifier_gives_plain_key(self):
        r = self.parse(
            ["iKeycode:General", "iModifierKey:General"],
            "[General]\niKeycode=257\niModifierKey=-1\n",
        )
        self.assertEqual(r.binds[0].chord, KeyChord(257))

    def test_named_pairs(self):
        r = self.parse(
            [
                "iShowMenuKey:Main",
                "iShowMenuModifier:Main",
                "iJumpKey:Main",
                "iJumpKeyModifier:Main",
            ],
            "[Main]\niShowMenuKey=87\niShowMenuModifier=29\niJumpKey=57\niJumpKeyModifier=56\n",
        )
        chords = {b.action: b.chord for b in r.binds}
        self.assertEqual(
            chords,
            {
                "iShowMenuKey": KeyChord(87, frozenset({29})),
                "iJumpKey": KeyChord(57, frozenset({56})),
            },
        )

    def test_unpaired_modifier_is_kept(self):
        r = self.parse(
            ["iA:Main", "iB:Main", "iModifierKey:Main", "iDodgeModifier:Main"],
            "[Main]\niA=1\niB=2\niModifierKey=42\niDodgeModifier=29\n",
        )
        unpaired = sorted(b.unpaired_modifier for b in r.binds if b.unpaired_modifier)
        self.assertEqual(unpaired, [29, 42])
        self.assertTrue(all(b.chord is None for b in r.binds if b.unpaired_modifier))

    def test_modifier_hotkey_name_is_a_normal_key(self):
        # Tints of a Succubus: iModifierHotkey is its own hotkey, not a modifier.
        r = self.parse(
            ["iAllInOneKey:Main", "iModifierHotkey:Main"],
            "[Main]\niAllInOneKey=34\niModifierHotkey=35\n",
        )
        self.assertEqual(sorted(b.chord.code for b in r.binds), [34, 35])


class TestLabels(unittest.TestCase):
    def test_duplicate_labels_get_their_section(self):
        cfg = json.dumps(
            {
                "pages": [
                    {
                        "content": [
                            {
                                "id": f"iKeycode:{sec}",
                                "text": "Key",
                                "type": "keymap",
                                "valueOptions": {"sourceType": "ModSettingInt"},
                            }
                            for sec in ("General", "DualAttack")
                        ]
                    }
                ]
            }
        )
        files = {
            "mods/M/MCM/Config/M/config.json": cfg,
            "mods/M/MCM/Config/M/settings.ini": "[General]\niKeycode=1\n[DualAttack]\niKeycode=2\n",
        }
        with TempTree(files) as root:
            actions = sorted(b.action for b in PARSER.parse(DirVfs(root)).binds)
        self.assertEqual(actions, ["Key (DualAttack)", "Key (General)"])


class TestTranslations(unittest.TestCase):
    def test_broken_translation_keeps_binds(self):
        files = {
            "mods/M/MCM/Config/M/config.json": config(("iK:S", "ModSettingInt")),
            "mods/M/MCM/Config/M/settings.ini": "[S]\niK=2\n",
            "mods/M/Interface/Translations/M_english.txt": b"\xff\xfeA",
        }
        with TempTree(files) as root:
            r = PARSER.parse(DirVfs(root))
        self.assertEqual([b.chord for b in r.binds], [KeyChord(2)])
        self.assertEqual(len(r.warnings), 1)

    def test_dollar_labels_resolve(self):
        files = {
            "mods/M/MCM/Config/M/config.json": json.dumps(
                {
                    "pages": [
                        {
                            "content": [
                                {
                                    "id": "iK:S",
                                    "text": "$M_Key",
                                    "type": "keymap",
                                    "valueOptions": {"sourceType": "ModSettingInt"},
                                }
                            ]
                        }
                    ]
                }
            ),
            "mods/M/MCM/Config/M/settings.ini": "[S]\niK=2\n",
            "mods/M/Interface/Translations/M_english.txt": "$M_Key\tMy key\r\n".encode("utf-16"),
        }
        with TempTree(files) as root:
            self.assertEqual(PARSER.parse(DirVfs(root)).binds[0].action, "My key")


if __name__ == "__main__":
    unittest.main()
