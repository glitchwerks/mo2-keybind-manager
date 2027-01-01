"""Test unattended MO2 workflow orchestration using synthetic hosts."""

import hashlib
import json
import stat
import subprocess
import unittest
import warnings
import zipfile
from argparse import Namespace
from contextlib import chdir, nullcontext
from pathlib import Path
from unittest.mock import patch

from tests.helpers import TempTree
from tools import live_mo2 as workflow
from tools import live_shared_mo2 as shared
from tools.package_plugin import build_zip


class TestWorkflow(unittest.TestCase):
    def setUp(self):
        self.tree = TempTree(
            {
                "MO2/ModOrganizer.exe": "",
                "MO2/ModOrganizer.ini": "[General]\nselected_profile=Previous\n",
                "MO2/plugins/keybind_manager/original.txt": "previous plugin",
                "MO2/plugins/kbm_shared_live.py": "previous helper",
                "instance/profiles/Test/profile.ini": "",
            }
        )
        self.root = Path(self.tree.__enter__()).resolve()
        self.addCleanup(self.tree.__exit__, None, None, None)
        self.install = self.root / "MO2"
        self.ini = self.install / "ModOrganizer.ini"
        self.plugin = self.install / "plugins/keybind_manager"
        self.helper = self.install / "plugins/kbm_shared_live.py"
        self.source = Path(workflow.__file__).with_name("kbm_shared_live.py")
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
                    with workflow._temporary_install(self.install, "abc", self.report, self.source):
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
                with workflow._temporary_install(self.install, "abc", self.report, self.source):
                    self.fail("Deployment should fail")
        self.assert_original_install()

    def test_candidate_archive_installs_exact_members_then_restores(self):
        archive = Path(build_zip(self.root))
        self.assertFalse(self.report.get("plugin_zip_verified"))
        with workflow._temporary_install(
            self.install, "abc", self.report, self.source, plugin_zip=archive
        ):
            with zipfile.ZipFile(archive) as candidate:
                for info in candidate.infolist():
                    relative = Path(info.filename).relative_to("keybind_manager")
                    self.assertEqual((self.plugin / relative).read_bytes(), candidate.read(info))
            self.assertEqual((self.plugin / "BUILD").read_text(), "abc\n")
            self.assertTrue(self.report["plugin_zip_verified"])
            self.assertEqual(
                self.report["plugin_zip_sha256"], hashlib.sha256(archive.read_bytes()).hexdigest()
            )
        self.assert_original_install()
        self.assertTrue(self.report["installation_restored"])

    def test_candidate_archive_rejects_bad_members_before_owned_install(self):
        archive = Path(build_zip(self.root))
        with zipfile.ZipFile(archive) as candidate:
            members = {info.filename: candidate.read(info) for info in candidate.infolist()}
        first = next(iter(members))
        for problem in ("unexpected", "traversal", "duplicate", "link", "missing", "changed"):
            with self.subTest(problem=problem):
                broken = self.root / f"{problem}.zip"
                with zipfile.ZipFile(broken, "w") as candidate:
                    for name, content in members.items():
                        if name == first:
                            if problem == "missing":
                                continue
                            if problem == "changed":
                                content += b"modified"
                            if problem == "link":
                                link = zipfile.ZipInfo(name)
                                link.create_system = 3
                                link.external_attr = (stat.S_IFLNK | 0o777) << 16
                                candidate.writestr(link, content)
                                continue
                        candidate.writestr(name, content)
                    if problem == "unexpected":
                        candidate.writestr("keybind_manager/BUILD", "foreign")
                    if problem == "traversal":
                        candidate.writestr("keybind_manager/../unexpected.txt", "unexpected")
                    if problem == "duplicate":
                        with warnings.catch_warnings():
                            warnings.simplefilter("ignore", UserWarning)
                            candidate.writestr(first, members[first])
                with self.assertRaisesRegex(workflow.ConfigurationError, "candidate ZIP"):
                    with workflow._temporary_install(
                        self.install, "abc", self.report, self.source, plugin_zip=broken
                    ):
                        self.fail("An invalid candidate archive was installed")
                self.assert_original_install()
                self.assertFalse(self.report.get("plugin_zip_verified"))

    def test_candidate_archive_restores_prior_installation_after_failure(self):
        archive = Path(build_zip(self.root))
        with self.assertRaisesRegex(workflow.WorkflowError, "test failed"):
            with workflow._temporary_install(
                self.install, "abc", self.report, self.source, plugin_zip=archive
            ):
                raise workflow.WorkflowError("test failed")
        self.assert_original_install()

    def test_shared_install_refuses_existing_legacy_helper_before_mutation(self):
        other_helper = self.helper.with_name("kbm_live_checks.py")
        other_helper.write_text("legacy helper")
        with self.assertRaisesRegex(workflow.ConfigurationError, "kbm_live_checks.py"):
            with workflow._temporary_install(self.install, "abc", self.report, self.source):
                self.fail("Both live helpers could handle the same request")
        self.assert_original_install()
        self.assertEqual(other_helper.read_text(), "legacy helper")

    def test_preexisting_session_stops_before_deployment(self):
        self.idle.side_effect = workflow.WorkflowError("MO2 is already running")
        with self.assertRaisesRegex(workflow.WorkflowError, "already running"):
            with workflow._temporary_install(self.install, "abc", self.report, self.source):
                self.fail("Deployment should not start")
        self.assert_original_install()

    def test_missing_phase_report_is_a_failure(self):
        exe = self.install / "ModOrganizer.exe"
        for instance, arguments in (("", []), ("Named", ["--instance", "Named"])):
            with (
                self.subTest(instance=instance),
                patch.object(workflow.subprocess, "Popen") as popen,
            ):
                popen.return_value.wait.return_value = 0
                with self.assertRaisesRegex(workflow.EvidenceError, "No report"):
                    workflow._launch(
                        exe,
                        instance,
                        "Test",
                        {"phase": "shared", "run_id": "unique"},
                        self.root,
                        1,
                    )
                self.assertEqual(
                    popen.call_args.args[0], [str(exe), *arguments, "--profile", "Test"]
                )
        request = json.loads((self.root / "shared-request.json").read_text())
        self.assertEqual(request["run_id"], "unique")

    def test_invalid_or_mismatched_phase_report_is_evidence_failure(self):
        for evidence in (
            "invalid json",
            "[]",
            '{"run_id":"other","phase":"shared"}',
            '{"run_id":"unique","phase":"shared"}',
        ):
            with self.subTest(evidence=evidence):
                (self.root / "shared-result.json").write_text(evidence)
                with patch.object(workflow.subprocess, "Popen") as popen:
                    popen.return_value.wait.return_value = 0
                    with self.assertRaises(workflow.EvidenceError):
                        workflow._launch(
                            self.install / "ModOrganizer.exe",
                            "",
                            "Test",
                            {"phase": "shared", "run_id": "unique"},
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
                    {"phase": "shared", "run_id": "unique"},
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
                    {"phase": "shared", "run_id": "unique"},
                    self.root,
                    1,
                )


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
            plugin_zip=None,
            restart_persistence=False,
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

    def test_restart_uses_two_distinct_owned_phases_and_restores_ini(self):
        self.args.restart_persistence = True
        self.args.plugin_zip = self.root / "candidate.zip"
        (self.args.mo2_dir / "portable.txt").touch()
        phases = []
        expected = {"grouping": "Mod", "device": "Mouse"}

        def launch(exe, instance, profile, request, folder, timeout):
            phases.append(request["phase"])
            if request["phase"] == "shared-persistence-write":
                self.ini.write_bytes(self.original_ini + b"Keybind%20Manager\\group_by=Mod\n")
                return {"blockers": [], "preferences_written": True, "expected": expected}
            if request["phase"] == "shared-persistence-read":
                self.assertEqual(request["expected"], expected)
                self.assertIn(b"group_by=Mod", self.ini.read_bytes())
                return {"blockers": [], "preferences_read": True}
            return self.launch(exe, instance, profile, request, folder, timeout)

        with patch.object(workflow, "_launch", side_effect=launch):
            shared.execute(self.args, self.report)
        self.assertEqual(phases, ["shared", "shared-persistence-write", "shared-persistence-read"])
        self.assertEqual(self.ini.read_bytes(), self.original_ini)
        self.assertTrue(self.report["restart_preferences_verified"])
        self.assertTrue(self.report["restart_ini_restored"])
        self.assertTrue(self.report["preferences_unchanged"])

    def test_restart_persistence_restores_ini_after_failed_read(self):
        self.args.restart_persistence = True
        self.args.plugin_zip = self.root / "candidate.zip"
        (self.args.mo2_dir / "portable.txt").touch()

        def launch(exe, instance, profile, request, folder, timeout):
            if request["phase"] == "shared-persistence-write":
                self.ini.write_bytes(self.original_ini + b"Keybind%20Manager\\group_by=Mod\n")
                return {
                    "blockers": [],
                    "preferences_written": True,
                    "expected": {"grouping": "Mod", "device": "Mouse"},
                }
            if request["phase"] == "shared-persistence-read":
                raise workflow.WorkflowError("restart failure")
            return self.launch(exe, instance, profile, request, folder, timeout)

        with patch.object(workflow, "_launch", side_effect=launch):
            with self.assertRaisesRegex(workflow.WorkflowError, "restart failure"):
                shared.execute(self.args, self.report)
        self.assertEqual(self.ini.read_bytes(), self.original_ini)
        self.assertTrue(self.report["restart_ini_restored"])
        self.assertFalse(self.report.get("restart_preferences_verified"))

    def test_restart_persistence_refuses_nonportable_host(self):
        self.args.restart_persistence = True
        self.args.plugin_zip = self.root / "candidate.zip"
        with self.assertRaisesRegex(workflow.ConfigurationError, "portable"):
            shared.execute(self.args, self.report)
        self.assertEqual(self.ini.read_bytes(), self.original_ini)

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
                    "classic_retired": True,
                    "shared_only_host": True,
                    "profile_browsing": True,
                    "save_browsing": True,
                    "source_open": True,
                    "native_inspector": True,
                    "source_location": True,
                    "native_editors": True,
                    "shortcut_preview": True,
                    "published": True,
                    "paired_publication": True,
                    "publication_invalidated": True,
                    "close_reopen_cycles": 3,
                    "runtime_verified": True,
                    "keyboard_focus": True,
                    "controlled_renderer_recovery": True,
                },
                plugin_zip_verified=True,
            )
            if missing is not None:
                if missing == "plugin_zip_verified":
                    report.pop(missing)
                else:
                    report["run"].pop(missing)

        for index, missing in enumerate(
            (
                "classic_retired",
                "shared_only_host",
                "browser_actions_absent",
                "paired_publication",
                "publication_invalidated",
                "plugin_zip_verified",
                "runtime_verified",
                "keyboard_focus",
                "controlled_renderer_recovery",
                None,
            )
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
                "--plugin-zip",
                str(self.root / "candidate.zip"),
            ]
            with (
                self.subTest(missing=missing),
                patch.object(workflow, "_session_lock", return_value=nullcontext()),
                patch.object(shared, "execute", side_effect=complete),
            ):
                self.assertEqual(shared.main(argv), 0 if missing is None else 1)
                self.assertEqual(json.loads(report.read_bytes())["passed"], missing is None)

    def test_parity_mode_requires_actual_retirement(self):
        for index, (flag, marker, present, expected) in enumerate(
            (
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
                        "profile_browsing": True,
                        "save_browsing": True,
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
