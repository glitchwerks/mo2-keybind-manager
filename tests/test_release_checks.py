"""Release evidence must distinguish execution, coverage and live sign-off."""

import unittest
from contextlib import redirect_stderr
from io import StringIO

from tools import release_checks as checks


class TestReport(unittest.TestCase):
    def test_all_ids_have_evidence_without_claiming_live_signoff(self):
        results = {name: ("pass", "") for name in checks.TESTS}
        report, ok = checks.report("1.5.0", "abc123", results)
        self.assertTrue(ok)
        self.assertIn("1.5.0", report)
        self.assertIn("abc123", report)
        for number in range(1, 31):
            self.assertEqual(report.count(f"| {number:02} |"), 1)
        self.assertIn("17/17 covered, 17/17 passed", report)
        self.assertIn("| 29 | not run |", report)
        self.assertIn("| 30 | not run |", report)
        self.assertIn("Live restoration unverified", report)

    def test_missing_and_skipped_full_checks_block_the_run(self):
        for outcome in (None, ("skip", "no display")):
            with self.subTest(outcome=outcome):
                results = {name: ("pass", "") for name in checks.TESTS}
                name = "test_release_three_owners"
                del results[name]
                if outcome:
                    results[name] = outcome
                report, ok = checks.report("1", "abc", results)
                self.assertFalse(ok)
                self.assertIn("16/17 covered, 16/17 passed", report)
                self.assertIn("no display" if outcome else "not run", report)
                self.assertIn("| 27 | " + ("skip" if outcome else "not run"), report)

    def test_failure_cannot_mask_a_gap_in_full_coverage(self):
        other = "test_key_column_fits_long_chords_and_codes_even_after_filtering"
        for outcome in (None, ("skip", "no display")):
            with self.subTest(outcome=outcome):
                results = {name: ("pass", "") for name in checks.TESTS}
                results["test_release_rendered_key_cells"] = ("fail", "clipped")
                if outcome is None:
                    del results[other]
                else:
                    results[other] = outcome
                report, ok = checks.report("1", "abc", results)
                self.assertFalse(ok)
                self.assertIn("| 05 | fail |", report)
                self.assertIn("| 06 | fail |", report)
                self.assertIn("15/17 covered, 15/17 passed", report)

    def test_failure_counts_as_covered_and_blocks_signoff(self):
        results = {name: ("pass", "") for name in checks.TESTS}
        results["test_release_three_owners"] = ("fail", "expected 3 | got 2")
        report, ok = checks.report("1", "abc", results)
        self.assertFalse(ok)
        self.assertIn("17/17 covered, 16/17 passed", report)
        self.assertIn("| 20 | fail |", report)
        self.assertIn("| 27 | fail |", report)
        self.assertIn(r"expected 3 \| got 2", report)

    def test_overlapping_mod_labels_block_visibility_and_its_summary(self):
        results = {name: ("pass", "") for name in checks.TESTS}
        results["test_release_mod_labels_clear_checkboxes"] = ("fail", "overlap")
        report, ok = checks.report("1", "abc", results)
        self.assertFalse(ok)
        self.assertIn("| 12 | fail |", report)
        self.assertIn("| 27 | fail |", report)

    def test_clipped_cells_block_both_affected_checks_and_summary(self):
        results = {name: ("pass", "") for name in checks.TESTS}
        results["test_release_rendered_key_cells"] = ("fail", "F11 clipped")
        report, ok = checks.report("1", "abc", results)
        self.assertFalse(ok)
        self.assertIn("| 05 | fail |", report)
        self.assertIn("| 06 | fail |", report)
        self.assertIn("| 26 | fail |", report)
        self.assertIn("F11 clipped", report)

    def test_unified_ui_failure_blocks_additional_feature_checks(self):
        results = {name: ("pass", "") for name in checks.TESTS}
        results["test_clear_filters_keeps_visibility_grouping_and_assumptions"] = (
            "fail",
            "Clear changed analysis visibility",
        )
        report, ok = checks.report("1", "abc", results)
        self.assertFalse(ok)
        self.assertIn("113-unified-ui — fail", report)
        self.assertIn("Clear changed analysis visibility", report)

    def test_assertion_failure_is_not_a_pass(self):
        class Example(unittest.TestCase):
            def test_example(self):
                self.fail("wrong row")

        with redirect_stderr(StringIO()):
            results, ok = checks.run(Example, ["test_example"])
        self.assertFalse(ok)
        self.assertEqual(results["test_example"], ("fail", "AssertionError: wrong row"))

    def test_multiple_layout_failures_retain_each_measurement(self):
        class Example(unittest.TestCase):
            def test_cells(self):
                for key, needed in (("F11", 174), ("Print Screen", 161)):
                    with self.subTest(key=key):
                        self.assertGreaterEqual(154, needed, key)

        with redirect_stderr(StringIO()):
            results, ok = checks.run(Example, ["test_cells"])
        self.assertFalse(ok)
        status, detail = results["test_cells"]
        self.assertEqual(status, "fail")
        for text in ("F11", "174", "Print Screen", "161"):
            self.assertIn(text, detail)

    def test_skipped_subtest_is_not_a_pass(self):
        class Example(unittest.TestCase):
            def test_example(self):
                with self.subTest(width=800):
                    self.skipTest("host theme missing")

        with redirect_stderr(StringIO()):
            results, ok = checks.run(Example, ["test_example", "test_missing"])
        self.assertFalse(ok)
        self.assertEqual(results["test_example"], ("skip", "host theme missing"))
        self.assertNotIn("test_missing", results)
