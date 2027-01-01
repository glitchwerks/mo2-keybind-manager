"""Local renderer diagnostics stay bounded and must never interrupt MO2."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from keybind_manager.ui import web_diagnostics


class TestWebDiagnostics(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.addCleanup(web_diagnostics.configure, "")
        self.install = Path(temporary.name)
        self.path = self.install / "logs" / "keybind-manager-webview.log"
        web_diagnostics.configure(str(self.install / "ModOrganizer.exe"))

    def records(self):
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines()]

    def test_writes_lifecycle_records_under_mo2_installation(self):
        web_diagnostics.record("webhost.constructed", host="synthetic", renderer_pid=312)
        web_diagnostics.record("webhost.ready", host="synthetic")
        constructed, ready = self.records()
        self.assertEqual(constructed["event"], "webhost.constructed")
        self.assertEqual(constructed["process_id"], os.getpid())
        self.assertEqual(constructed["renderer_pid"], 312)
        self.assertEqual(ready["host"], constructed["host"])

    def test_preserves_local_traceback_without_capturing_locals(self):
        private_value = "synthetic snapshot data"
        try:
            try:
                raise ValueError("initial error")
            except ValueError as exc:
                raise RuntimeError("renderer error") from exc
        except RuntimeError as exc:
            web_diagnostics.record_exception("runtime.initialization_failed", exc)
        (entry,) = self.records()
        self.assertIn("ValueError: initial error", entry["traceback"])
        self.assertIn("RuntimeError: renderer error", entry["traceback"])
        self.assertNotIn(private_value, entry["traceback"])

    def test_rotates_one_previous_log(self):
        self.path.parent.mkdir()
        original = b"x" * 512
        self.path.write_bytes(original)
        rotated = self.path.with_name(self.path.name + ".1")
        rotated.write_bytes(b"previous")
        with patch.object(web_diagnostics, "_MAX_LOG_BYTES", 512):
            web_diagnostics.record("webhost.ready")
        self.assertEqual(rotated.read_bytes(), original)
        self.assertEqual(self.records()[0]["event"], "webhost.ready")
        self.assertLessEqual(self.path.stat().st_size, 512)

    def test_write_error_does_not_raise(self):
        self.path.parent.write_bytes(b"blocked")
        web_diagnostics.record("webhost.failed")
        self.assertFalse(self.path.exists())

    def test_non_mo2_application_is_not_logged(self):
        web_diagnostics.configure(str(self.install / "python.exe"))
        web_diagnostics.record("runtime.initializing")
        self.assertFalse(self.path.exists())
