"""Key filtering in view.py: query text, the Keys popup's keys and modifiers, and their counts."""
import unittest

from keybind_manager import view
from keybind_manager.model import ScanResult

from .helpers import bind

LSHIFT, LCTRL, LALT, RSHIFT = 42, 29, 56, 54
D, F, G, DOWN, MOUSE4, DPAD_DOWN = 32, 33, 34, 208, 259, 267

EMPTY = ScanResult([], [], {})

B_D = bind(1, D, mod="Alpha", action="Jump")
B_SHIFT_D = bind(2, D, mods={LSHIFT}, mod="Beta", action="Sprint")
B_CS_D = bind(3, D, mods={LCTRL, LSHIFT}, mod="Beta", action="Roll")
B_F = bind(4, F, mod="Alpha", action="Add Item")
B_SHIFT_F = bind(5, F, mods={RSHIFT}, mod="Gamma", action="Open Map")
B_MOUSE4 = bind(6, MOUSE4, mod="Gamma", action="Attack")
B_DOWN = bind(7, DOWN, mod="Alpha", action="Crouch")
B_DPAD = bind(8, DPAD_DOWN, mod="Alpha", action="Pad Thing")
B_NONE = bind(9, mod="Alpha", action="Unset")
B_UNPAIRED = bind(10, unpaired=LSHIFT, mod="Alpha", action="Lonely")
B_ALT_G = bind(11, G, mods={LALT}, mod="Alpha", action="Look")
BINDS = [B_D, B_SHIFT_D, B_CS_D, B_F, B_SHIFT_F, B_MOUSE4, B_DOWN, B_DPAD, B_NONE,
         B_UNPAIRED, B_ALT_G]

D_LABEL, F_LABEL, G_LABEL = (view.key_parts(b)[1] for b in (B_D, B_F, B_ALT_G))
DOWN_LABEL, DPAD_LABEL = view.key_parts(B_DOWN)[1], view.key_parts(B_DPAD)[1]


def ids(flt, binds=BINDS):
    return {b.id for b in binds if flt.accepts(b, EMPTY)}


class TestModifierNames(unittest.TestCase):
    def test_modifier_choices(self):
        self.assertEqual(view.MODIFIER_CHOICES, ("Shift", "Ctrl", "Alt", "None"))

    def test_names_fold_left_and_right_into_one(self):
        self.assertEqual(view.modifier_names(B_CS_D), frozenset({"shift", "ctrl"}))
        self.assertEqual(view.modifier_names(B_SHIFT_F), frozenset({"shift"}))
        self.assertEqual(view.modifier_names(B_ALT_G), frozenset({"alt"}))
        self.assertEqual(view.modifier_names(B_UNPAIRED), frozenset({"shift"}))

    def test_no_modifier_is_empty(self):
        self.assertEqual(view.modifier_names(B_D), frozenset())
        self.assertEqual(view.modifier_names(B_NONE), frozenset())


