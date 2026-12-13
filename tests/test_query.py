"""The filter box's query language, checked on hand-built field values without Qt.

API under test (keybind_manager/query.py):
    parse(text) -> Query                  never raises
    Query.error -> ParseError | None      ParseError has .message (str) and .pos (int)
    Query.matches(fields) -> bool         a Query with an error matches everything
    Fields(key, modifiers, mod, action, text)
        key        bare key label, as shown ("D", "Mouse 4")
        modifiers  modifier labels as view.key_parts gives them ("LShift", "RCtrl")
        text       the casefolded plain-word haystack (key text, mod and action)
"""
import unittest

from keybind_manager import query


def fields(key="D", modifiers=(), mod="Mod A", action="Action"):
    text = " ".join((" + ".join([*modifiers, key]), mod, action)).casefold()
    return query.Fields(key=key, modifiers=tuple(modifiers), mod=mod, action=action, text=text)


def hits(text, **kw):
    q = query.parse(text)
    assert q.error is None, q.error
    return q.matches(fields(**kw))


class TestPlainWords(unittest.TestCase):
    def test_empty_text_matches_everything(self):
        self.assertTrue(hits(""))
        self.assertTrue(hits("   "))
        self.assertIsNone(query.parse("").error)

    def test_word_is_a_casefolded_substring_of_key_mod_and_action(self):
        self.assertTrue(hits("jum", action="Jump"))
        self.assertTrue(hits("JUMP", action="Jump"))
        self.assertTrue(hits("alpha", mod="Alpha Mod"))
        self.assertTrue(hits("shift", modifiers=("LShift",)))
        self.assertFalse(hits("zzz"))

    def test_words_are_anded(self):
        self.assertTrue(hits("shift g", key="G", modifiers=("LShift",)))
        self.assertFalse(hits("shift g", key="F", modifiers=("LShift",)))

    def test_quoted_phrase_is_one_word(self):
        self.assertTrue(hits('"open map"', action="Open Map"))
        self.assertFalse(hits('"open map"', action="Open the Map"))

    def test_lowercase_operators_are_plain_words(self):
        self.assertTrue(hits("not now", action="Not Now"))
        self.assertFalse(hits("not now", action="Jump"))
        self.assertTrue(hits("or", action="Sort Items"))
        self.assertFalse(hits("or", action="Jump", mod="Mod A"))
        self.assertTrue(hits("and", action="Stand"))
        self.assertFalse(hits("and", action="Jump"))


class TestKeyField(unittest.TestCase):
    def test_key_is_exact_not_substring(self):
        self.assertTrue(hits("key:d", key="D"))
        self.assertFalse(hits("key:d", key="Down"))
        self.assertFalse(hits("key:d", key="DPad Down"))
        self.assertFalse(hits("key:d", key="F", action="Add"))

    def test_key_ignores_modifiers(self):
        self.assertTrue(hits("key:d", key="D", modifiers=("LShift", "LCtrl")))

    def test_key_ignores_case_and_whitespace(self):
        for text in ("key:mouse4", "key:Mouse4", 'key:"mouse 4"', "KEY:MOUSE4", 'key:"Mouse 4"'):
            with self.subTest(text=text):
                self.assertTrue(hits(text, key="Mouse 4"))
        self.assertFalse(hits("key:mouse4", key="Mouse 5"))

    def test_key_f5(self):
        self.assertTrue(hits("key:f5", key="F5"))
        self.assertFalse(hits("key:f5", key="F"))
        self.assertFalse(hits("key:f", key="F5"))


class TestModifierField(unittest.TestCase):
    def test_shift_ctrl_alt_match_either_side(self):
        self.assertTrue(hits("modifier:shift", modifiers=("LShift",)))
        self.assertTrue(hits("modifier:shift", modifiers=("RShift",)))
        self.assertTrue(hits("modifier:ctrl", modifiers=("LCtrl",)))
        self.assertTrue(hits("modifier:alt", modifiers=("LAlt",)))
        self.assertFalse(hits("modifier:alt", modifiers=("LShift",)))

    def test_other_modifiers_are_allowed(self):
        self.assertTrue(hits("modifier:shift", modifiers=("LCtrl", "LShift")))

    def test_none_means_no_modifier(self):
        self.assertTrue(hits("modifier:none", modifiers=()))
        self.assertFalse(hits("modifier:none", modifiers=("LShift",)))
        self.assertFalse(hits("modifier:shift", modifiers=()))

    def test_repeated_field_requires_both(self):
        self.assertTrue(hits("modifier:shift modifier:ctrl", modifiers=("LCtrl", "LShift")))
        self.assertFalse(hits("modifier:shift modifier:ctrl", modifiers=("LShift",)))

    def test_any_of_is_explicit(self):
        self.assertTrue(hits("modifier:shift OR modifier:ctrl", modifiers=("LCtrl",)))
        self.assertFalse(hits("modifier:shift OR modifier:ctrl", modifiers=("LAlt",)))

    def test_field_name_and_value_ignore_case(self):
        self.assertTrue(hits("Modifier:SHIFT", modifiers=("LShift",)))


