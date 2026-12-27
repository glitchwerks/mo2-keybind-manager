"""The context/mod sidebar tree: build, selection, filter and footer text (#17)."""

import unittest

from keybind_manager import conflicts, view
from keybind_manager.model import GAMEPLAY, GLOBAL, ScanResult

from .helpers import bind

ALL = (view.ALL_CONTEXTS, None)
MENU = "Menu Mode"
CREATIONS = "Creations Menu"


def scan_of(binds):
    findings = conflicts.find(binds)
    return ScanResult(binds, findings, conflicts.by_bind(findings))


def sel(wholes=(), mods=()):
    return view.Selection(frozenset(wholes), frozenset(mods))


def make_binds():
    """Global ENB 88 collides with Gameplay ModC 88; ModA and ModB share 30."""
    return [
        bind(1, 88, mod="ENB", context=GLOBAL),
        bind(2, 99, mod="ReShade", context=GLOBAL),
        bind(3, 30, mod="ModA"),
        bind(4, 30, mod="ModB"),
        bind(5, 31, mod="ModB"),
        bind(6, 88, mod="ModC"),
        bind(7, 40, mod="Zed", context=MENU),
        bind(8, 41, mod="Alpha", context=MENU),
        bind(9, 50, mod="Beta", context=CREATIONS),
    ]


def make_tree(hidden=()):
    return view.build_tree(scan_of(make_binds()), hidden)


def row(tree, context, mod=None):
    kind = "all" if context == view.ALL_CONTEXTS else ("mod" if mod else "context")
    return next(r for r in tree if (r.kind, r.context, r.mod) == (kind, context, mod))


def keys(tree):
    return [(r.context, r.mod) for r in tree]


class TestBuildTree(unittest.TestCase):
    def test_all_row_leads_then_global_gameplay_then_others_by_name(self):
        tree = make_tree()
        self.assertEqual(
            keys(tree),
            [
                ALL,
                (GLOBAL, None),
                (GLOBAL, "ENB"),
                (GLOBAL, "ReShade"),
                (GAMEPLAY, None),
                (GAMEPLAY, "ModA"),
                (GAMEPLAY, "ModB"),
                (GAMEPLAY, "ModC"),
                (CREATIONS, None),
                (CREATIONS, "Beta"),
                (MENU, None),
                (MENU, "Alpha"),
                (MENU, "Zed"),
            ],
        )

    def test_row_kinds(self):
        tree = make_tree()
        self.assertEqual(tree[0].kind, "all")
        self.assertEqual(row(tree, GLOBAL).kind, "context")
        self.assertEqual(row(tree, GLOBAL, "ENB").kind, "mod")
        self.assertIsNone(row(tree, GAMEPLAY).mod)

    def test_bind_counts_per_row(self):
        tree = make_tree()
        self.assertEqual(tree[0].binds, 9)
        self.assertEqual(row(tree, GLOBAL).binds, 2)
        self.assertEqual(row(tree, GAMEPLAY).binds, 4)
        self.assertEqual(row(tree, GAMEPLAY, "ModB").binds, 2)
        self.assertEqual(row(tree, MENU, "Alpha").binds, 1)

    def test_conflict_counts_per_context_and_mod(self):
        tree = make_tree()
        self.assertEqual(row(tree, GAMEPLAY).conflicts, 3)  # ModA, ModB (30) and ModC (88)
        self.assertEqual(row(tree, GAMEPLAY, "ModA").conflicts, 1)
        self.assertEqual(row(tree, GAMEPLAY, "ModB").conflicts, 1)  # only its 30, not its 31
        self.assertEqual(row(tree, GAMEPLAY, "ModC").conflicts, 1)
        self.assertEqual(row(tree, MENU).conflicts, 0)
        self.assertEqual(row(tree, MENU, "Zed").conflicts, 0)

    def test_global_collision_counts_on_the_global_and_the_context_row(self):
        tree = make_tree()
        self.assertEqual(row(tree, GLOBAL).conflicts, 1)  # ENB vs ModC
        self.assertEqual(row(tree, GLOBAL, "ENB").conflicts, 1)
        self.assertEqual(row(tree, GLOBAL, "ReShade").conflicts, 0)
        self.assertEqual(row(tree, GAMEPLAY, "ModC").conflicts, 1)

    def test_hidden_context_stays_in_the_tree_flagged_with_no_conflicts(self):
        tree = make_tree(hidden={GAMEPLAY})
        for r in tree:
            if r.context == GAMEPLAY:
                self.assertTrue(r.hidden, r)
                self.assertEqual(r.conflicts, 0, r)
            elif r.kind != "all":
                self.assertFalse(r.hidden, r)
        self.assertIn((GAMEPLAY, "ModA"), keys(tree))

    def test_all_row_counts_only_visible_binds(self):
        self.assertEqual(make_tree(hidden={MENU})[0].binds, 7)

    def test_hiding_a_context_drops_conflicts_against_it_from_other_rows(self):
        tree = make_tree(hidden={GAMEPLAY})
        self.assertEqual(row(tree, GLOBAL).conflicts, 0)  # ENB only collided with Gameplay

    def test_hiding_global_removes_its_collision_from_the_context(self):
        tree = make_tree(hidden={GLOBAL})
        self.assertTrue(row(tree, GLOBAL).hidden)
        self.assertEqual(row(tree, GAMEPLAY, "ModC").conflicts, 0)
        self.assertEqual(row(tree, GAMEPLAY).conflicts, 2)

    def test_hiding_global_via_visible_removes_global_binds(self):
        shown = view.visible(scan_of(make_binds()), {GLOBAL})
        self.assertEqual({b.context for b in shown.binds}, {GAMEPLAY, MENU, CREATIONS})
        self.assertEqual(len(shown.binds), 7)


