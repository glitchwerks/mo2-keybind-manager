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
    def test_json_mutation_requires_typed_reachable_helper_receiver(self):
        for variant in ("missing", "ambiguous", "native", "stable", "unreachable"):
            for opcode in ("call", "get", "set"):
                with self.subTest(variant=variant, opcode=opcode):
                    f = KeymapFixture()
                    receiver = f.ident("receiver")
                    native = variant == "native"
                    method = f.ident("GetValueInt" if native else "Change")
                    prop = f.ident("Value" if native else "Change")
                    if opcode == "call":
                        access = f.call(23, [method, receiver, f.ident("unused")], [])
                    elif opcode == "get":
                        access = b"\x1c" + prop + receiver + f.ident("unused")
                    else:
                        access = b"\x1d" + prop + receiver + f.integer(1)
                    instructions = [_lookup(f, f.text("Sample")), f.keymap(f.ident("temp"))]
                    if variant == "unreachable":
                        instructions.append(f.jump(2))
                    instructions.append(access)
                    fields = []
                    if native:
                        fields = [f.field("receiver", "GlobalVariable", b"\x00")]
                    elif variant == "stable":
                        fields = [f.field("receiver", "Controller", b"\x00")]
                    elif variant == "ambiguous":
                        fields = [
                            f.field("receiver", kind, b"\x00")
                            for kind in ("Controller", "GlobalVariable")
                        ]
                    fn = f.function(
                        "OnPageReset", instructions, locals_=[("temp", "Int"), ("unused", "Int")]
                    )
                    menu = f.object([("", [fn])], fields=fields)
                    stable = f.object(
                        [("", [f.function("Change", [b"\x1a\x00"])])],
                        name="Controller",
                        parent="Quest",
                        fields=[f.field("other", "Int", f.integer(30))],
                        properties=[f.property("Change", "Int", "other")],
                    )
                    sites = find_jsonutil_keymaps(parse_pex(f.file([menu, stable])), _jsonutil())
                    self.assertEqual(
                        len(sites), 1 if variant in ("native", "stable", "unreachable") else 0
                    )

    def test_inherited_json_helper_dispatches_nested_self_call_to_child(self):
        for mutated in (False, True):
            for parent_call in (False, True):
                with self.subTest(mutated=mutated, parent_call=parent_call):
                    f = KeymapFixture()
                    ret = b"\x1a\x00"
                    call = (
                        f.call(24, [f.ident("ChangeKey"), f.ident("dst")], [])
                        if parent_call
                        else f.call(23, [f.ident("ChangeKey"), f.ident("self"), f.ident("dst")], [])
                    )
                    page = f.function(
                        "OnPageReset",
                        [_lookup(f, f.text("Sample")), f.keymap(f.ident("temp")), call],
                        locals_=[("temp", "Int")],
                    )
                    override = f.function(
                        "Inner",
                        [
                            _mutation(
                                f,
                                "SetIntValue",
                                f.text("Sample"),
                                f.text("My_Key" if mutated else "Other"),
                                f.integer(44),
                            ),
                            ret,
                        ],
                    )
                    child = f.object([("", [page, override])], parent="Base")
                    helper = f.function(
                        "ChangeKey",
                        [f.call(23, [f.ident("Inner"), f.ident("self"), f.ident("dst")], []), ret],
                    )
                    base = f.object([("", [helper, f.function("Inner", [ret])])], name="Base")
                    sites = find_jsonutil_keymaps(parse_pex(f.file([child, base])), _jsonutil())
                    self.assertEqual(len(sites), 0 if mutated else 1)

    def test_json_helper_visited_identity_includes_dispatch_receiver(self):
        f = KeymapFixture()
        ret = b"\x1a\x00"
        calls = [
            f.call(23, [f.ident("ChangeKey"), f.ident(receiver), f.ident("dst")], [])
            for receiver in ("safeReceiver", "unsafeReceiver")
        ]
        page = f.function(
            "OnPageReset",
            [_lookup(f, f.text("Sample")), f.keymap(f.ident("temp")), *calls],
            locals_=[("temp", "Int")],
        )
        menu = f.object(
            [("", [page])],
            fields=[
                f.field("safeReceiver", "Safe", b"\x00"),
                f.field("unsafeReceiver", "Unsafe", b"\x00"),
            ],
        )
        helper = f.function(
            "ChangeKey", [f.call(23, [f.ident("Inner"), f.ident("self"), f.ident("dst")], []), ret]
        )
        base = f.object([("", [helper, f.function("Inner", [ret])])], name="Base", parent="Quest")
        safe = f.object([], name="Safe", parent="Base")
        unsafe_override = f.function(
            "Inner",
            [_mutation(f, "SetIntValue", f.text("Sample"), f.text("My_Key"), f.integer(44)), ret],
        )
        unsafe = f.object([("", [unsafe_override])], name="Unsafe", parent="Base")
        sites = find_jsonutil_keymaps(parse_pex(f.file([menu, base, safe, unsafe])), _jsonutil())
        self.assertEqual(sites, ())

    def test_parsed_helper_json_mutation_requires_disjoint_store_key(self):
        for variant in (
            "direct",
            "transitive",
            "cycle",
            "static",
            "parent",
            "parameter",
            "state",
            "other_file",
            "other_key",
            "unreachable",
            "stable",
        ):
            with self.subTest(variant=variant):
                f = KeymapFixture()
                ret = b"\x1a\x00"
                method = "ChangeKey"
                helper_call = f.call(23, [f.ident(method), f.ident("self"), f.ident("dst")], [])
                if variant == "static":
                    helper_call = f.call(
                        25, [f.ident("Sample"), f.ident(method), f.ident("dst")], []
                    )
                elif variant == "parent":
                    helper_call = f.call(24, [f.ident(method), f.ident("dst")], [])
                elif variant == "parameter":
                    helper_call = f.call(
                        23, [f.ident(method), f.ident("self"), f.ident("dst")], [f.text("Sample")]
                    )
                code = [_lookup(f, f.text("Sample")), f.keymap(f.ident("temp"))]
                if variant == "unreachable":
                    code.append(f.jump(2))
                code.append(helper_call)
                fn = f.function("OnPageReset", code, locals_=[("temp", "Int")])
                file = (
                    f.ident("file")
                    if variant == "parameter"
                    else f.text("Other" if variant == "other_file" else "./sample.json")
                )
                key = f.text("Other" if variant == "other_key" else "MY_KEY")
                mutation = _mutation(f, "SetIntValue", file, key, f.integer(44))
                helper_code = [mutation, ret]
                if variant == "transitive":
                    helper_code = [
                        f.call(23, [f.ident("Inner"), f.ident("self"), f.ident("dst")], []),
                        ret,
                    ]
                elif variant == "cycle":
                    helper_code = [helper_call, ret]
                elif variant in ("state", "stable"):
                    helper_code = [ret]
                helper = f.function(
                    method,
                    helper_code,
                    flags=1 if variant == "static" else 0,
                    params=[("file", "String")] if variant == "parameter" else [],
                )
                functions = [("", [fn, helper, f.function("Inner", [mutation, ret])])]
                if variant == "state":
                    functions.append(("Alternate", [f.function(method, [mutation, ret])]))
                if variant == "parent":
                    objects = [
                        f.object([("", [fn])], parent="Base"),
                        f.object([("", [helper])], name="Base"),
                    ]
                else:
                    objects = [f.object(functions)]
                sites = find_jsonutil_keymaps(parse_pex(f.file(objects)), _jsonutil())
                self.assertEqual(
                    len(sites),
                    1 if variant in ("other_file", "other_key", "unreachable", "stable") else 0,
                )

    def test_parsed_json_mutation_in_custom_property_body(self):
        for variant in ("get", "set", "disjoint", "auto"):
            with self.subTest(variant=variant):
                f = KeymapFixture()
                code = [_lookup(f, f.text("Sample")), f.keymap(f.ident("temp"))]
                mutation = _mutation(
                    f,
                    "SetIntValue",
                    f.text("Other" if variant == "disjoint" else "Sample"),
                    f.text("My_Key"),
                    f.integer(44),
                )
                if variant == "set":
                    code.append(b"\x1d" + f.ident("Change") + f.ident("self") + f.integer(1))
                    prop = f.setter("Change", [mutation, b"\x1a\x00"])
                else:
                    code.append(b"\x1c" + f.ident("Change") + f.ident("self") + f.ident("unused"))
                    prop = (
                        f.property("Change", "Int", "other")
                        if variant == "auto"
                        else f.getter("Change", [mutation, b"\x1a" + f.integer(1)])
                    )
                fn = f.function("OnPageReset", code, locals_=[("temp", "Int"), ("unused", "Int")])
                obj = f.object(
                    [("", [fn])], fields=[f.field("other", "Int", f.integer(30))], properties=[prop]
                )
                self.assertEqual(
                    len(find_jsonutil_keymaps(parse_pex(f.file([obj])), _jsonutil())),
                    1 if variant in ("disjoint", "auto") else 0,
                )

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
        for mutated in (None, "direct", "helper"):
            with self.subTest(mutated=mutated):
                f = KeymapFixture()
                code = [_lookup(f, f.text("Sample")), f.keymap(f.ident("temp"))]
                mutation = _mutation(
                    f, "SetIntValue", f.text("Sample"), f.text("My_Key"), f.integer(44)
                )
                helper = f.function("ChangeKey", [mutation, b"\x1a\x00"])
                if mutated == "direct":
                    code.append(mutation)
                elif mutated == "helper":
                    code.append(
                        f.call(23, [f.ident("ChangeKey"), f.ident("self"), f.ident("dst")], [])
                    )
                fn = f.function("OnPageReset", code, locals_=[("temp", "Int")])
                result = fixture.TestGenericSaveScanner()._scan(
                    {
                        "mods/Plain/Scripts/Sample.pex": f.file([f.object([("", [fn, helper])])]),
                        "mods/API/Scripts/JsonUtil.pex": api_pex,
                        "mods/Plain/SKSE/Plugins/StorageUtilData/Sample.json": '{"int":{"my_key":44}}',
                        "saves/Generic.ess": fixture.complete_ess(fixture.sample_state(33)),
                    }
                )
                rows = [row for row in result.binds if row.mod == "Plain"]
                (limit,) = [item for item in result.cant_read if item.mod == "Plain"]
                self.assertEqual(len(rows), 0 if mutated else 1)
                self.assertEqual(limit.partial, not mutated)

    def test_full_scanner_uses_winning_external_json_helper_effect(self):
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
        f = KeymapFixture()
        code = [
            _lookup(f, f.text("Sample")),
            f.keymap(f.ident("temp")),
            f.call(25, [f.ident("External"), f.ident("ChangeKey"), f.ident("dst")], []),
        ]
        fn = f.function("OnPageReset", code, locals_=[("temp", "Int")])
        menu = f.file([f.object([("", [fn])])])

        def external(mutated):
            helper = KeymapFixture()
            write = _mutation(
                helper,
                "SetIntValue",
                helper.text("./sample.json"),
                helper.text("MY_KEY" if mutated else "Other"),
                helper.integer(44),
            )
            function = helper.function("ChangeKey", [write, b"\x1a\x00"], flags=1)
            return helper.file([helper.object([("", [function])], name="External", parent="")])

        for mutated in (False, True):
            for overridden in (False, True):
                with self.subTest(mutated=mutated, overridden=overridden):
                    files = {
                        "mods/Plain/Scripts/Sample.pex": menu,
                        "mods/API/Scripts/JsonUtil.pex": api_pex,
                        "mods/External/Scripts/External.pex": external(
                            not mutated if overridden else mutated
                        ),
                        "mods/Plain/SKSE/Plugins/StorageUtilData/Sample.json": '{"int":{"my_key":44}}',
                        "saves/Generic.ess": fixture.complete_ess(fixture.sample_state(33)),
                    }
                    if overridden:
                        files["overwrite/Scripts/External.pex"] = external(mutated)
                    result = fixture.TestGenericSaveScanner()._scan(files)
                    rows = [row for row in result.binds if row.mod == "Plain"]
                    (limit,) = [item for item in result.cant_read if item.mod == "Plain"]
                    self.assertEqual(len(rows), 0 if mutated else 1)
                    self.assertEqual(limit.partial, not mutated)
                    if not mutated:
                        self.assertEqual(rows[0].chord, fixture.KeyChord(44))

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
