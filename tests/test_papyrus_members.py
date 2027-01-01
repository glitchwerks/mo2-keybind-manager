"""Synthetic Papyrus instance data for exact, batched ESS member lookup."""

import tracemalloc
import unittest
from pathlib import Path
from struct import pack, pack_into
from unittest.mock import patch

from keybind_manager.parsers import save_keys
from keybind_manager.parsers.ess import Reader, Save, read_save

from .helpers import TempTree
from .test_plugin_defaults import string
from .test_save_keys import save_bytes

FORM = 0x01000D6A
OTHER_FORM = 0xFE002800


def papyrus_save(
    definitions, instances, data, *, forms=(FORM, OTHER_FORM), arrays=(), references=()
) -> Save:
    """Build just the Papyrus block, FormID array and plugin context."""
    strings = [b""]

    def index(name):
        raw = name.encode()
        if raw not in strings:
            strings.append(raw)
        return strings.index(raw)

    definitions_blob = pack("<I", len(definitions))
    for script, parent, fields in definitions:
        definitions_blob += pack("<3I", index(script), index(parent), len(fields))
        definitions_blob += b"".join(
            pack("<2I", index(member), index(kind)) for member, kind in fields
        )
    instances_blob = pack("<I", len(instances))
    for eid, script, ref in instances:
        instances_blob += pack("<QII", eid, index(script), 0) + ref.to_bytes(3, "big") + b"\0"
    data_blob = b""
    for eid, values in data:
        data_blob += pack("<QBIIII", eid, 4, 0, 0, 0, len(values))
        for kind, value in values:
            if kind == 1:
                type_, target = value
                data_blob += pack("<BIQ", kind, index(type_), target)
            elif kind == 2 and isinstance(value, str):
                data_blob += pack("<BI", kind, index(value))
            elif kind == 13:
                data_blob += pack("<BQ", kind, value)
            else:
                data_blob += pack("<Bi", kind, value)
    array_headers = pack("<I", len(arrays))
    array_data = b""
    for eid, kind, values in arrays:
        array_headers += pack("<QB", eid, kind)
        if kind in (1, 7):
            array_headers += pack("<I", index("ObjectReference"))
        array_headers += pack("<I", len(values))
        array_data += pack("<Q", eid)
        array_data += b"".join(pack("<Bi", variable_kind, value) for variable_kind, value in values)
    reference_headers = pack("<I", len(references))
    reference_data = b""
    for eid, script in references:
        reference_headers += pack("<QI", eid, index(script))
        reference_data += pack("<QBIII", eid, 0, 0, 0, 0)
    header = pack("<HI", 2, len(strings)) + b"".join(map(string, strings))
    # refs, arrays, runtime and active scripts precede the instance data.
    papyrus = (
        header
        + definitions_blob
        + instances_blob
        + reference_headers
        + array_headers
        + pack("<2I", 0, 0)
        + data_blob
        + reference_data
        + array_data
    )
    return Save({}, memoryview(b"".join(pack("<I", f) for f in forms)), memoryview(papyrus))


def corrupt_papyrus_index(source: Save, offset: int) -> Save:
    raw = bytearray(source.papyrus)
    pack_into("<I", raw, offset, 0xFFFFFFFF)
    return Save(source.plugins, source.forms, memoryview(raw), source.globals)


def invalid_instance_name(source: Save) -> Save:
    reader = Reader(source.papyrus)
    save_keys._definitions(reader)
    reader.uint()
    return corrupt_papyrus_index(source, reader.pos + 8)


def query(form=FORM, script="Leaf", declaring="Leaf", member="::Key_var"):
    return save_keys.MemberQuery(form, script, declaring, member)


def example_save():
    definitions = [
        ("Base", "", [("::Key_var", "Int"), ("BaseExtra", "String")]),
        ("Middle", "Base", [("MiddleKey", "Int")]),
        ("Leaf", "Middle", [("::Key_var", "Int"), ("NotInt", "Float")]),
        ("Separate", "", [("::Key_var", "Int")]),
    ]
    instances = [(10, "Leaf", 1), (20, "Leaf", 2), (30, "Separate", 1)]
    # Instance records are deliberately out of header order. Inherited members
    # precede the declaring child's own fields in each instance.
    data = [
        (30, [(3, 999)]),
        (20, [(3, 11), (2, 0), (3, 12), (3, 13), (4, 0)]),
        (10, [(3, 21), (2, 0), (3, 22), (3, -1), (4, 0)]),
    ]
    return papyrus_save(definitions, instances, data)


