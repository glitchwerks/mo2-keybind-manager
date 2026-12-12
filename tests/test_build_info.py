"""keybind_manager.build_info (mobase-free) and the version hand-off.

Contract:
    read_build(package_dir=None) -> str | None
        Reads BUILD from the keybind_manager package folder (or the given
        dir), whitespace-stripped; None when absent, empty or unreadable.
    window_title(version, build) -> str
        "Keybind Manager", "Keybind Manager 1.0.0",
        "Keybind Manager 1.0.0 · abc1234",
        "Keybind Manager · abc1234".
"""
import os
import re
import sys
import tempfile
import unittest

from keybind_manager import build_info

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))

import package_plugin  # noqa: E402


class TestReadBuild(unittest.TestCase):
    def _read(self, content):
        with tempfile.TemporaryDirectory() as tmp:
            if content is not None:
                with open(os.path.join(tmp, "BUILD"), "wb") as f:
                    f.write(content)
            return build_info.read_build(tmp)

    def test_reads_and_strips_id(self):
        self.assertEqual(self._read(b"abc1234\n"), "abc1234")

    def test_strips_surrounding_whitespace_and_crlf(self):
        self.assertEqual(self._read(b"  abc1234-dirty \r\n"),
                         "abc1234-dirty")

    def test_absent_file_is_none(self):
        self.assertIsNone(self._read(None))

    def test_empty_file_is_none(self):
        self.assertIsNone(self._read(b""))

    def test_whitespace_only_file_is_none(self):
        self.assertIsNone(self._read(b" \n\r\n"))

    def test_unreadable_is_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "BUILD"))  # a directory
            self.assertIsNone(build_info.read_build(tmp))

    def test_missing_directory_is_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(
                build_info.read_build(os.path.join(tmp, "nope")))

    def test_default_dir_is_the_package_folder(self):
        pkg = os.path.dirname(os.path.abspath(build_info.__file__))
        path = os.path.join(pkg, "BUILD")
        if os.path.exists(path):
            self.skipTest("a BUILD file is present in the package folder")
        self.assertIsNone(build_info.read_build())


class TestWindowTitle(unittest.TestCase):
    def test_neither(self):
        self.assertEqual(build_info.window_title(None, None),
                         "Keybind Manager")

    def test_version_only(self):
        self.assertEqual(build_info.window_title("1.0.0", None),
                         "Keybind Manager 1.0.0")

    def test_version_and_build(self):
        self.assertEqual(build_info.window_title("1.0.0", "abc1234"),
                         "Keybind Manager 1.0.0 · abc1234")

    def test_build_without_version(self):
        self.assertEqual(build_info.window_title(None, "abc1234"),
                         "Keybind Manager · abc1234")

    def test_dirty_build(self):
        self.assertEqual(build_info.window_title("1.2.3", "abc1234-dirty"),
                         "Keybind Manager 1.2.3 · abc1234-dirty")


class TestPluginToolsPassesVersion(unittest.TestCase):
    def _text(self):
        path = os.path.join(REPO_ROOT, "keybind_manager", "plugin_tools.py")
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_dialog_construction_passes_a_version_argument(self):
        text = self._text()
        match = re.search(r"KeybindDialog\((.*?)\n\s*\)|KeybindDialog\((.*?)\)",
                          text, re.DOTALL)
        self.assertIsNotNone(match, "KeybindDialog( construction not found")
        self.assertIn("version", match.group(0))

    def test_plugin_version_still_parses(self):
        self.assertRegex(package_plugin.plugin_version(),
                         r"^\d+\.\d+\.\d+$")


if __name__ == "__main__":
    unittest.main()
