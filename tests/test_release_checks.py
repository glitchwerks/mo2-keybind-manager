"""Release evidence must distinguish execution, coverage and live sign-off."""

import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from subprocess import CompletedProcess
from unittest.mock import patch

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
        other = "shared_browse_chromium"
        for outcome in (None, ("skip", "no display")):
            with self.subTest(outcome=outcome):
                results = {name: ("pass", "") for name in checks.TESTS}
                results["shared_browse_model"] = ("fail", "clipped")
                if outcome is None:
                    del results[other]
                else:
                    results[other] = outcome
                report, ok = checks.report("1", "abc", results)
                self.assertFalse(ok)
                self.assertIn("| 05 | fail |", report)
                self.assertIn("| 06 | fail |", report)
                self.assertIn("11/17 covered, 11/17 passed", report)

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
        results["shared_browse_chromium"] = ("fail", "F11 clipped")
        report, ok = checks.report("1", "abc", results)
        self.assertFalse(ok)
        self.assertIn("| 05 | fail |", report)
        self.assertIn("| 06 | fail |", report)
        self.assertIn("| 26 | fail |", report)
        self.assertIn("F11 clipped", report)

    def test_unified_ui_failure_blocks_additional_feature_checks(self):
        results = {name: ("pass", "") for name in checks.TESTS}
        results["test_native_visibility_keyboard_restore_and_round_trip"] = (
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


class TestBrowserEvidence(unittest.TestCase):
    def test_completed_node_suite_requires_executed_tests_and_no_skips(self):
        prefix = "# tests 8\n# pass 8\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n"
        for output, returncode, expected in (
            (prefix, 0, "pass"),
            (prefix.replace("# skipped 0", "# skipped 1"), 0, "skip"),
            (prefix.replace("# cancelled 0", "# cancelled 1"), 0, "skip"),
            (prefix.replace("# tests 8", "# tests 0"), 0, "fail"),
            ("", 0, "fail"),
            (prefix, 1, "fail"),
        ):
            with (
                self.subTest(expected=expected, returncode=returncode),
                patch(
                    "tools.release_checks.subprocess.run",
                    return_value=CompletedProcess([], returncode, stdout=output, stderr=""),
                ),
            ):
                with redirect_stdout(StringIO()):
                    outcome, ok = checks.run_browser("tests/shared-browse-dom.test.cjs")
                self.assertEqual(outcome[0], expected)
                self.assertEqual(ok, expected == "pass")

    def test_unavailable_node_is_not_checked_as_pass(self):
        with patch("tools.release_checks.subprocess.run", side_effect=FileNotFoundError("node")):
            outcome, ok = checks.run_browser("tests/shared-browse-dom.test.cjs")
        self.assertEqual(outcome[0], "not run")
        self.assertFalse(ok)