class TestTextQueryInFilter(unittest.TestCase):
    def test_key_matches_the_bare_key_with_any_modifiers(self):
        self.assertEqual(ids(view.Filter("key:d")), {1, 2, 3})

    def test_key_d_ignores_actions_and_mods_containing_d(self):
        got = ids(view.Filter("key:d"))
        self.assertNotIn(B_F.id, got)        # action "Add Item"
        self.assertNotIn(B_DOWN.id, got)
        self.assertNotIn(B_DPAD.id, got)
        self.assertIn(B_F.id, ids(view.Filter("d")))      # the plain word still does

    def test_key_normalization_on_a_real_mouse_label(self):
        for text in ("key:mouse4", "key:Mouse4", 'key:"mouse 4"'):
            with self.subTest(text=text):
                self.assertEqual(ids(view.Filter(text)), {B_MOUSE4.id})

    def test_modifier_fields(self):
        self.assertEqual(ids(view.Filter("modifier:shift")), {2, 3, 5, 10})   # 10: unpaired LShift
        self.assertEqual(ids(view.Filter("modifier:ctrl")), {3})
        self.assertEqual(ids(view.Filter("modifier:alt")), {11})
        self.assertEqual(ids(view.Filter("modifier:shift modifier:ctrl")), {3})

    def test_modifier_none(self):
        self.assertEqual(ids(view.Filter("modifier:none")), {1, 4, 6, 7, 8, 9})

    def test_mod_and_action_fields(self):
        self.assertEqual(ids(view.Filter("mod:gamma")), {5, 6})
        self.assertEqual(ids(view.Filter('action:"open map"')), {5})
        self.assertEqual(ids(view.Filter("action:item")), {4})

    def test_boolean_expression(self):
        self.assertEqual(ids(view.Filter("key:d OR key:f modifier:shift")), {1, 2, 3, 5})
        self.assertEqual(ids(view.Filter("key:d -modifier:shift")), {1})
        self.assertEqual(ids(view.Filter("key:d NOT modifier:ctrl")), {1, 2})

    def test_plain_words_behave_as_before(self):
        self.assertEqual(ids(view.Filter("shift gamma")), {5})
        self.assertEqual(ids(view.Filter("GAMMA attack")), {6})
        self.assertEqual(ids(view.Filter("not now")), set())

    def test_leading_positional_signature_is_unchanged(self):
        flt = view.Filter("jump", "Keyboard", False)
        self.assertEqual(ids(flt), {1})
        self.assertEqual(flt.text, "jump")


class TestParseErrorInFilter(unittest.TestCase):
    def test_error_is_exposed(self):
        flt = view.Filter("key:d OR")
        self.assertIsNotNone(flt.error)
        self.assertTrue(flt.error.message)
        self.assertIsInstance(flt.error.pos, int)

    def test_good_and_empty_text_have_no_error(self):
        self.assertIsNone(view.Filter("key:d").error)
        self.assertIsNone(view.Filter().error)

    def test_text_with_an_error_accepts_everything(self):
        for text in ("(key:d", "key:d OR", "foo:bar", "key:"):
            with self.subTest(text=text):
                self.assertEqual(ids(view.Filter(text)), {b.id for b in BINDS})

    def test_other_filters_still_apply_alongside_an_error(self):
        flt = view.Filter("key:d OR", device="Mouse")
        self.assertEqual(ids(flt), {B_MOUSE4.id})
        flt = view.Filter("(", modifiers=frozenset({"none"}))
        self.assertEqual(ids(flt), {1, 4, 6, 7, 8, 9})


