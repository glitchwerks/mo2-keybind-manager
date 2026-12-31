"""Key filtering in view.py: query text, the Keys popup's keys and modifiers, and their counts."""

import dataclasses
import unittest
import unittest.mock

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
BINDS = [
    B_D,
    B_SHIFT_D,
    B_CS_D,
    B_F,
    B_SHIFT_F,
    B_MOUSE4,
    B_DOWN,
    B_DPAD,
    B_NONE,
    B_UNPAIRED,
    B_ALT_G,
]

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
        self.assertNotIn(B_F.id, got)  # action "Add Item"
        self.assertNotIn(B_DOWN.id, got)
        self.assertNotIn(B_DPAD.id, got)
        self.assertIn(B_F.id, ids(view.Filter("d")))  # the plain word still does

    def test_key_normalization_on_a_real_mouse_label(self):
        for text in ("key:mouse4", "key:Mouse4", 'key:"mouse 4"'):
            with self.subTest(text=text):
                self.assertEqual(ids(view.Filter(text)), {B_MOUSE4.id})

    def test_modifier_fields(self):
        self.assertEqual(ids(view.Filter("modifier:shift")), {2, 3, 5, 10})  # 10: unpaired LShift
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
        flt = view.Filter("jump", frozenset({"Keyboard"}), False)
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
        flt = view.Filter("key:d OR", devices=frozenset({"Mouse"}))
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
        self.assertEqual(ids(view.Filter(devices=frozenset({"Mouse"}), keys=keys)), {6})
        both = ids(view.Filter(conflicts_only=True, keys=keys))
        self.assertEqual(both, ids(view.Filter(conflicts_only=True)) & ids(view.Filter(keys=keys)))

    def test_all_pieces_together(self):
        flt = view.Filter(
            "key:d OR key:f",
            frozenset({"Keyboard"}),
            False,
            frozenset({"shift"}),
            frozenset({D_LABEL}),
        )
        self.assertEqual(ids(flt), {2, 3})
        flt = view.Filter(
            "key:d OR key:f",
            frozenset({"Keyboard"}),
            False,
            frozenset({"shift"}),
            frozenset({F_LABEL}),
        )
        self.assertEqual(ids(flt), {5})


class TestKeyCounts(unittest.TestCase):
    def test_bare_keys_with_counts_sorted_casefold(self):
        got = view.key_counts(BINDS, view.Filter(), EMPTY)
        self.assertEqual(
            dict(got),
            {
                D_LABEL: 3,
                F_LABEL: 2,
                G_LABEL: 1,
                "Mouse 4": 1,
                DOWN_LABEL: 1,
                DPAD_LABEL: 1,
                "—": 1,
                "?": 1,
            },
        )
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
        got = dict(view.key_counts(BINDS, view.Filter(devices=frozenset({"Mouse"})), EMPTY))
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
        flt = view.Filter(devices=frozenset({"Mouse"}), keys=frozenset({D_LABEL}))
        got = dict(view.key_counts(BINDS, flt, EMPTY))
        self.assertEqual(got, {"Mouse 4": 1, D_LABEL: 0})

    def test_text_error_filters_nothing_from_the_counts(self):
        self.assertEqual(
            view.key_counts(BINDS, view.Filter("("), EMPTY),
            view.key_counts(BINDS, view.Filter(), EMPTY),
        )


class TestModifierCounts(unittest.TestCase):
    def test_four_entries_in_menu_order(self):
        got = view.modifier_counts(BINDS, view.Filter(), EMPTY)
        self.assertEqual(got, [("Shift", 4), ("Ctrl", 1), ("Alt", 1), ("None", 6)])

    def test_counts_follow_keys_text_and_device(self):
        flt = view.Filter(keys=frozenset({D_LABEL}))
        self.assertEqual(
            view.modifier_counts(BINDS, flt, EMPTY),
            [("Shift", 2), ("Ctrl", 1), ("Alt", 0), ("None", 1)],
        )
        got = view.modifier_counts(BINDS, view.Filter("key:d"), EMPTY)
        self.assertEqual(got, [("Shift", 2), ("Ctrl", 1), ("Alt", 0), ("None", 1)])
        got = view.modifier_counts(BINDS, view.Filter(devices=frozenset({"Mouse"})), EMPTY)
        self.assertEqual(got, [("Shift", 0), ("Ctrl", 0), ("Alt", 0), ("None", 1)])

    def test_the_modifiers_filter_itself_does_not_change_the_counts(self):
        plain = view.modifier_counts(BINDS, view.Filter(), EMPTY)
        for mods in ({"shift"}, {"shift", "ctrl"}, {"none"}):
            with self.subTest(mods=mods):
                flt = view.Filter(modifiers=frozenset(mods))
                self.assertEqual(view.modifier_counts(BINDS, flt, EMPTY), plain)

    def test_every_entry_is_listed_even_at_zero(self):
        flt = view.Filter(keys=frozenset({"Nope"}))
        self.assertEqual(
            view.modifier_counts(BINDS, flt, EMPTY),
            [("Shift", 0), ("Ctrl", 0), ("Alt", 0), ("None", 0)],
        )

    def test_text_error_filters_nothing_from_the_counts(self):
        self.assertEqual(
            view.modifier_counts(BINDS, view.Filter("("), EMPTY),
            view.modifier_counts(BINDS, view.Filter(), EMPTY),
        )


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


