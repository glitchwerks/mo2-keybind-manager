"""The shared MO2 route remains optional until qualified support is available."""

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
            "legacy_dialog": False,
            "editor_command": "",
        }[setting]
        self.tool = plugin_tools.KeybindManagerTool()

    def test_missing_support_keeps_existing_tool_available(self):
        with (
            patch.dict("os.environ", {"KEYBIND_WEBVIEW_SUPPORT": ""}),
            patch("keybind_manager.ui.web_runtime.initialize") as initialize,
        ):
            self.assertTrue(self.tool.init(self.organizer))
            initialize.assert_not_called()
        self.assertIsNone(self.tool._shared_runtime)
        self.organizer.onAboutToRun.assert_called_once()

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
            patch("keybind_manager.ui.web_diagnostics.record_exception") as diagnostic,
            self.assertLogs(plugin_tools.__name__, "WARNING"),
        ):
            self.assertTrue(self.tool.init(self.organizer))
            event, exc = diagnostic.call_args.args
            self.assertEqual(event, "runtime.initialization_failed")
            self.assertEqual(str(exc), "invalid")
        self.assertIsNone(self.tool._shared_runtime)

    def test_display_prefers_shared_and_passes_live_profile_guard(self):
        self.tool._organizer = self.organizer
        self.tool._shared_runtime = object()
        with (
            patch("keybind_manager.ui.dialog.show_once", side_effect=lambda _key, make: make()),
            patch("keybind_manager.ui.shared_dialog.SharedKeybindDialog") as shared,
            patch("keybind_manager.ui.dialog.KeybindDialog") as legacy,
        ):
            self.tool.display()
            legacy.assert_not_called()
            kwargs = shared.call_args.kwargs
            self.assertIs(kwargs["runtime"], self.tool._shared_runtime)
            self.assertEqual(kwargs["current_profile"](), "Synthetic profile")
            self.assertEqual(kwargs["version"], plugin_tools.VERSION.canonicalString())
            self.assertNotIn("export_browser", kwargs)
            self.assertFalse(hasattr(self.tool, "_export_browser_snapshot"))

    def test_native_construction_failure_recovers_legacy(self):
        self.tool._organizer = self.organizer
        self.tool._shared_runtime = object()
        with (
            patch("keybind_manager.ui.dialog.show_once", side_effect=lambda _key, make: make()),
            patch(
                "keybind_manager.ui.shared_dialog.SharedKeybindDialog", side_effect=RuntimeError()
            ),
            patch("keybind_manager.ui.dialog.KeybindDialog") as legacy,
            patch("keybind_manager.ui.web_diagnostics.record_exception") as diagnostic,
            self.assertLogs(plugin_tools.__name__, "ERROR"),
        ):
            self.tool.display()
            legacy.assert_called_once()
            self.assertEqual(diagnostic.call_args.args[0], "dialog.shared_open_failed")

    def test_comparison_setting_uses_legacy(self):
        self.tool._organizer = self.organizer
        self.tool._shared_runtime = object()
        self.organizer.pluginSetting.side_effect = lambda _name, setting: setting == "legacy_dialog"
        with (
            patch("keybind_manager.ui.dialog.show_once", side_effect=lambda _key, make: make()),
            patch("keybind_manager.ui.shared_dialog.SharedKeybindDialog") as shared,
            patch("keybind_manager.ui.dialog.KeybindDialog") as legacy,
        ):
            self.tool.display()
            shared.assert_not_called()
            legacy.assert_called_once()
            self.assertEqual(
                legacy.call_args.kwargs["version"], plugin_tools.VERSION.canonicalString()
            )
            self.assertNotIn("export_browser", legacy.call_args.kwargs)
