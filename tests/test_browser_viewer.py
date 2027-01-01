"""Synthetic browser preview and production shared-asset packaging."""

import json
import re
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from keybind_manager import projection
from keybind_manager.scanner import scan
from keybind_manager.vfs import DirVfs

from .test_golden import GOLDEN_DIR


class TestBrowserViewer(unittest.TestCase):
    def test_synthetic_preview_embeds_exact_projection_as_inert_json(self):
        from keybind_manager.browser_viewer import render_html

        data = projection.payload(scan(DirVfs(GOLDEN_DIR)), "Example </script><img src=x>", 1)
        html = render_html(data)
        embedded = re.search(
            r'<script type="application/json" id="browserSnapshot">(.*?)</script>', html
        )
        self.assertIsNotNone(embedded)
        self.assertEqual(json.loads(embedded.group(1)), data)
        self.assertNotIn("</script><img src=x>", html)
        self.assertIn("connect-src 'none'", html)
        self.assertNotIn('id="importSnapshot"', html)
        self.assertIn('id="rows"', html)
        self.assertIn('id="inspectorContent"', html)
        self.assertIn("Browser preview", html)
        self.assertNotIn('src="unified.js"', html)
        self.assertNotIn('href="unified.css"', html)
        self.assertIn("data:font/ttf;base64,", html)
        self.assertIn("Copyright 2020 The Cinzel Project Authors", html)
        self.assertIn("Copyright 2017 The Barlow Project Authors", html)
        self.assertNotIn('src="viewer.js"', html)
        self.assertNotIn('href="viewer.css"', html)

    def test_plugin_and_companion_package_the_same_renderer(self):
        from keybind_manager.browser_viewer import ASSETS
        from tools.package_plugin import build_zip
        from tools.package_viewer import build

        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            plugin = build_zip(folder)
            companion, preview = build(folder)
            with ZipFile(plugin) as plugin_zip, ZipFile(companion) as mod_zip:
                for name in (
                    "unified.js",
                    "unified.css",
                    "browse-model.js",
                    "projection-contract.js",
                    "magelight-adapter.js",
                    "legacy-snapshot.js",
                ):
                    expected = (ASSETS / name).read_bytes()
                    self.assertEqual(
                        plugin_zip.read(f"keybind_manager/assets/viewer/{name}"), expected
                    )
                    self.assertEqual(mod_zip.read(f"Magelight/KeybindManager/{name}"), expected)
                entry = mod_zip.read("Magelight/KeybindManager/index.html").decode()
                canonical = (ASSETS / "unified.html").read_text(encoding="utf-8")
                self.assertIn('<script src="magelight-adapter.js"></script>', entry)
                self.assertIn('<script src="legacy-snapshot.js"></script>', entry)
                self.assertEqual(
                    entry[entry.index("<main") : entry.index("</main>")],
                    canonical[canonical.index("<main") : canonical.index("</main>")],
                )
                self.assertNotIn("Magelight/KeybindManager/viewer.js", mod_zip.namelist())
            self.assertIn('id="browserSnapshot"', preview.read_text(encoding="utf-8"))