class TestKeysButtonText(unittest.TestCase):
    """The Keys button label is bounded; the tip carries the full lists."""

    def test_the_label_shows_at_most_three_keys(self):
        self.assertEqual(view.KEYS_LABEL_MAX_KEYS, 3)

    def test_nothing_checked_is_plain_keys(self):
        self.assertEqual(view.keys_button_text(frozenset(), frozenset()), "Keys")

    def test_keys_only(self):
        self.assertEqual(view.keys_button_text(frozenset({"F5", "D"}), frozenset()), "Keys: D, F5")

    def test_modifiers_only(self):
        self.assertEqual(view.keys_button_text(frozenset(), frozenset({"shift"})), "Keys: Shift")

    def test_keys_and_modifiers_are_joined_with_a_plus(self):
        got = view.keys_button_text(frozenset({"F5", "D"}), frozenset({"ctrl", "shift"}))
        self.assertEqual(got, "Keys: D, F5 + Shift, Ctrl")

    def test_keys_sort_without_regard_to_case(self):
        got = view.keys_button_text(frozenset({"b", "A", "c"}), frozenset())
        self.assertEqual(got, "Keys: A, b, c")

    def test_three_keys_are_all_shown(self):
        got = view.keys_button_text(frozenset({"A", "B", "C"}), frozenset())
        self.assertEqual(got, "Keys: A, B, C")

    def test_a_fourth_key_becomes_plus_one_more(self):
        got = view.keys_button_text(frozenset({"A", "B", "C", "D"}), frozenset())
        self.assertEqual(got, "Keys: A, B, C +1 more")

    def test_extra_keys_with_modifiers(self):
        keys = frozenset({"G", "D", "F5", "A", "B", "C", "H"})
        got = view.keys_button_text(keys, frozenset({"ctrl", "shift"}))
        self.assertEqual(got, "Keys: A, B, C +4 more + Shift, Ctrl")

    def test_modifiers_follow_choice_order_and_are_not_truncated(self):
        got = view.keys_button_text(frozenset(), frozenset({"alt", "ctrl", "shift", "none"}))
        self.assertEqual(got, "Keys: Shift, Ctrl, Alt, None")

    def test_a_long_key_list_keeps_the_label_short(self):
        keys = frozenset("Key%02d" % i for i in range(30))
        self.assertLess(len(view.keys_button_text(keys, frozenset())), 60)

    def test_the_tip_is_empty_when_nothing_is_checked(self):
        self.assertEqual(view.keys_button_tip(frozenset(), frozenset()), "")

    def test_the_tip_lists_every_key(self):
        keys = frozenset({"D", "C", "B", "A", "E"})
        self.assertEqual(view.keys_button_tip(keys, frozenset()), "Keys: A, B, C, D, E")

    def test_the_tip_lists_modifiers_on_their_own_line(self):
        got = view.keys_button_tip(frozenset({"B", "A", "C", "D"}), frozenset({"ctrl", "shift"}))
        self.assertEqual(got, "Keys: A, B, C, D\nModifiers: Shift, Ctrl")

    def test_the_tip_with_only_modifiers_has_one_line(self):
        self.assertEqual(view.keys_button_tip(frozenset(), frozenset({"alt"})), "Modifiers: Alt")


def span(lo, hi):
    return range(lo, hi + 1)


