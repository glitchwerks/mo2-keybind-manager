"""Complete SKSE co-save record inventories and their diagnostic summaries."""

import contextlib
import io
import json
import unittest
from pathlib import Path
from struct import pack
from unittest.mock import patch

from keybind_manager.parsers import skse_cosave

from .helpers import TempTree
from .test_hotkey_handlers import keys
from .test_skse_cosave import block, header
from .test_skse_registration import CONTROL, CONTROL_START, END, KEY, KEY_START, SENTINEL, TABLE


class TestCosaveInventory(unittest.TestCase):
    def read(self, data: bytes) -> tuple:
        with TempTree({"Hero.skse": data}) as root:
            return skse_cosave.inventory_records(Path(root, "Hero.skse"))

    def test_every_record_retains_raw_identifiers_and_absolute_payload_offsets(self):
        # Header 20, block header 12, record header 12: first payload at 44.
        data = (
            header(3)
            + block(b"ONE!", 2, block(b"RECD", 4, b"abc") + block(b"RECD", 9, b""))
            + block(b"EMPT", 0, b"")
            + block(b"\x01\x02\x03\x04", 1, block(b"\xff\x00\xfe\x01", 42, b"x"))
        )
        self.assertEqual(
            self.read(data),
            (
                skse_cosave.RecordInfo(b"ONE!", b"RECD", 4, 44, 3),
                skse_cosave.RecordInfo(b"ONE!", b"RECD", 9, 59, 0),
                skse_cosave.RecordInfo(b"\x01\x02\x03\x04", b"\xff\x00\xfe\x01", 42, 95, 1),
            ),
        )

    def test_no_records_in_empty_or_zero_record_containers(self):
        self.assertEqual(self.read(header(0)), ())
        self.assertEqual(self.read(header(1) + block(b"ZERO", 0, b"")), ())

    def test_rejects_duplicate_uid_even_for_empty_block(self):
        for data in (
            header(2) + block(b"DUPL", 0, b"") * 2,
            header(2) + block(b"DUPL", 0, b"") + block(b"DUPL", 1, block(b"KEYS", 1, b"x")),
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.read(data)

    def test_rejects_malformed_blocks_including_unrecognized_plugins(self):
        good = block(b"GOOD", 1, block(b"RECD", 1, b"x"))
        bad = (
            block(b"FAIL", 2, block(b"KEYS", 1, b"x")),
            block(b"FAIL", 1, block(b"KEYS", 1, b"x")[:-1]),
            block(b"FAIL", 1, block(b"KEYS", 1, b"x") + b"trailing"),
            block(b"FAIL", 0, b"trailing"),
            block(b"FAIL", 1, b"\x00" * 11),
            block(b"FAIL", 0, b"")[:-1],
            pack("<4sII", b"FAIL", 1, 0xFFFFFFFF),
        )
        for tail in bad:
            with self.subTest(tail=tail), self.assertRaises(ValueError):
                self.read(header(2) + good + tail)

    def test_rejects_invalid_header_truncation_and_trailing_bytes(self):
        for data in (
            header(4097),
            header(0)[:-1],
            b"NOPE" + header(0)[4:],
            b"SKSE" + pack("<4I", 2, 0, 0, 0),
            header(1),
            header(0) + b"trailing",
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.read(data)

    def test_file_size_budget_is_checked_before_inventory(self):
        with patch.object(skse_cosave, "LIMIT", 20):
            self.assertEqual(self.read(header(0)), ())
            with self.assertRaisesRegex(ValueError, "exceeds"):
                self.read(header(0) + b"x")

    def test_aggregate_record_budget_spans_blocks(self):
        first = block(b"ONE!", 2, block(b"RECD", 1, b"") * 2)
        second = block(b"TWO!", 1, block(b"RECD", 1, b""))
        with patch("keybind_manager.parsers.skse_cosave.MAX_INVENTORY_RECORDS", 2, create=True):
            self.assertEqual(len(self.read(header(1) + first)), 2)
            with self.assertRaisesRegex(ValueError, "record limit"):
                self.read(header(2) + first + second)

    def test_inventory_strictness_does_not_change_existing_selected_reader_contract(self):
        valid = block(b"DEMO", 1, block(b"KEYS", 1, b"a"))
        data = header(2) + valid + block(b"FAIL", 3, b"malformed")
        with TempTree({"Hero.skse": data}) as root:
            path = Path(root, "Hero.skse")
            self.assertEqual(
                list(skse_cosave.iter_records(path, b"DEMO", count=1, label="Demo")),
                [(b"KEYS", 1, b"a")],
            )
            with self.assertRaises(ValueError):
                skse_cosave.inventory_records(path)


class TestCosaveCatalog(unittest.TestCase):
    def test_known_schemas_are_decoded_without_exporting_payloads_or_identities(self):
        from tools.probe_cosave_records import catalog

        records = TABLE + KEY_START + KEY + SENTINEL + END + CONTROL_START + CONTROL + END
        ehs = (
            block(b"SREV", 1, pack("<I", 2))
            + block(b"KHBK", 1, keys((1, 0, 45, 2)))
            + block(b"PMAV", 1, keys())
        )
        unknown = block(b"NGLP", 0, b"Full.esp/private/KEY45")
        data = (
            header(3)
            + block(bytes(4), 8, records)
            + block(b"SKHE", 3, ehs)
            + block(b"JUNK", 1, unknown)
        )
        with TempTree({"PrivateName.skse": data}) as root:
            report = catalog(Path(root, "PrivateName.skse"))
        self.assertEqual(report["record_count"], 12)
        self.assertEqual(report["core_registrations"]["status"], "verified")
        self.assertEqual(report["core_registrations"]["key_subscriptions"], 3)
        self.assertEqual(report["core_registrations"]["valid_key_subscriptions"], 2)
        self.assertEqual(report["core_registrations"]["control_subscriptions"], 1)
        self.assertEqual(report["core_registrations"]["distinct_recipients"], 3)
        self.assertEqual(report["core_registrations"]["unresolved_subscriptions"], 1)
        self.assertEqual(report["ehs_assignments"], {"status": "verified", "count": 1})
        group = next(item for item in report["groups"] if item["uid_hex"] == "4A554E4B")
        self.assertEqual(group["schema"], "unknown")
        self.assertEqual(group["count"], 1)
        self.assertEqual(report["unknown_record_count"], 1)
        encoded = json.dumps(report)
        for private in ("PrivateName", "Full.esp", "Light.esl", "KEY45", "private/"):
            self.assertNotIn(private, encoded)

    def test_unknown_or_invalid_schema_keeps_metadata_without_claiming_keys(self):
        from tools.probe_cosave_records import catalog

        data = header(1) + block(bytes(4), 1, TABLE)
        with TempTree({"Hero.skse": data}) as root:
            report = catalog(Path(root, "Hero.skse"))
        self.assertEqual(report["core_registrations"]["status"], "invalid")
        self.assertNotIn("key_subscriptions", report["core_registrations"])
        self.assertEqual(report["ehs_assignments"], {"status": "absent"})
        self.assertEqual(report["groups"][0]["schema"], "unknown")
        self.assertEqual(report["unknown_record_count"], 1)

    def test_cli_report_contains_sanitized_metadata_and_protects_input(self):
        from tools.probe_cosave_records import main

        data = header(1) + block(b"DEMO", 1, block(b"KEYS", 1, b"x"))
        with TempTree({"Hero.skse": data}) as root:
            path = Path(root, "Hero.skse")
            output = Path(root, "report.json")
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                main([str(path), "--output", str(output)])
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(report["record_count"], 1)
            self.assertEqual(report["groups"][0]["schema"], "unknown")
            self.assertNotIn("Hero", stdout.getvalue())
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main([str(path), "--output", str(path)])
            self.assertEqual(path.read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
