"""Verify local support bundles contain only matched dependencies and provenance."""

import hashlib
import io
import json
import sys
import tarfile
import tempfile
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from tools import webview_dependencies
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

    def vendor_inputs(self):
        return {
            self.variant.wheel_url: self.wheel.read_bytes(),
            self.variant.python_zip_url: self.python.read_bytes(),
            self.variant.sdist_url: self.sdist.read_bytes(),
        }

    def cached_inputs(self):
        cache = self.root / "vendor-cache"
        cache.mkdir()
        for url, data in self.vendor_inputs().items():
            (cache / Path(urlsplit(url).path).name).write_bytes(data)
        return cache

    def run_cli(self, *args):
        arguments = [
            "webview_dependencies",
            "--mo2-version",
            self.variant.mo2,
            "--output",
            str(self.bundle),
            *map(str, args),
        ]
        with (
            patch.object(sys, "argv", arguments),
            patch.dict(webview_dependencies.VARIANTS, {self.variant.mo2: self.variant}),
        ):
            webview_dependencies.main()

    def test_offline_preparation_uses_verified_cached_inputs(self):
        cache = self.cached_inputs()
        with patch("urllib.request.build_opener") as opener:
            self.run_cli("--vendor-cache", cache, "--offline", "--archive-output", self.archive)
        opener.assert_not_called()
        self.assertEqual((self.bundle / "python3.dll").read_bytes(), b"forwarder")
        self.assertTrue(self.archive.is_file())

    def test_offline_missing_input_does_not_download(self):
        cache = self.cached_inputs()
        (cache / Path(urlsplit(self.variant.wheel_url).path).name).unlink()
        with patch("urllib.request.build_opener") as opener:
            with self.assertRaisesRegex(FileNotFoundError, "cache"):
                self.run_cli("--vendor-cache", cache, "--offline")
        opener.assert_not_called()
        self.assertFalse(self.bundle.exists())

    def test_bad_cached_input_is_not_replaced_online(self):
        cache = self.cached_inputs()
        wheel = cache / Path(urlsplit(self.variant.wheel_url).path).name
        wheel.write_bytes(b"incorrect")
        with patch("urllib.request.build_opener") as opener:
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                self.run_cli("--vendor-cache", cache)
        opener.assert_not_called()
        self.assertEqual(wheel.read_bytes(), b"incorrect")
        self.assertFalse(self.bundle.exists())

    def test_online_preparation_downloads_only_pinned_urls(self):
        cache = self.root / "vendor-cache"
        payload = self.vendor_inputs()
        requested = []

        def response(url, **kwargs):
            requested.append(url)
            return io.BytesIO(payload[url])

        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.side_effect = response
            self.run_cli("--vendor-cache", cache)
        self.assertCountEqual(requested, payload)
        for url, data in payload.items():
            self.assertEqual((cache / Path(urlsplit(url).path).name).read_bytes(), data)
        self.assertEqual((self.bundle / "python3.dll").read_bytes(), b"forwarder")

    def test_wrong_download_hash_never_publishes_cache_file(self):
        cache = self.root / "vendor-cache"
        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.return_value = io.BytesIO(b"wrong")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                self.run_cli("--vendor-cache", cache)
        self.assertEqual(list(cache.iterdir()), [])
        self.assertFalse(self.bundle.exists())

    def test_explicit_input_flags_and_vendor_cache_are_mutually_exclusive(self):
        with self.assertRaises(SystemExit) as error:
            self.run_cli("--wheel", self.wheel, "--vendor-cache", self.root / "cache")
        self.assertEqual(error.exception.code, 2)
        self.assertFalse(self.bundle.exists())
