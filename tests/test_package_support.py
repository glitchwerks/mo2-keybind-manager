"""Check the allowlisted source-only preparation tool distribution."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from tools import package_support


class PackageSupportTest(unittest.TestCase):
    def test_source_package_has_only_expected_files_and_is_deterministic(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = package_support.build(root / "first")
            duplicate = package_support.build(root / "second")
            self.assertEqual(archive.read_bytes(), duplicate.read_bytes())
            with ZipFile(archive) as package:
                self.assertEqual(
                    set(package.namelist()),
                    {
                        "README.md",
                        "LICENSE",
                        "keybind_manager/__init__.py",
                        "keybind_manager/webview_dependencies.py",
                        "tools/webview_dependencies.py",
                    },
                )
                for name in package.namelist():
                    if name != "README.md":
                        self.assertEqual(
                            package.read(name), (package_support.ROOT / name).read_bytes()
                        )
                self.assertIn(b"--vendor-cache", package.read("README.md"))
                package.extractall(root / "unpacked")
            result = subprocess.run(
                [sys.executable, "-m", "tools.webview_dependencies", "--help"],
                cwd=root / "unpacked",
                encoding="utf-8",
                capture_output=True,
                check=True,
            )
            self.assertIn("--vendor-cache", result.stdout)
            self.assertIn("--offline", result.stdout)

    def test_source_package_does_not_overwrite_existing_archive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = package_support.build(root)
            original = archive.read_bytes()
            with self.assertRaises(FileExistsError):
                package_support.build(root)
            self.assertEqual(archive.read_bytes(), original)