class TestFilterKeys(unittest.TestCase):
    def test_excluded_is_gone(self):
        with self.assertRaises(TypeError):
            view.Filter(excluded={"key": frozenset({"D"})})
        self.assertFalse(hasattr(view.Filter(), "excluded"))

    def test_default_is_no_key_filter(self):
        self.assertEqual(view.Filter().keys, frozenset())
        self.assertEqual(ids(view.Filter(keys=frozenset())), {b.id for b in BINDS})

    def test_one_key_shows_it_with_every_modifier(self):
        self.assertEqual(ids(view.Filter(keys=frozenset({D_LABEL}))), {1, 2, 3})

    def test_checked_keys_are_an_or(self):
        got = ids(view.Filter(keys=frozenset({D_LABEL, F_LABEL})))
        self.assertEqual(got, {1, 2, 3, 4, 5})

    def test_unbound_and_unpaired_labels_can_be_checked(self):
        self.assertEqual(ids(view.Filter(keys=frozenset({"—"}))), {9})
        self.assertEqual(ids(view.Filter(keys=frozenset({"?"}))), {10})

    def test_labels_compare_exactly(self):
        self.assertEqual(ids(view.Filter(keys=frozenset({"Mouse 4"}))), {6})
        self.assertEqual(ids(view.Filter(keys=frozenset({"Mouse4"}))), set())
        self.assertEqual(ids(view.Filter(keys=frozenset({"mouse 4"}))), set())
        self.assertEqual(ids(view.Filter(keys=frozenset({"Nope"}))), set())

    def test_combined_text_is_not_a_key_label(self):
        flt = view.Filter(keys=frozenset({view.key_text(B_SHIFT_D)}))
        self.assertEqual(ids(flt), set())

    def test_keys_and_modifiers_are_anded(self):
        d, f = frozenset({D_LABEL}), frozenset({D_LABEL, F_LABEL})
        shift = frozenset({"shift"})
        self.assertEqual(ids(view.Filter(modifiers=shift, keys=d)), {2, 3})
        self.assertEqual(ids(view.Filter(modifiers=shift, keys=f)), {2, 3, 5})
        self.assertEqual(ids(view.Filter(modifiers=frozenset({"none"}), keys=d)), {1})

    def test_keys_and_text_are_anded(self):
        flt = view.Filter("modifier:shift", keys=frozenset({D_LABEL}))
        self.assertEqual(ids(flt), {2, 3})

    def test_keys_still_apply_alongside_a_text_error(self):
        flt = view.Filter("(", keys=frozenset({F_LABEL}))
        self.assertEqual(ids(flt), {4, 5})

    def test_keys_are_anded_with_device_and_conflicts_only(self):
        keys = frozenset({D_LABEL, F_LABEL, "Mouse 4"})
        self.assertEqual(ids(view.Filter(device="Mouse", keys=keys)), {6})
        both = ids(view.Filter(conflicts_only=True, keys=keys))
        self.assertEqual(both, ids(view.Filter(conflicts_only=True)) & ids(view.Filter(keys=keys)))

    def test_all_pieces_together(self):
        flt = view.Filter("key:d OR key:f", "Keyboard", False,
                          frozenset({"shift"}), frozenset({D_LABEL}))
        self.assertEqual(ids(flt), {2, 3})
        flt = view.Filter("key:d OR key:f", "Keyboard", False,
                          frozenset({"shift"}), frozenset({F_LABEL}))
        self.assertEqual(ids(flt), {5})


class TestKeyCounts(unittest.TestCase):
    def test_bare_keys_with_counts_sorted_casefold(self):
        got = view.key_counts(BINDS, view.Filter(), EMPTY)
        self.assertEqual(dict(got), {D_LABEL: 3, F_LABEL: 2, G_LABEL: 1, "Mouse 4": 1,
                                     DOWN_LABEL: 1, DPAD_LABEL: 1, "—": 1, "?": 1})
        self.assertEqual(got, sorted(got, key=lambda kv: kv[0].casefold()))

    def test_no_combined_text_entries(self):
        labels = [v for v, _ in view.key_counts(BINDS, view.Filter(), EMPTY)]
        self.assertFalse([v for v in labels if "+" in v])

    def test_counts_follow_the_modifiers_filter(self):
        flt = view.Filter(modifiers=frozenset({"shift"}))
        got = dict(view.key_counts(BINDS, flt, EMPTY))
        self.assertEqual(got, {D_LABEL: 2, F_LABEL: 1, "?": 1})

    def test_counts_follow_text_and_device(self):
        got = dict(view.key_counts(BINDS, view.Filter("key:d"), EMPTY))
        self.assertEqual(got, {D_LABEL: 3})
        got = dict(view.key_counts(BINDS, view.Filter(device="Mouse"), EMPTY))
        self.assertEqual(got, {"Mouse 4": 1})

    def test_the_keys_filter_itself_does_not_change_the_counts(self):
        plain = view.key_counts(BINDS, view.Filter(), EMPTY)
        checked = view.key_counts(BINDS, view.Filter(keys=frozenset({D_LABEL})), EMPTY)
        self.assertEqual(checked, plain)

    def test_checked_key_with_no_match_is_listed_with_zero(self):
        flt = view.Filter(keys=frozenset({"Nope"}))
        got = dict(view.key_counts(BINDS, flt, EMPTY))
        self.assertEqual(got["Nope"], 0)
        self.assertEqual(got[D_LABEL], 3)

    def test_checked_key_hidden_by_other_filters_is_listed_with_zero(self):
        flt = view.Filter(device="Mouse", keys=frozenset({D_LABEL}))
        got = dict(view.key_counts(BINDS, flt, EMPTY))
        self.assertEqual(got, {"Mouse 4": 1, D_LABEL: 0})

    def test_text_error_filters_nothing_from_the_counts(self):
        self.assertEqual(view.key_counts(BINDS, view.Filter("("), EMPTY),
                         view.key_counts(BINDS, view.Filter(), EMPTY))


