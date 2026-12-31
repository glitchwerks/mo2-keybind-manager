"""Exercise the developer tool on real dialogs without a live MO2 install."""

import json
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

from keybind_manager.model import BindStatus, CantRead, ScanResult
from tests import test_dialog as ui
from tests.helpers import TempTree, bind
from tests.test_plugin_defaults import BASE, plugin
from tests.test_save_keys import save_bytes
from tools import kbm_live_checks as live


class TestGenericSavedMetrics(unittest.TestCase):
    def test_source_metrics_count_only_winning_rows_and_explicit_clears(self):
        from keybind_manager.model import SetIn

        original = bind(1, 24, mod="Private owner")
        default = replace(original.source, kind="Quest script", set_in=SetIn.PLUGIN_DEFAULT)
        source = replace(original.source, kind="Skyrim save", set_in=SetIn.SAVE)
        rows = [
            replace(original, source=source, layers=(default,)),
            replace(original, id=2, chord=None, status=BindStatus.UNBOUND, source=source),
            replace(
                original,
                id=3,
                source=replace(original.source, kind="Papyrus JSON keymap", set_in=SetIn.MOD_FILE),
                layers=(source,),
            ),
        ]
        metrics = live._source_metrics(ScanResult(rows, [], {}))
        self.assertEqual(
            metrics,
            {
                "rows": 3,
                "by_source": {"Papyrus JSON keymap": 1, "Skyrim save": 2},
                "by_set_in": {"Mod file": 1, "Save game": 2},
                "saved_unbound": 1,
            },
        )
        self.assertNotIn("Private", json.dumps(metrics))

    def test_sanitized_metrics_include_all_sources_and_distinct_owners(self):
        def row(id, kind, code, mod, status=BindStatus.SET_IN_GAME):
            b = bind(id, code, mod=mod, status=status)
            return replace(b, source=replace(b.source, kind=kind))

        rows = [
            row(1, "Papyrus keymap", 24, "Private A"),
            row(2, "Papyrus keymap", None, "Private A", BindStatus.UNBOUND),
            row(3, "Papyrus JSON keymap", 25, "Private A"),
            row(4, "MCM saved keymap", 26, "Private B"),
            row(5, "MCM keymap", 27, "Private C"),
        ]
        result = ScanResult(
            rows,
            [],
            {},
            cant_read=[
                CantRead("Private A", "Partial", partial=True),
                CantRead("Private C", "Partial", partial=True),
                CantRead("Private B", "Unknown"),
            ],
        )
        metrics = live._generic_saved_metrics(result)
        self.assertEqual(
            metrics,
            {
                "by_kind": {
                    "Papyrus keymap": {"rows": 2, "assigned": 1, "unbound": 1, "owners": 1},
                    "Papyrus JSON keymap": {"rows": 1, "assigned": 1, "unbound": 0, "owners": 1},
                    "MCM saved keymap": {"rows": 1, "assigned": 1, "unbound": 0, "owners": 1},
                },
                "rows": 4,
                "owners": 2,
                "partial_owners": 1,
            },
        )
        self.assertNotIn("Private", json.dumps(metrics))


