"""Coverage comparisons retain call-site identity and separate provider hints."""

import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path

from tests.helpers import TempTree
from tools.probe_pex_coverage import compare_coverage, main


def pex_site(provider, offset, *, label="Toggle", original=("Original",)):
    return {
        "filename": "menu.pex",
        "script": "Menu",
        "function": "OnPageReset",
        "state": "",
        "instruction_offset": offset,
        "method": "AddKeyMapOption",
        "kind": "keymap",
        "winning_provider": provider,
        "original_candidates": list(original),
        "label": label,
        "state_token": None,
        "key_expression": {"kind": "member", "type": "int"},
    }


def pex_report(*sites):
    return {"schema": 1, "sites": list(sites)}


def values_report(*saves):
    return {
        "schema": 1,
        "saves": [
            {"save_index": index, "ess_sha256": fingerprint, "observations": rows}
            for index, (fingerprint, rows) in enumerate(saves)
        ],
    }


def value(index, key, status="valid_key_value"):
    return {"site_index": index, "raw_value": key, "status": status}


class TestPexCoverage(unittest.TestCase):
    def test_cli_fingerprints_candidate_inventory_and_rejects_mismatched_saved_report(self):
        calls = json.dumps(pex_report(pex_site("Patch", 10)))
        observed = values_report(("a" * 64, [value(0, 38)]))
        observed["pex_report_sha256"] = sha256(calls.encode()).hexdigest()
        inventory = json.dumps({"plain_skyui_mcm_candidate_mods": ["Patch"]})
        hints = json.dumps({"candidate_matches": ["Patch"]})
        with TempTree(
            {
                "calls.json": calls,
                "values.json": json.dumps(observed),
                "inventory.json": inventory,
                "hints.json": hints,
            }
        ) as root:
            root = Path(root)
            argv = [
                "--inventory",
                str(root / "inventory.json"),
                "--registrations-report",
                str(root / "hints.json"),
                "--pex-report",
                str(root / "calls.json"),
                "--baseline-pex-report",
                str(root / "calls.json"),
                "--saved-values",
                str(root / "values.json"),
                "--baseline-saved-values",
                str(root / "values.json"),
                "--output",
                str(root / "coverage.json"),
            ]
            with redirect_stdout(StringIO()):
                main(argv)
            private = json.loads((root / "coverage.json").read_text())
            self.assertEqual(
                private["source_fingerprints"]["inventory_sha256"],
                sha256(inventory.encode()).hexdigest(),
            )
            self.assertEqual(
                private["source_fingerprints"]["registration_report_sha256"],
                sha256(hints.encode()).hexdigest(),
            )
            (root / "calls.json").write_text(calls + " ", encoding="utf-8")
            argv[-1] = str(root / "rejected.json")
            with (
                redirect_stderr(StringIO()),
                redirect_stdout(StringIO()),
                self.assertRaises(SystemExit),
            ):
                main(argv)
            self.assertFalse((root / "rejected.json").exists())

    def test_compares_same_callsite_and_preserves_original_vs_winner_and_duplicate_labels(self):
        original = pex_site("Patch", 10)
        added = pex_site("Patch", 20)
        unnamed = pex_site("Original", 30, label=None)
        current_pex = pex_report(added, original, unnamed)
        old_pex = pex_report(original)
        a, b = "a" * 64, "b" * 64
        current = values_report(
            (a, [value(0, 38), value(1, 30), value(2, 40)]),
            (b, [value(0, 38), value(1, 30), value(2, 41)]),
        )
        # The old report listed saves and keymaps in a different order.
        old = values_report(
            (b, [value(0, -1, "unbound_value")]), (a, [value(0, -1, "unbound_value")])
        )
        result = compare_coverage(
            ["Original", "Patch", "Missing"], current_pex, current, old_pex, old, {"Original"}
        )
        self.assertEqual(result["summary"]["current"]["named_valid_value_sites"], 2)
        self.assertEqual(result["summary"]["baseline"]["named_valid_value_sites"], 0)
        self.assertEqual(result["summary"]["current"]["providers_with_valid_values"], 2)
        by_name = {row["candidate"]: row for row in result["candidates"]}
        self.assertEqual(len(by_name), 3)
        self.assertEqual(by_name["Original"]["current"]["winning_keymap_sites"], 1)
        self.assertEqual(by_name["Original"]["current"]["original_associated_keymap_sites"], 3)
        self.assertEqual(by_name["Patch"]["current"]["named_valid_value_sites"], 2)
        self.assertEqual(by_name["Patch"]["new_named_valid_site_indexes"], [0, 1])
        self.assertEqual(by_name["Missing"]["current"]["winning_keymap_sites"], 0)
        self.assertTrue(by_name["Original"]["registration_form_hint"])
        self.assertFalse(by_name["Patch"]["registration_form_hint"])
        sites = {row["site_index"]: row for row in result["sites"]}
        self.assertIsNone(sites[0]["baseline_site_index"])
        self.assertEqual(sites[1]["baseline_site_index"], 0)
        self.assertEqual(sites[1]["baseline_values"][0]["raw_value"], -1)
        self.assertEqual(sites[2]["values"][1]["raw_value"], 41)

    def test_different_save_fingerprints_cannot_be_compared(self):
        with self.assertRaises(ValueError):
            compare_coverage(
                [],
                pex_report(),
                values_report(("a" * 64, [])),
                pex_report(),
                values_report(("b" * 64, [])),
            )

    def test_duplicate_or_invalid_observation_is_rejected(self):
        calls = pex_report(pex_site("Patch", 10))
        fingerprint = "a" * 64
        clean = values_report((fingerprint, [value(0, 38)]))
        for rows in (
            [value(0, 38), value(0, 30)],
            [value(3, 38)],
            [value(0, 888)],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                compare_coverage(["Patch"], calls, values_report((fingerprint, rows)), calls, clean)

    def test_saved_value_cannot_promote_unresolved_or_literal_pex_site(self):
        fingerprint = "a" * 64
        for expression in ("unknown", "literal"):
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                call = pex_site("Patch", 10)
                call["key_expression"]["kind"] = expression
                calls = pex_report(call)
                compare_coverage(
                    ["Patch"],
                    calls,
                    values_report((fingerprint, [value(0, 38)])),
                    calls,
                    values_report((fingerprint, [])),
                )


if __name__ == "__main__":
    unittest.main()
