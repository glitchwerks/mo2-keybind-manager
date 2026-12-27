"""The footer summary stays short however many mods are selected (#17)."""

import unittest

from keybind_manager import conflicts, view
from keybind_manager.model import ScanResult

from .helpers import bind


def tree_of(names):
    binds = [bind(i, 30 + i, mod=name) for i, name in enumerate(names, 1)]
    findings = conflicts.find(binds)
    result = ScanResult(binds, findings, conflicts.by_bind(findings))
    return view.build_tree(result, set())


def pick_all(names):
    return view.Selection(frozenset(), frozenset(("Gameplay", n) for n in names))


class TestModNamesAreBounded(unittest.TestCase):
    def test_few_mods_are_all_listed(self):
        names = ["A", "B", "C"]
        text = view.selection_summary(pick_all(names), 3, tree_of(names))
        self.assertEqual(text, "Showing 3 · Gameplay: A, B, C")

    def test_many_mods_collapse_to_a_count(self):
        names = [f"Mod{i:02d}" for i in range(40)]
        text = view.selection_summary(pick_all(names), 40, tree_of(names))
        self.assertEqual(text, "Showing 40 · Gameplay: Mod00, Mod01, Mod02, +37 more")

    def test_one_over_the_limit(self):
        names = ["A", "B", "C", "D"]
        text = view.selection_summary(pick_all(names), 4, tree_of(names))
        self.assertEqual(text, "Showing 4 · Gameplay: A, B, C, +1 more")


if __name__ == "__main__":
    unittest.main()