# The doc's code-range table, spelled out independently of any implementation.
GROUP_CODES = {
    "Letters": [*span(0x10, 0x19), *span(0x1E, 0x26), *span(0x2C, 0x32)],
    "Numbers": [*span(0x02, 0x0B)],
    "Symbols": [
        *span(0x0C, 0x0D),
        *span(0x1A, 0x1B),
        *span(0x27, 0x29),
        0x2B,
        *span(0x33, 0x35),
        0x56,
        0x7D,
        *span(0x91, 0x93),
    ],
    "Function": [*span(0x3B, 0x44), *span(0x57, 0x58), *span(0x64, 0x66)],
    "Navigation": [*span(0xC7, 0xC9), 0xCB, 0xCD, *span(0xCF, 0xD3)],
    "Editing": [0x01, 0x0E, 0x0F, 0x1C, 0x39, 0x3A],
    "Numpad": [0x37, 0x45, *span(0x47, 0x53), 0x8D, 0x9C, 0xB3, 0xB5],
    "Modifier keys": [0x1D, 0x2A, 0x36, 0x38, 0x9D, 0xB8, 0xDB, 0xDC],
    "Media & system": [
        0x46,
        0x90,
        0x95,
        0x99,
        *span(0xA0, 0xA2),
        0xA4,
        0xAE,
        0xB0,
        0xB2,
        0xB7,
        0xC5,
        *span(0xDD, 0xDF),
        0xE3,
        *span(0xE5, 0xED),
    ],
    "Mouse": [*span(256, 265)],
    "Gamepad": [*span(266, 281)],
}
GROUP_ORDER = (
    "Letters",
    "Numbers",
    "Symbols",
    "Function",
    "Navigation",
    "Editing",
    "Numpad",
    "Modifier keys",
    "Media & system",
    "Mouse",
    "Gamepad",
    "Other",
)


class TestKeyGroup(unittest.TestCase):
    def test_the_group_names_are_in_table_order(self):
        self.assertEqual(tuple(view.KEY_GROUPS), GROUP_ORDER)

    def test_every_listed_code_is_in_its_group(self):
        n = 0
        for group, codes in GROUP_CODES.items():
            for code in codes:
                n += 1
                with self.subTest(group=group, code=code):
                    self.assertEqual(view.key_group(bind(n, code)), group)

    def test_every_other_code_is_other(self):
        listed = {c for codes in GROUP_CODES.values() for c in codes}
        for code in range(0, 300):
            if code not in listed:
                with self.subTest(code=code):
                    self.assertEqual(view.key_group(bind(1, code)), "Other")

    def test_the_boundaries(self):
        cases = {
            0x19: "Letters",
            0x1A: "Symbols",
            0x1E: "Letters",
            0x26: "Letters",
            0x27: "Symbols",
            0x44: "Function",
            0x45: "Numpad",
            0x55: "Other",
            0x56: "Symbols",
            255: "Other",
            256: "Mouse",
            265: "Mouse",
            266: "Gamepad",
            281: "Gamepad",
            282: "Other",
        }
        for code, group in cases.items():
            with self.subTest(code=code):
                self.assertEqual(view.key_group(bind(1, code)), group)

    def test_modifiers_in_the_chord_do_not_change_the_group(self):
        self.assertEqual(view.key_group(bind(1, D, mods={LSHIFT, LCTRL})), "Letters")
        self.assertEqual(view.key_group(bind(1, 0x3B, mods={LALT})), "Function")

    def test_the_label_does_not_decide_the_group(self):
        with unittest.mock.patch.object(view, "label", lambda code: "Z"):
            self.assertEqual(view.key_group(bind(1, 0x0C)), "Symbols")
            self.assertEqual(view.key_group(bind(1, 0x3B)), "Function")
            self.assertEqual(view.key_group(bind(1, 267)), "Gamepad")

    def test_a_gamepad_button_labelled_like_a_letter_is_gamepad(self):
        from keybind_manager import keycodes

        code = next(c for c in range(266, 282) if keycodes.label(c) in ("A", "B", "X", "Y"))
        self.assertEqual(view.key_group(bind(1, code)), "Gamepad")

    def test_an_unpaired_modifier_is_modifier_keys(self):
        self.assertEqual(view.key_group(B_UNPAIRED), "Modifier keys")
        self.assertEqual(view.key_group(bind(1, unpaired=0x1D)), "Modifier keys")

    def test_a_bind_with_no_key_is_other(self):
        self.assertEqual(view.key_group(B_NONE), "Other")

    def test_the_sample_binds(self):
        got = {b.id: view.key_group(b) for b in BINDS}
        self.assertEqual(
            got,
            {
                1: "Letters",
                2: "Letters",
                3: "Letters",
                4: "Letters",
                5: "Letters",
                6: "Mouse",
                7: "Navigation",
                8: "Gamepad",
                9: "Other",
                10: "Modifier keys",
                11: "Letters",
            },
        )


