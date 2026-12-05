"""Line-tracking readers for INI and JSON.

``configparser`` and ``json`` drop positions, but every bind needs the line
(and column) its value sits on so the UI can open the file there. These two
small readers keep positions and are tolerant of what real mod files contain.
"""
from __future__ import annotations

import json
from dataclasses import dataclass


def strip_bom(text: str) -> str:
    return text[1:] if text.startswith("\ufeff") else text


# --- INI -----------------------------------------------------------------------

@dataclass(frozen=True)
class IniEntry:
    section: str      # as written
    key: str          # as written
    value: str        # stripped, inline comment removed
    line: int         # 1-based
    column: int       # 1-based column where the value starts


def scan_ini(text: str) -> list[IniEntry]:
    """Every ``key=value`` line in order, with its section and position.

    ``;`` and ``#`` start comments (whole-line, or inline after whitespace).
    Duplicate keys are all returned; use :func:`ini_lookup` for the
    last-value-wins view Skyrim uses.
    """
    entries = []
    section = ""
    for lineno, raw in enumerate(strip_bom(text).splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped[0] in ";#":
            continue
        if stripped.startswith("[") and "]" in stripped:
            section = stripped[1:stripped.index("]")].strip()
            continue
        if "=" not in raw:
            continue
        eq = raw.index("=")
        key = raw[:eq].strip()
        rest = raw[eq + 1:]
        value = rest
        for marker in (" ;", "\t;", " #", "\t#"):
            cut = value.find(marker)
            if cut != -1:
                value = value[:cut]
        lead = len(rest) - len(rest.lstrip())
        entries.append(IniEntry(section, key, value.strip(), lineno, eq + 2 + lead))
    return entries


def ini_lookup(entries: list[IniEntry]) -> dict[tuple[str, str], IniEntry]:
    """(section, key) casefolded -> last entry, as Skyrim reads INIs."""
    return {(e.section.casefold(), e.key.casefold()): e for e in entries}


# --- JSON ------------------------------------------------------------------------

class JsonError(ValueError):
    pass


@dataclass(frozen=True)
class Pos:
    line: int
    column: int


class _JsonReader:
    """Recursive-descent JSON reader that records each value's position.

    Accepts ``//`` and ``/* */`` comments and trailing commas, which some mod
    configs contain and MCM Helper's parser tolerates.
    """

    def __init__(self, text: str):
        self.s = strip_bom(text)
        self.i = 0
        self.positions: dict[tuple, Pos] = {}
        self.key_positions: dict[tuple, Pos] = {}
        # line starts for offset -> (line, column)
        self._starts = [0]
        for idx, ch in enumerate(self.s):
            if ch == "\n":
                self._starts.append(idx + 1)

    def pos(self, offset: int) -> Pos:
        lo, hi = 0, len(self._starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self._starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return Pos(lo + 1, offset - self._starts[lo] + 1)

    def error(self, msg: str) -> JsonError:
        p = self.pos(self.i)
        return JsonError(f"{msg} at line {p.line} column {p.column}")

    def skip(self):
        s, n = self.s, len(self.s)
        while self.i < n:
            ch = s[self.i]
            if ch in " \t\r\n":
                self.i += 1
            elif s.startswith("//", self.i):
                end = s.find("\n", self.i)
                self.i = n if end == -1 else end + 1
            elif s.startswith("/*", self.i):
                end = s.find("*/", self.i + 2)
                if end == -1:
                    raise self.error("unterminated comment")
                self.i = end + 2
            else:
                break

    def peek(self) -> str:
        self.skip()
        return self.s[self.i] if self.i < len(self.s) else ""

    def expect(self, ch: str):
        if self.peek() != ch:
            raise self.error(f"expected {ch!r}")
        self.i += 1

    def value(self, path: tuple):
        ch = self.peek()
        self.positions[path] = self.pos(self.i)
        if ch == "{":
            return self.obj(path)
        if ch == "[":
            return self.arr(path)
        if ch == '"':
            return self.string()
        return self.literal()

    def obj(self, path):
        self.expect("{")
        out = {}
        while True:
            if self.peek() == "}":
                self.i += 1
                return out
            key_pos = self.pos(self.i)
            if self.peek() != '"':
                raise self.error("expected object key")
            key = self.string()
            self.key_positions[path + (key,)] = key_pos
            self.expect(":")
            out[key] = self.value(path + (key,))
            if self.peek() == ",":
                self.i += 1
            elif self.peek() != "}":
                raise self.error("expected ',' or '}'")

    def arr(self, path):
        self.expect("[")
        out = []
        while True:
            if self.peek() == "]":
                self.i += 1
                return out
            out.append(self.value(path + (len(out),)))
            if self.peek() == ",":
                self.i += 1
            elif self.peek() != "]":
                raise self.error("expected ',' or ']'")

    def string(self) -> str:
        start = self.i
        self.i += 1
        s, n = self.s, len(self.s)
        while self.i < n:
            ch = s[self.i]
            if ch == "\\":
                self.i += 2
            elif ch == '"':
                self.i += 1
                try:
                    return json.loads(s[start:self.i])
                except ValueError as exc:
                    raise self.error(f"bad string ({exc})") from None
            else:
                self.i += 1
        raise self.error("unterminated string")

    def literal(self):
        start = self.i
        s, n = self.s, len(self.s)
        while self.i < n and s[self.i] not in ",]} \t\r\n/":
            self.i += 1
        word = s[start:self.i]
        if word == "true":
            return True
        if word == "false":
            return False
        if word == "null":
            return None
        try:
            return int(word)
        except ValueError:
            pass
        try:
            return float(word)
        except ValueError:
            raise self.error(f"unexpected {word!r}" if word else "unexpected end") from None


@dataclass
class JsonDoc:
    data: object
    positions: dict[tuple, Pos]      # path -> where the value starts
    key_positions: dict[tuple, Pos]  # path -> where the "key" starts


def load_json(text: str) -> JsonDoc:
    """Parse JSON (comments and trailing commas allowed) keeping positions.

    Paths are tuples of keys and list indexes, e.g. ``("keybinds", 2, "keycode")``.
    """
    reader = _JsonReader(text)
    data = reader.value(())
    if reader.peek():
        raise reader.error("trailing data")
    return JsonDoc(data, reader.positions, reader.key_positions)


def find_json_key_line(text: str, path: tuple) -> int | None:
    """Line of the object key at ``path`` (1-based), or None."""
    try:
        pos = load_json(text).key_positions.get(tuple(path))
    except JsonError:
        return None
    return pos.line if pos else None