class TestPlainClick(unittest.TestCase):
    def setUp(self):
        self.tree = make_tree()

    def test_context_row_selects_it_whole(self):
        got, anchor = view.click(view.EMPTY_SELECTION, None, (GAMEPLAY, None), self.tree)
        self.assertEqual(got, sel(wholes={GAMEPLAY}))
        self.assertEqual(anchor, (GAMEPLAY, None))

    def test_mod_row_selects_that_pair_only(self):
        got, anchor = view.click(view.EMPTY_SELECTION, None, (GAMEPLAY, "ModA"), self.tree)
        self.assertEqual(got, sel(mods={(GAMEPLAY, "ModA")}))
        self.assertEqual(anchor, (GAMEPLAY, "ModA"))

    def test_plain_click_replaces_the_previous_selection(self):
        before = sel(wholes={GAMEPLAY}, mods={(MENU, "Zed")})
        got, _ = view.click(before, (GAMEPLAY, None), (CREATIONS, "Beta"), self.tree)
        self.assertEqual(got, sel(mods={(CREATIONS, "Beta")}))

    def test_all_row_clears_and_drops_the_anchor(self):
        before = sel(wholes={GAMEPLAY})
        got, anchor = view.click(before, (GAMEPLAY, None), ALL, self.tree)
        self.assertEqual(got, view.EMPTY_SELECTION)
        self.assertIsNone(anchor)

    def test_all_row_clears_even_with_modifiers(self):
        before = sel(wholes={GAMEPLAY})
        got, anchor = view.click(before, None, ALL, self.tree, ctrl=True)
        self.assertEqual(got, view.EMPTY_SELECTION)
        self.assertIsNone(anchor)


