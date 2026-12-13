"""Key filtering in view.py: query text, bare-key header list and the Modifiers menu."""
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

    def test_positional_signature_is_unchanged(self):
        flt = view.Filter("jump", "Keyboard", False, {})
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


class TestBareKeyList(unittest.TestCase):
    def test_values_are_bare_keys_with_counts(self):
        d, f, g = (view.key_parts(b)[1] for b in (B_D, B_F, B_ALT_G))
        got = view.column_values(BINDS, "key")
        self.assertEqual(dict(got), {d: 3, f: 2, g: 1, "Mouse 4": 1,
                                     view.key_parts(B_DOWN)[1]: 1,
                                     view.key_parts(B_DPAD)[1]: 1,
                                     "—": 1, "?": 1})
        self.assertEqual(got, sorted(got, key=lambda kv: kv[0].casefold()))

    def test_no_combined_text_entries(self):
        labels = [v for v, _ in view.column_values(BINDS, "key")]
        self.assertFalse([v for v in labels if "+" in v])

    def test_other_columns_are_unchanged(self):
        self.assertEqual(view.column_values(BINDS, "mod"),
                         [("Alpha", 7), ("Beta", 2), ("Gamma", 2)])
        self.assertEqual(view.column_values(BINDS, "action")[0], ("Add Item", 1))


class TestExcludedBareKeys(unittest.TestCase):
    def test_excluding_a_key_hides_it_with_every_modifier(self):
        d = view.key_parts(B_D)[1]
        got = ids(view.Filter(excluded={"key": frozenset({d})}))
        self.assertEqual(got, {b.id for b in BINDS} - {1, 2, 3})

    def test_excluding_two_keys(self):
        d, f = view.key_parts(B_D)[1], view.key_parts(B_F)[1]
        got = ids(view.Filter(excluded={"key": frozenset({d, f})}))
        self.assertEqual(got, {6, 7, 8, 9, 10, 11})

    def test_unbound_and_unpaired_labels_can_be_excluded(self):
        got = ids(view.Filter(excluded={"key": frozenset({"—", "?"})}))
        self.assertEqual(got, {b.id for b in BINDS} - {9, 10})

    def test_combined_text_no_longer_excludes(self):
        flt = view.Filter(excluded={"key": frozenset({view.key_text(B_SHIFT_D)})})
        self.assertEqual(ids(flt), {b.id for b in BINDS})

    def test_other_columns_still_compare_cell_text(self):
        got = ids(view.Filter(excluded={"mod": frozenset({"Gamma"})}))
        self.assertEqual(got, {b.id for b in BINDS} - {5, 6})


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

    def test_text_and_key_header_list(self):
        d = view.key_parts(B_D)[1]
        flt = view.Filter("modifier:shift", excluded={"key": frozenset({d})})
        # Excluding D drops 1, 2, 3. Bind 10 (unpaired LShift, key label "?") stays:
        # it matches modifier:shift and its key label is not D.
        self.assertEqual(ids(flt), {5, 10})

    def test_all_three_with_device_and_header_filters(self):
        flt = view.Filter("key:d OR key:f", "Keyboard", False,
                          {"mod": frozenset({"Gamma"})}, frozenset({"shift"}))
        self.assertEqual(ids(flt), {2, 3})


if __name__ == "__main__":
    unittest.main()
