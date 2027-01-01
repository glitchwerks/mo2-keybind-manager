"""Test unattended MO2 workflow orchestration using synthetic hosts."""

import json
import subprocess
import sys
import unittest
from argparse import Namespace
from contextlib import chdir, nullcontext
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch

from tests.helpers import TempTree
from tools import kbm_live_checks as live
from tools import live_mo2 as workflow
from tools import live_shared_mo2 as shared

CATEGORIES = {
    "conflicts": 1,
    "overlaps": 0,
    "modifier": 1,
    "unbound": 0,
    "unpaired": 0,
}
UNIFIED_EVIDENCE = {
    "unified_filters": "pass",
    "unified_layout_widths": [1280, 1800],
    "inspector": "pass",
    "scope_rows": 12,
    "scope_global_rows": 0,
}
SOURCE_EVIDENCE = {
    "source_baseline": {
        "rows": 2,
        "by_source": {"SKSE plugin": 2},
        "by_set_in": {"Mod file": 2},
        "saved_unbound": 0,
        "combined_rows": 2,
        "rescan": "pass",
        "chip_removal": "pass",
        "status": "pass",
    },
    "source_saved": {
        "rows": 2,
        "by_source": {"Skyrim save": 1, "SKSE plugin": 1},
        "by_set_in": {"Save game": 1, "Mod file": 1},
        "saved_unbound": 1,
        "combined_rows": 1,
        "rescan": "pass",
        "chip_removal": "pass",
        "status": "pass",
        "save_clear": "pass",
    },
}


class TestHostRequest(unittest.TestCase):
    def setUp(self):
        self.target = live.Target("Instance", "Profile", "1.5.0.0", "abc")
        self.request = {"target": self.target._asdict(), "phase": "run", "save": None}
        self.fingerprint = {"settings": "before", "viewer": None}

    def test_save_selection_is_exact_and_never_falls_back(self):
        with TempTree({"a/Same.ess": "one", "b/Same.ess": "two", "Newest.ess": "three"}) as root:
            paths = [str(Path(root, name)) for name in ("Newest.ess", "a/Same.ess", "b/Same.ess")]
            self.assertIsNone(live._select_save(paths, None))
            self.assertEqual(live._select_save(paths, "Newest.ess"), paths[0])
            self.assertEqual(live._select_save(paths, paths[1]), paths[1])
            for invalid in ("Same.ess", "missing.ess", "a/Same.ess"):
                with self.subTest(invalid=invalid):
                    with self.assertRaisesRegex(live.CheckFailed, "missing or ambiguous"):
                        live._select_save(paths, invalid)
            Path(paths[0]).unlink()
            with self.assertRaisesRegex(live.CheckFailed, "inaccessible"):
                live._select_save(paths, "Newest.ess")

    def test_identity_mismatch_prevents_scan(self):
        org = Mock()
        for field in self.target._fields:
            with (
                self.subTest(field=field),
                patch.object(
                    live, "_target", return_value=self.target._replace(**{field: "unexpected"})
                ),
                patch.object(live, "_run_host") as run,
            ):
                with self.assertRaisesRegex(live.CheckFailed, "Unexpected"):
                    live._automated(org, None, self.request)
                run.assert_not_called()

    def test_run_records_initial_and_detects_persistent_change(self):
        org = Mock()
        with (
            patch.object(live, "_target", return_value=self.target),
            patch.object(
                live,
                "_fingerprint",
                side_effect=[self.fingerprint, {"settings": "after", "viewer": None}],
            ),
            patch("keybind_manager.vfs.profile_saves", return_value=[]),
            patch.object(live, "_run_host", return_value={"blockers": [], "restored": True}) as run,
        ):
            result = live._automated(org, None, self.request)
        run.assert_called_once_with(org, None, self.target, None)
        self.assertEqual(result["initial"], self.fingerprint)
        self.assertFalse(result["restored"])
        self.assertTrue(result["blockers"])

    def test_missing_save_preserves_evidence_for_restart(self):
        with (
            patch.object(live, "_target", return_value=self.target),
            patch.object(live, "_fingerprint", return_value=self.fingerprint),
            patch("keybind_manager.vfs.profile_saves", return_value=[]),
            patch.object(live, "_run_host") as run,
        ):
            result = live._automated(Mock(), None, {**self.request, "save": "Missing.ess"})
        run.assert_not_called()
        self.assertEqual(result["initial"], self.fingerprint)
        self.assertTrue(result["blockers"])

    def test_restart_verifies_both_settings_and_viewer(self):
        request = {**self.request, "phase": "verify", "initial": self.fingerprint}
        with (
            patch.object(live, "_target", return_value=self.target),
            patch.object(live, "_fingerprint", return_value=self.fingerprint),
        ):
            self.assertTrue(live._automated(Mock(), None, request)["restored_after_restart"])
        with (
            patch.object(live, "_target", return_value=self.target),
            patch.object(
                live, "_fingerprint", return_value={**self.fingerprint, "viewer": ["new"]}
            ),
        ):
            with self.assertRaisesRegex(live.CheckFailed, "after restart"):
                live._automated(Mock(), None, request)

    def test_startup_waits_for_refresh_and_returns_to_event_loop(self):
        org = Mock()
        parent = Mock()
        qt = ModuleType("PyQt6")
        qt.QtCore = ModuleType("PyQt6.QtCore")
        qt.QtCore.QTimer = Mock()
        timer = qt.QtCore.QTimer.singleShot
        with (
            patch.dict(sys.modules, {"PyQt6": qt, "PyQt6.QtCore": qt.QtCore}),
            patch.object(live, "_startup") as startup,
        ):
            live._queue_startup(org, parent, "request.json")
            startup.assert_not_called()
            org.onNextRefresh.assert_not_called()
            timer.call_args.args[1]()
            org.onNextRefresh.assert_called_once()
            callback, immediate = org.onNextRefresh.call_args.args
            self.assertTrue(immediate)
            startup.assert_not_called()
            callback()
            startup.assert_not_called()
            timer.call_args.args[1]()
            startup.assert_called_once_with(org, parent, "request.json")