class TestCtrlClick(unittest.TestCase):
    def setUp(self):
        self.tree = make_tree()

    def test_adds_a_mod(self):
        before = sel(mods={(GAMEPLAY, "ModA")})
        got, _ = view.click(before, (GAMEPLAY, "ModA"), (MENU, "Zed"), self.tree, ctrl=True)
        self.assertEqual(got, sel(mods={(GAMEPLAY, "ModA"), (MENU, "Zed")}))

    def test_removes_a_selected_mod(self):
        before = sel(mods={(GAMEPLAY, "ModA"), (MENU, "Zed")})
        got, _ = view.click(before, None, (GAMEPLAY, "ModA"), self.tree, ctrl=True)
        self.assertEqual(got, sel(mods={(MENU, "Zed")}))

    def test_adds_a_whole_context(self):
        before = sel(mods={(MENU, "Alpha")})
        got, _ = view.click(before, None, (GAMEPLAY, None), self.tree, ctrl=True)
        self.assertEqual(got, sel(wholes={GAMEPLAY}, mods={(MENU, "Alpha")}))

    def test_adding_a_context_subsumes_its_individual_mods(self):
        before = sel(mods={(GAMEPLAY, "ModA"), (MENU, "Alpha")})
        got, _ = view.click(before, None, (GAMEPLAY, None), self.tree, ctrl=True)
        self.assertEqual(got, sel(wholes={GAMEPLAY}, mods={(MENU, "Alpha")}))

    def test_removes_a_whole_context(self):
        before = sel(wholes={GAMEPLAY, MENU})
        got, _ = view.click(before, None, (GAMEPLAY, None), self.tree, ctrl=True)
        self.assertEqual(got, sel(wholes={MENU}))

    def test_removes_a_context_whose_every_mod_is_selected_individually(self):
        before = sel(mods={(MENU, "Alpha"), (MENU, "Zed"), (GAMEPLAY, "ModA")})
        got, _ = view.click(before, None, (MENU, None), self.tree, ctrl=True)
        self.assertEqual(got, sel(mods={(GAMEPLAY, "ModA")}))

    def test_partly_selected_context_is_added_whole(self):
        before = sel(mods={(MENU, "Alpha")})
        got, _ = view.click(before, None, (MENU, None), self.tree, ctrl=True)
        self.assertEqual(got, sel(wholes={MENU}))

    def test_adding_a_mod_keeps_an_existing_whole_context(self):
        before = sel(wholes={GAMEPLAY})
        got, _ = view.click(before, None, (MENU, "Zed"), self.tree, ctrl=True)
        self.assertEqual(got, sel(wholes={GAMEPLAY}, mods={(MENU, "Zed")}))