def groups(*names):
    return frozenset(names)


class TestFilterKeyGroups(unittest.TestCase):
    LETTERS = {1, 2, 3, 4, 5, 11}

    def test_summary_ids_follow_key_groups_and_default_to_no_filter(self):
        names = [f.name for f in dataclasses.fields(view.Filter) if f.init]
        self.assertEqual(
            names,
            [
                "text",
                "devices",
                "conflicts_only",
                "modifiers",
                "keys",
                "key_groups",
                "summary_ids",
                "sources",
                "set_ins",
            ],
        )
        self.assertIsNone(view.Filter().summary_ids)
        self.assertEqual(view.Filter().key_groups, frozenset())
        self.assertEqual(view.Filter().sources, frozenset())
        self.assertEqual(view.Filter().set_ins, frozenset())

    def test_summary_ids_intersect_groups_and_distinguish_empty_from_unfiltered(self):
        self.assertEqual(ids(view.Filter(summary_ids=frozenset())), set())
        flt = view.Filter(key_groups=groups("Letters"), summary_ids=frozenset({1, 6}))
        self.assertEqual(ids(flt), {1})

    def test_empty_groups_and_keys_filter_nothing(self):
        self.assertEqual(ids(view.Filter(key_groups=frozenset())), {b.id for b in BINDS})

    def test_a_group_passes_every_bind_in_it(self):
        self.assertEqual(ids(view.Filter(key_groups=groups("Letters"))), self.LETTERS)
        self.assertEqual(ids(view.Filter(key_groups=groups("Mouse"))), {6})
        self.assertEqual(ids(view.Filter(key_groups=groups("Modifier keys"))), {10})
        self.assertEqual(ids(view.Filter(key_groups=groups("Other"))), {9})

    def test_groups_are_an_or(self):
        flt = view.Filter(key_groups=groups("Mouse", "Gamepad"))
        self.assertEqual(ids(flt), {6, 8})

    def test_groups_and_keys_are_an_or(self):
        flt = view.Filter(keys=frozenset({DOWN_LABEL}), key_groups=groups("Mouse"))
        self.assertEqual(ids(flt), {6, 7})

    def test_a_group_with_no_binds_filters_everything_out(self):
        self.assertEqual(ids(view.Filter(key_groups=groups("Numbers"))), set())

    def test_a_group_is_anded_with_the_other_filters(self):
        g = groups("Letters")
        self.assertEqual(ids(view.Filter(key_groups=g, modifiers=frozenset({"shift"}))), {2, 3, 5})
        self.assertEqual(ids(view.Filter("key:d", key_groups=g)), {1, 2, 3})
        self.assertEqual(ids(view.Filter(devices=frozenset({"Mouse"}), key_groups=g)), set())
        both = ids(view.Filter(conflicts_only=True, key_groups=g))
        self.assertEqual(both, ids(view.Filter(conflicts_only=True)) & self.LETTERS)

    def test_a_group_still_applies_alongside_a_text_error(self):
        self.assertEqual(ids(view.Filter("(", key_groups=groups("Mouse"))), {6})

    def test_all_six_fields_positionally(self):
        flt = view.Filter("", frozenset(), False, frozenset(), frozenset(), groups("Navigation"))
        self.assertEqual(ids(flt), {7})