class TestModifierCounts(unittest.TestCase):
    def test_four_entries_in_menu_order(self):
        got = view.modifier_counts(BINDS, view.Filter(), EMPTY)
        self.assertEqual(got, [("Shift", 4), ("Ctrl", 1), ("Alt", 1), ("None", 6)])

    def test_counts_follow_keys_text_and_device(self):
        flt = view.Filter(keys=frozenset({D_LABEL}))
        self.assertEqual(view.modifier_counts(BINDS, flt, EMPTY),
                         [("Shift", 2), ("Ctrl", 1), ("Alt", 0), ("None", 1)])
        got = view.modifier_counts(BINDS, view.Filter("key:d"), EMPTY)
        self.assertEqual(got, [("Shift", 2), ("Ctrl", 1), ("Alt", 0), ("None", 1)])
        got = view.modifier_counts(BINDS, view.Filter(device="Mouse"), EMPTY)
        self.assertEqual(got, [("Shift", 0), ("Ctrl", 0), ("Alt", 0), ("None", 1)])

    def test_the_modifiers_filter_itself_does_not_change_the_counts(self):
        plain = view.modifier_counts(BINDS, view.Filter(), EMPTY)
        for mods in ({"shift"}, {"shift", "ctrl"}, {"none"}):
            with self.subTest(mods=mods):
                flt = view.Filter(modifiers=frozenset(mods))
                self.assertEqual(view.modifier_counts(BINDS, flt, EMPTY), plain)

    def test_every_entry_is_listed_even_at_zero(self):
        flt = view.Filter(keys=frozenset({"Nope"}))
        self.assertEqual(view.modifier_counts(BINDS, flt, EMPTY),
                         [("Shift", 0), ("Ctrl", 0), ("Alt", 0), ("None", 0)])

    def test_text_error_filters_nothing_from_the_counts(self):
        self.assertEqual(view.modifier_counts(BINDS, view.Filter("("), EMPTY),
                         view.modifier_counts(BINDS, view.Filter(), EMPTY))


class TestModifiersMenuInFilter(unittest.TestCase):
    def test_default_is_no_requirement(self):
        self.assertEqual(view.Filter().modifiers, frozenset())
        self.assertEqual(ids(view.Filter()), {b.id for b in BINDS})

    def test_one_modifier(self):
        self.assertEqual(ids(view.Filter(modifiers=frozenset({"shift"}))), {2, 3, 5, 10})

    def test_several_require_all(self):
        got = ids(view.Filter(modifiers=frozenset({"shift", "ctrl"})))
        self.assertEqual(got, {3})

    def test_either_side_counts(self):
        self.assertIn(B_SHIFT_F.id, ids(view.Filter(modifiers=frozenset({"shift"}))))

    def test_none_requires_no_modifier(self):
        got = ids(view.Filter(modifiers=frozenset({"none"})))
        self.assertEqual(got, {1, 4, 6, 7, 8, 9})

    def test_menu_casing_is_accepted(self):
        got = ids(view.Filter(modifiers=frozenset({"Shift", "Ctrl"})))
        self.assertEqual(got, {3})
        self.assertEqual(ids(view.Filter(modifiers=frozenset({"None"}))), {1, 4, 6, 7, 8, 9})


class TestPiecesAreAnded(unittest.TestCase):
    def test_text_and_modifiers_menu(self):
        flt = view.Filter("key:d", modifiers=frozenset({"shift"}))
        self.assertEqual(ids(flt), {2, 3})


if __name__ == "__main__":
    unittest.main()
