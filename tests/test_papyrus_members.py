"""Synthetic Papyrus instance data for exact, batched ESS member lookup."""

import tracemalloc
import unittest
from pathlib import Path
from struct import pack
from unittest.mock import patch

from keybind_manager.parsers import save_keys
from keybind_manager.parsers.ess import Reader, Save, read_save

from .helpers import TempTree
from .test_plugin_defaults import string
from .test_save_keys import save_bytes

FORM = 0x01000D6A
OTHER_FORM = 0xFE002800


def papyrus_save(definitions, instances, data, *, forms=(FORM, OTHER_FORM)) -> Save:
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
    header = pack("<HI", 2, len(strings)) + b"".join(map(string, strings))
    # refs, arrays, runtime and active scripts precede the instance data.
    papyrus = header + definitions_blob + instances_blob + pack("<4I", 0, 0, 0, 0)
    for eid, values in data:
        papyrus += pack("<QBIIII", eid, 4, 0, 0, 0, len(values))
        papyrus += b"".join(pack("<Bi", kind, value) for kind, value in values)
    return Save({}, memoryview(b"".join(pack("<I", f) for f in forms)), memoryview(papyrus))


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
