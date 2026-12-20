"""Launch-time Magelight export and packaging with an isolated MO2 boundary."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from keybind_manager import viewer
from keybind_manager.vfs import DirVfs
from .test_golden import GOLDEN_DIR


class Organizer:
    profile = "Testing — 雪"
    enabled = True

    def getFileOrigins(self, path):
        return ["Viewer"] if self.enabled and path == "Magelight/KeybindManager/manifest.json" else []

    def profileName(self):
        return self.profile

    def overwritePath(self):
        return str(self.root)

    def persistent(self, plugin, key, fallback):
        if key == "context_overrides":
            return '{"mods":{"Wheeler":"Global"}}'
        return getattr(self, "hidden", fallback)


class TestViewer(unittest.TestCase):
    def test_package_includes_fonts_and_separates_demo_data(self):
        import zipfile
        from tools.package_viewer import build
        archive, preview = build(self.org.root)
        with zipfile.ZipFile(archive) as package:
            self.assertIsNone(package.testzip())
            self.assertIn(viewer.MANIFEST, package.namelist())
            version = json.loads(package.read(viewer.MANIFEST))["version"]
            self.assertEqual(archive.name, f"keybind-viewer-magelight-{version}.zip")
            for filename in ("viewer.js", "viewer.css", "index.html", "fonts/Cinzel-Medium.ttf",
                             "fonts/OFL-Cinzel.txt", "fonts/OFL-BarlowSemiCondensed.txt"):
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
            self.assertEqual(zf.read("keybind_manager/BUILD").strip(), f"magelight-{version}".encode())
            self.assertTrue(all(n.startswith("keybind_manager/") for n in zf.namelist()))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.org = Organizer()
        self.org.root = Path(temp.name)
        self.file = self.org.root / "SKSE/Plugins/KeybindManager/viewer.json"
        # Use a real snapshot, scanner and on-disk profile without touching live MO2.
        fake = patch.object(viewer, "OrganizerVfs", return_value=DirVfs(GOLDEN_DIR))
        fake.start()
        self.addCleanup(fake.stop)

    def test_winners_only_and_profile_switch_without_opening_dialog(self):
        self.assertTrue(viewer.before_run(self.org, r"C:\Games\NolvusLauncher.exe"))
        data = json.loads(self.file.read_bytes())
        self.assertEqual(data["profile"], "Testing — 雪")
        self.assertEqual(data["schema"], 1)
        self.assertEqual(len(data["binds"]), 17)
        for row in data["binds"]:
            self.assertEqual(set(row), {"mod", "action", "context", "device", "keys"})
        wheel = [row for row in data["binds"] if row["mod"] == "Wheeler"]
        self.assertEqual({r["device"] for r in wheel}, {"Gamepad", "Mouse"})
        self.assertEqual({r["context"] for r in wheel}, {"Global"})
        self.assertIn(["LCtrl", "K"], [r["keys"] for r in data["binds"]])
        self.org.profile = "Other"
        self.assertTrue(viewer.before_run(self.org, "SKSE64_LOADER.EXE"))
        self.assertEqual(json.loads(self.file.read_bytes())["profile"], "Other")

    def test_no_output_for_tools_or_disabled_profile(self):
        self.assertTrue(viewer.before_run(self.org, "SSEEdit.exe"))
        self.org.enabled = False
        self.assertTrue(viewer.before_run(self.org, "skse64_loader.exe"))
        self.assertFalse(self.file.exists())

    def test_hidden_contexts_follow_overrides_and_can_be_shown_again(self):
        self.org.hidden = "Global\nMenu Mode"
        viewer.before_run(self.org, "skse64_loader.exe")
        binds = json.loads(self.file.read_bytes())["binds"]
        self.assertTrue(binds)
        self.assertFalse(any(b["mod"] == "Wheeler" or b["context"] in ("Global", "Menu Mode")
                             for b in binds))
        self.org.hidden = ""
        viewer.before_run(self.org, "skse64_loader.exe")
        self.assertEqual(len(json.loads(self.file.read_bytes())["binds"]), 17)

    def test_failed_scan_invalidates_old_profile_and_allows_launch(self):
        viewer.before_run(self.org, "skse64_loader.exe")
        with patch.object(viewer, "capture", side_effect=RuntimeError("no snapshot")), \
                self.assertLogs(viewer.__name__, "ERROR"):
            self.assertTrue(viewer.before_run(self.org, "skse64_loader.exe"))
        self.assertEqual(json.loads(self.file.read_bytes()), {"schema": 1, "unavailable": True})

    def test_write_failure_cleans_temp_and_allows_launch(self):
        with patch.object(Path, "replace", side_effect=PermissionError()), \
                self.assertLogs(viewer.__name__, "ERROR"):
            self.assertTrue(viewer.before_run(self.org, "skse64_loader.exe"))
        self.assertEqual(list(self.file.parent.iterdir()), [])

    def test_manifest_grants_only_the_export_folder(self):
        manifest = Path(__file__).parents[1] / viewer.MANIFEST
        spec = json.loads(manifest.read_bytes())
        self.assertEqual(spec["readFolders"], ["SKSE/Plugins/KeybindManager"])
        self.assertEqual(spec["modId"], manifest.parent.name)
        self.assertEqual(spec["views"]["viewer"]["gamepad"], "keys")
        self.assertTrue(spec["views"]["viewer"]["launcher"])
        self.assertTrue((manifest.parent / spec["views"]["viewer"]["path"]).is_file())
