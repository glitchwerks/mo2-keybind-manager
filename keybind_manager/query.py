"""The filter box's query language, without Qt.

``parse(text)`` never raises: it returns a ``Query`` that either matches binds
or carries a ``ParseError`` (a query with an error matches everything, so the
caller decides what to do with it).

Grammar, loosest to tightest binding::

    or   := and ("OR" and)*
    and  := not (["AND"] not)*          a space is AND too
    not  := ("NOT" | "-") not | atom
    atom := "(" or ")" | word | field ":" value

Operators are capitals only, so lowercase ``or`` stays a plain search word.
Values with spaces are double-quoted: ``action:"open map"``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

FIELDS = ("key", "modifier", "mod", "action", "source", "setin")
MODIFIER_NAMES = ("shift", "ctrl", "alt")
NONE = "none"
_OPERATORS = ("AND", "OR", "NOT")


@dataclass(frozen=True)
class Fields:
    """One bind's searchable values; ``text`` is the casefolded plain-word haystack."""

    key: str
    modifiers: tuple[str, ...]
    mod: str
    action: str
    text: str
    source: str = ""
    set_in: str = ""


@dataclass(frozen=True)
class ParseError:
    message: str
    pos: int


def modifier_name(label: str) -> str:
    """ "LShift" and "RShift" are both "shift"; anything else is its casefolded label."""
    name = label.casefold()
    return name[1:] if name[1:] in MODIFIER_NAMES else name


def normalize_key(text: str) -> str:
    """Casefold and drop all whitespace, so "Mouse 4" and "mouse4" compare equal."""
    return "".join(text.split()).casefold()


Predicate = Callable[[Fields], bool]


@dataclass(frozen=True)
class Query:
    error: ParseError | None = None
    predicate: Predicate | None = None  # None: nothing to test

    @property
    def active(self) -> bool:
        """Whether matches() can reject anything."""
        return self.predicate is not None

    def matches(self, f: Fields) -> bool:
        return self.predicate is None or self.predicate(f)


class _Error(Exception):
    def __init__(self, message: str, pos: int):
        super().__init__(message)
        self.error = ParseError(message, pos)


@dataclass(frozen=True)
class _Token:
    kind: str  # "(", ")", "NOT", "AND", "OR", "term"
    pos: int
    field: str = ""  # "" for a plain word
    value: str = ""


def _tokenize(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c in "()":
            tokens.append(_Token(c, i))
            i += 1
        elif c == "-" and i + 1 < n and not text[i + 1].isspace():
            tokens.append(_Token("NOT", i))
            i += 1
        else:
            start = i
            parts: list[str] = []  # the word with quotes removed
            colon = -1  # index in the unquoted word of the first ":"
            while i < n and not text[i].isspace() and text[i] not in "()":
                if text[i] == '"':
                    end = text.find('"', i + 1)
                    if end < 0:
                        raise _Error("Missing closing quote", i)
                    parts.append(text[i + 1 : end])
                    i = end + 1
                    continue
                if text[i] == ":" and colon < 0 and "".join(parts):
                    colon = len("".join(parts))
                parts.append(text[i])
                i += 1
            word = "".join(parts)
            if text[start:i] in _OPERATORS:
                tokens.append(_Token(text[start:i], start))
            elif colon >= 0:
                tokens.append(_Token("term", start, word[:colon].casefold(), word[colon + 1 :]))
            else:
                tokens.append(_Token("term", start, "", word))
    return tokens


def _term(tok: _Token) -> Predicate:
    value = tok.value.casefold()
    if not tok.field:
        return lambda f: value in f.text
    if tok.field not in FIELDS:
        raise _Error(f"Unknown field '{tok.field}' (use {', '.join(FIELDS)})", tok.pos)
    if not value:
        raise _Error(f"Nothing after '{tok.field}:'", tok.pos)
    if tok.field == "key":
        want = normalize_key(value)
        return lambda f: normalize_key(f.key) == want
    if tok.field == "modifier":
        if value != NONE and value not in MODIFIER_NAMES:
            raise _Error("modifier: takes shift, ctrl, alt or none", tok.pos)
        if value == NONE:
            return lambda f: not f.modifiers
        return lambda f: value in {modifier_name(m) for m in f.modifiers}
    if tok.field == "mod":
        return lambda f: value in f.mod.casefold()
    if tok.field == "source":
        return lambda f: value == f.source.casefold()
    if tok.field == "setin":
        return lambda f: value == f.set_in.casefold()
    return lambda f: value in f.action.casefold()


class _Parser:
    def __init__(self, tokens: list[_Token], end: int):
        self.tokens, self.end, self.i = tokens, end, 0

    def peek(self) -> _Token | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def take(self) -> _Token | None:
        tok = self.peek()
        self.i += 1
        return tok

    def parse(self) -> Predicate:
        pred = self.or_()
        tok = self.peek()
        if tok is not None:  # only a stray ")" can stop or_()
            raise _Error("Unmatched ')'", tok.pos)
        return pred

    def or_(self) -> Predicate:
        parts = [self.and_()]
        while (tok := self.peek()) is not None and tok.kind == "OR":
            self.take()
            parts.append(self.and_())
        return parts[0] if len(parts) == 1 else lambda f: any(p(f) for p in parts)

    def and_(self) -> Predicate:
        parts = [self.not_()]
        while (tok := self.peek()) is not None and tok.kind not in ("OR", ")"):
            if tok.kind == "AND":
                self.take()
            parts.append(self.not_())
        return parts[0] if len(parts) == 1 else lambda f: all(p(f) for p in parts)

    def not_(self) -> Predicate:
        tok = self.peek()
        if tok is not None and tok.kind == "NOT":
            self.take()
            inner = self.not_()
            return lambda f: not inner(f)
        return self.atom()

    def atom(self) -> Predicate:
        tok = self.take()
        if tok is None:
            raise _Error("Expected a search term at the end", self.end)
        if tok.kind == "(":
            inner = self.or_()
            close = self.take()
            if close is None or close.kind != ")":
                raise _Error("Missing ')' for this '('", tok.pos)
            return inner
        if tok.kind == "term":
            return _term(tok)
        what = "')'" if tok.kind == ")" else tok.kind
        raise _Error(f"Expected a search term before {what}", tok.pos)


def parse(text: str) -> Query:
    """Parse filter-box text; never raises."""
    try:
        tokens = _tokenize(text)
        if not tokens:
            return Query()
        return Query(predicate=_Parser(tokens, len(text)).parse())
    except _Error as e:
        return Query(error=e.error)
