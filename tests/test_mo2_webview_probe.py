"""Checks for the temporary MO2 WebEngine qualification harness."""

import json
import os
import sys
import tempfile
import unittest
from argparse import Namespace
from contextlib import contextmanager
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
                self.assertFalse((runner.ROOT / "keybind_manager/assets/viewer" / name).exists())
                self.assertEqual(
                    (page / name).read_bytes(),
                    (runner.ROOT / "tools/fixtures/legacy-viewer" / name).read_bytes(),
                )
            self.assertEqual(
                (page / "legacy-snapshot.js").read_bytes(),
                (runner.ROOT / "keybind_manager/assets/viewer/legacy-snapshot.js").read_bytes(),
            )
            html = (page / "index.html").read_text(encoding="utf-8")
            self.assertIn("Content-Security-Policy", html)
            self.assertLess(html.index("qtwebchannel/qwebchannel.js"), html.index("adapter.js"))
            self.assertLess(html.index("adapter.js"), html.index("viewer.js"))
            self.assertLess(html.index("legacy-snapshot.js"), html.index("viewer.js"))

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


class RunnerCleanupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        install = root / "MO2"
        package = install / "plugins/keybind_manager"
        package.mkdir(parents=True)
        (package / "plugin_tools.py").write_bytes(
            (runner.ROOT / "keybind_manager/plugin_tools.py").read_bytes()
        )
        (install / "ModOrganizer.exe").touch()
        (install / "profiles/Synthetic").mkdir(parents=True)
        self.ini = install / "ModOrganizer.ini"
        self.original_ini = b"[General]\nselected_profile=Previous\nKeybind%20Manager\\test=1\n"
        self.ini.write_bytes(self.original_ini)
        self.helper_path = package.parent / "kbm_webview_probe.py"
        self.args = Namespace(
            mo2_dir=install,
            instance_dir=install,
            instance="",
            profile="Synthetic",
            bindings_dir=root,
            python_forwarder=root / "python3.dll",
            report=root / "report.json",
            expected_build=None,
            timeout=30,
            mo2_version="2.5.2",
            live_scan=False,
            snapshot=None,
            stage_renderer=False,
            stage_renderer_resources=False,
            renderer_cache=None,
            configure_in_plugin=False,
        )
        self.report = {"run_id": "test"}
        self.enterContext(patch.object(runner, "idle"))
        self.enterContext(patch.object(runner, "stage_bindings"))
        self.enterContext(patch.object(runner, "stage_forwarder"))

    def test_partial_helper_write_or_close_failure_removes_owned_file(self):
        open_path = Path.open

        for failure in ("write", "close"):
            with self.subTest(failure=failure):
                self.helper_path.unlink(missing_ok=True)

                @contextmanager
                def failing_output(path):
                    with open_path(path, "xb") as output:
                        if failure == "write":

                            def partial_write(content):
                                output.write(content[:5])
                                raise OSError("Simulated helper write failure")

                            yield Mock(wraps=output, write=partial_write)
                        else:
                            yield output
                    if failure == "close":
                        raise OSError("Simulated helper close failure")

                def open_with_failure(path, mode="r", *args, **kwargs):
                    if path == self.helper_path and mode == "xb":
                        return failing_output(path)
                    return open_path(path, mode, *args, **kwargs)

                with (
                    patch.object(Path, "open", new=open_with_failure),
                    self.assertRaisesRegex(OSError, f"Simulated helper {failure} failure"),
                ):
                    runner.execute(self.args, self.report)
                self.assertFalse(self.helper_path.exists())

    def test_exclusive_helper_creation_failure_preserves_racing_file(self):
        open_path = Path.open

        def open_with_existing_helper(path, mode="r", *args, **kwargs):
            if path == self.helper_path and mode == "xb":
                with open_path(path, "xb") as other:
                    other.write(b"Other helper")
            return open_path(path, mode, *args, **kwargs)

        with (
            patch.object(Path, "open", new=open_with_existing_helper),
            self.assertRaises(FileExistsError),
        ):
            runner.execute(self.args, self.report)
        self.assertEqual(self.helper_path.read_bytes(), b"Other helper")

    def test_missing_or_changed_helper_does_not_prevent_profile_restoration(self):
        for changed in (False, True):
            with self.subTest(changed=changed):
                self.ini.write_bytes(self.original_ini)
                self.helper_path.unlink(missing_ok=True)

                def wait(timeout):
                    self.ini.write_bytes(self.original_ini.replace(b"Previous", b"Synthetic"))
                    if changed:
                        self.helper_path.write_bytes(b"Unexpected helper")
                    else:
                        self.helper_path.unlink()

                process = Mock(pid=123, returncode=0, wait=wait)
                with (
                    patch.object(runner.subprocess, "Popen", return_value=process),
                    self.assertRaises(runner.WorkflowError),
                ):
                    runner.execute(self.args, self.report)
                self.assertEqual(self.ini.read_bytes(), self.original_ini)
                self.assertTrue(self.report["profile_restored"])
                self.assertTrue(self.report["settings_unchanged"])
                if changed:
                    self.assertEqual(self.helper_path.read_bytes(), b"Unexpected helper")
                else:
                    self.assertFalse(self.helper_path.exists())


if __name__ == "__main__":
    unittest.main()