class TestShiftClick(unittest.TestCase):
    def setUp(self):
        self.tree = make_tree()

    def test_range_inside_one_context(self):
        got, _ = view.click(
            sel(mods={(GAMEPLAY, "ModA")}),
            (GAMEPLAY, "ModA"),
            (GAMEPLAY, "ModC"),
            self.tree,
            shift=True,
        )
        self.assertEqual(got, sel(mods={(GAMEPLAY, m) for m in ("ModA", "ModB", "ModC")}))

    def test_range_runs_in_tree_order_in_either_direction(self):
        got, _ = view.click(
            sel(mods={(GAMEPLAY, "ModC")}),
            (GAMEPLAY, "ModC"),
            (GAMEPLAY, "ModA"),
            self.tree,
            shift=True,
        )
        self.assertEqual(got, sel(mods={(GAMEPLAY, m) for m in ("ModA", "ModB", "ModC")}))

    def test_range_replaces_the_previous_selection(self):
        before = sel(mods={(GAMEPLAY, "ModA"), (MENU, "Zed")})
        got, _ = view.click(before, (GAMEPLAY, "ModA"), (GAMEPLAY, "ModB"), self.tree, shift=True)
        self.assertEqual(got, sel(mods={(GAMEPLAY, "ModA"), (GAMEPLAY, "ModB")}))

    def test_range_across_contexts_takes_the_mods_of_context_rows_in_between(self):
        got, _ = view.click(
            sel(mods={(GAMEPLAY, "ModC")}),
            (GAMEPLAY, "ModC"),
            (CREATIONS, "Beta"),
            self.tree,
            shift=True,
        )
        self.assertEqual(got, sel(mods={(GAMEPLAY, "ModC"), (CREATIONS, "Beta")}))

    def test_range_over_a_context_row_contributes_all_its_mods(self):
        got, _ = view.click(
            sel(mods={(GLOBAL, "ReShade")}),
            (GLOBAL, "ReShade"),
            (CREATIONS, None),
            self.tree,
            shift=True,
        )
        want = {(GLOBAL, "ReShade"), (CREATIONS, "Beta")} | {
            (GAMEPLAY, m) for m in ("ModA", "ModB", "ModC")
        }
        self.assertEqual(got, sel(mods=want))

    def test_collapsed_groups_are_skipped_in_the_range(self):
        got, _ = view.click(
            sel(mods={(GLOBAL, "ENB")}),
            (GLOBAL, "ENB"),
            (CREATIONS, "Beta"),
            self.tree,
            shift=True,
            collapsed={GAMEPLAY},
        )
        want = {(GLOBAL, "ENB"), (GLOBAL, "ReShade"), (CREATIONS, "Beta")}
        self.assertEqual(got.mods, want)
        self.assertEqual(got.wholes, frozenset())

    def test_range_between_context_rows_with_the_first_collapsed(self):
        got, _ = view.click(
            sel(), (GLOBAL, None), (GAMEPLAY, None), self.tree, shift=True, collapsed={GLOBAL}
        )
        self.assertEqual(got.mods, {(GAMEPLAY, "ModA"), (GAMEPLAY, "ModB"), (GAMEPLAY, "ModC")})

    def test_without_an_anchor_shift_acts_as_a_plain_click(self):
        got, _ = view.click(sel(wholes={MENU}), None, (GAMEPLAY, "ModB"), self.tree, shift=True)
        self.assertEqual(got, sel(mods={(GAMEPLAY, "ModB")}))


class TestHiddenRowsRejectClicks(unittest.TestCase):
    def setUp(self):
        self.tree = make_tree(hidden={MENU})
        self.before = sel(wholes={GAMEPLAY})
        self.anchor = (GAMEPLAY, None)

    def check(self, clicked, **mods):
        got = view.click(self.before, self.anchor, clicked, self.tree, **mods)
        self.assertEqual(got, (self.before, self.anchor))

    def test_hidden_context_row(self):
        self.check((MENU, None))

    def test_mod_of_a_hidden_context(self):
        self.check((MENU, "Zed"))

    def test_with_ctrl(self):
        self.check((MENU, None), ctrl=True)

    def test_with_shift(self):
        self.check((MENU, "Alpha"), shift=True)

    def test_hidden_global(self):
        tree = make_tree(hidden={GLOBAL})
        got = view.click(self.before, self.anchor, (GLOBAL, "ENB"), tree)
        self.assertEqual(got, (self.before, self.anchor))

    def test_shift_range_skips_hidden_contexts(self):
        got, _ = view.click(
            sel(mods={(GAMEPLAY, "ModC")}),
            (GAMEPLAY, "ModC"),
            (CREATIONS, "Beta"),
            self.tree,
            shift=True,
        )
        self.assertEqual(got, sel(mods={(GAMEPLAY, "ModC"), (CREATIONS, "Beta")}))
        got, _ = view.click(
            sel(mods={(CREATIONS, "Beta")}),
            (CREATIONS, "Beta"),
            (GAMEPLAY, "ModA"),
            self.tree,
            shift=True,
        )
        self.assertFalse({m for m in got.mods if m[0] == MENU})