class TestPapyrusMembers(unittest.TestCase):
    def test_default_refid_resolves_exact_static_form_for_member_and_reference(self):
        definitions = [
            ("Receiver", "", [("Control", "Controller")]),
            ("Controller", "", [("Key", "Int")]),
        ]
        saved = papyrus_save(
            definitions,
            [(10, "Receiver", 0x400014), (20, "Controller", 0x400123)],
            [(10, [(1, ("Controller", 20))]), (20, [(3, 38)])],
        )
        saved.plugins[b"skyrim.esm"] = 0
        receiver = save_keys.MemberQuery(0x14, "Receiver", "Receiver", "Control", "Controller")
        member = save_keys.MemberQuery(0x123, "Controller", "Controller", "Key")
        self.assertEqual(saved.resolve(0x400014), 0x14)
        self.assertEqual(
            save_keys.script_static_forms(saved, ["Receiver", "Controller"]),
            {"Receiver": (0x14,), "Controller": (0x123,)},
        )
        values = save_keys.read_typed_members(saved, [receiver, member])
        self.assertEqual(values[receiver].reference.form, 0x123)
        self.assertEqual(values[member].value, 38)

    def test_default_refid_rejects_null_created_invalid_and_unverified_slot_zero(self):
        saved = papyrus_save([], [], [])
        for slot in (None, 0x01000000, 0):
            if slot is not None:
                saved.plugins[b"skyrim.esm"] = slot
            for ref in (0x400000, 0x800001, 0xC00001, 0x1000000, -1):
                with self.subTest(slot=slot, ref=ref):
                    self.assertIsNone(saved.resolve(ref))
            self.assertEqual(saved.resolve(0x400014), 0x14 if slot == 0 else None)

    def test_default_and_index_refs_to_same_form_are_ambiguous(self):
        saved = papyrus_save(
            [("Leaf", "", [("Key", "Int")])],
            [(10, "Leaf", 1), (20, "Leaf", 0x400014)],
            [(10, [(3, 38)]), (20, [(3, 42)])],
            forms=(0x14,),
        )
        saved.plugins[b"skyrim.esm"] = 0
        self.assertEqual(save_keys.script_static_forms(saved, ["Leaf"]), {"Leaf": ()})
        query = save_keys.MemberQuery(0x14, "Leaf", "Leaf", "Key")
        result = save_keys.read_typed_members(saved, [query])[query]
        self.assertEqual(result.reason, save_keys.MemberIssue.AMBIGUOUS_INSTANCE)

    def test_int_array_element_requires_exact_serialized_array_and_index(self):
        definitions = [("Menu", "", [("Keys", "Int[]")])]
        data = [(10, [(13, 99)])]
        saved = papyrus_save(
            definitions,
            [(10, "Menu", 1)],
            data,
            arrays=[(77, 3, [(3, 42)]), (99, 3, [(3, 30), (3, 38)])],
        )
        first = save_keys.MemberQuery(FORM, "Menu", "Menu", "Keys", "Int[]", 0)
        second = save_keys.MemberQuery(FORM, "Menu", "Menu", "Keys", "Int[]", 1)
        outside = save_keys.MemberQuery(FORM, "Menu", "Menu", "Keys", "Int[]", 2)
        values = save_keys.read_typed_members(saved, [first, second, outside])
        self.assertEqual(values[first].value, 30)
        self.assertEqual(values[second].value, 38)
        self.assertIsNone(values[outside].value)
        self.assertIsNotNone(values[outside].reason)

    def test_int_array_member_rejects_mismatched_element_and_header_type(self):
        definitions = [("Menu", "", [("Keys", "Int[]")])]
        data = [(10, [(13, 99)])]
        query = save_keys.MemberQuery(FORM, "Menu", "Menu", "Keys", "Int[]", 0)
        for arrays in ([(99, 3, [(4, 42)])], [(99, 4, [(4, 42)])], [(77, 3, [(3, 42)])]):
            with self.subTest(arrays=arrays):
                saved = papyrus_save(definitions, [(10, "Menu", 1)], data, arrays=arrays)
                result = save_keys.read_typed_members(saved, [query])[query]
                self.assertIsNone(result.value)
                self.assertIsNotNone(result.reason)

    def test_typed_object_reference_identifies_exact_target_instance(self):
        definitions = [
            ("Menu", "", [("Control", "Controller")]),
            ("Controller", "", [("Key", "Int")]),
        ]
        instances = [(10, "Menu", 1), (20, "Controller", 2), (30, "Controller", 1)]
        data = [(10, [(1, ("Controller", 20))]), (20, [(3, 38)]), (30, [(3, 42)])]
        save = papyrus_save(definitions, instances, data)
        reference = save_keys.MemberQuery(FORM, "Menu", "Menu", "Control", "Controller")
        result = save_keys.read_typed_members(save, [reference])[reference]
        self.assertEqual(result.reference.form, OTHER_FORM)
        self.assertEqual(result.reference.script.casefold(), "controller")
        self.assertEqual(result.reference.instance_id, 20)
        self.assertIsNone(result.reason)

    def test_reference_mismatch_missing_dynamic_and_duplicate_targets_do_not_resolve(self):
        definitions = [
            ("Menu", "", [("Control", "Controller")]),
            ("Controller", "", []),
            ("Other", "", []),
        ]
        reference = save_keys.MemberQuery(FORM, "Menu", "Menu", "Control", "Controller")
        for targets, value in (
            ([(20, "Other", 2)], ("Controller", 20)),
            ([(20, "Controller", 2)], ("Other", 20)),
            ([(20, "Controller", 2)], ("Controller", 99)),
            ([(20, "Controller", 0x800001)], ("Controller", 20)),
            ([(20, "Controller", 2), (20, "Other", 1)], ("Controller", 20)),
        ):
            with self.subTest(targets=targets, value=value):
                instances = [(10, "Menu", 1), *targets]
                data = [(10, [(1, value)]), *((eid, []) for eid, _, _ in targets)]
                saved = papyrus_save(definitions, instances, data)
                result = save_keys.read_typed_members(saved, [reference])[reference]
                self.assertIsNone(result.reference)
                self.assertIsNotNone(result.reason)

    def test_saved_string_preserves_value_case_and_requires_exact_type(self):
        definitions = [("Menu", "", [("FileName", "String"), ("NotString", "Int")])]
        data = [(10, [(2, "../../../Quick Follower Commands.json"), (3, 12)])]
        save = papyrus_save(definitions, [(10, "Menu", 1)], data)
        name = save_keys.MemberQuery(FORM, "Menu", "Menu", "FileName", "String")
        wrong_type = save_keys.MemberQuery(FORM, "Menu", "Menu", "NotString", "String")
        results = save_keys.read_typed_members(save, [name, wrong_type])
        self.assertEqual(results[name].value, "../../../Quick Follower Commands.json")
        self.assertIsNone(results[wrong_type].value)
        self.assertIsNotNone(results[wrong_type].reason)

    def test_saved_boolean_resolves_both_canonical_values(self):
        definitions = [("Menu", "", [("::Mode_var", "Bool")])]
        mode = save_keys.MemberQuery(FORM, "Menu", "Menu", "::Mode_var", "Bool")
        for value in (0, 1):
            with self.subTest(value=value):
                saved = papyrus_save(definitions, [(10, "Menu", 1)], [(10, [(5, value)])])
                result = save_keys.read_typed_members(saved, [mode])[mode]
                self.assertEqual(result.value, value)
                self.assertIsNone(result.reason)

    def test_saved_boolean_requires_boolean_declaration_and_serialized_type(self):
        mode = save_keys.MemberQuery(FORM, "Menu", "Menu", "::Mode_var", "Bool")
        for declared, stored in (("Int", 5), ("Bool", 3), ("Bool", 4)):
            with self.subTest(declared=declared, stored=stored):
                saved = papyrus_save(
                    [("Menu", "", [("::Mode_var", declared)])],
                    [(10, "Menu", 1)],
                    [(10, [(stored, 1)])],
                )
                result = save_keys.read_typed_members(saved, [mode])[mode]
                self.assertIsNone(result.value)
                self.assertEqual(result.reason, save_keys.MemberIssue.TYPE_MISMATCH)

    def test_saved_boolean_rejects_noncanonical_payload(self):
        definitions = [("Menu", "", [("::Mode_var", "Bool")])]
        mode = save_keys.MemberQuery(FORM, "Menu", "Menu", "::Mode_var", "Bool")
        for value in (-1, 2, 256):
            with self.subTest(value=value):
                saved = papyrus_save(definitions, [(10, "Menu", 1)], [(10, [(5, value)])])
                result = save_keys.read_typed_members(saved, [mode])[mode]
                self.assertIsNone(result.value)
                self.assertEqual(result.reason, save_keys.MemberIssue.INVALID_DATA)

    def test_static_script_forms_match_exact_names_and_retain_multiple_forms(self):
        result = save_keys.script_static_forms(
            example_save(), ["Leaf", "leaf", "Separate", "Base", "Missing"]
        )
        self.assertEqual(
            result,
            {
                "Leaf": (FORM, OTHER_FORM),
                "leaf": (FORM, OTHER_FORM),
                "Separate": (FORM,),
                "Base": (),
                "Missing": (),
            },
        )

    def test_static_script_forms_fail_closed_for_ambiguous_or_dynamic_headers(self):
        definition = [("Leaf", "", [])]
        for instances in (
            [(10, "Leaf", 1), (20, "Leaf", 1), (30, "Leaf", 2)],
            [(10, "Leaf", 1), (20, "Leaf", 0x800001)],
            [(10, "Leaf", 1), (20, "Leaf", 0)],
        ):
            with self.subTest(instances=instances):
                self.assertEqual(
                    save_keys.script_static_forms(
                        papyrus_save(definition, instances, []), ["Leaf"]
                    ),
                    {"Leaf": ()},
                )
        duplicate_ids = papyrus_save(
            [*definition, ("Unrelated", "", [])], [(10, "Leaf", 1), (10, "Unrelated", 2)], []
        )
        self.assertEqual(save_keys.script_static_forms(duplicate_ids, ["Leaf"]), {"Leaf": ()})
        ambiguous_name = papyrus_save([*definition, ("leaf", "", [])], [(10, "Leaf", 1)], [])
        self.assertEqual(save_keys.script_static_forms(ambiguous_name, ["Leaf"]), {"Leaf": ()})

    def test_static_script_inventory_limits_are_explicit(self):
        with patch.object(save_keys, "_MAX_STATIC_FORMS", 1):
            with self.assertRaisesRegex(ValueError, "inventory budget exceeded"):
                save_keys.script_static_forms(example_save(), ["Leaf"])
            with self.assertRaisesRegex(ValueError, "excessive static script inventory queries"):
                save_keys.script_static_forms(example_save(), ["Leaf", "Separate"])
        with self.assertRaises(ValueError):
            save_keys.script_static_forms(example_save(), ["X" * 4097])

    def test_batched_exact_instance_and_declaring_class(self):
        expected = {
            query(): -1,
            query(declaring="Base"): 21,
            query(declaring="Middle", member="MiddleKey"): 22,
            query(form=OTHER_FORM): 13,
            query(form=OTHER_FORM, declaring="Base"): 11,
            query(script="Separate", declaring="Separate"): 999,
            query(script="leaf", declaring="base", member="::key_VAR"): 21,
        }
        values = save_keys.read_int_members(example_save(), iter(expected))
        self.assertEqual({item: result.value for item, result in values.items()}, expected)
        self.assertTrue(all(result.reason is None for result in values.values()))

    def test_deep_shared_hierarchy_uses_linear_space(self):
        # Every concrete class inherits the same member. The old per-class
        # ancestor maps retained 720,600 entries for just these 1,200 queries.
        # Build the input before measuring the reader's allocations.
        depth = 1_200
        definitions = [("Class0", "", [("::Key_var", "Int")])]
        definitions.extend((f"Class{i}", f"Class{i - 1}", []) for i in range(1, depth))
        definitions.append(("OtherRoot", "", [("::Key_var", "Int")]))
        instances = [(i + 1, f"Class{i}", 1) for i in range(depth)]
        data = [(i + 1, [(3, i)]) for i in range(depth)]
        source = papyrus_save(definitions, instances, data)
        queries = [query(script=f"Class{i}", declaring="Class0") for i in range(depth)]
        unrelated = query(script=f"Class{depth - 1}", declaring="OtherRoot")

        tracemalloc.start()
        try:
            results = save_keys.read_int_members(source, [*queries, unrelated])
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        self.assertEqual([results[item].value for item in queries], list(range(depth)))
        self.assertEqual(results[unrelated].reason, save_keys.MemberIssue.INVALID_HIERARCHY)
        # A generous ceiling for linear metadata, well below the former
        # quadratic dictionaries' peak on 64-bit Python.
        self.assertLess(peak, 8 * 1024 * 1024)

    def test_unresolved_queries_do_not_hide_verified_members(self):
        expected = {
            query(form=FORM + 100): save_keys.MemberIssue.MISSING_INSTANCE,
            query(
                script="OtherScript", declaring="OtherScript"
            ): save_keys.MemberIssue.MISSING_SCRIPT,
            query(declaring="Separate"): save_keys.MemberIssue.INVALID_HIERARCHY,
            query(member="Missing"): save_keys.MemberIssue.MISSING_MEMBER,
            query(member="NotInt"): save_keys.MemberIssue.NON_INTEGER,
            query(form=0xFF000001): save_keys.MemberIssue.UNSUPPORTED_FORM,
        }
        values = save_keys.read_int_members(example_save(), [*expected, query()])
        self.assertEqual(values[query()].value, -1)
        for item, reason in expected.items():
            with self.subTest(query=item):
                self.assertIsNone(values[item].value)
                self.assertEqual(values[item].reason, reason)

    def test_ambiguous_instances_and_data_are_unresolved(self):
        definition = [("Leaf", "", [("::Key_var", "Int")])]
        for instances, data in (
            ([(10, "Leaf", 1), (20, "Leaf", 1)], [(10, [(3, 5)]), (20, [(3, 6)])]),
            ([(10, "Leaf", 1), (10, "Leaf", 2)], [(10, [(3, 5)]), (10, [(3, 6)])]),
            ([(10, "Leaf", 1), (20, "Leaf", 2)], [(10, [(3, 5)]), (10, [(3, 6)])]),
        ):
            with self.subTest(instances=instances, data=data):
                result = save_keys.read_int_members(
                    papyrus_save(definition, instances, data), [query()]
                )[query()]
                self.assertIsNone(result.value)
                self.assertIn(
                    result.reason,
                    (save_keys.MemberIssue.AMBIGUOUS_INSTANCE, save_keys.MemberIssue.INVALID_DATA),
                )

    def test_missing_or_noninteger_instance_member_is_unresolved(self):
        definitions = [("Leaf", "", [("::Key_var", "Int")])]
        cases = [
            ([(10, [])], save_keys.MemberIssue.INVALID_DATA),
            ([(20, [(3, 4)])], save_keys.MemberIssue.MISSING_DATA),
            ([(10, [(4, 0)])], save_keys.MemberIssue.NON_INTEGER),
        ]
        for data, reason in cases:
            with self.subTest(data=data):
                result = save_keys.read_int_members(
                    papyrus_save(definitions, [(10, "Leaf", 1)], data), [query()]
                )[query()]
                self.assertIsNone(result.value)
                self.assertEqual(result.reason, reason)

    def test_duplicate_declaration_and_cyclic_hierarchy_are_unresolved(self):
        for definitions, reason in (
            (
                [("Leaf", "", [("::Key_var", "Int"), ("::Key_var", "Int")])],
                save_keys.MemberIssue.AMBIGUOUS_MEMBER,
            ),
            ([("Leaf", "Leaf", [("::Key_var", "Int")])], save_keys.MemberIssue.INVALID_HIERARCHY),
            (
                [("Leaf", "UnknownParent", [("::Key_var", "Int")])],
                save_keys.MemberIssue.INVALID_HIERARCHY,
            ),
        ):
            with self.subTest(definitions=definitions):
                result = save_keys.read_int_members(
                    papyrus_save(definitions, [(10, "Leaf", 1)], [(10, [(3, 5)])]), [query()]
                )[query()]
                self.assertIsNone(result.value)
                self.assertEqual(result.reason, reason)

    def test_corrupt_tables_discard_previously_observed_values(self):
        source = example_save()
        # Truncation after a valid instance must not yield an incomplete index.
        corrupt = Save(source.plugins, source.forms, source.papyrus[:-1])
        invalid_type = papyrus_save(
            [("Leaf", "", [("::Key_var", "Int")])],
            [(10, "Leaf", 1), (20, "Leaf", 2)],
            [(10, [(3, 17)]), (20, [(0xFF, 0)])],
        )
        for save in (corrupt, invalid_type):
            with self.subTest(size=len(save.papyrus)):
                result = save_keys.read_int_members(save, [query()])[query()]
                self.assertIsNone(result.value)
                self.assertEqual(result.reason, save_keys.MemberIssue.MALFORMED_SAVE)

    def test_validate_papyrus_reads_array_data_even_without_member_queries(self):
        source = papyrus_save(
            [("Leaf", "", [("Keys", "Int[]")])],
            [(10, "Leaf", 1)],
            [(10, [(13, 99)])],
            arrays=[(99, 3, [(3, 42)])],
        )
        save_keys.validate_papyrus(source)
        corrupt = Save(source.plugins, source.forms, source.papyrus[:-1])
        with self.assertRaises(ValueError):
            save_keys.validate_papyrus(corrupt)

    def test_validate_papyrus_rejects_invalid_instance_index_before_query_filtering(self):
        original = example_save()
        corrupt = invalid_instance_name(original)
        # Query-scoped reads still recover the other valid instance.
        requested = query(form=OTHER_FORM)
        self.assertEqual(save_keys.read_int_members(corrupt, [requested])[requested].value, 13)
        with self.assertRaisesRegex(ValueError, "instance script index"):
            save_keys.validate_papyrus(corrupt)

    def test_validate_papyrus_checks_adjacent_header_and_value_indices(self):
        original = papyrus_save(
            [("Leaf", "", [("Text", "String")])],
            [(1, "Leaf", 1)],
            [(1, [(2, "example")])],
            references=[(2, "Leaf")],
            arrays=[(3, 1, [])],
        )
        save_keys.validate_papyrus(original)
        reader = Reader(original.papyrus)
        save_keys._definitions(reader)
        reader.take(reader.uint() * 20)
        self.assertEqual(reader.uint(), 1)
        ref_name = reader.pos + 8
        reader.take(12)
        self.assertEqual(reader.uint(), 1)
        array_kind = reader.pos + 8
        array_name = array_kind + 1
        reader.take(17)
        reader.take(8)  # runtime and active script count
        instance_state = reader.pos + 9
        variable_name = reader.pos + 26
        reader.take(30)  # instance data with one string variable
        reference_type = reader.pos + 9
        for offset, message in (
            (ref_name, "reference script index"),
            (array_name, "array type index"),
            (instance_state, "instance state index"),
            (variable_name, "variable string index"),
            (reference_type, "reference type index"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                save_keys.validate_papyrus(corrupt_papyrus_index(original, offset))
        raw = bytearray(original.papyrus)
        raw[array_kind] = 99
        with self.assertRaisesRegex(ValueError, "array header type"):
            save_keys.validate_papyrus(Save(original.plugins, original.forms, memoryview(raw)))

    def test_impossible_definition_count_is_rejected_before_indexing(self):
        source = example_save()
        reader = Reader(source.papyrus)
        reader.short()
        string_count = reader.uint()
        for _ in range(string_count):
            reader.string()
        offset = reader.pos
        corrupt = (
            bytes(source.papyrus[:offset])
            + pack("<I", string_count + 1)
            + bytes(source.papyrus[offset + 4 :])
        )
        result = save_keys.read_int_members(
            Save(source.plugins, source.forms, memoryview(corrupt)), [query()]
        )[query()]
        self.assertEqual(result.reason, save_keys.MemberIssue.MALFORMED_SAVE)
        self.assertIn("definition count", result.detail)

    def test_full_light_compression_and_clear_codes(self):
        for compression in (0, 1, 2):
            for light in (False, True):
                for value in (0, 255, -1, 777):
                    with self.subTest(compression=compression, light=light, value=value):
                        data = save_bytes(value, compression=compression, light=light)
                        with TempTree({"save.ess": data}) as root:
                            save = read_save(str(Path(root, "save.ess")))
                            item = save_keys.MemberQuery(
                                save.form_id("OBody.esp", 0xD6A),
                                "OBodyNGScript",
                                "OBodyNGScript",
                                "::PresetKey_var",
                            )
                            self.assertEqual(
                                save_keys.read_int_members(save, [item])[item].value, value
                            )
