"""Bounded Skyrim 3.2 (game 1) PEX reader.

The binary layout and opcode arities were checked against the public format
reader in Champollion (Pex/FileReader.cpp and Pex/Instruction.cpp). This reader
retains typed operands and byte offsets for diagnostics; it does not execute
Papyrus or consume source filenames, build usernames or machine names.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

MAX_PEX_BYTES = 16 * 1024 * 1024
MAX_INSTRUCTIONS = 100_000
MAX_ITEMS = 1_000_000

# Skyrim's opcode range ends at ArrayRFindElement. Later Bethesda games
# extend the format and cannot be decoded using this table.
_OPCODES = (
    ("NOP", 0),
    ("IADD", 3),
    ("FADD", 3),
    ("ISUB", 3),
    ("FSUB", 3),
    ("IMUL", 3),
    ("FMUL", 3),
    ("IDIV", 3),
    ("FDIV", 3),
    ("IMOD", 3),
    ("NOT", 2),
    ("INEG", 2),
    ("FNEG", 2),
    ("ASSIGN", 2),
    ("CAST", 2),
    ("CMP_EQ", 3),
    ("CMP_LT", 3),
    ("CMP_LTE", 3),
    ("CMP_GT", 3),
    ("CMP_GTE", 3),
    ("JMP", 1),
    ("JMPT", 2),
    ("JMPF", 2),
    ("CALLMETHOD", 3),
    ("CALLPARENT", 2),
    ("CALLSTATIC", 3),
    ("RETURN", 1),
    ("STRCAT", 3),
    ("PROPGET", 3),
    ("PROPSET", 3),
    ("ARRAY_CREATE", 2),
    ("ARRAY_LENGTH", 2),
    ("ARRAY_GETELEMENT", 3),
    ("ARRAY_SETELEMENT", 3),
    ("ARRAY_FINDELEMENT", 4),
    ("ARRAY_RFINDELEMENT", 4),
)
_VARIABLE_ARG_OPCODES = frozenset({"CALLMETHOD", "CALLPARENT", "CALLSTATIC"})


class PexError(ValueError):
    """Unsupported or malformed PEX data."""


@dataclass(frozen=True, slots=True)
class Operand:
    kind: str
    value: str | int | float | bool | None


@dataclass(frozen=True, slots=True)
class Instruction:
    offset: int
    opcode: str
    operands: tuple[Operand, ...]
    arguments: tuple[Operand, ...] = ()


@dataclass(frozen=True, slots=True)
class TypedName:
    name: str
    type: str


@dataclass(frozen=True, slots=True)
class PexField:
    name: str
    type: str
    default: Operand


@dataclass(frozen=True, slots=True)
class PexProperty:
    name: str
    type: str
    flags: int
    auto_member: str | None


@dataclass(frozen=True, slots=True)
class PexFunction:
    name: str
    state: str
    return_type: str
    flags: int
    parameters: tuple[TypedName, ...]
    locals: tuple[TypedName, ...]
    instructions: tuple[Instruction, ...]
    accessor: str | None = None


@dataclass(frozen=True, slots=True)
class PexObject:
    name: str
    parent: str
    auto_state: str
    fields: tuple[PexField, ...]
    properties: tuple[PexProperty, ...]
    states: tuple[str, ...]
    functions: tuple[PexFunction, ...]


@dataclass(frozen=True, slots=True)
class PexScript:
    version: tuple[int, int, int]
    objects: tuple[PexObject, ...]


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = memoryview(data)
        self.pos = 0
        self.end = len(data)
        self.strings: tuple[str, ...] = ()
        self.items = 0
        self.instructions = 0

    def take(self, size: int) -> memoryview:
        if size < 0 or size > self.end - self.pos:
            raise PexError("truncated PEX data")
        start = self.pos
        self.pos += size
        return self.data[start : self.pos]

    def number(self, fmt: str):
        return struct.unpack(">" + fmt, self.take(struct.calcsize(">" + fmt)))[0]

    def count(self, minimum_size: int) -> int:
        count = self.number("H")
        self.budget(count, minimum_size)
        return count

    def budget(self, count: int, minimum_size: int) -> None:
        if count < 0 or count > (self.end - self.pos) // minimum_size:
            raise PexError("PEX count exceeds remaining data")
        self.items += count
        if self.items > MAX_ITEMS:
            raise PexError("PEX item budget exceeded")

    def text(self) -> str:
        try:
            return self.take(self.number("H")).tobytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PexError("unsupported PEX string encoding") from exc

    def reference(self) -> str:
        index = self.number("H")
        if index >= len(self.strings):
            raise PexError("invalid PEX string index")
        return self.strings[index]

    def operand(self) -> Operand:
        kind = self.number("B")
        if kind == 0:
            return Operand("none", None)
        if kind == 1:
            return Operand("identifier", self.reference())
        if kind == 2:
            return Operand("string", self.reference())
        if kind == 3:
            return Operand("int", self.number("i"))
        if kind == 4:
            return Operand("float", self.number("f"))
        if kind == 5:
            value = self.number("B")
            if value not in (0, 1):
                raise PexError("invalid PEX boolean")
            return Operand("bool", bool(value))
        raise PexError("unsupported PEX operand type")

    def skip_debug(self) -> None:
        flag = self.number("B")
        if flag not in (0, 1):
            raise PexError("invalid PEX debug flag")
        if flag == 0:
            return
        self.take(8)
        for _ in range(self.count(9)):
            for _ in range(3):
                self.reference()
            if self.number("B") not in (0, 1, 2):
                raise PexError("unsupported PEX debug function type")
            self.take(2 * self.count(2))

    def typed_names(self) -> tuple[TypedName, ...]:
        return tuple(TypedName(self.reference(), self.reference()) for _ in range(self.count(4)))

    def instruction(self) -> Instruction:
        offset = self.pos
        code = self.number("B")
        if code >= len(_OPCODES):
            raise PexError("unsupported Skyrim PEX opcode")
        name, arity = _OPCODES[code]
        self.budget(arity, 1)
        operands = tuple(self.operand() for _ in range(arity))
        arguments = ()
        if name in _VARIABLE_ARG_OPCODES:
            count = self.operand()
            if count.kind != "int" or not isinstance(count.value, int):
                raise PexError("invalid PEX argument count")
            self.budget(count.value, 1)
            arguments = tuple(self.operand() for _ in range(count.value))
        return Instruction(offset, name, operands, arguments)

    def function(self, name: str, state: str, accessor: str | None = None) -> PexFunction:
        return_type = self.reference()
        self.reference()  # docstring
        self.take(4)  # user flags
        flags = self.number("B")
        parameters = self.typed_names()
        locals_ = self.typed_names()
        count = self.count(1)
        self.instructions += count
        if self.instructions > MAX_INSTRUCTIONS:
            raise PexError("PEX instruction budget exceeded")
        instructions = tuple(self.instruction() for _ in range(count))
        return PexFunction(
            name, state, return_type, flags, parameters, locals_, instructions, accessor
        )

    def field(self) -> PexField:
        name = self.reference()
        type_ = self.reference()
        self.take(4)  # user flags
        return PexField(name, type_, self.operand())

    def property(self) -> tuple[PexProperty, list[PexFunction]]:
        name = self.reference()
        type_ = self.reference()
        self.reference()  # docstring
        self.take(4)  # user flags
        flags = self.number("B")
        if flags & ~7:
            raise PexError("unsupported PEX property flags")
        member = None
        functions = []
        if flags & 4:
            member = self.reference()
        else:
            if flags & 1:
                functions.append(self.function(name, "", "get"))
            if flags & 2:
                functions.append(self.function(name, "", "set"))
        return PexProperty(name, type_, flags, member), functions

    def object(self) -> PexObject:
        name = self.reference()
        size = self.number("I")  # includes the size field, excludes name
        parent_end = self.end
        if size < 4 or size - 4 > parent_end - self.pos:
            raise PexError("invalid PEX object size")
        self.end = self.pos + size - 4
        parent = self.reference()
        self.reference()  # docstring
        self.take(4)  # user flags
        auto_state = self.reference()
        fields = tuple(self.field() for _ in range(self.count(9)))
        properties = []
        functions = []
        for _ in range(self.count(11)):
            prop, accessors = self.property()
            properties.append(prop)
            functions.extend(accessors)
        states = []
        for _ in range(self.count(4)):
            state = self.reference()
            states.append(state)
            for _ in range(self.count(17)):
                functions.append(self.function(self.reference(), state))
        if self.pos != self.end:
            raise PexError("PEX object length mismatch")
        self.end = parent_end
        return PexObject(
            name, parent, auto_state, fields, tuple(properties), tuple(states), tuple(functions)
        )


def parse_pex(data: bytes) -> PexScript:
    """Decode a complete supported PEX, rejecting malformed and unknown encodings."""
    if len(data) > MAX_PEX_BYTES:
        raise PexError("PEX file exceeds size limit")
    reader = _Reader(data)
    if reader.take(4) != bytes.fromhex("FA57C0DE"):
        raise PexError("unsupported PEX signature or endianness")
    version = (reader.number("B"), reader.number("B"), reader.number("H"))
    if version != (3, 2, 1):
        raise PexError("unsupported Skyrim PEX version")
    reader.take(8)  # compilation time
    for _ in range(3):  # build metadata is deliberately discarded
        reader.take(reader.number("H"))
    reader.strings = tuple(reader.text() for _ in range(reader.count(2)))
    reader.skip_debug()
    for _ in range(reader.count(3)):
        reader.reference()
        reader.take(1)
    objects = tuple(reader.object() for _ in range(reader.count(6)))
    if reader.pos != reader.end:
        raise PexError("trailing PEX data")
    return PexScript(version, objects)
