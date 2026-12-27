"""Diagnostic evidence retains uncertainty and never merges controls by key or label."""

import contextlib
import io
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from keybind_manager.discovery import (
    BindingIdentity,
    KeyState,
    Kind,
    Observation,
    Persistence,
    Quality,
    RunIdentity,
    mcm_observations,
    merge_observations,
    read_observations,
    registration_observations,
    summarize,
)
from tools.probe_discovery_coverage import main


class TestDiscoveryEvidence(unittest.TestCase):
    def setUp(self):
        self.scope = RunIdentity(
            profile="test", sources_digest="sources", ess_sha256="a" * 64, verified=True
        )
        self.identity = BindingIdentity("Test Mod", "property", ("000100", "Script", "First"))
        self.configured = Observation(
            Kind.CONFIGURED,
            self.scope,
            ("Script", "First"),
            "member",
            raw_key=32,
            key_state=KeyState.VALID,
            identity=self.identity,
            quality=Quality.VERIFIED,
            persistence=Persistence.PERSISTED,
            modifiers=None,
            label="Action",
        )

    def test_same_key_label_and_owner_on_distinct_actions_remain_distinct(self):
        other = replace(
            self.configured,
            identity=BindingIdentity("Test Mod", "property", ("000100", "Script", "Second")),
        )
        result = merge_observations([self.configured, other])
        self.assertEqual(len(result.associations), 2)
        self.assertEqual(len(result.unresolved), 0)
        self.assertTrue(all(item.value.modifiers is None for item in result.associations))

    def test_same_script_on_two_forms_or_two_scripts_on_one_form_remains_distinct(self):
        second_form = replace(
            self.configured,
            identity=BindingIdentity("Test Mod", "property", ("000200", "Script", "First")),
        )
        second_script = replace(
            self.configured,
            identity=BindingIdentity("Test Mod", "property", ("000100", "OtherScript", "First")),
        )
        self.assertEqual(
            len(merge_observations([self.configured, second_form, second_script]).associations), 3
        )

    def test_explicit_clear_supersedes_declaration_for_same_identity(self):
        default = replace(self.configured, kind=Kind.DECLARATION, persistence=Persistence.DECLARED)
        cleared = replace(self.configured, raw_key=-1, key_state=KeyState.UNBOUND)
        result = merge_observations([default, cleared])
        self.assertEqual(result.associations[0].value, cleared)
        self.assertEqual(result.associations[0].evidence, (default, cleared))

    def test_conflicting_actual_values_are_not_selected_or_resolved(self):
        different = replace(self.configured, raw_key=33)
        result = merge_observations([self.configured, different])
        self.assertIsNone(result.associations[0].value)
        self.assertEqual(result.unresolved, (self.configured, different))

    def test_repeated_display_slots_and_subscription_cannot_establish_identity(self):
        display = replace(self.configured, kind=Kind.MCM_DISPLAY, identity=None)
        second_page = replace(display, subject=("other-page", "First"))
        registration = replace(self.configured, kind=Kind.SUBSCRIPTION, identity=None)
        result = merge_observations([display, second_page, registration])
        self.assertFalse(result.associations)
        self.assertEqual(len(result.unresolved), 3)

    def test_same_correlated_identity_deduplicates_repeated_verified_evidence(self):
        duplicate = replace(self.configured, origin="another observation")
        result = merge_observations([self.configured, duplicate])
        self.assertEqual(len(result.associations), 1)
        self.assertEqual(len(result.associations[0].evidence), 2)
        self.assertEqual(len(result.observations), 2)

    def test_unverified_or_different_scope_keeps_evidence_separate(self):
        unverified = replace(self.configured, scope=replace(self.scope, verified=False))
        changed = replace(self.configured, scope=replace(self.scope, sources_digest="changed"))
        result = merge_observations([self.configured, unverified, changed])
        self.assertEqual(len(result.associations), 2)
        self.assertEqual(result.unresolved, (unverified,))

    def test_quality_candidate_never_creates_verified_association(self):
        candidate = replace(self.configured, quality=Quality.CANDIDATE)
        result = merge_observations([candidate])
        self.assertFalse(result.associations)
        self.assertEqual(result.unresolved, (candidate,))

    def test_live_only_configured_value_does_not_become_verified_saved_value(self):
        live = replace(self.configured, persistence=Persistence.LIVE)
        result = merge_observations([live])
        self.assertIsNone(result.associations[0].value)
        self.assertEqual(result.unresolved, (live,))

    def test_valid_state_requires_actual_supported_code(self):
        with self.assertRaises(ValueError):
            replace(self.configured, raw_key=True)
        with self.assertRaises(ValueError):
            replace(self.configured, raw_key=0)


