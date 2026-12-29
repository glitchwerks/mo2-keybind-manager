"""Production recovery requires an exact named declaration and current value."""

import unittest
from dataclasses import asdict
from pathlib import Path

from keybind_manager.parsers.jsonutil_keymaps import JsonUtilKeymap
from keybind_manager.parsers.papyrus_values import recover_named_keymaps
from keybind_manager.vfs import FileCopy

from .helpers import TempTree
from .test_papyrus_members import FORM, OTHER_FORM, papyrus_save


class Vfs:
    def __init__(self, files=None):
        self.files = files or {}

    def data_file(self, path):
        return self.files.get(path, [])


def site(member="ActionKey", *, offset=0x10, label="Toggle", token="ToggleState", **overrides):
    row = {
        "kind": "keymap",
        "method": "AddKeyMapOptionST" if token else "AddKeyMapOption",
        "callee_class": "SKI_ConfigBase",
        "owner": "Owner",
        "winning_provider": "Patch",
        "filename": "Menu.pex",
        "script": "Menu",
        "function": "OnPageReset",
        "state": "",
        "instruction_offset": offset,
        "state_token": token,
        "label": label,
        "key_expression": {
            "kind": "member",
            "type": "int",
            "declaring_script": "Menu",
            "member": member,
        },
    }
    row.update(overrides)
    return row


def report(*sites, jsonutil_sites=()):
    return {"schema": 1, "sites": list(sites), "jsonutil_sites": jsonutil_sites}


