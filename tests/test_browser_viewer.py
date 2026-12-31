"""Offline browser rendering and production snapshot export."""

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from keybind_manager import viewer
from keybind_manager.model import SetIn
from keybind_manager.scanner import scan
from keybind_manager.vfs import DirVfs

from .test_golden import GOLDEN_DIR
from .test_plugin_defaults import BASE, plugin
from .test_save_keys import save_bytes


class TestBrowserViewer(unittest.TestCase):
    def test_browser_export_uses_current_scan_without_companion_or_publication_choices(self):
        from .test_viewer import Organizer, plugin_tools

        with tempfile.TemporaryDirectory() as root:
            organizer = Organizer()
            organizer.root = Path(root)
            organizer.enabled = False
            tool = plugin_tools.KeybindManagerTool()
            tool.init(organizer)
            result = scan(DirVfs(GOLDEN_DIR))
            destination = Path(root, "browser.html")
            tool._export_browser_snapshot(organizer.profile, result, "", (), (), None, destination)
            html = destination.read_text(encoding="utf-8")
            self.assertIn('"mode": "profile"', html)
            self.assertEqual(organizer.values, {})
            self.assertEqual(list(Path(root).iterdir()), [destination])
            with self.assertRaisesRegex(ValueError, "Profile changed"):
                tool._export_browser_snapshot("Old", result, "", (), (), None, destination)
            self.assertEqual(destination.read_text(encoding="utf-8"), html)
            first = tool._export_browser_snapshot(organizer.profile, result, "", (), (), None)
            second = tool._export_browser_snapshot(organizer.profile, result, "", (), (), None)
            self.assertNotEqual(first, second)
            self.assertTrue(first.exists())
            self.assertTrue(second.exists())
            tool._browser_dir.cleanup()

    def test_browser_export_rejects_changed_or_unavailable_save(self):
        from .test_viewer import Organizer, plugin_tools

        with tempfile.TemporaryDirectory() as root:
            organizer = Organizer()
            organizer.root = Path(root)
            organizer.enabled = False
            tool = plugin_tools.KeybindManagerTool()
            tool.init(organizer)
            plugin_file = Path(root, BASE)
            plugin_file.parent.mkdir(parents=True, exist_ok=True)
            plugin_file.write_bytes(plugin())
            save = Path(root, "Hero.ess")
            save.write_bytes(save_bytes(33))
            revision = viewer.save_revision(str(save))
            result = scan(DirVfs(root, load_order=("OBody.esp",)), save_path=str(save))
            self.assertTrue(any(bind.source.set_in is SetIn.SAVE for bind in result.binds))
            destination = Path(root, "browser.html")
            with patch("keybind_manager.vfs.profile_saves", return_value=[str(save)]):
                tool._export_browser_snapshot(
                    organizer.profile, result, str(save), (), (), revision, destination
                )
                html = destination.read_text(encoding="utf-8")
                self.assertIn('"mode": "save"', html)
                self.assertIn('"save": "Hero.ess"', html)
                self.assertIn('"setIn": "Save game"', html)
                self.assertNotIn(root.replace("\\", "\\\\"), html)
                save.with_suffix(".skse").write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "Selected save"):
                    tool._export_browser_snapshot(
                        organizer.profile, result, str(save), (), (), revision, destination
                    )
                self.assertEqual(destination.read_text(encoding="utf-8"), html)
            self.assertEqual(organizer.values, {})

    def test_standalone_embeds_exact_snapshot_as_inert_json(self):
        from keybind_manager.browser_viewer import render_html

        data = viewer.payload(scan(DirVfs(GOLDEN_DIR)), "Example </script><img src=x>")
        html = render_html(data)
        embedded = re.search(
            r'<script type="application/json" id="browserSnapshot">(.*?)</script>', html
        )
        self.assertIsNotNone(embedded)
        self.assertEqual(json.loads(embedded.group(1)), data)
        self.assertNotIn("</script><img src=x>", html)
        self.assertIn("connect-src 'none'", html)
        self.assertIn('id="importSnapshot"', html)
        self.assertIn("data:font/ttf;base64,", html)
        self.assertIn("Copyright 2020 The Cinzel Project Authors", html)
        self.assertIn("Copyright 2017 The Barlow Project Authors", html)
        self.assertNotIn('src="viewer.js"', html)
        self.assertNotIn('href="viewer.css"', html)

    def test_atomic_export_preserves_existing_destination_on_failed_validation(self):
        from keybind_manager.browser_viewer import export_html

        with tempfile.TemporaryDirectory() as root:
            destination = Path(root, "viewer.html")
            destination.write_text("previous", encoding="utf-8")
            data = viewer.payload(scan(DirVfs(GOLDEN_DIR)), "Example")
            reject = Mock(side_effect=ValueError("Save changed"))
            with self.assertRaisesRegex(ValueError, "Save changed"):
                export_html(destination, data, validate=reject)
            self.assertEqual(destination.read_text(encoding="utf-8"), "previous")
            self.assertEqual(list(Path(root).iterdir()), [destination])
            export_html(destination, data)
            self.assertIn('id="browserSnapshot"', destination.read_text(encoding="utf-8"))

    def test_plugin_and_companion_package_the_same_renderer(self):
        from keybind_manager.browser_viewer import ASSETS
        from tools.package_plugin import build_zip
        from tools.package_viewer import build

        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            plugin = build_zip(folder)
            companion, preview = build(folder)
            with ZipFile(plugin) as plugin_zip, ZipFile(companion) as mod_zip:
                for name in ("index.html", "viewer.js", "viewer.css"):
                    expected = (ASSETS / name).read_bytes()
                    self.assertEqual(
                        plugin_zip.read(f"keybind_manager/assets/viewer/{name}"), expected
                    )
                    self.assertEqual(mod_zip.read(f"Magelight/KeybindManager/{name}"), expected)
            self.assertIn('id="browserSnapshot"', preview.read_text(encoding="utf-8"))
