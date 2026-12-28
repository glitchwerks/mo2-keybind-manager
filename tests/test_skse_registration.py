"""Synthetic records for SKSE's shared registration tables."""

import unittest
from pathlib import Path
from struct import pack
from unittest.mock import patch

from keybind_manager.parsers.skse_registration import Registration, read_registrations

from .helpers import TempTree
from .test_skse_cosave import block, header


def record(tag, payload=b"", version=1):
    return block(tag[::-1], version, payload)


def name(value):
    return pack("<H", len(value)) + value


FULL = 0x0000FFFF02001234
LIGHT = 0x00000001FEABC123
DYNAMIC = 0x0000FFFFFF001234
TABLE = record(
    b"PLGN",
    pack("<HB", 2, 2) + name(b"Full.esp") + pack("<BH", 0xFE, 0xABC) + name(b"Light.esl"),
    0,
)
KEY = record(b"REGS", pack("<IIQQ", 45, 2, FULL, LIGHT))
SENTINEL = record(b"REGS", pack("<IIQ", 0xFFFFFFFF, 1, DYNAMIC))
CONTROL = record(b"REGS", name(b"Jump") + pack("<IQ", 1, FULL))
KEY_START = record(b"KEYR")
CONTROL_START = record(b"CTLR")
END = record(b"REGE")


class TestSkseRegistration(unittest.TestCase):
    def read(self, *records):
        container = header(1) + block(bytes(4), len(records), b"".join(records))
        with TempTree({"Hero.skse": container}) as root:
            return read_registrations(Path(root, "Hero.skse"))

    def test_keys_and_controls_preserve_handles_and_plugin_hints(self):
        self.assertEqual(
            self.read(TABLE, KEY_START, KEY, SENTINEL, END, CONTROL_START, CONTROL, END),
            [
                Registration("key", 45, FULL, "Full.esp"),
                Registration("key", 45, LIGHT, "Light.esl"),
                Registration("key", 0xFFFFFFFF, DYNAMIC, None),
                Registration("control", "Jump", FULL, "Full.esp"),
            ],
        )

    def test_empty_complete_sections_and_unrelated_records(self):
        self.assertEqual(self.read(TABLE, KEY_START, END, record(b"MENR"), CONTROL_START, END), [])

    def test_empty_control_name_is_preserved_alongside_valid_controls(self):
        empty = record(b"REGS", name(b"") + pack("<IQ", 1, LIGHT))
        self.assertEqual(
            self.read(TABLE, KEY_START, END, CONTROL_START, empty, CONTROL, END),
            [
                Registration("control", "", LIGHT, "Light.esl"),
                Registration("control", "Jump", FULL, "Full.esp"),
            ],
        )

    def test_per_record_recipient_budget(self):
        with (
            patch(
                "keybind_manager.parsers.skse_registration.MAX_RECIPIENTS_PER_RECORD",
                1,
                create=True,
            ),
            self.assertRaisesRegex(ValueError, "recipient limit"),
        ):
            self.read(TABLE, KEY_START, KEY, END, CONTROL_START, END)

    def test_total_budget_includes_both_sections(self):
        with (
            patch("keybind_manager.parsers.skse_registration.MAX_REGISTRATIONS", 2, create=True),
            self.assertRaisesRegex(ValueError, "registration limit"),
        ):
            self.read(TABLE, KEY_START, KEY, END, CONTROL_START, CONTROL, END)

    def test_incomplete_duplicate_or_unsupported_records(self):
        for records in (
            (KEY_START, END, CONTROL_START, END),
            (TABLE, KEY_START, KEY, CONTROL_START, CONTROL, END),
            (TABLE, KEY_START, KEY, KEY, END, CONTROL_START, END),
            (TABLE, KEY_START, END, KEY_START, END, CONTROL_START, END),
            (TABLE, KEY_START, record(b"REGS", b"\x00"), END, CONTROL_START, END),
            (TABLE, KEY_START, record(b"REGS", pack("<II", 45, 2)), END, CONTROL_START, END),
            (
                TABLE,
                KEY_START,
                record(b"REGS", pack("<IIQQ", 45, 2, FULL, FULL)),
                END,
                CONTROL_START,
                END,
            ),
            (TABLE, KEY_START, END, CONTROL_START, record(b"REGS", b"\x00"), END),
            (TABLE, record(b"KEYR", version=2), END, CONTROL_START, END),
            (TABLE, KEY_START, END, CONTROL_START),
            (TABLE, TABLE, KEY_START, END, CONTROL_START, END),
            (record(b"PLGN", b"\x01", 0), KEY_START, END, CONTROL_START, END),
        ):
            with self.subTest(records=records), self.assertRaises(ValueError):
                self.read(*records)
