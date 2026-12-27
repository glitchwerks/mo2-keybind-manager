"""SKSE block boundaries independent of any particular plugin's schema."""

import unittest
from pathlib import Path
from struct import pack

from keybind_manager.parsers.skse_cosave import iter_records

from .helpers import TempTree


def header(plugins):
    return pack("<4s4I", b"SKSE", 1, 0x02000140, 0x01050610, plugins)


def block(uid, count, data):
    return pack("<4sII", uid, count, len(data)) + data


class TestSkseCosave(unittest.TestCase):
    def read(self, data):
        with TempTree({"Hero.skse": data}) as root:
            return list(iter_records(Path(root, "Hero.skse"), b"DEMO", count=2, label="Demo"))

    def test_only_requested_plugin_and_no_assumptions_about_tags_or_versions(self):
        payload = block(b"KEYS", 4, b"aa") + block(b"KEYS", 7, b"b")
        data = (
            header(3)
            + block(b"SKHE", 1, b"DEMO")
            + block(b"DEMO", 2, payload)
            + block(b"NEXT", 1, b"ignored")
        )
        self.assertEqual(self.read(data), [(b"KEYS", 4, b"aa"), (b"KEYS", 7, b"b")])

    def test_absent_plugin_has_no_records(self):
        self.assertEqual(self.read(header(1) + block(b"SKHE", 1, b"DEMO")), [])

    def test_duplicate_plugins_and_invalid_record_counts_are_rejected(self):
        payload = block(b"DATA", 1, b"x") * 2
        for data in (
            header(2) + block(b"DEMO", 2, payload) * 2,
            header(1) + block(b"DEMO", 0xFFFFFFFF, payload),
            header(4097),
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.read(data)

    def test_checks_full_container_and_each_selected_record_boundary(self):
        payload = block(b"DATA", 1, b"x") * 2
        for data in (
            header(1) + block(b"DEMO", 2, payload + b"x"),
            header(2) + block(b"DEMO", 2, payload[:-1]) + block(b"NEXT", 0, b""),
            header(2) + block(b"DEMO", 2, payload) + block(b"NEXT", 0, b"")[:-1],
            header(1) + block(b"DEMO", 2, payload) + b"x",
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.read(data)
