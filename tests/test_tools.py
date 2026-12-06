import json
import os
import sys
import tempfile
import unittest
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))

import build_vanilla_table  # noqa: E402
import package_plugin  # noqa: E402

from keybind_manager.parsers.controlmap import ControlMapParser  # noqa: E402
from keybind_manager.vfs import DirVfs  # noqa: E402

from .helpers import TempTree  # noqa: E402


class TestPackage(unittest.TestCase):
    def test_version_read_from_plugin_tools(self):
        self.assertRegex(package_plugin.plugin_version(), r"^\d+\.\d+\.\d+$")

    def test_zip_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = package_plugin.build_zip(dist_dir=tmp)
            self.assertTrue(os.path.basename(zip_path).startswith("keybind-manager-"))
            with zipfile.ZipFile(zip_path) as zf:
                names = zf.namelist()
        self.assertTrue(all(n.startswith("keybind_manager/") for n in names))
        for required in ("__init__.py", "plugin_tools.py", "parsers/controlmap.py",
                         "rules/frameworks.json", "opener.py", "LICENSE"):
            self.assertIn(f"keybind_manager/{required}", names)
        self.assertFalse(any("__pycache__" in n or n.endswith(".pyc") for n in names))


class TestVanillaTable(unittest.TestCase):
    def test_round_trip_through_parser(self):
        text = "// Main Gameplay\nJournal\t0x24\t0xff\t0x0020\t1\t0\t1\t0x8\n\n" \
               "// Menu Mode\nAccept\t0x1c,0x12\t0x0\t0x1000\t0\t0\t0\t0x8\n"
        rows = build_vanilla_table.build_rows(text)
        self.assertEqual(rows, [["Gameplay", "Journal", "0x24", "0xff", "0x0020"],
                                ["Menu Mode", "Accept", "0x1c,0x12", "0x0", "0x1000"]])
        with TempTree({"t.json": json.dumps({"rows": rows}), "mods/A/x": ""}) as root:
            r = ControlMapParser(os.path.join(root, "t.json")).parse(DirVfs(root))
        self.assertEqual(len(r.binds), 6)

    def test_consensus_of_several_copies(self):
        base = "// Main Gameplay\nJournal\t0x24\t0xff\t0x0020\t1\t0\t1\n" \
               "Sprint\t0x38\t0xff\t0x0100\t1\t0\t1\n"
        remapped = base.replace("0x38", "0x2a")
        added = base + "Dodge\t0x2f\t0xff\t0xff\t1\t0\t1\n"
        rows = build_vanilla_table.build_rows(remapped, base, added)
        self.assertEqual(rows, [["Gameplay", "Journal", "0x24", "0xff", "0x0020"],
                                ["Gameplay", "Sprint", "0x38", "0xff", "0x0100"]])


if __name__ == "__main__":
    unittest.main()