class TestModAndActionFields(unittest.TestCase):
    def test_substring_on_the_column_only(self):
        self.assertTrue(hits("mod:alp", mod="Alpha"))
        self.assertFalse(hits("mod:alp", mod="Beta", action="Alpine"))
        self.assertTrue(hits("action:jum", action="Jump"))
        self.assertFalse(hits("action:jum", action="Sprint", mod="Jumpy"))

    def test_case_insensitive(self):
        self.assertTrue(hits("ACTION:JUMP", action="jump"))
        self.assertTrue(hits("Mod:ALPHA", mod="alpha"))

    def test_quoted_value_with_spaces(self):
        self.assertTrue(hits('action:"open map"', action="Open Map"))
        self.assertFalse(hits('action:"open map"', action="Open"))
        self.assertTrue(hits('mod:"better control"', mod="Better Control Map"))


class TestOperators(unittest.TestCase):
    def test_implicit_and_equals_explicit_and(self):
        for text in ("key:d modifier:shift", "key:d AND modifier:shift"):
            with self.subTest(text=text):
                self.assertTrue(hits(text, key="D", modifiers=("LShift",)))
                self.assertFalse(hits(text, key="D", modifiers=()))
                self.assertFalse(hits(text, key="F", modifiers=("LShift",)))

    def test_or(self):
        self.assertTrue(hits("key:d OR key:f", key="F"))
        self.assertTrue(hits("key:d OR key:f", key="D"))
        self.assertFalse(hits("key:d OR key:f", key="G"))

    def test_not_and_minus(self):
        for text in ("NOT key:g", "-key:g"):
            with self.subTest(text=text):
                self.assertFalse(hits(text, key="G"))
                self.assertTrue(hits(text, key="D"))

    def test_minus_before_a_plain_word(self):
        self.assertFalse(hits("-jump", action="Jump"))
        self.assertTrue(hits("-jump", action="Sprint"))

    def test_and_binds_tighter_than_or(self):
        text = "key:d OR key:f modifier:shift"
        self.assertTrue(hits(text, key="D", modifiers=()))
        self.assertTrue(hits(text, key="F", modifiers=("LShift",)))
        self.assertFalse(hits(text, key="F", modifiers=()))
        self.assertFalse(hits(text, key="G", modifiers=("LShift",)))

    def test_not_binds_tighter_than_and(self):
        text = "NOT key:d modifier:shift"          # (NOT key:d) AND modifier:shift
        self.assertTrue(hits(text, key="F", modifiers=("LShift",)))
        self.assertFalse(hits(text, key="D", modifiers=("LShift",)))
        self.assertFalse(hits(text, key="F", modifiers=()))

    def test_parentheses_override_precedence(self):
        text = "(key:d OR key:f) modifier:shift"
        self.assertTrue(hits(text, key="D", modifiers=("LShift",)))
        self.assertFalse(hits(text, key="D", modifiers=()))

    def test_not_of_a_group(self):
        self.assertFalse(hits("NOT (key:d OR key:f)", key="F"))
        self.assertTrue(hits("NOT (key:d OR key:f)", key="G"))

    def test_nested_parentheses(self):
        text = "((key:d OR key:f) AND modifier:shift) OR key:g"
        self.assertTrue(hits(text, key="G"))
        self.assertTrue(hits(text, key="F", modifiers=("LShift",)))
        self.assertFalse(hits(text, key="F"))

    def test_operators_are_capitals_only(self):
        # lowercase "or" is a plain word: key:d AND "or" AND key:f, never true for one bind
        q = query.parse("key:d or key:f")
        self.assertIsNone(q.error)
        self.assertFalse(q.matches(fields(key="D", action="Jump")))
        self.assertFalse(q.matches(fields(key="F", action="Jump")))


class TestBadSyntax(unittest.TestCase):
    def check(self, text):
        q = query.parse(text)              # must not raise
        self.assertIsNotNone(q.error, text)
        self.assertIsInstance(q.error.message, str)
        self.assertTrue(q.error.message)
        self.assertIsInstance(q.error.pos, int)
        self.assertTrue(0 <= q.error.pos <= len(text), (text, q.error.pos))
        return q

    def test_unclosed_parenthesis(self):
        q = self.check("(key:d OR key:f")
        self.assertIn(q.error.pos, (0, len("(key:d OR key:f")))

    def test_stray_closing_parenthesis(self):
        q = self.check("key:d )")
        self.assertEqual(q.error.pos, 6)

    def test_trailing_or(self):
        self.check("key:d OR")

    def test_leading_or(self):
        self.check("OR key:d")

    def test_trailing_not(self):
        self.check("key:d NOT")

    def test_unknown_field(self):
        q = self.check("foo:bar")
        self.assertEqual(q.error.pos, 0)
        q = self.check("key:d foo:bar")
        self.assertEqual(q.error.pos, 6)

    def test_empty_value(self):
        self.check("key:")
        self.check("action: key:d")

    def test_unterminated_quote(self):
        self.check('action:"open map')

    def test_empty_parentheses(self):
        self.check("()")

    def test_an_error_query_matches_everything(self):
        q = query.parse("key:d OR")
        self.assertTrue(q.matches(fields(key="Z")))

    def test_good_text_has_no_error(self):
        for text in ("key:d", "(key:d OR key:f) -modifier:shift", "plain words"):
            with self.subTest(text=text):
                self.assertIsNone(query.parse(text).error)


if __name__ == "__main__":
    unittest.main()
