"""The shared MO2 route and explicit renderer recovery."""

import unittest
from unittest.mock import Mock, patch

from .test_viewer import plugin_tools


class TestSharedPlugin(unittest.TestCase):
    def setUp(self):
        self.organizer = Mock()
        self.organizer.profileName.return_value = "Synthetic profile"
        self.organizer.getFileOrigins.return_value = []
        self.organizer.pluginSetting.side_effect = lambda _name, setting: {
            "webview_support": "",
            "editor_command": "",
        }[setting]
        self.tool = plugin_tools.KeybindManagerTool()

    def test_missing_support_preserves_launch_callback(self):
        with (
            patch.dict("os.environ", {"KEYBIND_WEBVIEW_SUPPORT": ""}),
            patch("keybind_manager.ui.web_runtime.initialize") as initialize,
        ):
            self.assertTrue(self.tool.init(self.organizer))
            initialize.assert_not_called()
        self.assertIsNone(self.tool._shared_runtime)
        self.organizer.onAboutToRun.assert_called_once()
        with patch.object(self.tool, "_show_runtime_error") as report:
            self.tool.display()
            report.assert_called_once()

    def test_support_configures_runtime_during_init(self):
        with (
            patch.dict(
                "os.environ",
                {
                    "KEYBIND_WEBVIEW_SUPPORT": "synthetic-support",
                    "KEYBIND_WEBVIEW_CACHE": "synthetic-cache",
                },
            ),
            patch("keybind_manager.ui.web_runtime.initialize") as initialize,
        ):
            self.assertTrue(self.tool.init(self.organizer))
            initialize.assert_called_once_with("synthetic-support", cache_root="synthetic-cache")
            self.assertIs(self.tool._shared_runtime, initialize.return_value)

    def test_invalid_support_does_not_disable_tool(self):
        with (
            patch.dict("os.environ", {"KEYBIND_WEBVIEW_SUPPORT": "synthetic-support"}),
            patch("keybind_manager.ui.web_runtime.initialize", side_effect=RuntimeError("invalid")),
            patch.object(plugin_tools.web_diagnostics, "record_exception") as diagnostic,
            self.assertLogs(plugin_tools.__name__, "WARNING"),
        ):
            self.assertTrue(self.tool.init(self.organizer))
            event, exc = diagnostic.call_args.args
            self.assertEqual(event, "runtime.initialization_failed")
            self.assertEqual(str(exc), "invalid")
        self.assertIsNone(self.tool._shared_runtime)

    def test_display_opens_shared_and_passes_live_profile_guard(self):
        self.tool._organizer = self.organizer
        self.tool._shared_runtime = object()
        with (
            patch(
                "keybind_manager.ui.native_host.show_once", side_effect=lambda _key, make: make()
            ),
            patch("keybind_manager.ui.shared_dialog.SharedKeybindDialog") as shared,
        ):
            self.tool.display()
            kwargs = shared.call_args.kwargs
            self.assertIs(kwargs["runtime"], self.tool._shared_runtime)
            self.assertEqual(kwargs["current_profile"](), "Synthetic profile")
            self.assertEqual(kwargs["version"], plugin_tools.VERSION.canonicalString())
            self.assertNotIn("export_browser", kwargs)
            self.assertFalse(hasattr(self.tool, "_export_browser_snapshot"))

    def test_native_construction_failure_reports_recovery(self):
        self.tool._organizer = self.organizer
        self.tool._shared_runtime = object()
        with (
            patch(
                "keybind_manager.ui.native_host.show_once", side_effect=lambda _key, make: make()
            ),
            patch(
                "keybind_manager.ui.shared_dialog.SharedKeybindDialog", side_effect=RuntimeError()
            ),
            patch.object(self.tool, "_show_runtime_error") as report,
            patch.object(plugin_tools.web_diagnostics, "record_exception") as diagnostic,
            self.assertLogs(plugin_tools.__name__, "ERROR"),
        ):
            self.tool.display()
            report.assert_called_once()
            self.assertEqual(diagnostic.call_args.args[0], "dialog.shared_open_failed")

    def test_settings_expose_only_editor_and_matching_renderer(self):
        with patch.object(plugin_tools.mobase, "PluginSetting", side_effect=lambda *args: args):
            self.assertEqual(
                {setting[0] for setting in self.tool.settings()},
                {"editor_command", "webview_support"},
            )

    def test_runtime_error_explains_local_recovery(self):
        self.tool._shared_runtime_error = "RuntimeError: mismatched support"
        with patch("PyQt6.QtWidgets.QMessageBox.warning") as warning:
            self.tool._show_runtime_error()
        _, title, message = warning.call_args.args
        self.assertEqual(title, "Keybind Manager")
        self.assertIn("webview_support", message)
        self.assertIn("restart MO2", message)
        self.assertIn("mismatched support", message)
