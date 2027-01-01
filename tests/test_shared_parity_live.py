"""Verify live comparison evidence without opening an installed MO2 instance."""

import unittest
from types import SimpleNamespace

from tools import kbm_shared_live as live


class TestSharedParityEvidence(unittest.TestCase):
    def test_projection_identity_ignores_only_publication_revision(self):
        self.assertTrue(hasattr(live, "projection_content"))
        content = {"schema": 3, "profile": "Example", "rows": [{"id": 1}]}
        first = {**content, "generation": 1, "generatedUtc": "early", "publicationId": "a"}
        second = {**content, "generation": 7, "generatedUtc": "late", "publicationId": "b"}
        self.assertEqual(live.projection_content(first), live.projection_content(second))
        self.assertNotEqual(
            live.projection_content(first), live.projection_content({**second, "profile": "Other"})
        )

    def test_compare_requires_matching_binding_identity_not_just_count(self):
        self.assertTrue(hasattr(live, "compare_stage"))
        expected = {"scan": {"rows": [1, 2]}, "browsing": {"mouse": [2]}}
        actual = {"scan": {"rows": [1, 3]}, "browsing": {"mouse": [3]}}
        evidence = {}
        with self.assertRaisesRegex(RuntimeError, "selected save.*scan, browsing"):
            live.compare_stage("selected save", expected, actual, evidence)
        self.assertFalse(evidence["selected save"]["passed"])
        self.assertEqual(evidence["selected save"]["differences"], ["scan", "browsing"])

    def test_matching_evidence_records_only_digests(self):
        self.assertTrue(hasattr(live, "compare_stage"))
        data = {"scan": {"private": "A source path"}, "browsing": {"mouse": [1]}}
        evidence = {}
        live.compare_stage("profile", data, data, evidence)
        item = evidence["profile"]
        self.assertTrue(item["passed"])
        self.assertEqual(item["classic_sha256"], item["shared_sha256"])
        self.assertNotIn("A source path", str(evidence))

    def test_group_membership_compares_numeric_identity_and_members(self):
        self.assertTrue(hasattr(live, "group_membership"))
        groups = [
            {"identity": ["key", 2], "rowIds": [3, 1]},
            {"identity": ["mod", "2"], "rowIds": [2]},
        ]
        reversed_members = [groups[1], {**groups[0], "rowIds": [1, 3]}]
        self.assertEqual(live.group_membership(groups), live.group_membership(reversed_members))
        self.assertNotEqual(live.group_membership(groups), live.group_membership(groups[:1]))
        # Qt's JS bridge may return an integral JSON number as a Python float.
        qt_members = [groups[1], {"identity": ["key", 2.0], "rowIds": [1.0, 3.0]}]
        self.assertEqual(live.group_membership(groups), live.group_membership(qt_members))

    def test_shared_only_assertion_rejects_leftover_classic_widgets(self):
        self.assertTrue(hasattr(live, "check_shared_only"))
        window = SimpleNamespace(web=object())
        live.check_shared_only(window)
        window.tree = object()
        with self.assertRaisesRegex(RuntimeError, "tree"):
            live.check_shared_only(window)
