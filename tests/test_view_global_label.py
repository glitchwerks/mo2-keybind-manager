"""The footer labels the Global binds added alongside a selection (#17)."""

import unittest

from keybind_manager import conflicts, view
from keybind_manager.model import GAMEPLAY, GLOBAL, ScanResult

from .helpers import bind

MENU = "Menu Mode"


def sel(wholes=(), mods=()):
    return view.Selection(frozenset(wholes), frozenset(mods))


def tree_of(binds):
    findings = conflicts.find(binds)
    return view.build_tree(ScanResult(binds, findings, conflicts.by_bind(findings)), set())


class TestAddsGlobal(unittest.TestCase):
    def test_a_context_selection_adds_global(self):
        self.assertTrue(view.adds_global(sel(wholes={GAMEPLAY}), set()))

    def test_some_mods_of_a_context_add_global(self):
        self.assertTrue(view.adds_global(sel(mods={(GAMEPLAY, "ModA")}), set()))

    def test_global_with_another_context_adds_global_beyond_the_pick(self):
        self.assertTrue(view.adds_global(sel(mods={(GLOBAL, "ENB")}, wholes={MENU}), set()))

    def test_all_adds_nothing(self):
        self.assertFalse(view.adds_global(view.EMPTY_SELECTION, set()))

    def test_global_row_alone_adds_nothing(self):
        self.assertFalse(view.adds_global(sel(wholes={GLOBAL}), set()))

    def test_global_mods_alone_add_nothing(self):
        self.assertFalse(view.adds_global(sel(mods={(GLOBAL, "ENB")}), set()))

    def test_hidden_global_adds_nothing(self):
        self.assertFalse(view.adds_global(sel(wholes={GAMEPLAY}), {GLOBAL}))


class TestSummaryLabel(unittest.TestCase):
    def setUp(self):
        self.tree = tree_of(
            [
                bind(1, 30, mod="ModA"),
                bind(2, 31, mod="ModB"),
                bind(3, 88, mod="ENB", context=GLOBAL),
            ]
        )

    def test_label_is_the_last_item(self):
        text = view.selection_summary(sel(wholes={GAMEPLAY}), 7, self.tree, global_added=True)
        self.assertEqual(text, "Showing 7 · Gameplay (all mods) · + Global")

    def test_label_follows_mod_items(self):
        text = view.selection_summary(
            sel(mods={(GAMEPLAY, "ModA")}), 2, self.tree, global_added=True
        )
        self.assertEqual(text, "Showing 2 · Gameplay: ModA · + Global")

    def test_default_has_no_label(self):
        text = view.selection_summary(sel(wholes={GAMEPLAY}), 7, self.tree)
        self.assertEqual(text, "Showing 7 · Gameplay (all mods)")

    def test_all_is_unchanged_even_if_flagged(self):
        text = view.selection_summary(view.EMPTY_SELECTION, 3, self.tree, global_added=True)
        self.assertEqual(text, "Showing 3 binds")

    def test_global_only_is_unchanged_when_not_flagged(self):
        text = view.selection_summary(sel(wholes={GLOBAL}), 1, self.tree, global_added=False)
        self.assertEqual(text, "Showing 1 · Global (all mods)")

    def test_more_truncation_does_not_swallow_the_label(self):
        names = [f"Ctx{i}" for i in range(6)]
        binds = [bind(i, 30 + i, mod="M", context=c) for i, c in enumerate(names, 1)]
        tree = tree_of(binds)
        text = view.selection_summary(sel(wholes=set(names)), 6, tree, global_added=True)
        self.assertTrue(text.endswith(" · + Global"), text)
        self.assertIn("+3 more", text)

    def test_mod_truncation_does_not_swallow_the_label(self):
        names = [f"Mod{i:02d}" for i in range(10)]
        binds = [bind(i, 30 + i, mod=n) for i, n in enumerate(names, 1)]
        text = view.selection_summary(
            sel(mods={(GAMEPLAY, n) for n in names}), 10, tree_of(binds), global_added=True
        )
        self.assertEqual(text, "Showing 10 · Gameplay: Mod00, Mod01, Mod02, +7 more · + Global")


if __name__ == "__main__":
    unittest.main()