class TestWorkflow(unittest.TestCase):
    def setUp(self):
        self.tree = TempTree(
            {
                "MO2/ModOrganizer.exe": "",
                "MO2/ModOrganizer.ini": "[General]\nselected_profile=Previous\n",
                "MO2/plugins/keybind_manager/original.txt": "previous plugin",
                "MO2/plugins/kbm_live_checks.py": "previous helper",
                "instance/profiles/Test/profile.ini": "",
            }
        )
        self.root = Path(self.tree.__enter__()).resolve()
        self.addCleanup(self.tree.__exit__, None, None, None)
        self.install = self.root / "MO2"
        self.ini = self.install / "ModOrganizer.ini"
        self.plugin = self.install / "plugins/keybind_manager"
        self.helper = self.install / "plugins/kbm_live_checks.py"
        self.args = Namespace(
            mo2_dir=self.install,
            instance_dir=self.root / "instance",
            instance="",
            profile="Test",
            profiles_dir=None,
            save="Test.ess",
            timeout=1,
        )
        self.report = {"run_id": "unique", "blockers": [], "cleanup": False}
        idle = patch.object(workflow, "_idle")
        self.idle = idle.start()
        self.addCleanup(idle.stop)

    def assert_original_install(self):
        self.assertEqual((self.plugin / "original.txt").read_text(), "previous plugin")
        self.assertEqual(list(self.plugin.iterdir()), [self.plugin / "original.txt"])
        self.assertEqual(self.helper.read_text(), "previous helper")
        self.assertFalse(list(self.install.glob(".kbm-live-backup-*")))

    def test_restores_install_on_success_and_failure(self):
        for fail in (False, True):
            with self.subTest(fail=fail):
                try:
                    with workflow._temporary_install(self.install, "abc", self.report):
                        self.assertEqual((self.plugin / "BUILD").read_text(), "abc\n")
                        self.assertNotEqual(self.helper.read_text(), "previous helper")
                        if fail:
                            raise workflow.WorkflowError("test failed")
                except workflow.WorkflowError:
                    self.assertTrue(fail)
                self.assert_original_install()
                self.assertTrue(self.report["installation_restored"])

    def test_deploy_failure_restores_prior_files(self):
        def deploy_partial(install, dry_run=False, **kwargs):
            if not dry_run:
                self.plugin.mkdir()
                (self.plugin / "partial").write_text("partial")
                raise workflow.WorkflowError("deploy error")

        with patch.object(workflow.deploy, "deploy", side_effect=deploy_partial):
            with self.assertRaisesRegex(workflow.WorkflowError, "deploy error"):
                with workflow._temporary_install(self.install, "abc", self.report):
                    self.fail("Deployment should fail")
        self.assert_original_install()

    def test_shared_install_refuses_existing_legacy_helper_before_mutation(self):
        source = Path(workflow.__file__).with_name("kbm_shared_live.py")
        with self.assertRaisesRegex(workflow.ConfigurationError, "kbm_live_checks.py"):
            with workflow._temporary_install(self.install, "abc", self.report, source):
                self.fail("Both live helpers could handle the same request")
        self.assert_original_install()
        self.assertFalse((self.helper.parent / source.name).exists())

    def test_legacy_install_refuses_existing_shared_helper_before_mutation(self):
        other_helper = self.helper.parent / "kbm_shared_live.py"
        other_helper.write_text("other helper")
        with self.assertRaisesRegex(workflow.ConfigurationError, "kbm_shared_live.py"):
            with workflow._temporary_install(self.install, "abc", self.report):
                self.fail("Both live helpers could handle the same request")
        self.assert_original_install()
        self.assertEqual(other_helper.read_text(), "other helper")

    def test_preexisting_session_stops_before_deployment(self):
        self.idle.side_effect = workflow.WorkflowError("MO2 is already running")
        with self.assertRaisesRegex(workflow.WorkflowError, "already running"):
            workflow.execute(self.args, self.report)
        self.assert_original_install()

    def test_execute_passes_requested_profile_save_and_verifies_after_restart(self):
        initial = {"settings": "before", "viewer": None}

        def launch(exe, instance, profile, request, directory, timeout):
            self.assertEqual(exe, self.install / "ModOrganizer.exe")
            self.assertEqual(profile, self.args.profile)
            self.assertEqual(request["target"]["instance"], str(self.args.instance_dir))
            self.ini.write_text("[General]\nselected_profile=Test\nother=keep\n")
            if request["phase"] == "run":
                self.assertEqual(request["save"], self.args.save)
                return {
                    "initial": initial,
                    "restored": True,
                    "blockers": [],
                    "save": "pass",
                    "categories": CATEGORIES,
                    "filtered_rescan": "pass",
                    **UNIFIED_EVIDENCE,
                    **SOURCE_EVIDENCE,
                }
            self.assertEqual(request["initial"], initial)
            return {"restored_after_restart": True, "blockers": []}

        with (
            patch.object(workflow.deploy, "get_build_id", return_value="abc"),
            patch.object(workflow, "_launch", side_effect=launch) as runner,
        ):
            workflow.execute(self.args, self.report)
        self.assertEqual(runner.call_count, 2)
        self.assert_original_install()
        self.assertIn("selected_profile=Previous", self.ini.read_text())
        self.assertIn("other=keep", self.ini.read_text())
        self.assertTrue(self.report["profile_restored"])
        self.report["cleanup"] = True
        self.assertTrue(workflow._successful(self.report, True))

    def test_missing_phase_report_is_a_failure(self):
        with patch.object(workflow.subprocess, "Popen") as popen:
            popen.return_value.wait.return_value = 0
            with self.assertRaisesRegex(workflow.EvidenceError, "No report"):
                workflow._launch(
                    self.install / "ModOrganizer.exe",
                    "",
                    "Test",
                    {"phase": "run", "run_id": "unique"},
                    self.root,
                    1,
                )
        self.assertEqual(popen.call_args.args[0][-4:], ["--instance", "", "--profile", "Test"])
        request = json.loads((self.root / "run-request.json").read_text())
        self.assertEqual(request["run_id"], "unique")

    def test_invalid_or_mismatched_phase_report_is_evidence_failure(self):
        for evidence in (
            "invalid json",
            "[]",
            '{"run_id":"other","phase":"run"}',
            '{"run_id":"unique","phase":"run"}',
        ):
            with self.subTest(evidence=evidence):
                (self.root / "run-result.json").write_text(evidence)
                with patch.object(workflow.subprocess, "Popen") as popen:
                    popen.return_value.wait.return_value = 0
                    with self.assertRaises(workflow.EvidenceError):
                        workflow._launch(
                            self.install / "ModOrganizer.exe",
                            "",
                            "Test",
                            {"phase": "run", "run_id": "unique"},
                            self.root,
                            1,
                        )

    def test_timeout_terminates_only_launched_process(self):
        with (
            patch.object(workflow.subprocess, "Popen") as popen,
            patch.object(workflow.subprocess, "run") as taskkill,
        ):
            process = popen.return_value
            process.wait.side_effect = [
                subprocess.TimeoutExpired("MO2", 1),
                subprocess.TimeoutExpired("MO2", 20),
                0,
            ]
            process.pid = 123
            with self.assertRaisesRegex(workflow.LaunchTimeout, "did not exit"):
                workflow._launch(
                    self.install / "ModOrganizer.exe",
                    "",
                    "Test",
                    {"phase": "run", "run_id": "unique"},
                    self.root,
                    1,
                )
            process.terminate.assert_called_once_with()
            taskkill.assert_called_once_with(
                ["taskkill.exe", "/PID", "123"], capture_output=True, timeout=15
            )

    def test_timeout_diagnostic_survives_failed_process_cleanup(self):
        with (
            patch.object(workflow.subprocess, "Popen") as popen,
            patch.object(workflow.subprocess, "run"),
        ):
            process = popen.return_value
            process.wait.side_effect = subprocess.TimeoutExpired("MO2", 1)
            process.terminate.side_effect = OSError("access denied")
            with self.assertRaisesRegex(workflow.LaunchTimeout, "did not exit.*access denied"):
                workflow._launch(
                    self.install / "ModOrganizer.exe",
                    "",
                    "Test",
                    {"phase": "run", "run_id": "unique"},
                    self.root,
                    1,
                )

    def _main(self, report_path, profile="Test"):
        with (
            patch.object(workflow, "_session_lock", return_value=nullcontext()),
            patch.object(workflow.sys, "platform", "win32"),
            patch.object(workflow.deploy, "get_build_id", return_value="abc"),
        ):
            code = workflow.main(
                [
                    "--mo2-dir",
                    str(self.install),
                    "--instance-dir",
                    str(self.root / "instance"),
                    "--profile",
                    profile,
                    "--save",
                    "Test.ess",
                    "--report",
                    str(report_path),
                ]
            )
        return code, json.loads(report_path.read_text(encoding="utf-8"))

    def test_run_and_both_cleanup_errors_are_reported_independently(self):
        def launch(*args):
            # Another MO2 session appeared and now prevents all cleanup.
            self.idle.side_effect = workflow.WorkflowError("MO2 is already running")
            raise workflow.LaunchTimeout("Primary launch timeout")

        with patch.object(workflow, "_launch", side_effect=launch):
            code, report = self._main(self.root / "report.json")
        backup = self.install / (".kbm-live-backup-" + report["run_id"])
        self.assertEqual(code, 4)
        self.assertEqual(report["exit_code"], code)
        self.assertFalse(report["passed"])
        self.assertFalse(report["installation_restored"])
        self.assertFalse(report["profile_restored"])
        self.assertFalse(report["cleanup"])
        self.assertIn("Primary launch timeout", report["blockers"])
        self.assertTrue(
            any(
                "Installation cleanup incomplete" in item and str(backup) in item
                for item in report["blockers"]
            )
        )
        self.assertTrue(
            any(
                "Profile cleanup incomplete" in item and "MO2 is already running" in item
                for item in report["blockers"]
            )
        )
        self.assertEqual((backup / "keybind_manager/original.txt").read_text(), "previous plugin")
        self.assertEqual((backup / "kbm_live_checks.py").read_text(), "previous helper")

    def test_main_exit_codes_cover_distinct_outcomes(self):
        initial = {"settings": "before", "viewer": None}
        good = {
            "initial": initial,
            "restored": True,
            "blockers": [],
            "save": "pass",
            "categories": CATEGORIES,
            "filtered_rescan": "pass",
            **UNIFIED_EVIDENCE,
            **SOURCE_EVIDENCE,
        }
        verify = {"restored_after_restart": True, "blockers": []}
        for name, expected, outcomes in (
            ("success", 0, [good, verify]),
            ("live", 1, [{**good, "blockers": ["Conflict owner failed"]}, verify]),
            ("evidence", 3, [workflow.EvidenceError("Unexpected report identity")]),
            ("incomplete", 3, [{**good, "categories": {}}, verify]),
            ("unified_missing", 3, [{k: v for k, v in good.items() if k != "inspector"}, verify]),
            ("layout_failed", 1, [{**good, "unified_layout_widths": [1800]}, verify]),
            ("source_missing", 3, [{k: v for k, v in good.items() if k != "source_saved"}, verify]),
            (
                "source_mismatch",
                1,
                [{**good, "source_saved": {**SOURCE_EVIDENCE["source_saved"], "rows": 9}}, verify],
            ),
            ("timeout", 4, [workflow.LaunchTimeout("MO2 did not exit")]),
        ):
            with self.subTest(name=name), patch.object(workflow, "_launch", side_effect=outcomes):
                code, report = self._main(self.root / (name + ".json"))
                self.assertEqual(code, expected)
                self.assertEqual(report["exit_code"], expected)
                self.assertEqual(report["passed"], expected == 0)
                self.assertTrue(report["cleanup"])
                self.assert_original_install()
        with patch.object(workflow, "_launch") as launch:
            code, report = self._main(self.root / "config.json", profile="missing")
            self.assertEqual(code, 2)
            self.assertEqual(report["exit_code"], 2)
            self.assertIn("Configured profile was not found", report["blockers"])
            launch.assert_not_called()
            self.assert_original_install()

    def test_required_save_and_restoration_must_be_proven(self):
        report = {
            "blockers": [],
            "cleanup": True,
            "run": {
                "blockers": [],
                "restored": True,
                "categories": CATEGORIES,
                "filtered_rescan": "pass",
                "save": "skip — no save selected",
            },
            "verify": {"blockers": [], "restored_after_restart": True},
        }
        self.assertTrue(workflow._successful(report, False))
        self.assertFalse(workflow._successful(report, True))
        report["run"]["save"] = "pass"
        self.assertTrue(workflow._successful(report, True))
        del report["run"]["categories"]
        self.assertFalse(workflow._successful(report, True))
        report["run"]["categories"] = CATEGORIES
        report["verify"]["restored_after_restart"] = False
        self.assertFalse(workflow._successful(report, True))

    def test_current_evidence_requires_unified_controls_and_both_widths(self):
        report = {
            "evidence_schema": 2,
            "blockers": [],
            "cleanup": True,
            "run": {
                "blockers": [],
                "restored": True,
                "categories": CATEGORIES,
                "filtered_rescan": "pass",
                "save": "pass",
            },
            "verify": {"blockers": [], "restored_after_restart": True},
        }
        self.assertFalse(workflow._successful(report, True))
        report["run"].update(UNIFIED_EVIDENCE)
        self.assertTrue(workflow._successful(report, True))
        report["run"]["unified_layout_widths"] = [1280]
        self.assertFalse(workflow._successful(report, True))

    def test_schema_three_requires_source_totals_for_each_requested_save_state(self):
        report = {
            "evidence_schema": 3,
            "blockers": [],
            "cleanup": True,
            "run": {
                "blockers": [],
                "restored": True,
                "categories": CATEGORIES,
                "filtered_rescan": "pass",
                "save": "pass",
                **UNIFIED_EVIDENCE,
            },
            "verify": {"blockers": [], "restored_after_restart": True},
        }
        self.assertFalse(workflow._successful(report, False))
        report["run"]["source_baseline"] = SOURCE_EVIDENCE["source_baseline"]
        self.assertTrue(workflow._successful(report, False))
        self.assertFalse(workflow._successful(report, True))
        report["run"]["source_saved"] = SOURCE_EVIDENCE["source_saved"]
        self.assertTrue(workflow._successful(report, True))
        report["run"]["source_saved"] = {**SOURCE_EVIDENCE["source_saved"], "saved_unbound": 2}
        self.assertFalse(workflow._successful(report, True))


