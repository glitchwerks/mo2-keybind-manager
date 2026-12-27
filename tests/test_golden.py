"""Golden scan: the approved mockup's 19 sample binds, end to end.

tests/fixtures/golden is a synthetic modlist that reproduces the main-dialog
mockup's rows and pill counts with every reader: MCM hotkeys and keymaps, a
loose controlmap.txt (with a ``!0,Activate`` reference) and SKSE plugin INI
and JSON files. Where the mockup invented an SKSE format, a real plugin with
the same chord stands in (Open Animation Replacer for LShift + G, SSE Display
Tweaks for the second LAlt + M, Dual Wield Parrying for the unpaired RCtrl,
SmoothCam's own JSON for its two rows).

The whole ScanResult must match golden_scan.json. After an intended change,
regenerate it and review the diff:

    UPDATE_GOLDEN=1 python -m unittest tests.test_golden
"""

import json
import os
import unittest

from keybind_manager.scanner import Summary, scan, summary, to_json
from keybind_manager.vfs import DirVfs

from .helpers import FIXTURES

GOLDEN_DIR = os.path.join(FIXTURES, "golden")
GOLDEN_JSON = os.path.join(FIXTURES, "golden_scan.json")


class TestPathFreeExport(unittest.TestCase):
    def test_read_failures_export_no_physical_path(self):
        from unittest import mock

        from keybind_manager.parsers import PARSERS, mcm_hotkeys

        class Broken:
            name = "Broken"

            def parse(self, vfs):
                raise FileNotFoundError(2, "No such file or directory", GOLDEN_DIR + "/x.ini")

        def read(path):
            raise PermissionError(13, "Permission denied", path)

        with mock.patch.object(mcm_hotkeys, "read_text", read):
            data = to_json(scan(DirVfs(GOLDEN_DIR), PARSERS + [Broken()]))
        text = "\n".join(data["warnings"])
        self.assertIn("Permission denied", text)
        self.assertIn("Broken: failed (FileNotFoundError: No such file or directory)", text)
        self.assertNotIn(GOLDEN_DIR, text)


class TestGoldenScan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = scan(DirVfs(GOLDEN_DIR))
        cls.data = to_json(cls.result)
        if os.environ.get("UPDATE_GOLDEN"):
            with open(GOLDEN_JSON, "w", encoding="utf-8", newline="\n") as f:
                json.dump(cls.data, f, indent=1, ensure_ascii=False)
                f.write("\n")

    def test_pill_counts_match_mockup(self):
        self.assertEqual(
            summary(self.result),
            Summary(
                binds=19,
                conflicts=4,
                conflict_binds=9,
                overlaps=1,
                sources=12,
                modifier_warnings=1,
                unbound=1,
                unpaired=1,
            ),
        )

    def test_matches_golden_json(self):
        with open(GOLDEN_JSON, encoding="utf-8") as f:
            expected = json.load(f)
        self.assertEqual(self.data, expected)

    def test_no_warnings(self):
        self.assertEqual(self.result.warnings, [])


if __name__ == "__main__":
    unittest.main()
