"""Synthetic Skyrim PEX files for bounded typed decoding tests."""

import struct
import unittest
from unittest.mock import patch

from keybind_manager.parsers.pex import PexError, parse_pex


def be(fmt, *values):
    return struct.pack(">" + fmt, *values)


def string(value):
    value = value.encode("utf-8")
    return be("H", len(value)) + value


class PexFixture:
    """Build a small big-endian Skyrim 3.2 script from explicit bytecode."""

    def __init__(self):
        self.strings = []

    def ref(self, value):
        if value not in self.strings:
            self.strings.append(value)
        return be("H", self.strings.index(value))

    def ident(self, value):
        return b"\x01" + self.ref(value)

    def text(self, value):
        return b"\x02" + self.ref(value)

    def integer(self, value):
        return b"\x03" + be("i", value)

    def boolean(self, value):
        return b"\x05" + bytes([int(value)])

    def call(self, op, operands, arguments):
        return bytes([op]) + b"".join(operands) + self.integer(len(arguments)) + b"".join(arguments)

    def function(self, name, instructions, *, params=(), locals_=(), flags=0, return_type="None"):
        body = self.ref(return_type) + self.ref("") + be("IB", 0, flags)
        for entries in (params, locals_):
            body += be("H", len(entries))
            body += b"".join(self.ref(name) + self.ref(kind) for name, kind in entries)
        body += be("H", len(instructions)) + b"".join(instructions)
        return self.ref(name) + body

    def field(self, name, kind, value):
        return self.ref(name) + self.ref(kind) + be("I", 0) + value

    def property(self, name, kind, member):
        return self.ref(name) + self.ref(kind) + self.ref("") + be("IB", 0, 7) + self.ref(member)

    def object(self, states, *, name="Sample", parent="SKI_ConfigBase", fields=(), properties=()):
        body = self.ref(parent) + self.ref("") + be("I", 0) + self.ref("")
        body += be("H", len(fields)) + b"".join(fields)
        body += be("H", len(properties)) + b"".join(properties)
        body += be("H", len(states))
        for state, functions in states:
            body += self.ref(state) + be("H", len(functions)) + b"".join(functions)
        return self.ref(name) + be("I", len(body) + 4) + body

    def file(self, objects, *, debug=False):
        debug_bytes = b"\x00"
        if debug:
            debug_bytes = b"\x01" + be("QH", 0, 1)
            debug_bytes += self.ref("Sample") + self.ref("") + self.ref("OnPageReset")
            debug_bytes += be("BHH", 0, 1, 12)
        header = bytes.fromhex("FA57C0DE03020001") + be("Q", 0)
        header += string("Sample.psc") + string("") + string("")
        table = be("H", len(self.strings)) + b"".join(string(s) for s in self.strings)
        return header + table + debug_bytes + be("HH", 0, len(objects)) + b"".join(objects)


def sample_file():
    fixture = PexFixture()
    field = fixture.field("::SomeKey_var", "Int", fixture.integer(-1))
    prop = fixture.property("SomeKey", "Int", "::SomeKey_var")
    call = fixture.call(
        23,
        (fixture.ident("AddKeyMapOption"), fixture.ident("self"), fixture.ident("::temp0")),
        (fixture.text("Toggle"), fixture.ident("::SomeKey_var"), fixture.integer(0)),
    )
    function = fixture.function(
        "OnPageReset",
        (call, b"\x1a\x00"),
        params=(("page", "String"),),
        locals_=(("::temp0", "Int"),),
    )
    return fixture.file(
        [fixture.object([("", [function])], fields=[field], properties=[prop])], debug=True
    )


class TestPex(unittest.TestCase):
    def test_typed_fields_properties_states_and_calls(self):
        script = parse_pex(sample_file())
        self.assertEqual(script.version, (3, 2, 1))
        (obj,) = script.objects
        self.assertEqual((obj.name, obj.parent), ("Sample", "SKI_ConfigBase"))
        self.assertEqual(obj.fields[0].default.value, -1)
        self.assertEqual(obj.properties[0].auto_member, "::SomeKey_var")
        (func,) = obj.functions
        self.assertEqual((func.name, func.state), ("OnPageReset", ""))
        self.assertEqual(func.parameters[0].type, "String")
        self.assertEqual(func.locals[0].name, "::temp0")
        call = func.instructions[0]
        self.assertEqual(call.opcode, "CALLMETHOD")
        self.assertEqual(call.operands[0].value, "AddKeyMapOption")
        self.assertEqual([value.kind for value in call.arguments], ["string", "identifier", "int"])
        self.assertEqual([value.value for value in call.arguments], ["Toggle", "::SomeKey_var", 0])
        self.assertGreater(call.offset, 16)

    def test_static_and_parent_vararg_layout(self):
        f = PexFixture()
        code = [
            f.call(24, [f.ident("RegisterForKey"), f.ident("dst")], [f.integer(32)]),
            f.call(
                25, [f.ident("Input"), f.ident("IsKeyPressed"), f.ident("dst")], [f.integer(32)]
            ),
        ]
        obj = parse_pex(f.file([f.object([("Other", [f.function("Run", code)])])])).objects[0]
        self.assertEqual(
            [i.opcode for i in obj.functions[0].instructions], ["CALLPARENT", "CALLSTATIC"]
        )
        self.assertEqual(obj.functions[0].instructions[1].arguments[0].value, 32)

    def test_wrong_header_object_size_truncated_and_trailing_data(self):
        data = sample_file()
        for invalid in (
            b"BAD!" + data[4:],
            data[:5] + b"\x03" + data[6:],
            data[:-1],
            data + b"\x00",
        ):
            with self.subTest(length=len(invalid)), self.assertRaises(PexError):
                parse_pex(invalid)
        f = PexFixture()
        obj = f.object([])
        bad_size = obj[:2] + be("I", 2) + obj[6:]
        with self.assertRaises(PexError):
            parse_pex(f.file([bad_size]))

    def test_unsupported_opcode_and_invalid_string_index(self):
        for code in (b"\xff", b"\x1a\x01\xff\xff"):
            f = PexFixture()
            data = f.file([f.object([("", [f.function("Bad", [code])])])])
            with self.assertRaises(PexError):
                parse_pex(data)

    def test_negative_or_noninteger_argument_count(self):
        for invalid in (b"\x03" + be("i", -1), b"\x00"):
            f = PexFixture()
            code = b"\x18" + f.ident("RegisterForKey") + f.ident("dst") + invalid
            data = f.file([f.object([("", [f.function("Bad", [code])])])])
            with self.assertRaises(PexError):
                parse_pex(data)

    def test_instruction_and_file_budgets(self):
        with patch("keybind_manager.parsers.pex.MAX_INSTRUCTIONS", 1):
            with self.assertRaises(PexError):
                parse_pex(sample_file())
        with patch("keybind_manager.parsers.pex.MAX_PEX_BYTES", 12):
            with self.assertRaises(PexError):
                parse_pex(sample_file())
