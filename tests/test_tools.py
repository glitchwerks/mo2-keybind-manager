import json
import os
import re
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
    def test_plugin_version_matches_latest_changelog_release(self):
        with open(os.path.join(REPO_ROOT, "CHANGELOG.md"), encoding="utf-8") as changelog:
            latest = re.search(r"^## \[(\d+\.\d+\.\d+)\] - ", changelog.read(), re.MULTILINE)
        self.assertIsNotNone(latest)
        self.assertEqual(package_plugin.plugin_version(), latest.group(1))

    def test_readme_links_to_current_changelog_section(self):
        version = package_plugin.plugin_version()
        with open(os.path.join(REPO_ROOT, "CHANGELOG.md"), encoding="utf-8") as changelog:
            heading = re.escape(f"## [{version}] - ")
            release = re.search(
                "^" + heading + r"(\d{4}-\d{2}-\d{2})$", changelog.read(), re.MULTILINE
            )
        self.assertIsNotNone(release)
        anchor = version.replace(".", "") + "---" + release.group(1)
        with open(os.path.join(REPO_ROOT, "README.md"), encoding="utf-8") as readme:
            self.assertIn(f"[Version {version}](CHANGELOG.md#{anchor})", readme.read())

    def test_install_guides_name_the_current_plugin_zip(self):
        expected = f"keybind-manager-{package_plugin.plugin_version()}.zip"
        for guide in (
            "README.md",
            "docs/design/in-game-keybind-viewer.md",
            "docs/nexus_description.bbcode",
        ):
            with self.subTest(guide=guide):
                with open(os.path.join(REPO_ROOT, guide), encoding="utf-8") as source:
                    names = re.findall(r"keybind-manager-\d+\.\d+\.\d+\.zip", source.read())
                self.assertEqual(set(names), {expected})

    def test_zip_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = package_plugin.build_zip(dist_dir=tmp)
            self.assertEqual(
                os.path.basename(zip_path), f"keybind-manager-{package_plugin.plugin_version()}.zip"
            )
            with zipfile.ZipFile(zip_path) as zf:
                names = zf.namelist()
        self.assertTrue(all(n.startswith("keybind_manager/") for n in names))
        for required in (
            "__init__.py",
            "plugin_tools.py",
            "parsers/controlmap.py",
            "rules/frameworks.json",
            "opener.py",
            "LICENSE",
            "ui/native_host.py",
            "ui/shared_dialog.py",
            "assets/viewer/unified.html",
            "assets/viewer/unified.js",
            "assets/viewer/legacy-snapshot.js",
        ):
            self.assertIn(f"keybind_manager/{required}", names)
        for retired in (
            "ui/dialog.py",
            "ui/bind_model.py",
            "ui/source_filters.py",
            "assets/viewer/index.html",
            "assets/viewer/viewer.css",
            "assets/viewer/viewer.js",
        ):
            self.assertNotIn(f"keybind_manager/{retired}", names)
        self.assertFalse(any("__pycache__" in n or n.endswith(".pyc") for n in names))


class TestVanillaTable(unittest.TestCase):
    def test_round_trip_through_parser(self):
        text = (
            "// Main Gameplay\nJournal\t0x24\t0xff\t0x0020\t1\t0\t1\t0x8\n\n"
            "// Menu Mode\nAccept\t0x1c,0x12\t0x0\t0x1000\t0\t0\t0\t0x8\n"
        )
        rows = build_vanilla_table.build_rows(text)
        self.assertEqual(
            rows,
            [
                ["Gameplay", "Journal", "0x24", "0xff", "0x0020"],
                ["Menu Mode", "Accept", "0x1c,0x12", "0x0", "0x1000"],
            ],
        )
        with TempTree({"t.json": json.dumps({"rows": rows}), "mods/A/x": ""}) as root:
            r = ControlMapParser(os.path.join(root, "t.json")).parse(DirVfs(root))
        self.assertEqual(len(r.binds), 6)

    def test_consensus_of_several_copies(self):
        base = (
            "// Main Gameplay\nJournal\t0x24\t0xff\t0x0020\t1\t0\t1\n"
            "Sprint\t0x38\t0xff\t0x0100\t1\t0\t1\n"
        )
        remapped = base.replace("0x38", "0x2a")
        added = base + "Dodge\t0x2f\t0xff\t0xff\t1\t0\t1\n"
        rows = build_vanilla_table.build_rows(remapped, base, added)
        self.assertEqual(
            rows,
            [
                ["Gameplay", "Journal", "0x24", "0xff", "0x0020"],
                ["Gameplay", "Sprint", "0x38", "0xff", "0x0100"],
            ],
        )


if __name__ == "__main__":
    unittest.main()
