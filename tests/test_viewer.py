"""Launch-time Magelight export and packaging with an isolated MO2 boundary."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from keybind_manager import viewer
from keybind_manager.vfs import DirVfs

from .test_golden import GOLDEN_DIR

# Only the plugin entry point needs MO2 and Qt. Exercise its registered callback
# with the real scanner and an on-disk fixture instead of a live game.
with patch.dict("sys.modules", {"mobase": Mock(IPluginTool=object), "PyQt6.QtGui": Mock()}):
    from keybind_manager import plugin_tools


class Organizer:
    profile = "Testing — 雪"
    enabled = True

    def onAboutToRun(self, callback):
        self.launch = callback

    def getFileOrigins(self, path):
        return (
            ["Viewer"] if self.enabled and path == "Magelight/KeybindManager/manifest.json" else []
        )

    def profileName(self):
        return self.profile

    def overwritePath(self):
        return str(self.root)

    def persistent(self, plugin, key, fallback):
        if key == "context_overrides":
            return '{"mods":{"Wheeler":"Global"}}'
        return getattr(self, "hidden", fallback)


class TestViewer(unittest.TestCase):
    def test_settings_paths_follow_the_active_companion(self):
        org = Mock()
        org.getFileOrigins.return_value = []
        self.assertIsNone(plugin_tools.settings_paths(org))
        org.getFileOrigins.return_value = ["Viewer"]
        docs = self.org.root
        path = docs / "SKSE/Magelight.json"
        org.managedGame().documentsDirectory().absolutePath.return_value = str(docs)
        org.resolvePath.return_value = ""
        self.assertEqual(plugin_tools.settings_paths(org), (path, None))
        org.resolvePath.side_effect = {
            "SKSE/Plugins/Magelight/Magelight.json": str(docs / "fallback.json")
        }.get
        self.assertEqual(plugin_tools.settings_paths(org), (path, docs / "fallback.json"))

    def test_missing_game_paths_do_not_prevent_opening_keybind_manager(self):
        org = Mock()
        org.managedGame.side_effect = RuntimeError("game unavailable")
        with self.assertLogs(plugin_tools.__name__, "WARNING"):
            self.assertIsNone(plugin_tools.settings_paths(org))

    def test_launch_allows_game_even_when_export_module_fails_to_load(self):
        with (
            patch.dict("sys.modules", {"keybind_manager.viewer": None}),
            self.assertLogs(plugin_tools.__name__, "ERROR"),
        ):
            self.assertTrue(self.org.launch("skse64_loader.exe"))
        self.assertFalse(self.file.exists())

    def test_package_includes_fonts_and_separates_demo_data(self):
        import zipfile

        from tools.package_viewer import build

        archive, preview = build(self.org.root)
        with zipfile.ZipFile(archive) as package:
            self.assertIsNone(package.testzip())
            self.assertIn(viewer.MANIFEST, package.namelist())
            version = json.loads(package.read(viewer.MANIFEST))["version"]
            self.assertEqual(archive.name, f"keybind-viewer-magelight-{version}.zip")
            for filename in (
                "viewer.js",
                "viewer.css",
                "index.html",
                "fonts/Cinzel-Medium.ttf",
                "fonts/OFL-Cinzel.txt",
                "fonts/OFL-BarlowSemiCondensed.txt",
            ):
                self.assertIn("Magelight/KeybindManager/" + filename, package.namelist())
            self.assertFalse(any("preview" in n or "viewer.json" in n for n in package.namelist()))
        html = preview.read_text(encoding="utf-8")
        self.assertIn("Toggle casting mode", html)
        self.assertIn("data:font/ttf;base64,", html)
        self.assertIn("Browser preview", html)
        self.assertNotIn('src="viewer.js"', html)
        self.assertNotIn('href="viewer.css"', html)

    def test_exporter_package_is_identifiable_in_mo2(self):
        import zipfile

        from tools.package_viewer import build_exporter

        archive = build_exporter(self.org.root)
        version = json.loads((Path(__file__).parents[1] / viewer.MANIFEST).read_bytes())["version"]
        self.assertEqual(archive.name, f"keybind-manager-exporter-{version}.zip")
        with zipfile.ZipFile(archive) as zf:
            self.assertIsNone(zf.testzip())
            self.assertIn("keybind_manager/viewer.py", zf.namelist())
            self.assertIn("keybind_manager/viewer_key.py", zf.namelist())
            self.assertIn("keybind_manager/ui/viewer_key.py", zf.namelist())
            self.assertEqual(
                zf.read("keybind_manager/BUILD").strip(), f"magelight-{version}".encode()
            )
            self.assertTrue(all(n.startswith("keybind_manager/") for n in zf.namelist()))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.org = Organizer()
        self.org.root = Path(temp.name)
        self.file = self.org.root / "SKSE/Plugins/KeybindManager/viewer.json"
        plugin_tools.KeybindManagerTool().init(self.org)

    def test_export_includes_only_winning_keys(self):
        data = viewer.export_data(
            DirVfs(GOLDEN_DIR), self.org.profile, '{"mods":{"Wheeler":"Global"}}', ""
        )
        self.assertEqual(data["profile"], "Testing — 雪")
        self.assertEqual(data["schema"], 1)
        self.assertEqual(len(data["binds"]), 17)
        for row in data["binds"]:
            self.assertEqual(set(row), {"mod", "action", "context", "device", "keys"})
        wheel = [row for row in data["binds"] if row["mod"] == "Wheeler"]
        self.assertEqual({r["device"] for r in wheel}, {"Gamepad", "Mouse"})
        self.assertEqual({r["context"] for r in wheel}, {"Global"})
        self.assertIn(["LCtrl", "K"], [r["keys"] for r in data["binds"]])

    def test_registered_callback_reads_current_profile_and_settings_on_each_launch(self):
        with patch("keybind_manager.vfs.OrganizerVfs", return_value=DirVfs(GOLDEN_DIR)):
            self.assertTrue(self.org.launch(r"C:\Games\NolvusLauncher.exe"))
            data = json.loads(self.file.read_bytes())
            self.assertEqual(data["profile"], "Testing — 雪")
            self.assertEqual(len(data["binds"]), 17)
            self.org.profile = "Other"
            self.org.hidden = "Global"
            self.assertTrue(self.org.launch("SKSE64_LOADER.EXE"))
            data = json.loads(self.file.read_bytes())
            self.assertEqual(data["profile"], "Other")
            self.assertFalse(any(b["mod"] == "Wheeler" for b in data["binds"]))

    def test_no_output_for_tools_or_disabled_profile(self):
        self.assertTrue(self.org.launch("SSEEdit.exe"))
        self.org.enabled = False
        self.assertTrue(self.org.launch("skse64_loader.exe"))
        self.assertFalse(self.file.exists())

    def test_hidden_contexts_follow_overrides_and_can_be_shown_again(self):
        overrides = '{"mods":{"Wheeler":"Global"}}'
        binds = viewer.export_data(DirVfs(GOLDEN_DIR), "Test", overrides, "Global\nMenu Mode")[
            "binds"
        ]
        self.assertTrue(binds)
        self.assertFalse(
            any(b["mod"] == "Wheeler" or b["context"] in ("Global", "Menu Mode") for b in binds)
        )
        self.assertEqual(
            len(viewer.export_data(DirVfs(GOLDEN_DIR), "Test", overrides, "")["binds"]), 17
        )

    def test_failed_scan_invalidates_old_profile_and_allows_launch(self):
        viewer.publish(self.file, {"profile": "Old"})
        with (
            patch.object(viewer, "capture", side_effect=RuntimeError("no snapshot")),
            self.assertLogs(plugin_tools.__name__, "ERROR"),
        ):
            self.assertTrue(self.org.launch("skse64_loader.exe"))
        self.assertEqual(json.loads(self.file.read_bytes()), {"schema": 1, "unavailable": True})

    def test_write_failure_cleans_temp_and_allows_launch(self):
        with (
            patch("keybind_manager.vfs.OrganizerVfs", return_value=DirVfs(GOLDEN_DIR)),
            patch.object(Path, "replace", side_effect=PermissionError()),
            self.assertLogs(plugin_tools.__name__, "ERROR"),
        ):
            self.assertTrue(self.org.launch("skse64_loader.exe"))
        self.assertEqual(list(self.file.parent.iterdir()), [])

    def test_manifest_grants_only_the_export_folder(self):
        manifest = Path(__file__).parents[1] / viewer.MANIFEST
        spec = json.loads(manifest.read_bytes())
        self.assertEqual(spec["readFolders"], ["SKSE/Plugins/KeybindManager"])
        self.assertEqual(spec["modId"], manifest.parent.name)
        self.assertEqual(spec["views"]["viewer"]["gamepad"], "keys")
        self.assertTrue(spec["views"]["viewer"]["launcher"])
        self.assertTrue((manifest.parent / spec["views"]["viewer"]["path"]).is_file())
