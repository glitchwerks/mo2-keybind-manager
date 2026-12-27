import unittest

from keybind_manager import conflicts
from keybind_manager.model import GLOBAL, BindStatus, Severity

from .helpers import bind

G, J, LSHIFT, RSHIFT, LALT, M = 34, 36, 42, 54, 56, 50


def kinds(binds):
    return [(f.severity, f.bind_ids) for f in conflicts.find(binds)]


class TestConflicts(unittest.TestCase):
    def test_cross_mod_conflict(self):
        self.assertEqual(
            kinds([bind(1, J, mod="A"), bind(2, J, mod="Vanilla")]), [(Severity.CONFLICT, (1, 2))]
        )

    def test_same_owner_is_same_mod_note(self):
        self.assertEqual(
            kinds([bind(1, G, mod="A"), bind(2, G, mod="A")]), [(Severity.SAME_MOD, (1, 2))]
        )

    def test_mixed_group_is_conflict(self):
        found = kinds([bind(1, G, mod="A"), bind(2, G, mod="A"), bind(3, G, mod="B")])
        self.assertEqual(found, [(Severity.CONFLICT, (1, 2, 3))])

    def test_contexts_kept_apart(self):
        self.assertEqual(
            kinds(
                [
                    bind(1, 18, context="Gameplay", mod="A"),
                    bind(2, 18, context="Menu Mode", mod="B"),
                ]
            ),
            [],
        )

    def test_global_matches_every_context(self):
        found = kinds(
            [
                bind(1, G, context=GLOBAL, mod="ENB"),
                bind(2, G, context="Menu Mode", mod="B"),
                bind(3, G, context="Gameplay", mod="C"),
            ]
        )
        self.assertEqual(found, [(Severity.CONFLICT, (1, 2)), (Severity.CONFLICT, (1, 3))])

    def test_overlap_bare_vs_combo(self):
        self.assertEqual(
            kinds([bind(1, G, mod="A"), bind(2, G, mods={LSHIFT}, mod="B")]),
            [(Severity.OVERLAP, (1, 2))],
        )

    def test_same_owner_overlap_and_modifier_warning_are_notes(self):
        self.assertEqual(
            kinds([bind(1, 257, mod="OCPA"), bind(2, 257, mods={LSHIFT}, mod="OCPA")]),
            [(Severity.SAME_MOD, (1, 2))],
        )
        self.assertEqual(
            kinds([bind(1, LALT, mod="A"), bind(2, M, mods={LALT}, mod="A")]),
            [(Severity.SAME_MOD, (1, 2))],
        )

    def test_different_modifier_sets_do_not_conflict(self):
        self.assertEqual(
            kinds([bind(1, G, mods={LSHIFT}, mod="A"), bind(2, G, mods={RSHIFT}, mod="B")]), []
        )

    def test_modifier_warning(self):
        found = conflicts.find(
            [
                bind(1, LALT, mod="Vanilla"),
                bind(2, M, mods={LALT}, mod="W"),
                bind(3, G, mods={LALT}, mod="X"),
            ]
        )
        self.assertEqual(
            [(f.severity, f.bind_ids) for f in found], [(Severity.MODIFIER_WARNING, (1, 2, 3))]
        )
        self.assertEqual(found[0].summary, "LAlt is also the modifier in 2 combos")

    def test_left_right_modifiers_distinct(self):
        self.assertEqual(kinds([bind(1, RSHIFT, mod="A"), bind(2, G, mods={LSHIFT}, mod="B")]), [])

    def test_unpaired(self):
        self.assertEqual(kinds([bind(1, None, unpaired=29)]), [(Severity.UNPAIRED, (1,))])

    def test_unbound_and_no_key_never_enter(self):
        found = kinds(
            [
                bind(1, G, mod="A"),
                bind(2, G, mod="B", status=BindStatus.UNBOUND),
                bind(3, G, mod="C", status=BindStatus.NO_KEY),
                bind(4, None, mod="D"),
            ]
        )
        self.assertEqual(found, [])

    def test_default_status_counts(self):
        self.assertEqual(
            kinds([bind(1, G, mod="A", status=BindStatus.DEFAULT), bind(2, G, mod="B")]),
            [(Severity.CONFLICT, (1, 2))],
        )

    def test_sorted_by_severity_and_by_bind(self):
        binds = [
            bind(1, G, mod="A"),
            bind(2, G, mod="B"),
            bind(3, G, mods={LSHIFT}, mod="C"),
            bind(4, None, unpaired=29),
        ]
        found = conflicts.find(binds)
        self.assertEqual(
            [f.severity for f in found], [Severity.CONFLICT, Severity.OVERLAP, Severity.UNPAIRED]
        )
        index = conflicts.by_bind(found)
        self.assertEqual([f.severity for f in index[1]], [Severity.CONFLICT, Severity.OVERLAP])
        self.assertNotIn(5, index)


if __name__ == "__main__":
    unittest.main()