class TestPartialState(unittest.TestCase):
    def setUp(self):
        self.tree = make_tree()

    def test_none_for_an_empty_selection(self):
        self.assertEqual(view.context_state(view.EMPTY_SELECTION, self.tree, MENU), "none")

    def test_whole_when_in_wholes(self):
        self.assertEqual(view.context_state(sel(wholes={MENU}), self.tree, MENU), "whole")

    def test_whole_when_every_mod_is_selected(self):
        s = sel(mods={(MENU, "Alpha"), (MENU, "Zed")})
        self.assertEqual(view.context_state(s, self.tree, MENU), "whole")

    def test_partial_when_some_mods_are_selected(self):
        s = sel(mods={(MENU, "Alpha")})
        self.assertEqual(view.context_state(s, self.tree, MENU), "partial")

    def test_other_contexts_are_unaffected(self):
        s = sel(mods={(MENU, "Alpha")})
        self.assertEqual(view.context_state(s, self.tree, GAMEPLAY), "none")

    def test_partial_count_is_selected_over_total(self):
        s = sel(mods={(GAMEPLAY, "ModA")})
        self.assertEqual(view.partial_count(s, self.tree, GAMEPLAY), (1, 3))

    def test_partial_count_of_a_whole_context(self):
        self.assertEqual(view.partial_count(sel(wholes={MENU}), self.tree, MENU), (2, 2))

    def test_partial_count_of_an_untouched_context(self):
        self.assertEqual(view.partial_count(view.EMPTY_SELECTION, self.tree, MENU), (0, 2))


class TestHideContext(unittest.TestCase):
    def test_drops_the_whole_context_and_its_mods(self):
        before = sel(wholes={GAMEPLAY, MENU}, mods={(MENU, "Zed"), (CREATIONS, "Beta")})
        got = view.hide_context(before, MENU)
        self.assertEqual(got, sel(wholes={GAMEPLAY}, mods={(CREATIONS, "Beta")}))

    def test_leaves_other_contexts_alone(self):
        before = sel(mods={(GAMEPLAY, "ModA")})
        self.assertEqual(view.hide_context(before, MENU), before)

    def test_hiding_the_only_selection_gives_all(self):
        self.assertEqual(view.hide_context(sel(wholes={MENU}), MENU), view.EMPTY_SELECTION)

    def test_hiding_global_drops_its_mods(self):
        before = sel(mods={(GLOBAL, "ENB"), (GAMEPLAY, "ModA")})
        self.assertEqual(view.hide_context(before, GLOBAL), sel(mods={(GAMEPLAY, "ModA")}))


class TestReconcile(unittest.TestCase):
    def test_whole_context_stays_whole_and_covers_a_mod_added_later(self):
        before = sel(wholes={GAMEPLAY})
        added = bind(20, 77, mod="NewMod")
        tree = view.build_tree(scan_of(make_binds() + [added]), set())
        got = view.reconcile(before, tree)
        self.assertEqual(got, before)
        self.assertTrue(view.in_selection(added, got, set()))

    def test_individual_mod_that_still_exists_is_kept(self):
        before = sel(mods={(GAMEPLAY, "ModA")})
        self.assertEqual(view.reconcile(before, make_tree()), before)

    def test_individual_mod_that_vanished_is_pruned(self):
        before = sel(mods={(GAMEPLAY, "ModA"), (GAMEPLAY, "Gone")})
        self.assertEqual(view.reconcile(before, make_tree()), sel(mods={(GAMEPLAY, "ModA")}))

    def test_whole_context_that_vanished_is_dropped(self):
        before = sel(wholes={"Gone Menu", MENU})
        self.assertEqual(view.reconcile(before, make_tree()), sel(wholes={MENU}))

    def test_nothing_left_falls_back_to_all(self):
        before = sel(wholes={"Gone Menu"}, mods={(GAMEPLAY, "Gone")})
        self.assertEqual(view.reconcile(before, make_tree()), view.EMPTY_SELECTION)

    def test_empty_stays_empty(self):
        self.assertEqual(view.reconcile(view.EMPTY_SELECTION, make_tree()), view.EMPTY_SELECTION)


