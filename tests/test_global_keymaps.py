"""Saved global values require exact form and typed Papyrus reference evidence."""

from __future__ import annotations

import struct
import unittest
from pathlib import Path

from keybind_manager.parsers.ess import Save, _global_values, read_save
from tests.helpers import TempTree
from tests.test_papyrus_members import FORM, OTHER_FORM, papyrus_save
from tests.test_save_keys import save_bytes
from tools.probe_global_keymaps import analyze_global_values

GLOBAL = 0xFE001ABC


def _row(ref: int, value: float) -> bytes:
    return ref.to_bytes(3, "big") + struct.pack("<f", value)


def _block(*rows: bytes) -> bytes:
    return bytes([len(rows) << 2]) + b"".join(rows)


def _with_globals(data: bytes, table: bytes) -> bytes:
    """Insert a GlobalData table-1 entry into an uncompressed ESS fixture."""
    raw = bytearray(data)
    body = 13 + 4 + struct.unpack_from("<I", raw, 13)[0] + 4
    table_offset = body + 5 + struct.unpack_from("<I", raw, body + 1)[0]
    locations = list(struct.unpack_from("<10I", raw, table_offset))
    start = locations[2]
    global_data = struct.pack("<II", 3, len(table)) + table
    for field_index in (0, 1, 3, 4, 5):
        locations[field_index] += len(global_data)
    locations[6] += 1
    struct.pack_into("<10I", raw, table_offset, *locations)
    return bytes(raw[:start]) + global_data + bytes(raw[start:])


def _site(*, reference: bool = False, kind: str = "keymap") -> dict:
    expression = {
        "kind": "reference_global_member" if reference else "global_member",
        "type": "int",
        "declaring_script": "Settings" if reference else "Menu",
        "member": "GlobalKey",
    }
    if reference:
        expression.update(
            receiver_script="Settings",
            receiver_declaring_script="Menu",
            receiver_member="Config",
        )
    owner, method = {
        "keymap": ("SKI_ConfigBase", "AddKeyMapOption"),
        "poll": ("Input", "IsKeyPressed"),
        "registration": ("Form", "RegisterForKey"),
    }[kind]
    return {
        "script": "Menu",
        "kind": kind,
        "method": method,
        "callee_class": owner,
        "key_expression": expression,
    }


class TestSavedGlobalTable(unittest.TestCase):
    def test_table_resolves_full_light_and_default_static_form_ids(self):
        save = Save(
            {b"skyrim.esm": 0}, memoryview(struct.pack("<II", FORM, GLOBAL)), memoryview(b"")
        )
        rows = (_row(1, 22.0), _row(2, -1.0), _row(0x400014, 44.0), _row(0x800001, 70.0))
        self.assertEqual(
            _global_values(memoryview(_block(*rows)), save), {FORM: 22.0, GLOBAL: -1.0, 0x14: 44.0}
        )

    def test_multibyte_count_and_invalid_or_duplicate_table(self):
        save = Save({}, memoryview(b""), memoryview(b""))
        count = (64 << 2 | 1).to_bytes(2, "little")
        self.assertEqual(_global_values(memoryview(count + _row(0, 0.0) * 64), save), {})
        with self.assertRaises(ValueError):
            _global_values(memoryview(_block(_row(0, 1.0))[:-1]), save)
        with self.assertRaises(ValueError):
            _global_values(memoryview(b"\x03\x00\x00"), save)
        duplicate_save = Save({}, memoryview(struct.pack("<I", FORM)), memoryview(b""))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            _global_values(memoryview(_block(_row(1, 1.0), _row(1, 2.0))), duplicate_save)

    def test_optional_global_table_read_preserves_existing_papyrus_extraction(self):
        original = save_bytes(33)
        with TempTree({"Hero.ess": _with_globals(original, _block(_row(2, 28.0)))}) as root:
            path = str(Path(root, "Hero.ess"))
            existing = read_save(path)
            expanded = read_save(path, include_globals=True)
            self.assertEqual(existing.papyrus, expanded.papyrus)
            self.assertIsNone(existing.globals)
            self.assertEqual(expanded.globals, {expanded.resolve(2): 28.0})


class TestGlobalKeymapEvidence(unittest.TestCase):
    def _save(self, value=42.0):
        definitions = [
            ("Menu", "", [("GlobalKey", "GlobalVariable"), ("Config", "Settings")]),
            ("Settings", "", [("GlobalKey", "GlobalVariable")]),
            ("GlobalVariable", "", []),
        ]
        instances = [(10, "Menu", 1), (20, "Settings", 2), (1000, "GlobalVariable", 3)]
        data = [
            (10, [(1, ("GlobalVariable", 1000)), (1, ("Settings", 20))]),
            (20, [(1, ("GlobalVariable", 1000))]),
            (1000, []),
        ]
        save = papyrus_save(definitions, instances, data, forms=(FORM, OTHER_FORM, GLOBAL))
        save.globals = {GLOBAL: value} if value is not None else {}
        return save

    def test_direct_and_reference_global_follow_exact_instances_and_same_form(self):
        report = {"schema": 1, "sites": [_site(), _site(reference=True, kind="registration")]}
        result = analyze_global_values(report, self._save())
        direct, chained = result["observations"]
        for row in direct, chained:
            self.assertEqual(
                (row["status"], row["raw_value"], row["global_save_local_form"]),
                ("valid_key_value", 42, f"{GLOBAL:08X}"),
            )
        self.assertEqual(chained["source_save_local_form"], f"{OTHER_FORM:08X}")
        self.assertEqual(chained["receiver_source_save_local_form"], f"{FORM:08X}")

    def test_missing_fractional_and_nonfinite_globals_are_not_guessed(self):
        report = {"schema": 1, "sites": [_site(kind="poll")]}
        for value, expected, raw in (
            (-1.0, "non_key_value", -1),
            (None, "missing_saved_global", None),
            (29.25, "unsupported_global_float", None),
            (float("inf"), "unsupported_global_float", None),
            (888.0, "unknown_value", 888),
        ):
            with self.subTest(value=value):
                (row,) = analyze_global_values(report, self._save(value))["observations"]
                self.assertEqual((row["status"], row["raw_value"]), (expected, raw))

    def test_clear_evidence_requires_keymap_context(self):
        report = {"schema": 1, "sites": [_site(), _site(kind="registration"), _site(kind="poll")]}
        rows = analyze_global_values(report, self._save(-1.0))["observations"]
        self.assertEqual(
            [row["status"] for row in rows], ["unbound_value", "non_key_value", "non_key_value"]
        )

    def test_saved_native_object_id_is_never_interpreted_as_a_form(self):
        save = papyrus_save(
            [("Menu", "", [("GlobalKey", "GlobalVariable")])],
            [(10, "Menu", 1)],
            [(10, [(1, ("GlobalVariable", GLOBAL))])],
            forms=(FORM, GLOBAL),
        )
        save.globals = {GLOBAL: 42.0}
        (row,) = analyze_global_values({"schema": 1, "sites": [_site()]}, save)["observations"]
        self.assertEqual(row["status"], "unresolved_global_reference")
        self.assertIsNone(row["raw_value"])


if __name__ == "__main__":
    unittest.main()
