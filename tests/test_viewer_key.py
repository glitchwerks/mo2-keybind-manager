import json
import tempfile
import unittest
from pathlib import Path

from keybind_manager import viewer_key
from keybind_manager.scanner import scan
from keybind_manager.vfs import DirVfs

from .test_golden import GOLDEN_DIR


class TestViewerKey(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "SKSE/Magelight.json"

    def test_first_save_and_disable_do_not_need_a_prior_file(self):
        settings = viewer_key.load(self.path)
        self.assertEqual(settings.key, 0x57)
        self.assertFalse(self.path.exists())
        settings.save(0x44)
        self.assertEqual(
            json.loads(self.path.read_bytes()), {"hotkeys": {"KeybindManager/viewer": 68}}
        )
        viewer_key.load(self.path).save(0)
        self.assertEqual(viewer_key.load(self.path).key, 0)

    def test_preserve_other_host_settings_and_read_packaged_fallback(self):
        fallback = self.path.parent.parent / "installed.json"
        data = {
            "hotkeys": {"Other/panel": "F1", "KeybindManager/viewer": "Insert"},
            "toggleKey": "F3",
            "launcher": {"hide": ["Other/view"]},
            "name": "雪",
        }
        fallback.write_text(json.dumps(data), encoding="utf-8")
        settings = viewer_key.load(self.path, fallback)
        self.assertEqual(settings.key, 0xD2)
        self.assertIn("Other/panel", settings.blocked(0x3B))
        for code in (0x3B, 0x3D):
            with self.assertRaises(ValueError):
                settings.save(code)
        settings.save(0x41)
        self.assertEqual(json.loads(fallback.read_bytes()), data)
        data["hotkeys"]["KeybindManager/viewer"] = 0x41
        self.assertEqual(json.loads(self.path.read_bytes()), data)

    def test_invalid_or_concurrently_changed_settings_survive(self):
        settings = viewer_key.load(self.path)
        self.path.parent.mkdir()
        for text in ("{", "[]", '{"hotkeys":[]}', '{"hotkeys":{"KeybindManager/viewer":"oops"}}'):
            self.path.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError):
                viewer_key.load(self.path)
            self.assertEqual(self.path.read_text(encoding="utf-8"), text)
        self.path.write_bytes(b'{"gamepad": false}')
        with self.assertRaises(ValueError):
            settings.save(0x3C)
        self.assertEqual(self.path.read_bytes(), b'{"gamepad": false}')

    def test_cannot_reserve_launcher_or_disable_only_way_in(self):
        self.assertTrue(viewer_key.load(self.path).blocked(0xC9))
        self.path.parent.mkdir()
        self.path.write_bytes(b'{"launcher":{"hide":["KeybindManager/viewer"]}}')
        with self.assertRaises(ValueError):
            viewer_key.load(self.path).save(0)

    def test_launcher_only_preserves_shortcut_without_a_working_gamepad_chord(self):
        self.path.parent.mkdir()
        chord = {"modifier": "leftShoulder", "button": "start"}
        for gamepad, pad_chord in [
            (False, chord),
            ({"enabled": False}, chord),
            (True, {"button": "start"}),
            (True, {"modifier": "leftShoulder"}),
            (True, {**chord, "button": "unknown"}),
            (True, {**chord, "modifier": "unknown"}),
            (True, "invalid"),
            (True, {**chord, "button": []}),
        ]:
            with self.subTest(gamepad=gamepad, pad_chord=pad_chord):
                data = {
                    "toggleKey": 0,
                    "gamepad": gamepad,
                    "launcher": {"padChord": pad_chord},
                    "hotkeys": {viewer_key.VIEW: "F10"},
                }
                self.path.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaises(ValueError):
                    viewer_key.load(self.path).save(0)
                self.assertEqual(json.loads(self.path.read_bytes()), data)

    def test_launcher_only_accepts_either_keyboard_or_enabled_controller(self):
        self.path.parent.mkdir()
        launcher = {"padChord": {"modifier": "leftShoulder", "button": "start"}}
        for data in [
            {"toggleKey": 0, "launcher": launcher},
            {"toggleKey": "none", "launcher": launcher, "gamepad": {"enabled": True}},
            {"toggleKey": "PageUp", "gamepad": False},
        ]:
            with self.subTest(data=data):
                self.path.write_text(json.dumps(data), encoding="utf-8")
                viewer_key.load(self.path).save(0)
                self.assertEqual(viewer_key.load(self.path).key, 0)

    def test_full_scan_finds_direct_and_modified_keys(self):
        rows = scan(DirVfs(GOLDEN_DIR)).binds
        warnings = viewer_key.uses(rows, 0x22)  # G
        self.assertTrue(any("Immersive HUD" in w and "Toggle HUD" in w for w in warnings))
        self.assertTrue(any("LShift + G" in w for w in warnings))
        self.assertFalse(viewer_key.uses(rows, 0))
