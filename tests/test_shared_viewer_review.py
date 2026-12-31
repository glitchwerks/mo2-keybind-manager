"""The host review embeds the same assets and a synthetic portable projection."""

import json
import re
import unittest

from tools import build_shared_viewer_review as review


class SharedViewerReviewTests(unittest.TestCase):
    def test_inline_assets_and_snapshot(self):
        expected = json.loads(review.FIXTURE.read_text(encoding="utf-8"))["projection"]
        for mode in ("mo2", "game", "offline"):
            with self.subTest(mode=mode):
                html = review.render_review(mode)
                payload = re.search(r'id="reviewSnapshot"[^>]*>(.*?)</script>', html, re.S)
                self.assertIsNotNone(payload)
                self.assertEqual(json.loads(payload.group(1)), expected)
                self.assertIn(f'const reviewMode = "{mode}";', html)
                self.assertNotIn('<script src="', html)
                self.assertNotIn('href="unified.css"', html)
                self.assertIn("data:font/ttf;base64,", html)
                self.assertNotIn("sharedBrowseDom.run({", html)

    def test_checked_review_uses_exact_common_scenarios(self):
        html = review.render_review("game", checks=True)
        self.assertIn(review.SCENARIOS.read_text(encoding="utf-8"), html)
        self.assertIn("sharedBrowseDom.run({snapshot: reviewSnapshot, mode: reviewMode})", html)
        self.assertIn("sharedBrowseDom.showReport(report)", html)

    def test_invalid_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            review.render_review("other")
