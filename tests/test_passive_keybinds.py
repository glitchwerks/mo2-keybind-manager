"""Synthetic validation of the private passive snapshot wire protocol."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from .helpers import TempTree


class TestPassiveReport(unittest.TestCase):
    def setUp(self):
        from tools.probe_passive_keybinds import PassiveRequest

        self.expected = PassiveRequest(
            "a" * 32,
            "b" * 64,
            "c" * 64,
            "d" * 64,
            "e" * 64,
            "f" * 64,
            "Hero",
            (0x123,),
        )

    def _report(self):
        return {
            "schema": "KBM-PASSIVE1",
            "session_id": "a" * 32,
            "load_generation": 1,
            "request_id": self.expected.id,
            "profile_fingerprint": self.expected.profile,
            "load_order_sha256": self.expected.load_order,
            "source_fingerprint": self.expected.source,
            "expected_save": {
                "save_name": self.expected.save,
                "ess_sha256": self.expected.ess_digest,
                "cosave_sha256": self.expected.cosave_digest,
                "identity_verified": False,
            },
            "runtime": "1.5.97",
            "skse_version": "2.0.20",
            "plugin_version": "0.3.0",
            "loaded": True,
            "complete": False,
            "dropped_events": 0,
            "capabilities": [
                {"name": name, "status": status, "detail": "synthetic fixture"}
                for name, status in (
                    ("registration_hook", "unavailable"),
                    ("passive_mcm", "unavailable"),
                    ("recipient_snapshot", "observed"),
                    ("control_map_raw", "partial"),
                    ("registration_descriptors", "partial"),
                )
            ],
            "events": [
                {
                    "seq": 1,
                    "kind": "recipient",
                    "operation": "resolve",
                    "saved_handle": "0000000000000123",
                    "receiver_handle": "0000000000000456",
                    "attached_script": "Example",
                },
                {
                    "seq": 2,
                    "kind": "control_map",
                    "operation": "mapping",
                    "control": "Activate",
                    "context": 0,
                    "device": 0,
                    "raw_key": 18,
                    "raw_modifier": 0,
                    "index_in_context": 0,
                    "remappable": True,
                    "linked": False,
                    "group_flags": 4,
                },
                {
                    "seq": 3,
                    "kind": "native_descriptor",
                    "operation": "descriptor",
                    "declaring_script": "Form",
                    "function": "RegisterForKey",
                    "native": True,
                    "is_static": False,
                    "parameter_count": 1,
                    "parameter_type": 3,
                    "return_type": 0,
                    "detail": "metadata_matches_expected; ABI not proven",
                },
            ],
        }

    def _read(self, report):
        from tools.probe_passive_keybinds import _read_snapshot_report

        with TempTree({"passive-runtime.json": json.dumps(report).encode()}) as root:
            return _read_snapshot_report(Path(root, "passive-runtime.json"), self.expected)

    def test_current_disabled_scaffold_rejects_hypothetical_snapshot_events(self):
        from tools.probe_passive_keybinds import read_passive_report

        report = self._report()
        with TempTree({"passive-runtime.json": json.dumps(report).encode()}) as root:
            with self.assertRaisesRegex(ValueError, "cannot emit live observations"):
                read_passive_report(Path(root, "passive-runtime.json"), self.expected)
        report["events"] = []
        for capability in report["capabilities"]:
            capability["status"] = "unavailable"
        with TempTree({"passive-runtime.json": json.dumps(report).encode()}) as root:
            actual = read_passive_report(Path(root, "passive-runtime.json"), self.expected)
        self.assertFalse(actual.complete)
        self.assertFalse(actual.events)

    def test_request_round_trip(self):
        from tools.probe_passive_keybinds import read_request

        with TempTree({"request.txt": self.expected.encode()}) as root:
            self.assertEqual(read_request(Path(root, "request.txt")), self.expected)

    def test_create_request_rejects_changed_selected_file(self):
        from tools.probe_passive_keybinds import create_request

        with TempTree({"Hero.ess": b"ess", "Hero.skse": b"original"}) as root:
            ess, cosave = Path(root, "Hero.ess"), Path(root, "Hero.skse")
            output = Path(root, "request.txt")

            def change_after_digest(path):
                self.assertEqual(path, cosave)
                path.write_bytes(b"changed")
                return []

            with (
                patch(
                    "tools.probe_passive_keybinds.read_registrations",
                    side_effect=change_after_digest,
                ),
                self.assertRaises(ValueError),
            ):
                create_request(ess, cosave, "b" * 64, "c" * 64, "d" * 64, output)
            self.assertFalse(output.exists())

    def test_snapshot_is_echoed_partial_evidence(self):
        result = self._read(self._report())
        self.assertFalse(result.complete)
        self.assertFalse(result.identity_verified)
        self.assertEqual(result.events[0]["attached_script"], "Example")
        self.assertEqual(result.events[1]["raw_key"], 18)

    def test_wrong_hash_or_claim_of_verified_identity_rejected(self):
        report = self._report()
        report["expected_save"]["ess_sha256"] = "1" * 64
        with self.assertRaises(ValueError):
            self._read(report)
        report = self._report()
        report["expected_save"]["identity_verified"] = True
        with self.assertRaises(ValueError):
            self._read(report)

    def test_reject_stale_sequence_and_unrequested_recipient(self):
        report = self._report()
        report["events"][2]["seq"] = 1
        with self.assertRaises(ValueError):
            self._read(report)
        report = self._report()
        report["events"][0]["saved_handle"] = "0000000000000999"
        with self.assertRaises(ValueError):
            self._read(report)

    def test_reject_claim_of_complete_with_unavailable_hook_or_drops(self):
        report = self._report()
        report["complete"] = True
        with self.assertRaises(ValueError):
            self._read(report)
        report = self._report()
        report["dropped_events"] = 1
        self.assertEqual(self._read(report).dropped_events, 1)

    def test_reject_events_from_failed_load(self):
        report = self._report()
        report["loaded"] = False
        with self.assertRaises(ValueError):
            self._read(report)

    def test_reject_invalid_control_mapping_type(self):
        report = self._report()
        report["events"][1]["device"] = True
        with self.assertRaises(ValueError):
            self._read(report)

    def test_reject_duplicate_capability(self):
        report = self._report()
        report["capabilities"].append(report["capabilities"][0])
        with self.assertRaises(ValueError):
            self._read(report)

    def test_reject_unavailable_capability_with_events(self):
        report = self._report()
        report["capabilities"][2]["status"] = "unavailable"
        with self.assertRaises(ValueError):
            self._read(report)

    def test_reject_claim_of_hook_observation_in_snapshot_only_version(self):
        report = self._report()
        report["capabilities"][0]["status"] = "observed"
        with self.assertRaises(ValueError):
            self._read(report)
        report = self._report()
        report["capabilities"][1]["status"] = "observed"
        with self.assertRaises(ValueError):
            self._read(report)
        report = self._report()
        report["events"].append(
            {"seq": 4, "kind": "registration_change", "operation": "register_key", "raw_key": 42}
        )
        with self.assertRaises(ValueError):
            self._read(report)

    def test_reject_unrecognized_plugin_version(self):
        report = self._report()
        report["plugin_version"] = "9.9.0"
        with self.assertRaises(ValueError):
            self._read(report)

    def _hook_report(self):
        report = self._report()
        report["plugin_version"] = "0.3.1"
        for capability in report["capabilities"]:
            capability["status"] = (
                "partial" if capability["name"] == "registration_hook" else "unavailable"
            )
        report["events"] = [
            {
                "seq": 1,
                "kind": "registration_change",
                "operation": "register_key",
                "declaring_script": "Form",
                "function": "RegisterForKey",
                "raw_key": 38,
                "receiver_present": True,
                "receiver_form_id": 0x123456,
                "during_load": True,
                "detail": "native callback forwarded; mutation unverified",
            },
            {
                "seq": 2,
                "kind": "registration_change",
                "operation": "unregister_all_controls",
                "declaring_script": "Alias",
                "function": "UnregisterForAllControls",
                "receiver_present": True,
                "receiver_alias_id": 0,
                "during_load": False,
                "detail": "native callback forwarded; mutation unverified",
            },
        ]
        return report

    def _read_producer(self, report):
        from tools.probe_passive_keybinds import read_passive_report

        with TempTree({"passive-runtime.json": json.dumps(report).encode()}) as root:
            return read_passive_report(Path(root, "passive-runtime.json"), self.expected)

    def test_registration_hook_producer_accepts_forwarded_invocations_only(self):
        result = self._read_producer(self._hook_report())
        self.assertFalse(result.complete)
        self.assertFalse(result.identity_verified)
        self.assertEqual(result.events[0]["raw_key"], 38)
        self.assertTrue(result.events[0]["during_load"])
        self.assertFalse(result.events[1]["during_load"])

    def _registry_report(self):
        report = self._hook_report()
        report["plugin_version"] = "0.3.2"
        report["capabilities"].append(
            {"name": "registration_snapshot", "status": "observed", "detail": "synthetic"}
        )
        report["events"].extend(
            [
                {
                    "seq": 3,
                    "kind": "registration_snapshot",
                    "operation": "subscription",
                    "receiver_handle": "0000000100123456",
                    "raw_key": 38,
                    "detail": "SKSE key registry membership at snapshot; "
                    "recipient is current raw VM handle",
                },
                {
                    "seq": 4,
                    "kind": "registration_snapshot",
                    "operation": "subscription",
                    "receiver_handle": "0000000100123456",
                    "control": "Activate",
                    "detail": "SKSE control registry membership at snapshot; "
                    "recipient is current raw VM handle",
                },
            ]
        )
        return report

    def test_registry_snapshot_producer_accepts_raw_membership(self):
        result = self._read_producer(self._registry_report())
        self.assertEqual(result.plugin_version, "0.3.2")
        self.assertEqual(result.events[2]["receiver_handle"], "0000000100123456")
        self.assertEqual(result.events[3]["control"], "Activate")
        self.assertFalse(result.identity_verified)

    def test_registry_snapshot_rejects_invalid_membership(self):
        for fields in (
            {"control": "Activate"},
            {"raw_key": None},
            {"receiver_handle": None},
            {"saved_handle": "0000000100123456"},
            {"receiver_form_id": 0x123456},
            {"caller_script": "Unverified"},
            {"attached_script": "Unverified"},
            {"detail": "unverified statement"},
        ):
            with self.subTest(fields=fields):
                report = self._registry_report()
                report["events"][2].update(fields)
                with self.assertRaises(ValueError):
                    self._read_producer(report)

    def test_registry_snapshot_requires_version_capability_and_unique_rows(self):
        for update in (
            lambda report: report.update(plugin_version="0.3.1"),
            lambda report: report["capabilities"].pop(),
            lambda report: report["capabilities"][-1].update(status="unavailable"),
            lambda report: report["events"].append(dict(report["events"][2], seq=5)),
            lambda report: report.update(skse_version="2.0.19"),
        ):
            with self.subTest(update=update):
                report = self._registry_report()
                update(report)
                with self.assertRaises(ValueError):
                    self._read_producer(report)

    def _runtime_capture_report(self):
        report = self._registry_report()
        report["plugin_version"] = "0.3.3"
        next(cap for cap in report["capabilities"] if cap["name"] == "control_map_raw")[
            "status"
        ] = "observed"
        report["capabilities"].extend(
            {"name": name, "status": "observed", "detail": "synthetic test"}
            for name in ("input_query", "native_listener_snapshot")
        )
        report["events"].extend(
            [
                {
                    "seq": 5,
                    "kind": "control_map",
                    "operation": "mapping",
                    "control": "Activate",
                    "context": 0,
                    "device": 0,
                    "raw_key": 18,
                    "raw_modifier": 0,
                    "index_in_context": 0,
                    "remappable": True,
                    "linked": False,
                    "group_flags": 4,
                },
                {
                    "seq": 6,
                    "kind": "input_query",
                    "operation": "query",
                    "declaring_script": "Input",
                    "function": "IsKeyPressed",
                    "raw_key": 33,
                    "caller_script": "Example",
                    "caller_function": "Update",
                    "during_load": False,
                    "detail": "key_poll_argument",
                },
                {
                    "seq": 7,
                    "kind": "native_listener",
                    "operation": "listener",
                    "native_module": "Example.dll",
                    "listener_index": 0,
                    "detail": "vtable image owner; input filter unknown",
                },
            ]
        )
        return report

    def test_three_runtime_capture_points_have_distinct_evidence(self):
        result = self._read_producer(self._runtime_capture_report())
        self.assertFalse(result.complete)
        self.assertEqual(result.events[-2]["caller_script"], "Example")
        self.assertEqual(result.events[-1]["native_module"], "Example.dll")

    def test_runtime_capture_rejects_misleading_or_legacy_observations(self):
        for update in (
            lambda report: report.update(plugin_version="0.3.2"),
            lambda report: report["events"][-1].update(native_module="C:/Private/Example.dll"),
            lambda report: report["events"][-1].update(raw_key=33),
            lambda report: report["events"][-2].update(caller_function=None),
            lambda report: report["events"][-2].update(query_device=0),
            lambda report: report["events"].append(dict(report["events"][-1], seq=8)),
            lambda report: report["events"][-1].update(listener_index=1),
            lambda report: report["events"][-1].update(
                native_module=None,
                detail="listener vtable image has no attributable module; owner unknown",
            ),
            lambda report: report["events"][-3].update(raw_modifier=None),
        ):
            with self.subTest(update=update):
                report = self._runtime_capture_report()
                update(report)
                with self.assertRaises(ValueError):
                    self._read_producer(report)

    def test_mapped_key_query_preserves_device_and_unbound_result(self):
        report = self._runtime_capture_report()
        report["events"][-2].update(
            function="GetMappedKey",
            control="Activate",
            raw_key=0xFFFFFFFF,
            query_device=0xFF,
            detail="mapped_key_result",
        )
        result = self._read_producer(report)
        self.assertEqual(result.events[-2]["raw_key"], 0xFFFFFFFF)
        self.assertEqual(result.events[-2]["query_device"], 0xFF)

    def test_registration_summary_counts_candidates_and_never_confirms_mutations(self):
        from keybind_manager.parsers.skse_registration import Registration
        from tools.probe_passive_keybinds import summarize_registration_calls

        report = self._hook_report()
        first = report["events"][0]
        report["events"].extend(
            [
                dict(first, seq=3, during_load=False),
                dict(first, seq=4, during_load=False, raw_key=44),
                dict(first, seq=5, during_load=False, raw_key=0xFFFFFFFF),
            ]
        )
        result = self._read_producer(report)
        summary = summarize_registration_calls(
            result, [Registration("key", 38, 0x123456, "Example.esp")]
        )
        self.assertEqual(summary["forwarded_calls"], 5)
        self.assertEqual(summary["valid_register_key_calls"], 3)
        self.assertEqual(summary["distinct_known_form_key_pairs"], 2)
        self.assertEqual(summary["form_key_pairs_matching_saved_low32"], 1)
        self.assertEqual(summary["form_key_pairs_without_saved_low32_match"], 1)
        self.assertEqual(summary["after_load_calls"], 4)

    def test_registration_hook_rejects_unproven_or_inconsistent_event_identity(self):
        for fields in (
            {"function": "UnregisterForKey"},
            {"receiver_handle": "0000000000001234"},
            {"caller_script": "NotValidated"},
            {"receiver_present": False},
            {"receiver_alias_id": 1},
            {"declaring_script": "Alias"},
            {"during_load": None},
            {"receiver_form_id": True},
            {"receiver_form_id": None},
            {"detail": "mutation confirmed"},
        ):
            with self.subTest(fields=fields):
                report = self._hook_report()
                report["events"][0].update(fields)
                with self.assertRaises(ValueError):
                    self._read_producer(report)

    def test_registration_hook_rejects_inactive_capabilities(self):
        report = self._hook_report()
        report["capabilities"][0]["status"] = "unavailable"
        with self.assertRaises(ValueError):
            self._read_producer(report)
        report = self._hook_report()
        report["capabilities"][2]["status"] = "observed"
        with self.assertRaises(ValueError):
            self._read_producer(report)
        report = self._hook_report()
        report["capabilities"][0]["status"] = "observed"
        report["dropped_events"] = 1
        with self.assertRaises(ValueError):
            self._read_producer(report)

    def test_observed_hook_requires_all_verified_descriptors(self):
        report = self._hook_report()
        report["capabilities"][0]["status"] = "observed"
        with self.assertRaises(ValueError):
            self._read_producer(report)
        report["capabilities"][4]["status"] = "observed"
        descriptor = self._report()["events"][2]
        for script in ("Form", "Alias", "ActiveMagicEffect"):
            for name in (
                "RegisterForKey",
                "UnregisterForKey",
                "UnregisterForAllKeys",
                "RegisterForControl",
                "UnregisterForControl",
                "UnregisterForAllControls",
            ):
                all_values = "All" in name
                report["events"].append(
                    dict(
                        descriptor,
                        seq=len(report["events"]) + 1,
                        declaring_script=script,
                        function=name,
                        parameter_count=0 if all_values else 1,
                        parameter_type=None if all_values else 3 if "Key" in name else 2,
                        detail="metadata_matches_expected; callback verified",
                    )
                )
        self.assertEqual(len(self._read_producer(report).events), 20)

    def test_registration_cannot_contradict_failed_descriptor(self):
        report = self._hook_report()
        report["capabilities"][4]["status"] = "partial"
        report["events"].append(
            dict(self._report()["events"][2], seq=3, detail="native_callback_already_modified")
        )
        with self.assertRaises(ValueError):
            self._read_producer(report)

    def test_create_request_does_not_replace_existing_output(self):
        from tools.probe_passive_keybinds import create_request

        with TempTree({"Hero.ess": b"ess", "Hero.skse": b"cosave", "request.txt": b"old"}) as root:
            output = Path(root, "request.txt")
            with (
                patch("tools.probe_passive_keybinds.read_registrations", return_value=[]),
                self.assertRaises(FileExistsError),
            ):
                create_request(
                    Path(root, "Hero.ess"),
                    Path(root, "Hero.skse"),
                    "b" * 64,
                    "c" * 64,
                    "d" * 64,
                    output,
                )
            self.assertEqual(output.read_bytes(), b"old")

    def test_observed_descriptor_inventory_must_be_unique_and_complete(self):
        report = self._report()
        report["capabilities"][4]["status"] = "observed"
        with self.assertRaises(ValueError):
            self._read(report)
        descriptor = report["events"].pop()
        for script in ("Form", "Alias", "ActiveMagicEffect"):
            for name in (
                "RegisterForKey",
                "UnregisterForKey",
                "UnregisterForAllKeys",
                "RegisterForControl",
                "UnregisterForControl",
                "UnregisterForAllControls",
            ):
                all_keys = "All" in name
                report["events"].append(
                    dict(
                        descriptor,
                        seq=len(report["events"]) + 1,
                        declaring_script=script,
                        function=name,
                        parameter_count=0 if all_keys else 1,
                        parameter_type=None if all_keys else 3 if "Key" in name else 2,
                    )
                )
        self.assertEqual(len(self._read(report).events), 20)
        report["events"][-1]["parameter_count"] = 1
        with self.assertRaises(ValueError):
            self._read(report)
        report = self._report()
        report["events"].append(dict(report["events"][-1], seq=4))
        with self.assertRaises(ValueError):
            self._read(report)
