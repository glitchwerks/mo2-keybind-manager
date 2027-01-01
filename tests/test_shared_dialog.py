"""Exercise the desktop scanner through stamped native requests."""

import os
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtCore import QCoreApplication, QEvent, pyqtSignal
    from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget
except ImportError:
    if os.environ.get("REQUIRE_QT"):
        raise
    QApplication = None

from .test_dialog import GOLDEN, MemoryStore, wait_for

if QApplication is not None:
    from keybind_manager.projection_host import HostRequestError
    from keybind_manager.ui.shared_dialog import SharedKeybindDialog
    from keybind_manager.vfs import DirVfs

    class FakeWebHost(QWidget):
        ready = pyqtSignal()
        failed = pyqtSignal(str)

        def __init__(self, runtime, dispatch, parent=None):
            super().__init__(parent)
            self.dispatch = dispatch
            self.messages = []
            self.replies = []
            self.closed = False

        def publish(self, envelope):
            self.messages.append(envelope)

        def reply(self, request_id, result=None, error=""):
            self.replies.append((request_id, result, error))

        def shutdown(self):
            self.closed = True


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestSharedDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def open(self, store=None, root=GOLDEN, load_order=(), **kwargs):
        self.profile = "Test profile"
        dialog = SharedKeybindDialog(
            lambda: DirVfs(root, load_order=load_order),
            self.profile,
            store or MemoryStore(),
            runtime=object(),
            current_profile=lambda: self.profile,
            web_host_factory=FakeWebHost,
            **kwargs,
        )
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.reject)
        wait_for(lambda: dialog.web.messages and not dialog._scan_active, "first host scan")
        return dialog

    def request(self, env, operation, id="request-1", **fields):
        return {**env["stamp"], "operation": operation, "requestId": id, **fields}

    def test_first_scan_projects_visible_rows_and_opaque_handles(self):
        dialog = self.open()
        env = dialog.web.messages[-1]
        self.assertEqual(env["snapshot"]["generation"], env["stamp"]["generation"])
        self.assertEqual(len(env["snapshot"]["rows"]), len(dialog.result.binds))
        self.assertEqual(len(env["handles"]), len(dialog.result.binds))
        self.assertIs(dialog._pages.currentWidget(), dialog.web)
        self.assertNotIn("rowHandle", str(env["snapshot"]))

    def test_shared_tools_omit_external_browser_actions_and_keep_publication(self):
        publish = Mock()
        dialog = self.open(publish_viewer=publish)
        env = dialog.web.messages[-1]
        self.assertNotIn("openBrowser", env["capabilities"])
        self.assertNotIn("exportHtml", env["capabilities"])
        for operation in ("openBrowser", "exportHtml"):
            with self.assertRaises(HostRequestError):
                dialog.web.dispatch(self.request(env, operation, id=operation))
        self.assertTrue(env["capabilities"]["publish"])
        with patch.object(QMessageBox, "information"):
            dialog.web.dispatch(self.request(env, "publish"))
        publish.assert_called_once()

    def test_assumed_defaults_invalidates_previous_handle(self):
        dialog = self.open()
        old = dialog.web.messages[-1]
        new = dialog.web.dispatch(self.request(old, "setAssumedDefaults", assumeDefaults=True))
        self.assertTrue(new["snapshot"]["assumeDefaults"])
        self.assertGreater(new["stamp"]["generation"], old["stamp"]["generation"])
        with self.assertRaises(HostRequestError):
            dialog.web.dispatch(
                self.request(
                    old, "inspect", rowHandle=next(iter(old["handles"].values()))["rowHandle"]
                )
            )

    def test_rescan_rejects_requests_until_async_reply(self):
        dialog = self.open()
        old = dialog.web.messages[-1]
        self.assertIsNone(dialog.web.dispatch(self.request(old, "rescan")))
        with self.assertRaises(HostRequestError):
            dialog.web.dispatch(
                self.request(
                    old,
                    "inspect",
                    "request-2",
                    rowHandle=next(iter(old["handles"].values()))["rowHandle"],
                )
            )
        wait_for(lambda: dialog.web.replies, "rescan reply")
        request_id, new, error = dialog.web.replies[-1]
        self.assertEqual(request_id, "request-1")
        self.assertFalse(error)
        self.assertGreater(new["stamp"]["generation"], old["stamp"]["generation"])

    def test_profile_switch_rejects_native_operation(self):
        dialog = self.open()
        env = dialog.web.messages[-1]
        self.profile = "Other profile"
        with self.assertRaises(HostRequestError):
            dialog.web.dispatch(self.request(env, "rescan"))
        self.assertFalse(dialog._scan_active)

    def test_inspect_copy_path_and_unexpected_path_rejection(self):
        dialog = self.open()
        env = dialog.web.messages[-1]
        row = next(row for row in dialog.result.binds if row.source.real_path)
        handles = env["handles"][row.id]
        result = dialog.web.dispatch(self.request(env, "inspect", rowHandle=handles["rowHandle"]))
        self.assertIn(row.source.setting, result["details"])
        copy = self.request(
            env,
            "copyPath",
            id="copy",
            rowHandle=handles["rowHandle"],
            sourceHandle=handles["sourceHandles"][0]["sourceHandle"],
        )
        dialog.web.dispatch(copy)
        self.assertEqual(self.app.clipboard().text(), row.source.real_path)
        with self.assertRaises(HostRequestError):
            dialog.web.dispatch({**copy, "requestId": "untrusted", "path": "unexpected"})

    def test_browse_preferences_migrate_and_round_trip(self):
        store = MemoryStore({"group_by": "Mod", "device": "Mouse", "key_filter": ["E"]})
        dialog = self.open(store)
        env = dialog.web.messages[-1]
        prefs = env["preferences"]
        self.assertEqual(prefs["grouping"], "Mod")
        self.assertEqual(prefs["facets"]["devices"], ["Mouse"])
        prefs["grouping"] = "None"
        dialog.web.dispatch(self.request(env, "saveBrowsePreferences", preferences=prefs))
        dialog.reject()
        self.assertEqual(store.data["group_by"], "None")
        reopened = self.open(store)
        self.assertEqual(reopened.web.messages[-1]["preferences"]["grouping"], "None")

    def test_partial_shared_construction_releases_parented_dialog(self):
        for failure in ("preferences", "web host", "profile timer"):
            with self.subTest(failure=failure):
                parent = QWidget()
                self.addCleanup(parent.deleteLater)
                factory = (
                    Mock(side_effect=RuntimeError(failure))
                    if failure == "web host"
                    else Mock(side_effect=FakeWebHost)
                )
                context = (
                    patch.object(
                        SharedKeybindDialog, "_load_preferences", side_effect=RuntimeError(failure)
                    )
                    if failure == "preferences"
                    else patch(
                        "keybind_manager.ui.shared_dialog.QTimer", side_effect=RuntimeError(failure)
                    )
                    if failure == "profile timer"
                    else nullcontext()
                )
                with context, self.assertRaisesRegex(RuntimeError, failure):
                    SharedKeybindDialog(
                        lambda: DirVfs(GOLDEN),
                        "Test profile",
                        MemoryStore(),
                        parent,
                        runtime=object(),
                        current_profile=lambda: "Test profile",
                        web_host_factory=factory,
                    )
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.assertEqual(parent.findChildren(SharedKeybindDialog), [])

    def test_classic_modifier_preferences_use_shared_chip_values(self):
        for classic, canonical in (("shift", "Shift"), ("none", "None")):
            with self.subTest(modifier=classic):
                store = MemoryStore({"modifiers": classic})
                dialog = self.open(store)
                env = dialog.web.messages[-1]
                prefs = env["preferences"]
                self.assertEqual(prefs["facets"]["modifiers"], [canonical])
                prefs["facets"]["modifiers"].remove(canonical)
                dialog.web.dispatch(self.request(env, "saveBrowsePreferences", preferences=prefs))
                dialog.reject()
                self.assertEqual(store.data["modifiers"], "")
                reopened = self.open(store)
                self.assertEqual(
                    reopened.web.messages[-1]["preferences"]["facets"]["modifiers"], []
                )

    def test_renderer_fallback_transfers_and_preserves_shared_preferences(self):
        store = MemoryStore({"group_by": "Key", "device": "Keyboard"})
        dialog = self.open(store)
        env = dialog.web.messages[-1]
        prefs = env["preferences"]
        prefs.update(grouping="Mod", sort="setIn", descending=True)
        available = env["snapshot"]["facets"]
        source = available["sources"][0]["label"]
        set_in = available["setIns"][0]["label"]
        group = available["keyGroups"][0]["label"]
        prefs["facets"].update(
            devices=["Mouse"],
            keys=["E"],
            modifiers=["Shift"],
            sources=[source],
            setIns=[set_in],
            keyGroups=[group],
        )
        dialog.web.dispatch(self.request(env, "saveBrowsePreferences", preferences=prefs))

        dialog._web_failed("Synthetic renderer failure")
        for warning in dialog.findChildren(QMessageBox):
            warning.reject()
        self.assertIs(dialog._pages.currentWidget(), dialog._main_page)
        self.assertEqual(dialog.grouping.currentText(), "Mod")
        self.assertEqual(dialog.devices, {"Mouse"})
        self.assertEqual(dialog.key_filter, {"E"})
        self.assertEqual(dialog.modifiers, {"shift"})
        self.assertEqual(dialog.sources, {source})
        self.assertEqual(dialog.set_ins, {set_in})
        self.assertEqual(dialog.key_groups, {group})
        self.assertEqual(dialog._sort_col, "set_in")
        self.assertTrue(dialog._descending)
        dialog.reject()

        self.assertEqual(store.data["group_by"], "Mod")
        self.assertEqual(store.data["device"], "Mouse")
        reopened = self.open(store)
        self.assertEqual(reopened.web.messages[-1]["preferences"], prefs)

    def test_failed_refresh_withdraws_native_handles_and_allows_retry(self):
        dialog = self.open()
        old = dialog.web.messages[-1]
        with patch.object(dialog, "_vfs_source", side_effect=OSError("fixture unavailable")):
            dialog.web.dispatch(self.request(old, "rescan"))
        failure = dialog.web.messages[-1]
        self.assertIsNone(failure["snapshot"])
        self.assertEqual(failure["handles"], {})
        self.assertTrue(failure["error"])
        self.assertTrue(failure["capabilities"]["rescan"])
        self.assertFalse(failure["capabilities"]["openSource"])
        self.assertIn("fixture unavailable", dialog.web.replies[-1][2])
        dialog.web.dispatch(self.request(failure, "rescan", "retry"))
        wait_for(lambda: dialog.web.replies[-1][0] == "retry", "retry reply")
        self.assertIsNotNone(dialog.web.replies[-1][1]["snapshot"])

    def test_visibility_changes_publish_new_generation_and_remove_hidden_handles(self):
        dialog = self.open()
        old = dialog.web.messages[-1]
        hidden = next(iter(dialog.result.binds)).context
        dialog.set_hidden({hidden})
        new = dialog.web.messages[-1]
        self.assertGreater(new["stamp"]["generation"], old["stamp"]["generation"])
        self.assertTrue(all(bind.context != hidden for bind in dialog.result.binds))
        self.assertEqual(set(new["handles"]), {bind.id for bind in dialog.result.binds})

    def test_context_overrides_publish_new_generation(self):
        dialog = self.open()
        old = dialog.web.messages[-1]
        row = next(iter(dialog.result.binds))
        changed = "Gameplay" if row.context != "Gameplay" else "Global"
        dialog.set_bind_override(row.stable_key, changed)
        new = dialog.web.messages[-1]
        self.assertGreater(new["stamp"]["generation"], old["stamp"]["generation"])
        self.assertTrue(
            any(
                bind.stable_key == row.stable_key and bind.context == changed
                for bind in dialog.result.binds
            )
        )

    def test_initial_scan_failure_is_recoverable(self):
        with patch(
            "keybind_manager.ui.native_host.capture", side_effect=OSError("fixture unavailable")
        ):
            dialog = self.open()
        first = dialog.web.messages[-1]
        self.assertIsNone(first["snapshot"])
        self.assertTrue(first["error"])
        self.assertTrue(first["capabilities"]["rescan"])
        dialog.web.dispatch(self.request(first, "rescan"))
        wait_for(lambda: dialog.web.replies, "initial scan retry")
        self.assertTrue(dialog.web.replies[-1][1]["snapshot"]["rows"])

    def test_initial_scan_failure_remains_recoverable_after_renderer_fallback(self):
        with patch(
            "keybind_manager.ui.native_host.capture", side_effect=OSError("fixture unavailable")
        ):
            dialog = self.open()

        dialog._web_failed("Synthetic renderer failure")
        for warning in dialog.findChildren(QMessageBox):
            warning.reject()
        self.assertIs(dialog._pages.currentWidget(), dialog._initial_page)
        self.assertIn("fixture unavailable", dialog.initial_status.text())
        self.assertTrue(dialog.initial_progress.isHidden())
        self.assertFalse(dialog.retry_btn.isHidden())
        self.assertTrue(dialog.retry_btn.isEnabled())

        dialog.retry_btn.click()
        self.assertTrue(dialog.retry_btn.isHidden())
        self.assertFalse(dialog.initial_progress.isHidden())
        wait_for(lambda: not dialog._scan_active, "classic initial scan retry")
        self.assertIs(dialog._pages.currentWidget(), dialog._main_page)
        self.assertTrue(dialog.result.binds)

    def test_renderer_fallback_during_initial_scan_keeps_progress_until_results(self):
        from keybind_manager.ui.native_host import capture

        dialog = SharedKeybindDialog(
            lambda: DirVfs(GOLDEN),
            "Test profile",
            MemoryStore(),
            runtime=object(),
            current_profile=lambda: "Test profile",
            web_host_factory=FakeWebHost,
        )
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.reject)

        def capture_with_fallback(*args, **kwargs):
            dialog._web_failed("Synthetic renderer failure")
            for warning in dialog.findChildren(QMessageBox):
                warning.reject()
            self.assertIs(dialog._pages.currentWidget(), dialog._initial_page)
            self.assertEqual(dialog.initial_status.text(), "Scanning…")
            self.assertFalse(dialog.initial_progress.isHidden())
            self.assertTrue(dialog.retry_btn.isHidden())
            return capture(*args, **kwargs)

        with patch("keybind_manager.ui.native_host.capture", side_effect=capture_with_fallback):
            wait_for(lambda: dialog._full is not None and not dialog._scan_active, "classic scan")
        self.assertIs(dialog._pages.currentWidget(), dialog._main_page)
        self.assertTrue(dialog.result.binds)

    def test_profile_switch_prevents_vfs_capture_even_after_reentrant_events(self):
        dialog = self.open()
        env = dialog.web.messages[-1]
        with patch(
            "keybind_manager.ui.native_host.QGuiApplication.processEvents",
            side_effect=lambda: setattr(self, "profile", "Other profile"),
        ):
            dialog.web.dispatch(self.request(env, "rescan"))
        self.assertIsNone(dialog._bridge)
        self.assertFalse(dialog._scan_active)
        self.assertIn("Profile changed", dialog.web.replies[-1][2])

    def test_native_save_picker_accept_cancel_clear_and_revision_check(self):
        from .helpers import TempTree
        from .test_plugin_defaults import BASE, plugin
        from .test_save_keys import save_bytes

        with TempTree({BASE: plugin(), "saves/Hero.ess": save_bytes()}) as root:
            path = str(Path(root, "saves/Hero.ess"))
            dialog = self.open(root=root, load_order=("OBody.esp",), saves=lambda: [path])
            initial = dialog.web.messages[-1]
            dialog.web.dispatch(self.request(initial, "selectSave", "cancel"))
            dialog._save_browser.reject()
            self.assertEqual(dialog.web.replies[-1], ("cancel", {}, ""))
            self.assertFalse(dialog.selected_save)
            dialog.web.dispatch(self.request(initial, "selectSave", "select"))
            browser = dialog._save_browser
            wait_for(lambda: not browser.loading, "save catalog")
            self.assertTrue(browser.select_path(path))
            browser.use_button.click()
            wait_for(lambda: dialog.web.replies[-1][0] == "select", "save scan")
            env = dialog.web.replies[-1][1]
            self.assertEqual(dialog.selected_save, path)
            self.assertEqual(env["snapshot"]["snapshot"]["mode"], "save")
            self.assertTrue(env["stamp"]["saveRevision"])
            self.assertGreater(env["stamp"]["generation"], initial["stamp"]["generation"])
            self.assertTrue(any(row.chord and row.chord.code == 33 for row in dialog.result.binds))
            Path(path).write_bytes(save_bytes(-1))
            with self.assertRaises(HostRequestError):
                dialog.web.dispatch(
                    self.request(env, "setAssumedDefaults", "stale", assumeDefaults=True)
                )
            revoked = dialog.web.messages[-1]
            self.assertIsNone(revoked["snapshot"])
            self.assertFalse(revoked["capabilities"]["openSource"])
            self.assertTrue(revoked["capabilities"]["clearSave"])
            self.assertIn("Selected save changed", revoked["notice"])
            dialog.web.dispatch(self.request(env, "clearSave", "clear"))
            wait_for(lambda: dialog.web.replies[-1][0] == "clear", "profile-only rescan")
            cleared = dialog.web.replies[-1][1]
            self.assertEqual(cleared["snapshot"]["snapshot"]["mode"], "profile")
            self.assertEqual(cleared["stamp"]["saveRevision"], "")
            self.assertFalse(dialog.selected_save)