class TestGroupCounts(unittest.TestCase):
    def test_groups_in_table_order_with_counts_and_no_empty_ones(self):
        got = view.group_counts(BINDS, view.Filter(), EMPTY)
        self.assertEqual(
            got,
            [
                ("Letters", 6),
                ("Navigation", 1),
                ("Modifier keys", 1),
                ("Mouse", 1),
                ("Gamepad", 1),
                ("Other", 1),
            ],
        )

    def test_counts_follow_the_other_filters(self):
        flt = view.Filter(modifiers=frozenset({"shift"}))
        self.assertEqual(
            view.group_counts(BINDS, flt, EMPTY), [("Letters", 3), ("Modifier keys", 1)]
        )
        self.assertEqual(
            view.group_counts(BINDS, view.Filter(devices=frozenset({"Mouse"})), EMPTY),
            [("Mouse", 1)],
        )
        self.assertEqual(view.group_counts(BINDS, view.Filter("key:d"), EMPTY), [("Letters", 3)])

    def test_the_keys_and_groups_selection_does_not_change_the_counts(self):
        plain = view.group_counts(BINDS, view.Filter(), EMPTY)
        for flt in (
            view.Filter(keys=frozenset({D_LABEL})),
            view.Filter(key_groups=groups("Mouse")),
            view.Filter(keys=frozenset({D_LABEL}), key_groups=groups("Mouse")),
        ):
            with self.subTest(flt=flt):
                self.assertEqual(view.group_counts(BINDS, flt, EMPTY), plain)

    def test_a_checked_group_with_no_binds_is_listed_with_zero_in_order(self):
        flt = view.Filter(key_groups=groups("Numbers"))
        got = view.group_counts(BINDS, flt, EMPTY)
        self.assertEqual(
            [n for n, _ in got],
            ["Letters", "Numbers", "Navigation", "Modifier keys", "Mouse", "Gamepad", "Other"],
        )
        self.assertEqual(dict(got)["Numbers"], 0)

    def test_a_checked_group_emptied_by_other_filters_is_listed_with_zero(self):
        flt = view.Filter(devices=frozenset({"Mouse"}), key_groups=groups("Letters"))
        self.assertEqual(view.group_counts(BINDS, flt, EMPTY), [("Letters", 0), ("Mouse", 1)])

    def test_a_group_count_is_the_sum_of_its_keys_counts(self):
        counts = dict(view.key_counts(BINDS, view.Filter(), EMPTY))
        letters = sum(counts[k] for k in (D_LABEL, F_LABEL, G_LABEL))
        self.assertEqual(dict(view.group_counts(BINDS, view.Filter(), EMPTY))["Letters"], letters)

    def test_key_counts_ignore_the_groups_selection(self):
        plain = view.key_counts(BINDS, view.Filter(), EMPTY)
        flt = view.Filter(key_groups=groups("Mouse"))
        self.assertEqual(view.key_counts(BINDS, flt, EMPTY), plain)

    def test_a_text_error_filters_nothing_from_the_counts(self):
        self.assertEqual(
            view.group_counts(BINDS, view.Filter("("), EMPTY),
            view.group_counts(BINDS, view.Filter(), EMPTY),
        )


class TestKeysButtonTextWithGroups(unittest.TestCase):
    def test_a_group_alone(self):
        got = view.keys_button_text(frozenset(), frozenset(), frozenset({"Letters"}))
        self.assertEqual(got, "Keys: Letters")

    def test_groups_follow_table_order_not_alphabetical(self):
        got = view.keys_button_text(
            frozenset(), frozenset(), frozenset({"Mouse", "Numbers", "Letters"})
        )
        self.assertEqual(got, "Keys: Letters, Numbers, Mouse")

    def test_groups_are_named_before_keys_within_the_cap(self):
        got = view.keys_button_text(
            frozenset({"F5", "G", "H"}), frozenset(), frozenset({"Function", "Letters"})
        )
        self.assertEqual(got, "Keys: Letters, Function, F5 +2 more")

    def test_the_cap_counts_groups_and_keys_together(self):
        got = view.keys_button_text(
            frozenset({"A"}), frozenset(), frozenset({"Letters", "Numbers", "Symbols", "Function"})
        )
        self.assertEqual(got, "Keys: Letters, Numbers, Symbols +2 more")

    def test_groups_keys_and_modifiers_together(self):
        got = view.keys_button_text(
            frozenset({"F5"}), frozenset({"ctrl", "shift"}), frozenset({"Letters"})
        )
        self.assertEqual(got, "Keys: Letters, F5 + Shift, Ctrl")

    def test_the_third_argument_is_optional(self):
        self.assertEqual(view.keys_button_text(frozenset({"D"}), frozenset()), "Keys: D")

    def test_the_tip_names_every_group_before_the_keys(self):
        tip = view.keys_button_tip(
            frozenset({"A", "B", "C", "D"}),
            frozenset({"shift"}),
            frozenset({"Letters", "Function", "Mouse", "Gamepad"}),
        )
        for name in ("Letters", "Function", "Mouse", "Gamepad", "A", "B", "C", "D", "Shift"):
            self.assertIn(name, tip)
        self.assertLess(tip.index("Letters"), tip.index("A, B"))
        self.assertLess(tip.index("Letters"), tip.index("Function"))
        self.assertLess(tip.index("Function"), tip.index("Mouse"))

    def test_the_tip_with_only_groups_is_not_empty(self):
        tip = view.keys_button_tip(frozenset(), frozenset(), frozenset({"Mouse"}))
        self.assertIn("Mouse", tip)

    def test_the_tip_is_empty_when_nothing_is_checked(self):
        self.assertEqual(view.keys_button_tip(frozenset(), frozenset(), frozenset()), "")


