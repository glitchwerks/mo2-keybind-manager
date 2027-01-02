"""Synthetic comparisons of raw membership and provisional attribution."""

import unittest
from dataclasses import replace

from keybind_manager.parsers.skse_registration import Registration
from tools.probe_passive_keybinds import PassiveReport, PassiveRequest


def report(events, status="observed"):
    """Return a synthetic report with a matching requested scope."""
    expected = PassiveRequest("a" * 32, *("b" * 64,) * 5, "Hero", ())
    return PassiveReport(
        "c" * 32,
        1,
        expected,
        "1.5.97",
        "2.0.20",
        "0.3.2",
        True,
        False,
        0,
        ({"name": "registration_snapshot", "status": status},),
        tuple(events),
    )


def snapshot(handle, value):
    """Represent an observed raw registry membership."""
    return {
        "kind": "registration_snapshot",
        "operation": "subscription",
        "receiver_handle": f"{handle:016x}",
        "raw_key" if isinstance(value, int) else "control": value,
    }


def hook(form, code):
    """Represent a previously forwarded Form subscription attempt."""
    return {
        "kind": "registration_change",
        "operation": "register_key",
        "raw_key": code,
        "receiver_form_id": form,
        "declaring_script": "Form",
        "receiver_present": True,
    }


class TestRegistrySnapshotComparison(unittest.TestCase):
    def test_count_full_handles_separately_from_low32_and_provider_hints(self):
        from tools.probe_registry_snapshot import compare_registry_snapshot

        a, b, c, d = 0x01001234, 0x02002345, 0x03003456, 0x04004567
        slots = {form & 0xFF000000: f"{name}.esp" for form, name in zip((a, b, c, d), "ABCD")}
        providers = {f"{name.lower()}.esp": [f"Patch {name}", name] for name in "ABCD"}
        saved = [
            Registration("key", 38, a, "A.esp"),
            Registration("key", 44, b, "B.esp"),
            Registration("key", 21, a, "A.esp"),
            Registration("key", 888, a, "A.esp"),
            Registration("control", "Activate", a, "A.esp"),
        ]
        live = report(
            [
                snapshot(a, 38),
                snapshot(b | (1 << 32), 44),
                snapshot(c, 56),
                snapshot(d, 33),
                snapshot(a, 888),
                snapshot(a, "Activate"),
                snapshot(b, "Jump"),
                hook(d, 33),
            ]
        )
        result = compare_registry_snapshot(
            live, saved, report([hook(b, 44)]), slots, providers, set("ABCD"), {"C"}
        )
        self.assertEqual(result["snapshot"]["membership_count"], 7)
        self.assertEqual(result["snapshot"]["valid_key_membership_count"], 4)
        self.assertEqual(result["snapshot"]["invalid_key_membership_count"], 1)
        self.assertEqual(result["snapshot"]["control_membership_count"], 2)
        self.assertEqual(result["saved_comparison"]["raw_memberships_in_common"], 3)
        self.assertEqual(result["saved_comparison"]["new_raw_valid_key_memberships"], 3)
        self.assertEqual(result["saved_comparison"]["valid_saved_key_memberships_not_observed"], 2)
        self.assertEqual(result["saved_comparison"]["new_low32_valid_key_pairs"], 2)
        self.assertEqual(result["hook_comparison"]["prior_form_key_pairs_observed"], 1)
        self.assertEqual(
            result["hook_comparison"]["new_valid_codes_beyond_saved_and_prior_hooks"], [33, 56]
        )
        self.assertEqual(
            result["hook_comparison"]["new_valid_codes_beyond_saved_and_all_hooks"], [56]
        )
        self.assertEqual(
            result["hook_comparison"]["new_low32_pairs_beyond_saved_and_prior_hooks"], 2
        )
        self.assertEqual(result["hook_comparison"]["new_low32_pairs_beyond_saved_and_all_hooks"], 1)
        self.assertEqual(
            result["candidate_provider_hints"]["new_beyond_saved_and_prior_hooks"], ["C", "D"]
        )
        self.assertEqual(result["candidate_provider_hints"]["new_beyond_prior_and_offline"], ["D"])
        self.assertEqual(result["candidate_provider_hints"]["new_beyond_all_hooks_and_offline"], [])
        self.assertIn("selected co-save", result["origin_hint_basis"])

    def test_partial_inventory_never_interprets_absence(self):
        from tools.probe_registry_snapshot import compare_registry_snapshot

        saved = [Registration("key", 38, 0x123, None)]
        for status in ("partial", "unavailable"):
            with self.subTest(status=status):
                result = compare_registry_snapshot(
                    report([], status), saved, None, {}, {}, set(), set()
                )
                self.assertIsNone(result["saved_comparison"]["saved_raw_memberships_not_observed"])
                self.assertIsNone(
                    result["saved_comparison"]["valid_saved_key_memberships_not_observed"]
                )
                self.assertEqual(result["snapshot"]["membership_count"], 0)

    def test_alias_attempt_only_counts_as_a_code_match(self):
        from tools.probe_registry_snapshot import compare_registry_snapshot

        alias_attempt = dict(hook(0x123, 38), declaring_script="Alias", receiver_form_id=None)
        result = compare_registry_snapshot(
            report([snapshot(0x123, 38)]), [], report([alias_attempt]), {}, {}, set(), set()
        )
        self.assertEqual(result["hook_comparison"]["prior_distinct_valid_attempt_codes"], [38])
        self.assertEqual(
            result["hook_comparison"]["new_valid_codes_beyond_saved_and_prior_hooks"], []
        )
        self.assertEqual(
            result["hook_comparison"]["new_low32_pairs_beyond_saved_and_prior_hooks"], 1
        )

    def test_different_source_scope_cannot_be_compared(self):
        from tools.probe_registry_snapshot import compare_registry_snapshot

        current = report([])
        prior = replace(current, request=replace(current.request, ess_digest="d" * 64))
        with self.assertRaises(ValueError):
            compare_registry_snapshot(current, [], prior, {}, {}, set(), set())
