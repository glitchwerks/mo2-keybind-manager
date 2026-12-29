"""Join candidate PEX member keymaps to uniquely identified ESS instances."""

import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from tools import probe_pex_saved_values
from tools.probe_pex_saved_values import analyze_saved_values, main

from .helpers import TempTree
from .test_papyrus_members import example_save, papyrus_save
from .test_save_keys import save_bytes


def site(
    script,
    member="::Key_var",
    *,
    declaring=None,
    kind="keymap",
    expression="member",
    value_type="int",
):
    return {
        "kind": kind,
        "script": script,
        "key_expression": {
            "kind": expression,
            "type": value_type,
            "declaring_script": declaring or script,
            "member": member,
        },
    }


class TestPexSavedValues(unittest.TestCase):
    def test_separate_call_evidence_reads_exact_key_arguments_without_promoting_polls(self):
        definitions = [("Menu", "", [("Hotkey", "Int"), ("Clear", "Int")])]
        saved = papyrus_save(definitions, [(1, "Menu", 1)], [(1, [(3, 38), (3, -1)])])

        def call(kind, method, owner, member="Hotkey", *, expression="member", value=None):
            row = site("Menu", member, kind=kind, expression=expression)
            row.update(method=method, callee_class=owner)
            row["key_expression"]["value"] = value
            return row

        report = {
            "schema": 1,
            "sites": [
                site("Menu", "Hotkey"),
                call("registration", "RegisterForKey", "Form"),
                call("poll", "IsKeyPressed", "Input", "Clear"),
                call("registration", "RegisterForKey", "Alias", expression="literal", value=42),
                call("keymap", "AddKeyMapOption", "SKI_ConfigBase", expression="literal", value=56),
                call("keymap_update", "SetKeyMapOptionValue", "SKI_ConfigBase", "Clear"),
                call("registration", "RegisterForKey", "Form", expression="unknown"),
                call("registration", "RegisterForKey", "Form", expression="literal", value=True),
                call("registration", "UnregisterForKey", "Form"),
                call("poll", "GetNthKeyPressed", "Input", expression="literal", value=5),
                call("poll", "GetMappedKey", "Input", expression="literal", value=57),
                call("registration", "RegisterForKey", "FakeForm"),
            ],
        }
        result = analyze_saved_values(report, saved)
        self.assertEqual(result["summary"]["selected_sites"], 1)
        self.assertEqual(result["observations"][0]["raw_value"], 38)
        calls = result["call_observations"]
        self.assertEqual([row["site_index"] for row in calls], list(range(1, 8)))
        self.assertEqual([row["raw_value"] for row in calls], [38, -1, 42, 56, -1, None, None])
        self.assertEqual(
            [row["status"] for row in calls],
            [
                "valid_key_value",
                "non_key_value",
                "valid_key_value",
                "valid_key_value",
                "unbound_value",
                "unsupported_expression",
                "unsupported_expression",
            ],
        )
        self.assertEqual(calls[2]["value_source"], "literal")
        self.assertNotIn("save_local_form", calls[2])
        self.assertTrue(all(not row["confirmed_action"] for row in calls))
        self.assertEqual(result["call_summary"]["selected_sites"], 7)
        self.assertEqual(result["call_summary"]["unknown_raw_value_counts"], {"-1": 1})

    def test_cross_script_locator_follows_exact_saved_reference(self):
        definitions = [
            ("Menu", "", [("Control", "Controller")]),
            ("Controller", "", [("Key", "Int")]),
        ]
        instances = [(10, "Menu", 1), (20, "Controller", 2), (30, "Controller", 1)]
        data = [(10, [(1, ("Controller", 20))]), (20, [(3, 38)]), (30, [(3, 42)])]
        candidate = site("Menu", "Key", declaring="Controller", expression="reference_member")
        candidate["key_expression"].update(
            receiver_script="Controller",
            receiver_declaring_script="Menu",
            receiver_member="Control",
        )
        report = {"schema": 1, "sites": [candidate]}
        result = analyze_saved_values(report, papyrus_save(definitions, instances, data))
        (row,) = result["observations"]
        self.assertEqual(row["raw_value"], 38)
        self.assertEqual(row["status"], "valid_key_value")
        self.assertEqual(row["source_save_local_form"], "01000D6A")
        self.assertEqual(row["save_local_form"], "FE002800")
        self.assertEqual(row["reference_instance_id"], "0000000000000014")

    def test_cross_script_missing_reference_does_not_guess_target_by_type(self):
        definitions = [
            ("Menu", "", [("Control", "Controller")]),
            ("Controller", "", [("Key", "Int")]),
        ]
        instances = [(10, "Menu", 1), (20, "Controller", 2)]
        data = [(10, [(1, ("Controller", 0))]), (20, [(3, 38)])]
        candidate = site("Menu", "Key", declaring="Controller", expression="reference_member")
        candidate["key_expression"].update(
            receiver_script="Controller",
            receiver_declaring_script="Menu",
            receiver_member="Control",
        )
        result = analyze_saved_values(
            {"schema": 1, "sites": [candidate]}, papyrus_save(definitions, instances, data)
        )
        (row,) = result["observations"]
        self.assertEqual(row["status"], "unresolved_reference")
        self.assertIsNone(row["raw_value"])

    def test_array_member_literal_index_is_joined_as_typed_value(self):
        saved = papyrus_save(
            [("Menu", "", [("Keys", "Int[]")])],
            [(10, "Menu", 1)],
            [(10, [(13, 99)])],
            arrays=[(99, 3, [(3, -1), (3, 38)])],
        )
        candidate = site("Menu", "Keys", expression="array_member")
        candidate["key_expression"]["array_index"] = 1
        invalid = site("Menu", "Keys", expression="array_member")
        invalid["key_expression"]["array_index"] = True
        rows = analyze_saved_values({"schema": 1, "sites": [candidate, invalid]}, saved)[
            "observations"
        ]
        self.assertEqual(rows[0]["status"], "valid_key_value")
        self.assertEqual(rows[0]["raw_value"], 38)
        self.assertEqual(rows[0]["array_index"], 1)
        self.assertEqual(rows[1]["status"], "invalid_locator")

    def test_ambiguous_missing_and_unknown_values_are_not_active_bindings(self):
        report = {
            "schema": 1,
            "sites": [
                site("Leaf"),
                site("Separate"),
                site("Missing"),
                site("Separate", member=None),
                site("Separate", kind="registration"),
                site("Separate", expression="literal"),
                site("Separate", value_type="float"),
            ],
        }
        result = analyze_saved_values(report, example_save())
        self.assertEqual(result["summary"]["selected_sites"], 4)
        self.assertEqual(
            result["summary"]["status_counts"],
            {
                "multiple_static_forms": 1,
                "unknown_value": 1,
                "no_unambiguous_static_form": 1,
                "invalid_locator": 1,
            },
        )
        self.assertEqual(result["summary"]["unknown_raw_value_counts"], {"999": 1})
        self.assertEqual(result["observations"][1]["raw_value"], 999)

    def test_valid_clear_unknown_and_missing_property_are_separate(self):
        definitions = [("Leaf", "", [("Primary", "Int"), ("Clear", "Int"), ("Unknown", "Int")])]
        saved = papyrus_save(definitions, [(1, "Leaf", 1)], [(1, [(3, 38), (3, -1), (3, 888)])])
        report = {
            "schema": 1,
            "sites": [site("Leaf", name) for name in ("Primary", "Clear", "Unknown", "Absent")],
        }
        result = analyze_saved_values(report, saved)
        self.assertEqual(
            result["summary"]["status_counts"],
            {
                "valid_key_value": 1,
                "unbound_value": 1,
                "unknown_value": 1,
                "unresolved_member": 1,
            },
        )
        self.assertEqual(result["summary"]["unknown_raw_value_counts"], {"888": 1})
        self.assertEqual([row["raw_value"] for row in result["observations"]], [38, -1, 888, None])
        self.assertEqual(result["observations"][-1]["reason"], "missing_member")

    def test_cli_omits_script_and_save_names_from_stdout_but_preserves_local_site(self):
        report = {"schema": 1, "sites": [site("OBodyNGScript", "::PresetKey_var")]}
        with TempTree({"secret.ess": save_bytes(38), "sites.json": json.dumps(report)}) as root:
            root = Path(root)
            stdout = StringIO()
            with redirect_stdout(stdout):
                main(
                    [
                        "--pex-report",
                        str(root / "sites.json"),
                        str(root / "secret.ess"),
                        "--output",
                        str(root / "out.json"),
                    ]
                )
            self.assertNotIn("secret.ess", stdout.getvalue())
            self.assertNotIn("OBodyNGScript", stdout.getvalue())
            local = json.loads((root / "out.json").read_text())
            pex_digest = sha256((root / "sites.json").read_bytes()).hexdigest()
            save_digest = sha256((root / "secret.ess").read_bytes()).hexdigest()
            self.assertEqual(local["pex_report_sha256"], pex_digest)
            self.assertEqual(local["saves"][0]["ess_sha256"], save_digest)
            self.assertNotIn(pex_digest, stdout.getvalue())
            self.assertNotIn(save_digest, stdout.getvalue())
            observation = local["saves"][0]["observations"][0]
            # save_bytes deliberately includes a decoy instance of OBody's
            # script on another quest. A script-only site is ambiguous.
            self.assertEqual(observation["status"], "multiple_static_forms")
            self.assertIsNone(observation["raw_value"])
            self.assertEqual(observation["site_index"], 0)

    def test_existing_unrelated_output_is_preserved(self):
        report = {"schema": 1, "sites": [site("OBodyNGScript", "::PresetKey_var")]}
        with TempTree(
            {"save.ess": save_bytes(38), "sites.json": json.dumps(report), "out.json": "keep me"}
        ) as root:
            root = Path(root)
            args = [
                "--pex-report",
                str(root / "sites.json"),
                str(root / "save.ess"),
                "--output",
                str(root / "out.json"),
            ]
            with (
                redirect_stderr(StringIO()),
                redirect_stdout(StringIO()),
                self.assertRaises(SystemExit),
            ):
                main(args)
            self.assertEqual((root / "out.json").read_text(), "keep me")

    def test_output_created_during_analysis_is_preserved(self):
        report = {"schema": 1, "sites": [site("OBodyNGScript", "::PresetKey_var")]}
        with TempTree({"save.ess": save_bytes(38), "sites.json": json.dumps(report)}) as root:
            root = Path(root)
            output = root / "out.json"
            original = probe_pex_saved_values.analyze_saved_values

            def create_output(*args):
                result = original(*args)
                output.write_text("created meanwhile")
                return result

            args = [
                "--pex-report",
                str(root / "sites.json"),
                str(root / "save.ess"),
                "--output",
                str(output),
            ]
            with (
                patch.object(probe_pex_saved_values, "analyze_saved_values", create_output),
                redirect_stderr(StringIO()),
                redirect_stdout(StringIO()),
                self.assertRaises(SystemExit),
            ):
                main(args)
            self.assertEqual(output.read_text(), "created meanwhile")

    def test_changed_input_during_read_prevents_private_output(self):
        report = {"schema": 1, "sites": [site("OBodyNGScript", "::PresetKey_var")]}
        for name, read_function in (("sites.json", "load_report"), ("save.ess", "read_save")):
            with (
                self.subTest(name=name),
                TempTree({"save.ess": save_bytes(38), "sites.json": json.dumps(report)}) as root,
            ):
                root = Path(root)
                original = getattr(probe_pex_saved_values, read_function)

                def change_after_read(path):
                    value = original(path)
                    target = root / name
                    target.write_bytes(target.read_bytes() + b" ")
                    return value

                args = [
                    "--pex-report",
                    str(root / "sites.json"),
                    str(root / "save.ess"),
                    "--output",
                    str(root / "out.json"),
                ]
                with (
                    patch.object(probe_pex_saved_values, read_function, change_after_read),
                    redirect_stderr(StringIO()),
                    redirect_stdout(StringIO()),
                    self.assertRaises(SystemExit),
                ):
                    main(args)
                self.assertFalse((root / "out.json").exists())

    def test_incompatible_schema_rejected(self):
        for report in ({"schema": 2, "sites": []}, {"schema": True, "sites": []}, {"schema": 1}):
            with self.subTest(report=report), self.assertRaises(ValueError):
                analyze_saved_values(report, example_save())