@unittest.skipIf(ui.QApplication is None, "PyQt6 not available")
class TestLiveChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ui.QApplication.instance() or ui.QApplication([])

    def setUp(self):
        self.target = live.Target("Test MO2", "Synthetic", "1.5.0", "")
        self.settings = {
            "excluded_mods": "Wheeler\nAbsent",
            "hidden_contexts": "Menu Mode",
            "assume_defaults": "1",
            "device": "Keyboard",
            "group_by": "Mod",
            "modifiers": "shift",
            "key_filter": ["G"],
            "source_filters": ["MCM keymap"],
            "set_in_filters": ["Mod default"],
        }
        self.initial = deepcopy(self.settings)
        self.opened = []

    def make(self, store):
        self.opened.append(store)
        return ui.KeybindDialog(
            lambda: ui.DirVfs(ui.GOLDEN), "Synthetic", store, version="1.5.0", saves=lambda: []
        )

    def run_live(self, **overrides):
        args = dict(
            target=self.target,
            identify=lambda: self.target,
            read=lambda: self.settings,
            make=self.make,
        )
        return live.run(**{**args, **overrides})

    def test_host_without_qt_test(self):
        import sys
        from unittest.mock import patch

        # MO2 may ship the Python binding without Qt6Test.dll.
        with patch.dict(sys.modules, {"PyQt6.QtTest": None}):
            report = self.run_live()
        self.assertEqual(report["blockers"], [])
        self.assertEqual(report["conflict_owner"], "pass")
        self.assertTrue(report["restored"])

    def test_real_dialog_baseline_and_isolated_reopen(self):
        report = self.run_live()
        self.assertEqual(report["blockers"], [])
        self.assertEqual(report["initial_scan"], "pass")
        self.assertEqual(report["baseline"]["binds"], 19)
        self.assertEqual(report["generic_saved_baseline"], "pass")
        self.assertEqual(report["table_group_folds"], "pass")
        self.assertEqual(report.get("key_group_presentation"), "pass")
        self.assertEqual(report["dense_conflict_headers"], "pass")
        self.assertEqual(report["group_header_widths"], [1280, 1800])
        self.assertGreaterEqual(report["conflict_key_groups"], 2)
        self.assertEqual(report["baseline"]["conflict_binds"], 9)
        self.assertEqual(report["categories"]["conflicts"], 9)
        self.assertEqual(report["unified_filters"], "pass")
        self.assertEqual(report["unified_layout_widths"], [1280, 1800])
        self.assertEqual(report["inspector"], "pass")
        self.assertGreater(report["scope_rows"], 0)
        self.assertEqual(
            report["source_baseline"]["by_source"],
            {
                "MCM hotkey": 3,
                "MCM keymap": 5,
                "SKSE plugin": 6,
                "controlmap.txt": 5,
            },
        )
        self.assertEqual(
            report["source_baseline"]["by_set_in"],
            {
                "Mod default": 3,
                "Mod file": 10,
                "Overwrite": 6,
            },
        )
        self.assertEqual(report["source_baseline"]["status"], "pass")
        self.assertEqual(report["filtered_rescan"], "pass")
        self.assertEqual(report["conflict_owner"], "pass")
        self.assertTrue(report["restored"])
        self.assertIn("skip", report["save"])
        self.assertIn("skip", report["owner"])
        self.assertEqual(self.settings, self.initial)
        self.assertGreaterEqual(len(self.opened), 3)
        self.assertNotIn("Wheeler", json.dumps(report))
        self.assertNotIn(ui.GOLDEN, json.dumps(report))

    def test_startup_check_detects_main_interface_exposed_before_scan(self):
        def make(store):
            d = self.make(store)
            d._pages.setCurrentWidget(d._main_page)
            return d

        report = self.run_live(make=make)
        self.assertTrue(report["blockers"])
        self.assertIn("Initial scan page exposes the main interface", report["blockers"][0])
        self.assertNotIn("initial_scan", report)

    def test_instance_identity_is_independent_of_the_plugin_installation(self) -> None:
        """Guard the selected instance even when two hosts share an executable."""
        from unittest.mock import Mock, patch

        from PyQt6.QtCore import QCoreApplication

        with TempTree({"install/ModOrganizer.exe": "", "instance/profile.ini": ""}) as root:
            install = Path(root, "install")
            instance = Path(root, "instance").resolve()
            org = Mock()
            org.basePath.return_value = str(instance)
            org.profileName.return_value = org.profile.return_value.name.return_value = "Test"
            plugin_tools = Mock()
            plugin_tools.__file__ = str(install / "plugins/keybind_manager/plugin_tools.py")
            plugin_tools.VERSION.canonicalString.return_value = "1.5.0"
            with (
                patch.object(
                    QCoreApplication,
                    "applicationFilePath",
                    return_value=str(install / "ModOrganizer.exe"),
                ),
                patch("keybind_manager.plugin_tools", plugin_tools, create=True),
            ):
                target = live._target(org)
                self.assertEqual(target.instance, str(instance))
                org.basePath.return_value = root
                report = self.run_live(target=target, identify=lambda: live._target(org))
                self.assertTrue(report["blockers"])
                self.assertEqual(self.opened, [])
                for invalid in (".", str(instance / "missing")):
                    org.basePath.return_value = invalid
                    with self.assertRaises(live.CheckFailed):
                        live._target(org)
                org.basePath.return_value = str(instance)
                plugin_tools.__file__ = str(instance / "plugins/keybind_manager/plugin_tools.py")
                with self.assertRaises(live.CheckFailed):
                    live._target(org)

    def test_changed_instance_profile_or_build_aborts_before_scan(self):
        for field in ("instance", "profile", "version", "build"):
            with self.subTest(field=field):
                changed = self.target._replace(**{field: "unexpected"})
                report = self.run_live(identify=lambda: changed)
                self.assertTrue(report["blockers"])
                self.assertFalse(report["restored"])
        self.assertEqual(self.opened, [])

    def test_profile_changed_during_scan_prevents_reopen_on_wrong_profile(self):
        def identify():
            if self.opened:
                return self.target._replace(profile="Changed")
            return self.target

        report = self.run_live(identify=identify)
        self.assertEqual(len(self.opened), 1)
        self.assertFalse(report["restored"])
        self.assertEqual(len(report["blockers"]), 2)
        self.assertEqual(self.settings, self.initial)

    def test_failure_discards_private_edits_and_reopens(self):
        def broken(store):
            if len(self.opened) == 1:
                self.opened.append(store)
                store.set("excluded_mods", "changed")
                raise RuntimeError("sensitive save path")
            return self.make(store)

        report = self.run_live(make=broken)
        self.assertTrue(report["blockers"])
        self.assertTrue(report["restored"])
        self.assertEqual(len(self.opened), 3)
        self.assertEqual(self.settings, self.initial)
        self.assertNotIn("sensitive", json.dumps(report))

    def test_external_change_blocks_restoration_without_overwriting_it(self):
        def changed(store):
            dialog = self.make(store)
            if len(self.opened) == 2:
                self.settings["device"] = "Mouse"
            return dialog

        report = self.run_live(make=changed)
        self.assertFalse(report["restored"])
        self.assertTrue(report["blockers"])
        self.assertEqual(self.settings["device"], "Mouse")

    def test_selected_save_replaces_default_without_writes(self):
        files = {
            BASE: plugin(),
            "private.ess": save_bytes(24),
            "other-private.ess": save_bytes(33),
            "other-private.skse": b"This co-save is previewed for presence only",
            "mods/OAR/SKSE/Plugins/OpenAnimationReplacer.ini": "[UI]\nbEnableUI = true\nuToggleUIKey = 24\n"
            "uToggleUIKeyShift = 1\nuToggleUIKeyCtrl = 0\n"
            "uToggleUIKeyAlt = 0\n",
        }
        with TempTree(files) as root:
            path = Path(root, "private.ess")
            other = Path(root, "other-private.ess")

            def make(store):
                return ui.KeybindDialog(
                    lambda: ui.DirVfs(root, load_order=("OBody.esp",)),
                    "Synthetic",
                    store,
                    version="1.5.0",
                    saves=lambda: [str(path), str(other)],
                )

            report = self.run_live(make=make, save=str(path))
            self.assertEqual(report["blockers"], [])
            self.assertEqual(report["save"], "pass")
            self.assertEqual(report["generic_saved_baseline"], "pass")
            self.assertEqual(report["generic_saved_clear"], "pass")
            self.assertIn("save_browser", report)
            browser = report["save_browser"]
            self.assertEqual(browser["listed"], 2)
            self.assertEqual(browser["cancel"], "pass")
            self.assertEqual(browser["filter"], "pass")
            self.assertEqual(browser["refresh"], "pass")
            self.assertEqual(browser["select"], "pass")
            self.assertEqual(browser["clear"], "pass")
            self.assertEqual(
                browser["selected_preview"], {"metadata": True, "thumbnail": True, "cosave": False}
            )
            self.assertEqual(
                browser["additional_preview"],
                {"metadata": True, "thumbnail": True, "cosave": True},
            )
            self.assertEqual(report["generic_saved"]["rows"], 0)
            self.assertEqual(report["source_saved"]["by_source"]["Skyrim save"], 1)
            self.assertEqual(report["source_saved"]["by_set_in"]["Save game"], 1)
            self.assertEqual(report["source_saved"]["saved_unbound"], 0)
            self.assertEqual(report["source_saved"]["status"], "pass")
            self.assertEqual(report["source_saved"]["save_clear"], "pass")
            self.assertGreaterEqual(report["assumed"], 1)
            self.assertEqual(report["replaced_defaults"], 1)
            self.assertGreaterEqual(report["saved_overlaps"], 1)
            self.assertEqual(report["overlap"], "pass")
            self.assertEqual(report["owner"], "pass")
            self.assertTrue(report["restored"])
            self.assertNotIn("private.ess", json.dumps(report))
            self.assertEqual(path.read_bytes(), files["private.ess"])
            self.assertEqual(other.read_bytes(), files["other-private.ess"])
            self.assertEqual(other.with_suffix(".skse").read_bytes(), files["other-private.skse"])

    def test_selected_save_source_evidence_includes_explicit_clear(self):
        files = {
            BASE: plugin(),
            "clear-private.ess": save_bytes(-1),
            "mods/Map/Interface/Controls/PC/controlmap.txt": "Jump\t0x39\t0xff\t0xff\t1\t0\t0\t0x8\n",
        }
        with TempTree(files) as root:
            path = Path(root, "clear-private.ess")

            def make(store):
                return ui.KeybindDialog(
                    lambda: ui.DirVfs(root, load_order=("OBody.esp",)),
                    "Synthetic",
                    store,
                    version="1.5.0",
                    saves=lambda: [str(path)],
                )

            report = self.run_live(make=make, save=str(path))
            self.assertEqual(report["blockers"], [])
            self.assertEqual(report["source_saved"]["saved_unbound"], 1)
            self.assertEqual(report["source_saved"]["by_set_in"]["Save game"], 1)
            self.assertEqual(report["source_saved"]["save_clear"], "pass")
            self.assertEqual(report["source_saved"]["status"], "pass")
            self.assertEqual(path.read_bytes(), files["clear-private.ess"])

    def test_disappearing_save_never_falls_back_to_another(self):
        report = self.run_live(save="missing.ess")
        self.assertTrue(report["blockers"])
        self.assertTrue(report["restored"])
        self.assertNotEqual(report["save"], "pass")

    def test_cancellation_does_not_read_settings_or_run(self):
        from unittest.mock import Mock, patch

        from PyQt6.QtWidgets import QMessageBox

        org = Mock()
        with (
            patch.object(live, "_target", return_value=self.target),
            patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No),
            patch.object(live, "run") as runner,
        ):
            live.display(org, None)
        org.persistent.assert_not_called()
        runner.assert_not_called()

    def test_host_wiring_uses_private_dialog_and_selected_save_only(self):
        from unittest.mock import Mock, patch

        from PyQt6.QtWidgets import QInputDialog, QMessageBox

        with TempTree({BASE: plugin(), "private.ess": save_bytes(24)}) as root:
            org = Mock()
            org.persistent.side_effect = lambda _, key, default: self.settings.get(key, default)
            target = self.target._replace(instance=root)
            path = str(Path(root, "private.ess"))
            with (
                patch.object(live, "_target", return_value=target),
                patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes),
                patch.object(QInputDialog, "getItem", side_effect=lambda *a: (a[3][1], True)),
                patch.object(QMessageBox, "information"),
                patch.object(QMessageBox, "warning") as warning,
                patch("keybind_manager.vfs.profile_saves", return_value=[path]),
                patch(
                    "keybind_manager.vfs.OrganizerVfs",
                    return_value=ui.DirVfs(root, load_order=("OBody.esp",)),
                ),
            ):
                live.display(org, None)
            org.setPersistent.assert_not_called()
            warning.assert_not_called()
            (output,) = Path(root, "logs").glob("kbm-live-*.json")
            data = json.loads(output.read_text(encoding="utf-8"))
            self.assertTrue(data["restored"])
            self.assertEqual(data["save"], "pass")
            self.assertNotIn(root, json.dumps(data))

    def test_closing_mid_scan_cannot_count_as_success(self):
        from unittest.mock import Mock

        d = Mock()
        d.isVisible.return_value = False
        with self.assertRaisesRegex(live.CheckFailed, "closed"):
            live._wait(d)
        with self.assertRaisesRegex(live.CheckFailed, "timed out"):
            live._wait(d, timeout=0)
