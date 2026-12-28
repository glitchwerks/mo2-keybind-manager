"""Runtime capture evidence is measured without inventing mod actions."""

import unittest

from tools.probe_runtime_capture import compare_control_map, compare_providers


class TestRuntimeCaptureComparison(unittest.TestCase):
    def test_controls_compare_per_context_event_device_and_key(self):
        events = [
            {
                "kind": "control_map",
                "context": 0,
                "device": 0,
                "control": "Activate",
                "raw_key": 18,
            },
            {"kind": "control_map", "context": 0, "device": 0, "control": "Jump", "raw_key": 57},
            {
                "kind": "control_map",
                "context": 0,
                "device": 1,
                "control": "Activate",
                "raw_key": 255,
            },
        ]
        offline = {("gameplay", "activate", "keyboard", 18), ("gameplay", "jump", "keyboard", 33)}
        observed = compare_control_map(events, offline, "observed")
        self.assertEqual(observed["valid_named_mappings"], 2)
        self.assertEqual(observed["matching_offline_mappings"], 1)
        self.assertEqual(observed["additional_runtime_mappings"], 1)
        self.assertEqual(observed["offline_mappings_absent"], 1)
        self.assertEqual(observed["new_action_device_identities"], 0)
        self.assertEqual(observed["new_action_device_key_values_ignoring_context"], 1)
        partial = compare_control_map(events, offline, "partial")
        self.assertIsNone(partial["offline_mappings_absent"])

    def test_ae_file_header_difference_does_not_imply_new_key_values(self):
        events = [
            {"kind": "control_map", "context": 16, "device": 0, "control": "Accept", "raw_key": 18}
        ]
        offline = {("creations menu", "accept", "keyboard", 18)}
        observed = compare_control_map(events, offline, "observed")
        self.assertEqual(observed["additional_runtime_mappings"], 1)
        self.assertEqual(observed["runtime_only_mappings_with_value_in_another_offline_context"], 1)
        self.assertEqual(observed["new_action_device_key_values_ignoring_context"], 0)

    def test_listener_ownership_does_not_increase_key_value_coverage(self):
        events = [
            {
                "kind": "input_query",
                "function": "IsKeyPressed",
                "raw_key": 33,
                "caller_script": "Poller",
            },
            {
                "kind": "input_query",
                "function": "IsKeyPressed",
                "raw_key": 56,
                "caller_script": None,
            },
            {
                "kind": "input_query",
                "function": "IsKeyPressed",
                "raw_key": 888,
                "caller_script": "Other",
            },
            {"kind": "native_listener", "native_module": "Native.dll", "listener_index": 0},
        ]
        result = compare_providers(
            events,
            {"Already", "Polling", "Native"},
            {"Already"},
            {"poller.pex": ["Polling"], "other.pex": ["Already"]},
            {"native.dll": ["Native"]},
        )
        self.assertEqual(result["query"]["new_candidate_value_hints"], ["Polling"])
        self.assertEqual(result["listener"]["new_candidate_capability_hints"], ["Native"])
        self.assertEqual(result["combined_candidate_value_hints"], ["Already", "Polling"])
        self.assertEqual(result["query"]["unattributed_valid_queries"], 1)
