"""Verify that the cutover baseline uses the frozen v1.8 semantic oracle."""

import copy
import importlib.util
import json
import unittest
from unittest.mock import patch

from keybind_manager import view

from .test_projection_publication import CORPUS, sample_result


class TestCutoverBaseline(unittest.TestCase):
    def test_python_measurement_matches_frozen_cases_and_detects_drift(self):
        self.assertIsNotNone(importlib.util.find_spec("tools.cutover_baseline"))
        from tools import cutover_baseline

        fixture = json.loads(CORPUS.read_text(encoding="utf-8"))
        with patch("keybind_manager.keycodes._windows_name", return_value=None):
            shown = view.visible(sample_result(), {"Hidden example"})
            actual = cutover_baseline.python_browse(shown, fixture["cases"])

        self.assertEqual(cutover_baseline.frozen_differences(fixture, actual), [])
        self.assertEqual(len(actual["cases"]), len(fixture["cases"]))
        self.assertEqual(actual["summary"], fixture["projection"]["summary"])
        self.assertTrue(actual["findings"])
        for case in actual["cases"]:
            grouped = [row_id for group in case["groups"] for row_id in group["rowIds"]]
            self.assertEqual(sorted(grouped), case["rowIds"])

        changed = copy.deepcopy(actual)
        changed["cases"][0]["rowIds"] = []
        self.assertIn(
            "case:unicode-casefold:rowIds", cutover_baseline.frozen_differences(fixture, changed)
        )
        self.assertIn(
            "case:unicode-casefold:rowIds", cutover_baseline.engine_differences(actual, changed)
        )

    def test_timing_returns_result_and_nonnegative_median(self):
        self.assertIsNotNone(importlib.util.find_spec("tools.cutover_baseline"))
        from tools import cutover_baseline

        observations = []

        def operation():
            observations.append(1)
            return "sample"

        result, duration = cutover_baseline.timed(operation, 3)
        self.assertEqual(result, "sample")
        self.assertEqual(len(observations), 4)  # Warm-up plus measured repetitions.
        self.assertGreaterEqual(duration, 0)

    def test_report_fails_on_shared_engine_drift_without_needing_node(self):
        from tools import cutover_baseline

        fixture = json.loads(CORPUS.read_text(encoding="utf-8"))
        with patch("keybind_manager.keycodes._windows_name", return_value=None):
            shown = view.visible(sample_result(), {"Hidden example"})
            measured = cutover_baseline.python_browse(shown, fixture["cases"])
        measured["cases"][0]["groups"] = []
        with patch.object(
            cutover_baseline,
            "_node_measurement",
            return_value={"results": measured, "median_ms": 1, "node_version": "synthetic"},
        ):
            report = cutover_baseline.build_report(iterations=1)
        self.assertFalse(report["passed"])
        self.assertTrue(report["parity"]["snapshot_scan_matches_golden"])
        self.assertTrue(report["parity"]["paired_publication_matches_frozen"])
        self.assertIn(
            "case:unicode-casefold:groups", report["parity"]["python_vs_shared_differences"]
        )
        sizes = report["payload_utf8_bytes"]
        self.assertEqual(sizes["paired_total"], sizes["paired_schema2"] + sizes["paired_schema3"])
