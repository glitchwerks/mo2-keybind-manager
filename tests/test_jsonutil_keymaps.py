"""Typed JsonUtil evidence and bounded Data-relative lookup."""

import unittest
from pathlib import Path
from unittest.mock import patch

from keybind_manager.parsers.jsonutil_keymaps import (
    JsonUtilKeymap,
    find_jsonutil_keymaps,
    jsonutil_data_path,
    read_jsonutil_integer,
)
from keybind_manager.parsers.pex import PexFunction, PexObject, TypedName, parse_pex
from tests.helpers import TempTree
from tests.test_pex_keymaps import KeymapFixture
from tools.probe_jsonutil_keymaps import observe


def _jsonutil():
    func = PexFunction(
        "GetIntValue",
        "",
        "Int",
        3,
        (TypedName("file", "String"), TypedName("key", "String"), TypedName("missing", "Int")),
        (),
        (),
    )
    return PexObject("JsonUtil", "", "", (), (), ("",), (func,))


def _lookup(f, file):
    return f.call(
        25,
        [f.ident("JsonUtil"), f.ident("GetIntValue"), f.ident("temp")],
        [file, f.text("My_Key"), f.integer(-1)],
    )


def _mutation(f, method, *arguments):
    return f.call(25, [f.ident("JsonUtil"), f.ident(method), f.ident("temp")], arguments)


