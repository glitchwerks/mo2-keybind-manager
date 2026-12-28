"""The target report separates named saved assignments from weaker evidence."""

import unittest

from tools.probe_papyrus_gap_coverage import summarize_scope


def site(provider, kind, method, expression, label=None):
    return {
        "winning_provider": provider,
        "script": "Menu",
        "kind": kind,
        "method": method,
        "label": label,
        "key_expression": {"kind": expression},
    }


def value(index, status, raw):
    return {"site_index": index, "status": status, "raw_value": raw}


class TestPapyrusGapCoverage(unittest.TestCase):
    def test_named_saved_values_are_separate_from_literals_updates_and_polls(self):
        scope = {
            "plain_skyui_mcm_candidate_mods": ["Saved", "Global", "Other", "Unknown", "Empty"],
            "prior_value_hint_providers": ["Prior"],
        }
        pex = {
            "schema": 1,
            "candidate_details": {name: {} for name in scope["plain_skyui_mcm_candidate_mods"]},
            "sites": [
                site("Saved", "keymap", "AddKeyMapOption", "member", "Toggle"),
                site("Global", "keymap", "AddKeyMapOption", "global_member", "Run"),
                site("Other", "keymap", "AddKeyMapOption", "literal", "Other"),
                site("Other", "keymap_update", "SetKeyMapOptionValue", "member"),
                site("Saved", "poll", "IsKeyPressed", "member"),
                site("Unknown", "registration", "RegisterForKey", "member"),
                site("Global", "keymap_update", "SetKeyMapOptionValue", "global_member"),
                site("Saved", "keymap", "AddKeyMapOption", "member", "Cleared"),
            ],
        }
        selected = "a" * 64
        saved = {
            "schema": 1,
            "saves": [
                {
                    "ess_sha256": selected,
                    "observations": [
                        value(0, "valid_key_value", 38),
                        value(7, "unbound_value", -1),
                    ],
                    "call_observations": [
                        value(2, "valid_key_value", 30),
                        value(3, "valid_key_value", 42),
                        value(4, "valid_key_value", 33),
                        value(5, "unknown_value", 888),
                        value(6, "unsupported_expression", None),
                    ],
                }
            ],
        }
        globals_report = {
            "schema": 1,
            "saves": [
                {
                    "ess_sha256": selected,
                    "observations": [
                        value(1, "valid_key_value", 56),
                        value(6, "valid_key_value", 45),
                    ],
                }
            ],
        }
        result = summarize_scope(scope, pex, saved, globals_report, selected)
        summary = result["summary"]
        self.assertEqual(summary["named_saved_valid_sites"], 2)
        self.assertEqual(
            summary["named_saved_valid_by_source"], {"saved_member": 1, "saved_global": 1}
        )
        self.assertEqual(summary["named_literal_sites"], 1)
        self.assertEqual(summary["other_valid_call_sites"], 3)
        self.assertEqual(summary["named_saved_clear_sites"], 1)
        self.assertEqual(summary["unknown_value_sites"], 1)
        self.assertEqual(summary["target_providers_with_winning_sites"], 4)
        self.assertEqual(summary["combined_prior_or_named_saved_providers"], 3)
        self.assertEqual(summary["combined_value_evidence_providers"], 4)
        self.assertEqual(result["new_named_saved_provider_hints"], ["Global", "Saved"])
        self.assertTrue(
            all(not row["confirmed_action"] for c in result["candidates"] for row in c["sites"])
        )

        # A second authoritative result for the same call is an evidence mismatch.
        globals_report["saves"][0]["observations"].append(value(0, "valid_key_value", 38))
        with self.assertRaisesRegex(ValueError, "Multiple value sources"):
            summarize_scope(scope, pex, saved, globals_report, selected)
