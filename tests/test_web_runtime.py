"""Local WebEngine runtime preparation using synthetic support and MO2 files."""

import hashlib
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

try:
    from PyQt6.QtCore import QCoreApplication
except ImportError:
    web_runtime = None
else:
    from keybind_manager.ui import web_runtime


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@unittest.skipIf(web_runtime is None, "PyQt6 unavailable")
class WebRuntimeTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.install = self.root / "install"
        self.support = self.root / "support"
        self.cache = self.root / "cache"
        self.install.mkdir()
        self.support.mkdir()
        self.binding_bytes = {"QtWebEngineCore.pyd": b"core", "QtWebEngineWidgets.pyd": b"widgets"}
        template = web_runtime.VARIANTS["2.5.2"]
        self.variant = replace(
            template,
            bindings={name: digest(data) for name, data in self.binding_bytes.items()},
            forwarder_sha256=digest(b"forwarder"),
        )
        (self.support / "PyQt6").mkdir()
        for name, data in self.binding_bytes.items():
            (self.support / "PyQt6" / name).write_bytes(data)
        (self.support / "python3.dll").write_bytes(b"forwarder")
        self.manifest = {
            "mo2_version": self.variant.mo2,
            "runtime": self.variant.runtime,
            "bindings": self.variant.bindings,
            "forwarder_sha256": self.variant.forwarder_sha256,
        }
        self.write_manifest()

        resources = [self.install / "resources" / name for name in web_runtime.RENDERER_RESOURCES]
        sources = [
            self.install / "QtWebEngineProcess.exe",
            self.install / "translations" / "qtwebengine_locales" / "en-US.pak",
            *(self.install / "dlls" / name for name in web_runtime.RENDERER_DLLS),
            *resources,
        ]
        for path in sources:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(path.name.encode())
        self.enterContext(patch.dict(web_runtime.VARIANTS, {self.variant.mo2: self.variant}))
        self.enterContext(patch.object(web_runtime.sys, "platform", "win32"))
        self.enterContext(
            patch.object(web_runtime, "_installed_runtime", return_value=self.variant.runtime)
        )
        self.enterContext(
            patch.object(
                QCoreApplication,
                "applicationFilePath",
                return_value=str(self.install / "ModOrganizer.exe"),
            )
        )
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def write_manifest(self):
        (self.support / "manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")

    def test_sets_matched_renderer_paths_but_imports_bindings_lazily(self):
        with patch.object(
            web_runtime, "_import_bindings", return_value=("core", "widgets")
        ) as load:
            runtime = web_runtime.initialize(self.support, self.cache)
            load.assert_not_called()
            self.assertEqual(
                os.environ["QTWEBENGINEPROCESS_PATH"],
                str(runtime.renderer / "QtWebEngineProcess.exe"),
            )
            self.assertEqual(
                set(path.name for path in runtime.bindings.iterdir()),
                {"QtWebEngineCore.pyd", "QtWebEngineWidgets.pyd", "python3.dll"},
            )
            self.assertEqual(runtime.core, "core")
            self.assertEqual(runtime.widgets, "widgets")
            load.assert_called_once_with(self.install, runtime.bindings)
            again = web_runtime.initialize(self.support, self.cache)
            self.assertEqual(runtime.renderer, again.renderer)
            self.assertEqual(runtime.bindings, again.bindings)

    def test_mismatched_binary_and_manifest_are_rejected_before_mutating_environment(self):
        binding = self.support / "PyQt6" / "QtWebEngineCore.pyd"
        binding.write_bytes(b"wrong")
        with self.assertRaisesRegex(web_runtime.RuntimeUnavailable, "pinned hash"):
            web_runtime.initialize(self.support, self.cache)
        self.assertNotIn("QTWEBENGINEPROCESS_PATH", os.environ)
        self.assertFalse(self.cache.exists())
        binding.write_bytes(self.binding_bytes[binding.name])
        self.manifest["runtime"] = {"qt": "unknown"}
        self.write_manifest()
        with self.assertRaisesRegex(
            web_runtime.RuntimeUnavailable, "does not match the embedded Python/Qt runtime"
        ):
            web_runtime.initialize(self.support, self.cache)
        self.assertNotIn("QTWEBENGINEPROCESS_PATH", os.environ)
        self.assertFalse(self.cache.exists())

    def test_conflicting_renderer_path_is_preserved(self):
        os.environ["QTWEBENGINEPROCESS_PATH"] = "existing"
        with self.assertRaises(web_runtime.RuntimeUnavailable):
            web_runtime.initialize(self.support, self.cache)
        self.assertEqual(os.environ["QTWEBENGINEPROCESS_PATH"], "existing")
        self.assertNotIn("QTWEBENGINE_RESOURCES_PATH", os.environ)

    def test_disabled_sandbox_or_debugging_fails_without_cache_changes(self):
        for setting in ("QTWEBENGINE_DISABLE_SANDBOX", "QTWEBENGINE_REMOTE_DEBUGGING"):
            with patch.dict(os.environ, {setting: "1"}):
                with self.assertRaises(web_runtime.RuntimeUnavailable):
                    web_runtime.initialize(self.support, self.cache)
        self.assertFalse(self.cache.exists())

    def test_mo2_software_renderer_flags_are_preserved(self):
        flags = "--disable-gpu --disable-gpu-compositing"
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = flags
        web_runtime.initialize(self.support, self.cache)
        self.assertEqual(os.environ["QTWEBENGINE_CHROMIUM_FLAGS"], flags)

    def test_unqualified_chromium_flags_fail_without_cache_changes(self):
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"
        with self.assertRaises(web_runtime.RuntimeUnavailable):
            web_runtime.initialize(self.support, self.cache)
        self.assertFalse(self.cache.exists())

    def test_missing_support_is_a_recoverable_failure(self):
        (self.support / "manifest.json").unlink()
        with self.assertRaises(web_runtime.RuntimeUnavailable):
            web_runtime.initialize(self.support, self.cache)
        self.assertFalse(self.cache.exists())
