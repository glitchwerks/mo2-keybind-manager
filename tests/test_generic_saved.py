"""Selected-save scans use generic Papyrus extraction without a native companion."""

import json
import struct
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from keybind_manager import view
from keybind_manager.model import GAMEPLAY, BindStatus, Keybind, KeyChord, SetIn, SourceRef
from keybind_manager.parsers.bsa_scripts import BsaScriptError, read_bsa_script
from keybind_manager.parsers.generic_saved import scan_generic_saved
from keybind_manager.parsers.plugin_defaults import load_rules
from keybind_manager.scanner import _merge_defaults, scan, to_json
from keybind_manager.snapshot import capture
from keybind_manager.vfs import DirVfs
from tests.helpers import TempTree, bind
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


def rule_default(owner):
    rule = load_rules()[0][0]
    return rule, Keybind(
        0,
        owner,
        rule.action,
        GAMEPLAY,
        True,
        KeyChord(33),
        BindStatus.PLUGIN_DEFAULT,
        SourceRef(
            "Quest script",
            rule.plugin,
            "",
            owner,
            SetIn.PLUGIN_DEFAULT,
            None,
            None,
            "33",
            rule.setting,
        ),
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

    def test_saved_array_after_local_alias_mutation_is_not_confirmed(self):
        saved = papyrus_save(
            [("Sample", "", [("keys", "Int[]")])],
            [(1, "Sample", 1)],
            [(1, [(13, 99)])],
            forms=(FORM,),
            arrays=[(99, 3, [(3, 44)])],
        )
        for mutation in (False, True):
            with self.subTest(mutation=mutation):
                f = KeymapFixture()
                code = [
                    f.assign("alias", f.ident("keys")),
                    b"\x20" + f.ident("temp") + f.ident("keys") + f.integer(0),
                ]
                if mutation:
                    code.append(b"\x21" + f.ident("alias") + f.integer(0) + f.integer(44))
                code.append(f.keymap(f.ident("temp")))
                fn = f.function("OnPageReset", code, locals_=[("temp", "Int"), ("alias", "Int[]")])
                pex = f.file([f.object([("", [fn])], fields=[f.field("keys", "Int[]", b"\x00")])])
                result = self._scan(
                    {"mods/Plain/Scripts/Sample.pex": pex, "saves/Generic.ess": complete_ess(saved)}
                )
                rows = [b for b in result.binds if b.mod == "Plain"]
                (limit,) = [c for c in result.cant_read if c.mod == "Plain"]
                if mutation:
                    self.assertFalse(rows)
                    self.assertFalse(limit.partial)
                else:
                    (row,) = rows
                    self.assertEqual(row.chord, KeyChord(44))
                    self.assertTrue(limit.partial)

    def test_saved_array_after_member_alias_mutation_is_not_confirmed(self):
        saved = papyrus_save(
            [("Sample", "", [("keys", "Int[]"), ("alias", "Int[]")])],
            [(1, "Sample", 1)],
            [(1, [(13, 99), (13, 99)])],
            forms=(FORM,),
            arrays=[(99, 3, [(3, 44)])],
        )
        f = KeymapFixture()
        code = [
            f.assign("alias", f.ident("keys")),
            b"\x20" + f.ident("temp") + f.ident("keys") + f.integer(0),
            b"\x21" + f.ident("alias") + f.integer(0) + f.integer(44),
            f.keymap(f.ident("temp")),
        ]
        fn = f.function("OnPageReset", code, locals_=[("temp", "Int")])
        pex = f.file(
            [
                f.object(
                    [("", [fn])],
                    fields=[f.field(name, "Int[]", b"\x00") for name in ("keys", "alias")],
                )
            ]
        )
        result = self._scan(
            {
                "mods/Plain/Scripts/Sample.pex": pex,
                "saves/Generic.ess": complete_ess(saved),
            }
        )
        self.assertFalse(any(b.mod == "Plain" for b in result.binds))
        (limit,) = [c for c in result.cant_read if c.mod == "Plain"]
        self.assertFalse(limit.partial)

    def test_array_search_result_does_not_confirm_earlier_saved_member(self):
        saved = papyrus_save(
            [("Sample", "", [("Key", "Int"), ("values", "Int[]")])],
            [(1, "Sample", 1)],
            [(1, [(3, 44), (13, 99)])],
            forms=(FORM,),
            arrays=[(99, 3, [(3, 17)])],
        )
        for opcode in (0x22, 0x23):
            with self.subTest(opcode=opcode):
                f = KeymapFixture()
                code = [
                    f.assign("temp", f.ident("Key")),
                    bytes([opcode])
                    + f.ident("values")
                    + f.ident("temp")
                    + f.integer(17)
                    + f.integer(0),
                    f.keymap(f.ident("temp")),
                ]
                fn = f.function("OnPageReset", code, locals_=[("temp", "Int")])
                pex = f.file(
                    [
                        f.object(
                            [("", [fn])],
                            fields=[
                                f.field("Key", "Int", f.integer(30)),
                                f.field("values", "Int[]", b"\x00"),
                            ],
                        )
                    ]
                )
                result = self._scan(
                    {"mods/Plain/Scripts/Sample.pex": pex, "saves/Generic.ess": complete_ess(saved)}
                )
                self.assertFalse(any(b.mod == "Plain" for b in result.binds))
                (limit,) = [c for c in result.cant_read if c.mod == "Plain"]
                self.assertFalse(limit.partial)

    def test_custom_setter_may_change_saved_member_after_it_was_copied(self):
        saved = papyrus_save(
            [("Sample", "", [("key", "Int")])], [(1, "Sample", 1)], [(1, [(3, 44)])], forms=(FORM,)
        )
        f = KeymapFixture()
        code = [
            f.assign("temp", f.ident("key")),
            b"\x1d" + f.ident("Change") + f.ident("self") + f.integer(44),
            f.keymap(f.ident("temp")),
        ]
        fn = f.function("OnPageReset", code, locals_=[("temp", "Int")])
        setter = f.setter("Change", [f.assign("key", f.ident("value")), b"\x1a\x00"])
        pex = f.file(
            [
                f.object(
                    [("", [fn])], fields=[f.field("key", "Int", f.integer(30))], properties=[setter]
                )
            ]
        )
        result = self._scan(
            {"mods/Plain/Scripts/Sample.pex": pex, "saves/Generic.ess": complete_ess(saved)}
        )
        self.assertFalse(any(b.mod == "Plain" for b in result.binds))
        (limit,) = [c for c in result.cant_read if c.mod == "Plain"]
        self.assertFalse(limit.partial)

    def test_parsed_helper_may_change_saved_member_after_copy(self):
        saved = papyrus_save(
            [("Sample", "", [("key", "Int")])], [(1, "Sample", 1)], [(1, [(3, 44)])], forms=(FORM,)
        )
        f = KeymapFixture()
        call = f.call(23, [f.ident("ChangeKey"), f.ident("self"), f.ident("dst")], [])
        fn = f.function(
            "OnPageReset",
            [f.assign("temp", f.ident("key")), call, f.keymap(f.ident("temp"))],
            locals_=[("temp", "Int")],
        )
        helper = f.function("ChangeKey", [f.assign("key", f.integer(44)), b"\x1a\x00"])
        pex = f.file(
            [f.object([("", [fn, helper])], fields=[f.field("key", "Int", f.integer(30))])]
        )
        result = self._scan(
            {"mods/Plain/Scripts/Sample.pex": pex, "saves/Generic.ess": complete_ess(saved)}
        )
        self.assertFalse(any(b.mod == "Plain" for b in result.binds))
        (limit,) = [c for c in result.cant_read if c.mod == "Plain"]
        self.assertFalse(limit.partial)

    def test_custom_getter_may_change_saved_member_after_copy(self):
        saved = papyrus_save(
            [("Sample", "", [("key", "Int")])], [(1, "Sample", 1)], [(1, [(3, 44)])], forms=(FORM,)
        )
        f = KeymapFixture()
        code = [
            f.assign("temp", f.ident("key")),
            b"\x1c" + f.ident("Change") + f.ident("self") + f.ident("unused"),
            f.keymap(f.ident("temp")),
        ]
        fn = f.function("OnPageReset", code, locals_=[("temp", "Int"), ("unused", "Int")])
        getter = f.getter("Change", [f.assign("key", f.integer(44)), b"\x1a" + f.integer(0)])
        pex = f.file(
            [
                f.object(
                    [("", [fn])], fields=[f.field("key", "Int", f.integer(30))], properties=[getter]
                )
            ]
        )
        result = self._scan(
            {"mods/Plain/Scripts/Sample.pex": pex, "saves/Generic.ess": complete_ess(saved)}
        )
        self.assertFalse(any(b.mod == "Plain" for b in result.binds))
        (limit,) = [c for c in result.cant_read if c.mod == "Plain"]
        self.assertFalse(limit.partial)

    def test_external_controller_can_change_saved_member_through_stored_reference(self):
        saved = papyrus_save(
            [
                ("Sample", "", [("key", "Int"), ("controller", "Controller")]),
                ("Controller", "", [("menu", "Sample")]),
            ],
            [(1, "Sample", 1), (2, "Controller", 2)],
            [(1, [(3, 44), (1, ("Controller", 2))]), (2, [(1, ("Sample", 1))])],
        )
        f = KeymapFixture()
        fn = f.function(
            "OnPageReset",
            [
                f.assign("temp", f.ident("key")),
                f.call(23, [f.ident("ChangeKey"), f.ident("controller"), f.ident("dst")], []),
                f.keymap(f.ident("temp")),
            ],
            locals_=[("temp", "Int")],
        )
        pex = f.file(
            [
                f.object(
                    [("", [fn])],
                    fields=[
                        f.field("key", "Int", f.integer(30)),
                        f.field("controller", "Controller", b"\x00"),
                    ],
                    properties=[f.property("Key", "Int", "key")],
                )
            ]
        )
        g = KeymapFixture()
        helper = g.function(
            "ChangeKey", [b"\x1d" + g.ident("Key") + g.ident("menu") + g.integer(44), b"\x1a\x00"]
        )
        controller = g.file(
            [
                g.object(
                    [("", [helper])],
                    name="Controller",
                    parent="Quest",
                    fields=[g.field("menu", "Sample", b"\x00")],
                )
            ]
        )
        base = PexFixture()
        framework = base.file([base.object([], name="SKI_ConfigBase", parent="Quest")])
        result = self._scan(
            {
                "mods/Plain/Scripts/Sample.pex": pex,
                "mods/Metadata/Scripts/Controller.pex": controller,
                "mods/Metadata/Scripts/SKI_ConfigBase.pex": framework,
                "saves/Generic.ess": complete_ess(saved),
            }
        )
        self.assertFalse(any(b.mod == "Plain" for b in result.binds))
        (limit,) = [c for c in result.cant_read if c.mod == "Plain"]
        self.assertFalse(limit.partial)

    def test_jsonutil_saved_filename_after_property_change_is_not_confirmed(self):
        member = "::Filename_var"
        api = PexFixture()
        native = api.function(
            "GetIntValue",
            [],
            flags=3,
            return_type="Int",
            params=[("file", "String"), ("key", "String"), ("missing", "Int")],
        )
        api_pex = api.file([api.object([("", [native])], name="JsonUtil")])
        for mutation in (None, "before", "after"):
            with self.subTest(mutation=mutation):
                f = KeymapFixture()
                lookup = f.call(
                    25,
                    [f.ident("JsonUtil"), f.ident("GetIntValue"), f.ident("temp")],
                    [f.ident(member), f.text("My_Key"), f.integer(-1)],
                )
                write = b"\x1d" + f.ident("Filename") + f.ident("self") + f.text("New")
                code = [lookup, f.keymap(f.ident("temp"))]
                if mutation is not None:
                    code.insert(0 if mutation == "before" else len(code), write)
                fn = f.function("OnPageReset", code, locals_=[("temp", "Int")])
                obj = f.object(
                    [("", [fn])],
                    fields=[f.field(member, "String", b"\x00")],
                    properties=[f.property("Filename", "String", member)],
                )
                saved = papyrus_save(
                    [("Sample", "", [(member, "String")])],
                    [(1, "Sample", 1)],
                    [(1, [(2, "New" if mutation == "after" else "Old")])],
                    forms=(FORM,),
                )
                result = self._scan(
                    {
                        "mods/Plain/Scripts/Sample.pex": f.file([obj]),
                        "mods/API/Scripts/JsonUtil.pex": api_pex,
                        "mods/Plain/SKSE/Plugins/StorageUtilData/Old.json": '{"int":{"my_key":30}}',
                        "mods/Plain/SKSE/Plugins/StorageUtilData/New.json": '{"int":{"my_key":44}}',
                        "saves/Generic.ess": complete_ess(saved),
                    }
                )
                rows = [b for b in result.binds if b.mod == "Plain"]
                (limit,) = [c for c in result.cant_read if c.mod == "Plain"]
                if mutation is None:
                    (row,) = rows
                    self.assertEqual(row.chord, KeyChord(30))
                    self.assertTrue(limit.partial)
                else:
                    self.assertFalse(rows)
                    self.assertFalse(limit.partial)

    def test_archive_only_plain_mcm_is_discovered_with_selected_save(self):
        bsa = archive([(b"Scripts", [(b"Sample.pex", sample_file(), 0)])])
        for code in (33, 888):
            with self.subTest(code=code):
                files = {
                    "mods/Archived/only.bsa": bsa,
                    "saves/Generic.ess": complete_ess(sample_state(code)),
                }
                without = self._scan(files, archives=("only.bsa",), save=False)
                self.assertFalse(any(b.mod == "Archived" for b in without.binds))
                result = self._scan(files, archives=("only.bsa",))
                rows = [b for b in result.binds if b.mod == "Archived"]
                limits = [c for c in result.cant_read if c.mod == "Archived"]
                self.assertEqual(len(limits), 1)
                (limit,) = limits
                if code == 33:
                    (binding,) = rows
                    self.assertEqual(binding.chord, KeyChord(33))
                    self.assertIn("only.bsa", binding.layers[0].vfs_path.lower())
                    self.assertTrue(limit.partial)
                else:
                    self.assertFalse(rows)
                    self.assertFalse(limit.partial)

    def test_replaced_archive_uses_winning_payload_and_lowest_declaring_owner(self):
        f = KeymapFixture()
        patched = f.file(
            [
                f.object(
                    [
                        (
                            "",
                            [
                                f.function(
                                    "OnPageReset",
                                    [f.keymap(f.ident("::SomeKey_var"), label="Patched")],
                                )
                            ],
                        )
                    ],
                    fields=[f.field("::SomeKey_var", "Int", f.integer(-1))],
                )
            ]
        )
        files = {
            "mods/Original/only.bsa": archive([(b"Scripts", [(b"Sample.pex", sample_file(), 0)])]),
            "mods/Patch/only.bsa": archive([(b"Scripts", [(b"Sample.pex", patched, 0)])]),
            "saves/Generic.ess": complete_ess(sample_state(33)),
        }
        result = self._scan(files, archives=("only.bsa",))
        rows = [b for b in result.binds if b.mod in ("Original", "Patch")]
        self.assertEqual(
            [(b.mod, b.action, b.chord) for b in rows], [("Original", "Patched", KeyChord(33))]
        )
        self.assertEqual(rows[0].layers[0].origin, "Patch")
        self.assertTrue(any(c.mod == "Original" and c.partial for c in result.cant_read))

    def test_unreadable_lower_archive_does_not_claim_winning_provider_as_owner(self):
        files = {
            "mods/Original/only.bsa": b"invalid",
            "mods/Patch/only.bsa": archive([(b"Scripts", [(b"Sample.pex", sample_file(), 0)])]),
            "saves/Generic.ess": complete_ess(sample_state(33)),
        }
        result = self._scan(files, archives=("only.bsa",))
        self.assertFalse(any(b.mod in ("Original", "Patch") for b in result.binds))
        self.assertTrue(any("archive origin inventory incomplete" in w for w in result.warnings))

    def test_replaced_archive_never_falls_back_to_member_missing_from_winner(self):
        files = {
            "mods/Original/only.bsa": archive([(b"Scripts", [(b"Sample.pex", sample_file(), 0)])]),
            "mods/Patch/only.bsa": archive([(b"Scripts", [(b"Other.pex", sample_file(), 0)])]),
            "saves/Generic.ess": complete_ess(sample_state(33)),
        }
        result = self._scan(files, archives=("only.bsa",))
        self.assertFalse(any(b.mod in ("Original", "Patch") for b in result.binds))

    def test_mixed_loose_archive_origins_cannot_assign_overriding_mod(self):
        original = archive([(b"Scripts", [(b"Sample.pex", sample_file(), 0)])])
        omitted = archive([(b"Scripts", [(b"Other.pex", sample_file(), 0)])])
        files = {
            "mods/Original/only.bsa": original,
            "mods/Patch/Scripts/Sample.pex": sample_file(),
            "saves/Generic.ess": complete_ess(sample_state(33)),
        }
        for replacement in (None, original, omitted):
            with self.subTest(replaced=replacement is not None, omitted=replacement is omitted):
                variant = dict(files)
                if replacement is not None:
                    variant["mods/Patch/only.bsa"] = replacement
                result = self._scan(variant, archives=("only.bsa",))
                self.assertFalse(any(b.mod in ("Original", "Patch") for b in result.binds))
                self.assertTrue(any(c.mod == "Patch" and not c.partial for c in result.cant_read))
                self.assertTrue(any("mixed loose/archive" in w for w in result.warnings))

    def test_indirect_plain_mcm_child_is_recovered_via_winning_parent(self):
        child, base, saved = self._indirect_menu()
        incomplete = papyrus_save(
            [("Sample", "", [("Key", "Int")])], [(1, "Sample", 1)], [(1, [(3, 33)])], forms=(FORM,)
        )
        for archived, state in (
            (False, saved),
            (True, saved),
            (False, incomplete),
            (True, incomplete),
        ):
            with self.subTest(archived=archived, full_hierarchy=state is saved):
                files = {
                    "mods/Child/Scripts/Sample.pex": child,
                    "saves/Generic.ess": complete_ess(state),
                }
                if archived:
                    files["mods/Library/base.bsa"] = archive(
                        [(b"Scripts", [(b"CustomBase.pex", base, 0)])]
                    )
                    archives = ("base.bsa",)
                else:
                    files["mods/Library/Scripts/CustomBase.pex"] = base
                    archives = ()
                without = self._scan(files, archives=archives, save=False)
                self.assertFalse(any(c.mod == "Child" for c in without.cant_read))
                result = self._scan(files, archives=archives)
                rows = [b for b in result.binds if b.mod == "Child"]
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0].chord, KeyChord(33))
                self.assertTrue(any(c.mod == "Child" and c.partial for c in result.cant_read))

    def test_indirect_plain_mcm_cannot_use_missing_ambiguous_or_wrong_parent(self):
        child, base, saved = self._indirect_menu()
        f = PexFixture()
        unrelated = f.file([f.object([], name="CustomBase", parent="Quest")])
        bsa = archive([(b"Scripts", [(b"CustomBase.pex", base, 0)])])
        files = {
            "mods/Child/Scripts/Sample.pex": child,
            "saves/Generic.ess": complete_ess(saved),
        }
        variants = (
            ({}, ()),
            ({"mods/Library/Scripts/CustomBase.pex": unrelated}, ()),
            ({"mods/Library/Scripts/CustomBase.pex": b"invalid"}, ()),
            ({"mods/Library/a.bsa": bsa, "mods/Other/b.bsa": bsa}, ("a.bsa", "b.bsa")),
        )
        for extra, archives in variants:
            with self.subTest(extra=tuple(extra)):
                result = self._scan({**files, **extra}, archives=archives)
                self.assertFalse(any(b.mod == "Child" for b in result.binds))
                self.assertFalse(any(c.mod == "Child" and c.partial for c in result.cant_read))

    def test_indirect_plain_mcm_retains_original_loose_owner_under_patch(self):
        child, base, saved = self._indirect_menu()
        files = {
            "mods/Child/Scripts/Sample.pex": child,
            "mods/Patch/Scripts/Sample.pex": child,
            "mods/Library/Scripts/CustomBase.pex": base,
            "saves/Generic.ess": complete_ess(saved),
        }
        result = self._scan(files)
        rows = [b for b in result.binds if b.mod in ("Child", "Patch")]
        self.assertEqual([(b.mod, b.chord) for b in rows], [("Child", KeyChord(33))])
        self.assertEqual(rows[0].layers[0].origin, "Patch")

    def _indirect_menu(self):
        f = KeymapFixture()
        child = f.file(
            [
                f.object(
                    [("", [f.function("OnPageReset", [f.keymap(f.ident("Key"))])])],
                    parent="CustomBase",
                    fields=[f.field("Key", "Int", f.integer(-1))],
                )
            ]
        )
        f = PexFixture()
        base = f.file([f.object([], name="CustomBase", parent="SKI_ConfigBase")])
        saved = papyrus_save(
            [
                ("SKI_ConfigBase", "", []),
                ("CustomBase", "SKI_ConfigBase", []),
                ("Sample", "CustomBase", [("Key", "Int")]),
            ],
            [(1, "Sample", 1)],
            [(1, [(3, 33)])],
            forms=(FORM,),
        )
        return child, base, saved

    def test_archive_only_discovery_requires_unique_complete_winner_and_plain_owner(self):
        bsa = archive([(b"Scripts", [(b"Sample.pex", sample_file(), 0)])])
        files = {
            "mods/Archived/only.bsa": bsa,
            "saves/Generic.ess": complete_ess(sample_state(33)),
        }
        variants = (
            ({"mods/Loose/Scripts/Sample.pex": b"invalid"}, ("only.bsa",)),
            ({"mods/Other/duplicate.bsa": bsa}, ("only.bsa", "duplicate.bsa")),
            ({"mods/Other/failed.bsa": b"invalid"}, ("only.bsa", "failed.bsa")),
            ({"mods/Archived/MCM/Config/Fixture/config.json": "{}"}, ("only.bsa",)),
        )
        for extra, archives in variants:
            with self.subTest(extra=tuple(extra)):
                result = self._scan({**files, **extra}, archives=archives)
                self.assertFalse(any(b.mod == "Archived" for b in result.binds))
                self.assertFalse(any(c.mod == "Archived" for c in result.cant_read))

    def test_archive_discovery_skips_unrelated_saved_definition_names(self):
        files = {
            "mods/Archived/only.bsa": archive([(b"Scripts", [(b"Sample.pex", sample_file(), 0)])]),
            "mods/Other/other.bsa": archive([(b"Scripts", [(b"Other.pex", sample_file(), 0)])]),
            "saves/Generic.ess": complete_ess(sample_state(33)),
        }
        with patch(
            "keybind_manager.parsers.bsa_scripts.read_bsa_script", wraps=read_bsa_script
        ) as read:
            result = self._scan(files, archives=("only.bsa", "other.bsa"))
        self.assertTrue(any(b.mod == "Archived" for b in result.binds))
        self.assertFalse(any(c.mod == "Other" for c in result.cant_read))
        self.assertEqual({call.args[1] for call in read.call_args_list}, {"sample.pex"})

    def test_archive_discovery_budget_reports_unresolved_coverage(self):
        files = {
            "mods/Archived/only.bsa": archive([(b"Scripts", [(b"Sample.pex", sample_file(), 0)])]),
            "saves/Generic.ess": complete_ess(sample_state(33)),
        }
        with patch("keybind_manager.parsers.pex_inventory._MAX_DISCOVERY_BYTES", 1):
            result = self._scan(files, archives=("only.bsa",))
        self.assertFalse(any(b.mod == "Archived" for b in result.binds))
        self.assertIn("Papyrus: selected-save MCM discovery incomplete", result.warnings)

    def test_archive_discovery_unreadable_payload_reports_unresolved_coverage(self):
        files = {
            "mods/Archived/only.bsa": archive([(b"Scripts", [(b"Sample.pex", sample_file(), 0)])]),
            "saves/Generic.ess": complete_ess(sample_state(33)),
        }
        with patch(
            "keybind_manager.parsers.bsa_scripts.read_bsa_script", side_effect=BsaScriptError("bad")
        ):
            result = self._scan(files, archives=("only.bsa",))
        self.assertFalse(any(b.mod == "Archived" for b in result.binds))
        self.assertIn("Papyrus: selected-save MCM discovery incomplete", result.warnings)

    def test_archive_discovery_respects_existing_explicit_save_owner(self):
        files = {
            "mods/Archived/only.bsa": archive([(b"Scripts", [(b"Sample.pex", sample_file(), 0)])]),
            "saves/Generic.ess": complete_ess(sample_state(33)),
        }
        existing = bind(1, 38, mod="Archived")
        existing = replace(existing, source=replace(existing.source, set_in=SetIn.SAVE))
        with TempTree(files) as root:
            path = str(Path(root, "saves/Generic.ess"))
            vfs = capture(DirVfs(root, archives=("only.bsa",)), include_save_sources=True)
            result = scan_generic_saved(vfs, path, "Fixture", set(), [existing])
        self.assertFalse(result.result.binds)
        self.assertFalse(result.result.cant_read)

    def test_discovered_archive_owner_preserves_known_loose_overlap_ambiguity(self):
        f = KeymapFixture()
        other = f.file(
            [
                f.object(
                    [("", [f.function("OnPageReset", [f.keymap(f.ident("Key"))])])],
                    name="Other",
                    fields=[f.field("Key", "Int", f.integer(-1))],
                )
            ]
        )
        saved = papyrus_save(
            [("Sample", "", [("::SomeKey_var", "Int")]), ("Other", "", [("Key", "Int")])],
            [(1, "Sample", 1), (2, "Other", 2)],
            [(1, [(3, 33)]), (2, [(3, 44)])],
            forms=(FORM, OTHER_FORM),
        )
        files = {
            "mods/Loose/Scripts/Other.pex": other,
            "mods/Archived/only.bsa": archive(
                [(b"Scripts", [(b"Sample.pex", sample_file(), 0), (b"Other.pex", other, 0)])]
            ),
            "saves/Generic.ess": complete_ess(saved),
        }
        result = self._scan(files, archives=("only.bsa",))
        self.assertTrue(any(b.mod == "Archived" and b.chord == KeyChord(33) for b in result.binds))
        self.assertFalse(any(b.mod == "Loose" for b in result.binds))
        self.assertTrue(any(c.mod == "Loose" and not c.partial for c in result.cant_read))

    def test_exact_saved_member_replaces_matching_plugin_default(self):
        rule, default = rule_default("Plain")
        for member, code, exact in (
            ("::PresetKey_var", 38, True),
            ("::PresetKey_var", -1, True),
            ("::OtherKey_var", 38, False),
        ):
            with self.subTest(member=member, code=code):
                f = KeymapFixture()
                pex = f.file(
                    [
                        f.object(
                            [
                                (
                                    "",
                                    [
                                        f.function(
                                            "OnPageReset",
                                            [f.keymap(f.ident(member), label=rule.action)],
                                        )
                                    ],
                                )
                            ],
                            name=rule.script,
                            fields=[f.field(member, "Int", f.integer(-1))],
                        )
                    ]
                )
                save = papyrus_save(
                    [(rule.script, "", [(member, "Int")])],
                    [(1, rule.script, 1)],
                    [(1, [(3, code)])],
                    forms=(FORM,),
                )
                with TempTree(
                    {
                        f"mods/Plain/Scripts/{rule.script}.pex": pex,
                        "saves/Generic.ess": complete_ess(save),
                    }
                ) as root:
                    path = str(Path(root, "saves/Generic.ess"))
                    vfs = capture(DirVfs(root), include_save_sources=True)
                    recovered = scan_generic_saved(vfs, path, "Fixture", {"Plain"}, [default])
                    (current,) = recovered.result.binds
                    rows = _merge_defaults([default, current])
                    self.assertEqual(
                        current.status, BindStatus.SET_IN_GAME if code > 0 else BindStatus.UNBOUND
                    )
                    if exact:
                        self.assertEqual(current.stable_key, default.stable_key)
                        self.assertEqual(len(rows), 1)
                        self.assertIn(default.source, rows[0].layers)
                    else:
                        self.assertNotEqual(current.stable_key, default.stable_key)
                        self.assertNotEqual(current.action, default.action)
                        self.assertEqual(len(rows), 2)
                        self.assertIn(default, rows)

    def test_helper_exact_property_replaces_default_but_unrelated_global_does_not(self):
        rule, default = rule_default("Helper")
        f = PexFixture()
        member = f"::{rule.prop}_var"
        pex = f.file(
            [
                f.object(
                    [],
                    name=rule.script,
                    parent="Quest",
                    fields=[f.field(member, "Int", f.integer(-1))],
                    properties=[f.property(rule.prop, "Int", member)],
                )
            ]
        )
        saved = papyrus_save(
            [(rule.script, "", [(member, "Int")])],
            [(1, rule.script, 1)],
            [(1, [(3, 38)])],
            forms=(FORM,),
        )
        for exact in (True, False):
            with self.subTest(exact=exact):
                value_options = {
                    "sourceType": "PropertyValueInt" if exact else "GlobalValue",
                    "sourceForm": "OBody.esp|D6A",
                }
                if exact:
                    value_options.update(scriptName=rule.script, propertyName=rule.prop)
                controls = [
                    {
                        "type": "keymap",
                        "id": "current",
                        "text": rule.action,
                        "valueOptions": value_options,
                    }
                ]
                files = {
                    "mods/Helper/MCM/Config/Fixture/config.json": json.dumps({"content": controls}),
                    f"mods/Helper/Scripts/{rule.script}.pex": pex,
                    "saves/Generic.ess": complete_ess(saved, _block(_row(1, 38.0))),
                }
                with TempTree(files) as root:
                    path = str(Path(root, "saves/Generic.ess"))
                    vfs = capture(DirVfs(root), include_save_sources=True)
                    result = scan_generic_saved(vfs, path, "Fixture", set(), [default])
                    (current,) = result.result.binds
                    rows = _merge_defaults([default, current])
                    self.assertEqual(current.chord, KeyChord(38))
                    if exact:
                        self.assertEqual(current.stable_key, default.stable_key)
                        self.assertEqual(len(rows), 1)
                        self.assertIn(default.source, rows[0].layers)
                    else:
                        self.assertNotEqual(current.stable_key, default.stable_key)
                        self.assertNotEqual(current.action, default.action)
                        self.assertEqual(len(rows), 2)

    def test_helper_final_suffixed_label_respects_existing_explicit_action(self):
        controls = [
            {
                "type": "keymap",
                "id": name,
                "text": "Toggle",
                "valueOptions": {"sourceType": "GlobalValue", "sourceForm": "OBody.esp|D6A"},
            }
            for name in ("one", "two")
        ]
        files = {
            "mods/Helper/MCM/Config/Fixture/config.json": json.dumps({"content": controls}),
            "saves/Generic.ess": complete_ess(sample_state(33), _block(_row(1, 38.0))),
        }
        with TempTree(files) as root:
            path = str(Path(root, "saves/Generic.ess"))
            vfs = capture(DirVfs(root), include_save_sources=True)
            explicit = bind(0, 33, mod="Helper", action="Toggle (one)")
            result = scan_generic_saved(vfs, path, "Fixture", set(), [explicit])
            self.assertEqual([b.action for b in result.result.binds], ["Toggle (two)"])
            self.assertEqual(result.helper_remaining, {"Helper": 1})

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

    def test_mutated_global_is_not_confirmed_from_a_later_saved_value(self):
        f = KeymapFixture()
        get = f.call(23, [f.ident("GetValueInt"), f.ident("source"), f.ident("temp")], [])
        mutate = f.call(
            23,
            [f.ident("SetValue"), f.ident("source"), f.ident("discard")],
            [b"\x04" + struct.pack(">f", 44.0)],
        )
        fn = f.function(
            "OnPageReset", [get, mutate, f.keymap(f.ident("temp"))], locals_=[("temp", "Int")]
        )
        pex = f.file(
            [f.object([("", [fn])], fields=[f.field("source", "GlobalVariable", b"\x00")])]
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
                "saves/Generic.ess": complete_ess(saved, _block(_row(2, 44.0))),
            }
        )
        self.assertFalse(any(b.mod == "Plain" for b in result.binds))
        (limit,) = [c for c in result.cant_read if c.mod == "Plain"]
        self.assertFalse(limit.partial)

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

    def test_receiver_archive_metadata_uses_its_own_provider(self):
        f = PexFixture()
        base = f.file(
            [
                f.object(
                    [],
                    name="Base",
                    parent="Quest",
                    fields=[f.field("::Key_var", "Int", f.integer(-1))],
                    properties=[f.property("Key", "Int", "::Key_var")],
                )
            ]
        )
        f = PexFixture()
        controller = f.file([f.object([], name="Controller", parent="Base")])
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
                ("Base", "", [("::Key_var", "Int")]),
                ("Controller", "Base", []),
            ],
            [(1, "Sample", 1), (2, "Controller", 2)],
            [(1, [(1, ("Controller", 2))]), (2, [(3, 87)])],
        )
        files = {
            "mods/Plain/Scripts/Sample.pex": pex,
            "mods/Loose/Scripts/Base.pex": base,
            "mods/Metadata/controller.bsa": archive(
                [(b"Scripts", [(b"Controller.pex", controller, 0)])]
            ),
            "saves/Generic.ess": complete_ess(saved),
        }
        result = self._scan(files, archives=("controller.bsa",))
        (binding,) = [b for b in result.binds if b.mod == "Plain"]
        (metadata,) = [layer for layer in binding.layers if layer.kind == "Script metadata"]
        self.assertEqual(
            (metadata.vfs_path.lower(), metadata.origin), ("controller.bsa", "Metadata")
        )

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