class TestGroupedKeyCounts(unittest.TestCase):
    """Per-key entries are counted per (group, label): A is both a letter and a gamepad button."""

    A_KB, A_PAD, G_KB = 0x1E, 276, 0x22
    KB = bind(21, 0x1E, mod="Alpha", action="Kb A")  # keyboard first
    PAD = bind(22, 276, mod="Beta", action="Pad A")
    SHIFT_KB = bind(23, 0x1E, mods={LSHIFT}, mod="Beta", action="Kb Shift A")
    GKB = bind(24, 0x22, mod="Alpha", action="Kb G")
    SAME = [KB, PAD, GKB]

    def grouped(self, flt=None, binds=None):
        return view.grouped_key_counts(
            self.SAME if binds is None else binds, flt or view.Filter(), EMPTY
        )

    def test_a_shared_label_is_listed_under_both_groups(self):
        self.assertEqual(
            self.grouped(), [("Letters", 2, [("A", 1), ("G", 1)]), ("Gamepad", 1, [("A", 1)])]
        )

    def test_counts_are_per_group(self):
        binds = [self.KB, self.SHIFT_KB, self.PAD]
        self.assertEqual(
            self.grouped(binds=binds), [("Letters", 2, [("A", 2)]), ("Gamepad", 1, [("A", 1)])]
        )

    def test_device_filter_keeps_the_label_under_the_matching_group_only(self):
        got = self.grouped(view.Filter(devices=frozenset({"Gamepad"})))
        self.assertEqual(got, [("Gamepad", 1, [("A", 1)])])

    def test_keyboard_device_drops_the_gamepad_group(self):
        got = self.grouped(view.Filter(devices=frozenset({"Keyboard"})))
        self.assertEqual(got, [("Letters", 2, [("A", 1), ("G", 1)])])

    def test_text_filter_excluding_the_keyboard_bind(self):
        got = self.grouped(view.Filter("Pad"))
        self.assertEqual(got, [("Gamepad", 1, [("A", 1)])])

    def test_modifier_filter_excluding_the_keyboard_bind(self):
        binds = [self.KB, self.SHIFT_KB, self.PAD]
        got = self.grouped(view.Filter(modifiers=frozenset({"shift"})), binds)
        self.assertEqual(got, [("Letters", 1, [("A", 1)])])

    def test_a_unique_label_stays_under_its_group(self):
        got = dict((g, kids) for g, _, kids in self.grouped())
        self.assertIn(("G", 1), got["Letters"])
        self.assertNotIn(("G", 1), got["Gamepad"])

    def test_group_counts_match_group_counts(self):
        flt = view.Filter(devices=frozenset({"Keyboard"}))
        got = [(g, n) for g, n, _ in self.grouped(flt)]
        self.assertEqual(got, view.group_counts(self.SAME, flt, EMPTY))

    def test_the_keys_and_groups_selection_is_ignored(self):
        plain = self.grouped()
        flt = view.Filter(keys=frozenset({"A"}), key_groups=frozenset({"Letters"}))
        self.assertEqual(self.grouped(flt), plain)

    def test_a_checked_group_with_no_match_is_listed_with_zero(self):
        flt = view.Filter(devices=frozenset({"Gamepad"}), key_groups=frozenset({"Letters"}))
        self.assertEqual(self.grouped(flt), [("Letters", 0, []), ("Gamepad", 1, [("A", 1)])])

    def test_a_checked_stale_key_is_listed_under_other_with_zero(self):
        flt = view.Filter(keys=frozenset({"Nope"}))
        got = self.grouped(flt)
        self.assertEqual(got[-1], ("Other", 0, [("Nope", 0)]))
        self.assertEqual(got[:-1], self.grouped())

    def test_a_checked_key_already_listed_is_not_repeated_under_other(self):
        flt = view.Filter(devices=frozenset({"Gamepad"}), keys=frozenset({"A"}))
        self.assertEqual(self.grouped(flt), [("Gamepad", 1, [("A", 1)])])

    def test_keys_sort_casefold(self):
        binds = [bind(31, 0x30, action="b"), bind(32, 0x1E, action="a"), bind(33, 0x2E, action="c")]
        got = self.grouped(binds=binds)
        labels = [k for k, _ in got[0][2]]
        self.assertEqual(labels, sorted(labels, key=str.casefold))


if __name__ == "__main__":
    unittest.main()