class TestJsonUtilKeymaps(unittest.TestCase):
    def test_reachable_json_integer_mutation_invalidates_named_keymap(self):
        for method in (
            "SetIntValue",
            "AdjustIntValue",
            "UnsetIntValue",
            "ClearAll",
            "Load",
            "Unload",
        ):
            for before in (True, False):
                with self.subTest(method=method, before=before):
                    f = KeymapFixture()
                    args = [f.text("./sample.json")]
                    if method in ("SetIntValue", "AdjustIntValue", "UnsetIntValue"):
                        args.append(f.text("MY_KEY"))
                    if method in ("SetIntValue", "AdjustIntValue"):
                        args.append(f.integer(44))
                    if method == "Unload":
                        args.extend((f.integer(1), f.integer(0)))
                    code = [_lookup(f, f.text("Sample")), f.keymap(f.ident("temp"))]
                    code.insert(0 if before else 2, _mutation(f, method, *args))
                    self.assertEqual(find_jsonutil_keymaps(f.script(code), _jsonutil()), ())

    def test_json_mutation_only_invalidates_when_reachable_and_not_proven_distinct(self):
        for file, key, unreachable, expected in (
            ("Sample", "My_Key", True, 1),
            ("Other", "My_Key", False, 1),
            ("Sample", "Other_Key", False, 1),
            (None, "Other_Key", False, 1),
            (None, "My_Key", False, 0),
            ("Sample", None, False, 0),
        ):
            with self.subTest(file=file, key=key, unreachable=unreachable):
                f = KeymapFixture()
                mutation = _mutation(
                    f,
                    "SetIntValue",
                    f.ident("dynamicFile") if file is None else f.text(file),
                    f.ident("dynamicKey") if key is None else f.text(key),
                    f.integer(44),
                )
                code = [_lookup(f, f.text("Sample")), f.keymap(f.ident("temp"))]
                if unreachable:
                    code.append(f.jump(2))
                code.append(mutation)
                script = f.script(
                    code,
                    fields=[
                        f.field(name, "String", b"\x00") for name in ("dynamicFile", "dynamicKey")
                    ],
                )
                self.assertEqual(len(find_jsonutil_keymaps(script, _jsonutil())), expected)

    def test_saved_filename_mutation_targets_may_alias(self):
        for file, key, expected in (
            ("fileName", "My_Key", 0),
            ("otherFile", "My_Key", 0),
            ("fileName", "Other", 1),
        ):
            with self.subTest(file=file, key=key):
                f = KeymapFixture()
                script = f.script(
                    [
                        _lookup(f, f.ident("fileName")),
                        f.keymap(f.ident("temp")),
                        _mutation(f, "SetIntValue", f.ident(file), f.text(key), f.integer(44)),
                    ],
                    fields=[f.field(name, "String", b"\x00") for name in ("fileName", "otherFile")],
                )
                self.assertEqual(len(find_jsonutil_keymaps(script, _jsonutil())), expected)

    def test_known_json_path_mutations_invalidate_scalar_or_parent(self):
        for path, expected in (
            (".int.my_key", 0),
            (".int", 0),
            (".", 0),
            (".int.other", 1),
            (".float.my_key", 1),
            (None, 0),
        ):
            with self.subTest(path=path):
                f = KeymapFixture()
                script = f.script(
                    [
                        _lookup(f, f.text("Sample")),
                        f.keymap(f.ident("temp")),
                        _mutation(
                            f,
                            "SetRawPathValue",
                            f.text("Sample"),
                            f.text(path) if path is not None else f.ident("dynamicPath"),
                            f.text("44"),
                        ),
                    ],
                    fields=[f.field("dynamicPath", "String", b"\x00")],
                )
                self.assertEqual(len(find_jsonutil_keymaps(script, _jsonutil())), expected)

    def test_full_scanner_does_not_recover_json_value_mutated_after_keymap(self):
        from tests import test_generic_saved as fixture
        from tests.test_pex import PexFixture

        api = PexFixture()
        native = [
            api.function(
                name,
                [],
                flags=3,
                return_type="Int",
                params=[("file", "String"), ("key", "String"), ("value", "Int")],
            )
            for name in ("GetIntValue", "SetIntValue")
        ]
        api_pex = api.file([api.object([("", native)], name="JsonUtil")])
        for mutated in (False, True):
            with self.subTest(mutated=mutated):
                f = KeymapFixture()
                code = [_lookup(f, f.text("Sample")), f.keymap(f.ident("temp"))]
                if mutated:
                    code.append(
                        _mutation(
                            f, "SetIntValue", f.text("Sample"), f.text("My_Key"), f.integer(44)
                        )
                    )
                fn = f.function("OnPageReset", code, locals_=[("temp", "Int")])
                result = fixture.TestGenericSaveScanner()._scan(
                    {
                        "mods/Plain/Scripts/Sample.pex": f.file([f.object([("", [fn])])]),
                        "mods/API/Scripts/JsonUtil.pex": api_pex,
                        "mods/Plain/SKSE/Plugins/StorageUtilData/Sample.json": '{"int":{"my_key":44}}',
                        "saves/Generic.ess": fixture.complete_ess(fixture.sample_state(33)),
                    }
                )
                rows = [row for row in result.binds if row.mod == "Plain"]
                (limit,) = [item for item in result.cant_read if item.mod == "Plain"]
                self.assertEqual(len(rows), 0 if mutated else 1)
                self.assertEqual(limit.partial, not mutated)

    def test_static_exact_path_or_typed_member(self):
        f = KeymapFixture()
        script = f.script(
            [
                _lookup(f, f.text("Sample")),
                f.keymap(f.ident("temp")),
                _lookup(f, f.ident("fileName")),
                f.keymap(f.ident("temp")),
            ],
            fields=(f.field("fileName", "String", b"\x00"),),
        )
        literal, member = find_jsonutil_keymaps(script, _jsonutil())
        self.assertEqual(
            (literal.filename, literal.member, literal.key), ("Sample", None, "My_Key")
        )
        self.assertEqual((member.filename, member.member, member.key), (None, "fileName", "My_Key"))

    def test_skip_call_with_alternative_predecessor(self):
        f = KeymapFixture()
        script = f.script(
            [
                f.jump_if(2),
                _lookup(f, f.text("Sample")),
                f.keymap(f.ident("temp")),
            ]
        )
        self.assertEqual(find_jsonutil_keymaps(script, _jsonutil()), ())

    def test_member_filename_written_in_function_is_not_saved_path_evidence(self):
        for write_before in (True, False):
            with self.subTest(write_before=write_before):
                f = KeymapFixture()
                write = f.assign("FILENAME", f.text("New"))
                instructions = [_lookup(f, f.ident("fileName")), f.keymap(f.ident("temp"))]
                instructions.insert(0 if write_before else len(instructions), write)
                script = f.script(
                    instructions,
                    fields=[f.field("fileName", "String", b"\x00")],
                )
                self.assertEqual(find_jsonutil_keymaps(script, _jsonutil()), ())

    def test_auto_property_filename_written_in_function_is_not_saved_path_evidence(self):
        for receiver in ("self", "receiver"):
            for write_before in (True, False):
                with self.subTest(receiver=receiver, write_before=write_before):
                    f = KeymapFixture()
                    member = "::Filename_var"
                    write = b"\x1d" + f.ident("Filename") + f.ident(receiver) + f.text("New")
                    code = [_lookup(f, f.ident(member)), f.keymap(f.ident("temp"))]
                    code.insert(0 if write_before else len(code), write)
                    fn = f.function("OnPageReset", code, locals_=[("temp", "Int")])
                    obj = f.object(
                        [("", [fn])],
                        fields=[
                            f.field(member, "String", b"\x00"),
                            f.field("receiver", "Sample", b"\x00"),
                        ],
                        properties=[f.property("Filename", "String", member)],
                    )
                    self.assertEqual(
                        find_jsonutil_keymaps(parse_pex(f.file([obj])), _jsonutil()), ()
                    )

    def test_auto_property_filename_unrelated_or_unreachable_setter_remains_stable(self):
        for unrelated in (True, False):
            with self.subTest(unrelated=unrelated):
                f = KeymapFixture()
                member = "::Filename_var"
                property_name = "Other" if unrelated else "Filename"
                write = b"\x1d" + f.ident(property_name) + f.ident("self") + f.text("New")
                code = [write] if unrelated else [f.jump(2), write]
                code.extend([_lookup(f, f.ident(member)), f.keymap(f.ident("temp"))])
                fn = f.function("OnPageReset", code, locals_=[("temp", "Int")])
                obj = f.object(
                    [("", [fn])],
                    fields=[f.field(name, "String", b"\x00") for name in (member, "::Other_var")],
                    properties=[
                        f.property("Filename", "String", member),
                        f.property("Other", "String", "::Other_var"),
                    ],
                )
                (site,) = find_jsonutil_keymaps(parse_pex(f.file([obj])), _jsonutil())
                self.assertEqual(site.member, member)

    def test_inherited_filename_locator_stays_unresolved_but_distinct_child_field_is_stable(self):
        f = KeymapFixture()
        member = "::Filename_var"
        base = parse_pex(
            f.file(
                [
                    f.object(
                        [],
                        name="Base",
                        fields=[f.field(member, "String", b"\x00")],
                        properties=[f.property("Filename", "String", member)],
                    )
                ]
            )
        ).objects[0]
        for child_field in (False, True):
            with self.subTest(child_field=child_field):
                f = KeymapFixture()
                write = b"\x1d" + f.ident("Filename") + f.ident("self") + f.text("New")
                fn = f.function(
                    "OnPageReset",
                    [write, _lookup(f, f.ident(member)), f.keymap(f.ident("temp"))],
                    locals_=[("temp", "Int")],
                )
                obj = f.object(
                    [("", [fn])],
                    parent="Base",
                    fields=[f.field(member, "String", b"\x00")] if child_field else [],
                )
                sites = find_jsonutil_keymaps(
                    parse_pex(f.file([obj])), _jsonutil(), ancestors={"Base": base}
                )
                self.assertEqual([site.member for site in sites], [member] if child_field else [])

    def test_reject_unverified_api(self):
        f = KeymapFixture()
        script = f.script([_lookup(f, f.text("Sample")), f.keymap(f.ident("temp"))])
        self.assertEqual(find_jsonutil_keymaps(script, None), ())

    def test_path_relative_to_storageutildata_without_leaving_data(self):
        self.assertEqual(jsonutil_data_path("Sample"), "SKSE/Plugins/StorageUtilData/Sample.json")
        self.assertEqual(
            jsonutil_data_path("../../../Quick Follower Commands.json"),
            "Quick Follower Commands.json",
        )
        for path in (
            "../../../../bad.json",
            "C:/bad.json",
            "//server/file.json",
            "file:stream.json",
            "",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                jsonutil_data_path(path)

    def test_read_only_exact_signed_integer(self):
        self.assertEqual(read_jsonutil_integer(b'{"int":{"my_key":22}}', "My_Key"), 22)
        self.assertEqual(read_jsonutil_integer(b'{"int":{"my_key":-1}}', "My_Key"), -1)
        self.assertIsNone(read_jsonutil_integer(b'{"int":{"My_Key":22}}', "My_Key"))
        for data in (
            b'{"int":{"my_key":true}}',
            b'{"int":{"my_key":"22"}}',
            b'{"int":{"my_key":2147483648}}',
        ):
            self.assertIsNone(read_jsonutil_integer(data, "My_Key"))
        with self.assertRaises(ValueError):
            read_jsonutil_integer(b'{"int":{"my_key":22,"my_key":33}}', "My_Key")

    def test_observe_reads_winning_file_and_distinguishes_missing_value(self):
        site = JsonUtilKeymap(
            "Sample",
            "OnPageReset",
            "",
            100,
            "Toggle",
            None,
            "../../../Sample.json",
            None,
            "My_Key",
            -1,
        )
        with TempTree(
            {
                "overwrite/Sample.json": b'{"int":{"my_key":22}}',
                "mod/Sample.json": b'{"int":{"my_key":44}}',
            }
        ) as root:
            layers = [("Overwrite", Path(root, "overwrite")), ("Mod", Path(root, "mod"))]
            with (
                patch(
                    "keybind_manager.parsers.jsonutil_values.script_static_forms", return_value={}
                ),
                patch(
                    "keybind_manager.parsers.jsonutil_values.read_typed_members", return_value={}
                ),
            ):
                (row,) = observe([("Mod", "a" * 64, site)], None, layers)
                with self.assertRaisesRegex(ValueError, "byte budget"):
                    observe([("Mod", "a" * 64, site)], None, layers, report_budget=10)
            self.assertEqual(
                (row["value"], row["status"], row["json_provider"]),
                (22, "valid_key_value", "Overwrite"),
            )
            self.assertEqual(Path(root, "mod/Sample.json").read_bytes(), b'{"int":{"my_key":44}}')
