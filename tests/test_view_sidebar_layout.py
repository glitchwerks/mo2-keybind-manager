"""Sidebar width limits (Qt-free)."""
import unittest

from keybind_manager import view


class TestSidebarWidth(unittest.TestCase):
    def test_the_limits_and_default(self):
        self.assertEqual((view.SIDEBAR_MIN, view.SIDEBAR_DEFAULT, view.SIDEBAR_MAX),
                         (140, 190, 400))

    def test_below_the_minimum_clamps_up(self):
        self.assertEqual(view.clamp_sidebar_width(0), 140)
        self.assertEqual(view.clamp_sidebar_width(-50), 140)
        self.assertEqual(view.clamp_sidebar_width(139), 140)

    def test_above_the_maximum_clamps_down(self):
        self.assertEqual(view.clamp_sidebar_width(401), 400)
        self.assertEqual(view.clamp_sidebar_width(5000), 400)

    def test_in_range_is_unchanged_including_the_boundaries(self):
        for w in (140, 141, 190, 250, 399, 400):
            self.assertEqual(view.clamp_sidebar_width(w), w)


class TestSidebarToggleHandle(unittest.TestCase):
    def test_the_arrow_points_at_what_a_click_does(self):
        self.assertEqual(view.sidebar_toggle_arrow(False), "left")
        self.assertEqual(view.sidebar_toggle_arrow(True), "right")

    def test_the_tip_names_what_a_click_does(self):
        self.assertEqual(view.sidebar_toggle_tip(False), "Hide contexts")
        self.assertEqual(view.sidebar_toggle_tip(True), "Show contexts")


if __name__ == "__main__":
    unittest.main()
