"""Checks for the temporary MO2 WebEngine qualification harness."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tools import kbm_webview_probe as helper
from tools import probe_mo2_webview as runner


class ProbeTest(unittest.TestCase):
    def test_init_failure_records_report_without_starting_webengine(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = root / "request.json"
            report = root / "report.json"
            request.write_text(
                json.dumps({"report": str(report), "run_id": "test"}), encoding="utf-8"
            )
            timer = Mock()
            with (
                patch.dict(sys.modules, {"PyQt6.QtCore": Mock(QTimer=timer)}),
                patch.object(helper, "installed_target") as target,
            ):
                parent = Mock()
                helper.start_probe(None, parent, request, "Missing renderer resources")
                self.assertEqual(
                    json.loads(report.read_text(encoding="utf-8"))["blockers"],
                    ["Missing renderer resources"],
                )
                target.assert_not_called()
                timer.singleShot.assert_called_once_with(0, parent.close)

    def test_renderer_environment_is_limited_to_verified_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / "QtWebEngineProcess.exe"
            exe.write_bytes(b"renderer")
            values = {
                "QTWEBENGINEPROCESS_PATH": str(exe),
                "QTWEBENGINE_RESOURCES_PATH": str(root),
                "QTWEBENGINE_LOCALES_PATH": str(root),
            }
            with patch.dict(os.environ, clear=True):
                helper.configure_renderer({"renderer_environment": values})
                self.assertEqual({key: os.environ[key] for key in values}, values)
                with self.assertRaises(RuntimeError):
                    helper.configure_renderer(
                        {"renderer_environment": values | {"PATH": "untrusted"}}
                    )
            with self.assertRaises(RuntimeError):
                helper.configure_renderer(
                    {
                        "renderer_environment": values
                        | {"QTWEBENGINEPROCESS_PATH": str(root / "missing.exe")}
                    }
                )

    def test_mo2_command_distinguishes_portable_and_named_instances(self):
        exe = Path("ModOrganizer.exe")
        self.assertEqual(
            runner.mo2_command(exe, "", "Synthetic"), [str(exe), "--profile", "Synthetic"]
        )
        self.assertEqual(
            runner.mo2_command(exe, "Test Instance", "Synthetic"),
            [str(exe), "--instance", "Test Instance", "--profile", "Synthetic"],
        )

    def test_canonical_assets_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp)
            names = runner.prepare_page(runner.ROOT / "keybind_manager/assets", page)
            self.assertEqual(set(names), set(helper.PAGE_FILES))
            for name in ("viewer.js", "viewer.css"):
                self.assertEqual(
                    (page / name).read_bytes(),
                    (runner.ROOT / "keybind_manager/assets/viewer" / name).read_bytes(),
                )
            html = (page / "index.html").read_text(encoding="utf-8")
            self.assertIn("Content-Security-Policy", html)
            self.assertLess(html.index("qtwebchannel/qwebchannel.js"), html.index("adapter.js"))
            self.assertLess(html.index("adapter.js"), html.index("viewer.js"))

    def test_snapshot_uses_production_scanner(self):
        data = runner.synthetic_payload()
        self.assertGreater(len(data["binds"]), 0)
        self.assertEqual(data["snapshot"]["coverage"]["active"], len(data["binds"]))
        self.assertEqual(data["schema"], 2)

    def test_snapshot_labels_cover_saved_identity_and_all_counts(self):
        data = runner.synthetic_payload()
        data["snapshot"].update(mode="save", save="Synthetic save", notice="Example notice")
        coverage = data["snapshot"]["coverage"]
        coverage["warnings"] = 1
        labels = helper.snapshot_labels(data)
        self.assertEqual(labels["profile"], f"Profile: {data['profile']}")
        self.assertEqual(
            labels["snapshotMode"], "Selected save snapshot: Synthetic save · Loaded save unknown"
        )
        self.assertEqual(labels["snapshotNotice"], "Example notice")
        self.assertIn(
            f"{coverage['active']}/{coverage['total']} active", labels["snapshotCoverage"]
        )
        self.assertTrue(labels["snapshotCoverage"].endswith("1 warning"))
        coverage["warnings"] = 2
        self.assertTrue(helper.snapshot_labels(data)["snapshotCoverage"].endswith("2 warnings"))

    def test_snapshot_bridge_exposes_only_exact_logical_file(self):
        raw = {"generatedUtc": "2026-01-01T00:00:00+00:00", "binds": []}
        source = helper.SnapshotSource(raw)
        for denied in ("", "../viewer.json", "file:///viewer.json", helper.VIEWER_PATH + "?x"):
            self.assertEqual(source.read(denied), "")
        self.assertEqual(source.reads, 0)
        first = json.loads(source.read(helper.VIEWER_PATH))
        second = json.loads(source.read(helper.VIEWER_PATH))
        self.assertEqual(first, raw)
        self.assertNotEqual(first["generatedUtc"], second["generatedUtc"])
        self.assertEqual(source.reads, 2)
        self.assertEqual(source.denied, 4)

    def test_binding_staging_checks_hashes_and_stages_only_extensions(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as dest:
            source, dest = Path(source), Path(dest)
            (source / "QtWebEngineCore.pyd").write_bytes(b"core")
            (source / "QtWebEngineWidgets.pyd").write_bytes(b"widgets")
            (source / "Qt6").mkdir()
            hashes = {name: runner.sha256(source / name) for name in runner.BINDING_HASHES}
            with patch.object(runner, "BINDING_HASHES", hashes):
                runner.stage_bindings(source, dest)
                self.assertEqual(set(p.name for p in dest.iterdir()), set(hashes))
            with self.assertRaises(runner.ConfigurationError):
                runner.stage_bindings(source, dest)

    def test_report_requires_complete_probe_with_matching_run(self):
        report = {
            "run_id": "expected",
            "passed": True,
            "blockers": [],
            "page_loads": [True, True],
            "renderer_terminations": [],
            "checks": {check: True for check in helper.REQUIRED_CHECKS},
        }
        runner.validate_result(report, "expected")
        with self.assertRaises(runner.EvidenceError):
            runner.validate_result(report, "wrong")
        for failure in (
            {"page_loads": [True]},
            {"page_loads": [True, False]},
            {"renderer_terminations": [{"code": 1}]},
            {"failed_view_cleanup_deferred": True},
        ):
            with self.subTest(failure=failure), self.assertRaises(runner.EvidenceError):
                runner.validate_result(report | failure, "expected")
        del report["checks"]["reopen"]
        with self.assertRaises(runner.EvidenceError):
            runner.validate_result(report, "expected")

    def test_forwarder_is_pinned_and_copied_in_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "python3.dll"
            source.write_bytes(b"stable ABI forwarder")
            dest = root / "bindings"
            dest.mkdir()
            with patch.object(runner, "FORWARDER_SHA256", runner.sha256(source)):
                runner.stage_forwarder(source, dest)
                self.assertEqual((dest / "python3.dll").read_bytes(), source.read_bytes())
            with self.assertRaises(runner.ConfigurationError):
                runner.stage_forwarder(source, dest)

    def test_running_mo2_preserves_probe_resources(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = {}
            with patch.object(runner, "idle", side_effect=runner.WorkflowError("running")):
                with self.assertRaises(runner.WorkflowError):
                    with runner.probe_folder(Path(tmp), report) as folder:
                        (folder / "request.json").write_text("{}", encoding="utf-8")
            self.assertTrue((Path(report["retained_probe_folder"]) / "request.json").is_file())

    def test_idle_mo2_removes_probe_resources(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = {}
            with patch.object(runner, "idle"):
                with runner.probe_folder(Path(tmp), report) as folder:
                    (folder / "request.json").write_text("{}", encoding="utf-8")
            self.assertFalse(folder.exists())

    def test_renderer_stage_uses_exact_installed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install, stage = root / "install", root / "stage"
            (install / "dlls").mkdir(parents=True)
            stage.mkdir()
            (install / "QtWebEngineProcess.exe").write_bytes(b"renderer")
            (install / "dlls/Qt6Core.dll").write_bytes(b"qt")
            with patch.object(runner, "RENDERER_DLLS", ("Qt6Core.dll",)):
                hashes = runner.stage_renderer(install, stage)
            self.assertEqual(set(hashes), {"QtWebEngineProcess.exe", "Qt6Core.dll"})
            self.assertEqual(hashes["Qt6Core.dll"], runner.sha256(install / "dlls/Qt6Core.dll"))
            self.assertEqual(hashes["Qt6Core.dll"], runner.sha256(stage / "Qt6Core.dll"))

    def test_renderer_resources_copy_matches_installed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install, stage = root / "install", root / "stage"
            files = [Path("resources") / name for name in runner.RENDERER_RESOURCES]
            files.append(Path("translations/qtwebengine_locales/en-US.pak"))
            for relative in files:
                source = install / relative
                source.parent.mkdir(parents=True, exist_ok=True)
                source.write_bytes(relative.as_posix().encode())
            hashes = runner.stage_renderer_resources(install, stage)
            self.assertEqual(set(hashes), {path.as_posix() for path in files})
            for relative in files:
                self.assertEqual((install / relative).read_bytes(), (stage / relative).read_bytes())


if __name__ == "__main__":
    unittest.main()