def registration_report():
    return {
        "cosave_sha256": "a" * 64,
        "registration_count": 2,
        "registrations": [
            {
                "event": "key",
                "value": 32,
                "handle": "0000000000000001",
                "form_plugin_hint": "Sample.esp",
                "loose_plugin_providers": ["Patch", "Sample"],
                "runtime_script_providers": {"SampleScript": ["Script Owner"]},
            },
            {
                "event": "control",
                "value": "Jump",
                "handle": "0000000000000001",
                "form_plugin_hint": "Sample.esp",
            },
        ],
    }


def mcm_report():
    return {
        "schema": 1,
        "complete": False,
        "roster_source": "registered_instances",
        "requested_cosave_sha256": "a" * 64,
        "request_id": "b" * 32,
        "save_name": "private character name",
        "summary": {},
        "menus": [
            {
                "registry_index": 0,
                "status": "complete",
                "menu_name": "Test MCM",
                "form_id": "00000100",
                "script": "Script",
                "plugin": "Sample.esp",
                "loose_script_providers": ["Script Owner"],
                "loose_plugin_providers": ["Sample"],
                "pages": [
                    {
                        "index": index,
                        "status": "complete",
                        "name": "Test page",
                        "options": [{"index": 1, "key_code": -1, "flags": 0, "label": "Action"}],
                    }
                    for index in (-1, 0)
                ],
            }
        ],
    }


class TestReportAdapters(unittest.TestCase):
    def test_registration_report_adapts_hints_without_claiming_verified_action(self):
        rows = registration_observations(registration_report())
        self.assertEqual([row.key_state for row in rows], [KeyState.VALID, KeyState.NAMED_CONTROL])
        summary = summarize(merge_observations(rows), ["Sample", "Script Owner"])
        self.assertEqual(summary["verified_configured_actions"], 0)
        self.assertEqual(summary["sources"]["subscription"]["distinct_recipients"], 1)
        self.assertEqual(summary["sources"]["subscription"]["candidate_provider_union_matches"], 2)

    def test_mcm_repeated_pages_are_observations_not_unique_actions(self):
        rows = mcm_observations(mcm_report())
        self.assertEqual([row.key_state for row in rows], [KeyState.UNBOUND, KeyState.UNBOUND])
        self.assertNotEqual(rows[0].subject, rows[1].subject)
        self.assertFalse(merge_observations(rows).associations)

    def test_duplicate_subscription_or_mcm_slot_rejected(self):
        data = registration_report()
        data["registrations"].append(data["registrations"][0])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            registration_observations(data)
        data = mcm_report()
        page = data["menus"][0]["pages"][0]
        page["options"].append(page["options"][0])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            mcm_observations(data)

    def test_duplicate_page_or_registry_rejected_even_with_disjoint_slots(self):
        data = mcm_report()
        menu = data["menus"][0]
        duplicate_page = {**menu["pages"][0], "options": []}
        menu["pages"].append(duplicate_page)
        with self.assertRaisesRegex(ValueError, "Duplicate MCM page"):
            mcm_observations(data)
        data = mcm_report()
        data["menus"].append({**data["menus"][0], "pages": []})
        with self.assertRaisesRegex(ValueError, "Duplicate MCM registry"):
            mcm_observations(data)

    def test_bounded_reader_rejects_duplicate_json_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.json"
            path.write_text('{"registrations": [], "registrations": []}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                read_observations(path)

    def test_cli_summarizes_existing_reports_without_private_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            report = directory / "private-character.json"
            report.write_text(json.dumps(mcm_report()), encoding="utf-8")
            inventory = directory / "inventory.json"
            inventory.write_text(
                json.dumps({"plain_skyui_mcm_candidate_mods": ["Sample", "Script Owner"]}),
                encoding="utf-8",
            )
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                main([str(report), "--inventory", str(inventory)])
            output = stream.getvalue()
        summary = json.loads(output)["combined"]
        self.assertEqual(summary["observations"], 2)
        self.assertEqual(summary["candidate_count"], 2)
        self.assertEqual(summary["incomplete_reports"], 1)
        self.assertEqual(summary["observations_in_incomplete_reports"], 2)
        for private in ("private character name", "private-character", "a" * 64, "b" * 32):
            self.assertNotIn(private, output)


if __name__ == "__main__":
    unittest.main()
