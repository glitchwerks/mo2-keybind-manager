"""Typed call-site evidence is conservative about targets and reaching values."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from keybind_manager.parsers.pex import _OPCODES, Instruction, Operand, parse_pex
from keybind_manager.parsers.pex_keymaps import _writes, find_keymap_calls
from tests.test_pex import PexFixture, be, sample_file
from tools.probe_pex_calls import _output_path, scan_loose_candidates


class KeymapFixture(PexFixture):
    def keymap(self, key, *, method="AddKeyMapOption", label="Toggle"):
        return self.call(
            23,
            [self.ident(method), self.ident("self"), self.ident("dst")],
            [self.text(label), key, self.integer(0)],
        )

    def assign(self, name, value):
        return b"\x0d" + self.ident(name) + value

    def jump(self, delta):
        return b"\x14" + self.integer(delta)

    def jump_if(self, delta):
        return b"\x15" + self.ident("cond") + self.integer(delta)

    def getter(self, name, code, *, locals_=()):
        return (
            self.ref(name)
            + self.ref("Int")
            + self.ref("")
            + be("IB", 0, 1)
            + self.function(name, code, return_type="Int", locals_=locals_)[2:]
        )

    def setter(self, name, code):
        return (
            self.ref(name)
            + self.ref("Int")
            + self.ref("")
            + be("IB", 0, 2)
            + self.function(name, code, params=[("value", "Int")])[2:]
        )

    def script(self, instructions, *, fields=(), parent="SKI_ConfigBase", functions=()):
        func = self.function(
            "OnPageReset", instructions, params=(("cond", "Bool"),), locals_=(("temp", "Int"),)
        )
        obj = self.object([("", [func]), *functions], parent=parent, fields=fields)
        return parse_pex(self.file([obj]))


class TestPexKeymaps(unittest.TestCase):
    def test_direct_field_proves_locator_not_current_value(self):
        (candidate,) = find_keymap_calls(parse_pex(sample_file()))
        self.assertEqual(candidate.kind, "keymap")
        self.assertEqual((candidate.script, candidate.callee_class), ("Sample", "SKI_ConfigBase"))
        self.assertEqual(candidate.label, "Toggle")
        self.assertEqual(candidate.key_expression.kind, "member")
        self.assertEqual(candidate.key_expression.member, "::SomeKey_var")
        self.assertEqual(candidate.key_expression.declaring_script, "Sample")
        self.assertIsNone(candidate.key_expression.value)

    def test_literal_and_unique_local_assignment(self):
        f = KeymapFixture()
        instructions = [
            f.keymap(f.integer(30)),
            f.assign("temp", f.integer(42)),
            f.keymap(f.ident("temp")),
        ]
        direct, assigned = find_keymap_calls(f.script(instructions))
        self.assertEqual(direct.key_expression.value, 30)
        self.assertEqual(assigned.key_expression.value, 42)

    def test_member_copy_cannot_attest_saved_value_after_reachable_write(self):
        f = KeymapFixture()
        script = f.script(
            [
                f.assign("temp", f.ident("Key")),
                f.jump_if(2),
                f.assign("KEY", f.integer(44)),
                f.keymap(f.ident("temp")),
            ],
            fields=[f.field("Key", "Int", f.integer(30))],
        )
        (candidate,) = find_keymap_calls(script)
        self.assertEqual(candidate.key_expression.kind, "unknown")

    def test_parsed_local_helper_may_change_saved_member(self):
        for variant in ("direct", "transitive", "cycle", "empty", "state", "stable", "unreachable"):
            with self.subTest(variant=variant):
                f = KeymapFixture()
                call = f.call(23, [f.ident("ChangeKey"), f.ident("self"), f.ident("dst")], [])
                code = [f.assign("temp", f.ident("key"))]
                if variant == "unreachable":
                    code.append(f.jump(2))
                code.extend([call, f.keymap(f.ident("temp"))])
                fn = f.function("OnPageReset", code, locals_=[("temp", "Int")])
                write = f.assign("key", f.integer(44))
                other = f.assign("other", f.integer(44))
                ret = b"\x1a\x00"
                helper_code = {
                    "transitive": [
                        f.call(23, [f.ident("Inner"), f.ident("self"), f.ident("dst")], []),
                        ret,
                    ],
                    "cycle": [call, ret],
                    "empty": [],
                    "stable": [other, ret],
                    "state": [other, ret],
                }.get(variant, [write, ret])
                helper = f.function("ChangeKey", helper_code)
                functions = [("", [fn, helper, f.function("Inner", [write, ret])])]
                if variant == "state":
                    functions.append(("Alternate", [f.function("ChangeKey", [write, ret])]))
                obj = f.object(
                    functions,
                    fields=[f.field(name, "Int", f.integer(30)) for name in ("key", "other")],
                )
                (candidate,) = find_keymap_calls(parse_pex(f.file([obj])))
                expected = "member" if variant in ("stable", "unreachable") else "unknown"
                self.assertEqual(candidate.key_expression.kind, expected)

    def test_parsed_helper_mutation_of_global_or_array_is_unresolved(self):
        for kind in ("GlobalVariable", "Int[]"):
            with self.subTest(kind=kind):
                f = KeymapFixture()
                if kind == "GlobalVariable":
                    read = f.call(
                        23, [f.ident("GetValueInt"), f.ident("source"), f.ident("temp")], []
                    )
                    write = f.call(
                        23,
                        [f.ident("SetValueInt"), f.ident("source"), f.ident("dst")],
                        [f.integer(44)],
                    )
                else:
                    read = b"\x20" + f.ident("temp") + f.ident("source") + f.integer(0)
                    write = b"\x21" + f.ident("source") + f.integer(0) + f.integer(44)
                call = f.call(23, [f.ident("Modify"), f.ident("self"), f.ident("dst")], [])
                fn = f.function(
                    "OnPageReset",
                    [read, call, f.keymap(f.ident("temp"))],
                    locals_=[("temp", "Int")],
                )
                helper = f.function("Modify", [write, b"\x1a\x00"])
                obj = f.object([("", [fn, helper])], fields=[f.field("source", kind, b"\x00")])
                (candidate,) = find_keymap_calls(parse_pex(f.file([obj])))
                self.assertEqual(candidate.key_expression.kind, "unknown")

    def test_inherited_named_state_helper_is_not_hidden_by_child_default(self):
        for child_override in (False, True):
            with self.subTest(child_override=child_override):
                f = KeymapFixture()
                read = f.assign("temp", f.ident("key"))
                call = f.call(23, [f.ident("Change"), f.ident("self"), f.ident("dst")], [])
                page = f.function(
                    "OnPageReset",
                    [read, call, f.keymap(f.ident("temp"))],
                    locals_=[("temp", "Int")],
                )
                ret = b"\x1a\x00"
                stable = f.function("Change", [ret])
                child = [("", [page, stable])]
                if child_override:
                    child.append(("Busy", [stable]))
                menu = f.object(child, parent="Base")
                base = f.object(
                    [("Busy", [f.function("Change", [f.assign("key", f.integer(44)), ret])])],
                    name="Base",
                    fields=[f.field("key", "Int", f.integer(30))],
                )
                (candidate,) = find_keymap_calls(parse_pex(f.file([menu, base])))
                self.assertEqual(
                    candidate.key_expression.kind, "member" if child_override else "unknown"
                )

    def test_nested_helper_preserves_derived_receiver_dispatch(self):
        for variant in ("child_mutates", "parent_call", "stable_override"):
            with self.subTest(variant=variant):
                f = KeymapFixture()
                read = f.call(23, [f.ident("GetValueInt"), f.ident("source"), f.ident("temp")], [])
                run = (
                    f.call(24, [f.ident("Run"), f.ident("dst")], [])
                    if variant == "parent_call"
                    else f.call(23, [f.ident("Run"), f.ident("self"), f.ident("dst")], [])
                )
                change = f.call(23, [f.ident("Change"), f.ident("self"), f.ident("dst")], [])
                write = f.call(
                    23, [f.ident("SetValueInt"), f.ident("source"), f.ident("dst")], [f.integer(44)]
                )
                ret = b"\x1a\x00"
                fn = f.function(
                    "OnPageReset", [read, run, f.keymap(f.ident("temp"))], locals_=[("temp", "Int")]
                )
                child_change = f.function(
                    "Change", [ret] if variant == "stable_override" else [write, ret]
                )
                parent_change = f.function(
                    "Change", [write, ret] if variant == "stable_override" else [ret]
                )
                menu = f.object([("", [fn, child_change])], parent="Base")
                base = f.object(
                    [("", [f.function("Run", [change, ret]), parent_change])],
                    name="Base",
                    fields=[f.field("source", "GlobalVariable", b"\x00")],
                )
                (candidate,) = find_keymap_calls(parse_pex(f.file([menu, base])))
                self.assertEqual(
                    candidate.key_expression.kind,
                    "global_member" if variant == "stable_override" else "unknown",
                )

    def test_untyped_helper_receiver_cannot_prove_saved_member_stability(self):
        for typed in (False, True):
            with self.subTest(typed=typed):
                f = KeymapFixture()
                code = [
                    f.assign("temp", f.ident("key")),
                    f.call(23, [f.ident("Change"), f.ident("controller"), f.ident("dst")], []),
                    f.keymap(f.ident("temp")),
                ]
                fields = [f.field("key", "Int", f.integer(30))]
                if typed:
                    fields.append(f.field("controller", "Quest", b"\x00"))
                (candidate,) = find_keymap_calls(f.script(code, fields=fields))
                self.assertEqual(candidate.key_expression.kind, "member" if typed else "unknown")

    def test_disjoint_helper_and_framework_call_preserve_member(self):
        f = KeymapFixture()
        call = f.call(23, [f.ident("ChangeKey"), f.ident("controller"), f.ident("dst")], [])
        framework = f.call(
            23, [f.ident("AddHeaderOption"), f.ident("self"), f.ident("dst")], [f.text("Header")]
        )
        fn = f.function(
            "OnPageReset",
            [f.assign("temp", f.ident("key")), call, framework, f.keymap(f.ident("temp"))],
            locals_=[("temp", "Int")],
        )
        menu = f.object(
            [("", [fn])],
            fields=[
                f.field("key", "Int", f.integer(30)),
                f.field("controller", "Controller", b"\x00"),
            ],
        )
        controller = f.object(
            [("", [f.function("ChangeKey", [f.assign("key", f.integer(44)), b"\x1a\x00"])])],
            name="Controller",
            parent="Quest",
            fields=[f.field("key", "Int", f.integer(30))],
        )
        base = f.object(
            [("", [f.function("AddHeaderOption", [])])], name="SKI_ConfigBase", parent="Quest"
        )
        (candidate,) = find_keymap_calls(parse_pex(f.file([menu, base, controller])))
        self.assertEqual(candidate.key_expression.kind, "member")

    def test_disjoint_controller_can_change_member_through_its_stored_reference(self):
        for variant in (
            "method",
            "getter",
            "setter",
            "transitive",
            "stable",
            "unreachable",
            "recursive",
        ):
            with self.subTest(variant=variant):
                f = KeymapFixture()
                call = f.call(23, [f.ident("Change"), f.ident("controller"), f.ident("dst")], [])
                if variant == "getter":
                    call = b"\x1c" + f.ident("Change") + f.ident("controller") + f.ident("unused")
                elif variant == "setter":
                    call = b"\x1d" + f.ident("Change") + f.ident("controller") + f.integer(44)
                code = [f.assign("temp", f.ident("key"))]
                if variant == "unreachable":
                    code.append(f.jump(2))
                code.extend([call, f.keymap(f.ident("temp"))])
                fn = f.function("OnPageReset", code, locals_=[("temp", "Int"), ("unused", "Int")])
                menu = f.object(
                    [("", [fn])],
                    fields=[
                        f.field("key", "Int", f.integer(30)),
                        f.field("other", "Int", f.integer(31)),
                        f.field("controller", "Controller", b"\x00"),
                    ],
                    properties=[
                        f.property("Key", "Int", "key"),
                        f.property("Other", "Int", "other"),
                    ],
                )
                write = (
                    b"\x1d"
                    + f.ident("Other" if variant == "stable" else "Key")
                    + f.ident("menu")
                    + f.integer(44)
                )
                if variant == "getter":
                    functions = []
                    props = [f.getter("Change", [write, b"\x1a" + f.integer(0)])]
                elif variant == "setter":
                    functions = []
                    props = [f.setter("Change", [write, b"\x1a\x00"])]
                else:
                    helper_code = [write, b"\x1a\x00"]
                    if variant in {"recursive", "transitive"}:
                        helper_code = [
                            f.call(
                                23,
                                [
                                    f.ident("Change" if variant == "recursive" else "Inner"),
                                    f.ident("self"),
                                    f.ident("dst"),
                                ],
                                [],
                            ),
                            b"\x1a\x00",
                        ]
                    functions = [
                        (
                            "",
                            [
                                f.function("Change", helper_code),
                                f.function("Inner", [write, b"\x1a\x00"]),
                            ],
                        )
                    ]
                    props = []
                controller = f.object(
                    functions,
                    name="Controller",
                    parent="Quest",
                    fields=[f.field("menu", "Sample", b"\x00")],
                    properties=props,
                )
                base = f.object([], name="SKI_ConfigBase", parent="Quest")
                (candidate,) = find_keymap_calls(parse_pex(f.file([menu, base, controller])))
                expected = "member" if variant in {"stable", "unreachable"} else "unknown"
                self.assertEqual(candidate.key_expression.kind, expected)

    def test_member_used_directly_cannot_attest_saved_value_if_written(self):
        for write_before in (True, False):
            with self.subTest(write_before=write_before):
                f = KeymapFixture()
                code = [f.keymap(f.ident("Key"))]
                code.insert(0 if write_before else 1, f.assign("Key", f.integer(44)))
                script = f.script(code, fields=[f.field("Key", "Int", f.integer(30))])
                (candidate,) = find_keymap_calls(script)
                self.assertEqual(candidate.key_expression.kind, "unknown")

    def test_unreachable_and_unrelated_writes_preserve_member_copy(self):
        f = KeymapFixture()
        code = [
            f.assign("temp", f.ident("Key")),
            f.jump(2),
            f.assign("Key", f.integer(44)),
            f.assign("Other", f.integer(20)),
            f.keymap(f.ident("temp")),
        ]
        script = f.script(
            code,
            fields=[f.field("Key", "Int", f.integer(30)), f.field("Other", "Int", f.integer(31))],
        )
        (candidate,) = find_keymap_calls(script)
        self.assertEqual(
            (candidate.key_expression.kind, candidate.key_expression.member), ("member", "Key")
        )

    def test_self_property_write_invalidates_backing_member_locator(self):
        f = KeymapFixture()
        get = b"\x1c" + f.ident("Key") + f.ident("self") + f.ident("temp")
        write = b"\x1d" + f.ident("Key") + f.ident("self") + f.integer(44)
        fn = f.function(
            "OnPageReset", [get, write, f.keymap(f.ident("temp"))], locals_=[("temp", "Int")]
        )
        obj = f.object(
            [("", [fn])],
            fields=[f.field("::Key_var", "Int", f.integer(30))],
            properties=[f.property("Key", "Int", "::Key_var")],
        )
        (candidate,) = find_keymap_calls(parse_pex(f.file([obj])))
        self.assertEqual(candidate.key_expression.kind, "unknown")

    def test_custom_property_setter_can_modify_saved_member(self):
        for variant in (
            "self",
            "same_class",
            "unresolved",
            "unreachable",
            "exact_other",
            "disjoint",
        ):
            with self.subTest(variant=variant):
                f = KeymapFixture()
                receiver = {"same_class": "receiver", "disjoint": "controller"}.get(variant, "self")
                setter_name = (
                    "Other"
                    if variant == "exact_other"
                    else "Missing"
                    if variant == "unresolved"
                    else "Change"
                )
                write = b"\x1d" + f.ident(setter_name) + f.ident(receiver) + f.integer(44)
                code = [f.assign("temp", f.ident("key"))]
                if variant == "unreachable":
                    code.append(f.jump(2))
                code.extend([write, f.keymap(f.ident("temp"))])
                fn = f.function("OnPageReset", code, locals_=[("temp", "Int")])
                setter = f.setter("Change", [f.assign("key", f.ident("value")), b"\x1a\x00"])
                menu = f.object(
                    [("", [fn])],
                    fields=[
                        f.field("key", "Int", f.integer(30)),
                        f.field("other", "Int", f.integer(31)),
                        f.field("receiver", "Sample", b"\x00"),
                        f.field("controller", "Controller", b"\x00"),
                    ],
                    properties=[setter, f.property("Other", "Int", "other")],
                )
                base = f.object([], name="SKI_ConfigBase", parent="Quest")
                controller = f.object(
                    [],
                    name="Controller",
                    parent="Quest",
                    fields=[f.field("key", "Int", f.integer(30))],
                    properties=[setter],
                )
                (candidate,) = find_keymap_calls(parse_pex(f.file([menu, base, controller])))
                self.assertEqual(
                    candidate.key_expression.kind,
                    "member"
                    if variant in {"unreachable", "exact_other", "disjoint"}
                    else "unknown",
                )

    def test_custom_setter_on_base_typed_receiver_can_modify_derived_member(self):
        f = KeymapFixture()
        write = b"\x1d" + f.ident("Change") + f.ident("receiver") + f.integer(44)
        fn = f.function(
            "OnPageReset",
            [f.assign("temp", f.ident("key")), write, f.keymap(f.ident("temp"))],
            locals_=[("temp", "Int")],
        )
        menu = f.object(
            [("", [fn])],
            parent="Intermediate",
            fields=[
                f.field("key", "Int", f.integer(30)),
                f.field("receiver", "Intermediate", b"\x00"),
            ],
        )
        base = f.object([], name="Intermediate", properties=[f.setter("Change", [b"\x1a\x00"])])
        (candidate,) = find_keymap_calls(parse_pex(f.file([menu, base])))
        self.assertEqual(candidate.key_expression.kind, "unknown")

    def test_identity_cast_and_read_only_operands_preserve_reaching_value(self):
        f = KeymapFixture()
        instructions = [
            f.assign("temp", f.integer(42)),
            b"\x0f" + f.ident("condition") + f.ident("temp") + f.integer(0),
            b"\x1d" + f.ident("OtherProperty") + f.ident("self") + f.ident("temp"),
            b"\x0e" + f.ident("temp") + f.ident("temp"),
            f.keymap(f.ident("temp")),
        ]
        expression = find_keymap_calls(f.script(instructions))[0].key_expression
        self.assertEqual((expression.kind, expression.value), ("literal", 42))

    def test_write_targets_cover_skyrim_opcode_table(self):
        # Skyrim instruction operand roles checked against Champollion's
        # PscDecompiler::createNodesForBlocks operation decoder.
        no_write = {"NOP", "JMP", "JMPT", "JMPF", "RETURN", "PROPSET"}
        second = {"CALLPARENT", "ARRAY_FINDELEMENT", "ARRAY_RFINDELEMENT"}
        third = {"CALLMETHOD", "CALLSTATIC", "PROPGET"}
        for opcode, arity in _OPCODES:
            with self.subTest(opcode=opcode):
                operands = tuple(Operand("identifier", str(index)) for index in range(arity))
                instruction = Instruction(0, opcode, operands)
                writes = [index for index in range(arity) if _writes(instruction, str(index))]
                expected = (
                    []
                    if opcode in no_write
                    else [1]
                    if opcode in second
                    else [2]
                    if opcode in third
                    else [0]
                )
                self.assertEqual(writes, expected)

    def test_array_search_clobbers_result_but_does_not_mutate_receiver(self):
        for opcode in (0x22, 0x23):
            for variant in ("local_result", "field_result", "array_receiver", "unreachable"):
                with self.subTest(opcode=opcode, variant=variant):
                    f = KeymapFixture()
                    result = (
                        "Key"
                        if variant == "field_result"
                        else "found"
                        if variant == "array_receiver"
                        else "temp"
                    )
                    search = (
                        bytes([opcode])
                        + f.ident("values")
                        + f.ident(result)
                        + f.integer(17)
                        + f.integer(0)
                    )
                    if variant == "array_receiver":
                        read = b"\x20" + f.ident("temp") + f.ident("values") + f.integer(0)
                    else:
                        read = f.assign("temp", f.ident("Key"))
                    code = [read]
                    if variant == "unreachable":
                        code.append(f.jump(2))
                    code.extend([search, f.keymap(f.ident("temp"))])
                    fn = f.function(
                        "OnPageReset", code, locals_=[("temp", "Int"), ("found", "Int")]
                    )
                    obj = f.object(
                        [("", [fn])],
                        fields=[
                            f.field("Key", "Int", f.integer(30)),
                            f.field("values", "Int[]", b"\x00"),
                        ],
                    )
                    (candidate,) = find_keymap_calls(parse_pex(f.file([obj])))
                    expected = {
                        "local_result": "unknown",
                        "field_result": "unknown",
                        "array_receiver": "array_member",
                        "unreachable": "member",
                    }[variant]
                    self.assertEqual(candidate.key_expression.kind, expected)

    def test_exact_global_get_value_int_recovers_reference_member(self):
        f = KeymapFixture()
        code = [
            f.call(23, [f.ident("GetValueInt"), f.ident("source"), f.ident("temp")], []),
            f.keymap(f.ident("temp")),
        ]
        expression = find_keymap_calls(
            f.script(code, fields=[f.field("source", "GlobalVariable", b"\x00")])
        )[0].key_expression
        self.assertEqual(expression.kind, "global_member")
        self.assertEqual(
            (expression.type, expression.declaring_script, expression.member),
            ("int", "Sample", "source"),
        )
        self.assertIsNone(expression.value)

    def test_reachable_global_setter_invalidates_saved_value_locator(self):
        for setter in ("SetValue", "SetValueInt", "Mod", "Value"):
            for variant in (
                "before",
                "after",
                "alias",
                "call_alias",
                "other_global",
                "unreachable",
                "other_type",
            ):
                with self.subTest(setter=setter, variant=variant):
                    f = KeymapFixture()
                    target = "source"
                    prefix = []
                    if variant == "alias":
                        prefix.append(f.assign("alias", f.ident("source")))
                        target = "alias"
                    elif variant == "call_alias":
                        prefix.append(
                            f.call(
                                23, [f.ident("GetGlobal"), f.ident("self"), f.ident("alias")], []
                            )
                        )
                        target = "alias"
                    elif variant in ("other_global", "other_type"):
                        target = "other" if variant == "other_global" else "unrelated"
                    read = f.call(
                        23, [f.ident("GetValueInt"), f.ident("source"), f.ident("temp")], []
                    )
                    value = f.integer(44) if setter == "SetValueInt" else b"\x04" + be("f", 44.0)
                    if setter == "Value":
                        write = b"\x1d" + f.ident(setter) + f.ident(target) + value
                    else:
                        write = f.call(
                            23, [f.ident(setter), f.ident(target), f.ident("discard")], [value]
                        )
                    keymap = f.keymap(f.ident("temp"))
                    if variant == "before":
                        code = [*prefix, write, read, keymap]
                    elif variant == "after":
                        code = [*prefix, read, keymap, write]
                    elif variant == "unreachable":
                        code = [*prefix, read, f.jump(2), write, keymap]
                    else:
                        code = [*prefix, read, write, keymap]
                    fn = f.function(
                        "OnPageReset", code, locals_=[("temp", "Int"), ("alias", "GlobalVariable")]
                    )
                    obj = f.object(
                        [("", [fn])],
                        fields=[
                            f.field(name, kind, b"\x00")
                            for name, kind in (
                                ("source", "GlobalVariable"),
                                ("other", "GlobalVariable"),
                                ("unrelated", "Controller"),
                            )
                        ],
                    )
                    # The unrelated Controller and menu are proven distinct
                    # branches of the Quest hierarchy, not just named types.
                    base = f.object([], name="SKI_ConfigBase", parent="Quest")
                    controller = f.object([], name="Controller", parent="Quest")
                    (candidate,) = find_keymap_calls(parse_pex(f.file([obj, base, controller])))
                    expected = (
                        "global_member" if variant in ("unreachable", "other_type") else "unknown"
                    )
                    self.assertEqual(candidate.key_expression.kind, expected)

    def test_global_float_get_value_then_int_cast_recovers_reference_member(self):
        f = KeymapFixture()
        code = [
            f.call(23, [f.ident("GetValue"), f.ident("source"), f.ident("raw")], []),
            b"\x0e" + f.ident("temp") + f.ident("raw"),
            f.keymap(f.ident("temp")),
        ]
        fn = f.function("OnPageReset", code, locals_=[("raw", "Float"), ("temp", "Int")])
        obj = f.object([("", [fn])], fields=[f.field("source", "GlobalVariable", b"\x00")])
        expression = find_keymap_calls(parse_pex(f.file([obj])))[0].key_expression
        self.assertEqual(
            (expression.kind, expression.type, expression.member),
            ("global_member", "int", "source"),
        )

    def test_custom_get_value_int_does_not_become_a_global(self):
        f = KeymapFixture()
        code = [
            f.call(23, [f.ident("GetValueInt"), f.ident("source"), f.ident("temp")], []),
            f.keymap(f.ident("temp")),
        ]
        expression = find_keymap_calls(
            f.script(code, fields=[f.field("source", "Unrelated", b"\x00")])
        )[0].key_expression
        self.assertEqual(expression.kind, "unknown")
        self.assertEqual(expression.reason, "unresolved CALLMETHOD Unrelated.GetValueInt")

    def test_custom_native_api_retains_static_call_target_as_unresolved(self):
        f = KeymapFixture()
        code = [
            f.call(25, [f.ident("CustomApi"), f.ident("GetKey"), f.ident("temp")], []),
            f.keymap(f.ident("temp")),
        ]
        expression = find_keymap_calls(f.script(code))[0].key_expression
        self.assertEqual(expression.kind, "unknown")
        self.assertEqual(expression.reason, "unresolved CALLSTATIC CustomApi.GetKey")

    def test_false_string_marker_and_unrelated_receiver_excluded(self):
        f = KeymapFixture()
        f.ref("AddKeyMapOption")
        self.assertEqual(find_keymap_calls(f.script([b"\x1a\x00"])), ())
        f = KeymapFixture()
        self.assertEqual(
            find_keymap_calls(f.script([f.keymap(f.integer(30))], parent="Unrelated")), ()
        )

    def test_static_class_and_papyrus_receiver_verified(self):
        f = KeymapFixture()
        code = [
            f.call(
                25, [f.ident("Input"), f.ident("IsKeyPressed"), f.ident("dst")], [f.integer(32)]
            ),
            f.call(
                25, [f.ident("Unrelated"), f.ident("IsKeyPressed"), f.ident("dst")], [f.integer(29)]
            ),
            f.call(24, [f.ident("RegisterForKey"), f.ident("dst")], [f.integer(33)]),
            f.call(
                25, [f.ident("Input"), f.ident("GetNthKeyPressed"), f.ident("dst")], [f.integer(2)]
            ),
        ]
        polling, registration, nth = find_keymap_calls(f.script(code, parent="Quest"))
        self.assertEqual(
            (polling.callee_class, polling.kind, polling.key_expression.value),
            ("Input", "poll", 32),
        )
        self.assertEqual(
            (registration.callee_class, registration.kind, registration.key_expression.value),
            ("Form", "registration", 33),
        )
        self.assertEqual(nth.kind, "poll")
        self.assertEqual(nth.key_expression.kind, "unknown")

    def test_keymap_state_token_and_update_arguments(self):
        f = KeymapFixture()
        code = [
            f.call(
                23,
                [f.ident("AddKeyMapOptionST"), f.ident("self"), f.ident("dst")],
                [f.text("OptionState"), f.text("$Label"), f.integer(30), f.integer(0)],
            ),
            f.call(
                23,
                [f.ident("SetKeyMapOptionValueST"), f.ident("self"), f.ident("dst")],
                [f.integer(31), f.boolean(False), f.text("OptionState")],
            ),
        ]
        declaration, update = find_keymap_calls(f.script(code))
        self.assertEqual((declaration.state_token, declaration.label), ("OptionState", "$Label"))
        self.assertEqual(
            (update.kind, update.state_token, update.key_expression.value),
            ("keymap_update", "OptionState", 31),
        )

    def test_branch_equal_and_conflicting_values(self):
        for alternative, expected in ((30, 30), (32, None)):
            f = KeymapFixture()
            instructions = [
                f.jump_if(3),
                f.assign("temp", f.integer(30)),
                f.jump(2),
                f.assign("temp", f.integer(alternative)),
                f.keymap(f.ident("temp")),
            ]
            (candidate,) = find_keymap_calls(f.script(instructions))
            self.assertEqual(candidate.key_expression.value, expected)
            if expected is None:
                self.assertEqual(candidate.key_expression.kind, "unknown")

    def test_unassigned_branch_call_return_and_budget_are_unresolved(self):
        f = KeymapFixture()
        instructions = [
            f.jump_if(2),
            f.assign("temp", f.integer(30)),
            f.keymap(f.ident("temp")),
            f.call(23, [f.ident("CalculateKey"), f.ident("self"), f.ident("temp")], []),
            f.keymap(f.ident("temp")),
        ]
        candidates = find_keymap_calls(f.script(instructions))
        self.assertTrue(all(candidate.key_expression.kind == "unknown" for candidate in candidates))
        with patch("keybind_manager.parsers.pex_keymaps.MAX_DEF_USE_STATES", 1):
            candidates = find_keymap_calls(f.script(instructions))
            self.assertTrue(
                all(candidate.key_expression.kind == "unknown" for candidate in candidates)
            )

    def test_malformed_jump_graph_rejects_call_analysis(self):
        f = KeymapFixture()
        script = f.script([f.jump(20), f.keymap(f.integer(30))])
        from keybind_manager.parsers.pex import PexError

        with self.assertRaises(PexError):
            find_keymap_calls(script)

    def test_metadata_budget_fails_closed(self):
        from keybind_manager.parsers.pex import PexError

        with patch("keybind_manager.parsers.pex_keymaps.MAX_METADATA_WORK", 1):
            with self.assertRaises(PexError):
                find_keymap_calls(parse_pex(sample_file()))

    def test_shadowed_state_method_not_attributed_to_skyui(self):
        f = KeymapFixture()
        override = f.function("AddKeyMapOption", [])
        script = f.script([f.keymap(f.integer(30))], functions=(("Alternate", [override]),))
        self.assertEqual(find_keymap_calls(script), ())
        f = KeymapFixture()
        call = f.call(
            24,
            [f.ident("AddKeyMapOption"), f.ident("dst")],
            [f.text("Base"), f.integer(31), f.integer(0)],
        )
        override = f.function("AddKeyMapOption", [])
        script = f.script([call], functions=(("Alternate", [override]),))
        self.assertEqual(find_keymap_calls(script)[0].key_expression.value, 31)

    def test_inherited_auto_property_getter_resolves_exact_declaring_member(self):
        ancestor = PexFixture()
        base = parse_pex(
            ancestor.file(
                [
                    ancestor.object(
                        [],
                        name="Intermediate",
                        fields=[ancestor.field("::Key_var", "Int", ancestor.integer(-1))],
                        properties=[ancestor.property("Key", "Int", "::Key_var")],
                    )
                ]
            )
        ).objects[0]
        f = KeymapFixture()
        property_get = b"\x1c" + f.ident("Key") + f.ident("self") + f.ident("temp")
        script = f.script([property_get, f.keymap(f.ident("temp"))], parent="Intermediate")
        self.assertFalse(find_keymap_calls(script))
        (candidate,) = find_keymap_calls(script, ancestors={"Intermediate": base})
        self.assertEqual(candidate.key_expression.kind, "member")
        self.assertEqual(candidate.key_expression.declaring_script, "Intermediate")
        self.assertEqual(candidate.key_expression.member, "::Key_var")

    def test_typed_cross_script_auto_property_resolves_reference_and_member(self):
        target = PexFixture()
        target_object = parse_pex(
            target.file(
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
        ).objects[0]
        f = KeymapFixture()
        get = b"\x1c" + f.ident("Key") + f.ident("controller") + f.ident("temp")
        script = f.script(
            [get, f.keymap(f.ident("temp"))],
            fields=[f.field("controller", "Controller", b"\x00")],
        )
        self.assertEqual(find_keymap_calls(script)[0].key_expression.kind, "unknown")
        expression = find_keymap_calls(script, ancestors={"Controller": target_object})[
            0
        ].key_expression
        self.assertEqual(expression.kind, "reference_member")
        self.assertEqual(expression.receiver_script, "Controller")
        self.assertEqual(expression.receiver_declaring_script, "Sample")
        self.assertEqual(expression.receiver_member, "controller")
        self.assertEqual(expression.declaring_script, "Controller")
        self.assertEqual(expression.member, "::Key_var")

    def test_cross_script_property_write_invalidates_copied_reference_member(self):
        target = PexFixture()
        target_object = parse_pex(
            target.file(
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
        ).objects[0]
        f = KeymapFixture()
        get = b"\x1c" + f.ident("Key") + f.ident("controller") + f.ident("temp")
        write = b"\x1d" + f.ident("Key") + f.ident("controller") + f.integer(44)
        script = f.script(
            [get, write, f.keymap(f.ident("temp"))],
            fields=[f.field("controller", "Controller", b"\x00")],
        )
        (candidate,) = find_keymap_calls(script, ancestors={"Controller": target_object})
        self.assertEqual(candidate.key_expression.kind, "unknown")

    def test_pure_custom_getter_returning_member_resolves_reference(self):
        target = KeymapFixture()
        getter = target.getter("Key", [b"\x1a" + target.ident("hidden")])
        target_obj = target.object(
            [],
            name="Controller",
            parent="Quest",
            fields=[target.field("hidden", "Int", target.integer(-1))],
            properties=[getter],
        )
        target_obj = parse_pex(target.file([target_obj])).objects[0]
        f = KeymapFixture()
        read = b"\x1c" + f.ident("Key") + f.ident("controller") + f.ident("temp")
        script = f.script(
            [read, f.keymap(f.ident("temp"))], fields=[f.field("controller", "Controller", b"\x00")]
        )
        expression = find_keymap_calls(script, ancestors={"Controller": target_obj})[
            0
        ].key_expression
        self.assertEqual(expression.kind, "reference_member")
        self.assertEqual((expression.member, expression.receiver_member), ("hidden", "controller"))

    def test_custom_getter_side_effect_may_change_saved_member(self):
        for variant in ("write", "stable", "auto", "recursive", "empty", "unreachable"):
            with self.subTest(variant=variant):
                f = KeymapFixture()
                read = b"\x1c" + f.ident("Change") + f.ident("self") + f.ident("unused")
                code = [f.assign("temp", f.ident("key"))]
                if variant == "unreachable":
                    code.append(f.jump(2))
                code.extend([read, f.keymap(f.ident("temp"))])
                fn = f.function("OnPageReset", code, locals_=[("temp", "Int"), ("unused", "Int")])
                ret = b"\x1a" + f.integer(0)
                getter_code = {
                    "stable": [ret],
                    "recursive": [read, ret],
                    "empty": [],
                }.get(variant, [f.assign("key", f.integer(44)), ret])
                prop = (
                    f.property("Change", "Int", "other")
                    if variant == "auto"
                    else f.getter("Change", getter_code, locals_=[("unused", "Int")])
                )
                obj = f.object(
                    [("", [fn])],
                    fields=[f.field(name, "Int", f.integer(30)) for name in ("key", "other")],
                    properties=[prop],
                )
                (candidate,) = find_keymap_calls(parse_pex(f.file([obj])))
                expected = "member" if variant in ("stable", "auto", "unreachable") else "unknown"
                self.assertEqual(candidate.key_expression.kind, expected)

    def test_custom_getter_returning_global_property_cast_resolves_reference(self):
        target = KeymapFixture()
        code = [
            b"\x1c" + target.ident("value") + target.ident("source") + target.ident("raw"),
            b"\x0e" + target.ident("result") + target.ident("raw"),
            b"\x1a" + target.ident("result"),
        ]
        getter = target.getter("Key", code, locals_=[("raw", "Float"), ("result", "Int")])
        target_obj = target.object(
            [],
            name="Controller",
            parent="Quest",
            fields=[target.field("source", "GlobalVariable", b"\x00")],
            properties=[getter],
        )
        target_obj = parse_pex(target.file([target_obj])).objects[0]
        f = KeymapFixture()
        read = b"\x1c" + f.ident("Key") + f.ident("controller") + f.ident("temp")
        script = f.script(
            [read, f.keymap(f.ident("temp"))], fields=[f.field("controller", "Controller", b"\x00")]
        )
        expression = find_keymap_calls(script, ancestors={"Controller": target_obj})[
            0
        ].key_expression
        self.assertEqual(expression.kind, "reference_global_member")
        self.assertEqual((expression.declaring_script, expression.member), ("Controller", "source"))
        self.assertEqual(
            (expression.receiver_script, expression.receiver_member), ("Controller", "controller")
        )

    def test_custom_getter_with_state_write_stays_unresolved(self):
        target = KeymapFixture()
        code = [target.assign("hidden", target.integer(42)), b"\x1a" + target.ident("hidden")]
        getter = target.getter("Key", code)
        target_obj = target.object(
            [],
            name="Controller",
            parent="Quest",
            fields=[target.field("hidden", "Int", target.integer(-1))],
            properties=[getter],
        )
        target_obj = parse_pex(target.file([target_obj])).objects[0]
        f = KeymapFixture()
        read = b"\x1c" + f.ident("Key") + f.ident("controller") + f.ident("temp")
        script = f.script(
            [read, f.keymap(f.ident("temp"))], fields=[f.field("controller", "Controller", b"\x00")]
        )
        expression = find_keymap_calls(script, ancestors={"Controller": target_obj})[
            0
        ].key_expression
        self.assertEqual(expression.kind, "unknown")

    def test_cross_receiver_local_with_conflicting_assignments_stays_unresolved(self):
        target = PexFixture()
        target_object = parse_pex(
            target.file(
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
        ).objects[0]
        f = KeymapFixture()
        get = b"\x1c" + f.ident("Key") + f.ident("receiver") + f.ident("temp")
        code = [
            f.jump_if(3),
            f.assign("receiver", f.ident("first")),
            f.jump(2),
            f.assign("receiver", f.ident("second")),
            get,
            f.keymap(f.ident("temp")),
        ]
        func = f.function(
            "OnPageReset",
            code,
            params=(("cond", "Bool"),),
            locals_=(("receiver", "Controller"), ("temp", "Int")),
        )
        script = parse_pex(
            f.file(
                [
                    f.object(
                        [("", [func])],
                        fields=[
                            f.field("first", "Controller", b"\x00"),
                            f.field("second", "Controller", b"\x00"),
                        ],
                    )
                ]
            )
        )
        expression = find_keymap_calls(script, ancestors={"Controller": target_object})[
            0
        ].key_expression
        self.assertEqual(expression.kind, "unknown")

    def test_int_array_key_requires_typed_member_and_literal_index(self):
        f = KeymapFixture()
        get = b"\x20" + f.ident("temp") + f.ident("keys") + f.integer(2)
        script = f.script(
            [get, f.keymap(f.ident("temp"))], fields=[f.field("keys", "Int[]", b"\x00")]
        )
        expression = find_keymap_calls(script)[0].key_expression
        self.assertEqual(expression.kind, "array_member")
        self.assertEqual((expression.member, expression.array_index), ("keys", 2))
        f = KeymapFixture()
        get = b"\x20" + f.ident("temp") + f.ident("keys") + f.ident("index")
        script = f.script(
            [get, f.keymap(f.ident("temp"))],
            fields=[f.field("keys", "Int[]", b"\x00"), f.field("index", "Int", f.integer(2))],
        )
        self.assertEqual(find_keymap_calls(script)[0].key_expression.kind, "unknown")

    def test_array_element_write_invalidates_copied_member_locator(self):
        f = KeymapFixture()
        get = b"\x20" + f.ident("temp") + f.ident("keys") + f.integer(2)
        set_ = b"\x21" + f.ident("keys") + f.integer(2) + f.integer(44)
        script = f.script(
            [get, set_, f.keymap(f.ident("temp"))],
            fields=[f.field("keys", "Int[]", b"\x00")],
        )
        (candidate,) = find_keymap_calls(script)
        self.assertEqual(candidate.key_expression.kind, "unknown")

    def test_array_local_alias_mutation_invalidates_copied_member_locator(self):
        for aliases in (("alias",), ("alias", "second")):
            with self.subTest(aliases=aliases):
                f = KeymapFixture()
                code = [f.assign(aliases[0], f.ident("keys"))]
                code.extend(f.assign(dst, f.ident(src)) for dst, src in zip(aliases[1:], aliases))
                code.extend(
                    [
                        b"\x20" + f.ident("temp") + f.ident("keys") + f.integer(0),
                        b"\x21" + f.ident(aliases[-1]) + f.integer(0) + f.integer(44),
                        f.keymap(f.ident("temp")),
                    ]
                )
                fn = f.function(
                    "OnPageReset", code, locals_=[("temp", "Int"), *((a, "Int[]") for a in aliases)]
                )
                obj = f.object([("", [fn])], fields=[f.field("keys", "Int[]", b"\x00")])
                (candidate,) = find_keymap_calls(parse_pex(f.file([obj])))
                self.assertEqual(candidate.key_expression.kind, "unknown")

    def test_array_member_alias_mutation_invalidates_saved_locator(self):
        for variant in ("assigned", "stored", "call_argument", "unreachable"):
            with self.subTest(variant=variant):
                f = KeymapFixture()
                code = []
                if variant == "assigned":
                    code.append(f.assign("Alias", f.ident("keys")))
                code.append(b"\x20" + f.ident("temp") + f.ident("keys") + f.integer(0))
                if variant == "unreachable":
                    code.append(f.jump(2))
                if variant == "call_argument":
                    code.append(
                        f.call(
                            23,
                            [f.ident("Mutate"), f.ident("self"), f.ident("dst")],
                            [f.ident("Alias")],
                        )
                    )
                else:
                    code.append(b"\x21" + f.ident("Alias") + f.integer(0) + f.integer(44))
                code.append(f.keymap(f.ident("temp")))
                script = f.script(
                    code, fields=[f.field(name, "Int[]", b"\x00") for name in ("keys", "Alias")]
                )
                (candidate,) = find_keymap_calls(script)
                self.assertEqual(
                    candidate.key_expression.kind,
                    "array_member" if variant == "unreachable" else "unknown",
                )

    def test_array_parameter_can_share_saved_member_unless_reassigned(self):
        for fresh in (False, True):
            with self.subTest(fresh=fresh):
                f = KeymapFixture()
                code = []
                if fresh:
                    code.append(b"\x1e" + f.ident("alias") + f.integer(1))
                code.extend(
                    [
                        b"\x20" + f.ident("temp") + f.ident("keys") + f.integer(0),
                        b"\x21" + f.ident("alias") + f.integer(0) + f.integer(44),
                        f.keymap(f.ident("temp")),
                    ]
                )
                fn = f.function(
                    "OnPageReset", code, params=[("alias", "Int[]")], locals_=[("temp", "Int")]
                )
                obj = f.object([("", [fn])], fields=[f.field("keys", "Int[]", b"\x00")])
                (candidate,) = find_keymap_calls(parse_pex(f.file([obj])))
                self.assertEqual(
                    candidate.key_expression.kind, "array_member" if fresh else "unknown"
                )

    def test_array_alias_on_only_one_reachable_path_is_unresolved(self):
        f = KeymapFixture()
        code = [
            f.jump_if(3),
            f.assign("alias", f.ident("keys")),
            f.jump(2),
            f.assign("alias", f.ident("other")),
            b"\x20" + f.ident("temp") + f.ident("keys") + f.integer(0),
            b"\x21" + f.ident("alias") + f.integer(0) + f.integer(44),
            f.keymap(f.ident("temp")),
        ]
        fn = f.function(
            "OnPageReset",
            code,
            params=[("cond", "Bool")],
            locals_=[("temp", "Int"), ("alias", "Int[]")],
        )
        obj = f.object(
            [("", [fn])], fields=[f.field(x, "Int[]", b"\x00") for x in ("keys", "other")]
        )
        (candidate,) = find_keymap_calls(parse_pex(f.file([obj])))
        self.assertEqual(candidate.key_expression.kind, "unknown")

    def test_array_alias_from_loop_backedge_can_mutate_at_function_entry(self):
        f = KeymapFixture()
        code = [
            b"\x21" + f.ident("alias") + f.integer(0) + f.integer(44),
            f.assign("alias", f.ident("keys")),
            b"\x20" + f.ident("temp") + f.ident("keys") + f.integer(0),
            f.keymap(f.ident("temp")),
            f.jump_if(-4),
        ]
        fn = f.function(
            "OnPageReset",
            code,
            params=[("cond", "Bool")],
            locals_=[("temp", "Int"), ("alias", "Int[]")],
        )
        obj = f.object([("", [fn])], fields=[f.field("keys", "Int[]", b"\x00")])
        (candidate,) = find_keymap_calls(parse_pex(f.file([obj])))
        self.assertEqual(candidate.key_expression.kind, "unknown")

    def test_array_alias_of_typed_receiver_property_may_share_current_member(self):
        f = KeymapFixture()
        code = [
            b"\x1c" + f.ident("Keys") + f.ident("receiver") + f.ident("alias"),
            b"\x20" + f.ident("temp") + f.ident("::Keys_var") + f.integer(0),
            b"\x21" + f.ident("alias") + f.integer(0) + f.integer(44),
            f.keymap(f.ident("temp")),
        ]
        fn = f.function("OnPageReset", code, locals_=[("temp", "Int"), ("alias", "Int[]")])
        obj = f.object(
            [("", [fn])],
            fields=[
                f.field("::Keys_var", "Int[]", b"\x00"),
                f.field("receiver", "Sample", b"\x00"),
            ],
            properties=[f.property("Keys", "Int[]", "::Keys_var")],
        )
        (candidate,) = find_keymap_calls(parse_pex(f.file([obj])))
        self.assertEqual(candidate.key_expression.kind, "unknown")

    def test_distinct_array_property_can_share_saved_member(self):
        f = KeymapFixture()
        code = [
            b"\x1c" + f.ident("Other") + f.ident("receiver") + f.ident("alias"),
            b"\x20" + f.ident("temp") + f.ident("keys") + f.integer(0),
            b"\x21" + f.ident("alias") + f.integer(0) + f.integer(44),
            f.keymap(f.ident("temp")),
        ]
        fn = f.function("OnPageReset", code, locals_=[("temp", "Int"), ("alias", "Int[]")])
        obj = f.object(
            [("", [fn])],
            fields=[
                f.field("keys", "Int[]", b"\x00"),
                f.field("::Other_var", "Int[]", b"\x00"),
                f.field("receiver", "Sample", b"\x00"),
            ],
            properties=[f.property("Other", "Int[]", "::Other_var")],
        )
        (candidate,) = find_keymap_calls(parse_pex(f.file([obj])))
        self.assertEqual(candidate.key_expression.kind, "unknown")

    def test_array_alias_requires_proven_separate_identity_or_unreachable_mutation(self):
        for variant in ("other_field", "reassigned_field", "fresh", "unreachable"):
            with self.subTest(variant=variant):
                f = KeymapFixture()
                code = [f.assign("alias", f.ident("other" if variant == "other_field" else "keys"))]
                if variant == "reassigned_field":
                    code.append(f.assign("alias", f.ident("other")))
                elif variant == "fresh":
                    code.append(b"\x1e" + f.ident("alias") + f.integer(1))
                code.append(b"\x20" + f.ident("temp") + f.ident("keys") + f.integer(0))
                if variant == "unreachable":
                    code.append(f.jump(2))
                code.extend(
                    [
                        b"\x21" + f.ident("alias") + f.integer(0) + f.integer(44),
                        f.keymap(f.ident("temp")),
                    ]
                )
                fn = f.function("OnPageReset", code, locals_=[("temp", "Int"), ("alias", "Int[]")])
                obj = f.object(
                    [("", [fn])], fields=[f.field(x, "Int[]", b"\x00") for x in ("keys", "other")]
                )
                (candidate,) = find_keymap_calls(parse_pex(f.file([obj])))
                self.assertEqual(
                    candidate.key_expression.kind,
                    "array_member" if variant in {"fresh", "unreachable"} else "unknown",
                )

    def test_call_produced_array_alias_may_mutate_saved_member(self):
        for opcode in (23, 24, 25):
            for variant in ("direct", "transitive", "reassigned", "unreachable", "unused"):
                with self.subTest(opcode=opcode, variant=variant):
                    f = KeymapFixture()
                    operands = {
                        23: [f.ident("GetKeys"), f.ident("self"), f.ident("alias")],
                        24: [f.ident("GetKeys"), f.ident("alias")],
                        25: [f.ident("Library"), f.ident("GetKeys"), f.ident("alias")],
                    }
                    code = [
                        f.call(opcode, operands[opcode], []),
                        b"\x20" + f.ident("temp") + f.ident("keys") + f.integer(0),
                    ]
                    target = "alias"
                    if variant == "transitive":
                        code.append(f.assign("second", f.ident("alias")))
                        target = "second"
                    if variant == "reassigned":
                        code.append(b"\x1e" + f.ident("alias") + f.integer(1))
                    if variant == "unreachable":
                        code.append(f.jump(2))
                    if variant != "unused":
                        code.append(b"\x21" + f.ident(target) + f.integer(0) + f.integer(44))
                    code.append(f.keymap(f.ident("temp")))
                    fn = f.function(
                        "OnPageReset",
                        code,
                        locals_=[("temp", "Int"), ("alias", "Int[]"), ("second", "Int[]")],
                    )
                    obj = f.object([("", [fn])], fields=[f.field("keys", "Int[]", b"\x00")])
                    (candidate,) = find_keymap_calls(parse_pex(f.file([obj])))
                    expected = "unknown" if variant in {"direct", "transitive"} else "array_member"
                    self.assertEqual(candidate.key_expression.kind, expected)

    def test_call_argument_array_alias_may_mutate_saved_member(self):
        for opcode in (23, 24, 25):
            for variant in (
                "direct",
                "transitive",
                "returned",
                "unrelated",
                "reassigned",
                "unreachable",
                "scalar",
            ):
                with self.subTest(opcode=opcode, variant=variant):
                    f = KeymapFixture()
                    operands = {
                        23: [f.ident("Mutate"), f.ident("self"), f.ident("dst")],
                        24: [f.ident("Mutate"), f.ident("dst")],
                        25: [f.ident("Library"), f.ident("Mutate"), f.ident("dst")],
                    }
                    target = "keys" if variant == "direct" else "alias"
                    code = []
                    if variant == "returned":
                        code.append(
                            f.call(23, [f.ident("GetKeys"), f.ident("self"), f.ident("alias")], [])
                        )
                    else:
                        source = "other" if variant == "unrelated" else "keys"
                        code.append(f.assign("alias", f.ident(source)))
                    if variant == "transitive":
                        code.append(f.assign("second", f.ident("alias")))
                        target = "second"
                    if variant == "reassigned":
                        code.append(b"\x1e" + f.ident("alias") + f.integer(1))
                    if variant == "scalar":
                        target = "temp"
                    code.append(b"\x20" + f.ident("temp") + f.ident("keys") + f.integer(0))
                    if variant == "unreachable":
                        code.append(f.jump(2))
                    code.extend(
                        [
                            f.call(opcode, operands[opcode], [f.ident(target)]),
                            f.keymap(f.ident("temp")),
                        ]
                    )
                    fn = f.function(
                        "OnPageReset",
                        code,
                        locals_=[("temp", "Int"), ("alias", "Int[]"), ("second", "Int[]")],
                    )
                    obj = f.object(
                        [("", [fn])],
                        fields=[f.field(x, "Int[]", b"\x00") for x in ("keys", "other")],
                    )
                    (candidate,) = find_keymap_calls(parse_pex(f.file([obj])))
                    expected = (
                        "unknown"
                        if variant in {"direct", "transitive", "returned", "unrelated"}
                        else "array_member"
                    )
                    self.assertEqual(candidate.key_expression.kind, expected)

    def test_unreachable_call_and_wrong_signature_are_not_classified(self):
        f = KeymapFixture()
        wrong = f.call(23, [f.ident("AddKeyMapOption"), f.ident("self"), f.ident("dst")], [])
        script = f.script([f.jump(2), f.keymap(f.integer(33)), wrong])
        self.assertFalse(find_keymap_calls(script))

    def test_duplicate_local_declarations_cannot_fall_back_to_member(self):
        f = KeymapFixture()
        function = f.function(
            "Run",
            [f.keymap(f.ident("temp"))],
            locals_=(("temp", "Int"), ("temp", "Int")),
        )
        script = parse_pex(
            f.file([f.object([("", [function])], fields=[f.field("temp", "Int", f.integer(32))])])
        )
        (candidate,) = find_keymap_calls(script)
        self.assertEqual(candidate.key_expression.kind, "unknown")


class TestLoosePexPilot(unittest.TestCase):
    def test_cross_reference_loads_exact_winning_target_script(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            mods = base / "mods"
            for name in ("Interface", "Controller Patch", "Controller Original"):
                (mods / name / "Scripts").mkdir(parents=True)
            f = KeymapFixture()
            get = b"\x1c" + f.ident("Key") + f.ident("controller") + f.ident("temp")
            fn = f.function(
                "OnPageReset", [get, f.keymap(f.ident("temp"))], locals_=(("temp", "Int"),)
            )
            data = f.file(
                [f.object([("", [fn])], fields=[f.field("controller", "Controller", b"\x00")])]
            )
            (mods / "Interface" / "Scripts" / "Sample.pex").write_bytes(data)
            for name, member in (
                ("Controller Patch", "CurrentKey"),
                ("Controller Original", "OldKey"),
            ):
                target = PexFixture()
                data = target.file(
                    [
                        target.object(
                            [],
                            name="Controller",
                            parent="Quest",
                            fields=[target.field(member, "Int", target.integer(-1))],
                            properties=[target.property("Key", "Int", member)],
                        )
                    ]
                )
                (mods / name / "Scripts" / "Controller.pex").write_bytes(data)
            modlist = base / "modlist.txt"
            modlist.write_text(
                "+Interface\n+Controller Patch\n+Controller Original\n", encoding="utf-8"
            )
            (site,) = scan_loose_candidates(modlist, mods, {"Interface"})["sites"]
            self.assertEqual(site["key_expression"]["kind"], "reference_member")
            self.assertEqual(site["key_expression"]["member"], "CurrentKey")
            self.assertEqual(site["receiver_winning_provider"], "Controller Patch")

    def test_output_rejects_mod_sources_and_existing_aliases(self):
        import os

        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            mods = base / "mods"
            mods.mkdir()
            source = mods / "sample.pex"
            source.write_bytes(sample_file())
            with self.assertRaises(ValueError):
                _output_path(source, mods)
            with self.assertRaises(ValueError):
                _output_path(mods / "new.json", mods)
            existing = base / "old.json"
            existing.write_text("unrelated")
            with self.assertRaises(ValueError):
                _output_path(existing, mods)
            alias = base / "alias.json"
            try:
                os.link(source, alias)
            except OSError:
                pass
            else:
                with self.assertRaises(ValueError):
                    _output_path(alias, mods)
            symlink = base / "symlink.json"
            try:
                symlink.symlink_to(source)
            except OSError:
                pass
            else:
                with self.assertRaises(ValueError):
                    _output_path(symlink, mods)
            self.assertEqual(_output_path(base / "new.json", mods), (base / "new.json").resolve())
            self.assertEqual(source.read_bytes(), sample_file())

    def test_loose_winner_precedence_and_original_association_kept_separate(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            mods = base / "mods"
            for name in ("Override", "Original"):
                scripts = mods / name / "Scripts"
                scripts.mkdir(parents=True)
                if name == "Override":
                    data = sample_file()
                else:
                    f = PexFixture()
                    data = f.file([f.object([], name="Sample")])
                (scripts / "Sample.pex").write_bytes(data)
            modlist = base / "modlist.txt"
            modlist.write_text("+Override\n+Original\n", encoding="utf-8")
            report = scan_loose_candidates(modlist, mods, {"Original"})
            summary = report["summary"]
            self.assertEqual(summary["candidate_scripts"], 1)
            self.assertEqual(summary["parsed_scripts"], 1)
            self.assertEqual(summary["winning_provider_outside_candidate_origins"], 1)
            self.assertEqual(summary["calls_by_kind"], {"keymap": 1})
            self.assertEqual(summary["original_candidate_associations_by_kind"], {"keymap": 1})
            self.assertEqual(summary["winning_candidate_mods_by_kind"], {})
            (site,) = report["sites"]
            self.assertEqual(site["winning_provider"], "Override")
            self.assertEqual(site["original_candidates"], ["Original"])
            self.assertEqual(site["key_expression"]["member"], "::SomeKey_var")
