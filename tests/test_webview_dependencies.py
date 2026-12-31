"""Verify local support bundles contain only matched dependencies and provenance."""

import hashlib
import io
import json
import tarfile
import tempfile
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path

from tools.webview_dependencies import VARIANTS, build_bundle


def digest(data):
    return hashlib.sha256(data).hexdigest()


class WebViewDependenciesTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.wheel = self.root / "wheel.whl"
        self.python = self.root / "python.zip"
        self.sdist = self.root / "source.tar.gz"
        self.bundle = self.root / "bundle"
        self.archive = self.root / "support.zip"
        self.bindings = {
            "QtWebEngineCore.pyd": b"core",
            "QtWebEngineWidgets.pyd": b"widgets",
        }
        with zipfile.ZipFile(self.wheel, "w") as wheel:
            for name, data in self.bindings.items():
                wheel.writestr(f"PyQt6/{name}", data)
            wheel.writestr("PyQt6/Qt6/bin/Qt6Core.dll", b"host runtime")
        with zipfile.ZipFile(self.python, "w") as python:
            python.writestr("python3.dll", b"forwarder")
            python.writestr("LICENSE.txt", b"CPython notice")
            python.writestr("python311.dll", b"interpreter")
        with tarfile.open(self.sdist, "w:gz") as source:
            license_data = b"GPL notice"
            member = tarfile.TarInfo("PyQt6_WebEngine-6.5.0/LICENSE")
            member.size = len(license_data)
            source.addfile(member, io.BytesIO(license_data))
        template = VARIANTS["2.5.0"]
        self.assertTrue(hasattr(template, "sdist_sha256"), "source distribution must be pinned")
        self.variant = replace(
            template,
            wheel_sha256=digest(self.wheel.read_bytes()),
            python_zip_sha256=digest(self.python.read_bytes()),
            sdist_sha256=digest(self.sdist.read_bytes()),
            bindings={name: digest(data) for name, data in self.bindings.items()},
            forwarder_sha256=digest(b"forwarder"),
        )

    def build(self):
        build_bundle(
            self.variant,
            self.wheel,
            self.python,
            self.bundle,
            sdist=self.sdist,
            archive_output=self.archive,
        )

    def test_bundle_has_only_expected_members_and_manifest(self):
        self.build()
        expected = {
            "PyQt6/QtWebEngineCore.pyd",
            "PyQt6/QtWebEngineWidgets.pyd",
            "python3.dll",
            "CPython-LICENSE.txt",
            "PyQt6-WebEngine-LICENSE.txt",
            "source/PyQt6_WebEngine-6.5.0.tar.gz",
            "manifest.json",
        }
        with zipfile.ZipFile(self.archive) as archive:
            self.assertEqual(set(archive.namelist()), expected)
            for name in expected:
                self.assertEqual(archive.read(name), (self.bundle / name).read_bytes())
            self.assertEqual(archive.read("PyQt6-WebEngine-LICENSE.txt"), b"GPL notice")
            self.assertEqual(archive.read("CPython-LICENSE.txt"), b"CPython notice")
            self.assertEqual(
                archive.read("source/PyQt6_WebEngine-6.5.0.tar.gz"), self.sdist.read_bytes()
            )
            for name, data in self.bindings.items():
                self.assertEqual(archive.read(f"PyQt6/{name}"), data)
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["runtime"], self.variant.runtime)
            self.assertEqual(manifest["sdist_sha256"], self.variant.sdist_sha256)
            self.assertEqual(manifest["bindings"], self.variant.bindings)
            self.assertEqual(manifest["forwarder_sha256"], self.variant.forwarder_sha256)
            self.assertIn("https://", manifest["sdist_url"])
            self.assertTrue(manifest["source_build_notes"])

    def test_bad_source_hash_leaves_outputs_absent(self):
        self.sdist.write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "SHA-256.*source"):
            self.build()
        self.assertFalse(self.bundle.exists())
        self.assertFalse(self.archive.exists())

    def test_bad_binary_hash_leaves_outputs_absent(self):
        self.variant = replace(self.variant, forwarder_sha256=digest(b"other"))
        with self.assertRaisesRegex(ValueError, "SHA-256.*python3.dll"):
            self.build()
        self.assertFalse(self.bundle.exists())
        self.assertFalse(self.archive.exists())

    def test_existing_bundle_or_archive_is_never_overwritten(self):
        self.archive.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertFalse(self.bundle.exists())
        self.assertEqual(self.archive.read_bytes(), b"existing")
        self.archive.unlink()
        self.bundle.mkdir()
        marker = self.bundle / "marker"
        marker.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertFalse(self.archive.exists())
        self.assertEqual(marker.read_bytes(), b"existing")

    def test_zip_output_is_deterministic(self):
        self.build()
        first = self.archive.read_bytes()
        self.bundle = self.root / "second-bundle"
        self.archive = self.root / "second.zip"
        self.build()
        self.assertEqual(self.archive.read_bytes(), first)