class TestSharedWorkflow(unittest.TestCase):
    def setUp(self):
        self.root = Path(
            self.enterContext(
                TempTree(
                    {
                        "MO2/ModOrganizer.exe": "",
                        "MO2/ModOrganizer.ini": "[General]\nselected_profile=Previous\n",
                        "MO2/plugins/placeholder": "",
                        "instance/overwrite/SKSE/Plugins/KeybindManager/viewer.json": "viewer",
                        "instance/overwrite/SKSE/Plugins/KeybindManager/projection.json": "projection",
                        "instance/profiles/Test/saves/Test.ess": "save",
                        "support/placeholder": "",
                        "cache/placeholder": "",
                    }
                )
            )
        ).resolve()
        install = self.root / "MO2"
        self.ini = install / "ModOrganizer.ini"
        self.original_ini = self.ini.read_bytes()
        self.args = Namespace(
            mo2_dir=install,
            instance_dir=self.root / "instance",
            overwrite=self.root / "instance/overwrite",
            save=self.root / "instance/profiles/Test/saves/Test.ess",
            support=self.root / "support",
            renderer_cache=self.root / "cache",
            report=self.root / "reports/shared.json",
            instance="",
            profile="Test",
            timeout=1,
            reopen_only=False,
        )
        self.publication = self.args.overwrite / "SKSE/Plugins/KeybindManager/viewer.json"
        self.report = {"run_id": "unique", "blockers": []}
        self.enterContext(patch.object(workflow, "_idle"))
        self.enterContext(patch.object(workflow.deploy, "get_build_id", return_value="abc"))
        self.enterContext(patch.object(workflow, "_temporary_install", return_value=nullcontext()))

    def launch(self, exe, instance, profile, request, folder, timeout):
        self.ini.write_bytes(self.original_ini.replace(b"Previous", b"Test"))
        self.publication.write_text("temporary viewer")
        return {"blockers": []}

    def test_relative_report_resolves_evidence_before_launch(self):
        self.args.report = Path("reports/shared.json")
        with (
            chdir(self.root),
            patch.object(workflow, "_launch", side_effect=self.launch) as launch,
        ):
            shared.execute(self.args, self.report)
        expected = self.root / "reports/shared-evidence"
        self.assertEqual(launch.call_args.args[4], expected)
        self.assertEqual(Path(self.report["evidence"]), expected)
        self.assertTrue((expected / "initial.ini").is_file())

    def test_publication_failure_restores_profile_and_records_cleanup_error(self):
        with (
            patch.object(workflow, "_launch", side_effect=self.launch),
            patch.object(
                shared, "_restore_publications", side_effect=OSError("publication locked")
            ),
        ):
            shared.execute(self.args, self.report)
        self.assertEqual(self.ini.read_bytes(), self.original_ini)
        self.assertTrue(self.report["profile_restored"])
        self.assertTrue(self.report["preferences_unchanged"])
        self.assertTrue(self.report["saves_unchanged"])
        self.assertFalse(self.report.get("publication_restored"))
        self.assertTrue(any("publication locked" in blocker for blocker in self.report["blockers"]))
        self.assertEqual(self.publication.read_text(), "temporary viewer")
        self.assertEqual(
            (Path(self.report["evidence"]) / "publication-0.bak").read_text(), "viewer"
        )

    def test_profile_failure_preserves_publication_restoration_and_records_error(self):
        with (
            patch.object(workflow, "_launch", side_effect=self.launch),
            patch.object(workflow, "_restore_profile", side_effect=OSError("INI locked")),
        ):
            shared.execute(self.args, self.report)
        self.assertTrue(self.report["publication_restored"])
        self.assertEqual(self.publication.read_text(), "viewer")
        self.assertFalse(self.report.get("profile_restored"))
        self.assertTrue(any("INI locked" in blocker for blocker in self.report["blockers"]))

    def test_independent_cleanup_failures_are_both_recorded(self):
        with (
            patch.object(workflow, "_launch", side_effect=self.launch),
            patch.object(
                shared, "_restore_publications", side_effect=OSError("publication locked")
            ),
            patch.object(workflow, "_restore_profile", side_effect=OSError("INI locked")),
        ):
            shared.execute(self.args, self.report)
        self.assertTrue(any("publication locked" in blocker for blocker in self.report["blockers"]))
        self.assertTrue(any("INI locked" in blocker for blocker in self.report["blockers"]))

    def test_shared_completion_requires_retired_tools_and_both_publication_formats(self):
        def complete(_args, report):
            report.update(
                installation_restored=True,
                publication_restored=True,
                profile_restored=True,
                preferences_unchanged=True,
                saves_unchanged=True,
                run={
                    "preferences_reopened": True,
                    "reopened": True,
                    "browser_actions_absent": True,
                    "native_hover": True,
                    "source_open": True,
                    "native_inspector": True,
                    "source_location": True,
                    "native_editors": True,
                    "shortcut_preview": True,
                    "published": True,
                    "paired_publication": True,
                    "publication_invalidated": True,
                    "close_reopen_cycles": 3,
                },
            )
            if missing is not None:
                report["run"].pop(missing)

        for index, missing in enumerate(
            ("browser_actions_absent", "paired_publication", "publication_invalidated", None)
        ):
            report = self.root / f"result-{index}.json"
            argv = [
                "--mo2-dir",
                str(self.args.mo2_dir),
                "--instance-dir",
                str(self.args.instance_dir),
                "--overwrite",
                str(self.args.overwrite),
                "--save",
                str(self.args.save),
                "--support",
                str(self.args.support),
                "--renderer-cache",
                str(self.args.renderer_cache),
                "--profile",
                self.args.profile,
                "--report",
                str(report),
            ]
            with (
                self.subTest(missing=missing),
                patch.object(workflow, "_session_lock", return_value=nullcontext()),
                patch.object(shared, "execute", side_effect=complete),
            ):
                self.assertEqual(shared.main(argv), 0 if missing is None else 1)
                self.assertEqual(json.loads(report.read_bytes())["passed"], missing is None)

    def test_parity_mode_requires_actual_classic_comparison_or_retirement(self):
        for index, (flag, marker, present, expected) in enumerate(
            (
                ("--compare-classic", "classic_parity", False, 1),
                ("--compare-classic", "classic_parity", True, 0),
                ("--classic-retired", "classic_retired", False, 1),
                ("--classic-retired", "classic_retired", True, 0),
            )
        ):
            report_path = self.root / f"parity-{index}.json"
            argv = [
                "--mo2-dir",
                str(self.args.mo2_dir),
                "--instance-dir",
                str(self.args.instance_dir),
                "--overwrite",
                str(self.args.overwrite),
                "--save",
                str(self.args.save),
                "--support",
                str(self.args.support),
                "--renderer-cache",
                str(self.args.renderer_cache),
                "--profile",
                self.args.profile,
                "--report",
                str(report_path),
                flag,
            ]

            def complete(_args, report):
                report.update(
                    installation_restored=True,
                    publication_restored=True,
                    profile_restored=True,
                    preferences_unchanged=True,
                    saves_unchanged=True,
                    run={
                        "preferences_reopened": True,
                        "reopened": True,
                        "browser_actions_absent": True,
                        "native_hover": True,
                        "source_open": True,
                        "native_inspector": True,
                        "source_location": True,
                        "native_editors": True,
                        "shortcut_preview": True,
                        "published": True,
                        "paired_publication": True,
                        "publication_invalidated": True,
                        "shared_only_host": True,
                        "close_reopen_cycles": 3,
                        marker: present,
                    },
                )

            with (
                self.subTest(flag=flag, present=present),
                patch.object(workflow, "_session_lock", return_value=nullcontext()),
                patch.object(shared, "execute", side_effect=complete),
            ):
                try:
                    status = shared.main(argv)
                except SystemExit as exc:
                    self.fail(f"Live parity mode was not accepted: {exc}")
                self.assertEqual(status, expected)
