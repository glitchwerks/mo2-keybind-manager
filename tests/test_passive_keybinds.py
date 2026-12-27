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