class TestInSelection(unittest.TestCase):
    def setUp(self):
        self.binds = {b.id: b for b in make_binds()}

    def passing(self, s, hidden=()):
        return {i for i, b in self.binds.items() if view.in_selection(b, s, hidden)}

    def test_empty_selection_passes_everything(self):
        self.assertEqual(self.passing(view.EMPTY_SELECTION), set(self.binds))

    def test_whole_context_plus_global(self):
        self.assertEqual(self.passing(sel(wholes={MENU})), {1, 2, 7, 8})

    def test_some_mods_of_a_context_plus_global(self):
        s = sel(mods={(GAMEPLAY, "ModB")})
        self.assertEqual(self.passing(s), {1, 2, 4, 5})

    def test_mods_from_two_contexts(self):
        s = sel(mods={(GAMEPLAY, "ModA"), (MENU, "Zed")})
        self.assertEqual(self.passing(s), {1, 2, 3, 7})

    def test_whole_and_mods_combined(self):
        s = sel(wholes={CREATIONS}, mods={(MENU, "Alpha")})
        self.assertEqual(self.passing(s), {1, 2, 8, 9})

    def test_global_row_alone_shows_only_global_binds(self):
        self.assertEqual(self.passing(sel(wholes={GLOBAL})), {1, 2})

    def test_global_mods_alone_show_only_those_binds(self):
        self.assertEqual(self.passing(sel(mods={(GLOBAL, "ENB")})), {1})

    def test_global_with_another_context_shows_all_global_binds(self):
        s = sel(mods={(GLOBAL, "ENB")}, wholes={MENU})
        self.assertEqual(self.passing(s), {1, 2, 7, 8})

    def test_global_hidden_keeps_global_binds_out_of_a_context_selection(self):
        self.assertEqual(self.passing(sel(wholes={MENU}), hidden={GLOBAL}), {7, 8})

    def test_a_mod_name_in_another_context_does_not_match(self):
        s = sel(mods={(MENU, "ModA")})
        self.assertEqual(self.passing(s), {1, 2})


class TestSummaryText(unittest.TestCase):
    def setUp(self):
        self.tree = make_tree()

    def test_all(self):
        self.assertEqual(
            view.selection_summary(view.EMPTY_SELECTION, 9, self.tree), "Showing 9 binds"
        )

    def test_whole_context(self):
        self.assertEqual(
            view.selection_summary(sel(wholes={GAMEPLAY}), 6, self.tree),
            "Showing 6 · Gameplay (all mods)",
        )

    def test_individual_mods_of_a_context_in_tree_order(self):
        s = sel(mods={(MENU, "Zed"), (MENU, "Alpha")})
        self.assertEqual(
            view.selection_summary(s, 4, self.tree), "Showing 4 · Menu Mode: Alpha, Zed"
        )

    def test_mixed_whole_and_mods(self):
        s = sel(wholes={GAMEPLAY}, mods={(MENU, "Zed"), (MENU, "Alpha")})
        self.assertEqual(
            view.selection_summary(s, 7, self.tree),
            "Showing 7 · Gameplay (all mods) · Menu Mode: Alpha, Zed",
        )

    def test_items_follow_tree_order_not_insertion_order(self):
        s = sel(wholes={MENU}, mods={(GAMEPLAY, "ModA")})
        self.assertEqual(
            view.selection_summary(s, 5, self.tree),
            "Showing 5 · Gameplay: ModA · Menu Mode (all mods)",
        )


class TestHiddenText(unittest.TestCase):
    def test_none_hidden_is_blank(self):
        self.assertEqual(view.hidden_text(0), "")

    def test_one_is_singular(self):
        self.assertEqual(view.hidden_text(1), "1 context hidden")

    def test_many_is_plural(self):
        self.assertEqual(view.hidden_text(2), "2 contexts hidden")
        self.assertEqual(view.hidden_text(5), "5 contexts hidden")


if __name__ == "__main__":
    unittest.main()