class TestPapyrusValues(unittest.TestCase):
    def test_named_declarations_only_with_exact_members_and_explicit_clear(self):
        save = papyrus_save(
            [("Menu", "", [("ActionKey", "Int"), ("ClearKey", "Int"), ("Unknown", "Int")])],
            [(1, "Menu", 1)],
            [(1, [(3, 38), (3, -1), (3, 888)])],
        )
        input_ = report(
            site(),
            site("ClearKey", offset=20, label="Clear", token="ClearState"),
            site("Unknown", offset=30, label="Mystery", token="OtherState"),
            site(kind="registration", method="RegisterForKey", callee_class="Form"),
            site(kind="keymap_update", method="SetKeyMapOptionValueST"),
            site(key_expression={"kind": "literal", "type": "int", "value": 42}, token="Default"),
            site(label=None, token="Unnamed"),
            site(owner=None),
            site(filename="DifferentScript.pex", token="MismatchedScript"),
        )
        result = recover_named_keymaps(Vfs(), input_, save)
        self.assertEqual({b.label: b.code for b in result.binds}, {"Toggle": 38, "Clear": -1})
        bind = next(b for b in result.binds if b.label == "Toggle")
        self.assertEqual((bind.owner, bind.winning_provider), ("Owner", "Patch"))
        self.assertEqual(
            bind.locator, ("ess_member", f"{FORM:08X}", f"{FORM:08X}", "menu", "actionkey", "")
        )
        self.assertEqual(bind.identity, "papyrus:menu:state:togglestate")
        self.assertTrue(any("unknown_value" in reason for reason in result.unresolved["Owner"]))

    def test_duplicate_tokens_and_labels_are_not_arbitrarily_selected(self):
        save = papyrus_save(
            [("Menu", "", [("ActionKey", "Int"), ("Another", "Int")])],
            [(1, "Menu", 1)],
            [(1, [(3, 38), (3, 44)])],
        )
        duplicate_token = report(site(), site("Another", offset=20))
        self.assertEqual(recover_named_keymaps(Vfs(), duplicate_token, save).binds, ())
        duplicate_label = report(site(token=None), site("Another", offset=20, token=None))
        self.assertEqual(recover_named_keymaps(Vfs(), duplicate_label, save).binds, ())
        repeated = report(site(), site(offset=20))
        self.assertEqual(len(recover_named_keymaps(Vfs(), repeated, save).binds), 1)

    def test_invalid_declaration_blocks_repeated_state_token(self):
        save = papyrus_save(
            [("Menu", "", [("ActionKey", "Int"), ("Another", "Int")])],
            [(1, "Menu", 1)],
            [(1, [(3, 38), (3, 44)])],
        )
        for invalid in (
            site("Another", offset=20, label=None, token="togglestate"),
            site("Another", offset=20, filename="DifferentScript.pex"),
        ):
            with self.subTest(invalid=invalid):
                result = recover_named_keymaps(
                    Vfs(), report(site(), invalid, site("Another", offset=30, token="Other")), save
                )
                self.assertEqual([bind.state_token for bind in result.binds], ["Other"])
                self.assertTrue(any("ambiguous" in reason for reason in result.unresolved["Owner"]))

    def test_state_tokens_disambiguate_repeated_labels_and_locator_forms(self):
        save = papyrus_save(
            [
                ("Menu", "", [("Ref", "Reference"), ("ActionKey", "Int")]),
                ("Reference", "", [("Key", "Int")]),
            ],
            [(1, "Menu", 1), (2, "Reference", 2)],
            [(1, [(1, ("Reference", 2)), (3, 38)]), (2, [(3, 38)])],
        )
        expression = {
            "kind": "reference_member",
            "type": "int",
            "declaring_script": "Reference",
            "member": "Key",
            "receiver_script": "Reference",
            "receiver_declaring_script": "Menu",
            "receiver_member": "Ref",
        }
        result = recover_named_keymaps(
            Vfs(), report(site(), site(offset=20, token="Second", key_expression=expression)), save
        )
        self.assertEqual(len(result.binds), 2)
        self.assertEqual(len({b.identity for b in result.binds}), 2)
        second = next(b for b in result.binds if b.state_token == "Second")
        self.assertEqual(second.locator[1:3], (f"{FORM:08X}", f"{OTHER_FORM:08X}"))

    def test_global_and_json_values_require_unique_static_declaration(self):
        save = papyrus_save(
            [
                ("Menu", "", [("Global", "GlobalVariable"), ("Path", "String")]),
                ("GlobalVariable", "", []),
            ],
            [(1, "Menu", 1), (2, "GlobalVariable", 2)],
            [(1, [(1, ("GlobalVariable", 2)), (2, "../../../Keys.json")]), (2, [])],
        )
        save.globals = {OTHER_FORM: 42.0}
        expression = {
            "kind": "global_member",
            "type": "int",
            "declaring_script": "Menu",
            "member": "Global",
        }
        global_ = site(key_expression=expression)
        json_ = site(
            offset=20,
            label="Other",
            token="JSONState",
            key_expression={"kind": "unknown", "reason": "opaque"},
        )
        proof = {
            **asdict(
                JsonUtilKeymap(
                    "Menu", "OnPageReset", "", 20, "Other", "JSONState", None, "Path", "HotKey", -1
                )
            ),
            "script_filename": "Menu.pex",
            "winning_provider": "Patch",
            "owner": "Owner",
        }
        with TempTree({"Keys.json": b'{"int":{"hotkey":56}}'}) as root:
            copy = FileCopy(str(Path(root, "Keys.json")), "JSON Owner")
            result = recover_named_keymaps(
                Vfs({"Keys.json": [copy]}), report(global_, json_, jsonutil_sites=[proof]), save
            )
        self.assertEqual({b.label: b.code for b in result.binds}, {"Toggle": 42, "Other": 56})
        json_bind = next(b for b in result.binds if b.label == "Other")
        self.assertEqual((json_bind.data_file, json_bind.data_setting), (copy, "int/hotkey"))
        global_bind = next(b for b in result.binds if b.label == "Toggle")
        self.assertEqual(
            global_bind.locator[:4],
            ("ess_global", f"{FORM:08X}", f"{FORM:08X}", f"{OTHER_FORM:08X}"),
        )

    def test_json_literal_and_missing_member_with_no_static_attachment_do_not_recover(self):
        save = papyrus_save([("Menu", "", [("ActionKey", "Int")])], [], [])
        json_ = site(key_expression={"kind": "unknown"})
        proof = {
            **asdict(
                JsonUtilKeymap(
                    "Menu",
                    "OnPageReset",
                    "",
                    0x10,
                    "Toggle",
                    "ToggleState",
                    "../../../Keys.json",
                    None,
                    "Key",
                    -1,
                )
            ),
            "script_filename": "Menu.pex",
            "winning_provider": "Patch",
            "owner": "Owner",
        }
        with TempTree({"Keys.json": b'{"int":{"key":38}}'}) as root:
            copy = FileCopy(str(Path(root, "Keys.json")), "JSON Owner")
            result = recover_named_keymaps(
                Vfs({"Keys.json": [copy]}), report(json_, jsonutil_sites=[proof]), save
            )
        self.assertEqual(result.binds, ())
        self.assertTrue(
            any("no_unambiguous_static_form" in reason for reason in result.unresolved["Owner"])
        )
